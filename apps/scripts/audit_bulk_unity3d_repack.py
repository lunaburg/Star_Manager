"""Audit completed recompression copies and inject failures only in new copies."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import zipfile
from unittest.mock import patch

from benchmark_bulk_unity3d_repack import APP, digest_file, prepare_variant, save_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_relative_to((APP / "tmp").resolve()):
        parser.error("Audit root must be inside apps/tmp")
    os.environ["STAR_MANAGER_RUNTIME_DIR"] = str(root / "audit_runtime")
    from star_manager.services import mod_database_assets as assets
    from star_manager.services.mod_database_core import init_db
    import UnityPy

    report = json.loads((root / "results.json").read_text(encoding="utf-8"))
    audit = {"repeat_runs": {}, "faults": {}, "unitypy_checks": []}
    def object_signature(data):
        env = UnityPy.load(data)
        return {
            "objects": sorted((str(obj.path_id), str(obj.type)) for obj in env.objects),
            "container_keys": sorted(env.container),
            "assets": len(env.assets),
        }
    # Verify the bundle with a second parser, beyond payload/node byte hashes.
    for row in report["selected"]:
        checks = next(value for value in report["variants"]["baseline"]["verification"] if value["id"] == row["id"])
        with zipfile.ZipFile(row["file_path"]) as source_zip:
            originals = {name: object_signature(source_zip.read(name)) for name in checks["members"]}
        for variant in report["variants"]:
            with zipfile.ZipFile(root / variant / "game/mods" / f"{row['id']}.zipmod") as archive:
                for name, original in originals.items():
                    current = object_signature(archive.read(name))
                    audit["unitypy_checks"].append({"id": row["id"], "variant": variant, "member": name,
                        "same_object_ids_types_containers": current == original, "object_count": len(current["objects"]),
                        "container_count": len(current["container_keys"]), "assets": current["assets"]})
    ids = [row["id"] for row in report["selected"] + report["controls"]]
    for variant in report["variants"]:
        folder = root / variant
        before = {key: digest_file(folder / "game/mods" / f"{key}.zipmod") for key in ids}
        result = assets.bulk_repack_zipmods_unity3d_lzma(
            ids, db_path=folder / "index.sqlite", thumbnail_dir=folder / "thumbnails")
        audit["repeat_runs"][variant] = {
            "result": result,
            "archives_unchanged": all(digest_file(folder / "game/mods" / f"{key}.zipmod") == before[key] for key in ids),
        }
    with sqlite3.connect((APP / "backend/runtime/star_manager.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as source:
        source.row_factory = sqlite3.Row
        # Small eligible copy limits the cost of controlled post-rewrite failure.
        sample = min(report["selected"], key=lambda row: row["file_size"])
        control = report["controls"][0]
        folder = root / "fault_rescan"
        db = prepare_variant(source, [sample, control], folder, init_db)
        path = folder / "game/mods" / f"{sample['id']}.zipmod"
        before = digest_file(path)
        callbacks = []
        with patch.object(assets, "_replace_mod_items", side_effect=sqlite3.OperationalError("injected index write failure")):
            try:
                value = assets.bulk_repack_zipmods_unity3d_lzma(
                    [sample["id"], control["id"], 999999999], db_path=db, thumbnail_dir=folder / "thumbnails",
                    progress_callback=lambda *args: callbacks.append(args))
                failure = {"returned": value}
            except Exception as error:
                failure = {"raised": type(error).__name__, "message": str(error)}
        with sqlite3.connect(db) as check:
            indexed = check.execute("SELECT file_size,unity3d_uncompressed_count FROM zipmods WHERE id=?", (sample["id"],)).fetchone()
        audit["faults"]["rescan_failure"] = {**failure, "archive_changed": digest_file(path) != before,
            "actual_bytes": path.stat().st_size, "indexed_bytes": indexed[0], "indexed_uncompressed": indexed[1],
            "callbacks": callbacks, "later_selected_id": 999999999}

        sample = next(row for row in report["selected"] if row["unity3d_uncompressed_count"] == 2)
        folder = root / "fault_partial"
        db = prepare_variant(source, [sample], folder, init_db)
        original = assets.repack_unity3d_lzma_bytes
        calls = []
        def reject_first(data):
            calls.append(len(data))
            if len(calls) == 1:
                raise ValueError("injected unsupported bundle")
            return original(data)
        with patch.object(assets, "repack_unity3d_lzma_bytes", reject_first):
            result = assets.bulk_repack_zipmods_unity3d_lzma([sample["id"]], db_path=db, thumbnail_dir=folder / "thumbnails")
        with sqlite3.connect(db) as check:
            remaining = check.execute("SELECT unity3d_uncompressed_count,unity3d_lzma_count FROM zipmods WHERE id=?", (sample["id"],)).fetchone()
        audit["faults"]["partial_member_failure"] = {"result": result, "attempted_members": len(calls),
            "remaining_uncompressed": remaining[0], "compressed_members": remaining[1]}

        sample = min(report["selected"], key=lambda row: row["file_size"])
        folder = root / "fault_replace"
        db = prepare_variant(source, [sample, control], folder, init_db)
        path = folder / "game/mods" / f"{sample['id']}.zipmod"
        before = digest_file(path)
        original_replace = Path.replace
        def deny_replace(self, target):
            if Path(target).resolve() == path.resolve():
                raise PermissionError("injected Windows sharing violation")
            return original_replace(self, target)
        with patch.object(Path, "replace", deny_replace):
            result = assets.bulk_repack_zipmods_unity3d_lzma(
                [sample["id"], control["id"], 999999999], db_path=db, thumbnail_dir=folder / "thumbnails")
        audit["faults"]["replace_failure"] = {"result": result, "archive_unchanged": digest_file(path) == before,
            "temporary_zipmods_remaining": [p.name for p in path.parent.glob("*.zipmod") if p != path and p.name != f"{control['id']}.zipmod"]}
    audit["originals_unchanged"] = all(
        digest_file(Path(row["file_path"])) == report["source_sha256"][str(row["id"])]
        for row in report["selected"] + report["controls"])
    save_json(root / "audit.json", audit)
    print(json.dumps({"output": str(root / "audit.json"),
        "originals_unchanged": audit["originals_unchanged"],
        "unitypy_checks": len(audit["unitypy_checks"]),
        "unitypy_all_pass": all(row["same_object_ids_types_containers"] for row in audit["unitypy_checks"]),
        "repeat_runs": {key: {"skipped": value["result"]["skipped_count"], "archives_unchanged": value["archives_unchanged"]}
                        for key, value in audit["repeat_runs"].items()},
        "faults": audit["faults"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
