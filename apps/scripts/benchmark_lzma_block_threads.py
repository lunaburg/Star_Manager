"""Measure independent LZMA1 block encoding without rewriting source archives."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import random
import sqlite3
import statistics
import sys
import time
import zipfile

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "backend"))
sys.path.insert(0, str(APP / "scripts"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=APP / "tmp/bulk_unity3d_small_dictionary_20261020/selection.json")
    parser.add_argument("--output", type=Path, default=APP / "tmp/lzma_block_threads_20261020.json")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to((APP / "tmp").resolve()):
        parser.error("Output must be inside apps/tmp")
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(args.output.parent / "lzma_threads_runtime")
    from star_manager.services.mod_database_assets import _compress_unity_lzma, _decompress_unity_block_info
    from repack_unity3d_lz4 import _parse_bundle
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    payloads, members = [], []
    rng = random.Random(20261020)
    with sqlite3.connect((APP / "backend/runtime/star_manager.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as conn:
        for row in selection["selected"]:
            targets = conn.execute("SELECT member_path FROM zipmod_unity3d_dependencies WHERE zipmod_id=? AND compression='none' AND read_status='readable'", (row["id"],)).fetchall()
            with zipfile.ZipFile(row["file_path"]) as archive:
                for (name,) in targets:
                    _, _, _, payload = _parse_bundle(archive.read(name))
                    count = (len(payload) + 131071) // 131072
                    indexes = sorted(rng.sample(range(count), min(16, count)))
                    payloads.extend(payload[index * 131072:(index + 1) * 131072] for index in indexes)
                    members.append({"id": row["id"], "member": name, "blocks": indexes})
    if not payloads:
        raise RuntimeError("No sample blocks found")
    # Warm up native encoder dispatch; never share compressor instances.
    _compress_unity_lzma(payloads[0])
    baseline = None
    trials = []
    for order in [(1, 2, 4), (4, 1, 2), (2, 4, 1)]:
        for workers in order:
            started = time.perf_counter()
            if workers == 1:
                encoded = list(map(_compress_unity_lzma, payloads))
            else:
                with ThreadPoolExecutor(max_workers=workers) as executor:
                    encoded = list(executor.map(_compress_unity_lzma, payloads))
            elapsed = time.perf_counter() - started
            signature = hashlib.sha256(b"".join(encoded)).hexdigest()
            if baseline is None:
                baseline = signature
            if signature != baseline:
                raise AssertionError("Threaded outputs differ from serial outputs")
            # Correctness checks are outside the encoding timer.
            if not all(_decompress_unity_block_info(output, 1, len(data)) == data for data, output in zip(payloads, encoded)):
                raise AssertionError("Decoded payload differs")
            trial = {"workers": workers, "seconds": elapsed, "output_bytes": sum(map(len, encoded)), "sha256": signature}
            trials.append(trial)
            print(json.dumps(trial), flush=True)
    report = {"date": "2026-10-20", "python": sys.version, "cpu_count": os.cpu_count(),
              "block_count": len(payloads), "input_bytes": sum(map(len, payloads)),
              "members": members, "trials": trials, "all_outputs_identical": True,
              "all_blocks_roundtrip": True,
              "median_seconds": {str(n): statistics.median(row["seconds"] for row in trials if row["workers"] == n) for n in [1, 2, 4]},
              "scope": "In-memory encoding only; excludes ZIP IO, validation, database, GUI, memory-bound scheduling and native initialization outside encoding calls"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key not in ["members", "trials"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
