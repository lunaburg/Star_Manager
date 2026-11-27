import importlib.util
import sqlite3
import sys
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

BRIDGE_PATH = BACKEND_ROOT / "app" / "bridge.py"
spec = importlib.util.spec_from_file_location("star_manager_bridge", BRIDGE_PATH)
bridge = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.modules[spec.name] = bridge
spec.loader.exec_module(bridge)

from star_manager.services.mod_database_core import init_db  # noqa: E402
from star_manager.services.mod_database_assets import (  # noqa: E402
    _duplicate_delete_reasons,
    _duplicate_keep_sort_key,
    _version_sort_key,
    delete_primary_and_promote_duplicate,
)
from star_manager.services import trash  # noqa: E402


class DuplicateCleanupPolicyTests(unittest.TestCase):
    def test_task_message_window_is_bounded(self):
        task = bridge.TaskState(id="messages", task_type="import_external_zipmods")
        reporter = bridge.build_reporter(task)
        for index in range(bridge.MAX_TASK_MESSAGES + 25):
            reporter.message(f"message-{index}")

        payload = task.to_dict()
        self.assertEqual(len(payload["messages"]), bridge.MAX_TASK_MESSAGES)
        self.assertEqual(payload["messages_truncated"], 25)
        self.assertEqual(payload["messages"][0], "message-25")

    def test_version_sort_treats_v_prefix_as_equivalent(self):
        self.assertEqual(_version_sort_key("v1.0"), _version_sort_key("1.0"))
        self.assertEqual(_version_sort_key("V 1.0"), _version_sort_key("1.0"))
        self.assertLess(_version_sort_key("v1.0"), _version_sort_key("1.1"))

    def test_allows_cleanup_when_v_prefix_versions_are_equivalent(self):
        version_key = _version_sort_key("1.0")
        duplicate_ids, reason = bridge.choose_safe_duplicate_cleanup_ids(
            {
                "candidates": [
                    {
                        "role": "primary",
                        "exists": True,
                        "version": "v1.0",
                        "recommendation_reasons": ["latest_version", "most_complete"],
                        "missing_item_count_vs_union": 0,
                        "completeness_score": 20,
                    },
                    {
                        "role": "duplicate",
                        "duplicate_id": 44,
                        "version": "1.0",
                        "recommendation_reasons": ["latest_version", "most_complete"],
                        "unique_item_count": 0,
                        "completeness_score": 20,
                    },
                ],
                "summary": {"latest_version": "1.0", "latest_version_key": version_key},
            }
        )

        self.assertEqual(duplicate_ids, [44])
        self.assertEqual(reason, "")

    def test_recommends_newer_more_complete_duplicate_over_primary(self):
        primary = {
            "index": 0,
            "role": "primary",
            "version": "1.0",
            "recommendation_reasons": [],
            "missing_item_count_vs_union": 2,
            "unique_item_count": 0,
            "completeness_score": 130,
            "ok_item_count": 10,
            "unity3d_in_mod_count": 10,
            "file_size": 13,
        }
        duplicate = {
            "index": 1,
            "role": "duplicate",
            "version": "3.0",
            "recommendation_reasons": ["latest_version", "most_complete", "largest_file"],
            "missing_item_count_vs_union": 0,
            "unique_item_count": 2,
            "completeness_score": 156,
            "ok_item_count": 12,
            "unity3d_in_mod_count": 12,
            "file_size": 16,
        }

        keep = max([primary, duplicate], key=_duplicate_keep_sort_key)

        self.assertIs(keep, duplicate)
        self.assertEqual(
            _duplicate_delete_reasons(primary, keep),
            ["missing_items", "no_unique_items", "lower_completeness", "older_version", "smaller_file"],
        )

    def test_promotes_duplicate_after_deleting_primary(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "game"
            mods_dir = game_dir / "mods"
            mods_dir.mkdir(parents=True)
            primary_path = mods_dir / "old.zipmod"
            duplicate_path = mods_dir / "new.zipmod"

            def write_zipmod(path: Path, version: str, item_ids: list[str]) -> None:
                rows = [
                    "300\r\n",
                    "0\r\n",
                    "list.bytes\r\n",
                    "ID,Kind,Possess,Name,EN_US,MainManifest,MainAB,MainData,ThumbAB,ThumbTex\r\n",
                ]
                for item_id in item_ids:
                    rows.append(
                        f"{item_id},0,1,Item {item_id},0,abdata,chara/sample/main.unity3d,main,chara/sample/main.unity3d,thumb\r\n"
                    )
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr(
                        "manifest.xml",
                        (
                            "<manifest>"
                            "<guid>sample.guid</guid>"
                            "<name>Sample</name>"
                            f"<version>{version}</version>"
                            "<author>Tester</author>"
                            "</manifest>"
                        ),
                    )
                    zf.writestr("abdata/list/characustom/sample.csv", "".join(rows))
                    zf.writestr("abdata/chara/sample/main.unity3d", b"bundle")

            write_zipmod(primary_path, "1.0", ["1"])
            write_zipmod(duplicate_path, "2.0", ["1", "2"])

            db_path = root / "star_manager.sqlite"
            now = "2026-01-01T00:00:00+00:00"
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            try:
                init_db(conn)
                with conn:
                    cursor = conn.execute(
                        """
                        INSERT INTO zipmods (
                            guid, name, version, author, file_path, relative_path, file_name,
                            file_size, modified_at, scan_status, last_scanned_at, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ok', ?, ?, ?)
                        """,
                        (
                            "sample.guid",
                            "Sample",
                            "1.0",
                            "Tester",
                            str(primary_path),
                            "old.zipmod",
                            "old.zipmod",
                            primary_path.stat().st_size,
                            now,
                            now,
                            now,
                            now,
                        ),
                    )
                    zipmod_id = int(cursor.lastrowid)
                    dup_cursor = conn.execute(
                        """
                        INSERT INTO duplicate_zipmods (
                            guid, primary_zipmod_id, file_path, relative_path, file_name,
                            version, author, file_size, modified_at, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "sample.guid",
                            zipmod_id,
                            str(duplicate_path),
                            "new.zipmod",
                            "new.zipmod",
                            "2.0",
                            "Tester",
                            duplicate_path.stat().st_size,
                            now,
                            now,
                            now,
                        ),
                    )
                    duplicate_id = int(dup_cursor.lastrowid)
            finally:
                conn.close()

            with patch.object(trash, "TRASH_ROOT", root / "runtime" / "trash"):
                result = delete_primary_and_promote_duplicate(
                    zipmod_id,
                    duplicate_id,
                    db_path=db_path,
                    thumbnail_dir=root / "thumbs",
                )

            self.assertTrue(result["ok"], result)
            self.assertFalse(primary_path.exists())
            self.assertTrue(duplicate_path.exists())
            self.assertEqual(result["item_count"], 2)
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            try:
                row = conn.execute("SELECT * FROM zipmods WHERE guid = 'sample.guid'").fetchone()
                self.assertEqual(row["file_path"], str(duplicate_path.resolve()))
                self.assertEqual(row["version"], "2.0")
                self.assertEqual(row["item_count"], 2)
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM duplicate_zipmods WHERE guid = 'sample.guid'").fetchone()[0],
                    0,
                )
            finally:
                conn.close()

    def test_allows_cleanup_when_unity3d_differs_but_completeness_is_safe(self):
        duplicate_ids, reason = bridge.choose_safe_duplicate_cleanup_ids(
            {
                "candidates": [
                    {
                        "role": "primary",
                        "exists": True,
                        "recommendation_reasons": ["most_complete"],
                        "missing_item_count_vs_union": 0,
                        "completeness_score": 20,
                    },
                    {
                        "role": "duplicate",
                        "duplicate_id": 42,
                        "recommendation_reasons": [],
                        "unique_item_count": 0,
                        "completeness_score": 18,
                        "unity3d_safe_against_primary": False,
                    },
                ]
            }
        )

        self.assertEqual(duplicate_ids, [42])
        self.assertEqual(reason, "")

    def test_blocks_cleanup_when_duplicate_has_better_completeness_score(self):
        duplicate_ids, reason = bridge.choose_safe_duplicate_cleanup_ids(
            {
                "candidates": [
                    {
                        "role": "primary",
                        "exists": True,
                        "recommendation_reasons": ["most_complete"],
                        "missing_item_count_vs_union": 0,
                        "completeness_score": 20,
                    },
                    {
                        "role": "duplicate",
                        "duplicate_id": 43,
                        "recommendation_reasons": [],
                        "unique_item_count": 0,
                        "completeness_score": 21,
                    },
                ]
            }
        )

        self.assertEqual(duplicate_ids, [])
        self.assertEqual(reason, "A duplicate has a better completeness score")

    def test_import_external_zipmods_copies_valid_candidates_under_game_mods(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "game"
            (game_dir / "mods").mkdir(parents=True)
            (game_dir / "abdata").mkdir()
            (game_dir / "UserData" / "chara").mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            source_dir = root / "external"
            source_dir.mkdir()
            external_zipmod = source_dir / "sample.zipmod"
            card_png = source_dir / "card.png"
            clothes_png = source_dir / "clothes.png"
            plain_png = source_dir / "plain.png"
            card_png.write_bytes(b"fake card png")
            clothes_png.write_bytes(b"fake clothes card png")
            plain_png.write_bytes(b"plain png")
            external_unity3d = source_dir / "nested" / "abdata" / "chara" / "sample" / "main.unity3d"
            external_unity3d.parent.mkdir(parents=True)
            external_unity3d.write_bytes(b"external-bundle")

            with zipfile.ZipFile(external_zipmod, "w") as zf:
                zf.writestr(
                    "manifest.xml",
                    (
                        "<manifest>"
                        "<guid>sample.guid</guid>"
                        "<name>Sample</name>"
                        "<version>1.0</version>"
                        "<author>Tester</author>"
                        "</manifest>"
                    ),
                )
                zf.writestr(
                    "abdata/list/characustom/sample.csv",
                    (
                        "210\r\n"
                        "0\r\n"
                        "list.bytes\r\n"
                        "ID,Kind,Possess,Name,EN_US,MainManifest,MainAB,MainData,ThumbAB,ThumbTex\r\n"
                        "1,0,1,Sample,0,abdata,chara/sample/main.unity3d,main,chara/sample/main.unity3d,thumb\r\n"
                    ),
                )

            db_path = root / "star_manager.sqlite"
            thumbnail_dir = root / "thumbs"
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            try:
                init_db(conn)
            finally:
                conn.close()

            task = bridge.TaskState(id="test", task_type="import_external_zipmods")
            reporter = bridge.build_reporter(task)

            def fake_build_database(game, db, thumbs, paths, progress_callback=None):
                target = game / "mods" / "Imported" / "sample.zipmod"
                self.assertTrue(target.is_file())
                if progress_callback is not None:
                    for index in range(250):
                        progress_callback(index / 2, f"progress-{index}")
                return {"primary_zipmods": 1, "mod_items": 0}

            with patch.object(bridge, "index_imported_zipmods", side_effect=fake_build_database) as build_database_mock, patch.object(
                bridge,
                "_external_unity3d_index",
                wraps=bridge._external_unity3d_index,
            ) as external_index_mock, patch.object(
                bridge,
                "extract_png_extra_data",
                side_effect=lambda value: Path(value).name.encode("utf-8"),
            ), patch.object(
                bridge,
                "read_card_marker",
                side_effect=lambda value: {
                    b"card.png": "【AIS_Chara】",
                    b"clothes.png": "【AIS_Clothes】",
                }.get(value),
            ):
                result = bridge._import_external_zipmods(
                    task,
                    {
                        "game_dir": str(game_dir),
                        "source_dir": str(source_dir),
                        "db_path": str(db_path),
                        "thumbnail_dir": str(thumbnail_dir),
                    },
                    reporter,
                )

            self.assertTrue(result["ok"], result)
            self.assertEqual(build_database_mock.call_count, 1)
            self.assertEqual(external_index_mock.call_count, 1)
            self.assertLess(len(task.messages), 30)
            self.assertEqual(result["scanned_count"], 1)
            self.assertEqual(result["png_scanned_count"], 3)
            self.assertEqual(result["copied_count"], 1)
            self.assertEqual(result["unity3d_repaired_count"], 1)
            self.assertEqual(result["card_imported_count"], 1)
            self.assertEqual(result["coordinate_imported_count"], 1)
            self.assertEqual(result["non_card_png_count"], 1)
            self.assertTrue((game_dir / "mods" / "Imported" / "sample.zipmod").is_file())
            with zipfile.ZipFile(game_dir / "mods" / "Imported" / "sample.zipmod") as zf:
                self.assertEqual(zf.read("abdata/chara/sample/main.unity3d"), b"external-bundle")
            self.assertFalse(external_unity3d.exists())
            self.assertTrue(
                (game_dir / "UserData" / "chara" / "female" / "imported" / "card.png").is_file()
            )
            self.assertTrue(
                (game_dir / "UserData" / "coordinate" / "female" / "imoprted" / "clothes.png").is_file()
            )
            self.assertFalse((game_dir / "UserData" / "chara" / "female" / "plain.png").exists())

    def test_import_external_zip_recognizes_standard_layout_and_normalizes_target_suffix(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "game"
            (game_dir / "mods").mkdir(parents=True)
            (game_dir / "abdata").mkdir()
            (game_dir / "UserData" / "chara").mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            source_dir = root / "external"
            source_dir.mkdir()

            valid_zip = source_dir / "downloaded-mod.zip"
            with zipfile.ZipFile(valid_zip, "w") as zf:
                zf.writestr(
                    "manifest.xml",
                    "<manifest><guid>downloaded.guid</guid><name>Downloaded</name>"
                    "<version>1.0</version><author>Tester</author></manifest>",
                )
                zf.writestr("abdata/list/characustom/sample.csv", b"placeholder")

            invalid_zip = source_dir / "ordinary-archive.zip"
            with zipfile.ZipFile(invalid_zip, "w") as zf:
                zf.writestr("readme.txt", b"not a zipmod")

            db_path = root / "star_manager.sqlite"
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            try:
                init_db(conn)
            finally:
                conn.close()

            task = bridge.TaskState(id="test", task_type="import_external_zipmods")
            reporter = bridge.build_reporter(task)

            def fake_build_database(game, db, thumbs, paths, progress_callback=None):
                target = game / "mods" / "Imported" / "downloaded-mod.zipmod"
                self.assertTrue(target.is_file())
                self.assertFalse((game / "mods" / "Imported" / "downloaded-mod.zip").exists())
                return {"primary_zipmods": 1, "mod_items": 0}

            with patch.object(bridge, "index_imported_zipmods", side_effect=fake_build_database):
                result = bridge._import_external_zipmods(
                    task,
                    {
                        "game_dir": str(game_dir),
                        "source_dir": str(source_dir),
                        "db_path": str(db_path),
                    },
                    reporter,
                )

            self.assertTrue(result["ok"], result)
            self.assertEqual(result["scanned_count"], 1)
            self.assertEqual(result["zipmod_scanned_count"], 0)
            self.assertEqual(result["zip_scanned_count"], 2)
            self.assertEqual(result["zip_recognized_count"], 1)
            self.assertEqual(result["zip_renamed_count"], 1)
            self.assertEqual(result["copied_count"], 1)
            self.assertEqual(result["invalid_count"], 1)
            self.assertEqual(result["invalid"][0]["status"], "invalid_zipmod_structure")
            self.assertTrue(valid_zip.exists())


if __name__ == "__main__":
    unittest.main()
