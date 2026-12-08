"""Versioned release verification, data snapshots and rollback."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

VERSION = '2.3.0'
ROOT = Path(__file__).resolve().parent


def backup(root=ROOT, data_root=None):
    data = Path(data_root) if data_root else root / 'data'
    target = (data / 'backups' if data_root else root / 'backups') / ('migration-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.zip')
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in data.rglob('*'):
            if path.is_file() and path.name != 'app.log' and 'backups' not in path.relative_to(data).parts:
                archive.write(path, 'data/' + path.relative_to(data).as_posix())
    return target


def rollback(snapshot, root=ROOT, data_root=None):
    data_path = Path(data_root).resolve() if data_root else (root / 'data').resolve()
    with zipfile.ZipFile(snapshot) as archive:
        entries = []
        for info in archive.infolist():
            relative = Path(info.filename)
            if not relative.parts or relative.parts[0] != 'data': raise ValueError('Snapshot contains files outside data')
            target = data_path.joinpath(*relative.parts[1:]).resolve()
            if not target.is_relative_to(data_path): raise ValueError('Snapshot contains files outside data')
            if info.is_dir(): continue
            data = archive.read(info)
            if target.suffix == '.json': json.loads(data)
            entries.append((target, data))
        safety = backup(root, data_root)
        for target, data in entries:
            target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(data)
    return safety


def build(root=ROOT):
    for path in root.rglob('*.py'): compile(path.read_bytes(), str(path), 'exec')
    backup(root)
    target = root.parent / f'RudezSuite-{VERSION}.zip'
    manifest = {}
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob('*')):
            relative = path.relative_to(root)
            if not path.is_file() or any(p in {'.git', '.venv', 'venv', '__pycache__', 'backups', 'exports', 'evidence', 'profiles'} for p in relative.parts): continue
            if path.suffix in {'.pyc', '.tmp', '.jsonl'} or path.name in {'app.log', 'jobs.json', 'workspace.json', 'release-manifest.json'}: continue
            raw = path.read_bytes(); name = relative.as_posix()
            archive.writestr(name, raw); manifest[name] = hashlib.sha256(raw).hexdigest()
        archive.writestr('release-manifest.json', json.dumps(dict(version=VERSION, files=manifest), indent=2))
    verify(target)
    return target


def verify(path):
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read('release-manifest.json'))
        for name, digest in manifest['files'].items():
            if hashlib.sha256(archive.read(name)).hexdigest() != digest: raise ValueError('Checksum mismatch: ' + name)
    return len(manifest['files'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['build', 'verify', 'backup', 'rollback'])
    parser.add_argument('path', nargs='?')
    args = parser.parse_args()
    if args.action == 'build': print(build())
    elif args.action == 'verify': print(verify(args.path))
    elif args.action == 'backup': print(backup())
    else: print(rollback(args.path))
