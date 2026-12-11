from __future__ import annotations

import csv
import copy
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import sqlite3
import sys
import struct
import tempfile
import threading
import time
import uuid
import zipfile
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import quote
import xml.etree.ElementTree as ET

from star_manager.core.card_parser import UNCENSOR_RESOURCE_FIELDS
from star_manager.core.runtime_paths import runtime_root
from star_manager.services.mod_database_core import (
    CsvItem,
    DEFAULT_DB_PATH,
    DEFAULT_THUMBNAIL_DIR,
    MOD_INDEX_GAME_DIR,
    ManifestData,
    STUDIO_ITEM_KIND,
    ThumbnailResult,
    Unity3dProvider,
    Unity3dStatus,
    VENDOR_DIR,
    ZipmodCandidate,
    get_database_metadata,
    init_db,
    parse_mod_types,
    resolve_game_dir_from_zipmod,
    timestamp_to_utc,
    utc_now,
)
from star_manager.services.trash import move_to_trash
from star_manager.services.remote_mod_index import normalize_guid
from star_manager.services.pending_deletes import (
    enqueue_pending_delete,
    acquire_retry_lock,
    is_transient_file_lock_error,
    list_pending_deletes,
    remove_pending_delete,
    release_retry_lock,
    update_pending_delete,
)

if VENDOR_DIR.exists():
    sys.path.insert(0, str(VENDOR_DIR))

try:
    import UnityPy  # type: ignore
except ImportError:
    UnityPy = None  # type: ignore


ZIPMOD_READ_ERRORS = (
    OSError,
    RuntimeError,
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    EOFError,
    zlib.error,
)
ZIPMOD_MEMBER_READ_ERRORS = ZIPMOD_READ_ERRORS + (KeyError, NotImplementedError)
ZIPMOD_THUMBNAIL_TASK_ERRORS = ZIPMOD_MEMBER_READ_ERRORS + (ValueError,)

THUMBNAIL_PROFILE_LOG_PATH = runtime_root() / "thumbnail_profile.log"
THUMBNAIL_PROFILE_DETAILED_PATH = runtime_root() / "thumbnail_profile.jsonl"
_THUMBNAIL_PROFILE_LOCK = threading.Lock()
_THUMBNAIL_PROFILE_CURRENT_PATH = THUMBNAIL_PROFILE_LOG_PATH
_THUMBNAIL_PROFILE_RUN_ID = ""
_THUMBNAIL_PROFILE_SEQUENCE = 0

KPLUG_MAP_CSV_PATH = "abdata/studio/info/kplug/map_kplug.csv"
MAP_SCENE_KIND = "__map_scene__"
GAME_MAP_SCENE_KIND = "__game_map_scene__"
DUAL_MAP_SCENE_KIND = "__game_studio_map_scene__"
GAME_MAPINFO_PREFIX = "abdata/map/list/mapinfo/"
STUDIO_ITEM_GROUP_PATTERN = re.compile(r"^abdata/studio/info/(?:[^/]+/)+itemgroup_[^/]+\.csv$", re.IGNORECASE)
STUDIO_ITEM_CATEGORY_PATTERN = re.compile(r"^abdata/studio/info/(?:[^/]+/)+itemcategory_[^/]+\.csv$", re.IGNORECASE)
STUDIO_ITEM_LIST_PATTERN = re.compile(r"^abdata/studio/info/(?:[^/]+/)+itemlist_[^/]+\.csv$", re.IGNORECASE)
STUDIO_CATEGORY_FILE_PATTERN = re.compile(
    r"^itemcategory_(?P<category>[^_]+)_(?P<group>[^.]+)\.csv$",
    re.IGNORECASE,
)

UNCOMPRESSED_UNITY3D_AVERAGE_SIZE_BYTES = 10 * 1024 * 1024

# Unity AssetBundle block compression values are stored in the low six bits
# of the UnityFS/UnityWeb archive flags.  Keep the persisted values stable so
# callers can distinguish a truly uncompressed bundle, LZMA, and LZ4 from
# formats that need a closer look.
UNITY3D_COMPRESSION_NONE = "none"
UNITY3D_COMPRESSION_LZMA = "lzma"
UNITY3D_COMPRESSION_LZ4 = "lz4"
UNITY3D_COMPRESSION_OTHER = "other"
UNITY3D_COMPRESSION_UNKNOWN = "unknown"

# Studio CSVs written by the game's native Japanese tooling use Japanese
# column names.  Keep these aliases local to the Studio adapter so ordinary
# character/custom CSV parsing retains its existing header contract.
STUDIO_HEADER_ALIASES = {
    "ID": ("ID", "ID编号", "管理番号", "グループ番号", "カテゴリー番号"),
    "BigCategory": ("BigCategory", "群组", "大きい項目"),
    "MidCategory": ("MidCategory", "群组层级", "中間項目"),
    "Name": ("Name", "显示名称", "名称"),
    "Manifest": ("Manifest", "显示", "マニフェスト"),
    "Bundle": ("Bundle", "路径", "assetBundlePath", "バンドルパス"),
    "Object": ("Object", "ID名称", "prefabPath", "ファイルパス"),
    "Child": ("Child", "子の接続先"),
}


def begin_thumbnail_profile(record: dict) -> Path:
    global _THUMBNAIL_PROFILE_CURRENT_PATH
    global _THUMBNAIL_PROFILE_RUN_ID
    global _THUMBNAIL_PROFILE_SEQUENCE

    run_id = str(record.get("run_id") or uuid.uuid4().hex)
    log_path = THUMBNAIL_PROFILE_DETAILED_PATH
    record = dict(record)
    record["run_id"] = run_id

    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with _THUMBNAIL_PROFILE_LOCK:
            _THUMBNAIL_PROFILE_CURRENT_PATH = log_path
            _THUMBNAIL_PROFILE_RUN_ID = run_id
            _THUMBNAIL_PROFILE_SEQUENCE = 0
            with log_path.open("w", encoding="utf-8") as log_file:
                log_file.write(
                    json.dumps(_thumbnail_profile_record(record), ensure_ascii=False, sort_keys=True)
                    + "\n"
                )
    except OSError:
        return log_path
    return log_path


def _thumbnail_profile_record(record: dict) -> dict:
    global _THUMBNAIL_PROFILE_SEQUENCE

    _THUMBNAIL_PROFILE_SEQUENCE += 1
    enriched = dict(record)
    enriched.setdefault("run_id", _THUMBNAIL_PROFILE_RUN_ID)
    enriched.setdefault("recorded_at", utc_now())
    enriched.setdefault("sequence", _THUMBNAIL_PROFILE_SEQUENCE)
    thread = threading.current_thread()
    enriched.setdefault("thread_name", thread.name)
    enriched.setdefault("thread_id", thread.ident)
    return enriched


def write_thumbnail_profile(record: dict) -> None:
    try:
        log_path = _THUMBNAIL_PROFILE_CURRENT_PATH
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with _THUMBNAIL_PROFILE_LOCK:
            with log_path.open("a", encoding="utf-8") as log_file:
                log_file.write(
                    json.dumps(_thumbnail_profile_record(record), ensure_ascii=False, sort_keys=True)
                    + "\n"
                )
    except OSError:
        return


def _replace_mod_items(
    conn: sqlite3.Connection,
    game_dir: Path,
    zipmod_id: int,
    candidate: ZipmodCandidate,
    thumbnail_dir: Path,
    now: str,
):
    from star_manager.services.mod_database import prepare_mod_items, replace_mod_items

    prepared = prepare_mod_items(
        game_dir,
        candidate,
        thumbnail_dir,
        load_unity3d_provider_index(conn),
    )
    return replace_mod_items(conn, zipmod_id, candidate, prepared, now)


def find_zipmods(
    game_dir: Path,
    progress_callback: Callable[[int], None] | None = None,
) -> list[Path]:
    mods_dir = game_dir / "mods"
    if not mods_dir.exists():
        return []
    paths: list[Path] = []
    for path in mods_dir.rglob("*.zipmod"):
        if not path.is_file():
            continue
        paths.append(path)
        if progress_callback is not None and (len(paths) == 1 or len(paths) % 100 == 0):
            progress_callback(len(paths))
    return sorted(paths)


def classify_manifest_mod_types(root: ET.Element) -> tuple[str, ...]:
    keys = {child.tag for child in root}
    types = []
    if "KK_UncensorSelector" in keys:
        types.append("uncensor")
    if keys.intersection({"MaterialEditor", "AI_MaterialEditor", "HS2_MaterialEditor"}):
        types.append("shader")
    return tuple(types) or ("normal",)


def is_studio_only_zipmod(zf: zipfile.ZipFile, names: set[str]) -> bool:
    paths = [normalize_zip_path(name).lower() for name in names]
    if not any(STUDIO_ITEM_LIST_PATTERN.match(path) or is_map_registration_csv(path) for path in paths):
        return False
    if any(path.startswith(GAME_MAPINFO_PREFIX) and path.endswith(".unity3d") for path in paths):
        return False

    has_registration = False
    for item in iter_open_zip_csv_items(zf):
        if item.parse_status != "ok" or item.kind not in {STUDIO_ITEM_KIND, MAP_SCENE_KIND}:
            return False
        if not item.main_ab or not item.main_data:
            return False
        has_registration = True
    return has_registration


def read_manifest(zipmod_path: Path) -> ManifestData:
    try:
        with zipfile.ZipFile(zipmod_path, "r") as zf:
            names = set(zf.namelist())
            if "manifest.xml" not in names:
                return ManifestData("", "", "", "", "missing_manifest", "manifest.xml not found", ())
            with zf.open("manifest.xml") as manifest_file:
                root = ET.parse(manifest_file).getroot()
            mod_types = classify_manifest_mod_types(root)
            if mod_types == ("normal",) and is_studio_only_zipmod(zf, names):
                mod_types = ("studio",)
    except ZIPMOD_READ_ERRORS as exc:
        if isinstance(exc, OSError) and not isinstance(exc, zipfile.BadZipFile):
            return ManifestData("", "", "", "", "invalid_manifest", str(exc), ())
        return ManifestData("", "", "", "", "read_error", f"bad zip file: {exc}", ())
    except ET.ParseError as exc:
        return ManifestData("", "", "", "", "invalid_manifest", str(exc), ())

    def text(name: str) -> str:
        element = root.find(name)
        return (element.text or "").strip() if element is not None else ""

    guid = text("guid")
    if not guid:
        return ManifestData("", text("name"), text("version"), text("author"), "invalid_manifest", "guid missing", mod_types)
    author = text("author")
    if not author:
        return ManifestData(guid, text("name"), text("version"), "", "ok", "", mod_types)
    return ManifestData(guid, text("name"), text("version"), author, "ok", "", mod_types)


def inspect_zipmod_archive(zipmod_path: Path) -> tuple[bool, str]:
    """Check whether an archive has the minimum standard zipmod layout."""
    try:
        with zipfile.ZipFile(zipmod_path, "r") as zf:
            members = zf.infolist()
            exact_names = {info.filename for info in members}
            normalized_names = {
                normalize_zip_path(info.filename).casefold()
                for info in members
                if not info.is_dir()
            }
            if "manifest.xml" not in exact_names:
                return False, "manifest.xml not found at the archive root"
            if not any(name.startswith("abdata/") for name in normalized_names):
                return False, "abdata content not found"
            with zf.open("manifest.xml") as manifest_file:
                root = ET.parse(manifest_file).getroot()
            if str(root.tag or "").strip().casefold() != "manifest":
                return False, "manifest.xml root element is not manifest"
    except ZIPMOD_READ_ERRORS as exc:
        if isinstance(exc, OSError) and not isinstance(exc, zipfile.BadZipFile):
            return False, str(exc)
        return False, f"bad zip file: {exc}"
    except ET.ParseError as exc:
        return False, str(exc)

    manifest = read_manifest(zipmod_path)
    if manifest.scan_status != "ok" or not manifest.guid:
        return False, manifest.scan_error or "manifest guid missing"
    return True, ""


def uncensor_entries_from_manifest(root: ET.Element) -> list[dict[str, str]]:
    entries = []
    for selector in root.findall("KK_UncensorSelector"):
        for entry in selector:
            if entry.tag not in UNCENSOR_RESOURCE_FIELDS:
                continue
            guid = (entry.findtext("guid") or "").strip()
            if guid:
                entries.append({
                    "role": entry.tag,
                    "guid": guid,
                    "name": (entry.findtext("displayName") or "").strip(),
                })
    return entries


def _manifest_fields_from_root(root: ET.Element) -> list[dict[str, str]]:
    fields: list[dict[str, str]] = []
    seen: set[str] = set()
    for child in list(root):
        if not isinstance(child.tag, str):
            continue
        key = child.tag.strip()
        if not key or key in seen:
            continue
        fields.append({"key": key, "value": (child.text or "").strip()})
        seen.add(key)

    for key in ("guid", "name", "version", "author"):
        if key not in seen:
            fields.append({"key": key, "value": ""})
            seen.add(key)
    return fields


def _zipmod_row_payload(conn: sqlite3.Connection, zipmod_id: int) -> dict:
    row = conn.execute(
        """
        SELECT id, scan_status, name, author, version, item_count, mod_types_json,
               unity3d_status, unity3d_not_in_mod_count, unity3d_in_mod_count,
               unity3d_in_game_count, unity3d_other_mod_count,
               unity3d_missing_count, unity3d_error, unity3d_compression,
               unity3d_uncompressed_count, unity3d_lz4_count,
               unity3d_lzma_count, unity3d_other_count, unity3d_unknown_count, guid,
               file_name, relative_path, file_path, last_scanned_at, scan_error,
               (
                   SELECT COUNT(*)
                   FROM duplicate_zipmods d
                   WHERE d.guid = zipmods.guid
               ) AS duplicate_zipmod_count
        FROM zipmods
        WHERE id = ?
        """,
        (zipmod_id,),
    ).fetchone()
    if row is None:
        return {}
    return {
        "id": row["id"],
        "status": row["scan_status"],
        "mod_types": list(parse_mod_types(row["mod_types_json"])),
        "name": row["name"] or row["file_name"],
        "author": row["author"] or "未知作者",
        "version": row["version"],
        "item_count": row["item_count"],
        "duplicate_zipmod_count": row["duplicate_zipmod_count"],
        "unity3d_status": row["unity3d_status"],
        "unity3d_not_in_mod_count": row["unity3d_not_in_mod_count"],
        "unity3d_in_mod_count": row["unity3d_in_mod_count"],
        "unity3d_in_game_count": row["unity3d_in_game_count"],
        "unity3d_other_mod_count": row["unity3d_other_mod_count"],
        "unity3d_missing_count": row["unity3d_missing_count"],
        "unity3d_error": row["unity3d_error"],
        "unity3d_compression": row["unity3d_compression"],
        "unity3d_uncompressed_count": row["unity3d_uncompressed_count"],
        "unity3d_lzma_count": row["unity3d_lzma_count"],
        "unity3d_lz4_count": row["unity3d_lz4_count"],
        "unity3d_other_count": row["unity3d_other_count"],
        "unity3d_unknown_count": row["unity3d_unknown_count"],
        "guid": row["guid"],
        "file_name": row["file_name"],
        "relative_path": row["relative_path"],
        "file_path": row["file_path"],
        "last_scanned_at": row["last_scanned_at"],
        "scan_error": row["scan_error"],
    }


def build_candidates(
    game_dir: Path,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> list[ZipmodCandidate]:
    mods_dir = game_dir / "mods"
    candidates: list[ZipmodCandidate] = []

    def report_discovered(count: int) -> None:
        if progress_callback is not None:
            progress_callback("discover", count, 0)

    zipmod_paths = find_zipmods(game_dir, report_discovered)
    total = len(zipmod_paths)
    if progress_callback is not None:
        progress_callback("discover_done", total, total)

    for index, path in enumerate(zipmod_paths, start=1):
        stat = path.stat()
        manifest = read_manifest(path)
        relative_path = path.relative_to(mods_dir).as_posix()
        candidates.append(
            ZipmodCandidate(
                manifest=manifest,
                path=path.resolve(),
                relative_path=relative_path,
                file_size=stat.st_size,
                modified_at=timestamp_to_utc(stat.st_mtime),
            )
        )
        if progress_callback is not None and (
            index == total or index == 1 or index % 100 == 0
        ):
            progress_callback("manifest", index, total)
    return candidates


def get_existing_paths(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        row["guid"]: row["file_path"]
        for row in conn.execute("SELECT guid, file_path FROM zipmods")
    }


def choose_primary(
    candidates: list[ZipmodCandidate], existing_paths: dict[str, str]
) -> ZipmodCandidate:
    existing_path = existing_paths.get(candidates[0].manifest.guid)
    if existing_path:
        for candidate in candidates:
            if str(candidate.path) == existing_path:
                return candidate
    return sorted(
        candidates,
        key=lambda item: (-item.path.stat().st_mtime, -item.file_size, str(item.path).lower()),
    )[0]


def group_valid_candidates(
    candidates: Iterable[ZipmodCandidate],
) -> tuple[dict[str, list[ZipmodCandidate]], list[ZipmodCandidate]]:
    grouped: dict[str, list[ZipmodCandidate]] = {}
    invalid: list[ZipmodCandidate] = []
    for candidate in candidates:
        if candidate.manifest.guid:
            grouped.setdefault(candidate.manifest.guid, []).append(candidate)
        else:
            invalid.append(candidate)
    return grouped, invalid


def upsert_zipmod(conn: sqlite3.Connection, candidate: ZipmodCandidate, now: str) -> int:
    manifest = candidate.manifest
    conn.execute(
        """
        INSERT INTO zipmods (
            guid, name, version, author, file_path, relative_path, file_name,
            file_size, modified_at, mod_types_json,
            scan_status, scan_error, last_scanned_at, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(guid) DO UPDATE SET
            name = excluded.name,
            version = excluded.version,
            author = excluded.author,
            mod_types_json = excluded.mod_types_json,
            file_path = excluded.file_path,
            relative_path = excluded.relative_path,
            file_name = excluded.file_name,
            file_size = excluded.file_size,
            modified_at = excluded.modified_at,
            scan_status = excluded.scan_status,
            scan_error = excluded.scan_error,
            last_scanned_at = excluded.last_scanned_at,
            updated_at = excluded.updated_at
        """,
        (
            manifest.guid,
            manifest.name,
            manifest.version,
            manifest.author,
            str(candidate.path),
            candidate.relative_path,
            candidate.path.name,
            candidate.file_size,
            candidate.modified_at,
            json.dumps(manifest.mod_types),
            manifest.scan_status,
            manifest.scan_error,
            now,
            now,
            now,
        ),
    )
    row = conn.execute("SELECT id FROM zipmods WHERE guid = ?", (manifest.guid,)).fetchone()
    return int(row["id"])


def replace_duplicate_records(
    conn: sqlite3.Connection,
    primary_id: int,
    guid: str,
    duplicates: Iterable[ZipmodCandidate],
    now: str,
) -> int:
    conn.execute("DELETE FROM duplicate_zipmods WHERE guid = ?", (guid,))
    count = 0
    for candidate in duplicates:
        conn.execute(
            """
            INSERT INTO duplicate_zipmods (
                guid, primary_zipmod_id, file_path, relative_path, file_name,
                version, author, file_size, modified_at, reason, created_at, updated_at,
                mod_types_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'duplicate_guid', ?, ?, ?)
            """,
            (
                guid,
                primary_id,
                str(candidate.path),
                candidate.relative_path,
                candidate.path.name,
                candidate.manifest.version,
                candidate.manifest.author,
                candidate.file_size,
                candidate.modified_at,
                now,
                now,
                json.dumps(candidate.manifest.mod_types),
            ),
        )
        count += 1
    return count


def upsert_invalid_zipmod(conn: sqlite3.Connection, invalid: ZipmodCandidate, now: str) -> None:
    conn.execute(
        """
        INSERT INTO zipmods (
            guid, name, version, author, file_path, relative_path, file_name,
            file_size, modified_at, item_count, unity3d_status, unity3d_not_in_mod_count,
            unity3d_in_mod_count, unity3d_in_game_count, unity3d_other_mod_count,
            unity3d_missing_count, unity3d_error, unity3d_compression,
            unity3d_uncompressed_count, unity3d_lzma_count, unity3d_lz4_count, unity3d_other_count,
            unity3d_unknown_count, scan_status, scan_error,
            last_scanned_at, created_at, updated_at, mod_types_json
        )
        VALUES (?, '', '', '', ?, ?, ?, ?, ?, 0, '', 0, 0, 0, 0, 0, '', '', 0, 0, 0, 0, 0, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(guid) DO UPDATE SET
            file_path = excluded.file_path,
            mod_types_json = excluded.mod_types_json,
            relative_path = excluded.relative_path,
            file_name = excluded.file_name,
            file_size = excluded.file_size,
            modified_at = excluded.modified_at,
            item_count = excluded.item_count,
            unity3d_status = excluded.unity3d_status,
            unity3d_not_in_mod_count = excluded.unity3d_not_in_mod_count,
            unity3d_in_mod_count = excluded.unity3d_in_mod_count,
            unity3d_in_game_count = excluded.unity3d_in_game_count,
            unity3d_other_mod_count = excluded.unity3d_other_mod_count,
            unity3d_missing_count = excluded.unity3d_missing_count,
            unity3d_error = excluded.unity3d_error,
            unity3d_compression = excluded.unity3d_compression,
            unity3d_uncompressed_count = excluded.unity3d_uncompressed_count,
            unity3d_lzma_count = excluded.unity3d_lzma_count,
            unity3d_lz4_count = excluded.unity3d_lz4_count,
            unity3d_other_count = excluded.unity3d_other_count,
            unity3d_unknown_count = excluded.unity3d_unknown_count,
            scan_status = excluded.scan_status,
            scan_error = excluded.scan_error,
            last_scanned_at = excluded.last_scanned_at,
            updated_at = excluded.updated_at
        """,
        (
            f"__invalid__:{invalid.path}",
            str(invalid.path),
            invalid.relative_path,
            invalid.path.name,
            invalid.file_size,
            invalid.modified_at,
            invalid.manifest.scan_status,
            invalid.manifest.scan_error,
            now,
            now,
            now,
            json.dumps(invalid.manifest.mod_types),
        ),
    )


def remove_unseen_zipmods(conn: sqlite3.Connection, seen_guids: set[str]) -> int:
    if not seen_guids:
        result = conn.execute("DELETE FROM zipmods")
        return result.rowcount

    placeholders = ",".join("?" for _ in seen_guids)
    result = conn.execute(
        f"""
        DELETE FROM zipmods
        WHERE guid NOT IN ({placeholders})
        """,
        sorted(seen_guids),
    )
    return result.rowcount


def decode_csv_bytes(data: bytes) -> str:
    encoding, text = decode_csv_bytes_with_encoding(data)
    return text


def decode_csv_bytes_with_encoding(data: bytes) -> tuple[str, str]:
    candidates: list[tuple[int, int, str, str]] = []
    for index, encoding in enumerate(
        (
            "utf-8-sig",
            "utf-8",
            "utf-16",
            "utf-16-le",
            "utf-16-be",
            "cp932",
            "gb18030",
        )
    ):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        candidates.append((csv_decode_score(text), index, encoding, text))
    if candidates:
        _score, _index, encoding, text = min(candidates)
        return encoding, text
    return "utf-8", data.decode("utf-8", errors="replace")


def csv_decode_score(text: str) -> int:
    score = 0
    private_use_count = sum(1 for char in text if "\ue000" <= char <= "\uf8ff")
    halfwidth_kana_count = sum(1 for char in text if "\uff61" <= char <= "\uff9f")
    replacement_count = text.count("\ufffd")
    control_count = sum(
        1
        for char in text
        if ord(char) < 32 and char not in {"\t", "\r", "\n"}
    )
    score += private_use_count * 100
    score += halfwidth_kana_count * 10
    score += replacement_count * 100
    score += control_count * 50

    try:
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error:
        return score + 1000

    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if {
                canonical_studio_metadata_header(cell)
                for cell in row
            }.issuperset({"ID", "Name"})
        ),
        None,
    )
    if header_index is None:
        score += 200
    else:
        header = {
            canonical_studio_header(cell)
            for cell in rows[header_index]
        }
        expected_columns = {
            "ID",
            "Name",
            "MainAB",
            "MainData",
            "TexAB",
            "ThumbAB",
            "ThumbTex",
        }
        score -= len(header & expected_columns) * 5

    return score


def find_header_index(rows: list[list[str]]) -> int | None:
    for index, row in enumerate(rows):
        columns = {cell.strip() for cell in row}
        if {"ID", "Name"}.issubset(columns):
            return index
    return None


def canonical_studio_header(value: str) -> str:
    header = str(value or "").strip()
    folded_header = header.casefold()
    for canonical, aliases in STUDIO_HEADER_ALIASES.items():
        if folded_header in {str(alias).casefold() for alias in aliases}:
            return canonical
    return header


def canonical_studio_metadata_header(value: str) -> str:
    """Normalize ID columns used by ItemGroup/ItemCategory author tables."""
    header = str(value or "").strip()
    if header.casefold() in {"categoryid", "groupid"}:
        return "ID"
    return canonical_studio_header(header)


def canonical_studio_item_header(value: str) -> str:
    """Normalize the alternate ItemList columns emitted by author tools."""
    header = str(value or "").strip()
    folded_header = header.casefold()
    if folded_header == "categoryid":
        return "BigCategory"
    if folded_header == "subcategoryid":
        return "MidCategory"
    return canonical_studio_header(header)


def find_studio_header_index(
    rows: list[list[str]], required_columns: set[str]
) -> int | None:
    for index, row in enumerate(rows):
        columns = {canonical_studio_header(cell) for cell in row}
        if required_columns.issubset(columns):
            return index
    return None


def value(row_map: dict[str, str], key: str) -> str:
    return (row_map.get(key) or "").strip()


def value_any(row_map: dict[str, str], keys: Iterable[str]) -> str:
    for key in keys:
        current = value(row_map, key)
        if current:
            return current
    return ""


def read_items_from_csv(csv_path: str, data: bytes) -> list[CsvItem]:
    try:
        text = decode_csv_bytes(data)
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as exc:
        return [
            CsvItem(csv_path, "", "", "", "", "", "", "", "", "parse_error", str(exc))
        ]

    header_index = find_header_index(rows)
    if header_index is None:
        return [
            CsvItem(csv_path, "", "", "", "", "", "", "", "", "missing_header", "ID and Name header not found")
        ]

    list_kind = rows[0][0].strip() if rows and rows[0] else ""

    header = [cell.strip() for cell in rows[header_index]]
    items: list[CsvItem] = []
    for row in rows[header_index + 1 :]:
        if not row or all(not cell.strip() for cell in row):
            continue
        padded = row + [""] * max(0, len(header) - len(row))
        row_map = dict(zip(header, padded))
        item_id = value(row_map, "ID")
        if not item_id:
            items.append(
                CsvItem(csv_path, "", "", value(row_map, "Name"), "", "", "", "", "", "short_row", "ID missing")
            )
            continue
        items.append(
            CsvItem(
                csv_path=csv_path,
                item_id=item_id,
                kind=list_kind,
                name=value(row_map, "Name"),
                main_manifest=value_any(row_map, ("MainManifest", "MainTexManifest")),
                main_ab=value_any(row_map, ("MainAB", "MainTexAB")),
                main_data=value_any(row_map, ("MainData", "MainTex", "AddTex", "GlossTex")),
                tex_ab=value(row_map, "TexAB"),
                thumb_ab=value(row_map, "ThumbAB"),
                thumb_tex=value(row_map, "ThumbTex"),
                parse_status="ok",
                parse_error="",
            )
        )
    return items


def normalize_studio_id(value: str) -> str:
    """Normalize numeric Studio IDs without changing non-numeric author-defined IDs."""
    normalized = str(value or "").strip()
    if re.fullmatch(r"\\d+", normalized):
        return str(int(normalized))
    return normalized


def read_studio_id_name_rows(data: bytes) -> list[tuple[str, str]]:
    """Read the small ItemGroup and ItemCategory ID/Name tables."""
    try:
        text = decode_csv_bytes(data)
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error:
        return []

    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if {
                canonical_studio_metadata_header(cell)
                for cell in row
            }.issuperset({"ID", "Name"})
        ),
        None,
    )
    if header_index is None:
        return []
    header = [canonical_studio_metadata_header(cell) for cell in rows[header_index]]
    result: list[tuple[str, str]] = []
    for row in rows[header_index + 1 :]:
        if not row or all(not cell.strip() for cell in row):
            continue
        padded = row + [""] * max(0, len(header) - len(row))
        row_map = dict(zip(header, padded))
        identifier = normalize_studio_id(value(row_map, "ID"))
        if identifier:
            result.append((identifier, value(row_map, "Name")))
    return result


def studio_category_file_ids(csv_path: str) -> tuple[str, str]:
    """Return the Category and Group encoded by an ItemCategory filename."""
    match = STUDIO_CATEGORY_FILE_PATTERN.match(Path(csv_path).name)
    if match is None:
        return "", ""
    return (
        normalize_studio_id(match.group("category")),
        normalize_studio_id(match.group("group")),
    )


