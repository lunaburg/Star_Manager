import sqlite3
import sys
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from star_manager.services import mod_database, remote_mod_index  # noqa: E402
from star_manager.services.mod_database_core import init_db  # noqa: E402
from star_manager.services.mod_database_queries import list_zipmods  # noqa: E402


class ModVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.remote_path = self.root / "remote.sqlite"
        self.conn = sqlite3.connect(self.root / "local.sqlite")
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)
        init_db(self.conn)

    def remote(self, rows):
        with closing(sqlite3.connect(self.remote_path)) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS remote_zipmods "
                "(guid_norm TEXT, present INTEGER, manifest_status TEXT)"
            )
            conn.execute("DELETE FROM remote_zipmods")
            conn.executemany("INSERT INTO remote_zipmods VALUES (?, ?, ?)", rows)

    def local(self, guid, visibility="", status="ok"):
        with self.conn:
            return self.conn.execute(
                "INSERT INTO zipmods (guid, visibility, file_path, scan_status, "
                "last_scanned_at, created_at, updated_at) VALUES (?, ?, ?, ?, '', '', '')",
                (guid, visibility, guid + ".zipmod", status),
            ).lastrowid

    def visibilities(self):
        return dict(self.conn.execute("SELECT guid, visibility FROM zipmods"))

    def test_matches_normalized_guid_and_ignores_inactive_or_invalid_remote_rows(self):
        self.remote([
            ("public.mod", 1, "ok"), ("public.mod", 1, "ok"),
            ("removed.mod", 0, "ok"), ("broken.mod", 1, "invalid_manifest"),
        ])
        for guid in (" PUBLIC.MOD ", "private.mod", "removed.mod", "broken.mod", "__invalid__:file"):
            self.local(guid)
        self.local("stale.mod", "public", "stale")
        result = remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path)
        self.assertEqual(result, {"status": "ok", "public": 1, "private": 4, "updated": 5})
        self.assertEqual(self.visibilities()[" PUBLIC.MOD "], "public")
        self.assertEqual(self.visibilities()["stale.mod"], "public")
        self.assertEqual(remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path)["updated"], 0)
        rows = list_zipmods(self.root / "local.sqlite")["rows"]
        self.assertEqual({row["guid"]: row["visibility"] for row in rows}, {
            " PUBLIC.MOD ": "public", "private.mod": "private", "removed.mod": "private",
            "broken.mod": "private", "__invalid__:file": "private",
        })

    def test_missing_or_corrupt_catalog_preserves_previous_and_uncompared_values(self):
        self.local("public.mod", "public")
        self.local("private.mod", "private")
        self.local("new.mod")
        expected = self.visibilities()
        result = remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path)
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(self.remote_path.exists())
        self.assertEqual(self.visibilities(), expected)
        self.remote_path.write_bytes(b"corrupt catalog")
        result = remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(self.visibilities(), expected)

    def test_valid_empty_catalog_marks_mods_private(self):
        self.remote([])
        self.local("public.mod", "public")
        result = remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path)
        self.assertEqual(result["private"], 1)
        self.assertEqual(self.visibilities()["public.mod"], "private")

    def test_incompatible_catalog_preserves_previous_values(self):
        self.local("public.mod", "public")
        with closing(sqlite3.connect(self.remote_path)) as conn, conn:
            conn.execute("CREATE TABLE remote_zipmods (guid TEXT)")
        result = remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(self.visibilities(), {"public.mod": "public"})

    def test_single_refresh_only_changes_target(self):
        self.remote([("target.mod", 1, "ok"), ("other.mod", 1, "ok")])
        target = self.local("target.mod")
        self.local("other.mod", "private")
        remote_mod_index.refresh_zipmod_visibility(self.conn, self.remote_path, zipmod_id=target)
        self.assertEqual(self.visibilities(), {"target.mod": "public", "other.mod": "private"})

    def test_migrates_existing_schema_without_losing_rows(self):
        self.local("existing.mod")
        self.conn.execute("ALTER TABLE zipmods DROP COLUMN visibility")
        init_db(self.conn)
        self.assertEqual(self.visibilities(), {"existing.mod": ""})

    def make_zipmod(self, guid):
        target = self.root / "game" / "mods" / (guid + ".zipmod")
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("manifest.xml", f"<manifest><guid>{guid}</guid><author>Author</author></manifest>")
        return target

    def test_full_and_unchanged_incremental_builds_refresh_cloud_changes(self):
        self.remote([("public.mod", 1, "ok")])
        self.make_zipmod("public.mod")
        self.make_zipmod("private.mod")
        db_path = self.root / "build.sqlite"
        with (
            patch.object(remote_mod_index, "DEFAULT_REMOTE_INDEX_PATH", self.remote_path),
            patch.object(mod_database, "begin_thumbnail_profile", return_value=self.root / "profile.jsonl"),
            patch.object(mod_database, "write_thumbnail_profile"),
        ):
            full = mod_database.build_database(self.root / "game", db_path, self.root / "thumbs", mode="full")
            self.assertEqual(full["remote_visibility"]["public"], 1)
            self.remote([("private.mod", 1, "ok")])
            with patch.object(mod_database, "prepare_mod_items_for_build", side_effect=AssertionError("unchanged mods must be reused")):
                incremental = mod_database.build_database(self.root / "game", db_path, self.root / "thumbs")
            self.assertTrue(incremental["database_write_skipped"])
            self.assertEqual(incremental["remote_visibility"]["updated"], 2)
            rows = list_zipmods(db_path)["rows"]
            self.assertEqual({row["guid"]: row["visibility"] for row in rows}, {"public.mod": "private", "private.mod": "public"})
            self.remote_path.unlink()
            unavailable = mod_database.build_database(self.root / "game", db_path, self.root / "thumbs")
            self.assertEqual(unavailable["remote_visibility"]["status"], "unavailable")
            self.assertEqual(list_zipmods(db_path)["rows"], rows)

    def test_single_zipmod_index_sets_visibility(self):
        self.remote([("target.mod", 1, "ok")])
        target = self.make_zipmod("target.mod")
        with patch.object(remote_mod_index, "DEFAULT_REMOTE_INDEX_PATH", self.remote_path):
            result = mod_database.index_single_zipmod(
                self.root / "game", self.root / "local.sqlite", self.root / "thumbs", target
            )
        self.assertEqual(result["remote_visibility"]["public"], 1)
        self.assertEqual(self.visibilities()["target.mod"], "public")


if __name__ == "__main__":
    unittest.main()
