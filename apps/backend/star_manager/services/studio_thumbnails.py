"""Studio PNG thumbnails, independent of Unity and Quick Access Box at runtime."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
from typing import Iterable
from urllib.parse import quote
import xml.etree.ElementTree as ET
import zipfile
import zlib

from PIL import Image

from star_manager.services.mod_database_core import (
    CsvItem, DEFAULT_DB_PATH, DEFAULT_THUMBNAIL_DIR, MOD_INDEX_GAME_DIR,
    ThumbnailResult, get_database_metadata, get_indexed_auxiliary_mod_dirs, init_db, mod_library_roots, utc_now,
)

MAX_PNG_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 64 * 1024 * 1024


def stable_hash(value: str) -> int:
    data = value.encode('utf-16-le', errors='surrogatepass')
    chars = [int.from_bytes(data[i:i + 2], 'little') for i in range(0, len(data), 2)]
    a = b = 5381
    for i in range(0, len(chars), 2):
        if not chars[i]:
            break
        a = (((a << 5) + a) ^ chars[i]) & 0xffffffff
        if i + 1 == len(chars) or not chars[i + 1]:
            break
        b = (((b << 5) + b) ^ chars[i + 1]) & 0xffffffff
    return (a + b * 1566083941) & 0xffffffff


def thumbnail_keys(item: CsvItem, guid: str) -> tuple[str, ...]:
    try:
        group, category, slot = int(item.studio_group_id), int(item.studio_category_id), int(item.item_id)
    except (ValueError, TypeError):
        return ()
    invalid = set('<>:"/\\|?*') | {chr(i) for i in range(32)}
    name = ''.join({'"': '\u201d', '/': '\u2044'}.get(c, '_') if c in invalid else c for c in item.name) or '_'
    prefix = f'{group:08d}-{category:08d}'
    return (f'{prefix}-{slot:08d}-{stable_hash(guid):08X}',
            f'{prefix}-{name}', f'{prefix}-{slot:08d}')


def row_item(row) -> CsvItem:
    return CsvItem(**{name: row[name] for name in CsvItem.__dataclass_fields__})


@dataclass(frozen=True)
class PngSource:
    archive: Path
    member: str
    offset: int
    crc: int
    size: int
    archive_size: int
    mtime_ns: int


def png_index(zf: zipfile.ZipFile, wanted: set[str] | None = None) -> dict[str, list[PngSource]]:
    archive = Path(zf.filename).resolve()
    stat = archive.stat()
    index = defaultdict(list)
    for info in zf.infolist():
        path = info.filename.replace('\\', '/')
        if info.is_dir() or not path.lower().startswith('abdata/') or not path.lower().endswith('.png'):
            continue
        key = path.rsplit('/', 1)[-1][:-4]
        if wanted is None or key in wanted:
            index[key].append(PngSource(archive, info.filename, info.header_offset, info.CRC,
                                        info.file_size, stat.st_size, stat.st_mtime_ns))
    return index


def key_owners(items: Iterable[tuple[CsvItem, str]]) -> dict[str, set[tuple]]:
    owners = defaultdict(set)
    for item, guid in items:
        identity = (guid, item.csv_path, item.studio_group_id, item.studio_category_id, item.item_id)
        for key in thumbnail_keys(item, guid):
            owners[key].add(identity)
    return owners


def extract_studio_thumbnail(item: CsvItem, guid: str, thumbnail_dir: Path,
                             index: dict[str, list[PngSource]], owners: dict,
                             zf: zipfile.ZipFile | None = None, *, installed_archive: Path | None = None) -> ThumbnailResult:
    if item.parse_status != 'ok':
        return ThumbnailResult('', 'not_applicable', '')
    for key in thumbnail_keys(item, guid):
        candidates = index.get(key, [])
        if not candidates:
            continue
        if len(owners.get(key, ())) > 1:
            return ThumbnailResult('', 'not_applicable', '工作室缩略图存在重名歧义')
        length = max(len(s.member.replace('\\', '/')) for s in candidates)
        winners = [s for s in candidates if len(s.member.replace('\\', '/')) == length]
        if len({(s.crc, s.size) for s in winners}) > 1:
            return ThumbnailResult('', 'not_applicable', '工作室缩略图来源冲突')
        source = winners[0]
        own_zip = None
        temporary = None
        try:
            stat = source.archive.stat()
            if (stat.st_size, stat.st_mtime_ns) != (source.archive_size, source.mtime_ns):
                raise ValueError('缩略图来源已变化，请重试')
            identity = [guid, item.csv_path, item.studio_group_id, item.studio_category_id, item.item_id,
                        str(installed_archive or source.archive), source.member, source.offset, source.crc,
                        source.archive_size, source.mtime_ns]
            digest = hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode()).hexdigest()
            output = thumbnail_dir.resolve() / 'studio' / f'{digest}.png'
            if output.is_file():
                return ThumbnailResult(str(output), 'ready', '')
            if not 0 < source.size <= MAX_PNG_BYTES:
                raise ValueError('工作室 PNG 大小超限')
            active = zf if zf is not None and Path(zf.filename).resolve() == source.archive else None
            if active is None:
                own_zip = active = zipfile.ZipFile(source.archive)
            manifest = ET.fromstring(active.read('manifest.xml'))
            if not (manifest.findtext('guid') or '').strip():
                raise ValueError('缩略图包缺少有效 manifest GUID')
            member = next(e for e in active.infolist() if e.header_offset == source.offset)
            if (member.filename, member.CRC, member.file_size) != (source.member, source.crc, source.size):
                raise ValueError('缩略图 ZIP 成员已变化')
            with active.open(member) as stream:
                data = stream.read(MAX_PNG_BYTES + 1)
            if len(data) > MAX_PNG_BYTES or not data.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError('工作室缩略图不是有效 PNG')
            with Image.open(BytesIO(data)) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise ValueError('工作室 PNG 像素超限')
                image.load()
            if source.archive.stat().st_mtime_ns != source.mtime_ns:
                raise ValueError('缩略图来源已变化，请重试')
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=output.parent, suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            temporary.replace(output)
            return ThumbnailResult(str(output), 'ready', '')
        except (OSError, ValueError, KeyError, StopIteration, RuntimeError, zipfile.BadZipFile, zlib.error,
                EOFError, SyntaxError,
                ET.ParseError, Image.DecompressionBombError) as exc:
            return ThumbnailResult('', 'not_applicable', str(exc))
        finally:
            if own_zip is not None:
                own_zip.close()
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return ThumbnailResult('', 'not_applicable', '')


def source_is_current(row, roots: tuple[Path, ...]) -> bool:
    try:
        path = Path(row['file_path']).resolve()
        if not any(root in path.parents for root in roots) or not path.is_file():
            return False
        stat = path.stat()
        expected = datetime.fromisoformat(row['modified_at']).timestamp()
    except (OSError, ValueError, TypeError):
        return False
    return stat.st_size == row['file_size'] and abs(stat.st_mtime - expected) <= 1.1


def read_thumbnail_png(source: Path) -> bytes:
    with source.open('rb') as stream:
        data = stream.read(MAX_PNG_BYTES + 1)
    if len(data) > MAX_PNG_BYTES:
        raise ValueError('PNG 大小超限')
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('缩略图不是有效 PNG')
    try:
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError('PNG 像素超限')
            image.load()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('缩略图不是有效 PNG') from exc
    return data


def import_studio_screenshot(conn, item, zipmod, source_image: Path, thumbnail_dir: Path) -> dict:
    """Persist a preview screenshot as a QAB PNG, leaving Studio CSV and other items intact."""
    from star_manager.services.mod_database_assets import (
        find_zip_member, remove_replaced_thumbnail_caches, rewrite_zip_members, resolve_game_dir_from_zipmod,
    )
    from star_manager.services.mod_database_core import timestamp_to_utc

    path = Path(zipmod['file_path']).resolve()
    game = resolve_game_dir_from_zipmod(str(path), zipmod['relative_path'], conn=conn)
    roots = mod_library_roots(game, get_indexed_auxiliary_mod_dirs(conn))
    if zipmod['scan_status'] == 'stale' or not source_is_current(zipmod, roots):
        return dict(ok=False, error='模组文件已变化，请先刷新数据库')
    keys = thumbnail_keys(row_item(item), item['zipmod_guid'])
    if item['parse_status'] != 'ok' or not keys:
        return dict(ok=False, error='工作室物品索引不可用')
    siblings = conn.execute("SELECT * FROM mod_items WHERE item_domain='studio'").fetchall()
    owners = key_owners((row_item(row), row['zipmod_guid']) for row in siblings)
    if len(owners.get(keys[0], ())) > 1:
        return dict(ok=False, error='工作室缩略图标识存在歧义，无法写入')
    try:
        data = read_thumbnail_png(source_image)
        stat = path.stat()
        signature = (stat.st_size, stat.st_mtime_ns)
        member = f'abdata/studio_thumbnails/{keys[0]}.png'
        removable_keys = {key for key in keys if len(owners.get(key, ())) == 1}
        with zipfile.ZipFile(path) as archive:
            if (ET.fromstring(archive.read('manifest.xml')).findtext('guid') or '').strip() != item['zipmod_guid']:
                raise ValueError('模组 GUID 与数据库不一致')
            if find_zip_member(archive, item['csv_path']) is None:
                raise ValueError('工作室物品 CSV 已不存在')
            old_members = {source.member for sources in png_index(archive, removable_keys).values() for source in sources}

        result = None
        def validate(candidate):
            nonlocal result
            current = path.stat()
            if (current.st_size, current.st_mtime_ns) != signature:
                raise ValueError('模组文件已变化，请重试')
            with zipfile.ZipFile(candidate) as archive:
                if archive.read(member) != data:
                    raise ValueError('工作室截图写入验证失败')
                index = png_index(archive, {keys[0]})
                result = extract_studio_thumbnail(row_item(item), item['zipmod_guid'], thumbnail_dir,
                                                  index, owners, archive, installed_archive=path)
                if result.status != 'ready':
                    raise ValueError(result.error or '工作室截图缓存写入失败')

        with conn:
            # Serialize with rebuilds so the selected row cannot change during archive write-back.
            conn.execute('BEGIN IMMEDIATE')
            current = conn.execute('SELECT * FROM mod_items WHERE id=?', (item['id'],)).fetchone()
            if current is None or dict(current) != dict(item):
                raise ValueError('物品索引已变化，请重新选择物品')
            rewrite_zip_members(path, {member: data}, old_members | {member}, validate_callback=validate)
            now = utc_now()
            stat = path.stat()
            conn.execute('''UPDATE zipmods SET file_size=?, modified_at=?, updated_at=? WHERE id=?''',
                         (stat.st_size, timestamp_to_utc(stat.st_mtime), now, zipmod['id']))
            conn.execute('''UPDATE mod_items SET thumbnail_cache_path=?, thumbnail_status='ready',
                            thumbnail_error='', updated_at=? WHERE id=?''', (result.cache_path, now, item['id']))
        remove_replaced_thumbnail_caches(conn, thumbnail_dir, [item['thumbnail_cache_path']], result.cache_path)
        updated = dict(item)
        updated.update(thumbnail_cache_path=result.cache_path, thumbnail_status='ready', thumbnail_error='',
                       updated_at=now, status=item['parse_status'], author=item['zipmod_author'],
                       source_mod=zipmod['name'] or zipmod['file_name'],
                       thumbnail_url=f'/mods/thumbnails?path={quote(result.cache_path)}')
        return dict(ok=True, zipmod_id=zipmod['id'], item_id=item['id'], image_path=member,
                    csv_path=item['csv_path'], item=updated, message='已使用 3D 截图补全工作室缩略图')
    except (OSError, ValueError, KeyError, RuntimeError, NotImplementedError, zlib.error, sqlite3.Error,
            ET.ParseError, zipfile.BadZipFile, Image.DecompressionBombError) as exc:
        return dict(ok=False, error=str(exc))


def recover_studio_thumbnail(conn, item, thumbnail_dir: Path) -> dict:
    """Recover a lost own-package cache without scanning every mod during image GETs."""
    from star_manager.services.mod_database_queries import resolve_thumbnail_cache_path
    row = conn.execute('''SELECT mi.*, z.file_path, z.file_size, z.modified_at
                          FROM mod_items mi JOIN zipmods z ON z.id=mi.zipmod_id WHERE mi.id=?''',
                       (item['id'],)).fetchone()
    if row is None or row['parse_status'] != 'ok':
        return dict(ok=False, error='工作室物品索引不可用')
    cached = resolve_thumbnail_cache_path(row['thumbnail_cache_path'], thumbnail_dir)
    if cached is not None:
        return dict(ok=True, thumbnail_cache_path=str(cached), thumbnail_status='ready')
    path = Path(row['file_path']).resolve()
    mods = next((p for p in path.parents if p.name.lower() == 'mods'), path.parent)
    if not source_is_current(row, (mods,)):
        return dict(ok=False, error='模组文件已变化，请先刷新数据库')
    try:
        with zipfile.ZipFile(path) as zf:
            if (ET.fromstring(zf.read('manifest.xml')).findtext('guid') or '').strip() != row['zipmod_guid']:
                return dict(ok=False, error='模组 GUID 与数据库不一致')
            siblings = conn.execute("SELECT * FROM mod_items WHERE item_domain='studio'").fetchall()
            result = extract_studio_thumbnail(row_item(row), row['zipmod_guid'], thumbnail_dir,
                                             png_index(zf), key_owners((row_item(s), s['zipmod_guid'])
                                                                        for s in siblings), zf)
        with conn:
            conn.execute('''UPDATE mod_items SET thumbnail_cache_path=?, thumbnail_status=?,
                            thumbnail_error=?, updated_at=? WHERE id=? AND updated_at=?''',
                         (result.cache_path, result.status, result.error, utc_now(), row['id'], row['updated_at']))
        return dict(ok=result.status == 'ready', thumbnail_cache_path=result.cache_path,
                    thumbnail_status=result.status,
                    error='' if result.status == 'ready' else
                    result.error or '请使用工作室缩略图补全工具查找图片')
    except (OSError, ValueError, KeyError, RuntimeError, NotImplementedError, zlib.error,
            ET.ParseError, zipfile.BadZipFile):
        return dict(ok=False, error='工作室缩略图读取失败')


def complete_studio_thumbnails(game_dir: Path, db_path: Path = DEFAULT_DB_PATH,
                               thumbnail_dir: Path = DEFAULT_THUMBNAIL_DIR,
                               progress_callback=None, item_ids: list[int] | None = None) -> dict:
    """Fill missing caches from all installed PNG packs; never rewrite a zipmod."""
    game_dir = game_dir.resolve()
    if not db_path.is_file():
        raise ValueError('请先选择游戏目录并建立数据库')
    def progress(value, message):
        if progress_callback:
            progress_callback(value, message)

    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    stats = dict(total_count=0, completed_count=0, existing_count=0, missing_count=0,
                 ambiguous_count=0, skipped_count=0, failure_count=0, archive_failure_count=0)
    try:
        init_db(conn)
        indexed_game_dir = get_database_metadata(conn, MOD_INDEX_GAME_DIR)
        auxiliary = get_indexed_auxiliary_mod_dirs(conn) if Path(indexed_game_dir) == game_dir else ()
        roots = mod_library_roots(game_dir, auxiliary)
        if not any(root.is_dir() for root in roots):
            raise ValueError('请先选择游戏目录并建立数据库')
        rows = [dict(r) for r in conn.execute('''
            SELECT mi.*, z.file_path, z.relative_path, z.file_size, z.modified_at, z.scan_status
            FROM mod_items mi JOIN zipmods z ON z.id=mi.zipmod_id
            WHERE mi.item_domain='studio' AND z.scan_status != 'stale'
        ''')]
        owners = key_owners((row_item(r), r['zipmod_guid']) for r in rows)
        requested = set(item_ids) if item_ids is not None else None
        jobs = []
        from star_manager.services.mod_database_queries import resolve_thumbnail_cache_path
        for row in rows:
            if requested is not None and row['id'] not in requested:
                continue
            stats['total_count'] += 1
            if row['parse_status'] != 'ok' or not source_is_current(row, roots):
                stats['skipped_count'] += 1
            elif resolve_thumbnail_cache_path(row['thumbnail_cache_path'], thumbnail_dir) is not None:
                stats['existing_count'] += 1
            else:
                jobs.append(row)
        if not jobs:
            progress(100, '工作室缩略图已检查')
            return dict(ok=True, **stats)
        wanted = {key for row in jobs for key in thumbnail_keys(row_item(row), row['zipmod_guid'])}
        index = defaultdict(list)
        from star_manager.services.mod_database import iter_zipmod_file_stats

        archives = sorted(path for _root, path, _stat in iter_zipmod_file_stats(roots))
        progress(1, '正在查找工作室缩略图 PNG')
        for i, archive in enumerate(archives):
            try:
                with zipfile.ZipFile(archive) as zf:
                    for key, sources in png_index(zf, wanted).items():
                        index[key].extend(sources)
            except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
                stats['archive_failure_count'] += 1
            if i % 50 == 0:
                progress(1 + 44 * (i + 1) / max(len(archives), 1),
                         f'已扫描 {i + 1}/{len(archives)} 个模组')
        validated = {}
        for i, row in enumerate(jobs):
            path = row['file_path']
            try:
                if path not in validated:
                    with zipfile.ZipFile(path) as zf:
                        manifest = ET.fromstring(zf.read('manifest.xml'))
                        validated[path] = (manifest.findtext('guid') or '').strip() == row['zipmod_guid']
                if not validated[path] or not source_is_current(row, roots):
                    stats['skipped_count'] += 1
                    continue
                result = extract_studio_thumbnail(row_item(row), row['zipmod_guid'], thumbnail_dir, index, owners)
                # Guard against a rebuild/import changing this row while PNGs were being scanned.
                with conn:
                    updated = conn.execute('''
                        UPDATE mod_items SET thumbnail_cache_path=?, thumbnail_status=?,
                            thumbnail_error=?, updated_at=?
                        WHERE id=? AND zipmod_guid=? AND csv_path=? AND item_id=? AND updated_at=?
                    ''', (result.cache_path, result.status, result.error, utc_now(), row['id'],
                          row['zipmod_guid'], row['csv_path'], row['item_id'], row['updated_at'])).rowcount
                if not updated:
                    stats['skipped_count'] += 1
                elif result.status == 'ready':
                    stats['completed_count'] += 1
                elif '歧义' in result.error or '冲突' in result.error:
                    stats['ambiguous_count'] += 1
                elif result.error:
                    stats['failure_count'] += 1
                else:
                    stats['missing_count'] += 1
            except (OSError, zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError,
                    zlib.error, ET.ParseError):
                stats['failure_count'] += 1
            finally:
                if i % 25 == 0 or i + 1 == len(jobs):
                    progress(45 + 55 * (i + 1) / len(jobs),
                             f'已处理 {i + 1}/{len(jobs)} 个工作室物品，补全 {stats["completed_count"]} 个')
        return dict(ok=True, **stats)
    finally:
        conn.close()
