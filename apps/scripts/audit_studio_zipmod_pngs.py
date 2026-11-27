"""Independently read Studio thumbnails from each item's own zipmod (no QAB API)."""
import argparse
from collections import Counter, defaultdict
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import time
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image, ImageDraw, ImageFont

from audit_studio_qab_thumbnails import item_keys, source_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    started = time.perf_counter()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        rows = [dict(row) for row in conn.execute('''
            SELECT mi.id, mi.zipmod_guid, mi.item_id, mi.name, mi.csv_path,
                   mi.studio_group_id, mi.studio_category_id, z.file_path,
                   z.file_size, z.modified_at
            FROM mod_items mi JOIN zipmods z ON z.id=mi.zipmod_id
            WHERE mi.item_domain='studio' ORDER BY mi.id
        ''')]
    grouped = defaultdict(list)
    for row in rows:
        grouped[row['file_path']].append(row)
    counts, match_formats, sizes, folders = Counter(), Counter(), Counter(), Counter()
    details, packages, samples, sample_images = [], [], [], []
    for path, items in grouped.items():
        package = {'path': path, 'indexed_items': len(items)}
        packages.append(package)
        state = source_state(items[0])
        if state != 'fresh':
            package['result'] = state
            for row in items:
                details.append(dict(row, result='source_' + state))
                counts['source_' + state] += 1
            continue
        try:
            with zipfile.ZipFile(path) as z:
                manifest = ET.fromstring(z.read('manifest.xml'))
                actual_guid = (manifest.findtext('guid') or '').strip()
                if any(row['zipmod_guid'] != actual_guid for row in items):
                    raise ValueError('Current manifest GUID differs from database')
                pngs = defaultdict(list)
                for entry in z.infolist():
                    virtual = entry.filename.replace('\\', '/')
                    if virtual.lower().startswith('abdata/') and virtual.lower().endswith('.png'):
                        pngs[virtual.rsplit('/', 1)[-1][:-4]].append(entry)
                package.update(result='read', png_entries=sum(map(len, pngs.values())), guid=actual_guid)
                keys = {row['id']: item_keys(row) for row in items}
                owners = Counter((kind, key) for mapping in keys.values() for kind, key in mapping.items())
                sample_taken = False
                for row in items:
                    result = dict(row)
                    details.append(result)
                    # Prefer a stable identity when available, then compatible names.
                    mapping = keys[row['id']]
                    match = next(((kind, mapping[kind]) for kind in
                                  ('guid_slot', 'qab_2_4_4_name', 'slot_without_guid')
                                  if mapping[kind] in pngs), None)
                    if match is None:
                        result['result'] = 'no_matching_png'
                        counts['no_matching_png'] += 1
                        continue
                    kind, key = match
                    candidates = pngs[key]
                    if owners[(kind, key)] > 1 or len(candidates) > 1:
                        result.update(result='ambiguous', key=key,
                                      entries=[entry.filename for entry in candidates])
                        counts['ambiguous'] += 1
                        continue
                    entry = candidates[0]
                    try:
                        if entry.file_size > 32 * 1024 * 1024:
                            raise ValueError('PNG exceeds bounded read limit')
                        data = z.read(entry)  # Direct ZIP member read; validates ZIP CRC too.
                        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
                            raise ValueError('Invalid PNG signature')
                        with Image.open(BytesIO(data)) as image:
                            image.load()
                            result.update(result='decoded', entry=entry.filename, match_format=kind,
                                          width=image.width, height=image.height, bytes=len(data),
                                          sha256=hashlib.sha256(data).hexdigest())
                            sizes[f'{image.width}x{image.height}'] += 1
                            if not sample_taken and len(samples) < 12:
                                file = output / f'item-{row["id"]}.png'
                                file.write_bytes(data)
                                samples.append(dict(result, exported=str(file)))
                                sample_images.append(image.convert('RGBA').copy())
                                sample_taken = True
                        match_formats[kind] += 1
                        folders[entry.filename.rsplit('/', 1)[0]] += 1
                        counts['decoded'] += 1
                    except Exception as exc:
                        result.update(result='image_error', error=str(exc))
                        counts['image_error'] += 1
        except Exception as exc:
            package.update(result='archive_error', error=str(exc))
            recorded = {row['id'] for row in details}
            for row in items:
                if row['id'] not in recorded:
                    details.append(dict(row, result='archive_error', error=str(exc)))
                    counts['archive_error'] += 1
    assert len(details) == len(rows) == sum(counts.values())
    if samples:
        font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 14)
        sheet = Image.new('RGB', (880, ((len(samples) + 3) // 4) * 224), '#e7e9ed')
        draw = ImageDraw.Draw(sheet)
        for i, (sample, image) in enumerate(zip(samples, sample_images)):
            x, y = (i % 4) * 220, (i // 4) * 224
            image.thumbnail((196, 168))
            sheet.paste(image, (x + (220 - image.width) // 2, y + (172 - image.height) // 2), image)
            label = f'#{sample["id"]} {sample["name"]}'
            while draw.textlength(label, font=font) > 204:
                label = label[:-2] + '\u2026'
            draw.text((x + 8, y + 176), label, font=font, fill='#17202e')
            draw.text((x + 8, y + 198), f'{sample["width"]}\u00d7{sample["height"]} PNG',
                      font=font, fill='#526078')
        sheet.save(output / 'contact-sheet.jpg', quality=92)
    report = dict(database=str(args.database.resolve()), scope='each indexed Studio item own zipmod only',
                  studio_items=len(rows), source_packages=len(grouped), counts=dict(counts),
                  package_states=dict(Counter(p['result'] for p in packages)),
                  match_formats=dict(match_formats), image_sizes=dict(sizes), image_folders=dict(folders),
                  seconds=round(time.perf_counter() - started, 3), packages=packages,
                  samples=samples, items=details,
                  limitations=['No live QAB/Sideloader calls or game process access.',
                               'Name-based PNG keys do not authenticate original author intent.',
                               'External thumbnail packs are excluded from this audit.'])
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k not in {'packages', 'samples', 'items'}},
                     ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
