from __future__ import annotations

import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from functools import lru_cache
from pathlib import Path

from star_manager.services.mod_database_assets import ZIPMOD_MEMBER_READ_ERRORS, uncensor_entries_from_manifest


@lru_cache(maxsize=256)
def read_uncensor_entries(path: Path, size: int, modified_ns: int, changed_ns: int) -> tuple:
    # The file signature invalidates cached manifests after a zipmod replacement.
    try:
        with zipfile.ZipFile(path) as archive, archive.open("manifest.xml") as manifest:
            root = ET.parse(manifest).getroot()
    except (*ZIPMOD_MEMBER_READ_ERRORS, ET.ParseError):
        return ()

    package_guid = (root.findtext("guid") or "").strip().casefold()
    return tuple(
        (package_guid, entry["role"], entry["guid"].casefold(), entry["name"])
        for entry in uncensor_entries_from_manifest(root)
    )


def load_uncensor_providers(conn: sqlite3.Connection) -> dict:
    # Older indexes already get their mod type data through the normal database rebuild.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(zipmods)")}
    if "mod_types_json" not in columns:
        return {}

    providers = {}
    ambiguous = set()
    for row in conn.execute(
        """
        SELECT id, guid, name, author, version, file_name, file_path
        FROM zipmods
        WHERE scan_status != 'stale' AND instr(mod_types_json, '"uncensor"') > 0
        ORDER BY id
        """
    ):
        path = Path(row["file_path"])
        try:
            stat = path.stat()
        except OSError:
            continue
        zipmod = {"id": row["id"], "guid": row["guid"], "name": row["name"] or row["file_name"],
                  "author": row["author"], "version": row["version"]}
        package_guid = row["guid"].strip().casefold()
        for declared_package, role, guid, name in read_uncensor_entries(
            path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
        ):
            if declared_package != package_guid:
                continue
            key = (role, guid)
            if key in providers and providers[key][0]["id"] != zipmod["id"]:
                ambiguous.add(key)
            providers.setdefault(key, (zipmod, name))
    for key in ambiguous:
        del providers[key]
    return providers