def _studio_item_data_row(row: list[str]) -> bool:
    """Recognize the fixed-position core of a Studio ItemList row."""
    if len(row) < 7:
        return False
    return all(row[index].strip() for index in (0, 1, 2, 3, 5, 6))


def _studio_item_header_index(rows: list[list[str]]) -> int | None:
    """Find an ItemList header even when its labels are unknown or damaged."""
    required_columns = {"ID", "BigCategory", "MidCategory", "Name", "Bundle", "Object"}
    for index, row in enumerate(rows):
        if {
            canonical_studio_item_header(cell)
            for cell in row
        }.issuperset(required_columns):
            return index

    non_empty_indices = [
        index
        for index, row in enumerate(rows)
        if row and any(cell.strip() for cell in row)
    ]
    for position, index in enumerate(non_empty_indices[:-1]):
        row = rows[index]
        next_row = rows[non_empty_indices[position + 1]]
        if len(row) >= 7 and _studio_item_data_row(next_row):
            return index
    return None


def _studio_item_column(row: list[str], index: int) -> str:
    if index >= len(row):
        return ""
    return row[index].strip()


def read_studio_item_list(
    csv_path: str,
    data: bytes,
    groups: dict[str, str],
    categories: dict[tuple[str, str], str],
) -> list[CsvItem]:
    """Read one Studio ItemList without treating its local ID as a characustom Kind."""
    try:
        text = decode_csv_bytes(data)
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error as exc:
        return [
            CsvItem(csv_path, "", STUDIO_ITEM_KIND, "", "", "", "", "", "", "parse_error", str(exc), item_domain="studio")
        ]

    header_index = _studio_item_header_index(rows)
    if header_index is None:
        return [
            CsvItem(
                csv_path,
                "",
                STUDIO_ITEM_KIND,
                "",
                "",
                "",
                "",
                "",
                "",
                "missing_header",
                "Studio ItemList header is incomplete",
                item_domain="studio",
            )
        ]

    items: list[CsvItem] = []
    for row in rows[header_index + 1 :]:
        if not row or all(not cell.strip() for cell in row):
            continue
        item_id = _studio_item_column(row, 0)
        if not item_id:
            items.append(
                CsvItem(csv_path, "", STUDIO_ITEM_KIND, _studio_item_column(row, 3), "", "", "", "", "", "short_row", "ID missing", item_domain="studio")
            )
            continue
        group_id = normalize_studio_id(_studio_item_column(row, 1))
        category_id = normalize_studio_id(_studio_item_column(row, 2))
        items.append(
            CsvItem(
                csv_path=csv_path,
                item_id=item_id,
                kind=STUDIO_ITEM_KIND,
                name=_studio_item_column(row, 3),
                main_manifest=_studio_item_column(row, 4) or "abdata",
                main_ab=_studio_item_column(row, 5),
                main_data=_studio_item_column(row, 6),
                thumb_ab="",
                thumb_tex="",
                parse_status="ok",
                parse_error="",
                item_domain="studio",
                studio_group_id=group_id,
                studio_group_name=groups.get(group_id, ""),
                studio_category_id=category_id,
                studio_category_name=categories.get((group_id, category_id), ""),
            )
        )
    return items


def iter_open_zip_studio_items(zf: zipfile.ZipFile) -> Iterable[CsvItem]:
    """Resolve Studio Group/Category metadata before yielding ItemList records."""
    try:
        members = {
            normalize_zip_path(name): name
            for name in zf.namelist()
            if not name.endswith("/")
        }
    except ZIPMOD_READ_ERRORS as exc:
        yield CsvItem("", "", STUDIO_ITEM_KIND, "", "", "", "", "", "", "parse_error", str(exc))
        return
    groups: dict[str, str] = {}
    categories: dict[tuple[str, str], str] = {}
    for normalized, member in sorted(members.items()):
        if not STUDIO_ITEM_GROUP_PATTERN.match(normalized):
            continue
        try:
            payload = zf.read(member)
        except ZIPMOD_MEMBER_READ_ERRORS:
            continue
        for group_id, name in read_studio_id_name_rows(payload):
            groups[group_id] = name
    for normalized, member in sorted(members.items()):
        if not STUDIO_ITEM_CATEGORY_PATTERN.match(normalized):
            continue
        filename_category_id, group_id = studio_category_file_ids(normalized)
        if not group_id:
            continue
        try:
            payload = zf.read(member)
        except ZIPMOD_MEMBER_READ_ERRORS:
            continue
        for category_id, name in read_studio_id_name_rows(payload):
            categories[(group_id, category_id or filename_category_id)] = name
    for normalized, member in sorted(members.items()):
        if STUDIO_ITEM_LIST_PATTERN.match(normalized):
            try:
                yield from read_studio_item_list(normalized, zf.read(member), groups, categories)
            except ZIPMOD_MEMBER_READ_ERRORS as exc:
                yield CsvItem(normalized, "", STUDIO_ITEM_KIND, "", "", "", "", "", "", "parse_error", str(exc))


def read_kplug_map_items(
    csv_path: str,
    data: bytes,
    kind: str = MAP_SCENE_KIND,
    display_name: str = "",
    thumbnail_references: list[tuple[str, str]] | None = None,
) -> list[CsvItem]:
    """Read kPlug MAPMOD registrations as read-only map-scene index items."""
    try:
        text = decode_csv_bytes(data)
        rows = list(csv.reader(io.StringIO(text, newline="")))
    except csv.Error:
        return []

    items: list[CsvItem] = []
    map_number = 0
    for row in rows:
        if not row or not any(cell.strip() for cell in row):
            continue
        if row[0].strip().upper() == "MAPMOD":
            continue
        if len(row) < 5:
            continue
        bundle_path = row[2].strip()
        if not bundle_path.lower().endswith(".unity3d"):
            continue
        map_number += 1
        map_id = row[0].strip()
        registered_name = row[3].strip()
        map_name = row[1].strip() or display_name or registered_name or f"地图场景 {map_number}"
        thumb_ab, thumb_tex = (thumbnail_references or [])[map_number - 1] if (
            thumbnail_references and map_number <= len(thumbnail_references)
        ) else ("", "")
        items.append(
            CsvItem(
                csv_path=csv_path,
                item_id=f"kplug-map:{map_number}:{map_id or 'default'}",
                kind=kind,
                name=map_name,
                main_manifest=row[4].strip() or "abdata",
                main_ab=bundle_path,
                # Map_kPlug.csv stores the scene/level asset in column 4.
                # Column 2 is the human-readable/internal map label and is
                # not the value consumed by Manager.BaseMap's Scene.Data.
                main_data=row[3].strip() or row[1].strip(),
                thumb_ab=thumb_ab,
                thumb_tex=thumb_tex,
                parse_status="ok",
                parse_error="",
            )
        )
    return items


def is_map_scene_item(item: CsvItem) -> bool:
    return item.kind in {MAP_SCENE_KIND, GAME_MAP_SCENE_KIND, DUAL_MAP_SCENE_KIND}


def is_map_registration_csv(path: str) -> bool:
    """Return whether a Studio info CSV looks like a map registration table."""
    normalized = normalize_zip_path(path)
    if not normalized.lower().startswith("abdata/studio/info/"):
        return False
    filename = Path(normalized).name.lower()
    return filename.startswith("map_") and filename.endswith(".csv")


def read_game_mapinfo_items(
    mapinfo_paths: Iterable[str],
    display_name: str = "",
    thumbnail_references: list[tuple[str, str]] | None = None,
) -> list[CsvItem]:
    items: list[CsvItem] = []
    for index, path in enumerate(sorted(mapinfo_paths), start=1):
        normalized = normalize_zip_path(path)
        relative_path = normalized.removeprefix("abdata/")
        fallback_name = Path(relative_path).stem.replace("_mapdata_000", "")
        thumb_ab, thumb_tex = (thumbnail_references or [])[index - 1] if (
            thumbnail_references and index <= len(thumbnail_references)
        ) else ("", "")
        items.append(
            CsvItem(
                csv_path=normalized,
                item_id=f"game-map:{index}",
                kind=GAME_MAP_SCENE_KIND,
                name=display_name or fallback_name or f"游戏本体地图 {index}",
                main_manifest="abdata",
                main_ab=relative_path,
                main_data="mapinfo.asset",
                thumb_ab=thumb_ab,
                thumb_tex=thumb_tex,
                parse_status="ok",
                parse_error="",
            )
        )
    return items


def read_game_mapinfo_thumbnail_references(
    zf: zipfile.ZipFile,
    mapinfo_paths: Iterable[str],
) -> list[tuple[str, str]]:
    references: list[tuple[str, str]] = []
    if UnityPy is None:
        return references

    for path in sorted(mapinfo_paths):
        try:
            env = UnityPy.load(zf.read(path))
            behaviour = next(
                (item for item in env.objects if item.type.name == "MonoBehaviour"),
                None,
            )
            if behaviour is None:
                continue
            payload = behaviour.read_typetree()
            parameters = payload.get("param") or []
            parameter = parameters[0] if parameters else {}
            thumb_ab = str(parameter.get("ThumbnailBundle_S") or "").strip()
            thumb_tex = str(parameter.get("ThumbnailAsset_S") or "").strip()
            references.append((thumb_ab, thumb_tex))
        except Exception:  # MapInfo metadata is optional for map recognition.
            references.append(("", ""))
    return references


def iter_open_zip_csv_items(
    zf: zipfile.ZipFile,
    map_display_name: str = "",
) -> Iterable[CsvItem]:
    try:
        names = sorted(zf.namelist())
    except ZIPMOD_READ_ERRORS as exc:
        yield CsvItem("", "", "", "", "", "", "", "", "", "parse_error", str(exc))
        return
    normalized_names = [name.replace("\\", "/") for name in names]
    mapinfo_paths = [
        name
        for name in normalized_names
        if name.lower().startswith(GAME_MAPINFO_PREFIX) and name.lower().endswith(".unity3d")
    ]
    map_registration_paths = [name for name in normalized_names if is_map_registration_csv(name)]
    has_map_registration = bool(map_registration_paths)
    thumbnail_references = read_game_mapinfo_thumbnail_references(zf, mapinfo_paths)
    for name in names:
        normalized = name.replace("\\", "/")
        if normalized.lower() == KPLUG_MAP_CSV_PATH or is_map_registration_csv(normalized):
            try:
                kind = DUAL_MAP_SCENE_KIND if mapinfo_paths else MAP_SCENE_KIND
                yield from read_kplug_map_items(
                    normalized,
                    zf.read(name),
                    kind,
                    map_display_name,
                    thumbnail_references,
                )
            except ZIPMOD_MEMBER_READ_ERRORS as exc:
                yield CsvItem(normalized, "", MAP_SCENE_KIND, "", "", "", "", "", "", "parse_error", str(exc))
            continue
        if not normalized.lower().startswith("abdata/list/"):
            continue
        if not normalized.lower().endswith(".csv"):
            continue
        try:
            yield from read_items_from_csv(normalized, zf.read(name))
        except ZIPMOD_MEMBER_READ_ERRORS as exc:
            yield CsvItem(normalized, "", "", "", "", "", "", "", "", "parse_error", str(exc))

    if mapinfo_paths and not has_map_registration:
        yield from read_game_mapinfo_items(
            mapinfo_paths,
            map_display_name,
            thumbnail_references,
        )

    yield from iter_open_zip_studio_items(zf)


def iter_zip_csv_items(zipmod_path: Path) -> Iterable[CsvItem]:
    try:
        with zipfile.ZipFile(zipmod_path, "r") as zf:
            yield from iter_open_zip_csv_items(zf)
    except ZIPMOD_READ_ERRORS as exc:
        yield CsvItem("", "", "", "", "", "", "", "", "", "parse_error", str(exc))


def normalize_zip_path(path: str) -> str:
    return path.strip().replace("\\", "/").lstrip("/")


def normalize_abdata_path(root: str, path: str) -> str:
    path = normalize_zip_path(path)
    if not path:
        return ""
    if path.lower().startswith("abdata/"):
        return path
    return f"abdata/{path}"


def is_image_path(path: str) -> bool:
    return Path(path.lower()).suffix in {".png", ".jpg", ".jpeg", ".tga"}


def is_unity3d_path(path: str) -> bool:
    return Path(path.lower()).suffix == ".unity3d"


def unity3d_member_signatures(
    zipmod_path: Path,
    referenced_paths: Iterable[str] | None = None,
) -> tuple[dict[str, dict[str, object]], str]:
    signatures: dict[str, dict[str, object]] = {}
    wanted = {
        normalize_zip_path(path).lower()
        for path in (referenced_paths or [])
        if normalize_zip_path(str(path or ""))
    }
    try:
        with zipfile.ZipFile(zipmod_path, "r") as zf:
            for info in zf.infolist():
                normalized = normalize_zip_path(info.filename)
                if not is_unity3d_path(normalized):
                    continue
                key = normalized.lower()
                if wanted and key not in wanted:
                    continue
                signatures[key] = {
                    "crc": int(info.CRC),
                    "size": int(info.file_size),
                    "modified": "%04d-%02d-%02d %02d:%02d:%02d" % info.date_time,
                    "modified_key": tuple(int(part) for part in info.date_time),
                }
    except ZIPMOD_MEMBER_READ_ERRORS as exc:
        return {}, str(exc)
    return signatures, ""


def detect_unity3d_compression(bundle_prefix: bytes) -> str:
    """Classify a Unity bundle's archive-header compression flag.

    UnityFS stores the block compression kind in the low six bits of the
    archive flags. The actual payload classification is performed by
    ``inspect_unity3d_stream_compression`` after reading block-info flags.
    This header-only helper remains useful for truncated diagnostics and
    compatibility fixtures.
    """

    data = bytes(bundle_prefix or b"")
    cursor = 0

    def read_cstring() -> bytes | None:
        nonlocal cursor
        end = data.find(b"\x00", cursor)
        if end < 0:
            return None
        value = data[cursor:end]
        cursor = end + 1
        return value

    signature = read_cstring()
    if signature is None:
        return UNITY3D_COMPRESSION_UNKNOWN
    if signature not in {b"UnityFS", b"UnityRaw", b"UnityWeb"}:
        return UNITY3D_COMPRESSION_UNKNOWN
    if cursor + 4 > len(data):
        return UNITY3D_COMPRESSION_UNKNOWN
    version = struct.unpack_from(">I", data, cursor)[0]
    cursor += 4
    if read_cstring() is None or read_cstring() is None:
        return UNITY3D_COMPRESSION_UNKNOWN

    # UnityPy uses the UnityFS filesystem header for UnityRaw/UnityWeb only
    # at version 6.  Older web/raw bundles have a different header and are
    # deliberately grouped as another compression format here.
    if signature != b"UnityFS" and version != 6:
        return UNITY3D_COMPRESSION_OTHER

    # UnityFS and the newer UnityRaw/UnityWeb format have:
    #   fileSize (int64), compressedBlocksInfoSize (uint32),
    #   uncompressedBlocksInfoSize (uint32), flags (uint32)
    if cursor + 20 > len(data):
        return UNITY3D_COMPRESSION_UNKNOWN
    cursor += 8 + 4 + 4
    flags = struct.unpack_from(">I", data, cursor)[0]
    compression = flags & 0x3F
    if compression == 0:
        return UNITY3D_COMPRESSION_NONE
    if compression == 1:  # LZMA
        return UNITY3D_COMPRESSION_LZMA
    if compression in {2, 3}:  # LZ4 / LZ4HC
        return UNITY3D_COMPRESSION_LZ4
    # Unity's flag value 4 is LZHAM; UnityPy keeps it as an unimplemented
    # compression mode. Values 5-63 are reserved or custom modes. They are
    # intentionally grouped as "other" until a concrete codec is identified.
    return UNITY3D_COMPRESSION_OTHER


def inspect_unity3d_member_compression(
    zf: zipfile.ZipFile,
    member_name: str,
    prefix_size: int = 64 * 1024,
) -> str:
    """Read UnityFS block metadata and classify the actual data blocks.

    The archive header's low six bits describe the compression of the block
    metadata.  The payload blocks have their own flags in that metadata, so
    using only the archive header can report ``LZ4`` for a bundle whose asset
    data is actually stored uncompressed.
    """

    with zf.open(member_name, "r") as member:
        info = zf.getinfo(member_name)
        prefix = member.read(max(256, int(prefix_size)))
        member.seek(0)
        result = inspect_unity3d_stream_compression(member, int(info.file_size), prefix_size)
        # Keep short header-only fixtures and truncated files classifiable by
        # their archive header while real UnityFS bundles use payload flags.
        return result if result != UNITY3D_COMPRESSION_UNKNOWN else detect_unity3d_compression(prefix)


def _decompress_lz4_block(data: bytes, expected_size: int) -> bytes:
    """Decode a raw LZ4 block without requiring an optional native package."""

    source = bytes(data or b"")
    output = bytearray()
    cursor = 0
    while cursor < len(source):
        token = source[cursor]
        cursor += 1
        literal_length = token >> 4
        if literal_length == 15:
            while cursor < len(source):
                length = source[cursor]
                cursor += 1
                literal_length += length
                if length != 255:
                    break
        literal_end = cursor + literal_length
        if literal_end > len(source):
            raise ValueError("truncated LZ4 literal block")
        output.extend(source[cursor:literal_end])
        cursor = literal_end
        if cursor >= len(source):
            break
        if cursor + 2 > len(source):
            raise ValueError("truncated LZ4 match offset")
        offset = source[cursor] | (source[cursor + 1] << 8)
        cursor += 2
        if offset <= 0 or offset > len(output):
            raise ValueError("invalid LZ4 match offset")
        match_length = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while cursor < len(source):
                length = source[cursor]
                cursor += 1
                match_length += length
                if length != 255:
                    break
        for _ in range(match_length):
            output.append(output[-offset])
    if expected_size and len(output) != int(expected_size):
        raise ValueError(
            f"LZ4 block size mismatch: expected {expected_size}, got {len(output)}"
        )
    return bytes(output)


def _decompress_unity_block_info(data: bytes, compression: int, expected_size: int) -> bytes:
    mode = int(compression) & 0x3F
    if mode == 0:
        result = bytes(data)
    elif mode == 1:
        import lzma

        if len(data) < 5:
            raise ValueError("truncated Unity LZMA header")
        props, dictionary_size = struct.unpack_from("<BI", data, 0)
        lc = props % 9
        remainder = props // 9
        pb = remainder // 5
        lp = remainder % 5
        decoder = lzma.LZMADecompressor(
            format=lzma.FORMAT_RAW,
            filters=[
                {
                    "id": lzma.FILTER_LZMA1,
                    "dict_size": dictionary_size,
                    "lc": lc,
                    "lp": lp,
                    "pb": pb,
                }
            ],
        )
        result = decoder.decompress(data[5:])
    elif mode in {2, 3}:
        result = _decompress_lz4_block(data, expected_size)
    else:
        raise ValueError(f"unsupported Unity block-info compression flag: {mode}")
    if expected_size and len(result) != int(expected_size):
        raise ValueError(
            f"Unity block-info size mismatch: expected {expected_size}, got {len(result)}"
        )
    return result


def inspect_unity3d_stream_compression(
    stream,
    stream_size: int,
    prefix_size: int = 64 * 1024,
) -> str:
    """Classify the compression used by UnityFS payload blocks."""

    prefix = stream.read(max(256, int(prefix_size)))
    data = bytes(prefix or b"")
    cursor = 0

    def read_cstring() -> bytes | None:
        nonlocal cursor
        end = data.find(b"\x00", cursor)
        if end < 0:
            return None
        value = data[cursor:end]
        cursor = end + 1
        return value

    signature = read_cstring()
    if signature is None:
        return UNITY3D_COMPRESSION_UNKNOWN
    if signature not in {b"UnityFS", b"UnityRaw", b"UnityWeb"}:
        return UNITY3D_COMPRESSION_UNKNOWN
    if cursor + 4 > len(data):
        return UNITY3D_COMPRESSION_UNKNOWN
    version = struct.unpack_from(">I", data, cursor)[0]
    cursor += 4
    if read_cstring() is None or read_cstring() is None:
        return UNITY3D_COMPRESSION_UNKNOWN
    if signature != b"UnityFS" and version != 6:
        return UNITY3D_COMPRESSION_OTHER
    if cursor + 20 > len(data):
        return UNITY3D_COMPRESSION_UNKNOWN
    bundle_size, compressed_info_size, uncompressed_info_size, flags = struct.unpack_from(
        ">qIII", data, cursor
    )
    header_end = cursor + 20
    if bundle_size > 0:
        stream_size = min(int(stream_size), int(bundle_size))
    info_offset = header_end
    if flags & 0x80:
        info_offset = stream_size - int(compressed_info_size)
    elif flags & 0x200:
        info_offset = (info_offset + 15) & ~15
    if info_offset < 0 or info_offset + compressed_info_size > stream_size:
        return UNITY3D_COMPRESSION_UNKNOWN
    try:
        stream.seek(info_offset)
        compressed_info = stream.read(int(compressed_info_size))
        block_info = _decompress_unity_block_info(
            compressed_info,
            flags,
            int(uncompressed_info_size),
        )
        if len(block_info) < 20:
            return UNITY3D_COMPRESSION_UNKNOWN
        position = 16
        block_count = struct.unpack_from(">I", block_info, position)[0]
        position += 4
        modes: set[str] = set()
        for _ in range(block_count):
            if position + 10 > len(block_info):
                return UNITY3D_COMPRESSION_UNKNOWN
            _uncompressed_size, _compressed_size, block_flags = struct.unpack_from(
                ">IIH", block_info, position
            )
            position += 10
            mode = int(block_flags) & 0x3F
            modes.add(
                {
                    0: UNITY3D_COMPRESSION_NONE,
                    1: UNITY3D_COMPRESSION_LZMA,
                    2: UNITY3D_COMPRESSION_LZ4,
                    3: UNITY3D_COMPRESSION_LZ4,
                }.get(mode, UNITY3D_COMPRESSION_OTHER)
            )
        if len(modes) == 1:
            return next(iter(modes))
        return UNITY3D_COMPRESSION_OTHER if modes else UNITY3D_COMPRESSION_UNKNOWN
    except (OSError, ValueError, IndexError, struct.error, EOFError):
        return UNITY3D_COMPRESSION_UNKNOWN


def summarize_unity3d_compression(counts: dict[str, int]) -> str:
    """Return a label only when every inspected Unity3D has the same mode.

    Compression is persisted per Unity3D dependency.  When several modes are
    present there is no meaningful single value, so this returns an empty string.
    """

    present = {
        key
        for key in (
            UNITY3D_COMPRESSION_NONE,
            UNITY3D_COMPRESSION_LZMA,
            UNITY3D_COMPRESSION_LZ4,
            UNITY3D_COMPRESSION_OTHER,
            UNITY3D_COMPRESSION_UNKNOWN,
        )
        if int(counts.get(key, 0) or 0) > 0
    }
    if not present:
        return ""
    if len(present) == 1:
        return next(iter(present))
    return ""


def inspect_zipmod_unity3d_compression(
    zf: zipfile.ZipFile,
    referenced_paths: Iterable[str] | None = None,
) -> tuple[str, dict[str, int]]:
    """Classify referenced `.unity3d` members in an open zipmod archive."""

    counts = {
        UNITY3D_COMPRESSION_NONE: 0,
        UNITY3D_COMPRESSION_LZMA: 0,
        UNITY3D_COMPRESSION_LZ4: 0,
        UNITY3D_COMPRESSION_OTHER: 0,
        UNITY3D_COMPRESSION_UNKNOWN: 0,
    }
    wanted = {
        normalize_zip_path(path).lower()
        for path in (referenced_paths or [])
        if normalize_zip_path(str(path or ""))
    }
    for info in zf.infolist():
        normalized = normalize_zip_path(info.filename)
        if info.is_dir() or not is_unity3d_path(normalized):
            continue
        if wanted and normalized.lower() not in wanted:
            continue
        try:
            compression = inspect_unity3d_member_compression(zf, info.filename)
        except ZIPMOD_MEMBER_READ_ERRORS:
            compression = UNITY3D_COMPRESSION_UNKNOWN
        counts[compression] = counts.get(compression, 0) + 1
    return summarize_unity3d_compression(counts), counts


