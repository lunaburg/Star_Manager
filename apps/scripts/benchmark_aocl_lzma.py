"""Compare AOCL ST with current liblzma on isolated copies and real blocks."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import lzma
import os
from pathlib import Path
import random
import sqlite3
import statistics
import subprocess
import sys
import time
import zipfile

from benchmark_bulk_unity3d_repack import APP, save_json
from aocl_lzma_trial import AoclEncoder


def decode(data, encoded):
    assert encoded[:5] == b"\x5d\x00\x00\x02\x00"
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[{
        "id": lzma.FILTER_LZMA1, "dict_size": 131072, "lc": 3, "lp": 0, "pb": 2}])
    assert decoder.decompress(encoded[5:]) == data
    assert decoder.eof and not decoder.unused_data, "EOS or trailing bytes failure"


def screen(args, root):
    from star_manager.services.mod_database_assets import _compress_unity_lzma
    from repack_unity3d_lz4 import _parse_bundle
    native = AoclEncoder(args.aocl_dll)
    rng = random.Random(20261020)
    cases = [b""]
    for size in [1, 2, 5, 17, 127, 4096, 131071, 131072, 131073, 262151]:
        cases += [rng.randbytes(size), (b"abc123\x00" * (size // 7 + 1))[:size], bytes(size)]
    reference = [native(data) for data in cases]
    for data, encoded in zip(cases, reference):
        decode(data, encoded)
    with ThreadPoolExecutor(max_workers=4) as executor:
        threaded = list(executor.map(native, cases * 8))
    assert threaded == reference * 8
    for data, encoded in zip(cases * 8, threaded):
        decode(data, encoded)
    smoke = {"edge_cases": len(cases), "threaded_cases": len(threaded),
             "properties_eos_roundtrip_determinism": True, "native": native.metadata()}
    save_json(root / "smoke.json", smoke)
    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    payloads, members = [], []
    rng = random.Random(20261020)
    with sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        for row in selection["selected"]:
            targets = conn.execute("SELECT member_path FROM zipmod_unity3d_dependencies WHERE zipmod_id=? AND compression='none' AND read_status='readable'", (row["id"],)).fetchall()
            with zipfile.ZipFile(row["file_path"]) as archive:
                for (name,) in targets:
                    _, _, _, payload = _parse_bundle(archive.read(name))
                    count = (len(payload) + 131071) // 131072
                    indexes = sorted(rng.sample(range(count), min(16, count)))
                    payloads.extend(payload[i * 131072:(i + 1) * 131072] for i in indexes)
                    members.append({"id": row["id"], "member": name, "blocks": indexes})
    assert payloads
    _compress_unity_lzma(payloads[0]); native(payloads[0])
    trials, signatures = [], {}
    for round_index, order in enumerate((
        (("liblzma", 1), ("aocl", 1), ("liblzma", 4), ("aocl", 4)),
        (("aocl", 4), ("liblzma", 4), ("aocl", 1), ("liblzma", 1)),
        (("liblzma", 4), ("aocl", 4), ("liblzma", 1), ("aocl", 1))), 1):
        for name, workers in order:
            encoder = native if name == "aocl" else _compress_unity_lzma
            started = time.perf_counter()
            if workers == 1:
                encoded = list(map(encoder, payloads))
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    encoded = list(pool.map(encoder, payloads))
            elapsed = time.perf_counter() - started
            signature = hashlib.sha256(b"".join(encoded)).hexdigest()
            assert signature == signatures.setdefault(name, signature)
            for data, output in zip(payloads, encoded):
                decode(data, output)
            row = {"round": round_index, "encoder": name, "workers": workers,
                   "seconds": elapsed, "output_bytes": sum(map(len, encoded)), "sha256": signature}
            trials.append(row); print(json.dumps(row), flush=True)
    result = {"input_bytes": sum(map(len, payloads)), "block_count": len(payloads),
              "members": members, "trials": trials, "all_roundtrip_eos": True,
              "native": native.metadata(), "summary": {}}
    for name in ("liblzma", "aocl"):
        for workers in (1, 4):
            runs = [r for r in trials if r["encoder"] == name and r["workers"] == workers]
            result["summary"][f"{name}_{workers}"] = {
                "median_s": statistics.median(r["seconds"] for r in runs),
                "output_bytes": runs[0]["output_bytes"]}
    save_json(root / "micro.json", result)
    print(json.dumps(result["summary"]), flush=True)


def full(args, root):
    report = {"date": "2026-10-20", "selection": str(args.selection.resolve()),
              "workers": 4, "rounds": args.rounds, "reverse": args.reverse, "runs": {},
              "timing": "Fresh process each run; task timer excludes fixture creation and external audits",
              "cpu": os.environ.get("PROCESSOR_IDENTIFIER"), "logical_cpus": os.cpu_count()}
    orders = (("liblzma", "aocl"), ("aocl", "liblzma"))
    if args.reverse:
        orders = tuple(reversed(orders))
    for index, order in enumerate(orders[:args.rounds], 1):
        for name in order:
            key = f"round{index}_{name}"
            print(f"START {key}", flush=True)
            command = [sys.executable, str(APP / "scripts/benchmark_bulk_lzma_parallel.py"),
                       "--selection", str(args.selection.resolve()), "--db", str(args.db.resolve()),
                       "--child", str(root / key), "--workers", "4", "--encoder", name]
            if name == "aocl":
                command += ["--aocl-dll", str(args.aocl_dll.resolve())]
            subprocess.run(command, check=True)
            report["runs"][key] = json.loads((root / key / "results.json").read_text(encoding="utf-8"))
            save_json(root / "results.json", report)
    # Within each codec, deterministic compressed bytes; across codecs, decoded
    # payload/directory/data hash equality was checked against originals per run.
    report["summary"] = {}
    for name in ("liblzma", "aocl"):
        runs = [r for r in report["runs"].values() if r["encoder"] == name]
        def signatures(run):
            return {r["id"]: {k: v["sha256"] for k, v in r["members"].items()} for r in run["verification"]}
        assert all(signatures(runs[0]) == signatures(run) for run in runs)
        report["summary"][name] = {
            "wall_s": [r["wall_s"] for r in runs],
            "median_wall_s": statistics.median(r["wall_s"] for r in runs),
            "block_wall_s": [sum(v.get("block_encode_wall_s", 0) for v in r["rows"]) for r in runs],
            "median_block_wall_s": statistics.median(sum(v.get("block_encode_wall_s", 0) for v in r["rows"]) for r in runs),
            "output_bytes": [sum(v["output_bytes"] for v in r["verification"]) for r in runs],
            "peak_rss_mib": [r["peak_rss_bytes"] / 1048576 for r in runs],
            "peak_private_mib": [r["peak_private_bytes"] / 1048576 for r in runs],
            "unitypy_checks": sum(r["unitypy_checks_passed"] for r in runs)}
    save_json(root / "results.json", report)
    print(json.dumps(report["summary"], indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=APP / "tmp/bulk_unity3d_small_dictionary_20261020/results.json")
    parser.add_argument("--db", type=Path, default=APP / "backend/runtime/star_manager.sqlite")
    parser.add_argument("--aocl-dll", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mode", choices=("screen", "full"), required=True)
    parser.add_argument("--rounds", type=int, choices=(1, 2), default=2)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    if not root.is_relative_to((APP / "tmp").resolve()):
        parser.error("Output must be inside apps/tmp")
    if any(os.environ.get(key) for key in ("AOCL_DISABLE_OPT", "AOCL_ENABLE_INSTRUCTIONS")):
        parser.error("Unset AOCL dispatch overrides for this experiment")
    root.mkdir(parents=True, exist_ok=False)
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(root / "runtime")
    (screen if args.mode == "screen" else full)(args, root)


if __name__ == "__main__":
    main()
