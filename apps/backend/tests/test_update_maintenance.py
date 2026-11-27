import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing

from star_manager.services.update_maintenance import UpdateMaintenance
from star_manager.services.runtime_migration import finish_runtime_import


class UpdateMaintenanceTests(unittest.TestCase):
    def test_requests_workers_and_paused_tasks_block_update(self):
        gate = UpdateMaintenance()
        with gate.operation() as allowed:
            self.assertTrue(allowed)
            self.assertFalse(gate.prepare(lambda: [])['ok'])
        self.assertFalse(gate.prepare(lambda: [{'status': 'paused'}])['ok'])
        self.assertTrue(gate.prepare(lambda: [{'status': 'completed'}])['ok'])
        with gate.operation() as allowed:
            self.assertFalse(allowed)
        gate.cancel()
        with gate.operation() as allowed:
            self.assertTrue(allowed)

    def test_failed_operation_releases_gate(self):
        gate = UpdateMaintenance()
        with self.assertRaises(ValueError):
            with gate.operation():
                raise ValueError('failed write')
        self.assertTrue(gate.prepare(lambda: [])['ok'])

    def test_import_rebases_cached_paths_preserving_game_paths_and_achievements(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = str(root / 'legacy')
            (root / 'legacy-runtime.json').write_text(json.dumps({'source': source}), encoding='utf-8')
            with closing(sqlite3.connect(root / 'star_manager.sqlite')) as conn, conn:
                conn.executescript('CREATE TABLE mod_items(thumbnail_cache_path TEXT, zipmod_path TEXT); CREATE TABLE achievement_progress(value INTEGER);')
                conn.execute('INSERT INTO mod_items VALUES (?, ?)', (source + '/thumbnails/a.png', 'D:/HS2/mods/a.zipmod'))
                conn.execute('INSERT INTO achievement_progress VALUES (42)')
            finish_runtime_import(root)
            finish_runtime_import(root)
            with closing(sqlite3.connect(root / 'star_manager.sqlite')) as conn:
                self.assertEqual(conn.execute('SELECT * FROM mod_items').fetchone(), (str(root / 'thumbnails/a.png'), 'D:/HS2/mods/a.zipmod'))
                self.assertEqual(conn.execute('SELECT value FROM achievement_progress').fetchone()[0], 42)
