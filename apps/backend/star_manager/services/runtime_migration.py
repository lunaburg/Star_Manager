"""Rebase cache paths in an imported runtime before any worker opens SQLite."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from star_manager.core.runtime_paths import runtime_root


def finish_runtime_import(root: Path | None = None) -> None:
    root = root or runtime_root()
    marker = root / "legacy-runtime.json"
    if not marker.is_file():
        return
    record = json.loads(marker.read_text(encoding="utf-8"))
    if record.get("pathsRebased"):
        return
    source = str(record["source"]).replace("\\", "/").rstrip("/") + "/"
    destination = str(root.resolve())
    with closing(sqlite3.connect(root / "star_manager.sqlite")) as conn, conn:
        # These fields contain manager-owned paths. Game/card/mod source paths
        # and recovery payloads are deliberately left intact.
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, column in (
            ("mod_items", "thumbnail_cache_path"),
            ("builtin_items", "thumbnail_cache_path"),
            ("character_cards", "preview_cache_path"),
            ("database_metadata", "value"),
        ):
            if table not in tables:
                continue
            columns = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
            if column not in columns:
                continue
            for rowid, value in conn.execute(f'SELECT rowid, "{column}" FROM "{table}"').fetchall():
                normalized = str(value or "").replace("\\", "/")
                if normalized.lower().startswith(source.lower()):
                    rebased = str(Path(destination) / normalized[len(source):])
                    conn.execute(f'UPDATE "{table}" SET "{column}"=? WHERE rowid=?', (rebased, rowid))
    record["pathsRebased"] = True
    temporary = marker.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    temporary.replace(marker)