def inspect_unity3d_dependency_records(
    game_dir: Path,
    zf: zipfile.ZipFile | None,
    zip_index: ZipMemberIndex | None,
    items: Iterable[CsvItem],
    zip_error: str = "",
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Inspect only Unity3D files referenced by parsed zipmod CSV rows."""

    references: dict[str, str] = {}
    for item in items:
        for reference in unity3d_reference_paths(item):
            normalized = normalize_zip_path(reference)
            if normalized:
                references.setdefault(normalized.casefold(), normalized)

    counts = {
        UNITY3D_COMPRESSION_NONE: 0,
        UNITY3D_COMPRESSION_LZMA: 0,
        UNITY3D_COMPRESSION_LZ4: 0,
        UNITY3D_COMPRESSION_OTHER: 0,
        UNITY3D_COMPRESSION_UNKNOWN: 0,
    }
    records: list[dict[str, str]] = []
    for reference in sorted(references.values(), key=str.casefold):
        member_name = find_zip_member(zf, reference, zip_index) if zf is not None else None
        source_kind = ""
        actual_name = ""
        compression = UNITY3D_COMPRESSION_UNKNOWN
        # Keep an absent dependency distinct from a present but unreadable
        # bundle. This distinction is shown in the dependency detail panel.
        read_status = "missing"
        read_error = zip_error
        try:
            if member_name is not None and zf is not None:
                source_kind = "zipmod"
                actual_name = normalize_zip_path(member_name)
                compression = inspect_unity3d_member_compression(zf, member_name)
                read_status = "readable" if compression != UNITY3D_COMPRESSION_UNKNOWN else "unreadable"
                if read_status == "unreadable":
                    read_error = "Unity3D 头部无法识别"
            else:
                game_path = resolve_game_unity3d_or_directory(game_dir, reference)
                if game_path is not None and game_path.is_file():
                    source_kind = "game"
                    actual_name = normalize_zip_path(reference)
                    with game_path.open("rb") as stream:
                        compression = inspect_unity3d_stream_compression(
                            stream,
                            game_path.stat().st_size,
                        )
                    read_status = "readable" if compression != UNITY3D_COMPRESSION_UNKNOWN else "unreadable"
                    if read_status == "unreadable":
                        read_error = "Unity3D 头部无法识别"
                else:
                    read_error = read_error or "Unity3D 文件不存在"
        except ZIPMOD_MEMBER_READ_ERRORS as exc:
            read_status = "unreadable"
            read_error = str(exc)

        counts[compression] = counts.get(compression, 0) + 1
        records.append(
            {
                "resource_path": reference,
                "member_path": actual_name,
                "source_kind": source_kind,
                "compression": compression,
                "read_status": read_status,
                "read_error": read_error or "",
            }
        )
    return records, counts


def unreadable_unity3d_dependency_references(
    item: CsvItem,
    dependency_records: Iterable[dict[str, str]],
) -> list[str]:
    """Return CSV-referenced Unity3D paths that are present but unreadable."""

    if item.parse_status != "ok":
        return []

    records_by_path = {
        normalize_zip_path(str(record.get("resource_path") or "")).casefold(): record
        for record in dependency_records
        if normalize_zip_path(str(record.get("resource_path") or ""))
    }
    return [
        reference
        for reference in unity3d_reference_paths(item)
        if (
            (record := records_by_path.get(normalize_zip_path(reference).casefold())) is not None
            and str(record.get("read_status") or "").casefold() == "unreadable"
        )
    ]


def unreadable_unity3d_dependency_status(
    item: CsvItem,
    dependency_records: Iterable[dict[str, str]],
) -> Unity3dStatus | None:
    """Promote any present but unreadable referenced Unity3D to an item error."""

    records = list(dependency_records)
    unreadable = unreadable_unity3d_dependency_references(item, records)
    if not unreadable:
        return None
    records_by_path = {
        normalize_zip_path(str(record.get("resource_path") or "")).casefold(): record
        for record in records
        if normalize_zip_path(str(record.get("resource_path") or ""))
    }
    details = []
    for reference in unreadable:
        detail = str(records_by_path.get(normalize_zip_path(reference).casefold(), {}).get("read_error") or "").strip()
        details.append(f"{reference}（{detail}）" if detail else reference)
    return Unity3dStatus("error", "Unity3D 读取异常，请修复：" + "；".join(details))


def thumbnail_cache_path(
    thumbnail_dir: Path, zipmod_guid: str, item_id: str, thumb_ab: str, thumb_tex: str
) -> Path:
    key = hashlib.sha1(
        f"{zipmod_guid}|{item_id}|{thumb_ab}|{thumb_tex}".encode("utf-8", errors="replace")
    ).hexdigest()
    return thumbnail_dir / key[:2] / key[2:4] / f"{key}.png"


class ZipMemberIndex:
    def __init__(self, zf: zipfile.ZipFile):
        self.members_by_key: dict[str, str] = {}
        self.directory_keys: set[str] = set()
        self.directory_names_by_key: dict[str, str] = {}
        for name in zf.namelist():
            normalized = normalize_zip_path(name)
            for key in zip_path_match_keys(normalized):
                self.members_by_key.setdefault(key, name)

            current = Path(normalized).parent.as_posix()
            while current not in {"", "."}:
                current = normalize_zip_path(current).rstrip("/")
                for key in zip_path_match_keys(current):
                    directory_key = key.rstrip("/")
                    if directory_key:
                        self.directory_keys.add(directory_key)
                        self.directory_names_by_key.setdefault(directory_key, current)
                next_current = Path(current).parent.as_posix()
                if next_current == current:
                    break
                current = next_current

    def find_member(self, normalized_path: str) -> str | None:
        for key in zip_path_match_keys(normalized_path):
            member = self.members_by_key.get(key)
            if member is not None:
                return member
        return None

    def find_directory(self, normalized_path: str) -> str | None:
        target_keys = {key.rstrip("/") for key in zip_path_match_keys(normalized_path)}
        target_keys.discard("")
        if not target_keys:
            return None
        for target in target_keys:
            directory = self.directory_names_by_key.get(target)
            if directory is not None:
                return directory
        for target in target_keys:
            prefix = f"{target}/"
            if any(directory_key.startswith(prefix) for directory_key in self.directory_keys):
                return normalize_zip_path(normalized_path).rstrip("/")
        return None


def _unity3d_provider_entries(zf: zipfile.ZipFile) -> list[tuple[str, str, str, str]]:
    """Return lookup keys for Unity3D files and directory-backed bundles in one archive."""
    entries: dict[tuple[str, str], tuple[str, str, str]] = {}
    directory_index = ZipMemberIndex(zf)

    for member_name in zf.namelist():
        normalized = normalize_zip_path(member_name)
        if not normalized.casefold().startswith("abdata/"):
            continue
        if not is_unity3d_path(normalized):
            continue
        for key in zip_path_match_keys(normalized):
            entries.setdefault((key, "file"), (normalized, member_name, "file"))

    for directory_name in set(directory_index.directory_names_by_key.values()):
        normalized = normalize_zip_path(directory_name).rstrip("/")
        if not normalized.casefold().startswith("abdata/") or not normalized:
            continue
        for key in zip_path_match_keys(normalized):
            entries.setdefault((key, "directory"), (normalized, normalized, "directory"))

    return [
        (key, resource_path, member_path, source_kind)
        for (key, source_kind), (resource_path, member_path, _source_kind) in entries.items()
    ]


def load_unity3d_provider_index(conn: sqlite3.Connection) -> dict[str, list[Unity3dProvider]]:
    providers: dict[str, list[Unity3dProvider]] = {}
    for row in conn.execute(
        """
        SELECT zipmod_path, relative_path, guid, resource_key, resource_path,
               member_path, source_kind
        FROM unity3d_providers
        ORDER BY resource_key, zipmod_path COLLATE NOCASE
        """
    ):
        providers.setdefault(str(row["resource_key"]), []).append(
            Unity3dProvider(
                zipmod_path=str(row["zipmod_path"]),
                relative_path=str(row["relative_path"] or ""),
                guid=str(row["guid"] or ""),
                resource_path=str(row["resource_path"] or ""),
                member_path=str(row["member_path"] or ""),
                source_kind=str(row["source_kind"] or "file"),
            )
        )
    return providers


def refresh_unity3d_provider_index(
    conn: sqlite3.Connection,
    candidates: Iterable[ZipmodCandidate],
    now: str,
    force_full: bool = False,
    scope_paths: Iterable[str] | None = None,
) -> tuple[dict[str, list[Unity3dProvider]], bool, set[str]]:
    """Refresh the archive-level Unity3D provider index incrementally."""
    candidate_list = list(candidates)
    current_paths = {str(candidate.path.resolve()) for candidate in candidate_list}
    existing = {
        str(row["zipmod_path"]): row
        for row in conn.execute("SELECT * FROM unity3d_provider_archives")
    }
    scoped_paths = set(scope_paths) | current_paths if scope_paths is not None else None
    previous_paths = set(existing) if scoped_paths is None else set(existing) & scoped_paths
    changed = False
    changed_resource_keys: set[str] = set()
    obsolete_paths = previous_paths - current_paths
    if previous_paths != current_paths:
        changed = True
        if obsolete_paths:
            placeholders = ", ".join("?" for _ in obsolete_paths)
            changed_resource_keys.update(
                str(row["resource_key"])
                for row in conn.execute(
                    f"SELECT resource_key FROM unity3d_providers WHERE zipmod_path IN ({placeholders})",
                    tuple(sorted(obsolete_paths)),
                )
            )
    for candidate in candidate_list:
        zipmod_path = str(candidate.path.resolve())
        stat_matches = (
            not force_full
            and zipmod_path in existing
            and int(existing[zipmod_path]["file_size"] or 0) == int(candidate.file_size)
            and str(existing[zipmod_path]["modified_at"] or "") == str(candidate.modified_at)
        )
        if stat_matches:
            continue

        changed = True
        changed_resource_keys.update(
            str(row["resource_key"])
            for row in conn.execute(
                "SELECT resource_key FROM unity3d_providers WHERE zipmod_path = ?",
                (zipmod_path,),
            )
        )
        conn.execute("DELETE FROM unity3d_providers WHERE zipmod_path = ?", (zipmod_path,))
        scan_status = "ok"
        scan_error = ""
        entries: list[tuple[str, str, str, str]] = []
        try:
            with zipfile.ZipFile(candidate.path, "r") as zf:
                entries = _unity3d_provider_entries(zf)
        except ZIPMOD_READ_ERRORS as exc:
            scan_status = "error"
            scan_error = str(exc)

        conn.execute(
            """
            INSERT INTO unity3d_provider_archives (
                zipmod_path, relative_path, guid, file_size, modified_at,
                scan_status, scan_error, scanned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(zipmod_path) DO UPDATE SET
                relative_path = excluded.relative_path,
                guid = excluded.guid,
                file_size = excluded.file_size,
                modified_at = excluded.modified_at,
                scan_status = excluded.scan_status,
                scan_error = excluded.scan_error,
                scanned_at = excluded.scanned_at
            """,
            (
                zipmod_path,
                candidate.relative_path,
                candidate.manifest.guid,
                candidate.file_size,
                candidate.modified_at,
                scan_status,
                scan_error,
                now,
            ),
        )
        if entries:
            changed_resource_keys.update(key for key, _resource_path, _member_path, _source_kind in entries)
            conn.executemany(
                """
                INSERT OR IGNORE INTO unity3d_providers (
                    zipmod_path, resource_key, resource_path, member_path,
                    source_kind, relative_path, guid, file_size, modified_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (
                        zipmod_path,
                        key,
                        resource_path,
                        member_path,
                        source_kind,
                        candidate.relative_path,
                        candidate.manifest.guid,
                        candidate.file_size,
                        candidate.modified_at,
                        now,
                    )
                    for key, resource_path, member_path, source_kind in entries
                ),
            )

    if scoped_paths is not None:
        conn.executemany(
            "DELETE FROM unity3d_provider_archives WHERE zipmod_path = ?",
            ((path,) for path in obsolete_paths),
        )
    elif current_paths:
        placeholders = ", ".join("?" for _ in current_paths)
        conn.execute(
            f"DELETE FROM unity3d_provider_archives WHERE zipmod_path NOT IN ({placeholders})",
            tuple(sorted(current_paths)),
        )
    else:
        conn.execute("DELETE FROM unity3d_provider_archives")
    conn.execute(
        """
        DELETE FROM unity3d_providers
        WHERE NOT EXISTS (
            SELECT 1 FROM unity3d_provider_archives a
            WHERE a.zipmod_path = unity3d_providers.zipmod_path
        )
        """
    )
    return load_unity3d_provider_index(conn), changed, changed_resource_keys

class UnityThumbnailBundleCache:
    def __init__(self):
        self.bundles: dict[tuple[str, ...], UnityThumbnailBundle | ThumbnailResult] = {}

    def load(
        self,
        source_key: tuple[str, ...],
        bundle_bytes: bytes,
    ) -> "UnityThumbnailBundle | ThumbnailResult":
        cached = self.bundles.get(source_key)
        if cached is None:
            cached = UnityThumbnailBundle.from_bytes(bundle_bytes)
            self.bundles[source_key] = cached
        return cached

    def extract(
        self,
        source_key: tuple[str, ...],
        bundle_bytes: bytes,
        thumb_tex: str,
        output_path: Path,
    ) -> ThumbnailResult:
        cached = self.load(source_key, bundle_bytes)
        if isinstance(cached, ThumbnailResult):
            return cached
        return cached.write_thumbnail(thumb_tex, output_path)


def unity3d_bundle_readability_error(
    zf: zipfile.ZipFile,
    member_name: str,
    bundle_cache: UnityThumbnailBundleCache | None = None,
) -> str:
    if not is_unity3d_path(member_name):
        return ""
    try:
        if UnityPy is None:
            return "UnityPy is not available"
        env = UnityPy.load(zf.read(member_name))
    except ZIPMOD_MEMBER_READ_ERRORS as exc:
        return f"Unity3D read failed: {exc}"
    except Exception as exc:  # noqa: BLE001
        return f"UnityPy load failed: {exc}"
    if not env.container and not env.objects:
        return "UnityPy loaded no objects"
    return ""


class ThumbnailSourceCache:
    def __init__(self):
        self.results: dict[tuple[str, ...], ThumbnailResult] = {}

    def get(self, source_key: tuple[str, ...], output_path: Path) -> ThumbnailResult | None:
        cached = self.results.get(source_key)
        if cached is None:
            return None
        if cached.status != "ready":
            self.results.pop(source_key, None)
            return None
        if not cached.cache_path:
            self.results.pop(source_key, None)
            return None

        cached_path = Path(cached.cache_path)
        if cached_path == output_path:
            if output_path.exists():
                return cached
            self.results.pop(source_key, None)
            return None
        if not cached_path.is_file():
            self.results.pop(source_key, None)
            return None

        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(cached_path, output_path)
        except OSError:
            self.results.pop(source_key, None)
            return None
        return ThumbnailResult(str(output_path), "ready", "")

    def remember(self, source_key: tuple[str, ...], result: ThumbnailResult) -> None:
        if result.status == "ready":
            self.results[source_key] = result


class UnityThumbnailBundle:
    def __init__(
        self,
        images: list[tuple[str, object]],
        fallback_images: list[tuple[int, object]],
    ):
        # Keep ObjectReader instances instead of eagerly decoding every image in
        # the bundle.  A thumbnail bundle can contain hundreds of textures, but
        # each item normally needs only one of them.
        self.images = images
        self.fallback_images = fallback_images
        self.images_by_key: dict[str, list[object]] = {}
        self._image_cache: dict[int, object | None] = {}
        for name, asset in images:
            for key in asset_lookup_keys(name):
                self.images_by_key.setdefault(key, []).append(asset)

    @classmethod
    def from_bytes(cls, bundle_bytes: bytes) -> "UnityThumbnailBundle | ThumbnailResult":
        if UnityPy is None:
            return ThumbnailResult("", "error", "UnityPy is not available")

        try:
            env = UnityPy.load(bundle_bytes)
        except Exception as exc:  # noqa: BLE001 - keep indexing resilient.
            return ThumbnailResult("", "error", f"UnityPy load failed: {exc}")

        try:
            if not env.container and not env.objects:
                return ThumbnailResult("", "error", "UnityPy loaded no objects")

            images: list[tuple[str, object]] = []
            fallback_images: list[tuple[int, object]] = []
            for container_path, obj in env.container.items():
                name = str(container_path)
                images.append((name, obj))
                rank = fallback_thumbnail_rank(name)
                if rank:
                    fallback_images.append((rank, obj))

            for obj in env.objects:
                if getattr(getattr(obj, "type", None), "name", "") not in {
                    "Texture2D",
                    "Sprite",
                }:
                    continue
                try:
                    name = str(obj.peek_name() or "")
                except Exception:  # noqa: BLE001 - some UnityPy readers lack peek_name.
                    continue
                if not name:
                    continue
                images.append((name, obj))
                rank = fallback_thumbnail_rank(str(name))
                if rank:
                    fallback_images.append((rank, obj))
            return cls(images, fallback_images)
        except Exception as exc:  # noqa: BLE001 - a broken asset should not abort DB build.
            return ThumbnailResult("", "error", f"thumbnail extract failed: {exc}")

    def write_thumbnail(self, thumb_tex: str, output_path: Path) -> ThumbnailResult:
        image = self.find_image(thumb_tex)
        if image is not None:
            return write_unity_thumbnail_image(image, output_path)
        return ThumbnailResult("", "missing", "thumbnail asset not found")

    def find_image(self, thumb_tex: str) -> object | None:
        for key in asset_lookup_keys(thumb_tex):
            for asset in self.images_by_key.get(key, []):
                image = self._read_image(asset)
                if image is not None:
                    return image
        if self.fallback_images:
            for _rank, asset in sorted(self.fallback_images, key=lambda item: item[0]):
                image = self._read_image(asset)
                if image is not None:
                    return image
        return None

    def _read_image(self, asset: object) -> object | None:
        """Decode one asset at most once, only after it has been selected."""
        cache_key = id(asset)
        if cache_key in self._image_cache:
            return self._image_cache[cache_key]
        try:
            data = asset.read()
            image = getattr(data, "image", None)
        except Exception:  # noqa: BLE001 - skip individual assets UnityPy cannot decode.
            image = None
        self._image_cache[cache_key] = image
        return image


def find_zip_member(
    zf: zipfile.ZipFile,
    normalized_path: str,
    index: ZipMemberIndex | None = None,
) -> str | None:
    if index is not None:
        return index.find_member(normalized_path)
    target_keys = zip_path_match_keys(normalized_path)
    for name in zf.namelist():
        if zip_path_match_keys(name) & target_keys:
            return name
    return None


def find_zip_directory(
    zf: zipfile.ZipFile,
    normalized_path: str,
    index: ZipMemberIndex | None = None,
) -> str | None:
    if index is not None:
        return index.find_directory(normalized_path)
    target_keys = {key.rstrip("/") for key in zip_path_match_keys(normalized_path)}
    target_keys.discard("")
    if not target_keys:
        return None
    for name in zf.namelist():
        normalized = normalize_zip_path(name).rstrip("/")
        name_keys = {key.rstrip("/") for key in zip_path_match_keys(normalized)}
        if name_keys & target_keys:
            return normalized
        if any(name_key.startswith(f"{target}/") for name_key in name_keys for target in target_keys):
            return normalize_zip_path(normalized_path).rstrip("/")
    return None


def zip_path_match_keys(path: str) -> set[str]:
    normalized = normalize_zip_path(path)
    if not normalized:
        return set()

    keys = {normalized.lower()}
    try:
        raw_name = normalized.encode("cp437")
    except UnicodeEncodeError:
        return keys

    for encoding in ("gb18030", "cp932"):
        try:
            repaired = raw_name.decode(encoding)
        except UnicodeDecodeError:
            continue
        keys.add(normalize_zip_path(repaired).lower())
    return keys


def unity3d_directory_fallback_path(reference: str) -> str:
    normalized = normalize_zip_path(reference)
    if is_unity3d_path(normalized):
        return normalize_zip_path(str(Path(normalized).with_suffix("")))
    return normalized


def find_zip_unity3d_or_directory(
    zf: zipfile.ZipFile,
    reference: str,
    index: ZipMemberIndex | None = None,
) -> str | None:
    member = find_zip_member(zf, reference, index)
    if member is not None:
        return member
    return find_zip_directory(zf, unity3d_directory_fallback_path(reference), index)


def resolve_game_unity3d_or_directory(game_dir: Path, reference: str) -> Path | None:
    file_path = resolve_game_abdata_path(game_dir, reference)
    if file_path.is_file():
        return file_path
    directory_path = resolve_game_abdata_path(game_dir, unity3d_directory_fallback_path(reference))
    if directory_path.is_dir():
        return directory_path
    return None


def unity3d_reference_paths(item: CsvItem) -> list[str]:
    paths: list[str] = []
    main_path = normalize_abdata_path(item.main_manifest, item.main_ab)
    if main_path and is_unity3d_path(main_path):
        paths.append(main_path)

    tex_path = normalize_abdata_path("abdata", item.tex_ab)
    if tex_path and is_unity3d_path(tex_path):
        paths.append(tex_path)

    thumb_path = normalize_abdata_path("abdata", item.thumb_ab)
    if thumb_path and is_unity3d_path(thumb_path):
        paths.append(thumb_path)

    seen: set[str] = set()
    result: list[str] = []
    for path in paths:
        key = path.lower()
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def main_unity3d_reference_paths(item: CsvItem) -> list[str]:
    main_path = normalize_abdata_path(item.main_manifest, item.main_ab)
    if main_path and is_unity3d_path(main_path):
        return [main_path]
    return []


def item_unity3d_reference_roles(item: CsvItem) -> list[tuple[str, str]]:
    """Return distinct MainAB/TexAB references with their CSV roles."""
    references: list[tuple[str, str]] = []
    main_path = normalize_abdata_path(item.main_manifest, item.main_ab)
    if main_path and is_unity3d_path(main_path):
        references.append((main_path, "main"))

    tex_path = normalize_abdata_path("abdata", item.tex_ab)
    if tex_path and is_unity3d_path(tex_path):
        if not main_path or tex_path.casefold() != main_path.casefold():
            references.append((tex_path, "tex"))
    return references


def is_common_game_chara_path(reference: str) -> bool:
    """Whether a game resource path is under the shared chara/00..60 area."""
    normalized = normalize_zip_path(reference).casefold()
    if normalized.startswith("abdata/"):
        normalized = normalized.removeprefix("abdata/")
    parts = normalized.split("/")
    if len(parts) < 3 or parts[0] != "chara":
        return False
    slot = parts[1]
    return len(slot) == 2 and slot.isdigit() and 0 <= int(slot) <= 60


def unity3d_provider_lookup_keys(reference: str) -> set[str]:
    normalized = normalize_abdata_path("abdata", reference)
    keys = set(zip_path_match_keys(normalized))
    if is_unity3d_path(normalized):
        keys.update(zip_path_match_keys(unity3d_directory_fallback_path(normalized)))
    return keys


def find_other_unity3d_providers(
    provider_index: dict[str, list[Unity3dProvider]] | None,
    reference: str,
    current_zipmod_path: str = "",
) -> list[Unity3dProvider]:
    if not provider_index:
        return []
    current_key = str(Path(current_zipmod_path).resolve()).casefold() if current_zipmod_path else ""
    providers: list[Unity3dProvider] = []
    seen_paths: set[str] = set()
    for key in unity3d_provider_lookup_keys(reference):
        for provider in provider_index.get(key, []):
            provider_key = str(Path(provider.zipmod_path).resolve()).casefold()
            if provider_key == current_key or provider_key in seen_paths:
                continue
            seen_paths.add(provider_key)
            providers.append(provider)
    return sorted(providers, key=lambda provider: provider.zipmod_path.casefold())


def provider_unity3d_reference_count(provider: Unity3dProvider, reference: str) -> int:
    """Count provider items that still reference a supplied Unity3D resource."""
    target_keys = unity3d_provider_lookup_keys(reference)
    if not target_keys:
        return 0
    count = 0
    try:
        with zipfile.ZipFile(provider.zipmod_path, "r") as zf:
            for item in iter_open_zip_csv_items(zf):
                if item.parse_status != "ok":
                    continue
                item_keys = {
                    key
                    for item_reference in unity3d_reference_paths(item)
                    for key in unity3d_provider_lookup_keys(item_reference)
                }
                if target_keys & item_keys:
                    count += 1
    except ZIPMOD_READ_ERRORS:
        return 0
    return count


def item_error_unity3d_reference_paths(item: CsvItem) -> list[str]:
    return [path for path, _role in item_unity3d_reference_roles(item)]


def find_zip_resource_image(
    zf: zipfile.ZipFile,
    item: CsvItem,
    index: ZipMemberIndex | None = None,
) -> str | None:
    for resource_path in resource_image_candidates(item):
        member = find_zip_member(zf, resource_path, index)
        if member is not None:
            return member
    return None


def thumbnail_image_file_names(thumb_tex: str) -> list[str]:
    texture_name = normalize_zip_path(thumb_tex)
    if not texture_name:
        return []

    candidate_names = {texture_name}
    if not is_image_path(texture_name):
        candidate_names.update(f"{texture_name}{suffix}" for suffix in (".png", ".jpg", ".jpeg", ".tga"))
    return sorted(candidate_names)


def main_ab_thumbnail_image_candidates(item: CsvItem) -> list[str]:
    if not item.main_ab or not item.thumb_tex:
        return []

    main_path = normalize_abdata_path(item.main_manifest, item.main_ab)
    if not main_path:
        return []
    if is_unity3d_path(main_path):
        source_dir = Path(main_path).parent.as_posix()
    else:
        source_dir = unity3d_directory_fallback_path(main_path).rstrip("/")
    if source_dir in {"", "."}:
        return []

    paths = [f"{source_dir}/{name}" for name in thumbnail_image_file_names(item.thumb_tex)]
    seen: set[str] = set()
    result: list[str] = []
    for path in paths:
        normalized = normalize_zip_path(path)
        key = normalized.lower()
        if key not in seen:
            seen.add(key)
            result.append(normalized)
    return result


def find_zip_direct_image_by_name(
    zf: zipfile.ZipFile,
    thumb_tex: str,
) -> str | None:
    candidate_keys = {normalize_zip_path(name).lower() for name in thumbnail_image_file_names(thumb_tex)}
    if not candidate_keys:
        return None

    matches: list[str] = []
    for name in zf.namelist():
        normalized = normalize_zip_path(name)
        if not normalized.lower().startswith("abdata/") or not is_image_path(normalized):
            continue
        if Path(normalized).name.lower() in candidate_keys:
            matches.append(name)
    if not matches:
        return None
    return sorted(matches, key=lambda value: (len(normalize_zip_path(value)), normalize_zip_path(value).lower()))[0]


def resolve_game_resource_image(game_dir: Path, item: CsvItem) -> Path | None:
    for resource_path in resource_image_candidates(item):
        candidate = game_dir / normalize_zip_path(resource_path)
        if candidate.is_file():
            return candidate
    return None


def resolve_game_abdata_path(game_dir: Path, abdata_path: str) -> Path:
    normalized = normalize_zip_path(abdata_path)
    if normalized.lower().startswith("abdata/"):
        normalized = normalized[len("abdata/") :]
    return game_dir / "abdata" / normalized


def inspect_unity3d_status(
    game_dir: Path,
    zf: zipfile.ZipFile,
    item: CsvItem,
    index: ZipMemberIndex | None = None,
    provider_index: dict[str, list[Unity3dProvider]] | None = None,
    current_zipmod_path: str = "",
) -> Unity3dStatus:
    if item.parse_status != "ok":
        return Unity3dStatus("", "")

    reference_roles = item_unity3d_reference_roles(item)
    references = [path for path, _role in reference_roles]
    if not references:
        if find_zip_resource_image(zf, item, index) is not None:
            return Unity3dStatus("in_mod", "")
        game_resource = resolve_game_resource_image(game_dir, item)
        if game_resource is not None:
            return Unity3dStatus("not_in_mod", f"found in game abdata: {game_resource}", "game_abdata")
        return Unity3dStatus("missing", "no .unity3d path referenced by MainAB")

    found_in_game: list[str] = []
    found_in_other_mod: list[str] = []
    missing: list[str] = []
    for reference, role in reference_roles:
        if find_zip_unity3d_or_directory(zf, reference, index) is not None:
            continue
        game_resource = resolve_game_unity3d_or_directory(game_dir, reference)
        providers = find_other_unity3d_providers(
            provider_index,
            reference,
            current_zipmod_path,
        )
        if game_resource is not None or providers:
            # The shared game chara/00..60 resources are intentionally not
            # treated as a per-mod dependency, even when the local game copy
            # has been replaced by another zipmod's provider.
            if is_common_game_chara_path(reference):
                continue
        if providers:
            found_in_other_mod.append(reference)
            continue
        if game_resource is not None:
            found_in_game.append(reference)
            continue
        if role == "main":
            missing.append(reference)

    if missing:
        return Unity3dStatus("missing", "missing: " + ", ".join(missing))
    if found_in_other_mod:
        return Unity3dStatus(
            "not_in_mod",
            "provided by other zipmod: " + ", ".join(found_in_other_mod),
            "other_zipmod",
        )
    if found_in_game:
        return Unity3dStatus(
            "not_in_mod",
            "found in game abdata: " + ", ".join(found_in_game),
            "game_abdata",
        )
    return Unity3dStatus("in_mod", "")


def summarize_zipmod_unity3d_status(conn: sqlite3.Connection, zipmod_id: int) -> dict[str, int | str]:
    counts = {"in_mod": 0, "not_in_mod": 0, "in_game": 0, "other_mod": 0, "missing": 0, "error": 0}
    for row in conn.execute(
        """
        SELECT unity3d_status, unity3d_source, COUNT(*) AS count
        FROM mod_items
        WHERE zipmod_id = ? AND unity3d_status != ''
        GROUP BY unity3d_status, unity3d_source
        """,
        (zipmod_id,),
    ):
        status = str(row["unity3d_status"])
        if status in counts:
            counts[status] += int(row["count"])
        if status == "not_in_mod":
            if str(row["unity3d_source"] or "") == "other_zipmod":
                counts["other_mod"] += int(row["count"])
            else:
                counts["in_game"] += int(row["count"])

    if counts["error"]:
        status = "error"
    elif counts["missing"]:
        status = "missing"
    elif counts["not_in_mod"]:
        status = "not_in_mod"
    elif counts["in_mod"]:
        status = "in_mod"
    else:
        status = ""

    missing_examples = [
        row["unity3d_error"]
        for row in conn.execute(
            """
            SELECT DISTINCT unity3d_error
            FROM mod_items
            WHERE zipmod_id = ? AND unity3d_status IN ('missing', 'error') AND unity3d_error != ''
            ORDER BY id
            LIMIT 3
            """,
            (zipmod_id,),
        )
    ]
    error = " | ".join(missing_examples)
    return {
        "status": status,
        "in_mod": counts["in_mod"],
        "not_in_mod": counts["not_in_mod"],
        "in_game": counts["in_game"],
        "other_mod": counts["other_mod"],
        "missing": counts["missing"],
        "error": error,
    }


def zipmod_unity3d_diagnostics(
    zipmod_id: int,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (zipmod_id,)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        game_dir = resolve_game_dir_from_zipmod(zipmod["file_path"], zipmod["relative_path"], conn=conn)
        issues_by_path: dict[str, dict] = {}
        provider_reference_count_cache: dict[tuple[str, str], int] = {}
        has_unreadable_dependency = bool(
            conn.execute(
                """
                SELECT 1
                FROM zipmod_unity3d_dependencies
                WHERE zipmod_id = ? AND read_status = 'unreadable'
                LIMIT 1
                """,
                (zipmod_id,),
            ).fetchone()
        )
        item_rows = conn.execute(
            """
               SELECT id, item_id, name, kind, csv_path, main_manifest, main_ab, main_data,
                   tex_ab, thumb_ab, thumb_tex, unity3d_status, unity3d_source, unity3d_error
            FROM mod_items
            WHERE zipmod_id = ?
              AND (
                  unity3d_status IN ('not_in_mod', 'in_game', 'missing', 'error')
                  OR (? = 1 AND parse_status = 'ok')
              )
            ORDER BY csv_path, item_id
            """,
            (zipmod_id, int(has_unreadable_dependency)),
        ).fetchall()

        dependency_records = [
            {
                "resource_path": row["resource_path"],
                "read_status": row["read_status"],
                "read_error": row["read_error"],
            }
            for row in conn.execute(
                """
                SELECT resource_path, read_status, read_error
                FROM zipmod_unity3d_dependencies
                WHERE zipmod_id = ?
                """,
                (zipmod_id,),
            )
        ]

        zipmod_path = Path(zipmod["file_path"])
        provider_index = load_unity3d_provider_index(conn)
        try:
            with zipfile.ZipFile(zipmod_path, "r") as zf:
                zip_index = ZipMemberIndex(zf)
                for item in item_rows:
                    csv_item = CsvItem(
                        csv_path=item["csv_path"],
                        item_id=item["item_id"],
                        kind=item["kind"],
                        name=item["name"],
                        main_manifest=item["main_manifest"],
                        main_ab=item["main_ab"],
                        main_data=item["main_data"],
                        tex_ab=item["tex_ab"],
                        thumb_ab=item["thumb_ab"],
                        thumb_tex=item["thumb_tex"],
                        parse_status="ok",
                        parse_error="",
                    )
                    unreadable_status = unreadable_unity3d_dependency_status(
                        csv_item,
                        dependency_records,
                    )
                    resolved_status = (
                        unreadable_status
                        if unreadable_status is not None
                        else Unity3dStatus(
                            str(item["unity3d_status"] or ""),
                            str(item["unity3d_error"] or ""),
                            str(item["unity3d_source"] or ""),
                        )
                        if item["unity3d_status"] == "error"
                        else inspect_unity3d_status(
                            game_dir,
                            zf,
                            csv_item,
                            zip_index,
                            provider_index,
                            str(zipmod_path),
                        )
                    )
                    if (
                        resolved_status.status != item["unity3d_status"]
                        or resolved_status.source != str(item["unity3d_source"] or "")
                        or resolved_status.error != str(item["unity3d_error"] or "")
                    ):
                        conn.execute(
                            """
                            UPDATE mod_items
                            SET unity3d_status = ?, unity3d_source = ?, unity3d_error = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                resolved_status.status,
                                resolved_status.source,
                                resolved_status.error,
                                utc_now(),
                                item["id"],
                            ),
                        )
                    if resolved_status.status == "in_mod":
                        continue
                    if resolved_status.status == "error":
                        references = unreadable_unity3d_dependency_references(
                            csv_item,
                            dependency_records,
                        ) or main_unity3d_reference_paths(csv_item) or [item["main_ab"] or "__unity3d_error__"]
                        for reference in references:
                            issue = issues_by_path.setdefault(
                                reference,
                                {
                                    "type": "unity3d",
                                    "status": "error",
                                    "path": reference,
                                    "game_path": "",
                                    "affected_count": 0,
                                    "affected_items": [],
                                    "solution": "",
                                    "repair_action": "",
                                },
                            )
                            issue["status"] = "error"
                            issue["affected_count"] += 1
                            if len(issue["affected_items"]) < 8:
                                issue["affected_items"].append(
                                    {
                                        "id": item["id"],
                                        "item_id": item["item_id"],
                                        "name": item["name"],
                                        "csv_path": item["csv_path"],
                                        "error": resolved_status.error,
                                    }
                                )
                        continue
                    tex_reference = normalize_abdata_path("abdata", csv_item.tex_ab).casefold()
                    for reference, role in item_unity3d_reference_roles(csv_item):
                        if find_zip_unity3d_or_directory(zf, reference) is not None:
                            continue
                        game_path = resolve_game_abdata_path(game_dir, reference)
                        game_resource = resolve_game_unity3d_or_directory(game_dir, reference)
                        providers = find_other_unity3d_providers(
                            provider_index,
                            reference,
                            str(zipmod_path),
                        )
                        if game_resource is None and not providers:
                            if role == "tex":
                                continue
                            status = "missing"
                        else:
                            if is_common_game_chara_path(reference):
                                continue
                            status = "not_in_mod"
                        effective_status = "not_in_mod" if providers or game_resource is not None else status
                        source = (
                            "other_zipmod"
                            if providers
                            else "game_abdata"
                            if game_resource is not None
                            else ""
                        )
                        issue = issues_by_path.setdefault(
                            reference,
                            {
                                "type": "unity3d",
                                "status": "missing" if effective_status == "missing" else "not_in_mod",
                                "path": reference,
                                "game_path": str(game_path) if game_resource is not None else "",
                                "source": source,
                                "other_zipmods": [],
                                "transfer_mode": "",
                                "affected_count": 0,
                                "affected_items": [],
                                "solution": "",
                                "repair_action": "",
                            },
                        )
                        issue["status"] = (
                            "missing"
                            if issue["status"] == "missing" or effective_status == "missing"
                            else "not_in_mod"
                        )
                        if providers:
                            issue["source"] = "other_zipmod"
                            issue["game_path"] = str(game_path) if game_resource is not None else issue["game_path"]
                            existing_provider_paths = {
                                str(provider["path"])
                                for provider in issue["other_zipmods"]
                            }
                            for provider in providers:
                                if provider.zipmod_path in existing_provider_paths:
                                    continue
                                provider_cache_key = (
                                    str(Path(provider.zipmod_path).resolve()).casefold(),
                                    normalize_zip_path(reference).casefold(),
                                )
                                if provider_cache_key not in provider_reference_count_cache:
                                    provider_reference_count_cache[provider_cache_key] = provider_unity3d_reference_count(
                                        provider, reference
                                    )
                                provider_usage_count = provider_reference_count_cache[provider_cache_key]
                                issue["other_zipmods"].append(
                                    {
                                        "path": provider.zipmod_path,
                                        "relative_path": provider.relative_path,
                                        "guid": provider.guid,
                                        "resource_path": provider.resource_path,
                                        "member_path": provider.member_path,
                                        "source_kind": provider.source_kind,
                                        "reference_count": provider_usage_count,
                                    }
                                )
                            issue["transfer_mode"] = (
                                "copy"
                                if any(int(provider.get("reference_count") or 0) > 0 for provider in issue["other_zipmods"])
                                else "move"
                            )
                        elif game_resource is not None and issue["source"] != "other_zipmod":
                            issue["source"] = "game_abdata"
                        reference_fields = issue.setdefault("reference_fields", [])
                        if role == "main" and "MainAB" not in reference_fields:
                            reference_fields.insert(0, "MainAB")
                        if reference.casefold() == tex_reference and "TexAB" not in reference_fields:
                            reference_fields.append("TexAB")
                        issue["affected_count"] += 1
                        if len(issue["affected_items"]) < 8:
                            issue["affected_items"].append(
                                {
                                    "id": item["id"],
                                    "item_id": item["item_id"],
                                    "name": item["name"],
                                    "csv_path": item["csv_path"],
                                }
                            )
        except ZIPMOD_READ_ERRORS as exc:
            return {"ok": False, "error": f"Cannot read zipmod: {exc}"}

        summary = summarize_zipmod_unity3d_status(conn, zipmod_id)
        conn.execute(
            """
            UPDATE zipmods
            SET unity3d_status = ?,
                unity3d_not_in_mod_count = ?,
                unity3d_in_mod_count = ?,
                unity3d_in_game_count = ?,
                unity3d_other_mod_count = ?,
                unity3d_missing_count = ?,
                unity3d_error = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                summary["status"],
                summary["not_in_mod"],
                summary["in_mod"],
                summary["in_game"],
                summary["other_mod"],
                summary["missing"],
                summary["error"],
                utc_now(),
                zipmod_id,
            ),
        )
        conn.commit()
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (zipmod_id,)).fetchone()

        issues = sorted(issues_by_path.values(), key=lambda issue: (issue["status"], issue["path"]))
        for issue in issues:
            if issue["status"] == "error":
                issue["solution"] = "This unity3d file exists in the zipmod, but UnityPy could not parse usable Unity resources from it. Reinstall or replace the source mod, then rebuild the database."
                issue["repair_action"] = ""
            elif issue["status"] == "not_in_mod":
                if issue.get("source") == "other_zipmod":
                    if issue.get("transfer_mode") == "copy":
                        issue["solution"] = "Another zipmod still uses this unity3d file, so copy it into the current zipmod and keep the provider file."
                        issue["repair_action"] = "copy_from_other_zipmod"
                    else:
                        issue["solution"] = "No other item in the provider zipmod uses this unity3d file, so move it into the current zipmod."
                        issue["repair_action"] = "move_from_other_zipmod"
                else:
                    issue["solution"] = "Move this unity3d file from game abdata into the zipmod at the CSV-referenced path."
                    issue["repair_action"] = "copy_into_zipmod"
            else:
                issue["solution"] = "Find or reinstall the missing unity3d file, then rebuild the database."
                issue["repair_action"] = ""

        manifest_issue = None
        if not str(zipmod["author"] or "").strip():
            manifest_issue = {
                "type": "manifest_author",
                "status": "missing",
                "path": "__manifest_author_missing__",
                "affected_count": 1,
                "affected_items": [
                    {
                        "id": zipmod["id"],
                        "item_id": zipmod["guid"],
                        "name": zipmod["name"] or zipmod["file_name"],
                        "csv_path": "manifest.xml",
                        "author": "",
                    }
                ],
                "solution": "Enter an author name and write it back into manifest.xml.",
                "repair_action": "update_manifest_author",
            }

        duplicate_rows = [
            {
                "id": row["id"],
                "item_id": row["file_name"],
                "name": row["file_name"],
                "csv_path": row["relative_path"],
                "file_path": row["file_path"],
                "version": row["version"],
                "author": row["author"],
                "file_size": row["file_size"],
                "modified_at": row["modified_at"],
            }
            for row in conn.execute(
                """
                SELECT id, file_path, relative_path, file_name, version, author, file_size, modified_at
                FROM duplicate_zipmods
                WHERE guid = ?
                ORDER BY modified_at DESC, file_name COLLATE NOCASE
                """,
                (zipmod["guid"],),
            )
        ]

        thumbnail_items = [
            {
                "id": row["id"],
                "item_id": row["item_id"],
                "name": row["name"],
                "csv_path": row["csv_path"],
                "thumb_ab": row["thumb_ab"],
                "thumb_tex": row["thumb_tex"],
                "thumbnail_status": row["thumbnail_status"],
                "thumbnail_error": row["thumbnail_error"],
                "thumbnail_error_detail": thumbnail_error_detail(row["thumbnail_error"]),
            }
            for row in conn.execute(
                """
                SELECT id, item_id, name, csv_path, thumb_ab, thumb_tex, thumbnail_status, thumbnail_error
                FROM mod_items
                WHERE zipmod_id = ?
                  AND parse_status = 'ok'
                  AND COALESCE(item_domain, 'mod') != 'studio'
                  AND TRIM(COALESCE(kind, '')) NOT IN ('500', '501')
                  AND (thumbnail_status = '' OR thumbnail_status NOT IN ('ready', 'ok'))
                ORDER BY csv_path, item_id
                """,
                (zipmod_id,),
            )
        ]
        item_count = int(zipmod["item_count"] or 0)
        file_size = int(zipmod["file_size"] or 0)
        has_large_uncompressed_average = (
            int(zipmod["unity3d_uncompressed_count"] or 0) > 0
            and item_count > 0
            and file_size / item_count > UNCOMPRESSED_UNITY3D_AVERAGE_SIZE_BYTES
        )
        uncompressed_dependencies = []
        if has_large_uncompressed_average:
            uncompressed_dependencies = [
                str(row["resource_path"] or "")
                for row in conn.execute(
                    """
                    SELECT resource_path
                    FROM zipmod_unity3d_dependencies
                    WHERE zipmod_id = ?
                      AND compression = 'none'
                      AND read_status = 'readable'
                    ORDER BY resource_path COLLATE NOCASE
                    """,
                    (zipmod_id,),
                )
                if str(row["resource_path"] or "").strip()
            ]
        if uncompressed_dependencies:
            issues.append(
                {
                    "type": "unity3d_compression",
                    "status": "uncompressed",
                    "path": "__unity3d_uncompressed__",
                    "affected_count": len(uncompressed_dependencies),
                    "affected_items": [
                        {
                            "id": f"unity3d:{resource_path}",
                            "item_id": resource_path,
                            "name": Path(resource_path).name or resource_path,
                            "csv_path": "",
                        }
                        for resource_path in uncompressed_dependencies
                    ],
                    "solution": "Repack or convert the referenced Unity3D files with block compression, then rebuild the database.",
                    "repair_action": "repack_unity3d_lzma",
                }
            )
        if thumbnail_items:
            issues.append(
                {
                    "type": "thumbnail",
                    "status": "missing",
                    "path": "__thumbnail_missing__",
                    "affected_count": len(thumbnail_items),
                    "affected_items": thumbnail_items,
                    "solution": "Choose an image for a single affected item. Star_Manager imports it into the zipmod and updates that item's CSV ThumbAB/ThumbTex fields.",
                    "repair_action": "import_thumbnail",
                }
            )
        if duplicate_rows:
            issues.append(
                {
                    "type": "duplicate_zipmod",
                    "status": "duplicate",
                    "path": "__duplicate_zipmod__",
                    "affected_count": len(duplicate_rows),
                    "affected_items": duplicate_rows,
                    "solution": "Remove the duplicate zipmod files, then keep only the primary record in the library.",
                    "repair_action": "cleanup_duplicate_zipmods",
                }
            )
        if manifest_issue is not None:
            issues.insert(0, manifest_issue)

        return {
            "ok": True,
            "zipmod": {
                "id": zipmod["id"],
                "name": zipmod["name"] or zipmod["file_name"],
                "file_path": zipmod["file_path"],
                "unity3d_status": zipmod["unity3d_status"],
                "unity3d_in_mod_count": zipmod["unity3d_in_mod_count"],
                "unity3d_in_game_count": zipmod["unity3d_in_game_count"],
                "unity3d_missing_count": zipmod["unity3d_missing_count"],
                "unity3d_uncompressed_count": zipmod["unity3d_uncompressed_count"],
            },
            "can_delete": int(zipmod["unity3d_missing_count"] or 0) > 0
            and int(zipmod["unity3d_in_mod_count"] or 0) == 0
            and int(zipmod["unity3d_in_game_count"] or 0) == 0,
            "issues": issues,
        }
    finally:
        conn.close()


