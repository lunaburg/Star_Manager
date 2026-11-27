from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import random
import sqlite3
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from star_manager.services import mod_database_assets as assets
from star_manager.services.mod_database_core import init_db


def bundle(payload=b"original payload" * 100, node_name=b"CAB-test"):
    prefix = b"UnityFS\0" + struct.pack(">I", 6) + b"5.x\0" + b"2018.4.0f1\0"
    info = bytes(16) + struct.pack(">IIIH", 1, len(payload), len(payload), 0)
    info += struct.pack(">IQQI", 1, 0, len(payload), 0) + node_name + b"\0"
    return prefix + struct.pack(">QIII", len(prefix) + 20 + len(info) + len(payload), len(info), len(info), 0x40) + info + payload


class SmallDictionaryEncodingTests(unittest.TestCase):
    def test_unitypy_decodes_empty_small_and_larger_than_dictionary_streams(self):
        from UnityPy.helpers import CompressionHelper
        for data in (b"", b"small block", bytes(range(256)) * 1536):
            with self.subTest(size=len(data)):
                encoded = assets._compress_unity_lzma(data)
                self.assertEqual(struct.unpack_from("<I", encoded, 1)[0], 128 * 1024)
                self.assertEqual(CompressionHelper.decompress_lzma(encoded), data)

    def test_multiblock_and_large_directory_preserve_contents(self):
        from UnityPy.helpers import CompressionHelper
        for payload, name in ((b"", b"CAB-empty"), (bytes(range(256)) * 1100, b"CAB-" + b"x" * (140 * 1024))):
            with self.subTest(payload_bytes=len(payload), name_bytes=len(name)):
                original = bundle(payload, name)
                encoded = assets.repack_unity3d_lzma_bytes(original)
                self.assertEqual(assets._repack_unityfs_signature(encoded), assets._repack_unityfs_signature(original))
                header = encoded.index(b"2018.4.0f1\0") + len(b"2018.4.0f1\0")
                size, info_size, raw_info_size, flags = struct.unpack_from(">QIII", encoded, header)
                self.assertEqual(size, len(encoded))
                self.assertEqual(flags, 0xC1)
                info_stream = encoded[-info_size:]
                self.assertEqual(struct.unpack_from("<I", info_stream, 1)[0], 128 * 1024)
                info = CompressionHelper.decompress_lzma(info_stream)
                self.assertEqual(len(info), raw_info_size)
                block_count = struct.unpack_from(">I", info, 16)[0]
                self.assertEqual(block_count, max(1, (len(payload) + 131071) // 131072))
                cursor = header + 20
                decoded = bytearray()
                for index in range(block_count):
                    raw_size, compressed_size, block_flags = struct.unpack_from(">IIH", info, 20 + index * 10)
                    stream = encoded[cursor:cursor + compressed_size]
                    self.assertEqual(block_flags, 1)
                    self.assertEqual(struct.unpack_from("<I", stream, 1)[0], 128 * 1024)
                    block = CompressionHelper.decompress_lzma(stream)
                    self.assertEqual(len(block), raw_size)
                    decoded.extend(block)
                    cursor += compressed_size
                self.assertEqual(bytes(decoded), payload)
                self.assertEqual(cursor, len(encoded) - info_size)


class DuplicateTailEncodingTests(unittest.TestCase):
    def test_exact_duplicate_tail_preserves_logical_contents(self):
        original = bundle()
        source = original + original[-32:]
        encoded = assets.repack_unity3d_lzma_bytes(source)
        self.assertEqual(assets._repack_unityfs_signature(encoded), assets._repack_unityfs_signature(original))
        with self.assertRaisesRegex(ValueError, "declared size"):
            assets._repack_unityfs_signature(source)

    def test_variable_length_and_stacked_duplicates_preserve_contents(self):
        original = bundle(random.Random(17).randbytes(80000))
        for lengths in ((1,), (7,), (16,), (40,), (64,), (257,), (4096,),
                        (65536,), (32, 40), (40, 40), (7, 13, 37, 16)):
            with self.subTest(lengths=lengths):
                source = original
                for size in lengths:
                    source += source[-size:]
                encoded = assets.repack_unity3d_lzma_bytes(source)
                self.assertEqual(assets._repack_unityfs_signature(encoded),
                                 assets._repack_unityfs_signature(original))

    def test_small_repeat_histories_match_exhaustive_search(self):
        rng = random.Random(27)
        for _ in range(250):
            raw = bytes(rng.choice(b"abc") for _ in range(18))
            declared = rng.randrange(1, len(raw))
            reachable = {len(raw)}
            for end in range(len(raw), declared, -1):
                if end in reachable:
                    for size in range(1, min(end - declared, end // 2) + 1):
                        if raw[end-size:end] == raw[end-2*size:end-size]:
                            reachable.add(end-size)
            self.assertEqual(assets._has_repeated_unityfs_tail(raw, declared, 0), declared in reachable)

    def test_duplicate_tail_must_not_reference_header_or_exceed_limits(self):
        self.assertFalse(assets._has_repeated_unityfs_tail(b"headerheader", 6, 6))
        original = bundle()
        with self.assertRaisesRegex(ValueError, "declared size"):
            assets.repack_unity3d_lzma_bytes(original + b"x" * 65537)
        # Many apparent suffix copies cannot consume an unknown leading byte.
        raw = b"a" * 10000 + b"b" + b"a" * 10000
        self.assertFalse(assets._has_repeated_unityfs_tail(raw, 10000, 0))

    def test_duplicate_tail_with_block_info_at_end(self):
        from UnityPy.helpers import CompressionHelper
        original = assets.repack_unity3d_lzma_bytes(bundle())
        # Also exercise the parser's info-at-end branch with uncompressed
        # payload blocks, as used by the same format's valid layouts.
        header = original.index(b"2018.4.0f1\0") + len(b"2018.4.0f1\0")
        _, info_size, raw_info_size, _ = struct.unpack_from(">QIII", original, header)
        info = bytearray(CompressionHelper.decompress_lzma(original[-info_size:]))
        payload = assets._read_repack_unityfs(original)[3]
        struct.pack_into(">IIH", info, 20, len(payload), len(payload), 0)
        size = header + 20 + len(payload) + len(info)
        source = original[:header] + struct.pack(">QIII", size, len(info), raw_info_size, 0xC0) + payload + info
        encoded = assets.repack_unity3d_lzma_bytes(source + source[-32:])
        self.assertEqual(assets._repack_unityfs_signature(encoded), assets._repack_unityfs_signature(source))

    def test_unknown_tails_and_truncation_still_fail(self):
        original = bundle()
        for source in (original + b"?" * 32, original + b"unknown tail" + original[-40:],
                       original + original[-40:] + b"?", original[:-1]):
            with self.subTest(size=len(source)), self.assertRaisesRegex(ValueError, "declared size"):
                assets.repack_unity3d_lzma_bytes(source)

    def test_duplicate_tail_cannot_supply_missing_payload(self):
        original = bundle()
        header = original.index(b"2018.4.0f1\0") + len(b"2018.4.0f1\0")
        source = bytearray(original)
        # The physical bytes could satisfy the block, but part of it falls
        # outside the declared file. A matching trailer must not rescue it.
        struct.pack_into(">Q", source, header, len(original) - 16)
        source = bytes(source) + original[-32:-16]
        self.assertEqual(source[-32:], source[-64:-32])
        with self.assertRaisesRegex(ValueError, "Truncated UnityFS payload block"):
            assets.repack_unity3d_lzma_bytes(source)

    def test_duplicate_tail_requires_complete_layout_and_valid_nodes(self):
        original = bundle()
        header = original.index(b"2018.4.0f1\0") + len(b"2018.4.0f1\0")
        orphan = bytearray(original + b"unused")
        struct.pack_into(">Q", orphan, header, len(orphan))
        invalid_node = bytearray(original)
        # Hash, block count, block record, node count, then node offset/size.
        struct.pack_into(">Q", invalid_node, header + 20 + 16 + 4 + 10 + 4 + 8, len(original))
        for source, message in ((orphan, "complete declared layout"), (invalid_node, "node exceeds")):
            source = bytes(source)
            with self.subTest(error=message), self.assertRaisesRegex(ValueError, message):
                assets.repack_unity3d_lzma_bytes(source + source[-32:])


class ParallelBlockEncodingTests(unittest.TestCase):
    def test_worker_policy(self):
        for cpus, expected in ((None, 1), (1, 1), (2, 1), (3, 1), (4, 2), (6, 3), (8, 4), (32, 4)):
            with self.subTest(cpus=cpus), patch.object(assets.os, "cpu_count", return_value=cpus):
                self.assertEqual(assets._unity_lzma_worker_count(), expected)

    def test_parallel_complete_bundle_is_identical_to_serial(self):
        payload = random.Random(42).randbytes(10 * 131072 + 73)
        original = bundle(payload)
        outputs = []
        for workers in (1, 2, 4):
            with patch.object(assets, "_unity_lzma_worker_count", return_value=workers):
                outputs.append(assets.repack_unity3d_lzma_bytes(original))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])
        self.assertEqual(assets._repack_unityfs_signature(outputs[2]), assets._repack_unityfs_signature(original))

    def test_small_payload_never_starts_pool(self):
        with patch.object(assets, "_unity_lzma_worker_count", return_value=4), \
             patch.object(assets, "ThreadPoolExecutor", side_effect=AssertionError("unexpected pool")):
            for size in (0, 1, 7 * 131072):
                blocks = list(assets._iter_unity_lzma_blocks(b"x" * size))
                self.assertEqual(sum(size for size, _ in blocks), size)
                self.assertEqual(len(blocks), max(1, (size + 131071) // 131072))

    def test_out_of_order_completion_and_queue_bound(self):
        submitted, completed = [], []
        release_first = threading.Event()
        original_pool = ThreadPoolExecutor
        class Pool(original_pool):
            def submit(self, fn, chunk):
                future = super().submit(fn, chunk)
                submitted.append(future)
                return future
        def encode(chunk):
            marker = chunk[0]
            if marker == 0:
                if not release_first.wait(5):
                    raise TimeoutError("test did not release first block")
            else:
                completed.append(marker)
                release_first.set()
                return bytes([marker])
            completed.append(marker)
            return bytes([marker])
        payload = b"".join(bytes([index]) * 131072 for index in range(20)) + b"\x14"
        with patch.object(assets, "_unity_lzma_worker_count", return_value=4), \
             patch.object(assets, "ThreadPoolExecutor", Pool), \
             patch.object(assets, "_compress_unity_lzma", encode):
            iterator = assets._iter_unity_lzma_blocks(payload)
            outputs = []
            for size, encoded in iterator:
                outputs.append((size, encoded))
                self.assertLessEqual(len(submitted) - len(outputs), 7)
                self.assertEqual(len(submitted), min(21, len(outputs) + 7))
        self.assertEqual([encoded[0] for _, encoded in outputs], list(range(21)))
        self.assertEqual(outputs[-1][0], 1)
        self.assertNotEqual(completed[0], 0)

    def test_encoding_error_joins_threads(self):
        def encode(chunk):
            if chunk[0] == 0:
                raise ValueError("injected encoder error")
            time.sleep(0.01)
            return chunk[:1]
        with patch.object(assets, "_unity_lzma_worker_count", return_value=4), \
             patch.object(assets, "_compress_unity_lzma", encode):
            with self.assertRaisesRegex(ValueError, "injected encoder"):
                list(assets._iter_unity_lzma_blocks(bytes(131072) + b"x" * (20 * 131072)))
        self.assertFalse(any(t.name.startswith("unity-lzma") for t in threading.enumerate()))

    def test_early_iterator_close_joins_threads(self):
        with patch.object(assets, "_unity_lzma_worker_count", return_value=2), \
             patch.object(assets, "_compress_unity_lzma", side_effect=lambda chunk: chunk[:1]):
            iterator = assets._iter_unity_lzma_blocks(b"x" * (20 * 131072))
            next(iterator)
            iterator.close()
        self.assertFalse(any(t.name.startswith("unity-lzma") for t in threading.enumerate()))


class RepackReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "index.sqlite"
        self.thumb = self.root / "thumbnails"
        self.threshold = patch.object(assets, "UNCOMPRESSED_UNITY3D_AVERAGE_SIZE_BYTES", 0)
        self.threshold.start()
        self.addCleanup(self.threshold.stop)
        with self.connect() as conn:
            init_db(conn)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def fixture(self, key, count=1, eligible=True, payload=None, trailing=b""):
        path = self.root / "game/mods" / f"{key}.zipmod"
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("manifest.xml", f"<manifest><guid>test.{key}</guid><name>Test</name><author>Test</author></manifest>")
            csv = "0,,,,,\nID,Kind,Possess,Name,MainManifest,MainAB,MainData\n"
            for index in range(count):
                archive.writestr(f"abdata/chara/test{index}.unity3d", (bundle() if payload is None else bundle(payload)) + trailing)
                csv += f"{index + 1},210,1,Item{index},abdata,chara/test{index}.unity3d,main\n"
            archive.writestr("abdata/list/test.csv", csv)
            archive.writestr("other.txt", b"unchanged")
        with self.connect() as conn:
            conn.execute("INSERT INTO zipmods (id,guid,name,file_path,relative_path,file_size,item_count,unity3d_uncompressed_count,scan_status,last_scanned_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (key, f"test.{key}", "Test", str(path), path.name, path.stat().st_size, count, count if eligible else 0, "ok", "now", "now", "now"))
            for index in range(count):
                conn.execute("INSERT INTO zipmod_unity3d_dependencies (zipmod_id,resource_path,member_path,source_kind,compression,read_status,updated_at) VALUES (?,?,?,?,?,?,?)",
                             (key, f"abdata/chara/test{index}.unity3d", f"abdata/chara/test{index}.unity3d", "zipmod", "none", "readable", "now"))
        return path

    def repair(self, key):
        return assets.repair_zipmod_unity3d_lzma(key, db_path=self.db, thumbnail_dir=self.thumb)

    def test_parallel_encoder_failure_never_replaces_archive(self):
        path = self.fixture(1, payload=b"x" * (10 * 131072))
        original = path.read_bytes()
        with patch.object(assets, "_unity_lzma_worker_count", return_value=4), \
             patch.object(assets, "_compress_unity_lzma", side_effect=ValueError("injected encoder error")):
            result = self.bulk([1])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.pending(), 0)
        self.assertFalse(any(t.name.startswith("unity-lzma") for t in threading.enumerate()))

    def bulk(self, ids, callback=None):
        return assets.bulk_repack_zipmods_unity3d_lzma(ids, db_path=self.db, thumbnail_dir=self.thumb, progress_callback=callback)

    def pending(self):
        with self.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM unity3d_repack_recovery").fetchone()[0]

    def test_success_verifies_contents_and_repeat_does_not_rewrite(self):
        path = self.fixture(1)
        original = bundle()
        result = self.bulk([1, 1, -1, "invalid"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["repaired_count"], 1)
        self.assertEqual(result["repacked_file_count"], 1)
        self.assertEqual(self.pending(), 0)
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read("other.txt"), b"unchanged")
            self.assertEqual(assets._repack_unityfs_signature(original), assets._repack_unityfs_signature(archive.read("abdata/chara/test0.unity3d")))
        before = path.read_bytes()
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=AssertionError("must skip")):
            repeated = self.bulk([1])
        self.assertEqual(repeated["skipped_count"], 1)
        self.assertEqual(path.read_bytes(), before)

    def test_repack_stores_every_outer_zip_member(self):
        path = self.fixture(1)
        with zipfile.ZipFile(path, "a", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("compressed.txt", b"compressed " * 100)
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(archive.getinfo("compressed.txt").compress_type, zipfile.ZIP_DEFLATED)

        result = self.bulk([1])

        self.assertEqual(result["status"], "success")
        with zipfile.ZipFile(path) as archive:
            self.assertTrue(archive.infolist())
            self.assertTrue(all(info.compress_type == zipfile.ZIP_STORED for info in archive.infolist()))
            self.assertEqual(archive.read("compressed.txt"), b"compressed " * 100)

    def test_single_and_bulk_repack_duplicate_tail_and_skip_on_retry(self):
        for key, bulk, lengths in ((1, False, (32,)), (2, True, (40,)),
                                   (3, False, (32, 40)), (4, True, (40, 40))):
            with self.subTest(bulk=bulk, lengths=lengths):
                source = bundle()
                for size in lengths:
                    source += source[-size:]
                path = self.fixture(key, trailing=source[len(bundle()):])
                result = self.bulk([key]) if bulk else self.repair(key)
                self.assertEqual(result["status"], "success")
                self.assertEqual(self.pending(), 0)
                with zipfile.ZipFile(path) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(archive.read("other.txt"), b"unchanged")
                    self.assertEqual(assets._repack_unityfs_signature(archive.read("abdata/chara/test0.unity3d")),
                                     assets._repack_unityfs_signature(bundle()))
                before = path.read_bytes()
                self.assertEqual(self.repair(key)["status"], "skipped")
                self.assertEqual(path.read_bytes(), before)

    def test_unknown_tail_keeps_archive_and_batch_continues(self):
        path = self.fixture(1, trailing=b"?" * 32)
        before = path.read_bytes()
        self.fixture(2, trailing=bundle()[-32:])
        result = self.bulk([1, 2])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["repaired_count"], 1)
        self.assertEqual(result["failure_count"], 1)
        self.assertIn("declared size", result["failures"][0]["member_skipped"][0]["error"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 0)

    def test_encoded_duplicate_tail_is_rejected_before_replacement(self):
        path = self.fixture(1, trailing=bundle()[-32:])
        before = path.read_bytes()
        encode = assets.repack_unity3d_lzma_bytes
        def append_tail(data):
            encoded = encode(data)
            return encoded + encoded[-32:]
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=append_tail):
            result = self.repair(1)
        self.assertEqual(result["status"], "failed")
        self.assertIn("declared size", result["member_skipped"][0]["error"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 0)

    def test_index_failure_continues_batch_and_retry_only_recovers_index(self):
        path = self.fixture(1)
        self.fixture(2, eligible=False)
        original_size = path.stat().st_size
        callbacks = []
        with patch.object(assets, "_replace_mod_items", side_effect=sqlite3.OperationalError("index unavailable")):
            result = self.bulk([1, 2, 999], lambda *event: callbacks.append(event))
        self.assertFalse(result["ok"])
        self.assertEqual(result["failure_count"], 2)
        self.assertEqual(len(callbacks), 3)
        self.assertTrue(result["failures"][0]["file_replaced"])
        self.assertFalse(result["failures"][0]["index_updated"])
        self.assertEqual(result["recovery_pending_count"], 1)
        self.assertEqual(self.pending(), 1)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT file_size FROM zipmods WHERE id=1").fetchone()[0], original_size)
        before = path.read_bytes()
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=AssertionError("recovery must not recompress")):
            retry = self.repair(1)
        self.assertEqual(retry["status"], "recovered")
        self.assertTrue(retry["index_updated"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 0)
        with self.connect() as conn:
            row = conn.execute("SELECT file_size,unity3d_uncompressed_count FROM zipmods WHERE id=1").fetchone()
            self.assertEqual(tuple(row), (path.stat().st_size, 0))

    def test_partial_preserves_member_error_and_counts(self):
        self.fixture(1, 2)
        original = assets.repack_unity3d_lzma_bytes
        calls = []
        def reject_first(data):
            calls.append(data)
            if len(calls) == 1:
                raise ValueError("unsupported test member")
            return original(data)
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=reject_first):
            result = self.bulk([1])
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["partial_count"], 1)
        self.assertEqual(result["repaired_count"], 0)
        self.assertEqual(result["member_skipped_count"], 1)
        self.assertEqual(result["partial"][0]["unresolved_count"], 1)
        self.assertIn("unsupported", result["partial"][0]["member_skipped"][0]["error"])

    def test_replace_failure_keeps_original_and_recovers_pre_replace_intent(self):
        path = self.fixture(1)
        original = path.read_bytes()
        replace = Path.replace
        def deny(source, target):
            if Path(target) == path:
                raise PermissionError("sharing violation")
            return replace(source, target)
        with patch.object(Path, "replace", deny):
            result = self.bulk([1])
        self.assertEqual(result["status"], "failed")
        self.assertFalse(result["failures"][0]["file_replaced"])
        self.assertNotIn("size_after", result["failures"][0])
        self.assertEqual(result["total_size_delta"], 0)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.glob("*.zipmod")), [path])
        self.assertEqual(self.pending(), 1)
        self.assertTrue(self.repair(1)["ok"])
        self.assertEqual(self.pending(), 0)

    def test_changed_archive_does_not_apply_old_recovery(self):
        path = self.fixture(1)
        with patch.object(assets, "_replace_mod_items", side_effect=sqlite3.OperationalError("index unavailable")):
            self.repair(1)
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("new.txt", "external edit")
        before = path.read_bytes()
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=AssertionError("must not write")):
            result = self.repair(1)
        self.assertEqual(result["status"], "failed")
        self.assertIn("fingerprint mismatch", result["error"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 1)

    def test_invalid_compressor_output_never_replaces_source(self):
        path = self.fixture(1)
        original = path.read_bytes()
        with patch.object(assets, "repack_unity3d_lzma_bytes", return_value=bundle(b"different payload")):
            result = self.bulk([1])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["repacked_file_count"], 0)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.pending(), 0)

    def test_expected_exception_isolated_but_interrupt_propagates(self):
        self.fixture(1, eligible=False)
        original = assets.repair_zipmod_unity3d_lzma
        def fail_first(key, **kw):
            if key == 2:
                raise sqlite3.OperationalError("connection failure")
            return original(key, **kw)
        with patch.object(assets, "repair_zipmod_unity3d_lzma", side_effect=fail_first):
            result = self.bulk([1, 2, 3])
        self.assertFalse(result["ok"])
        self.assertEqual(result["failure_count"], 2)
        self.assertEqual(result["skipped_count"], 1)
        with patch.object(assets, "repair_zipmod_unity3d_lzma", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.bulk([1])

    def test_interruption_after_swap_recovers_in_a_new_call(self):
        path = self.fixture(1)
        replace = Path.replace
        def stop_after_swap(source, target):
            result = replace(source, target)
            if Path(target) == path:
                raise SystemExit("simulated process exit after swap")
            return result
        with patch.object(Path, "replace", stop_after_swap):
            with self.assertRaises(SystemExit):
                self.repair(1)
        self.assertEqual(self.pending(), 1)
        before = path.read_bytes()
        with patch.object(assets, "rewrite_zip_members", side_effect=AssertionError("must not replace twice")):
            result = self.repair(1)
        self.assertEqual(result["status"], "recovered")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 0)

    def test_recovery_intent_write_failure_prevents_replacement(self):
        path = self.fixture(1)
        before = path.read_bytes()
        with self.connect() as conn:
            conn.execute("CREATE TRIGGER fail_recovery BEFORE INSERT ON unity3d_repack_recovery BEGIN SELECT RAISE(ABORT, 'intent unavailable'); END")
        result = self.repair(1)
        self.assertFalse(result["ok"])
        self.assertIn("intent unavailable", result["error"])
        self.assertFalse(result["file_replaced"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 0)

    def test_index_transaction_rolls_back_before_recovery(self):
        self.fixture(1)
        replace = assets._replace_mod_items
        def fail_after_writes(*args):
            replace(*args)
            raise sqlite3.OperationalError("commit unavailable")
        with patch.object(assets, "_replace_mod_items", side_effect=fail_after_writes):
            failed = self.repair(1)
        self.assertFalse(failed["ok"])
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT unity3d_uncompressed_count FROM zipmods WHERE id=1").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT compression FROM zipmod_unity3d_dependencies WHERE zipmod_id=1").fetchone()[0], "none")
        self.assertEqual(self.pending(), 1)
        self.assertEqual(self.repair(1)["status"], "recovered")

    def test_recovery_does_not_count_previous_archive_commit_twice(self):
        self.fixture(1)
        self.fixture(2)
        with patch.object(assets, "_replace_mod_items", side_effect=sqlite3.OperationalError("index unavailable")):
            self.repair(1)
        retry = self.bulk([1, 2])
        self.assertEqual(retry["status"], "success")
        self.assertEqual(retry["recovered_count"], 1)
        self.assertEqual(retry["repacked_file_count"], 1)
        self.assertEqual(retry["file_replaced_count"], 1)
        self.assertFalse(retry["repaired"][0]["file_replaced"])
        self.assertEqual(retry["total_size_delta"], retry["repaired"][1]["size_delta"])

    def test_old_stale_index_recovers_without_recompression_or_intent(self):
        path = self.fixture(1)
        assets.rewrite_zip_members(path, {"abdata/chara/test0.unity3d": assets.repack_unity3d_lzma_bytes(bundle())})
        before = path.read_bytes()
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=AssertionError("must not recompress")):
            result = self.bulk([1])
        self.assertEqual(result["recovered_count"], 1)
        self.assertEqual(result["repacked_file_count"], 0)
        self.assertEqual(result["file_replaced_count"], 0)
        self.assertEqual(path.read_bytes(), before)
        with self.connect() as conn:
            self.assertEqual(conn.execute("SELECT unity3d_uncompressed_count FROM zipmods WHERE id=1").fetchone()[0], 0)

    def test_temporary_archive_validation_failure_keeps_source(self):
        path = self.fixture(1)
        before = path.read_bytes()
        with patch.object(zipfile.ZipFile, "testzip", return_value="other.txt"):
            result = self.repair(1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["stage"], "validate")
        self.assertIn("CRC check failed", result["error"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.pending(), 0)
        self.assertEqual(list(path.parent.glob("*.zipmod")), [path])

    def test_partial_recovery_retains_errors_then_retry_finishes_remaining_members(self):
        path = self.fixture(1, 2)
        original = assets.repack_unity3d_lzma_bytes
        count = 0
        def reject_first(data):
            nonlocal count
            count += 1
            if count == 1:
                raise ValueError("unsupported test member")
            return original(data)
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=reject_first), patch.object(assets, "_replace_mod_items", side_effect=sqlite3.OperationalError("index unavailable")):
            self.repair(1)
        before = path.read_bytes()
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=AssertionError("must recover only")):
            recovered = self.bulk([1])
        self.assertEqual(recovered["status"], "partial")
        self.assertEqual(recovered["recovered_count"], 1)
        self.assertEqual(recovered["member_skipped_count"], 1)
        self.assertEqual(recovered["partial"][0]["unresolved_count"], 1)
        self.assertEqual(path.read_bytes(), before)
        retry = self.bulk([1])
        self.assertEqual(retry["status"], "success")
        self.assertEqual(retry["repacked_file_count"], 1)


class RepackBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
        import bridge
        cls.bridge = bridge

    def test_partial_result_stays_inspectable_and_logs_member_errors(self):
        task = self.bridge.TaskState(id="repack-partial", task_type="bulk_repack_zipmods_unity3d_lzma")
        result = {"ok": True, "status": "partial", "repacked_file_count": 1, "message": "部分完成",
                  "partial": [{"id": 1, "stage": "completed", "member_skipped": [{"path": "test.unity3d", "error": "unsupported"}]}]}
        with patch.object(self.bridge, "bulk_repack_zipmods_unity3d_lzma", return_value=result), patch.object(self.bridge, "record_achievement_event"):
            self.bridge.run_task(task, {"zipmod_ids": [1]})
        self.assertEqual(task.status, "completed")
        self.assertEqual(task.data["status"], "partial")
        self.assertTrue(any("test.unity3d: unsupported" in message for message in task.messages))

    def test_skip_plus_failure_becomes_failed_task_with_details(self):
        task = self.bridge.TaskState(id="repack-failed", task_type="bulk_repack_zipmods_unity3d_lzma")
        result = {"ok": False, "status": "failed", "message": "失败 1 个",
                  "failures": [{"id": 1, "stage": "index", "error": "index unavailable", "recovery_pending": True}]}
        with patch.object(self.bridge, "bulk_repack_zipmods_unity3d_lzma", return_value=result), patch.object(self.bridge, "record_achievement_event"):
            self.bridge.run_task(task, {"zipmod_ids": [1, 2]})
        self.assertEqual(task.status, "failed")
        self.assertEqual(task.data, result)
        self.assertEqual(task.error, "失败 1 个")


if __name__ == "__main__":
    unittest.main()
