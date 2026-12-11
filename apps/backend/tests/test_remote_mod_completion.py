import hashlib
import io
import sqlite3
import sys
import threading
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from star_manager.services import remote_mod_completion as completion  # noqa: E402
from star_manager.services import github_mod_catalog as github  # noqa: E402


class _FakeResponse:
    def __init__(self, payload: bytes):
        self._stream = io.BytesIO(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def read(self, size=-1):
        return self._stream.read(size)

    def close(self):
        self._stream.close()


def _remote_db(path: Path, rows: list[tuple]) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            """
            CREATE TABLE remote_zipmods (
                id INTEGER PRIMARY KEY,
                source_url TEXT NOT NULL,
                download_url TEXT NOT NULL,
                relative_path TEXT NOT NULL DEFAULT '',
                file_name TEXT NOT NULL DEFAULT '',
                guid TEXT NOT NULL DEFAULT '',
                guid_norm TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                version TEXT NOT NULL DEFAULT '',
                author TEXT NOT NULL DEFAULT '',
                file_size INTEGER,
                manifest_status TEXT NOT NULL DEFAULT '',
                present INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        connection.executemany(
            """
            INSERT INTO remote_zipmods (
                id, source_url, download_url, relative_path, file_name,
                guid, guid_norm, name, version, author, file_size,
                manifest_status, present
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        connection.commit()
    finally:
        connection.close()


class RemoteModCompletionTests(unittest.TestCase):
    def test_clothes_card_missing_mods_distinguish_available_unavailable_and_local_item_missing(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            coordinate_root = game_dir / "UserData" / "coordinate"
            coordinate_root.mkdir(parents=True)
            card_path = coordinate_root / "sample.png"
            card_path.write_bytes(b"clothes")
            remote_db = root / "remote.sqlite"
            source = "https://sideload.betterrepack.com/download/AISHS2/"
            _remote_db(remote_db, [
                (
                    21,
                    source,
                    source + "available.zipmod",
                    "Author/available.zipmod",
                    "available.zipmod",
                    "available.mod",
                    "available.mod",
                    "Available Mod",
                    "1",
                    "Author",
                    128,
                    "ok",
                    1,
                ),
                (
                    22,
                    source,
                    source + "local.zipmod",
                    "Author/local.zipmod",
                    "local.zipmod",
                    "local.mod",
                    "local.mod",
                    "Local Mod",
                    "1",
                    "Author",
                    128,
                    "ok",
                    1,
                ),
            ])
            parsed = {
                "name": "Sample Clothes",
                "dependencies": [
                    {"ModID": "available.mod", "DependencyType": "clothes"},
                    {"ModID": "unavailable.mod", "DependencyType": "clothes"},
                    {"ModID": "local.mod", "DependencyType": "clothes"},
                ],
            }
            resolved = [
                {
                    "mod_id": "available.mod",
                    "dependency_type": "clothes",
                    "matched": False,
                    "zipmod": None,
                    "category_no": "",
                    "slot": "",
                    "local_slot": "",
                    "property": "Coordinate.Top",
                    "name": "available.mod",
                },
                {
                    "mod_id": "unavailable.mod",
                    "dependency_type": "clothes",
                    "matched": False,
                    "zipmod": None,
                    "category_no": "",
                    "slot": "",
                    "local_slot": "",
                    "property": "Coordinate.Bottom",
                    "name": "unavailable.mod",
                },
                {
                    "mod_id": "local.mod",
                    "dependency_type": "clothes",
                    "matched": False,
                    "zipmod": {"guid": "local.mod", "name": "Local Mod"},
                    "category_no": "",
                    "slot": "",
                    "local_slot": "",
                    "property": "Coordinate.Accessory",
                    "name": "local.mod",
                },
            ]

            with (
                patch.object(completion, "is_hs2_game_dir", return_value=True),
                patch.object(completion, "validate_coordinate_root", return_value=(True, coordinate_root, "")),
                patch.object(completion, "resolve_coordinate_file", return_value=card_path),
                patch.object(completion, "inspect_clothes_card_file", return_value=parsed) as inspect,
                patch.object(completion, "resolve_dependency_records", return_value=resolved),
            ):
                result = completion.inspect_clothes_missing_mods(
                    str(game_dir), "sample.png", index_path=remote_db,
                )

            self.assertTrue(result["ok"])
            self.assertEqual(result["resource_type"], "clothes_card")
            inspect.assert_called_once_with(card_path)
            groups = {group["guid_norm"]: group for group in result["groups"]}
            self.assertEqual(groups["available.mod"]["status"], "available")
            self.assertTrue(groups["available.mod"]["can_download"])
            self.assertEqual(groups["unavailable.mod"]["status"], "unavailable")
            self.assertFalse(groups["unavailable.mod"]["can_download"])
            self.assertEqual(groups["local.mod"]["status"], "local_item_missing")
            self.assertFalse(groups["local.mod"]["can_download"])
            self.assertEqual(groups["local.mod"]["candidate_count"], 1)
            self.assertEqual(result["available_count"], 1)
            self.assertEqual(result["unavailable_count"], 2)
            self.assertEqual(result["local_item_missing_count"], 1)

    def test_scene_card_missing_mods_uses_scene_dependencies_and_remote_index(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            scene_root = game_dir / "UserData" / "studio" / "scene"
            scene_root.mkdir(parents=True)
            scene_path = scene_root / "sample.png"
            scene_path.write_bytes(b"scene")
            remote_db = root / "remote.sqlite"
            source = "https://sideload.betterrepack.com/download/AISHS2/"
            _remote_db(remote_db, [(
                12,
                source,
                source + "scene-pack.zipmod",
                "Author/scene-pack.zipmod",
                "scene-pack.zipmod",
                "scene.pack",
                "scene.pack",
                "Scene Pack",
                "2",
                "Author",
                128,
                "ok",
                1,
            )])
            parsed = {
                "is_scene_card": True,
                "dependencies": [
                    {"ModID": "scene.pack", "DependencyType": "scene"},
                    {"ModID": "scene.pack", "DependencyType": "scene_item", "Slot": 4},
                    {"ModID": "not.indexed", "DependencyType": "scene_pattern", "Slot": 8},
                ],
            }
            resolved = [
                {
                    "mod_id": "scene.pack",
                    "dependency_type": "scene",
                    "matched": False,
                    "zipmod": None,
                    "category_no": "",
                    "slot": "",
                    "local_slot": "",
                    "property": "StudioScene.Map",
                    "name": "scene.pack",
                },
                {
                    "mod_id": "scene.pack",
                    "dependency_type": "scene_item",
                    "matched": False,
                    "zipmod": {"guid": "scene.pack"},
                    "category_no": "501",
                    "slot": "4",
                    "local_slot": "",
                    "property": "StudioScene.Item",
                    "name": "scene.pack",
                },
                {
                    "mod_id": "not.indexed",
                    "dependency_type": "scene_pattern",
                    "matched": False,
                    "zipmod": None,
                    "category_no": "",
                    "slot": "8",
                    "local_slot": "",
                    "property": "StudioScene.Pattern",
                    "name": "not.indexed",
                },
            ]

            with (
                patch.object(completion, "is_hs2_game_dir", return_value=True),
                patch.object(completion, "validate_scene_root", return_value=(True, scene_root, "")),
                patch.object(completion, "resolve_scene_file", return_value=scene_path),
                patch.object(completion, "inspect_scene_card_file", return_value=parsed),
                patch.object(completion, "resolve_dependency_records", return_value=resolved),
            ):
                result = completion.inspect_scene_missing_mods(
                    str(game_dir), "sample.png", index_path=remote_db,
                )

            self.assertTrue(result["ok"])
            self.assertEqual(result["resource_type"], "scene_card")
            self.assertEqual(result["available_count"], 0)
            self.assertEqual(result["unavailable_count"], 2)
            self.assertEqual(result["local_item_missing_count"], 1)
            local_missing = next(group for group in result["groups"] if group["guid_norm"] == "scene.pack")
            self.assertEqual(local_missing["status"], "local_item_missing")
            self.assertFalse(local_missing["can_download"])
            self.assertEqual(local_missing["usage_count"], 2)
            self.assertEqual(local_missing["candidate_count"], 1)

    def test_batch_downloads_run_concurrently_before_single_file_indexing(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            (game_dir / "mods").mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            remote_db = root / "remote.sqlite"
            source = "https://sideload.betterrepack.com/download/AISHS2/"
            rows = [
                (
                    index,
                    source,
                    f"{source}{index}.zipmod",
                    f"{index}.zipmod",
                    f"{index}.zipmod",
                    f"sample.guid.{index}",
                    f"sample.guid.{index}",
                    f"Sample {index}",
                    "1",
                    "Author",
                    10,
                    "ok",
                    1,
                )
                for index in range(1, 4)
            ]
            _remote_db(remote_db, rows)
            thread_ids = set()
            barrier = threading.Barrier(3)
            progress_events = []

            def fake_download(candidate, game_root, progress_callback, *_args):
                thread_ids.add(threading.get_ident())
                barrier.wait(timeout=5)
                progress_callback(int(candidate["remote_id"]), 10)
                barrier.wait(timeout=5)
                target = Path(game_root) / "mods" / "Remote" / candidate["file_name"]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"zipmod")
                return {
                    **candidate,
                    "status": "downloaded",
                    "target_path": str(target),
                    "downloaded_size": 6,
                }

            def fake_index(game_root, db_path, thumbnail_dir, target, callback):
                callback(30, "indexing")
                return {"guid": "indexed"}

            with (
                patch.object(completion, "DEFAULT_REMOTE_INDEX_PATH", remote_db),
                patch.object(completion, "_download_candidate", side_effect=fake_download),
                patch.object(completion, "index_single_zipmod", side_effect=fake_index) as index,
            ):
                result = completion.download_card_missing_mods(
                    str(game_dir), [1, 2, 3],
                    progress_callback=lambda _value, _message, details: progress_events.append(details),
                    db_path=root / "local.sqlite", thumbnail_dir=root / "thumbnails",
                )

            self.assertTrue(result["ok"])
            self.assertEqual(result["completed_count"], 3)
            self.assertEqual(index.call_count, 3)
            self.assertEqual(len(thread_ids), 3)
            phases = [event["phase"] for event in progress_events]
            self.assertIn("download", phases)
            self.assertIn("install", phases)
            self.assertLess(max(i for i, phase in enumerate(phases) if phase == "download"), min(i for i, phase in enumerate(phases) if phase == "install"))
            self.assertTrue(all("download_speed_bps" in event for event in progress_events))
            # At the barrier all three transfers have different byte counts.
            mixed = next(event["file_progress"] for event in progress_events
                         if [event["file_progress"][f"sample.guid.{i}"]["downloaded_bytes"] for i in range(1, 4)] == [1, 2, 3])
            self.assertEqual([mixed[f"sample.guid.{i}"]["download_progress"] for i in range(1, 4)], [10, 20, 30])
            # Previous events are immutable snapshots, not references to live state.
            self.assertEqual(mixed["sample.guid.1"]["phase"], "download")
            indexing = next(event["file_progress"] for event in progress_events
                            if event["file_progress"]["sample.guid.1"]["install_progress"] == 30)
            self.assertEqual(indexing["sample.guid.1"]["phase"], "install")
            self.assertEqual(indexing["sample.guid.2"]["phase"], "downloaded")
            self.assertEqual(indexing["sample.guid.2"]["install_progress"], 0)
            self.assertTrue(all(item["phase"] == "completed" for item in progress_events[-1]["file_progress"].values()))

    def test_independent_tasks_share_download_slots_and_serialize_indexing(self):
        slots = completion.MAX_PARALLEL_DOWNLOADS
        request_count = slots + 2
        state_lock = threading.Lock()
        first_wave_ready = threading.Event()
        release_downloads = threading.Event()
        all_waiting_for_index = threading.Event()
        downloads = 0
        indexes = 0
        waiting_for_index = 0
        peak_downloads = 0
        peak_indexes = 0

        def fake_download(candidate, _game_dir, progress, *_args):
            nonlocal downloads, peak_downloads
            with state_lock:
                downloads += 1
                peak_downloads = max(downloads, peak_downloads)
                if downloads == slots:
                    first_wave_ready.set()
            try:
                self.assertTrue(release_downloads.wait(timeout=5))
                progress(10, 10)
                return {**candidate, "target_path": candidate["file_name"], "downloaded_size": 10}
            finally:
                with state_lock:
                    downloads -= 1

        def fake_index(_game_dir, _db, _thumbnail_dir, target, _progress):
            nonlocal indexes, peak_indexes
            with state_lock:
                indexes += 1
                peak_indexes = max(indexes, peak_indexes)
            try:
                self.assertTrue(all_waiting_for_index.wait(timeout=5))
                return {"guid": target.stem}
            finally:
                with state_lock:
                    indexes -= 1

        def progress(_value, _message, details):
            nonlocal waiting_for_index
            if details["phase"] == "install" and not details["current_file"]:
                with state_lock:
                    waiting_for_index += 1
                    if waiting_for_index == request_count:
                        all_waiting_for_index.set()

        def run_task(number):
            guid = f"remote.mod.{number}"
            entry = {"remote_id": 1, "guid": guid, "guid_norm": guid, "version": "1", "file_name": f"{guid}.zipmod", "file_size": 10}
            return completion._download_and_index_mods(Path("."), [entry], progress, None, Path("unused.sqlite"), Path("."))

        with (
            patch.object(completion, "_download_candidate", side_effect=fake_download),
            patch.object(completion, "index_single_zipmod", side_effect=fake_index),
            ThreadPoolExecutor(max_workers=request_count) as executor,
        ):
            futures = [executor.submit(run_task, number) for number in range(request_count)]
            try:
                self.assertTrue(first_wave_ready.wait(timeout=5))
            finally:
                release_downloads.set()
            self.assertTrue(all(future.result(timeout=8)["ok"] for future in futures))

        self.assertEqual(peak_downloads, slots)
        self.assertEqual(peak_indexes, 1)

    def test_safe_relative_path_discards_traversal_and_invalid_windows_names(self):
        path = completion._safe_relative_path(
            r"../Author/CON:bad/../../mod?.zipmod",
            "mod?.zipmod",
        )

        self.assertEqual(path.parts, ("Author", "CON_bad", "mod_.zipmod"))
        self.assertNotIn("..", path.parts)

    def test_failed_files_keep_their_actual_progress_without_completing_other_rows(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            (game_dir / "mods").mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            remote_db = root / "remote.sqlite"
            source = "https://sideload.betterrepack.com/download/AISHS2/"
            _remote_db(remote_db, [
                (i, source, f"{source}{i}.zipmod", f"{i}.zipmod", f"{i}.zipmod",
                 f"sample.{i}", f"sample.{i}", f"Sample {i}", "1", "Author", 10, "ok", 1)
                for i in range(1, 4)
            ])
            events = []

            def fake_download(candidate, game_root, progress_callback, *args):
                progress_callback(2, 10)
                if candidate["remote_id"] == 2:
                    raise OSError("download failed")
                return {**candidate, "target_path": str(root / candidate["file_name"]), "downloaded_size": 10}

            def fake_index(game_root, db_path, thumbnail_dir, target, callback):
                callback(30, "indexing")
                if target.name == "3.zipmod":
                    raise OSError("index failed")
                return {"guid": "sample.1"}

            with (
                patch.object(completion, "DEFAULT_REMOTE_INDEX_PATH", remote_db),
                patch.object(completion, "_download_candidate", side_effect=fake_download),
                patch.object(completion, "index_single_zipmod", side_effect=fake_index),
            ):
                result = completion.download_card_missing_mods(
                    str(game_dir), [1, 2, 3],
                    progress_callback=lambda value, message, details: events.append(details),
                    db_path=root / "local.sqlite", thumbnail_dir=root / "thumbnails",
                )
            self.assertEqual(result["failure_count"], 2)
            files = events[-1]["file_progress"]
            self.assertEqual(files["sample.1"]["phase"], "completed")
            self.assertEqual(files["sample.2"]["phase"], "failed")
            self.assertEqual(files["sample.2"]["download_progress"], 20)
            self.assertEqual(files["sample.3"]["phase"], "failed")
            self.assertEqual(files["sample.3"]["install_progress"], 30)

    def test_resolve_candidates_rejects_two_versions_of_same_guid(self):
        with TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "remote.sqlite"
            source = "https://sideload.betterrepack.com/download/AISHS2/"
            row = (
                1, source, source + "a.zipmod", "a.zipmod", "a.zipmod",
                "sample.guid", "sample.guid", "Sample", "1", "Author", 10, "ok", 1,
            )
            _remote_db(db_path, [row, (2, *row[1:])])
            connection = completion._remote_index_connection(db_path)
            try:
                with self.assertRaisesRegex(ValueError, "one remote version"):
                    completion._resolve_candidates(connection, [1, 2])
            finally:
                connection.close()

    def test_download_verifies_manifest_and_removes_partial_file_on_failure(self):
        with TemporaryDirectory() as temp_dir:
            game_dir = Path(temp_dir) / "HS2"
            (game_dir / "mods").mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, "w") as archive:
                archive.writestr(
                    "manifest.xml",
                    "<manifest><guid>actual.guid</guid><name>Sample</name></manifest>",
                )
            candidate = {
                "guid_norm": "selected.guid",
                "download_url": "https://sideload.betterrepack.com/download/AISHS2/sample.zipmod",
                "source_url": "https://sideload.betterrepack.com/download/AISHS2/",
                "relative_path": "Author/sample.zipmod",
                "file_name": "sample.zipmod",
            }

            with patch.object(completion, "_open_remote", return_value=_FakeResponse(payload.getvalue())):
                with self.assertRaisesRegex(RuntimeError, "manifest GUID"):
                    completion._download_candidate(candidate, game_dir)

            target = game_dir / "mods" / "Remote" / "Author" / "sample.zipmod"
            self.assertFalse(target.exists())
            self.assertEqual(list(target.parent.glob("*.part")), [])

    def test_cancelled_download_removes_partial_file(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            (game_dir / "mods").mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            candidate = {
                "guid_norm": "selected.guid",
                "download_url": "https://sideload.betterrepack.com/download/AISHS2/sample.zipmod",
                "source_url": "https://sideload.betterrepack.com/download/AISHS2/",
                "relative_path": "Author/sample.zipmod",
                "file_name": "sample.zipmod",
            }
            callback_count = 0

            def cancel_after_download_starts():
                nonlocal callback_count
                callback_count += 1
                if callback_count >= 2:
                    raise completion.RemoteDownloadCancelled("Download cancelled by user.")

            with patch.object(completion, "_open_remote", return_value=_FakeResponse(b"partial")):
                with self.assertRaises(completion.RemoteDownloadCancelled):
                    completion._download_candidate(
                        candidate,
                        game_dir,
                        control_callback=cancel_after_download_starts,
                    )

            target = game_dir / "mods" / "Remote" / "Author" / "sample.zipmod"
            self.assertFalse(target.exists())
            self.assertEqual(list(target.parent.glob("*.part")), [])

    def test_existing_valid_file_is_reindexed(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            target = game_dir / "mods" / "Remote" / "sample.zipmod"
            target.parent.mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").write_bytes(b"")
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr(
                    "manifest.xml",
                    "<manifest><guid>sample.guid</guid><name>Sample</name><version>1</version></manifest>",
                )

            remote_db = root / "remote.sqlite"
            source = "https://sideload.betterrepack.com/download/AISHS2/"
            _remote_db(remote_db, [(
                7, source, source + "sample.zipmod", "sample.zipmod", "sample.zipmod",
                "sample.guid", "sample.guid", "Sample", "1", "Author", target.stat().st_size, "ok", 1,
            )])
            db_path = root / "local.sqlite"
            thumbnail_dir = root / "thumbnails"

            with (
                patch.object(completion, "DEFAULT_REMOTE_INDEX_PATH", remote_db),
                patch.object(completion, "index_single_zipmod", return_value={"guid": "sample.guid"}) as index,
            ):
                result = completion.download_card_missing_mods(
                    str(game_dir), [7], db_path=db_path, thumbnail_dir=thumbnail_dir,
                )

            self.assertTrue(result["ok"])
            self.assertEqual(result["completed"][0]["status"], "already_exists")
            self.assertEqual(result["affected_mod_guids"], ["sample.guid"])
            index.assert_called_once_with(
                game_dir.resolve(), db_path.resolve(), thumbnail_dir.resolve(), target.resolve(), unittest.mock.ANY,
            )

    def test_same_guid_other_version_is_blocked_for_both_cloud_sources(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            game_dir = root / "HS2"
            target = game_dir / "mods" / "Daki.zipmod"
            target.parent.mkdir(parents=True)
            (game_dir / "HoneySelect2.exe").touch()
            for path, version in ((target, "1.0.0"), (root / "older.zipmod", "1.0")):
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("manifest.xml", f"<manifest><guid>TuBge.Daki</guid><version>{version}</version></manifest>")
            original = target.read_bytes()
            older = (root / "older.zipmod").read_bytes()
            db_path = root / "local.sqlite"
            thumbnail_dir = root / "thumbnails"
            index_stats = completion.index_single_zipmod(game_dir, db_path, thumbnail_dir, target)
            self.assertEqual(index_stats["guid"], "TuBge.Daki")
            remote_db = root / "remote.sqlite"
            source = completion.REMOTE_INDEX_SOURCE
            _remote_db(remote_db, [
                (i, source, f"{source}{i}.zipmod", f"{i}.zipmod", f"{i}.zipmod", "tubge.daki", "tubge.daki",
                 "Daki", version, "TuBge", 100, "ok", 1)
                for i, version in enumerate(("1.0", "1.0.0"), 1)
            ])
            github_entry = {
                "guid": "TUBGE.DAKI", "version": "1.0", "name": "Daki", "author": "TuBge", "item_count": 0,
                "download_url": f"{github.GITHUB_RELEASE_SOURCE}test/Daki.zipmod", "release_tag": "test",
                "file_size": len(older), "sha256": hashlib.sha256(older).hexdigest(),
            }
            options = {"db_path": db_path, "thumbnail_dir": thumbnail_dir}

            with (
                patch.object(completion, "DEFAULT_REMOTE_INDEX_PATH", remote_db),
                patch.object(completion, "load_catalog", return_value=[github_entry]),
                patch.object(github, "load_catalog", return_value=[github_entry]),
                patch.object(completion, "_open_remote") as transfer,
                patch.object(completion, "index_single_zipmod") as reindex,
            ):
                better = {row["version"]: row for row in completion.list_betterrepack_mods(str(game_dir), db_path)["entries"]}
                self.assertTrue(better["1.0.0"]["installed"])
                self.assertFalse(better["1.0"]["installed"])
                self.assertEqual(better["1.0"]["conflicting_version"], "1.0.0")
                remote = github.list_github_mods(str(game_dir), db_path=db_path)["entries"][0]
                self.assertEqual(remote["conflicting_version"], "1.0.0")
                for result in (
                    completion.download_card_missing_mods(str(game_dir), [1], **options),
                    completion.download_cloud_mod(str(game_dir), github_entry["download_url"], github_entry["sha256"], **options),
                ):
                    self.assertFalse(result["ok"])
                    self.assertIn("1.0.0", result["failures"][0]["error"])
                same = completion.download_card_missing_mods(str(game_dir), [2], **options)
                self.assertTrue(same["ok"])
                self.assertEqual(same["completed"][0]["status"], "already_indexed")
                self.assertEqual(Path(same["completed"][0]["target_path"]), target)
                transfer.assert_not_called()
                reindex.assert_not_called()

            self.assertEqual(target.read_bytes(), original)
            self.assertFalse((game_dir / "mods" / "Remote").exists())
            with closing(sqlite3.connect(db_path)) as conn:
                self.assertEqual(conn.execute("SELECT version, file_path FROM zipmods").fetchall(), [("1.0.0", str(target))])


if __name__ == "__main__":
    unittest.main()
