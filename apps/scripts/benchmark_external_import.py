"""Compare import indexing with a full incremental scan using isolated tiny zipmods.

This measures library-scan/write overhead, not real Unity3D decoding or card work.
No installed game files or runtime database are used.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import zipfile
from contextlib import closing
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from star_manager.services import mod_database, mod_database_assets


def write_mod(path: Path, guid: str) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.xml", f"<manifest><guid>{guid}</guid><author>Test</author></manifest>")
        archive.writestr("abdata/list/test.csv", "0\n0\nTest\nID,Kind,Name,MainAB,MainData\n1,240,Test,0,0\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library-size", type=int, default=1000)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    if args.library_size < 1 or args.rounds < 1:
        parser.error("library-size and rounds must be positive")
    with TemporaryDirectory(prefix="star-manager-import-benchmark-") as directory:
        root = Path(directory)
        game = root / "game"
        mods = game / "mods"
        mods.mkdir(parents=True)
        for index in range(args.library_size):
            write_mod(mods / f"{index}.zipmod", f"test.{index}")
        database = root / "seed.sqlite"
        thumbs = root / "thumbs"
        with patch.object(mod_database_assets, "THUMBNAIL_PROFILE_DETAILED_PATH", root / "profile.jsonl"):
            mod_database.build_database(game, database, thumbs, mode="full")
            target = mods / "imported.zipmod"
            write_mod(target, "test.imported")
            timings: dict[str, list[float]] = {"incremental_scan_ms": [], "targeted_index_ms": []}
            for round_number in range(args.rounds):
                for label in timings:
                    snapshot = root / f"{label}-{round_number}.sqlite"
                    with closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(snapshot)) as destination:
                        source.backup(destination)
                    started = perf_counter()
                    if label == "incremental_scan_ms":
                        mod_database.build_database(game, snapshot, thumbs, mode="incremental")
                    else:
                        mod_database.index_imported_zipmods(game, snapshot, thumbs, [target])
                    timings[label].append(round((perf_counter() - started) * 1000, 2))
                    with closing(sqlite3.connect(snapshot)) as connection:
                        assert connection.execute("SELECT COUNT(*) FROM zipmods").fetchone()[0] == args.library_size + 1
                        assert connection.execute("SELECT COUNT(*) FROM mod_items").fetchone()[0] == args.library_size + 1
        medians = {label: round(median(values), 2) for label, values in timings.items()}
        print(json.dumps({
            "library_size": args.library_size, "imported_zipmods": 1,
            "rounds": args.rounds, "samples_ms": timings, "median_ms": medians,
            "scope": "Synthetic tiny ZIPs; excludes real Unity3D decoding and card updates",
        }, indent=2))


if __name__ == "__main__":
    main()
