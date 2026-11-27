import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import bridge  # noqa: E402
from star_manager.services.mod_database_assets import repack_zipmods_to_store  # noqa: E402


class RepackZipmodsToStoreTests(unittest.TestCase):
    def _write_archive(self, path: Path, compression: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", compression=compression) as archive:
            archive.writestr("manifest.xml", "<manifest><guid>sample</guid></manifest>")
            archive.writestr("abdata/sample.txt", b"sample payload" * 100)

    def test_recursively_rewrites_compressed_archives_and_skips_stored(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            compressed = root / "nested" / "compressed.zipmod"
            stored = root / "already-stored.ZIPMOD"
            self._write_archive(compressed, zipfile.ZIP_DEFLATED)
            self._write_archive(stored, zipfile.ZIP_STORED)
            progress = []

            result = repack_zipmods_to_store(
                root,
                progress_callback=lambda index, total, payload: progress.append(payload.copy()),
            )

            self.assertTrue(result["ok"])
            self.assertEqual(result["scanned_count"], 2)
            self.assertEqual(result["convertible_count"], 1)
            self.assertEqual(result["converted_count"], 1)
            self.assertEqual(result["unchanged_count"], 1)
            self.assertEqual(result["failure_count"], 0)
            self.assertEqual(progress[0]["convertible_count"], 1)
            self.assertEqual(progress[-1]["converted_count"], 1)
            with zipfile.ZipFile(compressed) as archive:
                self.assertIsNone(archive.testzip())
                self.assertTrue(all(info.compress_type == zipfile.ZIP_STORED for info in archive.infolist()))

    def test_task_reports_partial_result_when_one_archive_is_invalid(self):
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            self._write_archive(root / "valid.zipmod", zipfile.ZIP_DEFLATED)
            (root / "broken.zipmod").write_bytes(b"not a zip archive")
            task = bridge.TaskState(id="store-task", task_type="repack_zipmods_to_store")

            bridge.run_task(task, {"source_dir": str(root)})

            self.assertEqual(task.status, "completed")
            self.assertEqual(task.data["status"], "partial")
            self.assertEqual(task.data["converted_count"], 1)
            self.assertEqual(task.data["convertible_count"], 1)
            self.assertEqual(task.data["processed_count"], 2)
            self.assertEqual(task.data["failure_count"], 1)


if __name__ == "__main__":
    unittest.main()
