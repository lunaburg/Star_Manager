"""Read-only preparation of one indexed item for the bundled Unity Player."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import lzma
import os
import re
import shutil
import sqlite3
import stat
import struct
import uuid
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from functools import lru_cache
from itertools import islice
from pathlib import Path, PurePosixPath
from threading import Lock

from star_manager.core.runtime_paths import runtime_root
from star_manager.services.builtin_database import (
    _decode_list_payload, _payload_rows, _read_text_asset, _row_fields, _text,
)
from star_manager.services.mod_database_assets import (
    ZIPMOD_MEMBER_READ_ERRORS, UnityPy, _decompress_unity_block_info, read_items_from_csv,
)
from star_manager.services.mod_database_core import DEFAULT_DB_PATH
from star_manager.services.mod_database_queries import (
    is_unity3d_path, list_mod_items, normalize_abdata_path, resolve_game_dir_from_zipmod,
)
from star_manager.services.model_preview import _load_item_for_preview
from star_manager.services.pose_signatures import DEFAULT_POSE_FINGERPRINT, POSE_SIGNATURES

MAX_RESOURCE_BYTES = 512 * 1024 * 1024
COPY_CHUNK_BYTES = 1024 * 1024
MAX_TEXTURE_REPAIR_BUNDLE_BYTES = 512 * 1024 * 1024
MAX_TEXTURE_PREFLIGHT_DECODED_BYTES = 512 * 1024 * 1024
MAX_BC7_RGBA_BYTES = 64 * 1024 * 1024
MIN_PREVIEW_HANDOFF_BYTES = 16 * 1024 * 1024
MAX_PREVIEW_HANDOFF_BYTES = 128 * 1024 * 1024
UNITYFS_HEADER = struct.Struct(">QIII")

# Populated from rendered pose fingerprints. The fingerprint is the exact PNG hash of the
# same clothing preview at that pose, so entries that differ only by face curves collapse.
UNITYFS_BLOCK = struct.Struct(">IIH")
UNITYFS_NODE = struct.Struct(">qqI")
LZMA_PROPERTIES = struct.Struct("<BI")
LZMA_MAX_DICTIONARY = 8 * 1024 * 1024
PREVIEW_LZMA_MIN_BLOCKS = 8
PREVIEW_LZMA_LARGE_BYTES = 64 * 1024 * 1024
PREVIEW_LZMA_LARGE_BLOCKS = 512
TEXTURE_PREFLIGHT_VERSION = "clothes-bundle-textures-v4"
TEXTURE_CACHE_MAX_BYTES = 512 * 1024 * 1024
TEXTURE_CACHE_MAX_ENTRIES = 2048
TEXTURE_CACHE_HEADER = struct.Struct(">IQ")
CLOTHES_TEXTURE_KEYS = (
    ("MainTex", "ColorMaskTex"),
    ("MainTex02", "ColorMask02Tex"),
    ("MainTex03", "ColorMask03Tex"),
)
CLOTHING_KINDS = frozenset(str(kind) for kind in range(240, 248))
FEMALE_SHOE_KIND = "247"
_texture_cache_lock = Lock()
_preview_lzma_lock = Lock()
_logger = logging.getLogger(__name__)


class PreviewTextureCompatibilityError(RuntimeError):
    pass


def _convert_misaligned_bc7(obj, texture: dict, bundle_files: dict, byte_budget: int) -> int:
    from UnityPy.enums import BuildTarget, TextureFormat
    from UnityPy.export.Texture2DConverter import parse_image_data

    width, height = texture["m_Width"], texture["m_Height"]
    mip_count = texture["m_MipCount"]
    if (obj.platform not in (BuildTarget.StandaloneWindows, BuildTarget.StandaloneWindows64)
            or texture.get("m_ImageCount") != 1 or texture.get("m_MipsStripped", 0)
            or not (0 < width <= 16384 and 0 < height <= 16384)
            or not (0 < mip_count <= max(width, height).bit_length())):
        raise ValueError("BC7 贴图布局不受支持")

    levels = [(max(1, width >> level), max(1, height >> level)) for level in range(mip_count)]
    sizes = [((w + 3) // 4) * ((h + 3) // 4) * 16 for w, h in levels]
    packed_size = sum(sizes)
    rgba_size = sum(w * h * 4 for w, h in levels)
    if rgba_size > byte_budget or texture.get("m_CompleteImageSize") != packed_size:
        raise ValueError("BC7 贴图数据大小不符或超过转换上限")

    packed = texture.get("image data") or b""
    stream = texture.get("m_StreamData") or {}
    if stream.get("size"):
        source = bundle_files.get(str(stream.get("path", "")).rsplit("/", 1)[-1])
        offset = stream.get("offset", -1)
        if (packed or source is None or stream["size"] != packed_size
                or not 0 <= offset <= getattr(source, "Length", 0) - packed_size):
            raise ValueError("BC7 贴图的包内资源流无效")
        previous_position = source.Position
        try:
            source.Position = offset
            packed = source.read_bytes(packed_size)
        finally:
            source.Position = previous_position
    if len(packed) != packed_size:
        raise ValueError("BC7 贴图数据不完整")

    rgba = bytearray()
    offset = 0
    for (w, h), size in zip(levels, sizes):
        image = parse_image_data(packed[offset:offset + size], w, h, TextureFormat.BC7,
                                 obj.version, obj.platform, flip=False)
        rgba.extend(image.tobytes("raw", "RGBA"))
        offset += size
    if len(rgba) != rgba_size:
        raise ValueError("RGBA32 贴图数据大小不符")
    texture["m_TextureFormat"] = int(TextureFormat.RGBA32)
    texture["m_CompleteImageSize"] = rgba_size
    texture["image data"] = bytes(rgba)
    if stream:
        stream.update(path="", offset=0, size=0)
    obj.save_typetree(texture)
    return rgba_size


def _single_mip_size(texture: dict, bundle_files: dict) -> int:
    block_bytes = {10: 8, 12: 16}.get(texture.get("m_TextureFormat"))
    if not block_bytes or texture.get("m_TextureDimension") != 2 or texture.get("m_ImageCount") != 1:
        return 0
    width, height = texture["m_Width"], texture["m_Height"]
    if not (0 < width <= 16384 and 0 < height <= 16384):
        return 0
    size = ((width + 3) // 4) * ((height + 3) // 4) * block_bytes
    if texture.get("m_CompleteImageSize") != size or texture.get("m_MipsStripped", 0):
        return 0
    stream = texture.get("m_StreamData") or {}
    image = texture.get("image data") or b""
    if not stream.get("size"):
        return size if len(image) == size else 0
    source = bundle_files.get(str(stream.get("path", "")).rsplit("/", 1)[-1])
    offset = stream.get("offset", -1)
    if not image and source is not None and 0 <= offset and stream["size"] == size:
        return size if offset + size <= getattr(source, "Length", 0) else 0
    return 0


def _uncompressed_preview_parts(data, position, info, payload, nodes):
    """Replace only the storage layout; keep the original directory and payload."""
    if info is None or not isinstance(payload, memoryview) or position + UNITYFS_HEADER.size > len(data):
        return None
    declared, packed_info, plain_info, flags = UNITYFS_HEADER.unpack_from(data, position)
    if (flags & ~0x83 != 0x40 or not 0 <= len(data) - declared <= 64
            or len(info) != plain_info or len(info) < 34):
        return None
    if (not MIN_PREVIEW_HANDOFF_BYTES <= len(payload) <= MAX_PREVIEW_HANDOFF_BYTES
            or (flags & 0x80 and declared != len(data))):
        return None
    block_count = struct.unpack_from(">I", info, 16)[0]
    blocks_start = 20
    blocks_end = blocks_start + block_count * UNITYFS_BLOCK.size
    directory_size = sum(21 + len(node.path.encode("utf-8", errors="surrogateescape")) for node in nodes)
    if (not block_count or len(info) != blocks_end + 4 + directory_size
            or any(node.offset < 0 or node.size < 0 or node.offset + node.size > len(payload) for node in nodes)):
        return None
    directory = bytearray(info)
    decoded_size = encoded_size = 0
    for offset in range(blocks_start, blocks_end, UNITYFS_BLOCK.size):
        plain_size, packed_size, block_flags = UNITYFS_BLOCK.unpack_from(info, offset)
        if not plain_size or not packed_size or block_flags not in (1, 0x41):
            return None
        decoded_size += plain_size
        encoded_size += packed_size
        UNITYFS_BLOCK.pack_into(directory, offset, plain_size, plain_size, block_flags & ~0x3F)
    if decoded_size != len(payload) or position + UNITYFS_HEADER.size + packed_info + encoded_size != declared:
        return None
    output_size = position + UNITYFS_HEADER.size + len(info) + decoded_size
    if output_size > min(MAX_PREVIEW_HANDOFF_BYTES, MAX_RESOURCE_BYTES):
        return None
    header = data[:position] + UNITYFS_HEADER.pack(output_size, len(info), len(info), 0x40)
    return header, directory, payload


def _preview_lzma_workers(block_count: int, output_size: int) -> int:
    if block_count < PREVIEW_LZMA_MIN_BLOCKS:
        return 1
    cpu_count = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    large = block_count >= PREVIEW_LZMA_LARGE_BLOCKS and output_size >= PREVIEW_LZMA_LARGE_BYTES
    return min(16 if large else 4, max(1, cpu_count // 2))


def _decode_preview_lzma(block: memoryview, expected: int) -> bytes:
    properties, dictionary = LZMA_PROPERTIES.unpack_from(block)
    remainder, lc = divmod(properties, 9)
    pb, lp = divmod(remainder, 5)
    if dictionary > LZMA_MAX_DICTIONARY:
        raise ValueError("Unity preview LZMA dictionary exceeds the parallel decoder limit")
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[{
        "id": lzma.FILTER_LZMA1, "dict_size": dictionary, "lc": lc, "lp": lp, "pb": pb,
    }])
    decoded = decoder.decompress(block[LZMA_PROPERTIES.size:], max_length=expected + 1)
    if len(decoded) != expected:
        raise ValueError("Unity preview LZMA block size mismatch")
    return decoded


def _parallel_preview_layout(data: bytes, position: int):
    """Read the block table for a bounded, unaligned format 6 preview."""
    declared, packed_info, plain_info, flags = UNITYFS_HEADER.unpack_from(data, position)
    start = position + UNITYFS_HEADER.size
    if (flags & ~0x83 != 0x40 or not 0 <= len(data) - declared <= 64
            or not 20 <= plain_info <= 1024 * 1024 or not 0 < packed_info <= declared - start):
        return None
    info_at_end = bool(flags & 0x80)
    if info_at_end and declared != len(data):
        return None
    info_start = declared - packed_info if info_at_end else start
    payload_start = start if info_at_end else start + packed_info
    payload_end = info_start if info_at_end else declared
    source = memoryview(data)
    packed = source[info_start:info_start + packed_info]
    if flags & 0x3F == 1:
        info = _decode_preview_lzma(packed, plain_info)
    else:
        info = _decompress_unity_block_info(bytes(packed), flags, plain_info)
    block_count = struct.unpack_from(">I", info, 16)[0]
    nodes_start = 20 + block_count * UNITYFS_BLOCK.size
    if block_count < PREVIEW_LZMA_MIN_BLOCKS or nodes_start + 4 > len(info):
        return None

    blocks = []
    output_size = 0
    for expected, encoded, block_flags in UNITYFS_BLOCK.iter_unpack(info[20:nodes_start]):
        block_end = payload_start + encoded
        output_size += expected
        if (block_flags not in (1, 0x41) or not 0 < expected <= 1024 * 1024
                or output_size > MAX_PREVIEW_HANDOFF_BYTES
                or encoded <= LZMA_PROPERTIES.size or block_end > payload_end):
            return None
        blocks.append((source[payload_start:block_end], expected))
        payload_start = block_end
    if payload_start != payload_end:
        return None

    node_count = struct.unpack_from(">I", info, nodes_start)[0]
    cursor = nodes_start + 4
    nodes = []
    for _ in range(node_count):
        offset, size, node_flags = UNITYFS_NODE.unpack_from(info, cursor)
        cursor += UNITYFS_NODE.size
        end = info.find(b"\0", cursor, cursor + 32767)
        if end < 0 or offset < 0 or size < 0 or offset + size > output_size:
            return None
        name = info[cursor:end].decode("utf-8", "surrogateescape")
        nodes.append((offset, size, node_flags, name))
        cursor = end + 1
    if cursor != len(info):
        return None
    return flags, info, blocks, nodes, output_size, start + len(info), payload_end


def _decode_parallel_preview_blocks(blocks, output_size: int, workers: int) -> bytearray:
    def decode(block):
        encoded, expected = block
        return _decode_preview_lzma(encoded, expected)

    payload = bytearray(output_size)
    offset = 0
    records = iter(blocks)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="unity-preview-lzma") as pool:
        while batch := list(islice(records, workers * 4)):
            for decoded in pool.map(decode, batch):
                end = offset + len(decoded)
                payload[offset:end] = decoded
                offset = end
    return payload


def _load_texture_preflight(data: bytes):
    """Collect the decoded payload in a request-local UnityFS reader."""
    if not data.startswith(b"UnityFS\0") or not hasattr(UnityPy, "Environment"):
        return UnityPy.load(data), None
    from UnityPy.enums import ArchiveFlagsOld
    from UnityPy.files import SerializedFile
    from UnityPy.files.BundleFile import BundleFile, DirectoryInfoFS
    from UnityPy.helpers import ImportHelper
    from UnityPy.streams import EndianBinaryReader

    class PreflightBundle(BundleFile):
        def read_files(self, reader, nodes):
            view = getattr(reader, "view", None)
            if not isinstance(view, memoryview) or any(
                node.offset < 0 or node.size < 0 or node.offset + node.size > len(view) for node in nodes
            ):
                return super().read_files(reader, nodes)

            # Parse each bounded slice without copying streams and serialized files out of the decoded payload.
            for node in nodes:
                node_reader = EndianBinaryReader(view[node.offset:node.offset + node.size],
                                                 offset=reader.BaseOffset + node.offset)
                file = ImportHelper.parse_file(node_reader, self, node.path, is_dependency=self.is_dependency)
                if self.environment and isinstance(file, (EndianBinaryReader, SerializedFile)):
                    self.environment.register_cab(node.path, file)
                file.flags = node.flags
                self.files[node.path] = file

        def read_fs(self, reader):
            position = reader.Position
            self.storage_info = None
            self.preflight_decoded_bytes = 0
            parallel = self.read_parallel_fs(reader, position)
            nodes, decoded = parallel if parallel is not None else super().read_fs(reader)
            self.handoff = None
            if self.version == 6 and not self._uses_block_alignment and self.decryptor is None:
                self.handoff = _uncompressed_preview_parts(
                    data, position, self.storage_info, getattr(decoded, "view", None), nodes,
                )
            self.storage_info = None
            return nodes, decoded

        def read_parallel_fs(self, reader, position):
            # Keep the existing parser for newer or aligned layouts. Only one
            # preview request may start a parallel decode pool at a time.
            if (self.version != 6 or self.parse_version() >= (2019, 4, 15)
                    or not _preview_lzma_lock.acquire(blocking=False)):
                return None
            try:
                layout = _parallel_preview_layout(data, position)
                if layout is None:
                    return None
                flags, info, blocks, nodes, output_size, offset, payload_end = layout
                workers = _preview_lzma_workers(len(blocks), output_size)
                if workers <= 1:
                    return None
                decoded = _decode_parallel_preview_blocks(blocks, output_size, workers)
            except (ValueError, struct.error, lzma.LZMAError, RuntimeError) as error:
                _logger.debug("Using the standard UnityFS preview decoder: %s", error)
                return None
            finally:
                _preview_lzma_lock.release()
            self.storage_info = info
            self.dataflags = ArchiveFlagsOld(flags)
            self._block_info_flags = UNITYFS_BLOCK.unpack_from(info, 20)[2]
            reader.Position = payload_end
            return [DirectoryInfoFS(*node) for node in nodes], EndianBinaryReader(decoded, offset=offset)

        def decompress_data(self, compressed_data, uncompressed_size, flags, index=0):
            self.preflight_decoded_bytes += uncompressed_size
            if self.preflight_decoded_bytes > MAX_TEXTURE_PREFLIGHT_DECODED_BYTES:
                limit_mib = MAX_TEXTURE_PREFLIGHT_DECODED_BYTES // (1024 * 1024)
                raise PreviewTextureCompatibilityError(f"UnityFS 展开数据超过 {limit_mib} MiB 贴图预检上限")
            decoded = super().decompress_data(compressed_data, uncompressed_size, flags, index)
            if self.storage_info is None:
                self.storage_info = decoded
            return decoded

    environment = UnityPy.Environment()
    try:
        bundle = PreflightBundle(EndianBinaryReader(data), environment, name="preview")
    except (AttributeError, TypeError):
        return UnityPy.load(data), None
    environment.files[bundle.name] = environment.file = bundle
    handoff, bundle.handoff = getattr(bundle, "handoff", None), None
    return environment, handoff


def _write_uncompressed_preview(path: Path, parts) -> bool:
    try:
        if shutil.disk_usage(path.parent).free < sum(len(part) for part in parts) + MAX_PREVIEW_HANDOFF_BYTES:
            return False

        def write(output):
            for part in parts:
                output.write(part)

        _replace_preview_bundle(path, write)
        return True
    except OSError as error:
        _logger.debug("Unable to reuse decoded Unity preview data: %s", error)
        return False


def _repair_preview_texture_mips(path: Path) -> tuple[int, bool]:
    """Return the number of repairs and whether an uncompressed copy was written."""
    if UnityPy is None or path.stat().st_size > MAX_TEXTURE_REPAIR_BUNDLE_BYTES:
        return 0, False
    with path.open("rb") as source:
        if source.read(8) != b"UnityFS\0":
            return 0, False
        source.seek(0)
        environment, handoff = _load_texture_preflight(source.read())
    bundle = environment.file
    count = 0
    converted_bytes = 0
    for obj in environment.objects:
        if obj.type.name != "Texture2D" or obj.assets_file.parent is not bundle:
            continue
        try:
            texture = obj.read_typetree()
        except Exception as error:
            if converted_bytes:
                raise PreviewTextureCompatibilityError("无法完成含不兼容 BC7 贴图的资源预检") from error
            raise
        if (texture.get("m_TextureFormat") == 25 and texture.get("m_TextureDimension") == 2
                and (texture["m_Width"] % 4 or texture["m_Height"] % 4)):
            try:
                converted_bytes += _convert_misaligned_bc7(
                    obj, texture, bundle.files, MAX_BC7_RGBA_BYTES - converted_bytes,
                )
            except Exception as error:
                raise PreviewTextureCompatibilityError(
                    f"无法转换 {texture['m_Width']}×{texture['m_Height']} BC7 贴图「{texture.get('m_Name', '')}」"
                ) from error
            count += 1
            continue
        if texture.get("m_MipCount") != 0 or not _single_mip_size(texture, bundle.files):
            continue
        original = obj.get_raw_data()
        texture["m_MipCount"] = 1
        repaired = obj.save_typetree(texture)
        first_change = next((offset for offset, (old, new) in enumerate(zip(original, repaired)) if old != new), None)
        if (len(original) != len(repaired) or first_change is None
                or original[first_change + 1:] != repaired[first_change + 1:]):
            obj.set_raw_data(original)
            continue
        count += 1
    if count:
        try:
            # Reuse the uncompressed handoff when the repaired file still fits.
            if handoff is not None:
                data = bundle.save(packer="none")
                if len(data) <= MAX_PREVIEW_HANDOFF_BYTES and _write_uncompressed_preview(path, (data,)):
                    return count, True
                del data
            data = bundle.save(packer="lz4")
            if len(data) > MAX_RESOURCE_BYTES:
                raise ValueError("修复后的预览资源超过 512 MiB")
            _replace_preview_bundle(path, lambda output: output.write(data))
        except Exception as error:
            if converted_bytes:
                raise PreviewTextureCompatibilityError("无法保存已转换 BC7 贴图的预览资源") from error
            raise
        return count, False
    return 0, handoff is not None and _write_uncompressed_preview(path, handoff)


def _replace_preview_bundle(path: Path, write) -> None:
    temporary = path.with_suffix(".preflight.tmp")
    try:
        with temporary.open("wb") as output:
            write(output)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _link_texture_cache_file(source: Path, target: Path, temporary: Path) -> bool:
    try:
        os.link(source, temporary)
        temporary.replace(target)
        return True
    except OSError:
        return False
    finally:
        temporary.unlink(missing_ok=True)


def _copy_texture_cache_payload(source, target: Path, count: int, size: int) -> bool:
    if not count and shutil.disk_usage(target.parent).free < size + MAX_PREVIEW_HANDOFF_BYTES:
        return False
    _replace_preview_bundle(target, lambda output: shutil.copyfileobj(source, output, COPY_CHUNK_BYTES))
    return True


def _read_texture_cache(entry: Path, target: Path) -> int | None:
    if entry.is_symlink():
        return None
    migrate_payload = False
    try:
        with entry.open("rb") as source:
            header = source.read(TEXTURE_CACHE_HEADER.size)
            if len(header) != TEXTURE_CACHE_HEADER.size:
                return None
            count, size = TEXTURE_CACHE_HEADER.unpack(header)
            file_size = os.fstat(source.fileno()).st_size
            if ((count and not size) or size > MAX_RESOURCE_BYTES
                    or (not count and size > MAX_PREVIEW_HANDOFF_BYTES)
                    or file_size not in (TEXTURE_CACHE_HEADER.size, TEXTURE_CACHE_HEADER.size + size)):
                return None
            if size and file_size != TEXTURE_CACHE_HEADER.size:
                if source.read(8) != b"UnityFS\0":
                    return None
                source.seek(TEXTURE_CACHE_HEADER.size)
                migrate_payload = _copy_texture_cache_payload(source, target, count, size)
            elif size:
                payload = entry.with_suffix(".unity3d")
                payload_info = payload.stat(follow_symlinks=False)
                if not stat.S_ISREG(payload_info.st_mode) or payload_info.st_size != size:
                    return None
                with payload.open("rb") as cached_bundle:
                    if cached_bundle.read(8) != b"UnityFS\0":
                        return None
                    if not _link_texture_cache_file(payload, target, target.with_suffix(".link.tmp")):
                        cached_bundle.seek(0)
                        _copy_texture_cache_payload(cached_bundle, target, count, size)
    except OSError:
        return None
    try:
        if migrate_payload:
            _write_texture_cache(entry, target, count, expanded=not count)
        os.utime(entry, None)
    except OSError:
        pass
    return count


def _trim_texture_cache(cache: Path) -> None:
    entries = {}
    for entry in cache.iterdir():
        if not re.fullmatch(r"[a-f0-9]{64}\.(cache|unity3d)", entry.name):
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except FileNotFoundError:
            continue
        if stat.S_ISREG(info.st_mode):
            entries.setdefault(entry.stem, {})[entry.suffix] = (entry, info)
    total = sum(info.st_size for group in entries.values() for _, info in group.values())
    remaining = len(entries)

    def last_used(group):
        _, info = group.get(".cache") or group[".unity3d"]
        return info.st_mtime_ns

    for group in sorted(entries.values(), key=last_used):
        if total <= TEXTURE_CACHE_MAX_BYTES and remaining <= TEXTURE_CACHE_MAX_ENTRIES:
            break
        for suffix in (".unity3d", ".cache"):
            if suffix not in group:
                continue
            entry, info = group[suffix]
            try:
                entry.unlink(missing_ok=True)
            except OSError:
                break
            total -= info.st_size
        else:
            remaining -= 1


def _write_texture_cache(entry: Path, target: Path, count: int, expanded: bool) -> None:
    size = target.stat().st_size if count or expanded else 0
    if size + TEXTURE_CACHE_HEADER.size > TEXTURE_CACHE_MAX_BYTES:
        return
    temporary = target.with_suffix(".cache.tmp")
    payload_temp = target.with_suffix(".payload.tmp")
    try:
        entry.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_bytes(TEXTURE_CACHE_HEADER.pack(count, size))
        payload = entry.with_suffix(".unity3d")
        if size:
            if not _link_texture_cache_file(target, payload, payload_temp):
                if expanded and shutil.disk_usage(entry.parent).free < size + MAX_PREVIEW_HANDOFF_BYTES:
                    return
                shutil.copyfile(target, payload_temp)
                payload_temp.replace(payload)
        temporary.replace(entry)
        if not size:
            payload.unlink(missing_ok=True)
        _trim_texture_cache(entry.parent)
    finally:
        temporary.unlink(missing_ok=True)
        payload_temp.unlink(missing_ok=True)


def _preflight_texture_bundle(cache: Path, target: Path, digest: str) -> tuple[int, bool]:
    identity = json.dumps([TEXTURE_PREFLIGHT_VERSION, digest], separators=(",", ":"))
    entry = cache / (hashlib.sha256(identity.encode("utf-8")).hexdigest() + ".cache")
    with _texture_cache_lock:
        cached = _read_texture_cache(entry, target)
    if cached is not None:
        return cached, True
    count, expanded = _repair_preview_texture_mips(target)
    try:
        with _texture_cache_lock:
            _write_texture_cache(entry, target, count, expanded)
    except OSError as error:
        _logger.debug("Unable to write preview texture cache: %s", error)
    return count, False


def _reference(value: str) -> str:
    value = str(value or "").strip().replace("\\", "/")
    if not value or value == "0":
        return ""
    parts = PurePosixPath(value).parts
    if value.startswith("/") or any(p in {"..", "."} or ":" in p for p in parts):
        raise ValueError("资源路径必须位于 abdata 中")
    return value if value.lower().startswith("abdata/") else "abdata/" + value


@contextmanager
def _open_resource(reference: str, archive: zipfile.ZipFile | None, game: Path):
    reference = _reference(reference)
    if archive:
        matches = [i for i in archive.infolist() if i.filename.replace("\\", "/").casefold() == reference.casefold()]
        if len(matches) > 1:
            raise ValueError(f"资源路径存在大小写歧义：{reference}")
        if matches:
            if matches[0].file_size > MAX_RESOURCE_BYTES:
                raise ValueError("单个预览资源超过 512 MiB")
            with archive.open(matches[0]) as stream:
                yield stream
            return
    with _game_resource_path(game, reference).open("rb") as stream:
        yield stream


def _csv_context(data: bytes, item_id: str) -> dict:
    for encoding in ("utf-8-sig", "cp932", "gb18030"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("无法读取物品 CSV 编码")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header_index = next((i for i, row in enumerate(rows) if {"ID", "MainAB", "MainData"} <= {c.strip() for c in row}), None)
    if header_index is None:
        return {}
    header = [c.strip() for c in rows[header_index]]
    selected = [dict(zip(header, row)) for row in rows[header_index + 1:] if row and row[0].strip() == str(item_id)]
    if len(selected) != 1:
        raise ValueError("物品 CSV 行缺失或存在重复 ID，请重新建库")
    return {k: v.strip() for k, v in selected[0].items()}


def _heel_vector(element: ET.Element | None, attr: str, default: float = 0) -> dict[str, float]:
    values = element.get(attr, "").split(",", 3)[:3] if element is not None else []
    try:
        x, y, z = map(float, values)
        if all(abs(value) <= 3.4028234663852886e38 for value in (x, y, z)):
            return {"x": x, "y": y, "z": z}
    except (ValueError, OverflowError):
        pass
    return dict.fromkeys(("x", "y", "z"), default)


def _heel_joint(element: ET.Element | None) -> dict:
    # An absent joint keeps the zero-valued fields used by HS2 Next.
    if element is None:
        return {}
    roll = element.find("roll")
    return {
        "fixedRotation": "fixed" in element.attrib,
        "move": _heel_vector(element.find("move"), "vec"),
        "scale": _heel_vector(element.find("scale"), "vec", 1),
        "roll": _heel_vector(roll, "vec"),
        "rollMin": _heel_vector(roll, "min"),
        "rollMax": _heel_vector(roll, "max"),
    }


def _heel_id(value: str) -> int | None:
    value = value.strip()
    if re.fullmatch(r"[+-]?[0-9]+", value):
        try:
            number = int(value)
        except ValueError:
            return None
        if -(2**31) <= number < 2**31:
            return number
    return None


def _shoe_heel_pose(archive: zipfile.ZipFile, item_id: str) -> dict | None:
    try:
        with archive.open("manifest.xml") as manifest:
            root = ET.parse(manifest).getroot()
    except (*ZIPMOD_MEMBER_READ_ERRORS, ET.ParseError, LookupError, ValueError):
        return None
    data = root.find("AI_HeelsData")
    if data is None or not (root.findtext("guid") or "").strip():
        return None

    # Registration is scoped to the archive, including shoe rows outside the active index.
    shoe_ids = set()
    for member in archive.infolist():
        path = member.filename.replace("\\", "/")
        name = path.casefold()
        if not (name.startswith("abdata/list/") and name.endswith(".csv") and member.file_size <= MAX_RESOURCE_BYTES):
            continue
        try:
            rows = read_items_from_csv(path, archive.read(member))
        except ZIPMOD_MEMBER_READ_ERRORS:
            continue
        shoe_ids.update(value for row in rows if row.kind == FEMALE_SHOE_KIND
                        and (value := _heel_id(row.item_id)) is not None)

    selected = _heel_id(item_id)
    registered = set()
    for heel in data.findall("heel"):
        local_id = _heel_id(heel.get("id", "-1"))
        if local_id is None:
            break
        if local_id < 0:
            continue
        # HS2 Next stops registration at the first unknown or repeated shoe ID.
        if local_id not in shoe_ids or local_id in registered:
            break
        if local_id == selected:
            return {
                "enabled": True,
                "rootHeight": _heel_vector(heel.find("root"), "vec")["y"],
                "ankle": _heel_joint(heel.find("foot01")),
                "foot": _heel_joint(heel.find("foot02")),
                "toes": _heel_joint(heel.find("toes01")),
            }
        registered.add(local_id)
    return None


def _game_resource_path(game: Path, reference: str) -> Path:
    root = (game / "abdata").resolve()
    source = (game / _reference(reference)).resolve()
    if root not in source.parents or not source.is_file():
        raise FileNotFoundError(f"找不到资源：{reference}")
    if source.stat().st_size > MAX_RESOURCE_BYTES:
        raise ValueError("单个预览资源超过 512 MiB")
    return source


@lru_cache(maxsize=64)
def _list_material_rows(path: Path, signature: tuple[int, int], category: str) -> tuple:
    if UnityPy is None:
        return ()
    rows = []
    for obj in UnityPy.load(str(path)).objects:
        if obj.type.name != "TextAsset":
            continue
        payload = _decode_list_payload(_read_text_asset(obj) or b"")
        if payload and _text(payload.get("categoryNo")) == category:
            for raw in _payload_rows(payload):
                fields = _row_fields(payload["lstKey"], raw)
                rows.append((_text(payload.get("filePath")), {key: _text(value) for key, value in fields.items()}))
    return tuple(rows)


def _game_list_rows(path: Path, category: str) -> tuple:
    stat = path.stat()
    return _list_material_rows(path, (stat.st_mtime_ns, stat.st_size), category)


def _builtin_item_context(game: Path, item: dict, kind: str) -> dict:
    if not item.get("source_path") or not item.get("source_asset"):
        return {}
    path = _game_resource_path(game, item["source_path"])
    rows = [fields for source, fields in _game_list_rows(path, kind)
            if source == item["source_asset"] and fields.get("ID") == str(item["item_id"])
            and fields.get("MainData") == item["main_data"]]
    return rows[0] if len(rows) == 1 else {}


def _clothes_patterns(game: Path) -> list[dict]:
    patterns = {}
    for entry in sorted((game / "abdata/list/characustom").glob("[0-9][0-9].unity3d")):
        try:
            source = _game_resource_path(game, entry.relative_to(game).as_posix())
            rows = _game_list_rows(source, "348")
        except Exception as error:
            _logger.info("Clothing pattern list unavailable at %s: %s", entry, error)
            continue
        for _, fields in rows:
            identifier = fields.get("ID", "")
            if not re.fullmatch(r"[0-9]{1,10}", identifier) or not 0 < int(identifier) <= 2147483647:
                continue
            pattern_id = int(identifier)
            patterns[pattern_id] = None if pattern_id in patterns else fields

    resolved = {}
    catalog = []
    for pattern_id, fields in patterns.items():
        if fields is None:
            continue
        texture = fields.get("MainTex", "")
        reference = fields.get("MainTexAB", "")
        if texture in {"", "0"} or not reference.lower().endswith(".unity3d"):
            continue
        if reference not in resolved:
            try:
                resolved[reference] = str(_game_resource_path(game, reference))
            except (OSError, ValueError):
                resolved[reference] = ""
        if resolved[reference]:
            catalog.append({"id": pattern_id, "bundlePath": resolved[reference], "texture": texture})
    return catalog


def prepare_unity_item_preview(item_id: int | str, pose_id: int | str = "", db_path: Path = DEFAULT_DB_PATH) -> dict:
    session = None
    archive = None
    pose_archive = None
    try:
        pose_id = str(pose_id or "").strip()
        pose_item = None
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            conn.row_factory = sqlite3.Row
            row = _load_item_for_preview(item_id, conn)
            if row is None:
                raise ValueError("物品不存在")
            item = dict(row)
            kind = str(item.get("kind") or item.get("category_no") or "")
            clothes = kind in CLOTHING_KINDS
            builtin = item["source_type"] == "builtin"
            game = Path(item["game_dir"]) if builtin else resolve_game_dir_from_zipmod(
                item["file_path"], item["relative_path"], conn=conn
            )
            if pose_id:
                if not clothes:
                    raise ValueError("只有服装预览支持切换姿势")
                if pose_id.casefold() != "tpose":
                    pose_row = _load_item_for_preview(pose_id, conn)
                    if pose_row is None:
                        raise ValueError("姿势物品不存在")
                    pose_item = dict(pose_row)
                    if str(pose_item.get("kind") or pose_item.get("category_no") or "") != "501":
                        raise ValueError("所选物品不是女性姿势")
                    pose_builtin = pose_item["source_type"] == "builtin"
                    pose_game = Path(pose_item["game_dir"]) if pose_builtin else resolve_game_dir_from_zipmod(
                        pose_item["file_path"], pose_item["relative_path"], conn=conn
                    )
        asset = str(item.get("main_data") or "").strip()
        if not asset or asset == "0":
            raise ValueError("该物品没有可预览的 MainData")
        if not builtin:
            archive = zipfile.ZipFile(item["file_path"])
        if pose_item and not pose_builtin:
            pose_archive = zipfile.ZipFile(pose_item["file_path"])
        runtime = runtime_root()
        session = runtime / "model_previews" / "unity" / uuid.uuid4().hex
        session.mkdir(parents=True)
        prepared = {}
        reusable_bundle_keys = {}
        warnings = []
        repaired_textures = 0
        preflight = {"checkedBundles": 0, "cacheHits": 0}

        def extract(reference: str, check_textures: bool = False, game_only: bool = False) -> str:
            nonlocal repaired_textures
            reference = _reference(reference)
            key = reference.casefold(), game_only
            if key not in prepared:
                target = session / f"{len(prepared):03d}-{PurePosixPath(reference).name}"
                digest = None
                try:
                    with _open_resource(reference, None if game_only else archive, game) as source, target.open("wb") as output:
                        remaining = MAX_RESOURCE_BYTES
                        while chunk := source.read(min(COPY_CHUNK_BYTES, remaining + 1)):
                            if remaining == MAX_RESOURCE_BYTES and check_textures and UnityPy is not None and chunk.startswith(b"UnityFS\0"):
                                digest = hashlib.sha256()
                            remaining -= len(chunk)
                            if remaining < 0:
                                raise ValueError("单个预览资源超过 512 MiB")
                            if MAX_RESOURCE_BYTES - remaining > MAX_TEXTURE_REPAIR_BUNDLE_BYTES:
                                digest = None
                            if digest is not None:
                                digest.update(chunk)
                            output.write(chunk)
                except Exception:
                    target.unlink(missing_ok=True)
                    raise
                if digest is not None:
                    try:
                        source_digest = digest.hexdigest()
                        count, hit = _preflight_texture_bundle(runtime / "unity_texture_preflight", target, source_digest)
                        repaired_textures += count
                        preflight["cacheHits" if hit else "checkedBundles"] += 1
                        info = target.stat()
                        if info.st_nlink > 1 and info.st_ino and info.st_size <= MAX_PREVIEW_HANDOFF_BYTES:
                            # The cache publishes new files by replacement. Hard links from later
                            # requests retain this identity while a regenerated cache gets a new one.
                            reusable_bundle_keys[str(target)] = (
                                f"{source_digest}:{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"
                            )
                    except PreviewTextureCompatibilityError as error:
                        _logger.warning("Unity texture compatibility failure in %s: %s (%s)",
                                        reference, error, error.__cause__ or error)
                        target.unlink(missing_ok=True)
                        raise
                    except Exception as error:
                        _logger.warning("Unity texture preflight failed for %s: %s", reference, error)
                        warnings.append(f"预览贴图预检失败，使用未修改的资源副本：{reference}")
                prepared[key] = str(target)
            return prepared[key]

        main_ref = normalize_abdata_path(str(item.get("main_manifest") or ""), str(item.get("main_ab") or ""))
        if not main_ref.lower().endswith(".unity3d"):
            raise ValueError("该物品没有可预览的 Unity3D 资源")
        context = {}
        csv_path = str(item.get("csv_path") or "")
        if archive and csv_path.lower().endswith(".csv"):
            with _open_resource(csv_path, archive, game) as source:
                csv_data = source.read(MAX_RESOURCE_BYTES + 1)
            if len(csv_data) > MAX_RESOURCE_BYTES:
                raise ValueError("单个预览资源超过 512 MiB")
            context = _csv_context(csv_data, str(item["item_id"]))
        hair = kind in {"300", "301", "302", "303"}
        pose = kind == "501"
        if pose and not builtin and not context:
            raise ValueError("无法读取女性姿势的 CSV 登记")
        if builtin and (clothes or hair or pose):
            try:
                context = _builtin_item_context(game, item, kind)
            except Exception as error:
                _logger.info("Builtin preview list unavailable: %s", error)
        hair_weights = context.get("Weights") if hair else None
        if builtin and hair:
            # Built-in hair keeps the prefab's material setup. Only its rigging is read from the list.
            context = {}
        check_textures = clothes or hair
        main = extract(main_ref, check_textures=check_textures)
        pose_request = {}
        if pose_id.casefold() == "tpose":
            pose_request = {"poseTpose": True, "poseClip": "tpose"}
        if pose_item:
            pose_ref = normalize_abdata_path(
                str(pose_item.get("main_manifest") or ""), str(pose_item.get("main_ab") or "")
            )
            if not pose_ref.lower().endswith(".unity3d"):
                raise ValueError("该姿势没有可预览的 Unity3D 资源")
            if pose_builtin:
                pose_bundle = str(_game_resource_path(pose_game, pose_ref))
            else:
                pose_target = session / ("pose-000-" + PurePosixPath(pose_ref).name)
                with _open_resource(pose_ref, pose_archive, pose_game) as source, pose_target.open("wb") as output:
                    remaining = MAX_RESOURCE_BYTES
                    while chunk := source.read(min(COPY_CHUNK_BYTES, remaining + 1)):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise ValueError("单个姿势资源超过 512 MiB")
                        output.write(chunk)
                pose_bundle = str(pose_target)
            pose_context = {}
            pose_csv = str(pose_item.get("csv_path") or "")
            if pose_archive and pose_csv.lower().endswith(".csv"):
                with _open_resource(pose_csv, pose_archive, pose_game) as source:
                    pose_csv_data = source.read(MAX_RESOURCE_BYTES + 1)
                if len(pose_csv_data) > MAX_RESOURCE_BYTES:
                    raise ValueError("单个姿势登记资源超过 512 MiB")
                pose_context = _csv_context(pose_csv_data, str(pose_item["item_id"]))
            if pose_builtin:
                try:
                    pose_context = _builtin_item_context(pose_game, pose_item, "501")
                except Exception as error:
                    _logger.info("Builtin pose list unavailable: %s", error)
            pose_asset = str(pose_item.get("main_data") or "").strip()
            if not pose_asset or pose_asset == "0":
                raise ValueError("该姿势没有可用的控制器")
            pose_request = {
                "poseBundlePath": pose_bundle,
                "poseAssetName": pose_asset,
                "poseClip": pose_context.get("Clip", ""),
            }
        dependencies = []
        tex_ab = str(context.get("TexAB") or item.get("tex_ab") or "").strip()
        if tex_ab not in {"", "0"}:
            try:
                if not is_unity3d_path(tex_ab):
                    raise ValueError("需要 .unity3d 资源包路径")
                tex_ref = _reference(tex_ab)
                if tex_ref.casefold() != _reference(main_ref).casefold():
                    dependencies.append(extract(tex_ref, check_textures=check_textures))
            except (*ZIPMOD_MEMBER_READ_ERRORS, ValueError, PreviewTextureCompatibilityError) as error:
                warnings.append(f"已跳过外部贴图包 {tex_ab}（{error}）")
        request = {
            "schemaVersion": 1, "bundlePath": main, "assetName": asset,
            "reportPath": str(session / "report.json"),
        }
        if pose_request:
            request.update(pose_request)
        if clothes and not dependencies and main in reusable_bundle_keys:
            request["mainBundleReuseKey"] = reusable_bundle_keys[main]
        if pose:
            request["femalePose"] = True
            request["poseState"] = context.get("Clip", "")
        if clothes or hair or pose:
            for field, path in (
                ("mannequinFaceBundle", "chara/30/fo_head_30.unity3d"),
                ("mannequinBodyBundle", "chara/mm_base.unity3d"),
            ):
                try:
                    request[field] = str(_game_resource_path(game, path))
                except (OSError, ValueError):
                    pass
        if clothes or pose:
            try:
                request["mannequinHairShaderBundle"] = str(_game_resource_path(game, "chara/hair_shader_mat.unity3d"))
            except (OSError, ValueError):
                pass
        if clothes:
            request["clothingKind"] = int(kind)
            if archive and kind == FEMALE_SHOE_KIND:
                heel_pose = _shoe_heel_pose(archive, str(item["item_id"]))
                if heel_pose is not None:
                    request["heelPose"] = heel_pose
            groups = [
                {"mainTexture": main_tex, "maskTexture": mask_tex}
                if main_tex not in {"", "0"} and mask_tex not in {"", "0"} else {}
                for main_tex, mask_tex in (
                    (context.get(main_key, ""), context.get(mask_key, ""))
                    for main_key, mask_key in CLOTHES_TEXTURE_KEYS
                )
            ]
            if any(groups):
                try:
                    compositor = extract("chara/mm_base.unity3d", game_only=True)
                except (OSError, ValueError) as error:
                    _logger.info("Clothing color compositor unavailable: %s", error)
                else:
                    request["hs2"] = {
                        "clothesCompositorPath": compositor, "clothesTextures": groups,
                        "clothesPatterns": _clothes_patterns(game),
                    }
        if hair:
            request["hairKind"] = int(kind)
            if hair_weights in {"1", "2"}:
                request["hairWeights"] = int(hair_weights)
        if hair and not builtin:
            request["hs2"] = {
                "allowPrefabTextureFallback": True,
                "hairTexture": context.get("TexD") or context.get("TexC") or "",
                "hairShaderMaterial": "hair_dithering",
            }
            try:
                dependencies.append(extract("chara/hair_shader_mat.unity3d"))
            except FileNotFoundError as error:
                warnings.append(str(error))
            if not context:
                warnings.append("未取得 CSV 材质上下文，使用 prefab 默认材质参数")
        request["dependencies"] = list(dict.fromkeys(dependencies))
        request_path = session / "request.json"
        request_path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "requestPath": str(request_path), "warnings": warnings,
                "repairedTextures": repaired_textures, "texturePreflight": preflight}
    except Exception as error:
        if session:
            shutil.rmtree(session, ignore_errors=True)
        return {"ok": False, "error": str(error)}
    finally:
        if archive:
            archive.close()
        if pose_archive:
            pose_archive.close()


@lru_cache(maxsize=512)
def _pose_csv_row(zip_path: Path, csv_path: str, item_id: str) -> dict:
    with zipfile.ZipFile(zip_path) as archive:
        with _open_resource(csv_path, archive, zip_path.parent) as source:
            data = source.read(MAX_RESOURCE_BYTES + 1)
    if len(data) > MAX_RESOURCE_BYTES:
        raise ValueError("姿势登记资源超过 512 MiB")
    return _csv_context(data, item_id)


def _pose_bundle_cache(zip_path: Path, member: str) -> Path:
    digest = hashlib.sha256(
        f"{zip_path.resolve()}|{zip_path.stat().st_size}|{zip_path.stat().st_mtime_ns}|{member}".encode()
    ).hexdigest()
    cache = runtime_root() / "pose_cache" / f"{digest}.unity3d"
    if cache.is_file():
        return cache
    cache.parent.mkdir(parents=True, exist_ok=True)
    target = cache.with_suffix(".tmp")
    with zipfile.ZipFile(zip_path) as archive, archive.open(member) as source, target.open("wb") as output:
        shutil.copyfileobj(source, output, COPY_CHUNK_BYTES)
    target.replace(cache)
    return cache


def list_unity_poses(db_path: Path = DEFAULT_DB_PATH) -> dict:
    """Return one row per distinct body pose, ordered for the compact picker."""
    try:
        game_dir = ""
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            metadata = conn.execute(
                "SELECT value FROM database_metadata WHERE key = 'mod_index_game_dir'"
            ).fetchone()
            if metadata and metadata[0]:
                game_dir = str(Path(metadata[0]))
        result = list_mod_items(
            db_path=db_path, kind="501", source="all", limit=1000,
            include_total=False, game_dir=Path(game_dir) if game_dir else None
        )
        rows = result.get("rows") or []
        with sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True) as conn:
            zipmod_paths = {}
            builtin = []
            mods = []
            for row in rows:
                source = str(row.get("source_type") or "mod")
                item_id = str(row.get("item_id") or "")
                pose_id = f"builtin:{row['id']}" if source == "builtin" else str(row.get("id"))
                if source == "builtin" and str(row.get("id")) == "460":
                    continue
                if source == "builtin":
                    game = Path(str(row.get("game_dir") or game_dir))
                    context = _builtin_item_context(game, row, "501")
                    reference = normalize_abdata_path(
                        str(row.get("main_manifest") or ""), str(row.get("main_ab") or "")
                    )
                    spec = {
                        "poseId": pose_id,
                        "label": str(row.get("name") or "").strip() or "姿势",
                        "source": "builtin",
                        "sourceLabel": "本体",
                        "poseBundlePath": str(_game_resource_path(game, reference)),
                        "poseAssetName": str(row.get("main_data") or "").strip(),
                        "poseClip": str(context.get("Clip") or "").strip(),
                    }
                    builtin.append(spec)
                else:
                    zipmod_id = row.get("zipmod_id")
                    if zipmod_id not in zipmod_paths:
                        found = conn.execute(
                            "SELECT file_path FROM zipmods WHERE id = ?", (zipmod_id,)
                        ).fetchone()
                        zipmod_paths[zipmod_id] = Path(found[0]) if found and found[0] else None
                    zip_path = zipmod_paths[zipmod_id]
                    if zip_path is None or not zip_path.is_file():
                        continue
                    context = _pose_csv_row(zip_path, str(row.get("csv_path") or ""), item_id)
                    reference = normalize_abdata_path(
                        str(row.get("main_manifest") or ""), str(row.get("main_ab") or "")
                    )
                    spec = {
                        "poseId": pose_id,
                        "label": str(row.get("name") or "").strip() or "姿势",
                        "source": "mod",
                        "sourceLabel": "模组",
                        "poseBundlePath": str(_pose_bundle_cache(zip_path, reference)),
                        "poseAssetName": str(row.get("main_data") or "").strip(),
                        "poseClip": str(context.get("Clip") or "").strip(),
                    }
                    mods.append(spec)
        builtin.sort(key=lambda item: int(item["poseId"].split(":", 1)[1]))
        mods.sort(key=lambda item: (item["label"], item["poseId"]))
        output = []
        seen = set()
        for spec in builtin + mods:
            fingerprint = POSE_SIGNATURES.get(spec["poseId"])
            if not fingerprint:
                # Without a rendered fingerprint, collapse clips that share the same
                # controller/state and keep same-name/different-action entries apart.
                fingerprint = f"{spec['source']}|{spec['poseAssetName']}|{spec['poseClip']}"
            if fingerprint == DEFAULT_POSE_FINGERPRINT:
                # Expression-only entries render the untouched default body.
                continue
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            output.append(spec)
        output.insert(0, {
            "poseId": "tpose",
            "label": "双臂平伸",
            "source": "builtin",
            "sourceLabel": "本体",
            "poseBundlePath": "",
            "poseAssetName": "",
            "poseClip": "tpose",
            "poseTpose": True,
        })
        return {"ok": True, "rows": output}
    except Exception as error:
        return {"ok": False, "error": str(error), "rows": []}
