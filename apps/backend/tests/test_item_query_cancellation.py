import sqlite3
import json
import socket
import sys
import threading
import unittest
import urllib.request
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from http.server import ThreadingHTTPServer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from app import server
from star_manager.services.mod_database_core import init_db
from star_manager.services.mod_database_queries import ItemQueryCancelled, list_mod_items


class ItemQueryCancellationTests(unittest.TestCase):
    def test_http_disconnect_reaches_query_and_next_request_succeeds(self):
        started = threading.Event()
        cancelled = threading.Event()
        errors = []

        class TestServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                errors.append(sys.exc_info()[1])

        def query(**kwargs):
            if kwargs["search"] != "slow":
                return {"exists": True, "rows": [], "total": 0}
            started.set()
            for _ in range(500):
                if kwargs["cancel_check"]():
                    cancelled.set()
                    raise ItemQueryCancelled()
                threading.Event().wait(0.01)
            raise AssertionError("Disconnected HTTP query was not cancelled")

        with patch.object(server, "list_mod_items", side_effect=query):
            httpd = TestServer(("127.0.0.1", 0), server.RequestHandler)
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                with socket.create_connection(httpd.server_address, timeout=2) as client:
                    client.sendall(b"GET /mods/items?search=slow HTTP/1.1\r\nHost: localhost\r\n\r\n")
                    self.assertTrue(started.wait(2))
                self.assertTrue(cancelled.wait(2))
                with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_port}/mods/items", timeout=2) as response:
                    self.assertTrue(json.load(response)["ok"])
                self.assertEqual(errors, [])
            finally:
                httpd.shutdown()
                httpd.server_close()
                worker.join(timeout=2)

    def test_cancel_before_open_does_not_touch_database(self):
        with patch("star_manager.services.mod_database_queries.sqlite3.connect") as connect:
            with self.assertRaises(ItemQueryCancelled):
                list_mod_items(cancel_check=lambda: True)
            connect.assert_not_called()

    def test_sql_progress_cancellation_and_normal_followup(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "items.sqlite"
            with closing(sqlite3.connect(db)) as conn:
                conn.row_factory = sqlite3.Row
                init_db(conn)
                conn.execute("INSERT INTO zipmods (guid, file_path, scan_status, last_scanned_at, created_at, updated_at) VALUES ('test', 'test.zipmod', 'ok', '', '', '')")
                conn.executemany("INSERT INTO mod_items (zipmod_id, zipmod_guid, name, item_id, kind, parse_status, created_at, updated_at) VALUES (1, 'test', ?, ?, '205', 'ok', '', '')", [(f'Item {i}', str(i)) for i in range(2000)])
                conn.commit()
            checks = 0

            def cancelled():
                nonlocal checks
                checks += 1
                return checks >= 3

            with self.assertRaises(ItemQueryCancelled):
                list_mod_items(db, include_total=False, cancel_check=cancelled)
            self.assertGreaterEqual(checks, 3)
            normal = list_mod_items(db, limit=10, cancel_check=lambda: False)
            self.assertEqual(normal['total'], 2000)
            self.assertEqual(len(normal['rows']), 10)


if __name__ == "__main__":
    unittest.main()
