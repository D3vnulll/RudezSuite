"""Runtime discovery and argument handling shared by command entry and scripts."""
import json
import shlex
import shutil
import sys
from pathlib import Path

from rudez_paths import DATA_DIR
CONFIG = DATA_DIR / 'runtimes.json'
DEFAULTS = {
    'python': {'executable': sys.executable, 'extensions': ['.py', '.pyw'], 'args': ['-u']},
    'powershell': {'executable': 'powershell.exe', 'extensions': ['.ps1'], 'args': ['-NoProfile', '-File']},
    'pwsh': {'executable': 'pwsh', 'extensions': [], 'args': ['-NoProfile', '-File']},
    'cmd': {'executable': 'cmd.exe', 'extensions': ['.bat', '.cmd'], 'args': ['/d', '/c', 'call']},
    'bash': {'executable': 'bash', 'extensions': ['.sh', '.bash'], 'args': []},
    'node': {'executable': 'node', 'extensions': ['.js', '.mjs', '.cjs'], 'args': []},
    'typescript': {'executable': 'tsx', 'extensions': ['.ts', '.tsx'], 'args': []},
    'ruby': {'executable': 'ruby', 'extensions': ['.rb'], 'args': []},
    'perl': {'executable': 'perl', 'extensions': ['.pl'], 'args': []},
    'php': {'executable': 'php', 'extensions': ['.php'], 'args': []},
    'lua': {'executable': 'lua', 'extensions': ['.lua'], 'args': []},
    'wscript': {'executable': 'cscript.exe', 'extensions': ['.vbs', '.wsf'], 'args': ['//Nologo']},
}

def runtimes():
    result = {k: dict(v) for k, v in DEFAULTS.items()}
    if CONFIG.exists():
        result.update(json.loads(CONFIG.read_text(encoding='utf-8')))
    return result

def split_arguments(text):
    """JSON arrays preserve Windows backslashes and exact argument boundaries."""
    if text.strip().startswith('['):
        values = json.loads(text)
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError('Arguments must be a JSON array of strings')
        return values
    return [v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in '\"\'' else v
            for v in shlex.split(text, posix=False)]

def script_argv(path, args, runtime='auto'):
    registry = runtimes()
    key = runtime
    if key == 'auto':
        key = next((k for k, v in registry.items() if Path(path).suffix.lower() in v['extensions']), None)
    if key is None:
        if Path(path).suffix.lower() in {'.exe', '.com'}:
            return [str(path), *args]
        raise ValueError('Select a runtime for this script in Run Command or configure its extension')
    entry = registry[key]
    executable = shutil.which(entry['executable'])
    if not executable:
        raise FileNotFoundError(f"Runtime {key} missing: {entry['executable']}. Configure Tools > Run Command > Runtimes.")
    return [executable, *entry.get('args', []), str(path), *args]
