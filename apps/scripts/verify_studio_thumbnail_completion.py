"""Verify the production completion service on a SQLite backup, with read-only game access."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from star_manager.services.studio_thumbnails import complete_studio_thumbnails


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / 'index.sqlite'
    if target.exists():
        raise ValueError('Use a new output directory to preserve earlier verification results')
    with sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True) as source:
        with sqlite3.connect(target) as destination:
            source.backup(destination)
    started = time.perf_counter()
    phases = set()
    def progress(value, message):
        phase = int(value) // 10
        if phase not in phases:
            phases.add(phase)
            print(f'{value:.1f}% {message}', flush=True)
    result = complete_studio_thumbnails(args.game_dir, target, args.output / 'thumbnails', progress)
    with sqlite3.connect(target) as conn:
        ready = conn.execute("SELECT count(*) FROM mod_items WHERE item_domain='studio' AND thumbnail_status='ready'").fetchone()[0]
        integrity = conn.execute('PRAGMA integrity_check').fetchone()[0]
    report = dict(result=result, ready_count=ready, integrity=integrity,
                  seconds=round(time.perf_counter() - started, 3),
                  source_database=str(args.database.resolve()), isolated_database=str(target.resolve()),
                  game_access='read only; no archive or game file writes')
    (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2), flush=True)


if __name__ == '__main__':
    main()
