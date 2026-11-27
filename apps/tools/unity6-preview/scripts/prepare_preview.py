"""Prepare a read-only AssetBundle preview request; optionally launch a built Player."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import time
import uuid
import zipfile

MAX_BUNDLE_BYTES = 512 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def member_key(value: str) -> str:
    value = value.replace('\\', '/')
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in {'..', '.'} for part in value.split('/')) or ':' in value or '\x00' in value:
        raise ValueError(f'Invalid archive member path: {value!r}')
    return path.as_posix().casefold()


def extract_member(archive_path: Path, member: str, destination: Path) -> Path:
    key = member_key(member)
    with zipfile.ZipFile(archive_path) as archive:
        matches = [entry for entry in archive.infolist() if not entry.is_dir() and member_key(entry.filename) == key]
        if len(matches) != 1:
            raise ValueError(f'Expected one archive member, found {len(matches)}: {member}')
        entry = matches[0]
        if entry.file_size > MAX_BUNDLE_BYTES:
            raise ValueError(f'Bundle exceeds {MAX_BUNDLE_BYTES // (1024 * 1024)} MiB: {member}')
        # Never use archive paths as filesystem destinations or unpack the whole zipmod.
        name = hashlib.sha256(entry.filename.encode('utf-8')).hexdigest()[:20] + '.unity3d'
        destination.mkdir(parents=True, exist_ok=True)
        output = destination / name
        temporary = output.with_suffix('.partial')
        try:
            with archive.open(entry) as source, temporary.open('xb') as target:
                count = 0
                while chunk := source.read(1024 * 1024):
                    count += len(chunk)
                    if count > MAX_BUNDLE_BYTES:
                        raise ValueError('Decompressed bundle exceeds size limit')
                    target.write(chunk)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        return output.resolve()


def existing_file(path: Path) -> str:
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    return str(path)


def prepare_request(
    bundle: str, output_directory: Path, *, zipmod: Path | None = None,
    asset: str = '', dependencies: tuple[Path, ...] = (), dependency_members: tuple[str, ...] = (),
    fallback: bool = False, capture: bool = False, quit_after_capture: bool = False,
    hs2_context: Path | None = None,
) -> Path:
    output_directory = output_directory.resolve()
    request_path = output_directory / 'request.json'
    if request_path.exists():
        raise FileExistsError(f'Request already exists; use a new output directory: {request_path}')
    if dependency_members and zipmod is None:
        raise ValueError('--dependency-member requires --zipmod')
    dependency_paths = [existing_file(path) for path in dependencies]
    source_paths = [Path(path) for path in dependency_paths]
    source_paths.append(Path(existing_file(zipmod if zipmod is not None else Path(bundle))))
    context = None
    if hs2_context is not None:
        context_path = Path(existing_file(hs2_context))
        source_paths.append(context_path)
        context = json.loads(context_path.read_text(encoding='utf-8-sig'))
        if not isinstance(context, dict):
            raise ValueError('HS2 material context must be a JSON object')
    if any(path.is_relative_to(output_directory) for path in source_paths):
        raise ValueError('Session output directory must not contain input files')
    if zipmod is None:
        bundle_path = existing_file(Path(bundle))
    else:
        archive = Path(existing_file(zipmod))
        bundle_path = str(extract_member(archive, bundle, output_directory / 'bundles'))
        for member in dependency_members:
            path = str(extract_member(archive, member, output_directory / 'bundles'))
            if path != bundle_path and path not in dependency_paths:
                dependency_paths.append(path)
    output_directory.mkdir(parents=True, exist_ok=True)
    request = {
        'schemaVersion': 1, 'bundlePath': bundle_path, 'assetName': asset,
        'dependencies': list(dict.fromkeys(dependency_paths)),
        'useFallbackMaterials': fallback,
        'screenshotPath': str(output_directory / 'preview.png') if capture or quit_after_capture else '',
        'reportPath': str(output_directory / 'result.json'), 'quitAfterCapture': quit_after_capture,
    }
    if context is not None:
        request['hs2'] = context
    with request_path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(request, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    return request_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', required=True, help='Local file, or exact abdata/... member with --zipmod')
    parser.add_argument('--zipmod', type=Path)
    parser.add_argument('--asset', default='', help='CSV MainData, prefab name, or complete asset path')
    parser.add_argument('--dependency', action='append', type=Path, default=[])
    parser.add_argument('--dependency-member', action='append', default=[])
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--fallback-materials', action='store_true')
    parser.add_argument('--hs2-context', type=Path, help='JSON object with CSV texture names and HS2 default material inputs')
    parser.add_argument('--capture', action='store_true')
    parser.add_argument('--quit-after-capture', action='store_true')
    parser.add_argument('--player', type=Path, help='Launch this existing Unity Player after preparing the request')
    args = parser.parse_args()
    if args.player:
        existing_file(args.player)
    output = args.output_dir or PROJECT_ROOT.parents[1] / 'build' / 'unity6-preview-sessions' / (
        time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
    request_path = prepare_request(
        args.bundle, output, zipmod=args.zipmod, asset=args.asset,
        dependencies=tuple(args.dependency), dependency_members=tuple(args.dependency_member),
        fallback=args.fallback_materials, capture=args.capture, quit_after_capture=args.quit_after_capture,
        hs2_context=args.hs2_context,
    )
    print(json.dumps({'request': str(request_path), 'report': str(request_path.parent / 'result.json')}, ensure_ascii=False))
    if args.player:
        return subprocess.call([
            str(args.player.resolve()), '-force-d3d11', '-screen-fullscreen', '0',
            '-logFile', str(request_path.parent / 'player.log'), '--request', str(request_path),
        ], cwd=request_path.parent)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
