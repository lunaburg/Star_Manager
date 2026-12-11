from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from star_manager.core.runtime_paths import runtime_root
from star_manager.services.mod_database_core import utc_now


DEFAULT_REMOTE_INDEX_PATH = runtime_root() / "remote" / "remote_zipmod_index.sqlite"


def normalize_guid(value: object) -> str:
    return str(value or "").strip().casefold()


@dataclass(frozen=True)
class InstalledMod:
    id: int
    path: Path


def installed_mod_versions(game_dir: str, guids: set[str], db_path: Path) -> dict[tuple[str, str], InstalledMod]:
    if not game_dir or not guids or not db_path.is_file():
        return {}
    mods_dir = (Path(game_dir).resolve() / "mods").resolve()
    installed = {}
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        rows = connection.execute("SELECT id, guid, version, file_path FROM zipmods WHERE scan_status = 'ok'")
        for zipmod_id, guid, version, path_str in rows:
            key = normalize_guid(guid)
            if key not in guids:
                continue
            path = Path(path_str).resolve()
            if path.is_relative_to(mods_dir) and path.is_file():
                installed[(key, version)] = InstalledMod(zipmod_id, path)
    return installed


def cloud_installation_status(entries: list[dict], game_dir: str, db_path: Path) -> list[dict]:
    guid_keys = [normalize_guid(entry["guid"]) for entry in entries]
    installed = installed_mod_versions(game_dir, set(guid_keys), db_path)
    local_versions = {}
    for guid, version in installed:
        local_versions.setdefault(guid, version)
    results = []
    for entry, guid in zip(entries, guid_keys):
        local = installed.get((guid, entry["version"]))
        results.append({
            **entry,
            "installed": local is not None,
            "local_zipmod_id": local.id if local else None,
            "conflicting_version": None if local else local_versions.get(guid),
        })
    return results


def _remote_index_connection(index_path: Path) -> sqlite3.Connection:
    resolved = index_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Remote mod index not found: {resolved}")
    connection = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def refresh_zipmod_visibility(
    conn: sqlite3.Connection,
    index_path: Path | None = None,
    *,
    zipmod_id: int | None = None,
) -> dict[str, object]:
    """Compare manifest GUIDs with the read-only remote catalog."""
    where = "scan_status != 'stale'"
    params: tuple = ()
    if zipmod_id is not None:
        where += " AND id = ?"
        params = (zipmod_id,)
    rows = conn.execute(
        f"SELECT id, guid, visibility FROM zipmods WHERE {where}", params
    ).fetchall()
    remote = None
    try:
        remote = _remote_index_connection(
            DEFAULT_REMOTE_INDEX_PATH if index_path is None else index_path
        )
        sql = (
            "SELECT guid_norm FROM remote_zipmods "
            "WHERE present = 1 AND manifest_status = 'ok'"
        )
        remote_params: tuple = ()
        if zipmod_id is not None:
            sql += " AND guid_norm = ?"
            remote_params = (normalize_guid(rows[0]["guid"]) if rows else "",)
        remote_guids = {
            normalize_guid(row["guid_norm"])
            for row in remote.execute(sql, remote_params)
            if normalize_guid(row["guid_norm"])
        }
    except (OSError, sqlite3.Error) as error:
        # An unavailable catalog is not evidence that a mod is private.
        return {"status": "unavailable", "error": str(error), "updated": 0}
    finally:
        if remote is not None:
            remote.close()

    counts = {"public": 0, "private": 0}
    updates = []
    now = utc_now()
    for row in rows:
        guid = normalize_guid(row["guid"])
        visibility = (
            "public"
            if guid and not guid.startswith("__invalid__:") and guid in remote_guids
            else "private"
        )
        counts[visibility] += 1
        if row["visibility"] != visibility:
            updates.append((visibility, now, row["id"]))
    with conn:
        conn.executemany(
            "UPDATE zipmods SET visibility = ?, updated_at = ? WHERE id = ?",
            updates,
        )
    return {"status": "ok", **counts, "updated": len(updates)}
