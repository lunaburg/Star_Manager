import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from star_manager.services.mod_database_core import init_db
from star_manager.services.mod_database_queries import list_mod_items, list_zipmods
from bridge import item_filter_payload


class AuthorFilterTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "authors.sqlite3"
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            for index, author in enumerate(["未知作者", "", " \t\n\r", "未填写作者", "Alice", "未知作者"], 1):
                guid = f"mod-{index}"
                conn.execute(
                    """INSERT INTO zipmods
                    (id, guid, author, file_path, scan_status, last_scanned_at, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, '', '', '')""",
                    (index, guid, author, f"{guid}.zipmod", "stale" if index == 6 else "ok"),
                )
                conn.execute(
                    """INSERT INTO mod_items
                    (zipmod_id, zipmod_guid, zipmod_author, item_id, kind,
                     parse_status, created_at, updated_at)
                    VALUES (?, ?, ?, '1', '1', 'error', '', '')""",
                    (index, guid, author),
                )
            conn.commit()

    def assert_matches(self, expected, **filters):
        for query in (list_zipmods, list_mod_items):
            with self.subTest(query=query.__name__, filters=filters):
                result = query(db_path=self.db, **filters)
                self.assertEqual(result["total"], len(expected))
                self.assertEqual({row.get("zipmod_id", row["id"]) for row in result["rows"]}, expected)

    def test_literal_unknown_author_is_separate_from_missing(self):
        self.assert_matches({1}, author="未知作者")
        self.assert_matches({2, 3}, author_missing=True)

    def test_missing_label_can_also_be_a_real_author(self):
        self.assert_matches({4}, author="未填写作者")
        self.assert_matches({1, 2, 3, 4, 5})

    def test_missing_mode_overrides_display_label_and_preserves_pagination(self):
        for query in (list_zipmods, list_mod_items):
            result = query(db_path=self.db, author="未填写作者", author_missing=True, limit=1)
            self.assertEqual(result["total"], 2)
            self.assertEqual(len(result["rows"]), 1)
            self.assertTrue(result["has_more"])
            self.assertTrue(result["filters"]["author_missing"])

    def test_batch_error_item_targets_keep_author_mode(self):
        for value, expected in (("1", {2, 3}), (True, {2, 3}), ("0", {1}), (False, {1})):
            filters = item_filter_payload({"author": "未知作者", "author_missing": value})
            result = list_mod_items(db_path=self.db, **filters)
            self.assertEqual({row["zipmod_id"] for row in result["rows"]}, expected)


if __name__ == "__main__":
    unittest.main()
