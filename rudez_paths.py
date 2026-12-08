"""One workspace data root shared by execution, tools, jobs and settings."""
import json
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
REGISTRY = APP_DIR / 'workspaces.json'


def workspace_registry():
    default = {'active': 'Default', 'workspaces': {'Default': str(APP_DIR / 'data')}}
    return json.loads(REGISTRY.read_text(encoding='utf-8')) if REGISTRY.exists() else default


def data_dir():
    if os.environ.get('RUDEZ_DATA_DIR'): return Path(os.environ['RUDEZ_DATA_DIR']).resolve()
    registry = workspace_registry()
    return Path(registry['workspaces'][registry['active']]).resolve()


DATA_DIR = data_dir()
