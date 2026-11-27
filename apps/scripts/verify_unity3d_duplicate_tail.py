"""Verify duplicate-tail repacking on isolated copies of real indexed zipmods."""
from __future__ import annotations

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import zipfile

from benchmark_bulk_unity3d_repack import APP, digest_file, prepare_variant, save_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids", type=int, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    if not root.is_relative_to((APP / "tmp").resolve()):
        parser.error("Output must be inside apps/tmp")
    root.mkdir(parents=True, exist_ok=False)
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(root / "runtime")
    from star_manager.services import mod_database_assets as assets
    from star_manager.services.mod_database_core import init_db
    import UnityPy

    def object_signature(data):
        env = UnityPy.load(data)
        return (sorted((obj.path_id, str(obj.type)) for obj in env.objects),
                sorted(env.container), len(env.assets))

    ids = sorted(set(args.ids))
    with closing(sqlite3.connect((APP / "backend/runtime/star_manager.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        selected = [dict(source.execute("SELECT * FROM zipmods WHERE id=?", (key,)).fetchone()) for key in ids]
        originals = {row["id"]: digest_file(Path(row["file_path"])) for row in selected}
        folder = root / "copies"
        db = prepare_variant(source, selected, folder, init_db)

    result = assets.bulk_repack_zipmods_unity3d_lzma(ids, db_path=db, thumbnail_dir=folder / "thumbnails")
    save_json(root / "results.json", {"result": result, "source_sha256": originals})
    assert result["status"] == "success", result
    assert result["repaired_count"] + result["skipped_count"] == len(ids), result
    skipped_ids = {entry["id"] for entry in result["skipped"]}
    checks = []
    for row in selected:
        path = folder / "game/mods" / f"{row['id']}.zipmod"
        with zipfile.ZipFile(row["file_path"]) as before, zipfile.ZipFile(path) as after:
            assert before.testzip() is None and after.testzip() is None
            assert sorted(before.namelist()) == sorted(after.namelist())
            for entry in before.infolist():
                original, encoded = before.read(entry), after.read(entry.filename)
                if row["id"] in skipped_ids:
                    assert original == encoded, entry.filename
                if not entry.filename.lower().endswith(".unity3d"):
                    assert original == encoded, entry.filename
                    continue
                expected = assets._repack_unityfs_signature(original, allow_duplicate_tail=True)
                assert expected == assets._repack_unityfs_signature(encoded)
                objects = object_signature(original)
                assert objects == object_signature(encoded)
                checks.append({"id": row["id"], "member": entry.filename,
                               "before_bytes": len(original), "after_bytes": len(encoded),
                               "payload_sha256": expected[-1].hex(),
                               "objects": len(objects[0]), "containers": len(objects[1]),
                               "assets": objects[2], "payload_directory_objects_equal": True})
            assert all(entry.compress_type == zipfile.ZIP_STORED for entry in after.infolist())
        print(f"PASS {row['id']}: {row['file_size']} -> {path.stat().st_size} bytes", flush=True)

    hashes = {key: digest_file(folder / "game/mods" / f"{key}.zipmod") for key in ids}
    retry = assets.bulk_repack_zipmods_unity3d_lzma(ids, db_path=db, thumbnail_dir=folder / "thumbnails")
    assert retry["skipped_count"] == len(ids) and not retry["failure_count"], retry
    assert all(digest_file(folder / "game/mods" / f"{key}.zipmod") == hashes[key] for key in ids)
    with closing(sqlite3.connect(db)) as check:
        assert check.execute("SELECT COUNT(*) FROM unity3d_repack_recovery").fetchone()[0] == 0
        for row in selected:
            indexed = check.execute("SELECT item_count,unity3d_uncompressed_count,file_size,scan_status FROM zipmods WHERE id=?", (row["id"],)).fetchone()
            path = folder / "game/mods" / f"{row['id']}.zipmod"
            assert indexed == (row["item_count"], 0, path.stat().st_size, "ok"), indexed
    unchanged = all(digest_file(Path(row["file_path"])) == originals[row["id"]] for row in selected)
    assert unchanged
    save_json(root / "results.json", {"result": result, "checks": checks, "retry": retry,
                                    "source_sha256": originals, "originals_unchanged": unchanged,
                                    "retry_archives_unchanged": True, "index_verified": True})
    print(str(root / "results.json"))


if __name__ == "__main__":
    main()
