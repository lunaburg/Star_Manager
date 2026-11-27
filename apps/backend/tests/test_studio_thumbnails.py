import hashlib
from contextlib import closing
from dataclasses import asdict, replace
from io import BytesIO
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from star_manager.services.mod_database_core import CsvItem, ZipmodCandidate, init_db, timestamp_to_utc
from star_manager.services.mod_database_assets import ensure_mod_item_thumbnail, import_zipmod_item_thumbnail, read_manifest
from star_manager.services.mod_database import prepare_mod_items
from star_manager.services.mod_database_queries import list_mod_items
from star_manager.services.studio_thumbnails import (
    complete_studio_thumbnails, extract_studio_thumbnail, key_owners, png_index, thumbnail_keys,
)
import bridge


def png(color='red'):
    output = BytesIO()
    Image.new('RGBA', (16, 24), color).save(output, format='PNG')
    return output.getvalue()


class StudioThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / 'game'
        self.mods = self.game / 'mods'
        self.mods.mkdir(parents=True)
        self.db = self.root / 'index.sqlite'
        self.thumbs = self.root / 'thumbnails'
        self.item = CsvItem('abdata/studio/info/test/ItemList_00_9_4.csv', '2', '__studio_item__',
                            'Chair', 'abdata', 'studio/model.unity3d', 'chair', '', '', 'ok', '',
                            item_domain='studio', studio_group_id='9', studio_category_id='4')

    def archive(self, name='item.zipmod', guid='item.guid', images=None, items=None):
        path = self.mods / name
        with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.xml', f'<manifest><guid>{guid}</guid><name>Test</name></manifest>')
            z.writestr(self.item.csv_path, 'ID,BigCategory,MidCategory,Name,Manifest,Bundle,Object\n' +
                       ''.join(f'{i.item_id},{i.studio_group_id},{i.studio_category_id},{i.name},abdata,studio/model.unity3d,chair\n'
                               for i in (items or [self.item])))
            for member, data in (images or {}).items():
                z.writestr(member, data)
        return path

    def register(self, path, items=None):
        items = items or [self.item]
        manifest = read_manifest(path)
        stat = path.stat()
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        self.addCleanup(conn.close)
        init_db(conn)
        with conn:
            zid = conn.execute('''INSERT INTO zipmods(guid,name,author,file_path,relative_path,file_name,
                      file_size,modified_at,scan_status,last_scanned_at,created_at,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,'ok','now','now','now')''',
                      (manifest.guid, 'Test', '', str(path), path.name, path.name,
                       stat.st_size, timestamp_to_utc(stat.st_mtime))).lastrowid
            ids = []
            for item in items:
                data = dict(asdict(item), zipmod_id=zid, zipmod_guid=manifest.guid,
                            thumbnail_status='not_applicable', created_at='now', updated_at='now')
                ids.append(conn.execute(f'INSERT INTO mod_items({",".join(data)}) VALUES({",".join("?" for _ in data)})',
                                        list(data.values())).lastrowid)
        conn.close()
        return ids

    def extract(self, path, item=None, siblings=None):
        item = item or self.item
        with zipfile.ZipFile(path) as z:
            return extract_studio_thumbnail(item, 'item.guid', self.thumbs, png_index(z),
                                             key_owners((i, 'item.guid') for i in (siblings or [item])), z)

    def test_build_extracts_png_and_listing_exposes_thumbnail(self):
        member = 'abdata/studio_thumbnails/' + thumbnail_keys(self.item, 'item.guid')[1] + '.png'
        source = self.archive(images={member: png()})
        stat = source.stat()
        candidate = ZipmodCandidate(read_manifest(source), source, source.name, stat.st_size, timestamp_to_utc(stat.st_mtime))
        prepared = prepare_mod_items(self.game, candidate, self.thumbs)
        self.assertEqual(prepared.items[0].thumbnail_status, 'ready')
        self.assertEqual(Path(prepared.items[0].thumbnail_cache_path).read_bytes(), png())
        item_id = self.register(source)[0]
        result = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(result['completed_count'], 1)
        with patch('star_manager.services.mod_database_queries.DEFAULT_THUMBNAIL_DIR', self.thumbs):
            # Explicit resolver default is captured at definition time; patch its call for this custom root.
            from star_manager.services.mod_database_queries import resolve_thumbnail_cache_path
            with patch('star_manager.services.mod_database_queries.thumbnail_url_for_cache_path',
                       side_effect=lambda p: '/mods/thumbnails' if resolve_thumbnail_cache_path(p, self.thumbs) else ''):
                row = list_mod_items(db_path=self.db)['rows'][0]
        self.assertEqual(row['id'], item_id)
        self.assertEqual(row['thumbnail_url'], '/mods/thumbnails')

    def test_external_pack_backfills_old_database_and_keeps_game_files_unchanged(self):
        source = self.archive()
        self.register(source)
        key = thumbnail_keys(self.item, 'item.guid')[1]
        pack = self.archive('thumbs.zipmod', 'thumbs.guid', {f'abdata/stuthumb/BetterRepack/{key}.png': png()})
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in [source, pack]}
        progress = []
        result = complete_studio_thumbnails(self.game, self.db, self.thumbs,
                                            lambda value, message: progress.append(value))
        self.assertEqual(result['completed_count'], 1)
        self.assertEqual(progress[-1], 100)
        self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before})
        with patch('star_manager.services.studio_thumbnails.png_index', side_effect=AssertionError('should not rescan')):
            again = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(again['existing_count'], 1)

    def test_guid_slot_and_non_ascii_names(self):
        for i, item in enumerate([self.item, replace(self.item, name='\u7bb1\u5b50/"A"')]):
            key = thumbnail_keys(item, 'item.guid')[i]
            source = self.archive(images={f'abdata/thumbs/{key}.png': png()})
            self.assertEqual(self.extract(source, item).status, 'ready')

    def test_same_slot_different_groups_have_distinct_cache_keys(self):
        other = replace(self.item, studio_group_id='10')
        images = {f'abdata/thumbs/{thumbnail_keys(i, "item.guid")[0]}.png': png(c)
                  for i, c in [(self.item, 'red'), (other, 'blue')]}
        source = self.archive(images=images)
        first, second = self.extract(source), self.extract(source, other)
        self.assertNotEqual(first.cache_path, second.cache_path)
        self.assertNotEqual(Path(first.cache_path).read_bytes(), Path(second.cache_path).read_bytes())

    def test_source_change_uses_new_cache_path(self):
        member = 'abdata/thumbs/' + thumbnail_keys(self.item, 'item.guid')[1] + '.png'
        source = self.archive(images={member: png()})
        first = self.extract(source)
        source = self.archive(images={member: png('blue')})
        second = self.extract(source)
        self.assertNotEqual(first.cache_path, second.cache_path)

    def test_corrupt_png_never_enters_cache(self):
        key = thumbnail_keys(self.item, 'item.guid')[1]
        source = self.archive(images={f'abdata/thumbs/{key}.png': b'not a PNG'})
        self.register(source)
        result = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(result['failure_count'], 1)
        self.assertFalse(list(self.thumbs.rglob('*.png')))

    def test_duplicate_item_names_are_rejected(self):
        other = replace(self.item, item_id='3')
        key = thumbnail_keys(self.item, 'item.guid')[1]
        source = self.archive(images={f'abdata/thumbs/{key}.png': png()}, items=[self.item, other])
        self.register(source, [self.item, other])
        result = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(result['ambiguous_count'], 2)
        self.assertEqual(result['completed_count'], 0)

    def test_conflicting_external_packs_are_rejected(self):
        self.register(self.archive())
        key = thumbnail_keys(self.item, 'item.guid')[1]
        self.archive('one.zipmod', 'one', {f'abdata/thumbs/{key}.png': png()})
        self.archive('two.zipmod', 'two', {f'abdata/thumbs/{key}.png': png('blue')})
        result = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(result['ambiguous_count'], 1)

    def test_stale_source_skipped_and_missing_png_stays_out_of_diagnostics(self):
        source = self.archive()
        self.register(source)
        missing = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(missing['missing_count'], 1)
        self.assertEqual(list_mod_items(db_path=self.db, status='thumb')['total'], 0)
        source.write_bytes(source.read_bytes() + b'changed')
        stale = complete_studio_thumbnails(self.game, self.db, self.thumbs)
        self.assertEqual(stale['skipped_count'], 1)

    def test_lazy_recovery_from_own_png(self):
        member = 'abdata/thumbs/' + thumbnail_keys(self.item, 'item.guid')[1] + '.png'
        item_id = self.register(self.archive(images={member: png()}))[0]
        result = ensure_mod_item_thumbnail(item_id, self.db, self.thumbs)
        self.assertTrue(result['ok'])
        self.assertTrue(Path(result['thumbnail_cache_path']).is_file())

    def test_screenshot_persists_without_changing_csv_or_sibling_thumbnails(self):
        other = replace(self.item, item_id='3', name='Table')
        old_member = f'abdata/thumbs/{thumbnail_keys(self.item, "item.guid")[1]}.png'
        source = self.archive(images={old_member: png('red')}, items=[self.item, other])
        ids = self.register(source, [self.item, other])
        complete_studio_thumbnails(self.game, self.db, self.thumbs)
        with zipfile.ZipFile(source) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            old_cache = Path(conn.execute('SELECT thumbnail_cache_path FROM mod_items WHERE id=?', (ids[0],)).fetchone()[0])
            conn.execute("UPDATE mod_items SET thumbnail_cache_path='external.png', thumbnail_status='ready' WHERE id=?", (ids[1],))
        screenshot = self.root / 'preview.png'
        screenshot.write_bytes(png('blue'))
        first = import_zipmod_item_thumbnail(ids[0], str(screenshot), self.db, self.thumbs)
        self.assertTrue(first['ok'], first)
        self.assertEqual(first['item']['id'], ids[0])
        self.assertEqual(first['item']['item_domain'], 'studio')
        self.assertEqual(first['item']['studio_group_id'], self.item.studio_group_id)
        self.assertEqual(Path(first['item']['thumbnail_cache_path']).read_bytes(), png('blue'))
        expected = f'abdata/studio_thumbnails/{thumbnail_keys(self.item, "item.guid")[0]}.png'
        self.assertEqual(first['image_path'], expected)
        self.assertFalse(old_cache.exists())
        with zipfile.ZipFile(source) as archive:
            self.assertNotIn(old_member, archive.namelist())
            for name, data in original.items():
                if name != old_member:
                    self.assertEqual(archive.read(name), data)
            self.assertEqual(archive.read(expected), png('blue'))
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT thumbnail_cache_path FROM mod_items WHERE id=?', (ids[1],)).fetchone()[0], 'external.png')
        # A second screenshot replaces the same ZIP member and gets a fresh browser cache URL.
        screenshot.write_bytes(png('green'))
        second = import_zipmod_item_thumbnail(ids[0], str(screenshot), self.db, self.thumbs)
        self.assertTrue(second['ok'], second)
        self.assertNotEqual(second['item']['thumbnail_url'], first['item']['thumbnail_url'])
        self.assertFalse(Path(first['item']['thumbnail_cache_path']).exists())
        with zipfile.ZipFile(source) as archive:
            self.assertEqual(archive.namelist().count(expected), 1)
        # The package PNG survives rebuilding the manager's database/cache.
        stat = source.stat()
        candidate = ZipmodCandidate(read_manifest(source), source, source.name, stat.st_size, timestamp_to_utc(stat.st_mtime))
        prepared = prepare_mod_items(self.game, candidate, self.root / 'rebuilt-thumbnails')
        self.assertEqual(Path(prepared.items[0].thumbnail_cache_path).read_bytes(), png('green'))
        self.assertEqual(complete_studio_thumbnails(self.game, self.db, self.thumbs)['skipped_count'], 0)

    def test_invalid_screenshot_does_not_change_archive_or_database(self):
        source = self.archive()
        item_id = self.register(source)[0]
        before = source.read_bytes()
        screenshot = self.root / 'bad.png'
        screenshot.write_bytes(b'\x89PNG\r\n\x1a\ninvalid')
        result = import_zipmod_item_thumbnail(item_id, str(screenshot), self.db, self.thumbs)
        self.assertFalse(result['ok'])
        self.assertEqual(source.read_bytes(), before)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute('SELECT thumbnail_status FROM mod_items WHERE id=?', (item_id,)).fetchone()[0], 'not_applicable')

    def test_screenshot_refuses_modified_source(self):
        source = self.archive()
        item_id = self.register(source)[0]
        source.write_bytes(source.read_bytes() + b'changed')
        before = source.read_bytes()
        screenshot = self.root / 'preview.png'
        screenshot.write_bytes(png())
        result = import_zipmod_item_thumbnail(item_id, str(screenshot), self.db, self.thumbs)
        self.assertFalse(result['ok'])
        self.assertIn('刷新数据库', result['error'])
        self.assertEqual(source.read_bytes(), before)

    def test_task_and_single_item_scope(self):
        other = replace(self.item, item_id='3', name='Table')
        source = self.archive(images={f'abdata/thumbs/{thumbnail_keys(i, "item.guid")[1]}.png': png()
                                      for i in [self.item, other]}, items=[self.item, other])
        ids = self.register(source, [self.item, other])
        task = bridge.TaskState(id='studio-test', task_type='complete_studio_thumbnails')
        bridge.run_task(task, dict(game_dir=str(self.game), db_path=str(self.db),
                                   thumbnail_dir=str(self.thumbs), item_ids=ids[:1]))
        self.assertEqual(task.status, 'completed', task.error)
        self.assertEqual(task.data['total_count'], 1)
        self.assertEqual(task.data['completed_count'], 1)
        self.assertEqual(task.progress, 100)
        self.assertIn('complete_studio_thumbnails', bridge.SUPPORTED_TASK_TYPES)


if __name__ == '__main__':
    unittest.main()
