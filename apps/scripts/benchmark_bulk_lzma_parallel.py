"""Validate bounded block encoding through complete tasks on disposable copies.

Each run uses a new Python process, archive copies and SQLite database. Source
archives are read only. Timing excludes fixture preparation and external audits.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import platform
import sqlite3
import statistics
import subprocess
import sys
import threading
from unittest.mock import patch
import zipfile

from benchmark_bulk_unity3d_repack import (
    APP, digest_file, measure, member_inventory, prepare_variant, save_json,
)


def run_child(args):
    root = args.child.resolve()
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(root / "runtime")
    from star_manager.services import mod_database_assets as assets
    from star_manager.services.mod_database_core import init_db
    from repack_unity3d_lz4 import _parse_bundle
    import UnityPy

    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    selected, controls = selection["selected"], selection["controls"]
    rows = selected + controls
    before = {row["id"]: digest_file(Path(row["file_path"])) for row in rows}
    source_stats = {row["id"]: (Path(row["file_path"]).stat().st_size,
                    Path(row["file_path"]).stat().st_mtime_ns) for row in rows}
    if "source_sha256" in selection:
        assert all(before[row["id"]] == selection["source_sha256"][str(row["id"])] for row in rows)
    with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        db = prepare_variant(source, rows, root, init_db)
        targets = {row["id"]: {item[0] for item in source.execute(
            "SELECT member_path FROM zipmod_unity3d_dependencies WHERE zipmod_id=? AND compression='none' AND read_status='readable'",
            (row["id"],))} for row in selected}

    outstanding = 0
    max_outstanding = 0
    count_lock = threading.Lock()
    class TrackedResult:
        def __init__(self, future):
            self.future = future
        def result(self):
            nonlocal outstanding
            try:
                return self.future.result()
            finally:
                with count_lock:
                    outstanding -= 1
        def cancel(self):
            return self.future.cancel()
    class TrackedPool(ThreadPoolExecutor):
        def submit(self, fn, *a, **kw):
            nonlocal outstanding, max_outstanding
            future = super().submit(fn, *a, **kw)
            with count_lock:
                outstanding += 1
                max_outstanding = max(max_outstanding, outstanding)
            return TrackedResult(future)

    ids = [row["id"] for row in rows]
    compress = assets._compress_unity_lzma
    native = None
    if args.encoder == "aocl":
        from aocl_lzma_trial import AoclEncoder
        native = AoclEncoder(args.aocl_dll)
        compress = native
    with patch.object(assets, "_unity_lzma_worker_count", return_value=args.workers), \
         patch.object(assets, "ThreadPoolExecutor", TrackedPool):
        report = measure(assets, db, root, ids, compress)
    report["encoder"] = args.encoder
    if native:
        report["native_encoder"] = native.metadata()
    report.update({"workers": args.workers, "pid": os.getpid(),
        "cpu_count": os.cpu_count(), "python": sys.version, "platform": platform.platform(),
        "max_submitted_unconsumed_blocks": max_outstanding,
        "default_workers": assets._unity_lzma_worker_count(), "unitypy": UnityPy.__version__})
    assert report["memory_method"] is not None, "Memory measurement unavailable"
    assert max_outstanding <= 2 * args.workers
    assert outstanding == 0
    assert not any(t.name.startswith("unity-lzma") for t in threading.enumerate())
    result = report["result"]
    assert result["status"] == "success", result
    assert result["repaired_count"] == len(selected) and result["skipped_count"] == len(controls)
    assert result["failure_count"] == result["partial_count"] == result["recovery_pending_count"] == 0
    save_json(root / "results.json", report)

    def object_signature(data):
        env = UnityPy.load(data)
        return sorted((str(obj.path_id), str(obj.type)) for obj in env.objects), sorted(env.container), len(env.assets)

    checks = []
    unity_checks = 0
    with closing(sqlite3.connect(db)) as check_db:
        check_db.row_factory = sqlite3.Row
        for row in selected:
            target = root / "game/mods" / f"{row['id']}.zipmod"
            names = targets[row["id"]]
            original = member_inventory(Path(row["file_path"]), _parse_bundle, names)
            current = member_inventory(target, _parse_bundle, names)
            assert set(current) == set(original)
            assert all(current[name]["sha256"] == info["sha256"] for name, info in original.items() if name not in names)
            assert all(all(current[name]["unity"][key] == original[name]["unity"][key]
                for key in ("payload_sha256", "directory_sha256", "data_hash")) for name in names)
            with zipfile.ZipFile(row["file_path"]) as a, zipfile.ZipFile(target) as b:
                for name in names:
                    assert object_signature(a.read(name)) == object_signature(b.read(name))
                    unity_checks += 1
            indexed = dict(check_db.execute(
                "SELECT item_count,unity3d_uncompressed_count,unity3d_lzma_count,scan_status,file_size FROM zipmods WHERE id=?",
                (row["id"],)).fetchone())
            assert indexed["item_count"] == row["item_count"]
            assert indexed["unity3d_uncompressed_count"] == 0 and indexed["scan_status"] == "ok"
            assert indexed["unity3d_lzma_count"] >= len(names)
            assert indexed["file_size"] == target.stat().st_size
            checks.append({"id": row["id"], "index": indexed, "output_bytes": target.stat().st_size,
                "members": {name: info for name, info in current.items() if name in names},
                "crc_members_payload_directory_other_members_ok": True})
        assert check_db.execute("SELECT COUNT(*) FROM unity3d_repack_recovery").fetchone()[0] == 0
    report["verification"] = checks
    report["unitypy_checks_passed"] = unity_checks
    report["control_unchanged"] = all(digest_file(root / "game/mods" / f"{row['id']}.zipmod") == before[row["id"]] for row in controls)
    hashes = {row["id"]: digest_file(root / "game/mods" / f"{row['id']}.zipmod") for row in rows}
    repeat = assets.bulk_repack_zipmods_unity3d_lzma(ids, db_path=db, thumbnail_dir=root / "thumbnails")
    assert repeat["repacked_file_count"] == 0 and repeat["skipped_count"] == len(rows)
    report["repeat_archives_unchanged"] = all(digest_file(root / "game/mods" / f"{row['id']}.zipmod") == hashes[row["id"]] for row in rows)
    report["repeat_result"] = repeat
    report["originals_unchanged"] = all(digest_file(Path(row["file_path"])) == before[row["id"]]
        and (Path(row["file_path"]).stat().st_size, Path(row["file_path"]).stat().st_mtime_ns) == source_stats[row["id"]] for row in rows)
    assert report["control_unchanged"] and report["repeat_archives_unchanged"] and report["originals_unchanged"]
    save_json(root / "results.json", report)
    print(json.dumps({"run": root.name, "wall_s": report["wall_s"],
        "peak_rss_mib": report["peak_rss_bytes"] / 1048576,
        "peak_private_mib": report["peak_private_bytes"] / 1048576,
        "block_encode_wall_s": sum(row.get("block_encode_wall_s", 0) for row in report["rows"]),
        "unitypy_checks": unity_checks, "max_inflight": max_outstanding, "all_passed": True}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=APP / "tmp/bulk_unity3d_small_dictionary_20261020/results.json")
    parser.add_argument("--db", type=Path, default=APP / "backend/runtime/star_manager.sqlite")
    parser.add_argument("--output", type=Path, default=APP / "tmp/bulk_lzma_parallel_20261020")
    parser.add_argument("--rounds", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--child", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 4))
    parser.add_argument("--encoder", choices=("liblzma", "aocl"), default="liblzma")
    parser.add_argument("--aocl-dll", type=Path)
    args = parser.parse_args()
    root = (args.child or args.output).resolve()
    if not root.is_relative_to((APP / "tmp").resolve()):
        parser.error("Output must be inside apps/tmp")
    if args.child:
        if args.workers is None:
            parser.error("Child requires --workers")
        if args.encoder == "aocl" and not args.aocl_dll:
            parser.error("AOCL child requires --aocl-dll")
        run_child(args)
        return
    if args.encoder != "liblzma":
        parser.error("Use benchmark_aocl_lzma.py for cross-encoder comparisons")
    root.mkdir(parents=True, exist_ok=False)
    report = {"selection": str(args.selection.resolve()), "rounds": args.rounds,
        "memory_notes": "Each task runs in a fresh process; 20ms working set/private byte sampler covers task only, audits outside timer",
        "runs": {}}
    for round_index, order in enumerate(((1, 2, 4), (4, 2, 1), (2, 1, 4))[:args.rounds], 1):
        for workers in order:
            name = f"round{round_index}_workers{workers}"
            print(f"START {name}", flush=True)
            subprocess.run([sys.executable, str(Path(__file__).resolve()),
                "--selection", str(args.selection.resolve()), "--db", str(args.db.resolve()),
                "--child", str(root / name), "--workers", str(workers)], check=True)
            report["runs"][name] = json.loads((root / name / "results.json").read_text(encoding="utf-8"))
            save_json(root / "results.json", report)
    first = next(iter(report["runs"].values()))
    reference = {row["id"]: {name: member["sha256"] for name, member in row["members"].items()} for row in first["verification"]}
    assert all({row["id"]: {name: member["sha256"] for name, member in row["members"].items()} for row in run["verification"]} == reference for run in report["runs"].values())
    report["all_compressed_members_identical"] = True
    report["summary"] = {}
    for workers in (1, 2, 4):
        runs = [run for run in report["runs"].values() if run["workers"] == workers]
        report["summary"][str(workers)] = {
            "wall_s": [run["wall_s"] for run in runs],
            "median_wall_s": statistics.median(run["wall_s"] for run in runs),
            "median_block_encode_wall_s": statistics.median(sum(row.get("block_encode_wall_s", 0) for row in run["rows"]) for run in runs),
            "peak_rss_mib": [run["peak_rss_bytes"] / 1048576 for run in runs],
            "peak_private_mib": [run["peak_private_bytes"] / 1048576 for run in runs],
            "output_bytes": [sum(row["output_bytes"] for row in run["verification"]) for run in runs]}
    save_json(root / "results.json", report)
    print(json.dumps(report["summary"], indent=2), flush=True)


if __name__ == "__main__":
    main()
