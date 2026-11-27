"""Recheck reliability using real mod copies from a prior benchmark selection."""
from __future__ import annotations

from contextlib import closing
import argparse
import json
import os
from pathlib import Path
import sqlite3
from unittest.mock import patch

from benchmark_bulk_unity3d_repack import APP, digest_file, prepare_variant, save_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", type=Path, default=APP / "tmp/bulk_unity3d_repack_20261020_v2/results.json")
    parser.add_argument("--output", type=Path, default=APP / "tmp/bulk_unity3d_repack_reliability_20261020")
    args = parser.parse_args()
    root = args.output.resolve()
    if not root.is_relative_to((APP / "tmp").resolve()):
        parser.error("Output must be inside apps/tmp")
    root.mkdir(parents=True, exist_ok=False)
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(root / "runtime")
    from star_manager.services import mod_database_assets as assets
    from star_manager.services.mod_database_core import init_db

    selection = json.loads(args.selection.read_text(encoding="utf-8"))
    small = min(selection["selected"], key=lambda row: row["file_size"])
    two = next(row for row in selection["selected"] if row["unity3d_uncompressed_count"] == 2)
    control = selection["controls"][0]
    selected = [small, two, control]
    before = {row["id"]: digest_file(Path(row["file_path"])) for row in selected}
    report = {}
    with closing(sqlite3.connect((APP / "backend/runtime/star_manager.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        folder = root / "index_failure"
        db = prepare_variant(source, [small, control], folder, init_db)
        events = []
        with patch.object(assets, "_replace_mod_items", side_effect=sqlite3.OperationalError("injected index failure")):
            failure = assets.bulk_repack_zipmods_unity3d_lzma([small["id"], control["id"], 999999999], db_path=db,
                thumbnail_dir=folder / "thumbnails", progress_callback=lambda *event: events.append(event))
        assert failure["status"] == "failed" and failure["failure_count"] == 2 and len(events) == 3
        assert failure["recovery_pending_count"] == 1
        path = folder / "game/mods" / f"{small['id']}.zipmod"
        compressed_hash = digest_file(path)
        with patch.object(assets, "repack_unity3d_lzma_bytes", side_effect=AssertionError("recovery cannot recompress")):
            recovered = assets.repair_zipmod_unity3d_lzma(small["id"], db_path=db, thumbnail_dir=folder / "thumbnails")
        assert recovered["status"] == "recovered" and recovered["index_updated"]
        assert not recovered["file_replaced"]
        assert digest_file(path) == compressed_hash
        with closing(sqlite3.connect(db)) as check:
            assert check.execute("SELECT file_size FROM zipmods WHERE id=?", (small["id"],)).fetchone()[0] == path.stat().st_size
            assert check.execute("SELECT COUNT(*) FROM unity3d_repack_recovery").fetchone()[0] == 0
        report["index_failure_and_recovery"] = {"failure": failure, "recovered": recovered, "progress": events, "recovery_did_not_rewrite": True}
        save_json(root / "results.json", report)
        print("PASS real archive: batch continued after index failure; index-only recovery", flush=True)

        folder = root / "partial"
        db = prepare_variant(source, [two], folder, init_db)
        original = assets.repack_unity3d_lzma_bytes
        calls = []
        def reject_first(data):
            calls.append(len(data))
            if len(calls) == 1:
                raise ValueError("injected unsupported member")
            return original(data)
        with patch.object(assets, "repack_unity3d_lzma_bytes", reject_first):
            partial = assets.bulk_repack_zipmods_unity3d_lzma([two["id"]], db_path=db, thumbnail_dir=folder / "thumbnails")
        assert partial["status"] == "partial" and partial["partial_count"] == 1 and partial["repaired_count"] == 0
        assert partial["member_skipped_count"] == 1 and partial["partial"][0]["unresolved_count"] == 1
        report["partial_member"] = partial
        save_json(root / "results.json", report)
        print("PASS real archive: partial member error retained in task result", flush=True)

        folder = root / "replace_failure"
        db = prepare_variant(source, [small], folder, init_db)
        path = folder / "game/mods" / f"{small['id']}.zipmod"
        replace = Path.replace
        def deny(source_path, target):
            if Path(target).resolve() == path.resolve():
                raise PermissionError("injected sharing violation")
            return replace(source_path, target)
        with patch.object(Path, "replace", deny):
            failure = assets.bulk_repack_zipmods_unity3d_lzma([small["id"]], db_path=db, thumbnail_dir=folder / "thumbnails")
        assert failure["status"] == "failed" and not failure["failures"][0]["file_replaced"]
        assert "size_after" not in failure["failures"][0]
        assert failure["total_size_delta"] == 0
        assert digest_file(path) == before[small["id"]]
        assert list(path.parent.glob("*.zipmod")) == [path]
        report["replace_failure"] = {"failure": failure, "original_copy_unchanged": True, "temporary_archive_removed": True}
        report["originals_unchanged"] = all(digest_file(Path(row["file_path"])) == before[row["id"]] for row in selected)
        assert report["originals_unchanged"]
        save_json(root / "results.json", report)
        print("PASS real archive: replace failure preserves original copy; game originals unchanged", flush=True)
    print(str(root / "results.json"))


if __name__ == "__main__":
    main()
