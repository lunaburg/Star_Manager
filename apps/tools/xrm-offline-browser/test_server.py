import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from server import OfflineData


class OfflineDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.db_dir = self.home / "XrmData" / "cache" / "mods"
        self.db_dir.mkdir(parents=True)
        self.db_path = self.db_dir / "sample.db"
        connection = sqlite3.connect(self.db_path)
        connection.executescript(
            """
            CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE mods (
              id INTEGER PRIMARY KEY, path TEXT NOT NULL, dir TEXT NOT NULL,
              file_name TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL,
              guid TEXT, name TEXT, version TEXT, author TEXT, website TEXT,
              description TEXT, games TEXT, migrations TEXT,
              enabled INTEGER NOT NULL DEFAULT 1, valid INTEGER NOT NULL DEFAULT 1,
              error TEXT, game_match INTEGER NOT NULL DEFAULT 1,
              guid_rank INTEGER NOT NULL DEFAULT 0, item_count INTEGER NOT NULL DEFAULT 0,
              items_indexed INTEGER NOT NULL DEFAULT 0, cats TEXT,
              thumb_kind INTEGER NOT NULL DEFAULT 0, thumb_ref TEXT, thumb_tex TEXT,
              parsed_at INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE mod_items (
              id INTEGER PRIMARY KEY, mod_id INTEGER NOT NULL, cat_no INTEGER NOT NULL,
              item_id TEXT, name TEXT NOT NULL, kind INTEGER, possess INTEGER,
              main_ab TEXT, main_data TEXT
            );
            INSERT INTO meta VALUES ('game', 'HS2');
            INSERT INTO mods (id,path,dir,file_name,size,mtime,name,author,item_count)
              VALUES (1,'E:/mods/a.zipmod','Imported','a.zipmod',2048,1,'A Mod','Maker',1);
            INSERT INTO mod_items (id,mod_id,cat_no,item_id,name,kind)
              VALUES (1,1,101,'item-a','A Item',1);
            """
        )
        connection.commit()
        connection.close()
        self.data = OfflineData(self.home)
        self.archive_path = self.home / "sample.zipmod"
        with zipfile.ZipFile(self.archive_path, "w") as package:
            package.writestr("preview/tiny.png", b"\x89PNG\r\n\x1a\n")
        connection = sqlite3.connect(self.db_path)
        connection.execute(
            "UPDATE mods SET path = ?, thumb_kind = 1, thumb_ref = ? WHERE id = 1",
            (str(self.archive_path), "preview/tiny.png"),
        )
        connection.commit()
        connection.close()

    def tearDown(self):
        self.temp.cleanup()

    def test_summary_and_database_are_read_only(self):
        summary = self.data.summary()
        self.assertEqual(summary["database"], "sample.db")
        self.assertEqual(summary["counts"]["mods"], 1)
        self.assertEqual(summary["counts"]["items"], 1)
        with closing(self.data.connect(self.db_path)) as connection:
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute("DELETE FROM mods")

    def test_search_returns_mod_and_item_records(self):
        mods = self.data.list_mods({"q": ["Maker"], "page": ["1"], "limit": ["50"]})
        items = self.data.list_items({"q": ["A Item"], "page": ["1"], "limit": ["50"]})
        self.assertEqual([row["file_name"] for row in mods["items"]], ["a.zipmod"])
        self.assertEqual([row["name"] for row in items["items"]], ["A Item"])

    def test_mod_detail_contains_local_items(self):
        detail = self.data.mod_detail(1)
        self.assertEqual(detail["mod"]["author"], "Maker")
        self.assertEqual(detail["items"][0]["name"], "A Item")

    def test_thumbnail_reads_only_the_referenced_zip_member(self):
        image, content_type = self.data.thumbnail(1)
        self.assertEqual(content_type, "image/png")
        self.assertEqual(image, b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()
