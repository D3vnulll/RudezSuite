"""Previewed, collision-checked renames with content-verified undo journals."""
import datetime
import hashlib
import json
import re
import uuid
from pathlib import Path
from rudez_jobs import atomic_json


def digest(path):
    hasher = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''): hasher.update(chunk)
    return hasher.hexdigest()


def rename_plan(folder, date_format='%Y%m%d'):
    folder = Path(folder).resolve()
    if not folder.is_dir(): raise ValueError('Choose an existing folder')
    stamp = datetime.datetime.now().strftime(date_format)
    rows = []
    for index, path in enumerate(sorted(p for p in folder.iterdir() if p.is_file()), 1):
        stem = re.sub(r'[^A-Za-z0-9._-]+', '_', path.stem).strip('_').lower()
        target = path.with_name(f'{stamp}_{index:03d}_{stem}{path.suffix.lower()}')
        if target != path: rows.append({'source':str(path), 'target':str(target), 'sha256':digest(path)})
    return rows


def apply_plan(rows, journal_dir):
    for row in rows:
        if Path(row['target']).exists(): raise FileExistsError(row['target'])
        if digest(row['source']) != row['sha256']: raise ValueError('File changed since preview: ' + row['source'])
    journal_dir = Path(journal_dir); journal_dir.mkdir(parents=True, exist_ok=True)
    path = journal_dir / (str(uuid.uuid4()) + '.json')
    journal = {'status':'applying', 'rows':rows, 'completed':[], 'created':datetime.datetime.now().isoformat()}
    atomic_json(path, journal)
    try:
        for row in rows:
            Path(row['source']).rename(row['target'])
            journal['completed'].append(row); atomic_json(path, journal)
        journal['status'] = 'applied'; atomic_json(path, journal)
    except Exception:
        for row in reversed(journal['completed']): Path(row['target']).rename(row['source'])
        journal['status'] = 'rolled back'; atomic_json(path, journal)
        raise
    return path


def undo(path):
    path = Path(path); journal = json.loads(path.read_text(encoding='utf-8'))
    if journal['status'] != 'applied': raise ValueError('Journal is not an applied operation')
    for row in journal['rows']:
        if Path(row['source']).exists(): raise FileExistsError(row['source'])
        if digest(row['target']) != row['sha256']: raise ValueError('Changed file; undo stopped: ' + row['target'])
    for row in reversed(journal['rows']): Path(row['target']).rename(row['source'])
    journal['status'] = 'undone'; atomic_json(path, journal)
