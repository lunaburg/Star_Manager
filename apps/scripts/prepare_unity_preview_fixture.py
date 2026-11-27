"""Seed real item records into an isolated packaging regression database."""
import argparse
import sqlite3
from pathlib import Path

from star_manager.services.mod_database_core import init_db

parser = argparse.ArgumentParser()
parser.add_argument("output", type=Path)
parser.add_argument("--item", type=int, action="append")
args = parser.parse_args()
source_path = Path(__file__).resolve().parents[1] / "backend/runtime/star_manager.sqlite"
args.output.parent.mkdir(parents=True, exist_ok=True)
with sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True) as source, sqlite3.connect(args.output) as target:
    source.row_factory = sqlite3.Row
    target.row_factory = sqlite3.Row
    init_db(target)
    ids = args.item or [2, 38821, 38819, 29326]
    placeholders = ",".join("?" for _ in ids)
    items = source.execute(f"SELECT * FROM mod_items WHERE id IN ({placeholders})", ids).fetchall()
    if {item["id"] for item in items} != set(ids):
        raise RuntimeError("Expected local preview samples are unavailable")
    mods = source.execute(f"SELECT * FROM zipmods WHERE id IN (SELECT zipmod_id FROM mod_items WHERE id IN ({placeholders}))", ids).fetchall()
    for table, rows in (("zipmods", mods), ("mod_items", items)):
        columns = {row[1] for row in target.execute(f"PRAGMA table_info({table})")}
        for row in rows:
            names = [name for name in row.keys() if name in columns]
            target.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({','.join('?' for _ in names)})", [row[name] for name in names])
print(args.output)
