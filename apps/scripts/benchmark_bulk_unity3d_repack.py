"""Profile real bulk recompression on disposable copies, never on game files.

Outputs are retained under apps/tmp for inspection. Experimental encoders and
the serial worker policy patch only this process, never production settings.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import platform
import random
import shutil
import sqlite3
import struct
import sys
import threading
import time
from unittest.mock import patch
import zipfile

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "backend"))
sys.path.insert(0, str(APP / "scripts"))


def digest_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def insert_row(conn, table, row, changes=None):
    values = dict(row)
    values.update(changes or {})
    columns = list(values)
    conn.execute(
        f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
        list(values.values()),
    )


def prepare_variant(source, selected, root, init_db):
    root.mkdir(parents=True, exist_ok=False)
    db = root / "index.sqlite"
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    init_db(conn)
    for row in selected:
        target = root / "game" / "mods" / f"{row['id']}.zipmod"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(row["file_path"], target)
        insert_row(conn, "zipmods", row, {"file_path": str(target), "relative_path": target.name})
        for item in source.execute("SELECT * FROM mod_items WHERE zipmod_id=?", (row["id"],)):
            changes = {"thumbnail_cache_path": ""}
            cache = Path(str(item["thumbnail_cache_path"] or ""))
            if cache.is_file():
                # Reuse cache bytes, but never retain a writable production path.
                target_cache = root / "seeded_thumbnails" / f"{item['id']}.png"
                target_cache.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cache, target_cache)
                changes["thumbnail_cache_path"] = str(target_cache)
            insert_row(conn, "mod_items", item, changes)
        for dependency in source.execute("SELECT * FROM zipmod_unity3d_dependencies WHERE zipmod_id=?", (row["id"],)):
            insert_row(conn, "zipmod_unity3d_dependencies", dependency)
    conn.commit()
    conn.close()
    return db


def encoder(dictionary_size, fast):
    def compress(data):
        compressor = lzma.LZMACompressor(format=lzma.FORMAT_RAW, filters=[{
            "id": lzma.FILTER_LZMA1, "dict_size": dictionary_size,
            "lc": 3, "lp": 0, "pb": 2,
            "mode": lzma.MODE_FAST if fast else lzma.MODE_NORMAL,
            "mf": lzma.MF_HC4 if fast else lzma.MF_BT4,
            "nice_len": 32 if fast else 123,
        }])
        return struct.pack("<BI", 0x5D, dictionary_size) + compressor.compress(data) + compressor.flush()
    return compress


def semantic_signature(data, parse_bundle):
    data_hash, blocks, nodes, payload = parse_bundle(data)
    return {
        "payload_sha256": hashlib.sha256(payload).hexdigest(),
        "payload_bytes": len(payload),
        "directory_sha256": hashlib.sha256(repr(nodes).encode()).hexdigest(),
        "data_hash": data_hash.hex(),
        "block_count": len(blocks),
    }


def member_inventory(path, parse_bundle, targets):
    result = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            data = archive.read(info)  # Also validates the member CRC.
            entry = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                     "zip_method": info.compress_type, "compressed_bytes": info.compress_size}
            if info.filename in targets:
                entry["unity"] = semantic_signature(data, parse_bundle)
            result[info.filename] = entry
    return result


def measure(assets, db, root, ids, compress):
    rows, events = [], []
    active = {}
    metric_lock = threading.Lock()
    originals = {name: getattr(assets, name) for name in [
        "repair_zipmod_unity3d_lzma", "repack_unity3d_lzma_bytes",
        "rewrite_zip_members", "_replace_mod_items", "init_db", "_compress_unity_lzma",
        "_iter_unity_lzma_blocks",
    ]}
    def timed(name, key):
        def call(*a, **kw):
            started = time.perf_counter()
            try:
                return originals[name](*a, **kw)
            finally:
                active[key] = active.get(key, 0.0) + time.perf_counter() - started
        return call
    def timed_compress(data):
        started = time.perf_counter()
        try:
            return compress(data)
        finally:
            elapsed = time.perf_counter() - started
            with metric_lock:
                active["lzma_s"] = active.get("lzma_s", 0.0) + elapsed
                active["compress_calls"] = active.get("compress_calls", 0) + 1
    def timed_blocks(payload):
        iterator = originals["_iter_unity_lzma_blocks"](payload)
        try:
            while True:
                started = time.perf_counter()
                try:
                    block = next(iterator)
                except StopIteration:
                    break
                finally:
                    active["block_encode_wall_s"] = active.get("block_encode_wall_s", 0.0) + time.perf_counter() - started
                yield block
        finally:
            iterator.close()
    def repair(zipmod_id, **kwargs):
        active.clear()
        active["id"] = zipmod_id
        started = time.perf_counter()
        result = originals["repair_zipmod_unity3d_lzma"](zipmod_id, **kwargs)
        total = time.perf_counter() - started
        row = {**active, "total_s": total, "result": result}
        row["other_s"] = total - sum(active.get(key, 0) for key in ["repack_s", "rewrite_s", "rescan_s", "init_db_s"])
        rows.append(row)
        save_json(root / "partial.json", {"rows": rows, "events": events})
        print(json.dumps({"variant": root.name, "id": zipmod_id, "seconds": round(total, 3),
                          "lzma_s": round(active.get("lzma_s", 0), 3), "ok": result.get("ok"),
                          "saved_bytes": result.get("size_saved"), "error": result.get("error")}), flush=True)
        return result
    stop = threading.Event()
    peak_rss = [None]
    peak_private = [None]
    initial_memory = None
    memory_method = None
    try:
        import psutil
        process = psutil.Process()
        def read_memory():
            info = process.memory_info()
            return info.rss, getattr(info, "private", None)
        memory_method = "psutil 20ms sampling"
    except ImportError:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            class ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
                    (name, ctypes.c_size_t) for name in ("PeakWorkingSetSize", "WorkingSetSize",
                    "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                    "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            handle = kernel.GetCurrentProcess()
            def read_memory():
                info = ProcessMemoryCounters()
                info.cb = ctypes.sizeof(info)
                if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(info), info.cb):
                    raise ctypes.WinError(ctypes.get_last_error())
                return info.WorkingSetSize, info.PrivateUsage
            memory_method = "Windows GetProcessMemoryInfo 20ms sampling"
        else:
            read_memory = None
    monitor = None
    if read_memory:
        initial_memory = read_memory()
        peak_rss[0], peak_private[0] = initial_memory
        def sample_memory():
            while not stop.wait(0.02):
                rss, private = read_memory()
                peak_rss[0] = max(peak_rss[0], rss)
                if private is not None:
                    peak_private[0] = max(peak_private[0] or 0, private)
        monitor = threading.Thread(target=sample_memory, daemon=True)
        monitor.start()
    started = time.perf_counter()
    try:
        with patch.object(assets, "repair_zipmod_unity3d_lzma", repair), \
             patch.object(assets, "repack_unity3d_lzma_bytes", timed("repack_unity3d_lzma_bytes", "repack_s")), \
             patch.object(assets, "rewrite_zip_members", timed("rewrite_zip_members", "rewrite_s")), \
             patch.object(assets, "_replace_mod_items", timed("_replace_mod_items", "rescan_s")), \
             patch.object(assets, "init_db", timed("init_db", "init_db_s")), \
             patch.object(assets, "_iter_unity_lzma_blocks", timed_blocks), \
             patch.object(assets, "_compress_unity_lzma", timed_compress):
            result = assets.bulk_repack_zipmods_unity3d_lzma(
                ids, db_path=db, thumbnail_dir=root / "thumbnails",
                progress_callback=lambda index, total, key: events.append({"index": index, "total": total, "id": key, "elapsed_s": time.perf_counter() - started}),
            )
    finally:
        stop.set()
        if monitor:
            monitor.join()
    return {"wall_s": time.perf_counter() - started, "peak_rss_bytes": peak_rss[0],
            "peak_private_bytes": peak_private[0], "initial_memory_bytes": initial_memory,
            "memory_method": memory_method,
            "timing_notes": "lzma_s sums overlapping worker elapsed times; block_encode_wall_s measures coordinator time in next(iterator), excluding output assembly; repack_s and wall_s are wall times",
            "rows": rows, "events": events, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=APP / "backend/runtime/star_manager.sqlite")
    parser.add_argument("--output", type=Path, default=APP / "tmp/bulk_unity3d_repack_20261020")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--max-mib", type=int, default=350)
    parser.add_argument("--variants", nargs="+", choices=["baseline", "production", "small_dictionary", "fast_hc4"], default=["baseline", "production", "fast_hc4"])
    args = parser.parse_args()
    if args.samples <= 0 or args.max_mib <= 0:
        parser.error("Samples and maximum size must be positive")
    output = args.output.resolve()
    if not output.is_relative_to((APP / "tmp").resolve()):
        parser.error("Output must be inside apps/tmp")
    output.mkdir(parents=True, exist_ok=True)
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(output / "runtime")
    from star_manager.services import mod_database_assets as assets
    from star_manager.services.mod_database_core import init_db
    from repack_unity3d_lz4 import _parse_bundle
    import UnityPy
    source = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    eligible = source.execute("SELECT * FROM zipmods WHERE scan_status='ok' AND unity3d_uncompressed_count>0 AND item_count>0 AND 1.0*file_size/item_count>10485760 ORDER BY file_size,id").fetchall()
    existing = [row for row in eligible if Path(row["file_path"]).is_file()]
    capped = [row for row in existing if row["file_size"] <= args.max_mib * 1048576]
    rng = random.Random(20261020)
    selected = []
    for bucket in range(args.samples):
        partition = capped[len(capped) * bucket // args.samples:len(capped) * (bucket + 1) // args.samples]
        if partition:
            selected.append(rng.choice(partition))
    # One ineligible real zipmod verifies that mixed selections skip safely.
    control = source.execute("SELECT * FROM zipmods WHERE scan_status='ok' AND unity3d_uncompressed_count=0 AND item_count>0 AND file_size<10485760 ORDER BY id LIMIT 1").fetchone()
    controls = [control] if control is not None and Path(control["file_path"]).is_file() else []
    report = {"date": "2026-10-20", "python": sys.version, "platform": platform.platform(),
              "unitypy": UnityPy.__version__, "cpu_count": os.cpu_count(),
              "eligible_count": len(eligible), "existing_count": len(existing),
              "capped_count": len(capped), "max_mib": args.max_mib, "seed": 20261020,
              "selected": [dict(row) for row in selected], "controls": [dict(row) for row in controls],
              "cache_mode": "cold generated thumbnails; copied cache files are retained only as isolated fixtures",
              "memory_measurement": "20ms sampler: psutil or Windows native fallback; null means unavailable", "variants": {}}
    if not selected:
        raise RuntimeError("No eligible samples")
    source_hashes = {row["id"]: digest_file(Path(row["file_path"])) for row in selected + controls}
    source_stats = {row["id"]: [Path(row["file_path"]).stat().st_size, Path(row["file_path"]).stat().st_mtime_ns] for row in selected + controls}
    inventories = {}
    for row in selected:
        targets = {item[0] for item in source.execute("SELECT member_path FROM zipmod_unity3d_dependencies WHERE zipmod_id=? AND compression='none' AND read_status='readable'", (row["id"],))}
        inventories[row["id"]] = member_inventory(Path(row["file_path"]), _parse_bundle, targets)
    save_json(output / "selection.json", report)
    for variant in args.variants:
        root = output / variant
        db = prepare_variant(source, selected + controls, root, init_db)
        # Keep the historical baseline fixed even when production defaults change.
        compress = (assets._compress_unity_lzma if variant == "production"
                    else encoder(8 * 1024 * 1024 if variant == "baseline" else 128 * 1024, variant == "fast_hc4"))
        print(f"START {variant}: {len(selected)} eligible + {len(controls)} control", flush=True)
        # This historical encoder comparison intentionally remains serial.
        with patch.object(assets, "_unity_lzma_worker_count", return_value=1):
            result = measure(assets, db, root, [row["id"] for row in selected + controls], compress)
        result["encoder"] = {"dictionary_bytes": struct.unpack_from("<I", compress(b""), 1)[0],
                             "mode": "FAST" if variant == "fast_hc4" else "NORMAL",
                             "match_finder": "HC4" if variant == "fast_hc4" else "BT4",
                             "nice_len": 32 if variant == "fast_hc4" else 123}
        checks = []
        with sqlite3.connect(db) as check_db:
            check_db.row_factory = sqlite3.Row
            for row in selected:
                target = root / "game" / "mods" / f"{row['id']}.zipmod"
                original = inventories[row["id"]]
                targets = {name for name, info in original.items() if "unity" in info}
                current = member_inventory(target, _parse_bundle, targets)
                unchanged = all(current.get(name, {}).get("sha256") == info["sha256"] for name, info in original.items() if name not in targets)
                payload_ok = all(all(current[name]["unity"][key] == original[name]["unity"][key] for key in ["payload_sha256", "directory_sha256", "data_hash"]) for name in targets)
                indexed = dict(check_db.execute("SELECT item_count,unity3d_uncompressed_count,unity3d_lzma_count,scan_status,file_size FROM zipmods WHERE id=?", (row["id"],)).fetchone())
                checks.append({"id": row["id"], "same_members": set(original) == set(current),
                               "unchanged_members_identical": unchanged, "unity_payload_and_nodes_identical": payload_ok,
                               "index": indexed, "output_bytes": target.stat().st_size,
                               "members": {name: info for name, info in current.items() if name in targets}})
        result["verification"] = checks
        result["control_unchanged"] = all(digest_file(root / "game/mods" / f"{row['id']}.zipmod") == source_hashes[row["id"]] for row in controls)
        report["variants"][variant] = result
        save_json(output / "results.json", report)
        print(f"DONE {variant}: {result['wall_s']:.3f}s, saved={result['result'].get('total_size_delta')}", flush=True)
    report["originals_unchanged"] = all(
        digest_file(Path(row["file_path"])) == source_hashes[row["id"]]
        and [Path(row["file_path"]).stat().st_size, Path(row["file_path"]).stat().st_mtime_ns] == source_stats[row["id"]]
        for row in selected + controls)
    report["source_sha256"] = source_hashes
    save_json(output / "results.json", report)
    source.close()
    print(json.dumps({"output": str(output), "originals_unchanged": report["originals_unchanged"],
                      "variants": {key: {"wall_s": value["wall_s"], "result": value["result"]} for key, value in report["variants"].items()}}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