def thumbnail_error_detail(error: str) -> str:
    if not error:
        return "缩略图缓存未生成，数据库没有记录具体错误。"
    if error == "ThumbAB and ThumbTex are empty":
        return "CSV 未填写 ThumbAB/ThumbTex，无法定位缩略图资源。"
    if error == "ThumbTex is empty":
        return "CSV 未填写 ThumbTex，无法定位缩略图贴图资源。"
    if error.startswith("thumbnail source not found: "):
        path = error.removeprefix("thumbnail source not found: ").strip()
        return f"缩略图源文件不存在：{path}"
    if error == "thumbnail asset not found":
        return "缩略图 Unity3D 文件存在，但没有找到 ThumbTex 指向的贴图资源。"
    if error.startswith("UnityPy load failed: "):
        detail = error.removeprefix("UnityPy load failed: ").strip()
        return f"\u7f29\u7565\u56fe Unity3D \u6587\u4ef6\u65e0\u6cd5\u6253\u5f00\u6216\u8bfb\u53d6\u5931\u8d25\uff1a{detail}"
    if error == "UnityPy loaded no objects":
        return "\u7f29\u7565\u56fe Unity3D \u6587\u4ef6\u53ef\u52a0\u8f7d\uff0c\u4f46\u6ca1\u6709\u89e3\u6790\u51fa\u4efb\u4f55\u8d44\u6e90\uff0c\u7591\u4f3c\u6587\u4ef6\u5185\u5bb9\u4e0d\u53ef\u8bfb\u6216\u4e0d\u662f\u6709\u6548\u7684 Unity \u8d44\u6e90\u5305\u3002"
    if error.startswith("thumbnail extract failed: "):
        detail = error.removeprefix("thumbnail extract failed: ").strip()
        return f"缩略图资源提取或解码失败：{detail}"
    if error.startswith("Bad CRC-32"):
        return f"zipmod 内缩略图源文件校验失败：{error}"
    return error


