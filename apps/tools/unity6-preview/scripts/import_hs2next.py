"""Import the reviewed HS2Next sources byte-for-byte; never overwrite local adaptations."""
from pathlib import Path
import argparse
import hashlib
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    project = Path(__file__).resolve().parents[1]
    vendor = project / 'Assets/ThirdParty/HS2Next'
    files = {}
    files[source / 'Assets/HS2Next/Runtime/Rendering/MaterialCopies.cs'] = vendor / 'Runtime/MaterialCopies.cs'
    for name in ('AIChara_CmpClothes.cs', 'AIChara_CmpHair.cs', 'AIChara_CmpAccessory.cs', 'Studio_ItemComponent.cs', 'DynamicBone.cs'):
        files[source / 'Assets/Compat/AssemblyCSharp' / name] = project / 'Assets/Compat/HS2Next' / name
    for name in ('LICENSE', 'CLEANROOM.md', 'THIRD_PARTY.md'):
        files[source / name] = vendor / name
    records = []
    for path, target in files.items():
        content = path.read_bytes()
        if target.exists() and target.read_bytes() != content:
            raise FileExistsError(f'Preserve local adaptation: {target}')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        records.append({'source': path.relative_to(source).as_posix(),
                        'destination': target.relative_to(project).as_posix(),
                        'upstreamSha256': hashlib.sha256(content).hexdigest()})
    (vendor / 'upstream.json').write_text(json.dumps({
        'project': 'HS2Next', 'commit': 'd6db3c0b06dbe2ef904a0714ad1f215b876a21a3',
        'license': 'CC0-1.0', 'files': records,
    }, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'Imported {len(records)} compatibility and provenance files.')


if __name__ == '__main__':
    main()
