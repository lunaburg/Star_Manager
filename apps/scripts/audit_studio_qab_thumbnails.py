"""Read-only feasibility audit of Quick Access Box thumbnails for indexed Studio items.

Only ZIP directories and matched PNG bytes are read. Images/reports go to --output;
the database, game files, and application thumbnail cache are never modified.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
import time
import zipfile

from PIL import Image, ImageDraw, ImageFont


def safe_name(name):
    # QAB 2.4.4 MakeValidFileName(name, '_', true), Windows invalid characters.
    invalid = set('<>:"/\\|?*') | {chr(i) for i in range(32)}
    replacements = {'"': '\u201d', '/': '\u2044'}
    return ''.join(replacements.get(c, '_') if c in invalid else c for c in name) or '_'


def stable_hash(value):
    # C# operates on UTF-16 code units and wraps signed 32-bit integer arithmetic.
    data = value.encode('utf-16-le', errors='surrogatepass')
    chars = [int.from_bytes(data[i:i + 2], 'little') for i in range(0, len(data), 2)]
    a = b = 5381
    for i in range(0, len(chars), 2):
        if chars[i] == 0:
            break
        a = (((a << 5) + a) ^ chars[i]) & 0xffffffff
        if i + 1 == len(chars) or chars[i + 1] == 0:
            break
        b = (((b << 5) + b) ^ chars[i + 1]) & 0xffffffff
    return (a + b * 1566083941) & 0xffffffff


def item_keys(row):
    group, category, slot = (int(row[k]) for k in ('studio_group_id', 'studio_category_id', 'item_id'))
    prefix = f'{group:08d}-{category:08d}'
    return {
        'qab_2_4_4_name': f'{prefix}-{safe_name(row["name"])}',
        'guid_slot': f'{prefix}-{slot:08d}-{stable_hash(row["zipmod_guid"]):08X}',
        'slot_without_guid': f'{prefix}-{slot:08d}',
    }


def source_state(row):
    path = Path(row['file_path'])
    if not path.is_file():
        return 'missing'
    stat = path.stat()
    if stat.st_size != row['file_size']:
        return 'size_changed'
    expected = datetime.fromisoformat(row['modified_at']).timestamp()
    return 'fresh' if abs(stat.st_mtime - expected) <= 1.1 else 'mtime_changed'


def summarize_sources(results):
    states = Counter()
    for row in results:
        row['source_state'] = source_state(row)
        states[f'{row["result"]}/{row["source_state"]}'] += 1
    return dict(states)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--game', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    started = time.perf_counter()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute('''
            SELECT mi.id, mi.zipmod_guid, mi.item_id, mi.name, mi.csv_path,
                   mi.studio_group_id, mi.studio_category_id, mi.thumbnail_status,
                   z.file_path, z.file_size, z.modified_at, z.scan_status
            FROM mod_items mi JOIN zipmods z ON z.id=mi.zipmod_id
            WHERE mi.item_domain='studio' ORDER BY mi.id
        ''')]
    keys = {}
    owners = defaultdict(set)
    invalid_rows = []
    for row in rows:
        try:
            keys[row['id']] = item_keys(row)
            for kind, key in keys[row['id']].items():
                owners[(kind, key)].add(row['id'])
        except ValueError:
            invalid_rows.append(row['id'])
    wanted = {key for mapping in keys.values() for key in mapping.values()}
    candidates = defaultdict(list)
    packs, errors = [], []
    archives = sorted(p for p in (args.game / 'mods').rglob('*')
                      if p.is_file() and p.suffix.lower() in {'.zipmod', '.zip'})
    total_pngs = numbered_pngs = 0
    for n, archive in enumerate(archives, 1):
        try:
            with zipfile.ZipFile(archive) as z:
                count = 0
                for entry in z.infolist():
                    path = entry.filename.replace('\\', '/')
                    if not path.lower().startswith('abdata/') or not path.lower().endswith('.png'):
                        continue
                    total_pngs += 1
                    stem = path.rsplit('/', 1)[-1][:-4]
                    if re.match(r'^\d{8}-\d{8}-', stem):
                        count += 1
                        numbered_pngs += 1
                    if stem in wanted:
                        candidates[stem].append({'archive': str(archive.resolve()), 'entry': entry.filename,
                                                'virtual_path': path, 'bytes': entry.file_size,
                                                'crc': entry.CRC, 'header_offset': entry.header_offset})
                if count:
                    packs.append({'archive': str(archive.resolve()), 'numbered_pngs': count})
        except (OSError, zipfile.BadZipFile, NotImplementedError) as exc:
            errors.append({'archive': str(archive), 'error': str(exc)})
        if n % 2000 == 0:
            print(f'Scanned {n}/{len(archives)} archives', flush=True)
    results, samples = [], []
    counts = Counter()
    decoded_images = []
    used_sample_packs = Counter()
    for row in rows:
        matches = []
        for kind, key in keys.get(row['id'], {}).items():
            if key not in candidates:
                continue
            choices = candidates[key]
            longest = max(len(c['virtual_path']) for c in choices)
            winners = [c for c in choices if len(c['virtual_path']) == longest]
            distinct = {(c['crc'], c['bytes']) for c in winners}
            matches.append({'kind': kind, 'key': key, 'database_key_owners': len(owners[(kind, key)]),
                            'candidate_count': len(choices), 'same_priority_variants': len(distinct),
                            'source': winners[0]})
        local_match = next((m for m in matches if m['kind'] == 'qab_2_4_4_name'), None)
        match = local_match or next(iter(matches), None)
        result = dict(row, matches=matches)
        if match is None:
            counts['unmatched'] += 1
            result['result'] = 'unmatched'
        elif match['database_key_owners'] > 1 or match['same_priority_variants'] > 1:
            counts['ambiguous'] += 1
            result['result'] = 'ambiguous'
        else:
            source = match['source']
            try:
                if source['bytes'] > 32 * 1024 * 1024:
                    raise ValueError('PNG exceeds bounded read limit')
                with zipfile.ZipFile(source['archive']) as z:
                    entries = [e for e in z.infolist() if e.header_offset == source['header_offset']]
                    data = z.read(entries[0])
                if not data.startswith(b'\x89PNG\r\n\x1a\n'):
                    raise ValueError('Not a PNG')
                with Image.open(BytesIO(data)) as image:
                    image.load()
                    result['image'] = {'width': image.width, 'height': image.height,
                                       'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                    if len(samples) < 12 and used_sample_packs[source['archive']] < 3:
                        target = output / f'item-{row["id"]}.png'
                        target.write_bytes(data)
                        samples.append({'id': row['id'], 'name': row['name'], 'image': str(target),
                                        'match': match, 'image_info': result['image']})
                        decoded_images.append(image.convert('RGBA').copy())
                        used_sample_packs[source['archive']] += 1
                result['result'] = 'decoded'
                counts['decoded'] += 1
                counts['decoded_' + match['kind']] += 1
            except Exception as exc:
                counts['decode_failed'] += 1
                result['result'] = 'decode_failed'
                result['error'] = str(exc)
        results.append(result)
    if samples:
        font_path = Path('C:/Windows/Fonts/msyh.ttc')
        font = ImageFont.truetype(str(font_path), 14) if font_path.exists() else ImageFont.load_default()
        sheet = Image.new('RGB', (880, ((len(samples) + 3) // 4) * 230), '#e7e9ed')
        draw = ImageDraw.Draw(sheet)
        for i, (sample, image) in enumerate(zip(samples, decoded_images)):
            x, y = (i % 4) * 220, (i // 4) * 230
            image.thumbnail((196, 180))
            sheet.paste(image, (x + (220 - image.width) // 2, y + (184 - image.height) // 2), image)
            label = f'#{sample["id"]} {sample["name"]}'
            while draw.textlength(label, font=font) > 204:
                label = label[:-2] + '\u2026'
            draw.text((x + 8, y + 188), label, font=font, fill='#17202e')
        sheet.save(output / 'contact-sheet.jpg', quality=92)
    report = {'database': str(args.database.resolve()), 'game': str(args.game.resolve()),
              'studio_items': len(rows), 'archives_scanned': len(archives), 'png_entries': total_pngs,
              'qab_named_png_entries': numbered_pngs, 'packs': packs, 'counts': dict(counts),
              'invalid_item_ids': invalid_rows, 'archive_errors': errors, 'samples': samples,
              'source_state_by_result': summarize_sources(results),
              'seconds': round(time.perf_counter() - started, 3), 'items': results,
              'limitations': ['Offline candidate audit; does not observe live Sideloader provider precedence.',
                              'Legacy name keys follow QAB 2.4.4 but do not authenticate GUID identity.',
                              'Duplicate database keys or differing equal-priority files are rejected.',
                              'Database snapshot may omit unindexed or newly added mods.']}
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in {'items', 'samples'}}, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