def cleanup_duplicate_zipmods(
    zipmod_id: int,
    duplicate_ids: Iterable[int] | None = None,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        try:
            ids_set = {int(value) for value in (duplicate_ids or []) if str(value).strip()}
        except (TypeError, ValueError):
            return {"ok": False, "error": "duplicate_ids must contain numeric ids"}
        if duplicate_ids is not None and not ids_set:
            return {"ok": False, "error": "No duplicate ids selected"}
        params: list[object] = [zipmod["guid"]]
        id_filter = ""
        if ids_set:
            placeholders = ",".join("?" for _ in ids_set)
            id_filter = f" AND id IN ({placeholders})"
            params.extend(sorted(ids_set))

        duplicates = conn.execute(
            f"""
            SELECT id, file_path, file_name, relative_path, file_size
            FROM duplicate_zipmods
            WHERE guid = ?{id_filter}
            """,
            params,
        ).fetchall()
        if not duplicates:
            return {"ok": False, "error": "No duplicate zipmods found"}

        removed: list[str] = []
        skipped: list[str] = []
        cleared_ids: list[int] = []
        freed_bytes = 0
        for row in duplicates:
            duplicate_id = int(row["id"])
            dup_path = Path(row["file_path"]).resolve()
            if dup_path.is_file():
                try:
                    trash_record = move_to_trash(
                        dup_path,
                        "mods",
                        name=str(row["file_name"] or dup_path.stem),
                        metadata={
                            "game_dir": resolve_game_dir_from_zipmod(
                                str(dup_path), str(row["relative_path"] or ""),

                                conn=conn,
                            ),
                            "relative_path": str(row["relative_path"] or ""),
                            "guid": str(zipmod["guid"] or ""),
                            "reason": "duplicate_cleanup",
                        },
                    )
                    removed.append(str(dup_path))
                    cleared_ids.append(duplicate_id)
                    freed_bytes += int(row["file_size"] or 0)
                except OSError as exc:
                    skipped.append(f"{dup_path}: {exc}")
            else:
                skipped.append(str(dup_path))
                cleared_ids.append(duplicate_id)

        if cleared_ids:
            placeholders = ",".join("?" for _ in cleared_ids)
            with conn:
                conn.execute(
                    f"DELETE FROM duplicate_zipmods WHERE guid = ? AND id IN ({placeholders})",
                    [zipmod["guid"], *cleared_ids],
                )

        return {
            "ok": True,
            "message": f"Removed {len(removed)} duplicate zipmod file(s)",
            "removed": removed,
            "skipped": skipped,
            "cleared_ids": cleared_ids,
            "freed_bytes": freed_bytes,
            "guid": zipmod["guid"],
        }
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def delete_primary_and_promote_duplicate(
    zipmod_id: int,
    duplicate_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    try:
        duplicate_id = int(duplicate_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "duplicate_id must be numeric"}
    if duplicate_id <= 0:
        return {"ok": False, "error": "duplicate_id must be positive"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        duplicate = conn.execute(
            """
            SELECT *
            FROM duplicate_zipmods
            WHERE id = ? AND guid = ?
            """,
            (duplicate_id, zipmod["guid"]),
        ).fetchone()
        if duplicate is None:
            return {"ok": False, "error": f"Duplicate zipmod not found: {duplicate_id}"}

        promoted_path = Path(str(duplicate["file_path"])).resolve()
        if not promoted_path.is_file():
            return {"ok": False, "error": f"Promoted duplicate file is missing: {promoted_path}"}

        promoted_manifest = read_manifest(promoted_path)
        if promoted_manifest.guid != zipmod["guid"]:
            return {"ok": False, "error": "Promoted duplicate GUID does not match primary GUID"}
        if promoted_manifest.scan_status != "ok":
            return {"ok": False, "error": promoted_manifest.scan_error or promoted_manifest.scan_status}

        stat = promoted_path.stat()
        promoted = ZipmodCandidate(
            manifest=promoted_manifest,
            path=promoted_path,
            relative_path=str(duplicate["relative_path"] or ""),
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        primary_path = Path(str(zipmod["file_path"])).resolve()
        removed_primary_file = False
        if primary_path.is_file():
            move_to_trash(
                primary_path,
                "mods",
                name=str(zipmod["name"] or zipmod["file_name"] or primary_path.stem),
                metadata={
                    "game_dir": resolve_game_dir_from_zipmod(
                        str(primary_path), str(zipmod["relative_path"] or ""),

                        conn=conn,
                    ),
                    "relative_path": str(zipmod["relative_path"] or ""),
                    "guid": str(zipmod["guid"] or ""),
                    "reason": "promote_duplicate",
                },
            )
            removed_primary_file = True

        now = utc_now()
        game_dir = resolve_game_dir_from_zipmod(str(promoted.path), promoted.relative_path, conn=conn)
        prepared = None
        item_count = 0
        duplicate_items = 0

        from star_manager.services.mod_database import prepare_mod_items, replace_mod_items

        prepared = prepare_mod_items(
            game_dir,
            promoted,
            thumbnail_dir,
            load_unity3d_provider_index(conn),
        )
        with conn:
            promoted_zipmod_id = upsert_zipmod(conn, promoted, now)
            item_count, duplicate_items = replace_mod_items(conn, promoted_zipmod_id, promoted, prepared, now)
            conn.execute("DELETE FROM duplicate_zipmods WHERE id = ?", (duplicate_id,))
            if not removed_primary_file and primary_path.is_file():
                conn.execute(
                    """
                    INSERT OR REPLACE INTO duplicate_zipmods (
                        guid, primary_zipmod_id, file_path, relative_path, file_name,
                        version, author, file_size, modified_at, reason, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'duplicate_guid', ?, ?)
                    """,
                    (
                        zipmod["guid"],
                        promoted_zipmod_id,
                        str(primary_path),
                        str(zipmod["relative_path"] or ""),
                        str(zipmod["file_name"] or primary_path.name),
                        str(zipmod["version"] or ""),
                        str(zipmod["author"] or ""),
                        int(zipmod["file_size"] or 0),
                        str(zipmod["modified_at"] or ""),
                        now,
                        now,
                    ),
                )
            conn.execute(
                "DELETE FROM duplicate_zipmods WHERE guid = ? AND file_path = ?",
                (zipmod["guid"], str(promoted.path)),
            )
            conn.execute(
                "UPDATE duplicate_zipmods SET primary_zipmod_id = ?, updated_at = ? WHERE guid = ?",
                (promoted_zipmod_id, now, zipmod["guid"]),
            )
            if removed_primary_file:
                conn.execute(
                    "DELETE FROM duplicate_zipmods WHERE guid = ? AND file_path = ?",
                    (zipmod["guid"], str(primary_path)),
                )

        return {
            "ok": True,
            "message": "Removed primary zipmod and promoted duplicate",
            "removed_primary_file": removed_primary_file,
            "removed_primary_path": str(primary_path),
            "promoted_zipmod_id": promoted_zipmod_id,
            "promoted_file_path": str(promoted.path),
            "guid": zipmod["guid"],
            "item_count": item_count,
            "duplicate_items": duplicate_items,
        }
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def _item_signature_from_csv_item(item: CsvItem, guid: str) -> tuple[str, str, str]:
    return (str(guid or ""), str(item.item_id or ""), str(item.kind or ""))


def merge_duplicate_zipmod(
    zipmod_id: int,
    duplicate_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    try:
        duplicate_id = int(duplicate_id)
    except (TypeError, ValueError):
        return {"ok": False, "error": "duplicate_id must be numeric"}
    if duplicate_id <= 0:
        return {"ok": False, "error": "duplicate_id must be positive"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}
        duplicate = conn.execute(
            "SELECT * FROM duplicate_zipmods WHERE id = ? AND guid = ?",
            (duplicate_id, zipmod["guid"]),
        ).fetchone()
        if duplicate is None:
            return {"ok": False, "error": f"Duplicate zipmod not found: {duplicate_id}"}

        primary_path = Path(str(zipmod["file_path"])).resolve()
        duplicate_path = Path(str(duplicate["file_path"])).resolve()
        if not primary_path.is_file():
            return {"ok": False, "error": f"Primary zipmod file is missing: {primary_path}"}
        if not duplicate_path.is_file():
            return {"ok": False, "error": f"Duplicate zipmod file is missing: {duplicate_path}"}

        guid = str(zipmod["guid"] or "")
        replacements: dict[str, bytes] = {}
        copied_members: list[str] = []
        merged_items: list[dict] = []

        with zipfile.ZipFile(primary_path, "r") as primary_zf, zipfile.ZipFile(duplicate_path, "r") as duplicate_zf:
            primary_index = ZipMemberIndex(primary_zf)
            duplicate_index = ZipMemberIndex(duplicate_zf)
            primary_members = {normalize_zip_path(name).lower() for name in primary_zf.namelist()}
            existing_signatures = {
                _item_signature_from_csv_item(item, guid)
                for item in iter_open_zip_csv_items(primary_zf)
                if item.parse_status == "ok"
            }

            rows_by_csv: dict[str, list[list[str]]] = {}
            duplicate_csv_members = [
                name
                for name in duplicate_zf.namelist()
                if normalize_zip_path(name).lower().startswith("abdata/list/")
                and normalize_zip_path(name).lower().endswith(".csv")
            ]
            for duplicate_csv_member in sorted(duplicate_csv_members):
                csv_path = normalize_zip_path(duplicate_csv_member)
                csv_bytes = duplicate_zf.read(duplicate_csv_member)
                encoding, text = decode_csv_bytes_with_encoding(csv_bytes)
                del encoding
                rows = list(csv.reader(io.StringIO(text, newline="")))
                header_index = find_header_index(rows)
                if header_index is None:
                    continue
                list_kind = rows[0][0].strip() if rows and rows[0] else ""
                header = [cell.strip() for cell in rows[header_index]]
                if "ID" not in header:
                    continue
                id_index = header.index("ID")
                name_index = header.index("Name") if "Name" in header else -1
                for row in rows[header_index + 1 :]:
                    if not row or len(row) <= id_index:
                        continue
                    item_id = row[id_index].strip()
                    if not item_id:
                        continue
                    signature = (guid, item_id, list_kind)
                    if signature in existing_signatures:
                        continue
                    rows_by_csv.setdefault(csv_path, []).append(row)
                    existing_signatures.add(signature)
                    merged_items.append(
                        {
                            "item_id": item_id,
                            "kind": list_kind,
                            "name": row[name_index].strip() if name_index >= 0 and len(row) > name_index else "",
                            "csv_path": csv_path,
                        }
                    )

            if not merged_items:
                return {"ok": False, "error": "No unique item rows to merge"}

            for csv_path, rows_to_append in rows_by_csv.items():
                primary_member = find_zip_member(primary_zf, csv_path, primary_index)
                duplicate_member = find_zip_member(duplicate_zf, csv_path, duplicate_index)
                if primary_member is not None:
                    replacements[csv_path] = append_csv_item_rows(primary_zf.read(primary_member), rows_to_append)
                elif duplicate_member is not None:
                    replacements[csv_path] = duplicate_zf.read(duplicate_member)

            for info in duplicate_zf.infolist():
                arcname = normalize_zip_path(info.filename)
                key = arcname.lower()
                if key in primary_members or key in {normalize_zip_path(path).lower() for path in replacements}:
                    continue
                if key == "manifest.xml":
                    continue
                replacements[arcname] = duplicate_zf.read(info.filename)
                copied_members.append(arcname)

        rewrite_zip_members(primary_path, replacements)

        move_to_trash(
            duplicate_path,
            "mods",
            name=str(duplicate["file_name"] or duplicate_path.stem),
            metadata={
                "game_dir": resolve_game_dir_from_zipmod(
                    str(duplicate_path), str(duplicate["relative_path"] or ""),

                    conn=conn,
                ),
                "relative_path": str(duplicate["relative_path"] or ""),
                "guid": guid,
                "reason": "merge_duplicate",
            },
        )
        now = utc_now()
        stat = primary_path.stat()
        candidate = ZipmodCandidate(
            manifest=read_manifest(primary_path),
            path=primary_path,
            relative_path=str(zipmod["relative_path"] or ""),
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        game_dir = resolve_game_dir_from_zipmod(str(primary_path), str(zipmod["relative_path"] or ""), conn=conn)
        with conn:
            _replace_mod_items(conn, game_dir, int(zipmod["id"]), candidate, thumbnail_dir, now)
            conn.execute(
                """
                UPDATE zipmods
                SET file_size = ?, modified_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (candidate.file_size, candidate.modified_at, now, int(zipmod["id"])),
            )
            conn.execute("DELETE FROM duplicate_zipmods WHERE id = ?", (duplicate_id,))
            conn.execute(
                "UPDATE duplicate_zipmods SET primary_zipmod_id = ?, updated_at = ? WHERE guid = ?",
                (int(zipmod["id"]), now, guid),
            )

        return {
            "ok": True,
            "message": f"Merged {len(merged_items)} unique item(s) from duplicate zipmod",
            "guid": guid,
            "zipmod_id": int(zipmod["id"]),
            "duplicate_id": duplicate_id,
            "merged_item_count": len(merged_items),
            "merged_items": merged_items[:20],
            "copied_member_count": len(copied_members),
            "copied_members": copied_members[:50],
            "deleted_duplicate_path": str(duplicate_path),
        }
    except (OSError, ValueError, zipfile.BadZipFile, csv.Error) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def _version_sort_key(version: str) -> list[tuple[int, object]]:
    parts: list[tuple[int, object]] = []
    normalized = str(version or "").strip()
    if re.match(r"^[vV]\s*\d", normalized):
        normalized = re.sub(r"^[vV]\s*", "", normalized, count=1)
    for token in re.findall(r"\d+|[A-Za-z]+", normalized):
        if token.isdigit():
            parts.append((1, int(token)))
        else:
            parts.append((0, token.lower()))
    if parts and all(part[0] == 1 for part in parts):
        while parts and parts[-1] == (1, 0):
            parts.pop()
    return parts


def _duplicate_item_signature(item, guid: str) -> tuple[str, str, str]:
    return (
        str(guid or ""),
        str(item.item_id or ""),
        str(item.kind or ""),
    )


def _unity3d_average_modified(signatures: dict[str, dict[str, object]]) -> tuple[int, str]:
    scores: list[int] = []
    for signature in signatures.values():
        modified_key = signature.get("modified_key")
        if not isinstance(modified_key, (list, tuple)) or len(modified_key) < 6:
            continue
        try:
            year, month, day, hour, minute, second = (int(part) for part in modified_key[:6])
            modified_at = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        scores.append(int(modified_at.timestamp()))
    if not scores:
        return -1, ""
    average = sum(scores) // len(scores)
    return average, datetime.fromtimestamp(average, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _duplicate_keep_sort_key(candidate: dict) -> tuple[int, int, int, int, int, int, int]:
    reasons = set(candidate.get("recommendation_reasons") or [])
    return (
        1 if "most_complete" in reasons else 0,
        int(candidate.get("completeness_score") or 0),
        1 if "latest_version" in reasons else 0,
        int(candidate.get("unity3d_average_modified_score") or -1),
        int(candidate.get("ok_item_count") or 0),
        int(candidate.get("unity3d_in_mod_count") or 0),
        int(candidate.get("file_size") or 0),
    )


def _duplicate_delete_reasons(candidate: dict, keep: dict) -> list[str]:
    reasons: list[str] = []
    if int(candidate.get("missing_item_count_vs_union") or 0) > 0:
        reasons.append("missing_items")
    if int(candidate.get("unique_item_count") or 0) == 0 and candidate.get("index") != keep.get("index"):
        reasons.append("no_unique_items")
    if int(candidate.get("completeness_score") or 0) < int(keep.get("completeness_score") or 0):
        reasons.append("lower_completeness")
    if "latest_version" not in set(candidate.get("recommendation_reasons") or []) and "latest_version" in set(keep.get("recommendation_reasons") or []):
        reasons.append("older_version")
    candidate_reasons = set(candidate.get("recommendation_reasons") or [])
    keep_reasons = set(keep.get("recommendation_reasons") or [])
    if (
        "latest_version" in candidate_reasons
        and "latest_version" in keep_reasons
        and int(candidate.get("unity3d_average_modified_score") or -1) < int(keep.get("unity3d_average_modified_score") or -1)
    ):
        reasons.append("older_unity3d_average")
    if int(candidate.get("file_size") or 0) < int(keep.get("file_size") or 0):
        reasons.append("smaller_file")
    if not reasons:
        reasons.append("redundant_candidate")
    return reasons


def analyze_duplicate_zipmods(
    zipmod_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        duplicate_rows = conn.execute(
            """
            SELECT id, file_path, relative_path, file_name, version, author, file_size, modified_at
            FROM duplicate_zipmods
            WHERE guid = ?
            ORDER BY modified_at DESC, file_name COLLATE NOCASE
            """,
            (zipmod["guid"],),
        ).fetchall()
        if not duplicate_rows:
            return {"ok": False, "error": "No duplicate zipmods found"}

        raw_candidates = [
            {
                "duplicate_id": None,
                "role": "primary",
                "file_path": zipmod["file_path"],
                "relative_path": zipmod["relative_path"],
                "file_name": zipmod["file_name"],
                "indexed_version": zipmod["version"],
                "indexed_author": zipmod["author"],
                "indexed_file_size": zipmod["file_size"],
                "indexed_modified_at": zipmod["modified_at"],
            },
            *[
                {
                    "duplicate_id": row["id"],
                    "role": "duplicate",
                    "file_path": row["file_path"],
                    "relative_path": row["relative_path"],
                    "file_name": row["file_name"],
                    "indexed_version": row["version"],
                    "indexed_author": row["author"],
                    "indexed_file_size": row["file_size"],
                    "indexed_modified_at": row["modified_at"],
                }
                for row in duplicate_rows
            ],
        ]

        from star_manager.services.mod_database import prepare_mod_items

        provider_index = load_unity3d_provider_index(conn)
        analyses: list[dict] = []
        signature_sets: list[set[tuple[str, str, str]]] = []
        all_signatures: set[tuple[str, str, str]] = set()
        latest_key: list[tuple[int, object]] = []
        best_completeness = -1
        best_file_size = -1
        best_unity3d_average_modified_score = -1

        for index, raw in enumerate(raw_candidates):
            path = Path(str(raw["file_path"])).resolve()
            stat = path.stat() if path.is_file() else None
            manifest = read_manifest(path) if path.is_file() else ManifestData("", "", "", "", "read_error", "zipmod file not found")
            candidate = ZipmodCandidate(
                manifest=manifest,
                path=path,
                relative_path=str(raw["relative_path"] or ""),
                file_size=stat.st_size if stat else int(raw["indexed_file_size"] or 0),
                modified_at=timestamp_to_utc(stat.st_mtime) if stat else str(raw["indexed_modified_at"] or ""),
            )
            game_dir = resolve_game_dir_from_zipmod(str(raw["file_path"]), str(raw["relative_path"] or ""), conn=conn)
            try:
                prepared = (
                    prepare_mod_items(game_dir, candidate, thumbnail_dir, provider_index)
                    if path.is_file()
                    else None
                )
                items = prepared.items if prepared is not None else []
                ok_count = prepared.ok_count if prepared is not None else 0
                duplicate_items = prepared.duplicate_items if prepared is not None else 0
                unity3d_in_mod = prepared.unity3d_in_mod_count if prepared is not None else 0
                unity3d_in_game = prepared.unity3d_in_game_count if prepared is not None else 0
                unity3d_missing = prepared.unity3d_missing_count if prepared is not None else 0
                unity3d_status = prepared.unity3d_status if prepared is not None else ""
                prepare_error = ""
            except Exception as exc:
                items = []
                ok_count = 0
                duplicate_items = 0
                unity3d_in_mod = 0
                unity3d_in_game = 0
                unity3d_missing = 0
                unity3d_status = ""
                prepare_error = str(exc)

            referenced_unity3d_paths = sorted(
                {
                    normalize_zip_path(reference).lower()
                    for item in items
                    for reference in unity3d_reference_paths(item)
                }
            )
            unity3d_signatures, unity3d_signature_error = (
                unity3d_member_signatures(path, referenced_unity3d_paths) if path.is_file() else ({}, "zipmod file not found")
            )
            unity3d_average_modified_score, unity3d_average_modified_at = _unity3d_average_modified(unity3d_signatures)
            signatures = {_duplicate_item_signature(item, manifest.guid or str(zipmod["guid"] or "")) for item in items}
            signature_sets.append(signatures)
            all_signatures.update(signatures)
            thumbnail_issue_count = sum(
                1
                for item in items
                if item.parse_status == "ok"
                and item.item_domain != "studio"
                and str(item.kind or "").strip() not in {"500", "501"}
                and (not item.thumbnail_status or item.thumbnail_status not in {"ready", "ok"})
            )
            parse_error_count = sum(1 for item in items if item.parse_status != "ok")
            completeness_score = ok_count * 10 + unity3d_in_mod * 3 - unity3d_missing * 5 - unity3d_in_game - thumbnail_issue_count - parse_error_count * 2
            version_key = _version_sort_key(manifest.version)
            latest_key = max(latest_key, version_key)
            best_completeness = max(best_completeness, completeness_score)
            best_file_size = max(best_file_size, candidate.file_size)
            best_unity3d_average_modified_score = max(best_unity3d_average_modified_score, unity3d_average_modified_score)
            analyses.append(
                {
                    "index": index,
                    "role": raw["role"],
                    "duplicate_id": raw["duplicate_id"],
                    "file_path": str(path),
                    "relative_path": raw["relative_path"],
                    "file_name": raw["file_name"],
                    "exists": path.is_file(),
                    "file_size": candidate.file_size,
                    "modified_at": candidate.modified_at,
                    "guid": manifest.guid,
                    "name": manifest.name,
                    "version": manifest.version,
                    "author": manifest.author,
                    "scan_status": manifest.scan_status,
                    "scan_error": manifest.scan_error or prepare_error,
                    "item_count": len(items),
                    "ok_item_count": ok_count,
                    "duplicate_item_count": duplicate_items,
                    "parse_error_count": parse_error_count,
                    "thumbnail_issue_count": thumbnail_issue_count,
                    "unity3d_status": unity3d_status,
                    "unity3d_in_mod_count": unity3d_in_mod,
                    "unity3d_in_game_count": unity3d_in_game,
                    "unity3d_missing_count": unity3d_missing,
                    "unity3d_referenced_member_count": len(referenced_unity3d_paths),
                    "unity3d_member_count": len(unity3d_signatures),
                    "unity3d_average_modified_score": unity3d_average_modified_score,
                    "unity3d_average_modified_at": unity3d_average_modified_at,
                    "unity3d_signatures": unity3d_signatures,
                    "unity3d_signature_error": unity3d_signature_error,
                    "completeness_score": completeness_score,
                    "version_key": version_key,
                    "sample_items": [
                        {
                            "item_id": item.item_id,
                            "kind": item.kind,
                            "name": item.name,
                            "csv_path": item.csv_path,
                            "unity3d_status": item.unity3d_status,
                            "thumbnail_status": item.thumbnail_status,
                            "parse_status": item.parse_status,
                        }
                        for item in items[:8]
                    ],
                }
            )

        primary_unity3d_signatures = analyses[0].get("unity3d_signatures") if analyses else {}
        latest_version_count = sum(1 for item in analyses if item.get("version") and item.get("version_key") == latest_key)
        for analysis, signatures in zip(analyses, signature_sets):
            missing = all_signatures - signatures
            unique = signatures - set().union(*(other for other in signature_sets if other is not signatures))
            unity3d_signatures = analysis.get("unity3d_signatures") or {}
            primary_keys = set(primary_unity3d_signatures or {})
            current_keys = set(unity3d_signatures)
            shared_keys = primary_keys & current_keys
            changed_keys = {
                key
                for key in shared_keys
                if (
                    unity3d_signatures.get(key, {}).get("crc"),
                    unity3d_signatures.get(key, {}).get("size"),
                )
                != (
                    (primary_unity3d_signatures or {}).get(key, {}).get("crc"),
                    (primary_unity3d_signatures or {}).get(key, {}).get("size"),
                )
            }
            newer_changed_keys = {
                key
                for key in changed_keys
                if tuple(unity3d_signatures.get(key, {}).get("modified_key") or ())
                > tuple((primary_unity3d_signatures or {}).get(key, {}).get("modified_key") or ())
            }
            reasons: list[str] = []
            if analysis["version_key"] == latest_key and analysis["version"]:
                reasons.append("latest_version")
            analysis["is_latest_version"] = "latest_version" in reasons
            analysis["is_strict_latest_version"] = bool(analysis["is_latest_version"] and latest_version_count == 1)
            if analysis["completeness_score"] == best_completeness:
                reasons.append("most_complete")
            if (
                int(analysis.get("unity3d_average_modified_score") or -1) == best_unity3d_average_modified_score
                and best_unity3d_average_modified_score >= 0
            ):
                reasons.append("newer_unity3d_average")
            if analysis["file_size"] == best_file_size:
                reasons.append("largest_file")
            analysis["missing_item_count_vs_union"] = len(missing)
            analysis["unique_item_count"] = len(unique)
            analysis["unity3d_missing_member_count_vs_primary"] = len(primary_keys - current_keys)
            analysis["unity3d_extra_member_count_vs_primary"] = len(current_keys - primary_keys)
            analysis["unity3d_changed_member_count_vs_primary"] = len(changed_keys)
            analysis["unity3d_newer_changed_member_count_vs_primary"] = len(newer_changed_keys)
            analysis["unity3d_matches_primary"] = (
                not analysis.get("unity3d_signature_error")
                and not changed_keys
                and not (primary_keys - current_keys)
            )
            analysis["unity3d_safe_against_primary"] = (
                not analysis.get("unity3d_signature_error")
                and not (primary_keys - current_keys)
                and not newer_changed_keys
            )
            analysis["recommendation_reasons"] = reasons
            analysis.pop("unity3d_signatures", None)
            analysis.pop("version_key", None)

        recommended_keep = max(analyses, key=_duplicate_keep_sort_key) if analyses else None
        recommended_delete: list[dict] = []
        if recommended_keep is not None:
            for analysis in analyses:
                should_delete = analysis["index"] != recommended_keep["index"] and int(analysis.get("unique_item_count") or 0) == 0
                should_merge = (
                    analysis["index"] != recommended_keep["index"]
                    and int(analysis.get("unique_item_count") or 0) > 0
                    and int(analysis.get("missing_item_count_vs_union") or 0) > 0
                    and int(analysis.get("item_count") or 0) > 0
                )
                analysis["recommended_action"] = (
                    "keep"
                    if analysis["index"] == recommended_keep["index"]
                    else ("delete" if should_delete else ("merge" if should_merge else "review"))
                )
                analysis["delete_reasons"] = [] if analysis["recommended_action"] != "delete" else _duplicate_delete_reasons(analysis, recommended_keep)
                if analysis["recommended_action"] == "delete":
                    recommended_delete.append(
                        {
                            "role": analysis["role"],
                            "duplicate_id": analysis["duplicate_id"],
                            "file_path": analysis["file_path"],
                            "file_name": analysis["file_name"],
                            "version": analysis["version"],
                            "reasons": analysis["delete_reasons"],
                        }
                    )

        primary_action = analyses[0].get("recommended_action", "") if analyses else ""
        return {
            "ok": True,
            "guid": zipmod["guid"],
            "primary_zipmod_id": int(zipmod["id"]),
            "union_item_count": len(all_signatures),
            "candidates": analyses,
            "recommendation": {
                "keep": {
                    "role": recommended_keep["role"],
                    "duplicate_id": recommended_keep["duplicate_id"],
                    "file_path": recommended_keep["file_path"],
                    "file_name": recommended_keep["file_name"],
                    "version": recommended_keep["version"],
                    "reasons": recommended_keep["recommendation_reasons"],
                } if recommended_keep is not None else None,
                "delete": recommended_delete,
                "primary_action": primary_action,
                "primary_should_delete": primary_action == "delete",
            },
            "summary": {
                "candidate_count": len(analyses),
                "latest_version": max((item["version"] for item in analyses), key=_version_sort_key, default=""),
                "best_completeness_score": best_completeness,
                "largest_file_size": best_file_size,
                "newest_unity3d_average_modified_score": best_unity3d_average_modified_score,
            },
        }
    finally:
        conn.close()


def delete_zipmod(
    zipmod_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    *,
    queue_on_lock: bool = True,
    expected_install: dict | None = None,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        zipmod_path = Path(zipmod["file_path"]).resolve()
        if expected_install is not None:
            expected_guid = normalize_guid(expected_install.get("guid"))
            expected_version = expected_install.get("version")
            game_dir = expected_install.get("game_dir")
            if (
                not isinstance(game_dir, str)
                or not game_dir
                or not expected_guid
                or normalize_guid(zipmod["guid"]) != expected_guid
                or zipmod["version"] != expected_version
                or zipmod["scan_status"] != "ok"
                or not zipmod_path.is_relative_to((Path(game_dir).resolve() / "mods").resolve())
                or not zipmod_path.is_file()
                or ("file_path" in expected_install and str(zipmod_path) != expected_install["file_path"])
            ):
                return {"ok": False, "error": "The local mod changed. Refresh the cloud mod list and try again."}
        removed = False
        if zipmod_path.is_file():
            trash_metadata = {
                "game_dir": resolve_game_dir_from_zipmod(
                    str(zipmod_path), str(zipmod["relative_path"] or ""),

                    conn=conn,
                ),
                "relative_path": str(zipmod["relative_path"] or ""),
                "guid": str(zipmod["guid"] or ""),
                "reason": "delete_zipmod",
            }
            try:
                trash_record = move_to_trash(
                    zipmod_path,
                    "mods",
                    name=str(zipmod["name"] or zipmod["file_name"] or zipmod_path.stem),
                    metadata=trash_metadata,
                )
            except OSError as exc:
                if not queue_on_lock or not is_transient_file_lock_error(exc):
                    raise
                pending = enqueue_pending_delete(
                    "zipmod",
                    {
                        "zipmod_path": str(zipmod_path),
                        "zipmod_guid": str(zipmod["guid"] or ""),
                        "db_path": str(resolved),
                        **({"expected_install": {**expected_install, "file_path": str(zipmod_path)}} if expected_install is not None else {}),
                    },
                    str(exc),
                )
                return {
                    "ok": True,
                    "queued": True,
                    "pending_delete_id": pending["id"],
                    "message": "模组文件正被游戏占用，删除请求已排队；解除占用后会自动移入回收站",
                    "file_path": str(zipmod_path),
                    "guid": zipmod["guid"],
                }
            removed = True
        else:
            trash_record = None

        with conn:
            conn.execute("DELETE FROM mod_items WHERE zipmod_id = ?", (int(zipmod_id),))
            conn.execute("DELETE FROM duplicate_zipmods WHERE guid = ?", (zipmod["guid"],))
            conn.execute("DELETE FROM zipmods WHERE id = ?", (int(zipmod_id),))

        return {
            "ok": True,
            "message": "Removed zipmod and related database records",
            "removed_file": removed,
            "file_path": str(zipmod_path),
            "guid": zipmod["guid"],
            "trash_id": str((trash_record or {}).get("id") or ""),
        }
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def repair_zipmod_unity3d_from_game(
    zipmod_id: int,
    reference_path: str = "",
    preserve_source_paths: set[str] | None = None,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (zipmod_id,)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        diagnostics = zipmod_unity3d_diagnostics(zipmod_id, resolved)
        if not diagnostics.get("ok"):
            return diagnostics
        repairable = [
            issue for issue in diagnostics["issues"]
            if issue["status"] == "not_in_mod"
            and issue["repair_action"] in {
                "copy_into_zipmod",
                "copy_from_other_zipmod",
                "move_from_other_zipmod",
            }
        ]
        wanted = normalize_zip_path(reference_path)
        if wanted:
            repairable = [issue for issue in repairable if issue["path"].lower() == wanted.lower()]
        if not repairable:
            return {"ok": False, "error": "No repairable unity3d files found"}

        zipmod_path = Path(zipmod["file_path"]).resolve()
        game_dir = resolve_game_dir_from_zipmod(zipmod["file_path"], zipmod["relative_path"], conn=conn)
        moved: list[str] = []
        copied: list[str] = []
        preserved_sources = {str(Path(path).resolve()).casefold() for path in (preserve_source_paths or set())}
        provider_updates: dict[str, set[str]] = {}
        with zipfile.ZipFile(zipmod_path, "r") as target_zf:
            existing = {normalize_zip_path(name).lower() for name in target_zf.namelist()}

        for issue in repairable:
            arcname = normalize_zip_path(issue["path"])
            if arcname.lower() in existing:
                continue
            action = str(issue.get("repair_action") or "")
            if action == "copy_into_zipmod":
                source = resolve_game_abdata_path(game_dir, arcname)
                if not source.is_file():
                    continue
                rewrite_zip_members(zipmod_path, {arcname: source.read_bytes()})
                if str(source.resolve()).casefold() in preserved_sources:
                    copied.append(arcname)
                else:
                    source.unlink()
                    moved.append(arcname)
                existing.add(arcname.lower())
                continue

            providers = issue.get("other_zipmods") or []
            provider = next(
                (entry for entry in providers if Path(str(entry.get("path") or "")).is_file()),
                None,
            )
            if provider is None:
                continue
            provider_path = Path(str(provider["path"])).resolve()
            source_members: list[str] = []
            payloads: list[tuple[str, bytes]] = []
            try:
                with zipfile.ZipFile(provider_path, "r") as source_zf:
                    source_index = ZipMemberIndex(source_zf)
                    source_kind = str(provider.get("source_kind") or "file")
                    if source_kind == "directory":
                        source_prefix = normalize_zip_path(str(provider.get("member_path") or "")).rstrip("/") + "/"
                        target_prefix = unity3d_directory_fallback_path(arcname).rstrip("/") + "/"
                        for info in source_zf.infolist():
                            member = normalize_zip_path(info.filename)
                            if not member.startswith(source_prefix):
                                continue
                            relative = member[len(source_prefix) :]
                            if not relative:
                                continue
                            payloads.append((target_prefix + relative, source_zf.read(info)))
                            source_members.append(info.filename)
                    else:
                        source_member = source_index.find_member(str(provider.get("member_path") or ""))
                        if source_member is None:
                            source_member = source_index.find_member(str(provider.get("resource_path") or arcname))
                        if source_member is None:
                            continue
                        payloads.append((arcname, source_zf.read(source_member)))
                        source_members.append(source_member)
            except ZIPMOD_READ_ERRORS:
                continue

            replacements = {
                target_path: data
                for target_path, data in payloads
                if normalize_zip_path(target_path).lower() not in existing
            }
            if not replacements:
                continue
            rewrite_zip_members(zipmod_path, replacements)
            existing.update(normalize_zip_path(path).lower() for path in replacements)
            if action == "move_from_other_zipmod":
                rewrite_zip_members(provider_path, {}, source_members)
                provider_updates.setdefault(str(provider_path), set()).update(source_members)
                moved.extend(normalize_zip_path(path) for path in replacements)
            else:
                copied.extend(normalize_zip_path(path) for path in replacements)

        now = utc_now()
        stat = zipmod_path.stat()
        candidate = ZipmodCandidate(
            manifest=read_manifest(zipmod_path),
            path=zipmod_path,
            relative_path=zipmod["relative_path"],
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        with conn:
            _replace_mod_items(conn, game_dir, zipmod_id, candidate, thumbnail_dir, now)
            conn.execute(
                """
                UPDATE zipmods
                SET file_size = ?, modified_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (candidate.file_size, candidate.modified_at, now, zipmod_id),
            )
            for provider_path_text in provider_updates:
                provider_row = conn.execute(
                    "SELECT * FROM zipmods WHERE file_path = ?",
                    (provider_path_text,),
                ).fetchone()
                provider_path = Path(provider_path_text)
                if provider_row is None or not provider_path.is_file():
                    continue
                provider_stat = provider_path.stat()
                provider_candidate = ZipmodCandidate(
                    manifest=read_manifest(provider_path),
                    path=provider_path,
                    relative_path=str(provider_row["relative_path"] or ""),
                    file_size=provider_stat.st_size,
                    modified_at=timestamp_to_utc(provider_stat.st_mtime),
                )
                provider_game_dir = resolve_game_dir_from_zipmod(
                    str(provider_path), str(provider_row["relative_path"] or ""),

                    conn=conn,
                )
                _replace_mod_items(conn, provider_game_dir, int(provider_row["id"]), provider_candidate, thumbnail_dir, now)
                conn.execute(
                    "UPDATE zipmods SET file_size = ?, modified_at = ?, updated_at = ? WHERE id = ?",
                    (provider_candidate.file_size, provider_candidate.modified_at, now, int(provider_row["id"])),
                )
            # Keep the archive-level provider index aligned immediately so a
            # follow-up diagnosis can resolve the newly transferred resource.
            provider_candidates: list[ZipmodCandidate] = []
            for candidate_row in conn.execute(
                "SELECT file_path, relative_path FROM zipmods WHERE scan_status = 'ok'"
            ).fetchall():
                candidate_path = Path(str(candidate_row["file_path"] or "")).resolve()
                if not candidate_path.is_file():
                    continue
                candidate_stat = candidate_path.stat()
                provider_candidates.append(
                    ZipmodCandidate(
                        manifest=read_manifest(candidate_path),
                        path=candidate_path,
                        relative_path=str(candidate_row["relative_path"] or ""),
                        file_size=candidate_stat.st_size,
                        modified_at=timestamp_to_utc(candidate_stat.st_mtime),
                    )
                )
            refresh_unity3d_provider_index(conn, provider_candidates, now)

        return {
            "ok": True,
            "moved": moved,
            "copied": copied,
            "message": f"Moved {len(moved)} and copied {len(copied)} unity3d file(s) into zipmod",
        }
    finally:
        conn.close()


def _compress_unity_lzma(data: bytes) -> bytes:
    # Payload streams are independent 128 KiB blocks; a larger dictionary
    # cannot reuse history across them. Use the same tested cap for block info.
    dictionary_size = 128 * 1024
    compressor = lzma.LZMACompressor(
        format=lzma.FORMAT_RAW,
        filters=[
            {
                "id": lzma.FILTER_LZMA1,
                "dict_size": dictionary_size,
                "lc": 3,
                "lp": 0,
                "pb": 2,
                "mode": lzma.MODE_NORMAL,
                "mf": lzma.MF_BT4,
                "nice_len": 123,
            }
        ],
    )
    payload = compressor.compress(data) + compressor.flush()
    return struct.pack("<BI", 0x5D, dictionary_size) + payload


def _has_repeated_unityfs_tail(raw: bytes, declared_size: int, header_size: int) -> bool:
    """Prove the trailer is a sequence of appended copies of preceding bytes.

    Explore every viable boundary, rather than greedily choosing one length.
    Bound both trailer size and comparison work for malformed inputs.
    """
    extra = len(raw) - declared_size
    if not (0 < extra <= 64 * 1024 and declared_size >= header_size):
        return False
    pending = deque([len(raw)])
    seen = {len(raw)}
    comparison_budget = 16 * 1024 * 1024
    while pending:
        end = pending.popleft()
        maximum = min(end - declared_size, (end - header_size) // 2)
        for size in range(maximum, 0, -1):
            previous_end = end - size
            if previous_end in seen:
                continue
            comparison_budget -= size
            if comparison_budget < 0:
                return False
            if raw[previous_end:end] != raw[previous_end - size:previous_end]:
                continue
            if previous_end == declared_size:
                return True
            seen.add(previous_end)
            pending.append(previous_end)
    return False


def _read_repack_unityfs(
    data: bytes, *, allow_duplicate_tail: bool = False,
) -> tuple[bytes, bytes, list, bytes]:
    """Read the payload and directory used to verify a compression-only edit."""

    raw = bytes(data or b"")
    cursor = 0

    def cstring() -> bytes:
        nonlocal cursor
        end = raw.find(b"\0", cursor)
        if end < 0:
            raise ValueError("unterminated UnityFS header string")
        value = raw[cursor:end]
        cursor = end + 1
        return value

    signature = cstring()
    if signature != b"UnityFS":
        raise ValueError("only UnityFS bundles can be repacked")
    version = struct.unpack_from(">I", raw, cursor)[0]
    cursor += 4
    if version != 6:
        raise ValueError(f"only UnityFS format 6 is supported, got {version}")
    cstring()
    cstring()
    declared_size, compressed_info_size, uncompressed_info_size, flags = struct.unpack_from(
        ">QIII", raw, cursor
    )
    cursor += 20
    duplicate_tail = declared_size != len(raw)
    if duplicate_tail:
        # Only source inputs may discard proven suffix copies. Rebuilt output
        # stays strict; truncated files and arbitrary trailers are never repaired.
        if not (allow_duplicate_tail and _has_repeated_unityfs_tail(raw, declared_size, cursor)):
            raise ValueError("UnityFS declared size does not match file size")
        raw = raw[:declared_size]
    if flags & 0x1400:
        raise ValueError("encrypted UnityFS bundles are not supported")

    info_pos = declared_size - compressed_info_size if flags & 0x80 else cursor
    data_pos = cursor if flags & 0x80 else cursor + compressed_info_size
    if info_pos < cursor or info_pos + compressed_info_size > len(raw):
        raise ValueError("Invalid UnityFS block info position")
    if flags & 0x200:
        data_pos = (data_pos + 15) & ~15
    info_compressed = raw[info_pos : info_pos + compressed_info_size]
    if len(info_compressed) != compressed_info_size:
        raise ValueError("truncated UnityFS block info")
    info = _decompress_unity_block_info(info_compressed, flags, uncompressed_info_size)
    if len(info) < 20:
        raise ValueError("invalid UnityFS block info")

    info_cursor = 16
    block_count = struct.unpack_from(">I", info, info_cursor)[0]
    info_cursor += 4
    payload_parts: list[bytes] = []
    payload_cursor = data_pos
    for _ in range(block_count):
        uncompressed_size, compressed_size, block_flags = struct.unpack_from(">IIH", info, info_cursor)
        info_cursor += 10
        encoded = raw[payload_cursor : payload_cursor + compressed_size]
        payload_cursor += compressed_size
        if len(encoded) != compressed_size or payload_cursor > (info_pos if flags & 0x80 else len(raw)):
            raise ValueError("Truncated UnityFS payload block")
        mode = block_flags & 0x3F
        if mode == 0:
            decoded = encoded
        elif mode in {1, 2, 3}:
            decoded = _decompress_unity_block_info(encoded, mode, uncompressed_size)
        else:
            raise ValueError(f"unsupported UnityFS data block compression flag {mode}")
        if len(decoded) != uncompressed_size:
            raise ValueError("UnityFS data block size mismatch")
        payload_parts.append(decoded)
    payload = b"".join(payload_parts)

    node_count = struct.unpack_from(">I", info, info_cursor)[0]
    info_cursor += 4
    nodes: list[tuple[int, int, int, bytes]] = []
    for _ in range(node_count):
        node_offset, node_size, node_flags = struct.unpack_from(">QQI", info, info_cursor)
        info_cursor += 20
        name_end = info.find(b"\0", info_cursor)
        if name_end < 0:
            raise ValueError("unterminated UnityFS node name")
        name = info[info_cursor:name_end]
        info_cursor = name_end + 1
        if node_offset + node_size > len(payload):
            raise ValueError("UnityFS node exceeds decompressed payload")
        nodes.append((node_offset, node_size, node_flags, name))

    if duplicate_tail and (
        payload_cursor != (info_pos if flags & 0x80 else declared_size)
        or info_cursor != len(info)
    ):
        raise ValueError("UnityFS duplicate tail requires a complete declared layout")

    return raw[: cursor - 20], info[:16], nodes, payload


def _repack_unityfs_signature(data: bytes, *, allow_duplicate_tail: bool = False) -> tuple:
    prefix, data_hash, nodes, payload = _read_repack_unityfs(
        data, allow_duplicate_tail=allow_duplicate_tail,
    )
    return prefix, data_hash, nodes, len(payload), hashlib.sha256(payload).digest()


_UNITY_LZMA_BLOCK_BYTES = 128 * 1024
_UNITY_LZMA_PARALLEL_MIN_BLOCKS = 8


def _unity_lzma_worker_count() -> int:
    # Leave CPU capacity for the renderer, verification, and other applications.
    return min(4, max(1, (os.cpu_count() or 1) // 2))


def _iter_unity_lzma_blocks(payload: bytes):
    """Yield independent streams in source order with a bounded work queue."""
    block_count = max(1, (len(payload) + _UNITY_LZMA_BLOCK_BYTES - 1) // _UNITY_LZMA_BLOCK_BYTES)
    workers = _unity_lzma_worker_count()
    if workers <= 1 or block_count < _UNITY_LZMA_PARALLEL_MIN_BLOCKS:
        for start in range(0, max(1, len(payload)), _UNITY_LZMA_BLOCK_BYTES):
            chunk = payload[start:start + _UNITY_LZMA_BLOCK_BYTES]
            yield len(chunk), _compress_unity_lzma(chunk)
        return

    pending = deque()
    starts = iter(range(0, len(payload), _UNITY_LZMA_BLOCK_BYTES))
    executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="unity-lzma")

    def submit_next():
        start = next(starts, None)
        if start is None:
            return False
        chunk = payload[start:start + _UNITY_LZMA_BLOCK_BYTES]
        pending.append((len(chunk), executor.submit(_compress_unity_lzma, chunk)))
        return True

    try:
        # At most 2 * workers blocks (1 MiB at four workers), never a whole
        # bundle's worth of futures or copied uncompressed input chunks.
        for _ in range(workers * 2):
            if not submit_next():
                break
        while pending:
            size, future = pending.popleft()
            yield size, future.result()
            submit_next()
    finally:
        # An encoding error or a closed iterator must not leave background work
        # running when the caller continues with the next archive member.
        for _, future in pending:
            future.cancel()
        executor.shutdown(wait=True, cancel_futures=True)


def repack_unity3d_lzma_bytes(data: bytes) -> bytes:
    """Rebuild a UnityFS format 6 bundle, preserving its logical contents."""
    prefix, data_hash, nodes, payload = _read_repack_unityfs(data, allow_duplicate_tail=True)
    compressed_payload = bytearray()
    new_blocks: list[tuple[int, int, int]] = []
    for size, encoded in _iter_unity_lzma_blocks(payload):
        compressed_payload.extend(encoded)
        new_blocks.append((size, len(encoded), 1))

    info_writer = bytearray(data_hash)
    info_writer += struct.pack(">I", len(new_blocks))
    for uncompressed_size, compressed_size, block_flags in new_blocks:
        info_writer += struct.pack(">IIH", uncompressed_size, compressed_size, block_flags)
    info_writer += struct.pack(">I", len(nodes))
    for node_offset, node_size, node_flags, name in nodes:
        info_writer += struct.pack(">QQI", node_offset, node_size, node_flags)
        info_writer += name + b"\0"
    info_raw = bytes(info_writer)
    info_lzma = _compress_unity_lzma(info_raw)

    result_size = len(prefix) + 20 + len(compressed_payload) + len(info_lzma)
    output = prefix + struct.pack(">QIII", result_size, len(info_lzma), len(info_raw), 0xC1)
    output += compressed_payload + info_lzma
    if len(output) != result_size:
        raise AssertionError("rebuilt UnityFS size mismatch")
    return output


_UNITY3D_REPACK_LOCK = threading.Lock()
_UNITY3D_REPACK_ERRORS = ZIPMOD_MEMBER_READ_ERRORS + (
    sqlite3.Error, ValueError, struct.error, lzma.LZMAError,
)


def _repack_file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _refresh_repacked_zipmod(conn, zipmod, zipmod_path, thumbnail_dir):
    now = utc_now()
    stat = zipmod_path.stat()
    candidate = ZipmodCandidate(
        manifest=read_manifest(zipmod_path),
        path=zipmod_path,
        relative_path=zipmod["relative_path"],
        file_size=stat.st_size,
        modified_at=timestamp_to_utc(stat.st_mtime),
    )
    if candidate.manifest.scan_status != "ok":
        raise ValueError(candidate.manifest.scan_error or "Invalid repacked manifest")
    game_dir = resolve_game_dir_from_zipmod(str(zipmod_path), zipmod["relative_path"], conn=conn)
    with conn:
        _replace_mod_items(conn, game_dir, int(zipmod["id"]), candidate, thumbnail_dir, now)
        scanned = conn.execute(
            "SELECT scan_status, item_count, unity3d_uncompressed_count FROM zipmods WHERE id = ?", (zipmod["id"],)
        ).fetchone()
        if scanned["scan_status"] not in {"", "ok"} or int(scanned["item_count"]) != int(zipmod["item_count"]):
            raise ValueError("Repacked index scan failed or item count changed")
        conn.execute(
            "UPDATE zipmods SET file_size = ?, modified_at = ?, updated_at = ? WHERE id = ?",
            (candidate.file_size, candidate.modified_at, now, int(zipmod["id"])),
        )
        # Remove the durable intent in the SAME transaction as the index.
        conn.execute("DELETE FROM unity3d_repack_recovery WHERE zipmod_id = ?", (zipmod["id"],))
    return int(scanned["unity3d_uncompressed_count"] or 0)


def repair_zipmod_unity3d_lzma(
    zipmod_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    """Serialize archive commits/recovery across direct and bulk requests."""
    with _UNITY3D_REPACK_LOCK:
        return _repair_zipmod_unity3d_lzma(zipmod_id, db_path, thumbnail_dir)


def _repair_zipmod_unity3d_lzma(zipmod_id, db_path, thumbnail_dir) -> dict:
    """Keep a durable intent before file replacement; retry recovers only the index."""
    state = {
        "id": int(zipmod_id), "file_path": "", "stage": "preflight",
        "file_replaced": False, "index_updated": False, "recovery_pending": False,
        "repacked": [], "member_skipped": [], "unresolved_count": 0,
    }
    conn = None

    def finish(status, error=""):
        result = {**state, "ok": status in {"success", "partial", "recovered"},
                  "status": status, "skipped": list(state["member_skipped"])}
        if error:
            result["error"] = error
        if "size_before" in state and "size_after" in state:
            result["size_delta"] = state["size_after"] - state["size_before"]
            result["size_saved"] = -result["size_delta"]
            result["size_change_percent"] = result["size_delta"] / state["size_before"] * 100 if state["size_before"] else 0
        result["message"] = error or (
            f"Recompressed {len(state['repacked'])} Unity3D file(s); "
            f"unresolved {state['unresolved_count']}; status {status}"
        )
        return result

    try:
        resolved = db_path.resolve()
        if not resolved.is_file():
            return finish("failed", "Database not found")
        conn = sqlite3.connect(resolved)
        conn.row_factory = sqlite3.Row
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return finish("failed", f"Zipmod not found: {zipmod_id}")
        zipmod_path = Path(zipmod["file_path"]).resolve()
        state["file_path"] = str(zipmod_path)
        pending = conn.execute("SELECT * FROM unity3d_repack_recovery WHERE zipmod_id = ?", (zipmod_id,)).fetchone()
        if pending is not None:
            state["stage"] = "recovery"
            state["recovery_pending"] = True
            if str(zipmod_path) != pending["file_path"]:
                return finish("failed", "Recovery path changed; inspect the archive before retrying")
            current_hash = _repack_file_digest(zipmod_path)
            if current_hash == pending["output_sha256"]:
                details = json.loads(pending["details_json"])
                state.update(details)
                state.update(file_replaced=False, recovery_pending=True, recovered=True, stage="index")
                state["unresolved_count"] = _refresh_repacked_zipmod(conn, zipmod, zipmod_path, thumbnail_dir)
                state.update(index_updated=True, recovery_pending=False, stage="completed")
                state["recovered"] = True
                return finish("partial" if state["member_skipped"] or state["unresolved_count"] else "recovered")
            if current_hash != pending["source_sha256"]:
                return finish("failed", "Recovery fingerprint mismatch; archive was changed externally")
            # The process stopped before the replacement. It is safe to retry.
            with conn:
                conn.execute("DELETE FROM unity3d_repack_recovery WHERE zipmod_id = ?", (zipmod_id,))
            state.update(recovery_pending=False, stage="preflight")
        item_count = int(zipmod["item_count"] or 0)
        file_size = int(zipmod["file_size"] or 0)
        if (
            int(zipmod["unity3d_uncompressed_count"] or 0) <= 0
            or item_count <= 0
            or file_size / item_count <= UNCOMPRESSED_UNITY3D_AVERAGE_SIZE_BYTES
        ):
            return finish("skipped", "This zipmod does not meet the uncompressed Unity3D warning threshold")

        size_before = zipmod_path.stat().st_size
        state["size_before"] = size_before
        source_hash = _repack_file_digest(zipmod_path)
        replacements: dict[str, bytes] = {}
        signatures = {}
        skipped = state["member_skipped"]
        state["stage"] = "compress"
        with zipfile.ZipFile(zipmod_path, "r") as zf:
            index = ZipMemberIndex(zf)
            original_names = sorted(zf.namelist())
            dependency_rows = conn.execute(
                """
                SELECT resource_path
                FROM zipmod_unity3d_dependencies
                WHERE zipmod_id = ? AND compression = 'none' AND read_status = 'readable'
                ORDER BY resource_path COLLATE NOCASE
                """,
                (int(zipmod_id),),
            ).fetchall()
            seen_members = set()
            for row in dependency_rows:
                resource_path = normalize_zip_path(str(row["resource_path"] or ""))
                member = index.find_member(resource_path)
                if not resource_path or member is None:
                    skipped.append({"path": resource_path, "error": "Unity3D member not found in zipmod"})
                    continue
                if member in seen_members:
                    continue
                seen_members.add(member)
                try:
                    # A previous index failure may have left old compression metadata.
                    compression = inspect_unity3d_member_compression(zf, member)
                    if compression == UNITY3D_COMPRESSION_UNKNOWN:
                        raise ValueError("Unity3D compression is unreadable")
                    if compression != UNITY3D_COMPRESSION_NONE:
                        continue
                    data = zf.read(member)
                    signature = _repack_unityfs_signature(data, allow_duplicate_tail=True)
                    encoded = repack_unity3d_lzma_bytes(data)
                    if _repack_unityfs_signature(encoded) != signature:
                        raise ValueError("Repacked UnityFS payload or directory differs from source")
                    signatures[member] = signature
                    replacements[member] = encoded
                except _UNITY3D_REPACK_ERRORS as exc:
                    skipped.append({"path": resource_path, "error": str(exc)})
        if not replacements:
            state["stage"] = "index"
            state["unresolved_count"] = _refresh_repacked_zipmod(conn, zipmod, zipmod_path, thumbnail_dir)
            state.update(index_updated=True, size_after=zipmod_path.stat().st_size)
            if skipped or state["unresolved_count"]:
                return finish("failed", "No readable uncompressed Unity3D members could be repacked")
            state.update(recovered=True, stage="completed")
            return finish("recovered")

        state["stage"] = "validate"
        def validate_and_record(temp_path):
            with zipfile.ZipFile(temp_path) as archive:
                if sorted(archive.namelist()) != original_names:
                    raise ValueError("Repacked archive member list differs from source")
                bad_member = archive.testzip()
                if bad_member is not None:
                    raise zipfile.BadZipFile(f"CRC check failed: {bad_member}")
                for member, signature in signatures.items():
                    if _repack_unityfs_signature(archive.read(member)) != signature:
                        raise ValueError(f"Repacked UnityFS verification failed: {member}")
            if _repack_file_digest(zipmod_path) != source_hash:
                raise ValueError("Source archive changed while recompressing; no replacement performed")
            output_size = temp_path.stat().st_size
            details = {"repacked": sorted(normalize_zip_path(path) for path in replacements),
                       "member_skipped": skipped, "size_before": size_before,
                       "size_after": output_size}
            with conn:
                conn.execute(
                    "INSERT INTO unity3d_repack_recovery VALUES (?, ?, ?, ?, ?, ?)",
                    (zipmod_id, str(zipmod_path), source_hash, _repack_file_digest(temp_path),
                     json.dumps(details, ensure_ascii=False), utc_now()),
                )
            state.update(recovery_pending=True, stage="replace")

        rewrite_zip_members(
            zipmod_path,
            replacements,
            validate_callback=validate_and_record,
            store_all_members=True,
        )
        state.update(file_replaced=True, repacked=sorted(normalize_zip_path(path) for path in replacements), stage="index")
        state["size_after"] = zipmod_path.stat().st_size
        state["unresolved_count"] = _refresh_repacked_zipmod(conn, zipmod, zipmod_path, thumbnail_dir)
        state.update(index_updated=True, recovery_pending=False, stage="completed")
        return finish("partial" if skipped or state["unresolved_count"] else "success")
    except _UNITY3D_REPACK_ERRORS as exc:
        return finish("failed", str(exc))
    finally:
        if conn is not None:
            conn.close()


def bulk_repack_zipmods_unity3d_lzma(
    zipmod_ids: Iterable[int],
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
    progress_callback: Callable[[int, int, int, dict], None] | None = None,
) -> dict:
    """Recompress eligible Unity3D members in each selected zipmod."""

    ids_set: set[int] = set()
    for zipmod_id in zipmod_ids:
        try:
            parsed_id = int(zipmod_id)
        except (TypeError, ValueError):
            continue
        if parsed_id > 0:
            ids_set.add(parsed_id)
    ids = sorted(ids_set)
    if not ids:
        return {"ok": False, "error": "No zipmods selected"}

    repaired: list[dict] = []
    partial: list[dict] = []
    skipped: list[dict] = []
    failures: list[dict] = []

    for index, zipmod_id in enumerate(ids, start=1):
        try:
            result = repair_zipmod_unity3d_lzma(
                zipmod_id, db_path=db_path, thumbnail_dir=thumbnail_dir,
            )
        except _UNITY3D_REPACK_ERRORS as exc:
            # A failed archive must not prevent later selections from running.
            result = {"ok": False, "status": "failed", "stage": "preflight", "error": str(exc)}
        entry = {**result, "id": zipmod_id,
                 "repacked_count": len(result.get("repacked") or [])}
        if result.get("status") == "skipped":
            entry["reason"] = result.get("error") or result.get("message")
            skipped.append(entry)
        elif result.get("status") == "partial":
            partial.append(entry)
        elif result.get("ok"):
            repaired.append(entry)
        else:
            entry["error"] = str(result.get("error") or "Recompression failed")
            failures.append(entry)
        if progress_callback:
            completed = repaired + partial
            committed = [item for item in completed + failures if item.get("file_replaced")]
            progress_callback(
                index,
                len(ids),
                zipmod_id,
                {
                    "status": "running",
                    "selected_count": len(ids),
                    "processed_count": index,
                    "current_zipmod_id": zipmod_id,
                    "repaired_count": len(repaired),
                    "partial_count": len(partial),
                    "recovered_count": sum(bool(item.get("recovered")) for item in completed),
                    "repacked_file_count": sum(
                        item["repacked_count"] for item in completed if not item.get("recovered")
                    ),
                    "file_replaced_count": len(committed),
                    "recovery_pending_count": sum(
                        bool(item.get("recovery_pending")) for item in completed + failures
                    ),
                    "member_skipped_count": sum(
                        len(item.get("member_skipped") or []) for item in completed + failures
                    ),
                    "skipped_count": len(skipped),
                    "failure_count": len(failures),
                },
            )

    completed = repaired + partial
    committed = [entry for entry in completed + failures if entry.get("file_replaced")]
    status = ("partial" if completed else "failed") if failures or partial else "success"
    return {
        "ok": status != "failed",
        "status": status,
        "selected_count": len(ids),
        "processed_count": len(ids),
        "repaired_count": len(repaired),
        "partial_count": len(partial),
        "recovered_count": sum(bool(entry.get("recovered")) for entry in completed),
        "repacked_file_count": sum(item["repacked_count"] for item in completed if not item.get("recovered")),
        "file_replaced_count": len(committed),
        "recovery_pending_count": sum(bool(entry.get("recovery_pending")) for entry in completed + failures),
        "member_skipped_count": sum(len(entry.get("member_skipped") or []) for entry in completed + failures),
        "total_size_before": sum(int(item.get("size_before") or 0) for item in committed),
        "total_size_after": sum(int(item.get("size_after") or 0) for item in committed),
        "total_size_delta": sum(int(item.get("size_delta") or 0) for item in committed),
        "skipped_count": len(skipped),
        "failure_count": len(failures),
        "repaired": repaired,
        "partial": partial,
        "skipped": skipped,
        "failures": failures,
        "message": f"重压缩完成 {len(repaired)} 个，部分完成 {len(partial)} 个，跳过 {len(skipped)} 个，失败 {len(failures)} 个",
    }


def bulk_repair_zipmods_unity3d_from_game(
    zipmod_ids: Iterable[int],
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
    progress_callback: Callable[[str, int, int, int], None] | None = None,
) -> dict:
    ids_set: set[int] = set()
    for zipmod_id in zipmod_ids:
        try:
            parsed_id = int(zipmod_id)
        except (TypeError, ValueError):
            continue
        if parsed_id > 0:
            ids_set.add(parsed_id)

    ids = sorted(ids_set)
    if not ids:
        return {"ok": False, "error": "No zipmods selected"}

    repaired: list[dict] = []
    skipped: list[dict] = []
    failures: list[dict] = []
    sources_by_zipmod: dict[int, set[str]] = {}
    source_zipmods: dict[str, set[int]] = {}

    resolved = db_path.resolve()
    if not resolved.exists() or not resolved.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        indexed_game_dir = get_database_metadata(conn, MOD_INDEX_GAME_DIR)
        zipmod_rows = {
            int(row["id"]): row
            for row in conn.execute(
                f"SELECT id, file_path, relative_path FROM zipmods WHERE id IN ({','.join('?' for _ in ids)})",
                ids,
            ).fetchall()
        }
    finally:
        conn.close()

    for index, zipmod_id in enumerate(ids, start=1):
        row = zipmod_rows.get(zipmod_id)
        if row is None:
            failures.append({"id": zipmod_id, "error": f"Zipmod not found: {zipmod_id}"})
            if progress_callback:
                progress_callback("analyze", index, len(ids), zipmod_id)
            continue
        diagnostics = zipmod_unity3d_diagnostics(zipmod_id, resolved)
        if not diagnostics.get("ok"):
            failures.append({"id": zipmod_id, "error": str(diagnostics.get("error") or "Repair analysis failed")})
            if progress_callback:
                progress_callback("analyze", index, len(ids), zipmod_id)
            continue
        game_dir = resolve_game_dir_from_zipmod(row["file_path"], row["relative_path"], indexed_game_dir)
        for issue in diagnostics.get("issues") or []:
            if issue.get("status") != "not_in_mod":
                continue
            if issue.get("repair_action") != "copy_into_zipmod":
                continue
            source = resolve_game_abdata_path(game_dir, normalize_zip_path(str(issue.get("path") or "")))
            source_key = str(source.resolve()).casefold()
            sources_by_zipmod.setdefault(zipmod_id, set()).add(source_key)
            source_zipmods.setdefault(source_key, set()).add(zipmod_id)
        if progress_callback:
            progress_callback("analyze", index, len(ids), zipmod_id)

    shared_sources = {
        source
        for source, source_ids in source_zipmods.items()
        if len(source_ids) > 1
    }

    for index, zipmod_id in enumerate(ids, start=1):
        if any(item.get("id") == zipmod_id for item in failures):
            if progress_callback:
                progress_callback("repair", index, len(ids), zipmod_id)
            continue
        result = repair_zipmod_unity3d_from_game(
            zipmod_id,
            "",
            preserve_source_paths=(sources_by_zipmod.get(zipmod_id, set()) & shared_sources),
            db_path=db_path,
            thumbnail_dir=thumbnail_dir,
        )
        if result.get("ok"):
            moved = result.get("moved") or result.get("copied") or []
            moved_count = len(result.get("moved") or [])
            copied_count = len(result.get("copied") or [])
            if moved_count or copied_count:
                repaired.append(
                    {
                        "id": zipmod_id,
                        "moved": result.get("moved") or [],
                        "moved_count": moved_count,
                        "copied": result.get("copied") or [],
                        "copied_count": copied_count,
                    }
                )
            else:
                skipped.append({"id": zipmod_id, "reason": "No unity3d files moved"})
            if progress_callback:
                progress_callback("repair", index, len(ids), zipmod_id)
            continue

        error = str(result.get("error") or "Repair failed")
        if error == "No repairable unity3d files found":
            skipped.append({"id": zipmod_id, "reason": error})
        else:
            failures.append({"id": zipmod_id, "error": error})
        if progress_callback:
            progress_callback("repair", index, len(ids), zipmod_id)

    return {
        "ok": len(failures) == 0 or len(repaired) > 0 or len(skipped) > 0,
        "selected_count": len(ids),
        "repaired_count": len(repaired),
        "skipped_count": len(skipped),
        "failure_count": len(failures),
        "shared_source_count": len(shared_sources),
        "repaired": repaired,
        "skipped": skipped,
        "failures": failures,
        "message": f"Repaired {len(repaired)} zipmod(s), skipped {len(skipped)}, failed {len(failures)}",
    }


def thumbnail_csv_reference_for_arcname(image_arcname: str) -> tuple[str, str]:
    relative_image_path = normalize_zip_path(image_arcname).removeprefix("abdata/")
    relative_path = Path(relative_image_path)
    return normalize_zip_path(str(relative_path.parent)), relative_path.stem


def safe_export_thumbnail_file_name(item: sqlite3.Row) -> str:
    item_id = re.sub(r"[^A-Za-z0-9._-]+", "_", str(item["item_id"] or item["id"])).strip("._-") or "item"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(item["name"] or "thumbnail")).strip(" ._") or "thumbnail"
    guid = re.sub(r"[^A-Za-z0-9._-]+", "_", str(item["zipmod_guid"] or "zipmod")).strip("._-")[:24] or "zipmod"
    return f"{item_id}__{name[:80]}__{guid}.png"


def export_zipmod_item_thumbnail(
    mod_item_id: int,
    target_dir: str,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:
    resolved_db = db_path.resolve()
    if not resolved_db.exists() or not resolved_db.is_file():
        return {"ok": False, "error": "Database not found"}

    destination_dir = Path(target_dir).resolve()
    if not str(destination_dir).strip():
        return {"ok": False, "error": "Please choose an export directory"}

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        item = conn.execute("SELECT * FROM mod_items WHERE id = ?", (int(mod_item_id),)).fetchone()
        if item is None:
            return {"ok": False, "error": f"Item not found: {mod_item_id}"}
        if item["thumbnail_status"] not in {"ready", "ok"}:
            return {"ok": False, "error": "Current item thumbnail is not ready"}

        source = Path(str(item["thumbnail_cache_path"] or "")).resolve()
        if not source.is_file():
            return {"ok": False, "error": "Thumbnail cache file not found"}

        destination_dir.mkdir(parents=True, exist_ok=True)
        file_name = safe_export_thumbnail_file_name(item)
        destination = destination_dir / file_name
        index = 2
        while destination.exists():
            destination = destination_dir / f"{destination.stem}__{index}{destination.suffix}"
            index += 1
        shutil.copy2(source, destination)
        return {
            "ok": True,
            "item_id": int(mod_item_id),
            "source_path": str(source),
            "target_path": str(destination),
            "message": "Thumbnail exported",
        }
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def rewrite_csv_thumbnail_reference(
    csv_bytes: bytes,
    target_item_id: str,
    thumb_ab: str,
    thumb_tex: str,
) -> bytes:
    encoding, text = decode_csv_bytes_with_encoding(csv_bytes)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header_index = find_header_index(rows)
    if header_index is None:
        raise ValueError("CSV header not found")

    header = [cell.strip() for cell in rows[header_index]]
    if "ID" not in header:
        raise ValueError("CSV ID column not found")
    id_index = header.index("ID")

    def ensure_column(name: str) -> int:
        if name in header:
            return header.index(name)
        header.append(name)
        rows[header_index].append(name)
        return len(header) - 1

    thumb_ab_index = ensure_column("ThumbAB")
    thumb_tex_index = ensure_column("ThumbTex")
    max_columns = len(header)
    updated = False
    for row in rows[header_index + 1 :]:
        if len(row) <= id_index or row[id_index].strip() != str(target_item_id):
            continue
        if len(row) < max_columns:
            row.extend([""] * (max_columns - len(row)))
        row[thumb_ab_index] = thumb_ab
        row[thumb_tex_index] = thumb_tex
        updated = True
        break

    if not updated:
        raise ValueError(f"Item {target_item_id} not found in CSV")

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerows(rows)
    return output.getvalue().encode("utf-8-sig" if encoding == "utf-8-sig" else encoding, errors="replace")


def rewrite_csv_without_item_row(
    csv_bytes: bytes,
    target_item_id: str,
) -> bytes:
    encoding, text = decode_csv_bytes_with_encoding(csv_bytes)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header_index = find_header_index(rows)
    if header_index is None:
        raise ValueError("CSV header not found")

    header = [cell.strip() for cell in rows[header_index]]
    if "ID" not in header:
        raise ValueError("CSV ID column not found")
    id_index = header.index("ID")

    removed = False
    kept_rows: list[list[str]] = []
    for index, row in enumerate(rows):
        if index <= header_index or removed:
            kept_rows.append(row)
            continue
        if len(row) > id_index and row[id_index].strip() == str(target_item_id):
            removed = True
            continue
        kept_rows.append(row)

    if not removed:
        raise ValueError(f"Item {target_item_id} not found in CSV")

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerows(kept_rows)
    return output.getvalue().encode("utf-8-sig" if encoding == "utf-8-sig" else encoding, errors="replace")


def append_csv_item_rows(
    csv_bytes: bytes,
    rows_to_append: list[list[str]],
) -> bytes:
    encoding, text = decode_csv_bytes_with_encoding(csv_bytes)
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header_index = find_header_index(rows)
    if header_index is None:
        raise ValueError("CSV header not found")
    if not rows_to_append:
        return csv_bytes

    header_width = len(rows[header_index])
    output_rows = [list(row) for row in rows]
    for row in rows_to_append:
        padded = list(row) + [""] * max(0, header_width - len(row))
        output_rows.append(padded[: max(header_width, len(padded))])

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerows(output_rows)
    return output.getvalue().encode("utf-8-sig" if encoding == "utf-8-sig" else encoding, errors="replace")


def rewrite_zip_members(
    zipmod_path: Path,
    replacements: dict[str, bytes],
    removals: Iterable[str] | None = None,
    *,
    validate_callback: Callable[[Path], None] | None = None,
    store_all_members: bool = False,
) -> None:
    normalized_replacements = {
        normalize_zip_path(path).lower(): (normalize_zip_path(path), data)
        for path, data in replacements.items()
    }
    normalized_removals = {normalize_zip_path(path).lower() for path in removals or []}
    with tempfile.NamedTemporaryFile(delete=False, suffix=".zipmod", dir=str(zipmod_path.parent)) as temp_file:
        temp_path = Path(temp_file.name)

    try:
        written: set[str] = set()
        target_compression = zipfile.ZIP_STORED if store_all_members else zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(zipmod_path, "r") as source, zipfile.ZipFile(
            temp_path, "w", compression=target_compression
        ) as target:
            target.comment = source.comment
            for info in source.infolist():
                key = normalize_zip_path(info.filename).lower()
                if key in normalized_removals:
                    continue
                if key in normalized_replacements:
                    arcname, data = normalized_replacements[key]
                    target.writestr(arcname, data)
                    written.add(key)
                    continue
                if store_all_members:
                    _copy_zip_member_stored(source, target, info)
                else:
                    _copy_zip_member_compressed(source, target, info)

            for key, (arcname, data) in normalized_replacements.items():
                if key not in written:
                    target.writestr(arcname, data)

        if validate_callback is not None:
            validate_callback(temp_path)
        temp_path.replace(zipmod_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def repack_zipmods_to_store(
    source_dir: Path | str,
    progress_callback: Callable[[int, int, dict], None] | None = None,
) -> dict:
    """Recursively rewrite compressed zipmods so every member uses ZIP_STORED.

    The archive is replaced only after the temporary output passes a full CRC
    check and every member reports ZIP_STORED. Invalid archives are isolated to
    the result list so a later zipmod can still be processed.
    """
    root = Path(source_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("请选择有效的模组目录。")

    paths = []
    for candidate in root.rglob("*"):
        if not candidate.is_file() or candidate.suffix.lower() != ".zipmod":
            continue
        resolved = candidate.resolve()
        if resolved == root or root not in resolved.parents:
            continue
        paths.append(resolved)
    paths.sort(key=lambda path: str(path).casefold())
    converted: list[dict] = []
    unchanged: list[dict] = []
    failures: list[dict] = []
    total_before = 0
    total_after = 0
    total = len(paths)
    plans: dict[Path, tuple[list[zipfile.ZipInfo], list[zipfile.ZipInfo]]] = {}
    preflight_failures: dict[Path, dict] = {}

    def relative_name(path: Path) -> str:
        try:
            return str(path.relative_to(root))
        except ValueError:
            return str(path)

    def validate_stored_archive(candidate: Path) -> None:
        with zipfile.ZipFile(candidate, "r") as archive:
            bad_member = archive.testzip()
            if bad_member:
                raise zipfile.BadZipFile(f"CRC 校验失败: {bad_member}")
            if any(info.compress_type != zipfile.ZIP_STORED for info in archive.infolist()):
                raise zipfile.BadZipFile("归档仍包含压缩成员")

    for path in paths:
        entry = {"path": relative_name(path), "absolute_path": str(path)}
        try:
            with zipfile.ZipFile(path, "r") as archive:
                infos = archive.infolist()
            compressed_members = [
                info for info in infos
                if not info.is_dir() and info.compress_type != zipfile.ZIP_STORED
            ]
            plans[path] = (infos, compressed_members)
        except Exception as exc:
            preflight_failures[path] = {**entry, "error": str(exc)}

    convertible_count = sum(len(compressed_members) > 0 for _, compressed_members in plans.values())
    if progress_callback is not None:
        progress_callback(0, total, {
            "scanned_count": total,
            "convertible_count": convertible_count,
            "processed_count": 0,
            "converted_count": 0,
            "unchanged_count": 0,
            "failure_count": len(preflight_failures),
            "current_path": "",
        })

    for index, path in enumerate(paths, start=1):
        entry = {"path": relative_name(path), "absolute_path": str(path)}
        try:
            if path in preflight_failures:
                failures.append(preflight_failures[path])
                continue
            infos, compressed_members = plans[path]
            if not compressed_members:
                unchanged.append({**entry, "member_count": len(infos)})
            else:
                before = path.stat().st_size
                rewrite_zip_members(path, {}, validate_callback=validate_stored_archive, store_all_members=True)
                after = path.stat().st_size
                total_before += before
                total_after += after
                converted.append({
                    **entry,
                    "member_count": len(infos),
                    "converted_member_count": len(compressed_members),
                    "size_before": before,
                    "size_after": after,
                    "size_delta": after - before,
                })
        except Exception as exc:
            failures.append({**entry, "error": str(exc)})
        finally:
            if progress_callback is not None:
                progress_callback(index, total, {
                    "scanned_count": total,
                    "convertible_count": convertible_count,
                    "processed_count": index,
                    "converted_count": len(converted),
                    "unchanged_count": len(unchanged),
                    "failure_count": len(failures),
                    "current_path": entry["path"],
                })

    status = "partial" if failures and converted else ("failed" if failures else "success")
    return {
        "ok": not failures or bool(converted),
        "status": status,
        "source_dir": str(root),
        "scanned_count": total,
        "convertible_count": convertible_count,
        "processed_count": total,
        "converted_count": len(converted),
        "unchanged_count": len(unchanged),
        "failure_count": len(failures),
        "total_size_before": total_before,
        "total_size_after": total_after,
        "total_size_delta": total_after - total_before,
        "converted": converted,
        "unchanged": unchanged,
        "failures": failures,
        "message": (
            f"已扫描 {total} 个 zipmod，转换 {len(converted)} 个，"
            f"已是仅储存 {len(unchanged)} 个，失败 {len(failures)} 个"
        ),
    }


def _strip_zip64_extra_field(extra: bytes) -> bytes:
    """Remove stale Zip64 values before the new archive writer recalculates them."""
    output = bytearray()
    offset = 0
    while offset < len(extra):
        if offset + 4 > len(extra):
            raise zipfile.BadZipFile("Truncated ZIP extra field")
        field_id, field_size = struct.unpack_from("<HH", extra, offset)
        field_end = offset + 4 + field_size
        if field_end > len(extra):
            raise zipfile.BadZipFile("Truncated ZIP extra field data")
        if field_id != 0x0001:
            output.extend(extra[offset:field_end])
        offset = field_end
    return bytes(output)


def _copy_zip_member_compressed(
    source: zipfile.ZipFile,
    target: zipfile.ZipFile,
    info: zipfile.ZipInfo,
) -> None:
    """Copy an unchanged member's compressed bytes and rebuild only its headers."""
    if info.flag_bits & 0x0001:
        raise NotImplementedError("Cannot preserve encrypted ZIP members")
    if source.fp is None or target.fp is None:
        raise zipfile.BadZipFile("ZIP archive is closed")

    source.fp.seek(info.header_offset)
    local_header = source.fp.read(zipfile.sizeFileHeader)
    if len(local_header) != zipfile.sizeFileHeader:
        raise zipfile.BadZipFile(f"Truncated local ZIP header: {info.filename}")
    header_fields = struct.unpack(zipfile.structFileHeader, local_header)
    if header_fields[0] != zipfile.stringFileHeader:
        raise zipfile.BadZipFile(f"Invalid local ZIP header: {info.filename}")
    filename_size, extra_size = header_fields[-2:]
    compressed_data_offset = info.header_offset + zipfile.sizeFileHeader + filename_size + extra_size

    copied_info = copy.copy(info)
    copied_info.header_offset = target.fp.tell()
    copied_info.extra = _strip_zip64_extra_field(copied_info.extra)
    # Write CRC and sizes into the replacement local header instead of carrying
    # over a data descriptor whose local offset belonged to the source archive.
    copied_info.flag_bits &= ~0x0008
    target._writecheck(copied_info)
    target.fp.write(
        copied_info.FileHeader(
            zip64=(copied_info.file_size > zipfile.ZIP64_LIMIT)
            or (copied_info.compress_size > zipfile.ZIP64_LIMIT)
        )
    )

    source.fp.seek(compressed_data_offset)
    remaining = info.compress_size
    while remaining:
        chunk = source.fp.read(min(1024 * 1024, remaining))
        if not chunk:
            raise zipfile.BadZipFile(f"Truncated compressed ZIP member: {info.filename}")
        target.fp.write(chunk)
        remaining -= len(chunk)

    target.start_dir = target.fp.tell()
    target.filelist.append(copied_info)
    target.NameToInfo[copied_info.filename] = copied_info
    target._didModify = True


def _copy_zip_member_stored(
    source: zipfile.ZipFile,
    target: zipfile.ZipFile,
    info: zipfile.ZipInfo,
) -> None:
    """Copy an unchanged member while forcing the outer ZIP entry to Store."""
    if info.flag_bits & 0x0001:
        raise NotImplementedError("Cannot preserve encrypted ZIP members")
    copied_info = copy.copy(info)
    copied_info.compress_type = zipfile.ZIP_STORED
    copied_info.flag_bits &= ~0x0008
    copied_info.extra = _strip_zip64_extra_field(copied_info.extra)
    target.writestr(copied_info, source.read(info))


def delete_mod_item(
    mod_item_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
    *,
    queue_on_lock: bool = True,
) -> dict:
    resolved_db = db_path.resolve()
    if not resolved_db.exists() or not resolved_db.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        item = conn.execute("SELECT * FROM mod_items WHERE id = ?", (int(mod_item_id),)).fetchone()
        if item is None:
            return {"ok": False, "error": f"Item not found: {mod_item_id}"}
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (item["zipmod_id"],)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {item['zipmod_id']}"}

        zipmod_path = Path(zipmod["file_path"]).resolve()
        if not zipmod_path.is_file():
            return {"ok": False, "error": "Zipmod file not found"}

        item_count = int(conn.execute(
            "SELECT COUNT(*) FROM mod_items WHERE zipmod_id = ?",
            (int(item["zipmod_id"]),),
        ).fetchone()[0])
        if item_count <= 1:
            trash_metadata = {
                "game_dir": resolve_game_dir_from_zipmod(
                    str(zipmod_path), str(zipmod["relative_path"] or ""),

                    conn=conn,
                ),
                "relative_path": str(zipmod["relative_path"] or ""),
                "guid": str(zipmod["guid"] or ""),
                "reason": "delete_last_item",
                "deleted_item_id": int(mod_item_id),
            }
            try:
                trash_record = move_to_trash(
                    zipmod_path,
                    "mods",
                    name=str(zipmod["name"] or zipmod["file_name"] or zipmod_path.stem),
                    metadata=trash_metadata,
                )
            except OSError as exc:
                if not queue_on_lock or not is_transient_file_lock_error(exc):
                    raise
                pending = enqueue_pending_delete(
                    "item",
                    {
                        "zipmod_path": str(zipmod_path),
                        "zipmod_guid": str(zipmod["guid"] or ""),
                        "item_id": str(item["item_id"] or ""),
                        "csv_path": str(item["csv_path"] or ""),
                        "db_path": str(resolved_db),
                        "thumbnail_dir": str(Path(thumbnail_dir).resolve()),
                    },
                    str(exc),
                )
                return {
                    "ok": True,
                    "queued": True,
                    "pending_delete_id": pending["id"],
                    "message": "模组文件正被游戏占用，物品删除请求已排队；解除占用后会自动继续",
                    "deleted_item_id": int(mod_item_id),
                    "deleted_zipmod": True,
                }
            with conn:
                conn.execute("DELETE FROM mod_items WHERE zipmod_id = ?", (int(item["zipmod_id"]),))
                conn.execute("DELETE FROM duplicate_zipmods WHERE guid = ?", (zipmod["guid"],))
                conn.execute("DELETE FROM zipmods WHERE id = ?", (int(item["zipmod_id"]),))
            return {
                "ok": True,
                "message": "Removed final item and deleted zipmod",
                "deleted_item_id": int(mod_item_id),
                "deleted_zipmod": True,
                "deleted_zipmod_path": str(zipmod_path),
                "trash_id": str(trash_record.get("id") or ""),
                "removed_unity3d": [],
            }

        csv_path = normalize_zip_path(item["csv_path"])
        deleted_item = CsvItem(
            csv_path=csv_path,
            item_id=str(item["item_id"]),
            kind=str(item["kind"] or ""),
            name=str(item["name"] or ""),
            main_manifest=str(item["main_manifest"] or ""),
            main_ab=str(item["main_ab"] or ""),
            main_data=str(item["main_data"] or ""),
            tex_ab=str(item["tex_ab"] or ""),
            thumb_ab=str(item["thumb_ab"] or ""),
            thumb_tex=str(item["thumb_tex"] or ""),
            parse_status=str(item["parse_status"] or "ok"),
            parse_error=str(item["parse_error"] or ""),
        )
        deleted_unity3d = unity3d_reference_paths(deleted_item)

        try:
            with zipfile.ZipFile(zipmod_path, "r") as zf:
                csv_member = find_zip_member(zf, csv_path)
                if csv_member is None:
                    return {"ok": False, "error": f"CSV not found in zipmod: {csv_path}"}
                new_csv = rewrite_csv_without_item_row(zf.read(csv_member), str(item["item_id"]))

            remaining_references: set[str] = set()
            for remaining in iter_zip_csv_items(zipmod_path):
                if (
                    normalize_zip_path(remaining.csv_path).lower() == csv_path.lower()
                    and remaining.item_id == str(item["item_id"])
                ):
                    continue
                remaining_references.update(path.lower() for path in unity3d_reference_paths(remaining))

            removals = [
                path for path in deleted_unity3d
                if path.lower() not in remaining_references
            ]
            with zipfile.ZipFile(zipmod_path, "r") as zf:
                removals = [path for path in removals if find_zip_member(zf, path) is not None]

            rewrite_zip_members(zipmod_path, {csv_path: new_csv}, removals)
        except OSError as exc:
            if not queue_on_lock or not is_transient_file_lock_error(exc):
                raise
            pending = enqueue_pending_delete(
                "item",
                {
                    "zipmod_path": str(zipmod_path),
                    "zipmod_guid": str(zipmod["guid"] or ""),
                    "item_id": str(item["item_id"] or ""),
                    "csv_path": str(item["csv_path"] or ""),
                    "db_path": str(resolved_db),
                    "thumbnail_dir": str(Path(thumbnail_dir).resolve()),
                },
                str(exc),
            )
            return {
                "ok": True,
                "queued": True,
                "pending_delete_id": pending["id"],
                "message": "模组文件正被游戏占用，物品删除请求已排队；解除占用后会自动继续",
                "deleted_item_id": int(mod_item_id),
                "deleted_zipmod": False,
            }

        now = utc_now()
        stat = zipmod_path.stat()
        candidate = ZipmodCandidate(
            manifest=read_manifest(zipmod_path),
            path=zipmod_path,
            relative_path=zipmod["relative_path"],
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        game_dir = resolve_game_dir_from_zipmod(zipmod["file_path"], zipmod["relative_path"], conn=conn)
        with conn:
            _replace_mod_items(conn, game_dir, int(zipmod["id"]), candidate, thumbnail_dir, now)
            conn.execute(
                """
                UPDATE zipmods
                SET file_size = ?, modified_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (candidate.file_size, candidate.modified_at, now, int(zipmod["id"])),
            )

        return {
            "ok": True,
            "message": "Removed item row from zipmod",
            "deleted_item_id": int(mod_item_id),
            "deleted_zipmod": False,
            "zipmod_id": int(zipmod["id"]),
            "csv_path": csv_path,
            "removed_unity3d": removals,
        }
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def update_zipmod_manifest_author(
    zipmod_id: int,
    author: str,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    return update_zipmod_manifest(
        zipmod_id,
        {"author": author},
        db_path=db_path,
        thumbnail_dir=thumbnail_dir,
        required_fields=("author",),
        success_message="作者已写入 manifest.xml",
    )


def get_zipmod_manifest(
    zipmod_id: int,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict:
    resolved_db = db_path.resolve()
    if not resolved_db.exists() or not resolved_db.is_file():
        return {"ok": False, "error": "Database not found"}

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        zipmod_path = Path(zipmod["file_path"]).resolve()
        if not zipmod_path.is_file():
            return {"ok": False, "error": "Zipmod file not found"}

        with zipfile.ZipFile(zipmod_path, "r") as source:
            manifest_member = find_zip_member(source, "manifest.xml")
            if manifest_member is None:
                return {"ok": False, "error": "manifest.xml not found"}
            manifest_data = source.read(manifest_member)

        root = ET.fromstring(manifest_data.decode("utf-8", errors="replace"))
        return {
            "ok": True,
            "fields": _manifest_fields_from_root(root),
            "uncensor_entries": uncensor_entries_from_manifest(root),
            "zipmod": _zipmod_row_payload(conn, int(zipmod["id"])),
        }
    except (*ZIPMOD_MEMBER_READ_ERRORS, ET.ParseError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def _find_pending_zipmod_row(conn: sqlite3.Connection, payload: dict):
    target_path = str(Path(str(payload.get("zipmod_path") or "")).resolve())
    target_guid = str(payload.get("zipmod_guid") or "")
    rows = conn.execute("SELECT * FROM zipmods").fetchall()
    for row in rows:
        if str(Path(str(row["file_path"] or "")).resolve()) == target_path:
            return row
    if target_guid:
        return conn.execute("SELECT * FROM zipmods WHERE guid = ?", (target_guid,)).fetchone()
    return None


def retry_pending_deletes() -> dict:
    if not acquire_retry_lock():
        return {"ok": True, "busy": True, "completed_count": 0, "waiting_count": len(list_pending_deletes())}
    try:
        return _retry_pending_deletes_unlocked()
    finally:
        release_retry_lock()


def _retry_pending_deletes_unlocked() -> dict:
    """Attempt all persisted deletions once and keep failures durable."""
    completed: list[dict] = []
    waiting: list[dict] = []
    for record in list_pending_deletes():
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
        db_path = Path(str(payload.get("db_path") or DEFAULT_DB_PATH))
        result: dict
        zipmod_id: int | None = None
        item_id: int | None = None
        missing_target = False
        try:
            conn = sqlite3.connect(db_path.resolve())
            conn.row_factory = sqlite3.Row
            try:
                init_db(conn)
                zipmod = _find_pending_zipmod_row(conn, payload)
                if zipmod is None:
                    # Another operation may already have removed the row/file.
                    source_exists = Path(str(payload.get("zipmod_path") or "")).is_file()
                    if not source_exists:
                        missing_target = True
                    else:
                        result = {"ok": False, "error": "待删除模组未在当前数据库中找到"}
                elif record.get("operation") == "zipmod":
                    zipmod_id = int(zipmod["id"])
                else:
                    item_rows = conn.execute(
                        "SELECT * FROM mod_items WHERE zipmod_id = ? AND item_id = ?",
                        (int(zipmod["id"]), str(payload.get("item_id") or "")),
                    ).fetchall()
                    item = next(
                        (
                            row
                            for row in item_rows
                            if normalize_zip_path(str(row["csv_path"] or "")).lower()
                            == normalize_zip_path(str(payload.get("csv_path") or "")).lower()
                        ),
                        None,
                    )
                    if item is None:
                        missing_target = True
                    else:
                        item_id = int(item["id"])
            finally:
                conn.close()
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}

        if missing_target:
            remove_pending_delete(str(record["id"]))
            completed.append({"id": record["id"], "already_completed": True})
            continue
        if zipmod_id is not None:
            result = delete_zipmod(
                zipmod_id, db_path=db_path, queue_on_lock=False, expected_install=payload.get("expected_install")
            )
        elif item_id is not None:
            result = delete_mod_item(
                item_id,
                db_path=db_path,
                thumbnail_dir=Path(str(payload.get("thumbnail_dir") or DEFAULT_THUMBNAIL_DIR)),
                queue_on_lock=False,
            )

        if result.get("ok"):
            remove_pending_delete(str(record["id"]))
            completed.append({"id": record["id"], "result": result})
        else:
            updated = update_pending_delete(record, str(result.get("error") or "删除仍在等待文件解除占用"))
            waiting.append(
                {
                    "id": updated["id"],
                    "attempts": updated["attempts"],
                    "last_error": updated["last_error"],
                }
            )
    return {
        "ok": True,
        "completed_count": len(completed),
        "waiting_count": len(waiting),
        "completed": completed,
        "waiting": waiting,
    }


def update_zipmod_manifest(
    zipmod_id: int,
    fields: dict,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
    required_fields: Iterable[str] = ("name", "version", "author"),
    success_message: str = "manifest.xml 已更新",
) -> dict:
    resolved_db = db_path.resolve()
    if not resolved_db.exists() or not resolved_db.is_file():
        return {"ok": False, "error": "Database not found"}

    allowed_fields = ("name", "version", "author")
    provided_fields = fields or {}
    values = {
        key: str(provided_fields[key] or "").strip()
        for key in allowed_fields
        if key in provided_fields
    }
    for key in required_fields:
        if not values.get(key):
            return {"ok": False, "error": f"请输入 {key}"}

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (int(zipmod_id),)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {zipmod_id}"}

        zipmod_path = Path(zipmod["file_path"]).resolve()
        if not zipmod_path.is_file():
            return {"ok": False, "error": "Zipmod file not found"}

        with zipfile.ZipFile(zipmod_path, "r") as source:
            manifest_member = find_zip_member(source, "manifest.xml")
            if manifest_member is None:
                return {"ok": False, "error": "manifest.xml not found"}
            manifest_data = source.read(manifest_member)

        root = ET.fromstring(manifest_data.decode("utf-8", errors="replace"))
        manifest_matches = all(
            (root.find(key).text or "").strip() == value
            if root.find(key) is not None
            else value == ""
            for key, value in values.items()
        )
        database_matches = all(
            str(zipmod[key] or "").strip() == value
            for key, value in values.items()
        )
        if values and manifest_matches:
            if database_matches:
                return {
                    "ok": True,
                    "no_op": True,
                    "message": "作者未变化，跳过写入" if set(values) == {"author"} else "字段未变化，跳过写入",
                    "fields": values,
                    "zipmod": _zipmod_row_payload(conn, int(zipmod["id"])),
                }

            now = utc_now()
            assignments = ", ".join(f"{key} = ?" for key in values)
            with conn:
                conn.execute(
                    f"UPDATE zipmods SET {assignments}, updated_at = ? WHERE id = ?",
                    (*values.values(), now, int(zipmod["id"])),
                )
                if "author" in values:
                    conn.execute(
                        "UPDATE mod_items SET zipmod_author = ?, updated_at = ? WHERE zipmod_id = ?",
                        (values["author"], now, int(zipmod["id"])),
                    )
            return {
                "ok": True,
                "reconciled": True,
                "message": "索引字段已同步，无需重写 zipmod",
                "fields": values,
                "zipmod": _zipmod_row_payload(conn, int(zipmod["id"])),
            }

        for key, value in values.items():
            element = root.find(key)
            if element is None:
                element = ET.SubElement(root, key)
            element.text = value
        manifest_output = ET.tostring(root, encoding="utf-8", xml_declaration=False)

        rewrite_zip_members(zipmod_path, {"manifest.xml": manifest_output})

        now = utc_now()
        stat = zipmod_path.stat()
        candidate = ZipmodCandidate(
            manifest=read_manifest(zipmod_path),
            path=zipmod_path,
            relative_path=zipmod["relative_path"],
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        game_dir = resolve_game_dir_from_zipmod(zipmod["file_path"], zipmod["relative_path"], conn=conn)
        with conn:
            _replace_mod_items(conn, game_dir, int(zipmod["id"]), candidate, thumbnail_dir, now)
            conn.execute(
                """
                UPDATE zipmods
                SET name = ?, version = ?, author = ?, file_size = ?, modified_at = ?,
                    scan_status = ?, scan_error = ?, last_scanned_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    candidate.manifest.name,
                    candidate.manifest.version,
                    candidate.manifest.author,
                    candidate.file_size,
                    candidate.modified_at,
                    candidate.manifest.scan_status,
                    candidate.manifest.scan_error,
                    now,
                    now,
                    int(zipmod["id"]),
                ),
            )

        return {
            "ok": True,
            "message": success_message,
            "fields": values,
            "zipmod": _zipmod_row_payload(conn, int(zipmod["id"])),
        }
    except (OSError, ET.ParseError, zipfile.BadZipFile, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def remove_replaced_thumbnail_caches(conn, thumbnail_dir: Path, old_paths: Iterable[str], current_path: str) -> None:
    root = thumbnail_dir.resolve()
    current = Path(current_path).resolve()
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for value in set(filter(None, old_paths)):
            path = Path(value).resolve()
            if path == current or root not in path.parents or path.suffix.lower() != ".png":
                continue
            in_use = conn.execute(
                "SELECT 1 FROM mod_items WHERE thumbnail_cache_path COLLATE NOCASE IN (?, ?) "
                "UNION ALL SELECT 1 FROM builtin_items WHERE thumbnail_cache_path COLLATE NOCASE IN (?, ?) LIMIT 1",
                (value, str(path), value, str(path)),
            ).fetchone()
            if not in_use:
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    print(f"[Thumbnails] Could not remove old cache {path}: {exc}", file=sys.stderr)


def superseded_item_thumbnail_members(zf: zipfile.ZipFile, csv_path: str, item_key: str) -> set[str]:
    items = list(iter_open_zip_csv_items(zf))
    matching = [item for item in items if item.csv_path.lower() == csv_path.lower() and item.item_id == item_key]
    if len(matching) != 1 or any(item.parse_status != "ok" for item in items):
        return set()

    target = matching[0]
    index = ZipMemberIndex(zf)
    old_member = next((member for path in possible_direct_image_paths(target.thumb_ab, target.thumb_tex)
                       if (member := find_zip_member(zf, path, index)) and is_image_path(member)), None)
    candidates = {old_member} if old_member else set()
    siblings = [item for item in items if item is not target]
    if item_key.isascii() and item_key.isdecimal():
        # Legacy uploads used the item ID and a random name. Other categories can reuse the ID.
        legacy_name = re.compile(rf"abdata/thumbnail/star_manager/{item_key}_preview-[0-9a-f]{{32}}\.png", re.I)
        candidates.update(name for name in zf.namelist() if legacy_name.fullmatch(normalize_zip_path(name)))

    referenced = set()
    fallback_names = set()
    for item in siblings:
        paths = possible_direct_image_paths(item.thumb_ab, item.thumb_tex) + resource_image_candidates(item)
        paths.append(normalize_abdata_path(item.main_manifest, item.main_ab))
        referenced.update(key for path in paths for key in zip_path_match_keys(path))
        fallback_names.update(name.lower() for name in thumbnail_image_file_names(item.thumb_tex))
    return {name for name in candidates if not zip_path_match_keys(name) & referenced
            and Path(normalize_zip_path(name)).name.lower() not in fallback_names}


def write_thumbnail_png(output: Path, data: bytes) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def import_zipmod_item_thumbnail(
    mod_item_id: int,
    image_path: str,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    resolved_db = db_path.resolve()
    if not resolved_db.exists() or not resolved_db.is_file():
        return {"ok": False, "error": "Database not found"}

    source_image = Path(image_path).resolve()
    if not source_image.is_file() or source_image.suffix.lower() != ".png":
        return {"ok": False, "error": "请选择 PNG 图片"}

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        item = conn.execute("SELECT * FROM mod_items WHERE id = ?", (int(mod_item_id),)).fetchone()
        if item is None:
            return {"ok": False, "error": f"Item not found: {mod_item_id}"}
        zipmod = conn.execute("SELECT * FROM zipmods WHERE id = ?", (item["zipmod_id"],)).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {item['zipmod_id']}"}
        if str(item["item_domain"] or "") == "studio":
            from star_manager.services.studio_thumbnails import import_studio_screenshot
            return import_studio_screenshot(conn, item, zipmod, source_image, thumbnail_dir)

        zipmod_path = Path(zipmod["file_path"]).resolve()
        if not zipmod_path.is_file():
            return {"ok": False, "error": "Zipmod file not found"}

        from star_manager.services.studio_thumbnails import read_thumbnail_png

        data = read_thumbnail_png(source_image)
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT * FROM mod_items WHERE id = ?", (int(mod_item_id),)).fetchone()
        if current is None or dict(current) != dict(item):
            raise ValueError("物品索引已变化，请重新选择物品")
        original_stat = zipmod_path.stat()
        csv_path = normalize_zip_path(item["csv_path"])
        item_key = str(item["item_id"] or "")
        digest = hashlib.sha256(f"{csv_path}|{item_key}|".encode() + data).hexdigest()
        image_arcname = f"abdata/thumbnail/star_manager/{digest}.png"
        csv_thumb_ab, csv_thumb_tex = thumbnail_csv_reference_for_arcname(image_arcname)
        new_cache = thumbnail_cache_path(thumbnail_dir, zipmod["guid"], item_key, csv_thumb_ab, csv_thumb_tex)

        with zipfile.ZipFile(zipmod_path, "r") as zf:
            csv_member = find_zip_member(zf, csv_path)
            if csv_member is None:
                return {"ok": False, "error": f"CSV not found in zipmod: {csv_path}"}
            new_csv = rewrite_csv_thumbnail_reference(zf.read(csv_member), item_key, csv_thumb_ab, csv_thumb_tex)
            old_members = superseded_item_thumbnail_members(zf, csv_path, item_key)

        def validate(candidate: Path) -> None:
            stat = zipmod_path.stat()
            if (stat.st_size, stat.st_mtime_ns) != (original_stat.st_size, original_stat.st_mtime_ns):
                raise ValueError("模组文件已变化，请重试")
            with zipfile.ZipFile(candidate) as archive:
                if archive.read(image_arcname) != data or archive.read(csv_path) != new_csv:
                    raise ValueError("缩略图写入验证失败")
            write_thumbnail_png(new_cache, data)

        had_cache = new_cache.is_file()
        try:
            rewrite_zip_members(zipmod_path, {csv_path: new_csv, image_arcname: data}, old_members | {image_arcname},
                                validate_callback=validate)
        except Exception:
            if not had_cache:
                new_cache.unlink(missing_ok=True)
            raise

        now = utc_now()
        stat = zipmod_path.stat()
        candidate = ZipmodCandidate(
            manifest=read_manifest(zipmod_path),
            path=zipmod_path,
            relative_path=zipmod["relative_path"],
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        game_dir = resolve_game_dir_from_zipmod(zipmod["file_path"], zipmod["relative_path"], conn=conn)
        with conn:
            _replace_mod_items(conn, game_dir, int(zipmod["id"]), candidate, thumbnail_dir, now)
            conn.execute(
                """
                UPDATE zipmods
                SET file_size = ?, modified_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (candidate.file_size, candidate.modified_at, now, int(zipmod["id"])),
            )

        # Re-parsing a zipmod replaces its item rows, so return the newly
        # indexed row. The renderer can update its current page in place
        # without rebuilding/reloading the entire database list.
        updated = conn.execute(
            """
            SELECT mod_items.id, mod_items.zipmod_id, mod_items.parse_status,
                   mod_items.thumbnail_status, mod_items.thumbnail_cache_path,
                   mod_items.unity3d_status, mod_items.unity3d_error,
                   mod_items.name, mod_items.kind, mod_items.zipmod_author,
                   mod_items.zipmod_guid, mod_items.item_id, mod_items.csv_path,
                   mod_items.main_ab, zipmods.name AS zipmod_name,
                   zipmods.file_name AS zipmod_file_name
            FROM mod_items
            INNER JOIN zipmods ON zipmods.id = mod_items.zipmod_id
            WHERE mod_items.zipmod_id = ?
              AND mod_items.item_id = ?
            ORDER BY CASE WHEN mod_items.csv_path = ? THEN 0 ELSE 1 END,
                     mod_items.id
            LIMIT 1
            """,
            (int(zipmod["id"]), item_key, csv_path),
        ).fetchone()
        updated_item = None
        if updated is not None:
            cache_path = str(updated["thumbnail_cache_path"] or "")
            if updated["thumbnail_status"] == "ready" and cache_path:
                old_caches = [str(item["thumbnail_cache_path"] or "")]
                for name in old_members:
                    old_ab, old_tex = thumbnail_csv_reference_for_arcname(name)
                    old_caches.append(str(thumbnail_cache_path(thumbnail_dir, zipmod["guid"], item_key, old_ab, old_tex)))
                remove_replaced_thumbnail_caches(conn, thumbnail_dir, old_caches, cache_path)
            updated_item = {
                "id": updated["id"],
                "zipmod_id": updated["zipmod_id"],
                "status": updated["parse_status"],
                "thumbnail_status": updated["thumbnail_status"],
                "thumbnail_cache_path": cache_path,
                "thumbnail_url": f"/mods/thumbnails?path={quote(cache_path)}" if cache_path else "",
                "unity3d_status": updated["unity3d_status"],
                "unity3d_error": updated["unity3d_error"],
                "name": updated["name"],
                "kind": updated["kind"],
                "author": updated["zipmod_author"] or "未知作者",
                "source_mod": updated["zipmod_name"] or updated["zipmod_file_name"],
                "zipmod_guid": updated["zipmod_guid"],
                "item_id": updated["item_id"],
                "csv_path": updated["csv_path"],
                "main_ab": updated["main_ab"],
            }

        response = {
            "ok": True,
            "zipmod_id": int(zipmod["id"]),
            "item_id": int(mod_item_id),
            "image_path": image_arcname,
            "csv_path": csv_path,
            "message": "已导入缩略图并更新 CSV",
        }
        if updated_item is not None:
            response["item"] = updated_item
        return response
    except (OSError, ValueError, sqlite3.Error, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def possible_direct_image_paths(thumb_ab: str, thumb_tex: str) -> list[str]:
    thumb_ab = normalize_zip_path(thumb_ab)
    thumb_tex = normalize_zip_path(thumb_tex)
    paths: list[str] = []
    thumb_ab_stem = normalize_zip_path(str(Path(thumb_ab).with_suffix(""))) if thumb_ab else ""

    if thumb_ab and is_image_path(thumb_ab):
        paths.append(f"abdata/{thumb_ab}")
    if thumb_ab and thumb_tex:
        paths.append(f"abdata/{thumb_ab.rstrip('/')}/{thumb_tex}")
        if not is_image_path(thumb_tex):
            for suffix in (".png", ".jpg", ".jpeg", ".tga"):
                paths.append(f"abdata/{thumb_ab.rstrip('/')}/{thumb_tex}{suffix}")
        if is_unity3d_path(thumb_ab):
            paths.append(f"abdata/{thumb_ab_stem.rstrip('/')}/{thumb_tex}")
            if not is_image_path(thumb_tex):
                for suffix in (".png", ".jpg", ".jpeg", ".tga"):
                    paths.append(f"abdata/{thumb_ab_stem.rstrip('/')}/{thumb_tex}{suffix}")
    if thumb_ab and thumb_tex and is_image_path(thumb_ab):
        paths.append(f"abdata/{thumb_ab}")

    seen: set[str] = set()
    result: list[str] = []
    for path in paths:
        normalized = normalize_zip_path(path)
        if normalized.lower() not in seen:
            seen.add(normalized.lower())
            result.append(normalized)
    return result


def is_paint_or_pattern_item(item: CsvItem) -> bool:
    return str(item.kind or "").strip() in {"313", "348"}


def resource_image_candidates(item: CsvItem) -> list[str]:
    if not is_paint_or_pattern_item(item) or not item.main_ab or not item.main_data:
        return []
    main_path = normalize_abdata_path(item.main_manifest, item.main_ab)
    resource_dir = unity3d_directory_fallback_path(main_path).rstrip("/")
    texture_name = normalize_zip_path(item.main_data)
    candidates = [f"{resource_dir}/{texture_name}"]
    if not is_image_path(texture_name):
        for suffix in (".png", ".jpg", ".jpeg", ".tga"):
            candidates.append(f"{resource_dir}/{texture_name}{suffix}")

    seen: set[str] = set()
    result: list[str] = []
    for candidate in candidates:
        normalized = normalize_zip_path(candidate)
        key = normalized.lower()
        if key not in seen:
            seen.add(key)
            result.append(normalized)
    return result


def write_direct_thumbnail(
    zf: zipfile.ZipFile, member_name: str, output_path: Path
) -> ThumbnailResult:
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(zf.read(member_name))
    except ZIPMOD_MEMBER_READ_ERRORS as exc:
        return ThumbnailResult("", "error", str(exc))
    return ThumbnailResult(str(output_path), "ready", "")


def write_unity_thumbnail_image(image: object, output_path: Path) -> ThumbnailResult:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path)
    return ThumbnailResult(str(output_path), "ready", "")


def asset_name_matches(candidate: str, target: str) -> bool:
    candidate = normalize_zip_path(candidate).lower()
    target = normalize_zip_path(target).lower()
    if not target:
        return False
    candidate_path = Path(candidate)
    target_path = Path(target)
    candidate_names = {
        candidate,
        candidate_path.name,
        candidate_path.stem,
    }
    target_names = {
        target,
        target_path.name,
        target_path.stem,
    }
    return bool(candidate_names & target_names)


def asset_lookup_keys(name: str) -> set[str]:
    normalized = normalize_zip_path(name).lower()
    if not normalized:
        return set()
    path = Path(normalized)
    return {
        normalized,
        path.name,
        path.stem,
    }


def fallback_thumbnail_rank(candidate: str) -> int:
    normalized = normalize_zip_path(candidate).lower()
    name = Path(normalized).name
    stem = Path(normalized).stem
    if stem in {"icon", "thumb", "thumbnail", "preview", "prev"}:
        return 10
    if name in {"thumb_none.png", "thumb_none.jpg", "thumb_none.jpeg"}:
        return 20
    if "thumb" in stem or "thumbnail" in stem or "preview" in stem:
        return 30
    return 0


def extract_unity_thumbnail(
    bundle_bytes: bytes, thumb_tex: str, output_path: Path
) -> ThumbnailResult:
    cache = UnityThumbnailBundleCache()
    return cache.extract(("bytes", hashlib.sha1(bundle_bytes).hexdigest()), bundle_bytes, thumb_tex, output_path)


def preextract_zip_unity_thumbnails(
    candidate: ZipmodCandidate,
    items: Iterable[CsvItem],
    thumbnail_dir: Path,
    zf: zipfile.ZipFile,
    index: ZipMemberIndex | None,
    bundle_cache: UnityThumbnailBundleCache,
    source_cache: ThumbnailSourceCache,
) -> None:
    zip_identity = str(candidate.path.resolve()).lower()
    grouped: dict[str, list[CsvItem]] = {}
    for item in items:
        if item.parse_status != "ok" or not item.thumb_ab or not item.thumb_tex:
            continue
        if is_image_path(item.thumb_ab) or not is_unity3d_path(item.thumb_ab):
            continue
        bundle_path = normalize_zip_path(f"abdata/{item.thumb_ab}")
        member_name = find_zip_member(zf, bundle_path, index)
        if member_name is None:
            continue
        grouped.setdefault(member_name, []).append(item)

    for member_name, bundle_items in grouped.items():
        member_key = member_name.lower()
        source_root = ("zip-unity", zip_identity, member_key)
        uncached_items: list[CsvItem] = []
        for item in bundle_items:
            source_key = (*source_root, item.thumb_tex)
            output_path = thumbnail_cache_path(
                thumbnail_dir,
                candidate.manifest.guid,
                item.item_id,
                item.thumb_ab,
                item.thumb_tex,
            )
            if output_path.exists():
                source_cache.remember(
                    source_key,
                    ThumbnailResult(str(output_path), "ready", ""),
                )
                continue
            if source_cache.get(source_key, output_path) is not None:
                continue
            uncached_items.append(item)
        if not uncached_items:
            continue

        try:
            bundle = bundle_cache.load(("zip", member_key), zf.read(member_name))
        except ZIPMOD_MEMBER_READ_ERRORS:
            continue
        if isinstance(bundle, ThumbnailResult):
            continue

        for item in uncached_items:
            output_path = thumbnail_cache_path(
                thumbnail_dir,
                candidate.manifest.guid,
                item.item_id,
                item.thumb_ab,
                item.thumb_tex,
            )
            source_key = (*source_root, item.thumb_tex)
            if source_cache.get(source_key, output_path) is not None:
                continue
            if output_path.exists():
                result = ThumbnailResult(str(output_path), "ready", "")
            else:
                result = bundle.write_thumbnail(item.thumb_tex, output_path)
            source_cache.remember(source_key, result)


def extract_thumbnail_from_zipmod(
    game_dir: Path,
    candidate: ZipmodCandidate,
    item: CsvItem,
    thumbnail_dir: Path,
    zf: zipfile.ZipFile | None = None,
    index: ZipMemberIndex | None = None,
    bundle_cache: UnityThumbnailBundleCache | None = None,
    source_cache: ThumbnailSourceCache | None = None,
    provider_index: dict[str, list[Unity3dProvider]] | None = None,
) -> ThumbnailResult:
    started_at = time.perf_counter()

    def finish(
        result: ThumbnailResult,
        phase: str,
        cache_hit: bool = False,
        **details: object,
    ) -> ThumbnailResult:
        write_thumbnail_profile(
            {
                "zipmod_guid": candidate.manifest.guid,
                "zipmod_path": str(candidate.path),
                "zipmod_size": candidate.file_size,
                "zipmod_modified_at": candidate.modified_at,
                "item_id": item.item_id,
                "kind": item.kind,
                "csv_path": item.csv_path,
                "thumb_ab": item.thumb_ab,
                "thumb_tex": item.thumb_tex,
                "phase": phase,
                "status": result.status,
                "cache_hit": cache_hit,
                "duration_ms": round((time.perf_counter() - started_at) * 1000, 2),
                "result_path": result.cache_path,
                "error": result.error,
                **details,
            }
        )
        return result

    if item.parse_status != "ok":
        return finish(ThumbnailResult("", "", ""), "skip_parse")
    if not item.thumb_ab and not item.thumb_tex:
        return finish(ThumbnailResult("", "missing", "ThumbAB and ThumbTex are empty"), "skip_empty")
    if not item.thumb_tex:
        return finish(ThumbnailResult("", "missing", "ThumbTex is empty"), "skip_empty_thumb_tex")

    output_path = thumbnail_cache_path(
        thumbnail_dir,
        candidate.manifest.guid,
        item.item_id,
        item.thumb_ab,
        item.thumb_tex,
    )
    if output_path.exists():
        return finish(
            ThumbnailResult(str(output_path), "ready", ""),
            "cache_hit",
            True,
            source_kind="output_cache",
            source_path=str(output_path),
        )

    active_bundle_cache = bundle_cache or UnityThumbnailBundleCache()
    active_source_cache = source_cache or ThumbnailSourceCache()

    def use_source_cache(source_key: tuple[str, ...]) -> ThumbnailResult | None:
        result = active_source_cache.get(source_key, output_path)
        if result is None:
            return None
        phase = "source_cache_hit" if result.status == "ready" else "source_cache_error"
        return finish(result, phase, True, source_kind="source_cache", source_key="|".join(source_key))

    def remember_source(source_key: tuple[str, ...], result: ThumbnailResult) -> ThumbnailResult:
        active_source_cache.remember(source_key, result)
        return result

    zip_identity = str(candidate.path.resolve()).lower()
    game_identity = str(game_dir.resolve()).lower()

    def extract_from_game_abdata() -> ThumbnailResult:
        for direct_path in possible_direct_image_paths(item.thumb_ab, item.thumb_tex):
            source_path = game_dir / normalize_zip_path(direct_path)
            if source_path.is_file():
                source_key = ("game-file", str(source_path.resolve()).lower())
                cached = use_source_cache(source_key)
                if cached is not None:
                    return cached
                source_stat = source_path.stat()
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(source_path.read_bytes())
                return finish(
                    remember_source(source_key, ThumbnailResult(str(output_path), "ready", "")),
                    "game_direct_image",
                    source_kind="game_file",
                    source_path=str(source_path),
                    source_size=source_stat.st_size,
                    source_modified_at=timestamp_to_utc(source_stat.st_mtime),
                )

        source = game_dir / "abdata" / normalize_zip_path(item.thumb_ab)
        if source.is_file() and is_image_path(str(source)):
            source_key = ("game-file", str(source.resolve()).lower())
            cached = use_source_cache(source_key)
            if cached is not None:
                return cached
            source_stat = source.stat()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(source.read_bytes())
            return finish(
                remember_source(source_key, ThumbnailResult(str(output_path), "ready", "")),
                "game_image_file",
                source_kind="game_file",
                source_path=str(source),
                source_size=source_stat.st_size,
                source_modified_at=timestamp_to_utc(source_stat.st_mtime),
            )
        if source.is_dir() and item.thumb_tex:
            for image_name in possible_direct_image_paths("", item.thumb_tex):
                candidate_path = source / Path(image_name).name
                if candidate_path.is_file():
                    source_key = ("game-file", str(candidate_path.resolve()).lower())
                    cached = use_source_cache(source_key)
                    if cached is not None:
                        return cached
                    source_stat = candidate_path.stat()
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_bytes(candidate_path.read_bytes())
                    return finish(
                        remember_source(source_key, ThumbnailResult(str(output_path), "ready", "")),
                        "game_directory_image",
                        source_kind="game_file",
                        source_path=str(candidate_path),
                        source_size=source_stat.st_size,
                        source_modified_at=timestamp_to_utc(source_stat.st_mtime),
                    )
        if source.is_file() and source.suffix.lower() == ".unity3d":
            source_key = ("game-unity", str(source.resolve()).lower(), item.thumb_tex)
            cached = use_source_cache(source_key)
            if cached is not None:
                return cached
            source_stat = source.stat()
            thumbnail = active_bundle_cache.extract(
                ("file", str(source.resolve()).lower()),
                source.read_bytes(),
                item.thumb_tex,
                output_path,
            )
            return finish(
                remember_source(source_key, thumbnail),
                "game_unity_bundle",
                source_kind="game_unity",
                source_path=str(source),
                source_size=source_stat.st_size,
                source_modified_at=timestamp_to_utc(source_stat.st_mtime),
            )
        for resource_path in resource_image_candidates(item):
            source_path = game_dir / normalize_zip_path(resource_path)
            if source_path.is_file():
                source_key = ("game-file", str(source_path.resolve()).lower())
                cached = use_source_cache(source_key)
                if cached is not None:
                    return cached
                source_stat = source_path.stat()
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(source_path.read_bytes())
                return finish(
                    remember_source(source_key, ThumbnailResult(str(output_path), "ready", "")),
                    "game_resource_image",
                    source_kind="game_file",
                    source_path=str(source_path),
                    source_size=source_stat.st_size,
                    source_modified_at=timestamp_to_utc(source_stat.st_mtime),
                )
        missing_key = (
            "game-missing",
            game_identity,
            normalize_zip_path(item.thumb_ab).lower(),
            item.thumb_tex,
        )
        cached = use_source_cache(missing_key)
        if cached is not None:
            return cached
        return finish(
            remember_source(
                missing_key,
                ThumbnailResult(
                    "",
                    "missing",
                    f"thumbnail source not found: abdata/{normalize_zip_path(item.thumb_ab)}",
                ),
            ),
            "game_missing",
            source_kind="game_missing",
            source_path=str(source),
            source_key="|".join(missing_key),
        )

    def extract_from_other_zipmods() -> ThumbnailResult | None:
        """Extract a referenced thumbnail Unity3D from another zipmod.

        A number of small patch zipmods keep only CSV registrations and rely on
        a larger archive for both their main resource and thumbnail bundle. The
        provider index already records archive members for those resources, so
        use it only after the current zipmod and the game directory have been
        checked.
        """
        if not provider_index or not is_unity3d_path(item.thumb_ab):
            return None

        providers = find_other_unity3d_providers(
            provider_index,
            item.thumb_ab,
            str(candidate.path),
        )
        first_failure: ThumbnailResult | None = None
        for provider in providers:
            if provider.source_kind != "file":
                continue
            provider_path = Path(provider.zipmod_path)
            if not provider_path.is_file():
                continue
            provider_identity = str(provider_path.resolve()).lower()
            member_hint = normalize_zip_path(provider.member_path or provider.resource_path)
            source_key = (
                "zip-provider-unity",
                provider_identity,
                member_hint.lower(),
                item.thumb_tex,
            )
            cached = use_source_cache(source_key)
            if cached is not None:
                return finish(
                    cached,
                    "other_zipmod_source_cache",
                    True,
                    source_kind="other_zipmod_unity",
                    source_path=str(provider_path),
                    source_member=member_hint,
                    provider_guid=provider.guid,
                )
            try:
                with zipfile.ZipFile(provider_path, "r") as provider_zf:
                    provider_index_for_archive = ZipMemberIndex(provider_zf)
                    member_name = find_zip_member(
                        provider_zf,
                        member_hint,
                        provider_index_for_archive,
                    )
                    if member_name is None:
                        continue
                    member_info = provider_zf.getinfo(member_name)
                    thumbnail = active_bundle_cache.extract(
                        ("zip-provider", provider_identity, member_name.lower()),
                        provider_zf.read(member_name),
                        item.thumb_tex,
                        output_path,
                    )
            except ZIPMOD_MEMBER_READ_ERRORS as exc:
                first_failure = first_failure or ThumbnailResult(
                    "",
                    "error",
                    f"thumbnail provider read failed: {exc}",
                )
                continue

            if thumbnail.status == "ready":
                return finish(
                    remember_source(source_key, thumbnail),
                    "other_zipmod_unity_bundle",
                    source_kind="other_zipmod_unity",
                    source_path=str(provider_path),
                    source_member=member_name,
                    source_size=member_info.file_size,
                    source_compress_size=member_info.compress_size,
                    provider_guid=provider.guid,
                )
            if first_failure is None:
                first_failure = thumbnail

        return first_failure

    def extract_from_zip(open_zf: zipfile.ZipFile, member_index: ZipMemberIndex | None) -> ThumbnailResult:
        for direct_path in possible_direct_image_paths(item.thumb_ab, item.thumb_tex):
            member_name = find_zip_member(open_zf, direct_path, member_index)
            if member_name is not None:
                source_key = ("zip-member", zip_identity, member_name.lower())
                cached = use_source_cache(source_key)
                if cached is not None:
                    return cached
                member_info = open_zf.getinfo(member_name)
                return finish(
                    remember_source(
                        source_key,
                        write_direct_thumbnail(open_zf, member_name, output_path),
                    ),
                    "zip_direct_image",
                    source_kind="zip_member",
                    source_member=member_name,
                    source_size=member_info.file_size,
                    source_compress_size=member_info.compress_size,
                )

        bundle_path = normalize_zip_path(f"abdata/{item.thumb_ab}")
        member_name = find_zip_member(open_zf, bundle_path, member_index)
        if member_name is None:
            for resource_path in resource_image_candidates(item):
                resource_member = find_zip_member(open_zf, resource_path, member_index)
                if resource_member is not None:
                    source_key = ("zip-member", zip_identity, resource_member.lower())
                    cached = use_source_cache(source_key)
                    if cached is not None:
                        return cached
                    member_info = open_zf.getinfo(resource_member)
                    return finish(
                        remember_source(
                            source_key,
                            write_direct_thumbnail(open_zf, resource_member, output_path),
                        ),
                        "zip_resource_image",
                        source_kind="zip_member",
                        source_member=resource_member,
                        source_size=member_info.file_size,
                        source_compress_size=member_info.compress_size,
                    )
            for candidate_path in main_ab_thumbnail_image_candidates(item):
                main_ab_member = find_zip_member(open_zf, candidate_path, member_index)
                if main_ab_member is not None:
                    source_key = ("zip-member", zip_identity, main_ab_member.lower())
                    cached = use_source_cache(source_key)
                    if cached is not None:
                        return cached
                    member_info = open_zf.getinfo(main_ab_member)
                    return finish(
                        remember_source(
                            source_key,
                            write_direct_thumbnail(open_zf, main_ab_member, output_path),
                        ),
                        "zip_main_ab_image_fallback",
                        source_kind="zip_member",
                        source_member=main_ab_member,
                        source_size=member_info.file_size,
                        source_compress_size=member_info.compress_size,
                    )
            image_member = find_zip_direct_image_by_name(open_zf, item.thumb_tex)
            if image_member is not None:
                source_key = ("zip-member", zip_identity, image_member.lower())
                cached = use_source_cache(source_key)
                if cached is not None:
                    return cached
                member_info = open_zf.getinfo(image_member)
                return finish(
                    remember_source(
                        source_key,
                        write_direct_thumbnail(open_zf, image_member, output_path),
                    ),
                    "zip_direct_image_name_fallback",
                    source_kind="zip_member",
                    source_member=image_member,
                    source_size=member_info.file_size,
                    source_compress_size=member_info.compress_size,
                )
            game_thumbnail = extract_from_game_abdata()
            if game_thumbnail.status == "ready":
                return game_thumbnail
            provider_thumbnail = extract_from_other_zipmods()
            if provider_thumbnail is not None:
                return finish(
                    provider_thumbnail,
                    "other_zipmod_unity_fallback",
                    source_kind="other_zipmod_unity",
                )
            return game_thumbnail
        source_key = ("zip-unity", zip_identity, member_name.lower(), item.thumb_tex)
        cached = use_source_cache(source_key)
        if cached is not None:
            return cached
        member_info = open_zf.getinfo(member_name)
        thumbnail = active_bundle_cache.extract(
            ("zip", member_name.lower()),
            open_zf.read(member_name),
            item.thumb_tex,
            output_path,
        )
        if thumbnail.status == "ready":
            return finish(
                remember_source(source_key, thumbnail),
                "zip_unity_bundle",
                source_kind="zip_unity",
                source_member=member_name,
                source_size=member_info.file_size,
                source_compress_size=member_info.compress_size,
            )
        for resource_path in resource_image_candidates(item):
            resource_member = find_zip_member(open_zf, resource_path, member_index)
            if resource_member is not None:
                fallback_key = ("zip-member", zip_identity, resource_member.lower())
                cached = use_source_cache(fallback_key)
                if cached is not None:
                    return cached
                member_info = open_zf.getinfo(resource_member)
                return finish(
                    remember_source(
                        fallback_key,
                        write_direct_thumbnail(open_zf, resource_member, output_path),
                    ),
                    "zip_resource_fallback",
                    source_kind="zip_member",
                    source_member=resource_member,
                    source_size=member_info.file_size,
                    source_compress_size=member_info.compress_size,
                )
        provider_thumbnail = extract_from_other_zipmods()
        if provider_thumbnail is not None:
            return finish(
                provider_thumbnail,
                "other_zipmod_unity_fallback",
                source_kind="other_zipmod_unity",
            )
        return finish(
            remember_source(source_key, thumbnail),
            "zip_unity_bundle_fallback",
            source_kind="zip_unity",
            source_member=member_name,
            source_size=member_info.file_size,
            source_compress_size=member_info.compress_size,
        )

    try:
        if zf is not None:
            return extract_from_zip(zf, index)
        with zipfile.ZipFile(candidate.path, "r") as opened_zf:
            return extract_from_zip(opened_zf, ZipMemberIndex(opened_zf))
    except ZIPMOD_MEMBER_READ_ERRORS as exc:
        return finish(ThumbnailResult("", "error", str(exc)), "zip_error")


_THUMBNAIL_RECOVERY_LOCK = threading.Lock()


def ensure_mod_item_thumbnail(
    mod_item_id: int,
    db_path: Path = DEFAULT_DB_PATH,
    thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
) -> dict:
    """Resolve or lazily rebuild one item's thumbnail cache from its zipmod."""
    resolved_db = db_path.resolve()
    if not resolved_db.exists() or not resolved_db.is_file():
        return {"ok": False, "error": "Database not found"}

    from star_manager.services.mod_database_queries import resolve_thumbnail_cache_path

    conn = sqlite3.connect(resolved_db)
    conn.row_factory = sqlite3.Row
    try:
        init_db(conn)
        item = conn.execute(
            "SELECT * FROM mod_items WHERE id = ?",
            (int(mod_item_id),),
        ).fetchone()
        if item is None:
            return {"ok": False, "error": f"Item not found: {mod_item_id}"}
        if str(item["item_domain"] or "") == "studio":
            from star_manager.services.studio_thumbnails import recover_studio_thumbnail
            return recover_studio_thumbnail(conn, item, thumbnail_dir)
        if str(item["parse_status"] or "") != "ok":
            return {"ok": False, "error": "Item parsing is not ready"}
        if not str(item["thumb_tex"] or "").strip():
            return {"ok": False, "error": "Item has no thumbnail texture reference"}

        resolved_cache = resolve_thumbnail_cache_path(
            str(item["thumbnail_cache_path"] or ""),
            thumbnail_dir,
        )
        if resolved_cache is not None:
            cache_path = str(resolved_cache)
            with conn:
                conn.execute(
                    """
                    UPDATE mod_items
                    SET thumbnail_cache_path = ?, thumbnail_status = 'ready',
                        thumbnail_error = '', updated_at = ?
                    WHERE id = ?
                    """,
                    (cache_path, utc_now(), int(mod_item_id)),
                )
            return {
                "ok": True,
                "item_id": int(mod_item_id),
                "thumbnail_cache_path": cache_path,
                "thumbnail_status": "ready",
                "thumbnail_url": f"/mods/thumbnails?path={quote(cache_path)}",
            }

        zipmod = conn.execute(
            "SELECT * FROM zipmods WHERE id = ?",
            (int(item["zipmod_id"]),),
        ).fetchone()
        if zipmod is None:
            return {"ok": False, "error": f"Zipmod not found: {item['zipmod_id']}"}

        zipmod_path = Path(str(zipmod["file_path"] or "")).resolve()
        if not zipmod_path.is_file():
            return {"ok": False, "error": "Zipmod file not found"}

        stat = zipmod_path.stat()
        candidate = ZipmodCandidate(
            manifest=ManifestData(
                str(zipmod["guid"] or item["zipmod_guid"] or ""),
                str(zipmod["name"] or ""),
                str(zipmod["version"] or ""),
                str(zipmod["author"] or ""),
                str(zipmod["scan_status"] or "ok"),
                str(zipmod["scan_error"] or ""),
                parse_mod_types(zipmod["mod_types_json"]),
            ),
            path=zipmod_path,
            relative_path=str(zipmod["relative_path"] or ""),
            file_size=stat.st_size,
            modified_at=timestamp_to_utc(stat.st_mtime),
        )
        csv_item = CsvItem(
            csv_path=str(item["csv_path"] or ""),
            item_id=str(item["item_id"] or ""),
            kind=str(item["kind"] or ""),
            name=str(item["name"] or ""),
            main_manifest=str(item["main_manifest"] or ""),
            main_ab=str(item["main_ab"] or ""),
            main_data=str(item["main_data"] or ""),
            tex_ab=str(item["tex_ab"] or ""),
            thumb_ab=str(item["thumb_ab"] or ""),
            thumb_tex=str(item["thumb_tex"] or ""),
            parse_status=str(item["parse_status"] or ""),
            parse_error=str(item["parse_error"] or ""),
        )
        game_dir = resolve_game_dir_from_zipmod(
            str(zipmod["file_path"] or ""),
            str(zipmod["relative_path"] or ""),
            conn=conn,
        )
        provider_index = load_unity3d_provider_index(conn)

        with _THUMBNAIL_RECOVERY_LOCK:
            # Another visible row may share the same cache key and finish while
            # this request is waiting for the extraction lock.
            resolved_cache = resolve_thumbnail_cache_path(
                str(item["thumbnail_cache_path"] or ""),
                thumbnail_dir,
            )
            if resolved_cache is None:
                result = extract_thumbnail_from_zipmod(
                    game_dir,
                    candidate,
                    csv_item,
                    thumbnail_dir,
                    provider_index=provider_index,
                )
            else:
                result = ThumbnailResult(str(resolved_cache), "ready", "")

        cache_path = str(result.cache_path or "")
        if result.status == "ready" and not Path(cache_path).is_file():
            result = ThumbnailResult("", "error", "thumbnail cache was not written")

        with conn:
            conn.execute(
                """
                UPDATE mod_items
                SET thumbnail_cache_path = ?, thumbnail_status = ?,
                    thumbnail_error = ?, updated_at = ?
                WHERE id = ?
                """,
                (cache_path, result.status, result.error, utc_now(), int(mod_item_id)),
            )

        if result.status != "ready" or not cache_path:
            return {
                "ok": False,
                "item_id": int(mod_item_id),
                "thumbnail_status": result.status,
                "thumbnail_error": result.error,
            }
        return {
            "ok": True,
            "item_id": int(mod_item_id),
            "thumbnail_cache_path": cache_path,
            "thumbnail_status": result.status,
            "thumbnail_url": f"/mods/thumbnails?path={quote(cache_path)}",
        }
    except ZIPMOD_THUMBNAIL_TASK_ERRORS as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()
