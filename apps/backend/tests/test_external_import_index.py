import sqlite3
import sys
import unittest
import zipfile
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import bridge
from star_manager.services import card_database, mod_database, trash
from star_manager.services.mod_database_core import init_db, get_database_metadata, set_database_metadata


def write_mod(path, guid, version="1", resource=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "manifest.xml",
            f"<manifest><guid>{guid}</guid><name>{guid}</name>"
            f"<version>{version}</version><author>Tester</author></manifest>",
        )
        archive.writestr(
            "abdata/list/test.csv",
            "0\n0\nTest\nID,Kind,Name,MainAB,MainData\n"
            f"1,240,Test,{resource or '0'},0\n",
        )


class ExternalImportIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "game"
        (self.game / "mods").mkdir(parents=True)
        (self.game / "abdata").mkdir()
        (self.game / "UserData" / "chara").mkdir(parents=True)
        (self.game / "HoneySelect2.exe").write_bytes(b"")
        self.db = self.root / "index.sqlite"
        self.thumbs = self.root / "thumbs"
        self.conn = sqlite3.connect(self.db)
        self.conn.row_factory = sqlite3.Row
        init_db(self.conn)
        self.addCleanup(self.conn.close)

    def index(self, paths, **kwargs):
        with ExitStack() as stack:
            for name in ("build_candidates_from_file_stats", "build_builtin_items_index", "remove_unseen_zipmods"):
                stack.enter_context(patch.object(mod_database, name, side_effect=AssertionError("Full scan/prune")))
            return mod_database.index_imported_zipmods(
                self.game, self.db, self.thumbs, paths, **kwargs
            )

    def test_import_preserves_unrelated_records_and_old_content_version(self):
        unrelated = self.game / "mods" / "unrelated.zipmod"
        target = self.game / "mods" / "Imported" / "new.zipmod"
        write_mod(unrelated, "unrelated")
        self.index([unrelated])
        with self.conn:
            set_database_metadata(self.conn, "database_version", "old")
        before = dict(self.conn.execute("SELECT * FROM zipmods WHERE guid = 'unrelated'").fetchone())
        unrelated.unlink()  # An import must not prune an unrelated missing file.
        write_mod(target, "new")
        result = self.index([target])
        self.assertEqual(result["scanned_zipmods"], 1)
        self.assertEqual(result["prepared_zipmods"], 1)
        self.assertEqual(get_database_metadata(self.conn, "database_version"), "old")
        self.assertEqual(dict(self.conn.execute("SELECT * FROM zipmods WHERE guid = 'unrelated'").fetchone()), before)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM unity3d_provider_archives").fetchone()[0], 2)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM mod_items WHERE zipmod_guid = 'new'").fetchone()[0], 1)

    def test_duplicate_registration_keeps_primary_and_skips_its_item_preparation(self):
        primary = self.game / "mods" / "original.zipmod"
        duplicate = self.game / "mods" / "Imported" / "new.zipmod"
        write_mod(primary, "same")
        self.index([primary])
        item_id = self.conn.execute("SELECT id FROM mod_items").fetchone()[0]
        write_mod(duplicate, "same", version="2")
        result = self.index([duplicate])
        self.assertEqual(result["prepared_zipmods"], 0)
        self.assertEqual(result["affected_mod_guids"], [])
        self.assertEqual(self.conn.execute("SELECT file_path FROM zipmods").fetchone()[0], str(primary))
        self.assertEqual(self.conn.execute("SELECT file_path FROM duplicate_zipmods").fetchone()[0], str(duplicate))
        self.assertEqual(self.conn.execute("SELECT id FROM mod_items").fetchone()[0], item_id)
        duplicate.unlink()
        result = self.index([duplicate], affected_mod_guids=["same"])
        self.assertEqual(result["prepared_zipmods"], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM duplicate_zipmods").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT zipmod_path FROM unity3d_provider_archives").fetchone()[0], str(primary))

    def test_new_resource_provider_refreshes_existing_consumer(self):
        consumer = self.game / "mods" / "consumer.zipmod"
        provider = self.game / "mods" / "Imported" / "provider.zipmod"
        write_mod(consumer, "consumer", resource="shared/example.unity3d")
        self.index([consumer])
        write_mod(provider, "provider")
        with zipfile.ZipFile(provider, "a") as archive:
            archive.writestr("abdata/shared/example.unity3d", b"test bundle")
        result = self.index([provider])
        self.assertIn("consumer", result["affected_mod_guids"])
        self.assertEqual(result["prepared_zipmods"], 2)

    def test_auxiliary_libraries_share_duplicates_and_can_be_removed_individually(self):
        main = self.game / "mods" / "main.zipmod"
        auxiliary = self.root / "附属 #mods%"
        duplicate = auxiliary / "nested" / "duplicate.ZIPMOD"
        external = auxiliary / "nested" / "external.zipmod"
        second_auxiliary = self.root / "second"
        second_duplicate = second_auxiliary / "second_duplicate.zipmod"
        auxiliary_dirs = (auxiliary, second_auxiliary)
        write_mod(main, "same")
        mod_database.build_database(self.game, self.db, self.thumbs)
        write_mod(duplicate, "same")
        write_mod(external, "external", resource="shared/resource.unity3d")
        write_mod(second_duplicate, "same")
        (self.game / "abdata" / "shared").mkdir()
        resource = self.game / "abdata" / "shared" / "resource.unity3d"
        resource.write_bytes(b"base game resource")

        changes = mod_database.assess_database_changes(self.game, self.db, auxiliary_mod_dirs=auxiliary_dirs)
        self.assertEqual(changes["changes"]["zipmods"]["added"], 3)
        stats = mod_database.build_database(self.game, self.db, self.thumbs, auxiliary_mod_dirs=auxiliary_dirs)
        self.assertEqual((stats["zipmod_files"], stats["primary_zipmods"], stats["duplicate_zipmods"]), (4, 2, 2))
        self.assertEqual(
            {row[0] for row in self.conn.execute("SELECT file_path FROM duplicate_zipmods")},
            {str(duplicate), str(second_duplicate)},
        )
        item_id = self.conn.execute("SELECT id FROM mod_items WHERE zipmod_guid = 'external'").fetchone()[0]
        located = mod_database.prepare_item_unity3d_file(item_id, self.db)
        self.assertEqual(located["unity3d_path"], str(resource))
        self.assertFalse(mod_database.assess_database_changes(
            self.game, self.db, auxiliary_mod_dirs=auxiliary_dirs,
        )["needs_rebuild"])
        self.assertEqual(mod_database.find_zipmod_paths_by_guid(
            ["external"], main.parent, self.db, auxiliary_mod_dirs=auxiliary_dirs,
        ), ({str(external)}, set()))

        remaining = (second_auxiliary,)
        removed = mod_database.assess_database_changes(
            self.game, self.db, auxiliary_mod_dirs=remaining,
        )["changes"]["zipmods"]
        self.assertEqual(removed["removed"], 2)
        stats = mod_database.build_database(self.game, self.db, self.thumbs, auxiliary_mod_dirs=remaining)
        self.assertIn("external", stats["affected_mod_guids"])
        self.assertEqual((stats["primary_zipmods"], stats["duplicate_zipmods"]), (1, 1))
        self.assertEqual(self.conn.execute("SELECT file_path FROM duplicate_zipmods").fetchone()[0], str(second_duplicate))
        self.assertTrue(duplicate.is_file())
        self.assertTrue(external.is_file())

    def test_overlapping_directories_keep_game_relative_paths_without_double_counting(self):
        nested = self.game / "mods" / "subfolder"
        write_mod(nested / "nested.zipmod", "nested")
        stats = mod_database.build_database(
            self.game, self.db, self.thumbs, auxiliary_mod_dirs=(nested, nested.parent, nested),
        )
        self.assertEqual(stats["zipmod_files"], 1)
        self.assertEqual(self.conn.execute("SELECT relative_path FROM zipmods").fetchone()[0], "subfolder/nested.zipmod")

    def test_missing_auxiliary_directory_preserves_existing_index(self):
        auxiliary = self.root / "auxiliary"
        external = auxiliary / "external.zipmod"
        write_mod(external, "external")
        available = self.root / "still_available"
        available.mkdir()
        directories = (available, auxiliary)
        mod_database.build_database(self.game, self.db, self.thumbs, auxiliary_mod_dirs=directories)
        auxiliary.rename(self.root / "disconnected")
        with self.assertRaises(ValueError):
            mod_database.build_database(self.game, self.db, self.thumbs, auxiliary_mod_dirs=directories)
        with self.assertRaises(ValueError):
            mod_database.assess_database_changes(self.game, self.db, auxiliary_mod_dirs=directories)
        self.assertEqual(self.conn.execute("SELECT file_path FROM zipmods").fetchone()[0], str(external))

    def test_import_task_promotes_better_copy_without_rebuilding_library(self):
        primary = self.game / "mods" / "original.zipmod"
        write_mod(primary, "same")
        self.index([primary])
        source = self.root / "external"
        write_mod(source / "new.zipmod", "same", version="2")
        task = bridge.TaskState(id="test", task_type="import_external_zipmods")
        progress = []
        reporter = bridge.build_reporter(task)
        original_progress = reporter.progress

        def record_progress(current, total):
            progress.append(current / total * 100)
            original_progress(current, total)

        with patch.object(bridge, "build_database", side_effect=AssertionError("Global rebuild")), patch.object(
            card_database, "iter_card_pngs", side_effect=AssertionError("Card library scan")
        ), patch.object(trash, "TRASH_ROOT", self.root / "trash"), patch.object(
            reporter, "progress", side_effect=record_progress
        ), patch.object(bridge, "build_card_database", wraps=card_database.build_card_database) as cards_mock:
            result = bridge._import_external_zipmods(task, {
                "game_dir": str(self.game), "source_dir": str(source),
                "db_path": str(self.db), "thumbnail_dir": str(self.thumbs),
                "preview_dir": str(self.root / "previews"),
            }, reporter)
        self.assertEqual(result["promoted_count"], 1, result)
        self.assertEqual(cards_mock.call_args.kwargs["affected_mod_guids"], ["same"])
        self.assertEqual(result["failure_count"], 0)
        self.assertEqual(result["final_database_stats"]["mode"], "targeted")
        self.assertEqual(self.conn.execute("SELECT version FROM zipmods").fetchone()[0], "2")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM unity3d_provider_archives").fetchone()[0], 1)
        self.assertEqual(progress, sorted(progress))
        self.assertTrue((source / "new.zipmod").is_file())

    def test_targeted_cards_relink_matching_dependencies_and_leave_other_cards_alone(self):
        card_root = self.game / "UserData" / "chara"
        affected = card_root / "affected.png"
        unrelated = card_root / "unrelated.png"
        imported = card_root / "imported.png"
        for path in (affected, unrelated, imported):
            path.write_bytes(b"card")
        with self.conn:
            for path, guid in ((affected, "new"), (unrelated, "other")):
                stat = path.stat()
                cursor = self.conn.execute(
                    "INSERT INTO character_cards (file_path, modified_at, metadata_file_size, "
                    "metadata_modified_ns, parse_status, last_scanned_at) VALUES (?, ?, ?, ?, 'ok', '')",
                    (str(path), mod_database.timestamp_to_utc(stat.st_mtime), stat.st_size, stat.st_mtime_ns),
                )
                self.conn.execute(
                    "INSERT INTO character_card_dependencies (card_id, mod_id, category_no, slot, resolve_status) "
                    "VALUES (?, ?, '240', '1', 'missing_zipmod')", (cursor.lastrowid, guid),
                )
        target = self.game / "mods" / "Imported" / "new.zipmod"
        write_mod(target, "new")
        self.index([target])
        before = dict(self.conn.execute("SELECT * FROM character_cards WHERE file_path = ?", (str(unrelated),)).fetchone())
        with patch.object(card_database, "iter_card_pngs", side_effect=AssertionError("Full card scan")):
            stats = card_database.build_card_database(
                self.game, self.db, self.root / "previews", affected_mod_guids=["new"],
                target_card_paths=[imported],
            )
        self.assertEqual(stats["card_files"], 2)
        self.assertEqual(stats["relinked_cards"], 1)
        self.assertEqual(stats["stale_cards"], 0)
        self.assertEqual(dict(self.conn.execute("SELECT * FROM character_cards WHERE file_path = ?", (str(unrelated),)).fetchone()), before)
        self.assertEqual(self.conn.execute("SELECT resolve_status FROM character_card_dependencies WHERE mod_id = 'new'").fetchone()[0], "resolved")
        self.assertEqual(get_database_metadata(self.conn, "character_card_tags_cache_root"), "")


if __name__ == "__main__":
    unittest.main()
