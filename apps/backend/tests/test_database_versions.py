import sqlite3
import sys
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import bridge
from star_manager.services import mod_database
from star_manager.services.mod_database_core import (
    DATABASE_BUILDER_VERSION,
    database_version_status,
    init_db,
    set_database_metadata,
)
from star_manager.services.mod_database_queries import database_status


class DatabaseVersionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.game = self.root / "game"
        self.archive = self.game / "mods" / "sample.zipmod"
        self.archive.parent.mkdir(parents=True)
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("manifest.xml", "<manifest><guid>sample</guid><author>A</author></manifest>")
        self.db = self.root / "index.sqlite"
        for name, options in (
            ("begin_thumbnail_profile", {"return_value": self.root / "profile.jsonl"}),
            ("write_thumbnail_profile", {}),
            ("refresh_zipmod_visibility", {"return_value": {"status": "unavailable"}}),
        ):
            patcher = patch.object(mod_database, name, **options)
            patcher.start()
            self.addCleanup(patcher.stop)

    def build(self, **options):
        return mod_database.build_database(self.game, self.db, self.root / "thumbs", **options)

    def version(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            return database_version_status(conn)

    def set_version(self, version):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            set_database_metadata(conn, "database_version", version)

    def test_missing_database_reports_versions_without_creating_a_file(self):
        result = database_status(self.db)
        self.assertFalse(result["exists"])
        self.assertEqual(result["database_version"], "")
        self.assertEqual(result["builder_version"], DATABASE_BUILDER_VERSION)
        self.assertTrue(result["requires_full_rebuild"])
        self.assertFalse(self.db.exists())

    def test_initializing_legacy_schema_does_not_certify_old_contents(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            init_db(conn)
            self.assertEqual(database_version_status(conn)["database_version"], "")
        result = database_status(self.db)
        self.assertTrue(result["requires_full_rebuild"])

    def test_mismatch_short_circuits_file_change_scans(self):
        self.set_version("old")
        with (
            patch.object(mod_database, "assess_zipmod_file_changes") as zipmods,
            patch.object(mod_database, "assess_card_file_changes") as cards,
        ):
            result = mod_database.assess_database_changes(self.game, self.db)
        self.assertTrue(result["needs_rebuild"])
        self.assertEqual(result["recommended_action"], "manual_full_rebuild")
        self.assertEqual(result["required_build_mode"], "full")
        self.assertEqual(result["reason"], "database_version_mismatch")
        zipmods.assert_not_called()
        cards.assert_not_called()

    def test_first_build_is_full_and_matching_version_keeps_incremental_reuse(self):
        first = self.build()
        self.assertEqual(first["mode"], "full")
        self.assertEqual(first["database_version"], DATABASE_BUILDER_VERSION)
        self.assertFalse(database_status(self.db)["requires_full_rebuild"])
        with (
            patch.object(mod_database, "read_manifest") as manifests,
            patch.object(mod_database, "prepare_mod_items_for_build") as prepare,
        ):
            second = self.build()
        self.assertEqual(second["mode"], "incremental")
        self.assertTrue(second["database_write_skipped"])
        manifests.assert_not_called()
        prepare.assert_not_called()
        self.assertFalse(mod_database.assess_database_changes(self.game, self.db)["needs_rebuild"])

    def test_any_version_mismatch_reparses_unchanged_archives_and_original_resources(self):
        self.build()
        for version in ("", "0", "999", "invalid"):
            with self.subTest(version=version):
                self.set_version(version)
                with (
                    patch.object(mod_database, "read_manifest", wraps=mod_database.read_manifest) as manifests,
                    patch.object(mod_database, "prepare_mod_items_for_build", wraps=mod_database.prepare_mod_items_for_build) as prepare,
                    patch.object(mod_database, "build_builtin_items_index", wraps=mod_database.build_builtin_items_index) as builtin,
                ):
                    result = self.build(mode="incremental")
                self.assertEqual(result["mode"], "full")
                self.assertEqual(result["previous_database_version"], version)
                self.assertEqual(result["reused_zipmods"], 0)
                self.assertEqual(result["rebuild_reason"], "database_version_mismatch")
                manifests.assert_called_once_with(self.archive.resolve())
                prepare.assert_called_once()
                self.assertEqual(builtin.call_args.kwargs["mode"], "full")
                self.assertEqual(self.version()["database_version"], DATABASE_BUILDER_VERSION)

    def test_failed_explicit_full_build_requires_full_retry_even_if_version_was_current(self):
        self.build()
        with patch.object(mod_database, "build_builtin_items_index", side_effect=RuntimeError("failed")):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                self.build(mode="full")
        self.assertTrue(self.version()["requires_full_rebuild"])
        self.assertEqual(self.build(mode="incremental")["mode"], "full")

    def test_single_zipmod_index_cannot_upgrade_the_database_version(self):
        self.set_version("old")
        mod_database.index_single_zipmod(self.game, self.db, self.root / "thumbs", self.archive)
        self.assertEqual(self.version()["database_version"], "old")
        self.assertTrue(self.version()["requires_full_rebuild"])

    def run_build_task(self, card_effect):
        task = bridge.TaskState(id="version-test", task_type="build_mod_database")
        with (
            patch.object(bridge, "is_hs2_game_dir", return_value=True),
            patch.object(bridge, "build_card_database", side_effect=card_effect),
        ):
            bridge.run_task(task, {
                "game_dir": str(self.game),
                "db_path": str(self.db),
                "thumbnail_dir": str(self.root / "thumbs"),
                "preview_dir": str(self.root / "previews"),
                "mode": "incremental",
                "card_changes": {"changed_total": 0},
            })
        return task

    def test_task_forces_full_card_rebuild_and_only_stamps_version_after_cards_finish(self):
        self.set_version("old")

        def build_cards(*args, **options):
            self.assertEqual(options["mode"], "full")
            self.assertIsNone(options["known_card_changes"])
            self.assertTrue(self.version()["requires_full_rebuild"])
            return {"timings": {}}

        task = self.run_build_task(build_cards)
        self.assertEqual(task.status, "completed", task.error)
        self.assertEqual(task.data["mode"], "full")
        self.assertEqual(task.data["stats"]["database_version"], DATABASE_BUILDER_VERSION)
        self.assertFalse(self.version()["requires_full_rebuild"])

    def test_failed_card_phase_leaves_full_rebuild_required(self):
        self.set_version("old")
        task = self.run_build_task(RuntimeError("card build failed"))
        self.assertEqual(task.status, "failed")
        self.assertTrue(self.version()["requires_full_rebuild"])
        self.assertTrue(mod_database.assess_database_changes(self.game, self.db)["needs_rebuild"])


if __name__ == "__main__":
    unittest.main()
