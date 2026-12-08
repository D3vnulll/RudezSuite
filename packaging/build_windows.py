"""Build an icon-branded installer with a private copy of Python and core dependencies.

Optional script packages remain installable using Dependencies / Install Missing.
No system Python or PATH is changed by the generated installer.
"""
import importlib.metadata as metadata
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

APP = Path(__file__).resolve().parents[1]
BUILD = APP.parents[1] / 'work' / 'windows-build'
STAGE = BUILD / 'payload'
CSC = Path('C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe')
sys.path.insert(0, str(APP))
from rudez_release import VERSION
CORE = ['PySide6-Essentials', 'shiboken6', 'pywinpty', 'pyte', 'wcwidth', 'psutil', 'pywin32', 'pip', 'packaging']


def copy_distribution(name, destination):
    distribution = metadata.distribution(name)
    source = Path(distribution.locate_file('')).resolve()
    for relative in distribution.files or []:
        path = Path(distribution.locate_file(relative)).resolve()
        if not path.is_file() or not path.is_relative_to(source) or path.suffix == '.pyc': continue
        target = destination / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(path, target)
    return distribution.version


def compile_exe(source, target, payload=None):
    command = [str(CSC), '/nologo', '/target:winexe', '/platform:x64', '/optimize+',
        '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
        '/reference:System.IO.Compression.dll', '/reference:System.IO.Compression.FileSystem.dll',
        '/reference:System.Management.dll',
        '/reference:Microsoft.CSharp.dll', '/win32icon:' + str(APP / 'assets' / 'rudez-suite.ico'),
        '/win32manifest:' + str(APP / 'packaging' / 'windows.manifest'),
        '/out:' + str(target)]
    if payload: command += ['/resource:' + str(payload) + ',Payload']
    subprocess.run([*command, str(source)], check=True)


def build():
    if not CSC.exists(): raise FileNotFoundError('Windows .NET Framework C# compiler is required')
    BUILD.mkdir(parents=True, exist_ok=True)
    # This directory is generated only by this builder and never holds user data.
    if STAGE.exists():
        if not STAGE.resolve().is_relative_to(BUILD.resolve()): raise ValueError('Invalid staging path')
        shutil.rmtree(STAGE)
    STAGE.mkdir()
    skip_parts = {'.git','.venv','venv','__pycache__','backups','exports','extensions','profiles','file_operations','command_deletions','screenshots','evidence','evidence_bundles','folder_snapshots'}
    skip_names = {'app.log','jobs.json','workspace.json','workspaces.json','credential_placeholders.json','connections.json','command_profiles.json','completion_actions.json','workspace_defaults.json','applications.json'}
    for path in APP.rglob('*'):
        rel=path.relative_to(APP)
        if not path.is_file() or set(rel.parts)&skip_parts or path.name in skip_names or path.suffix in {'.pyc','.tmp','.jsonl','.zip','.before-import'}: continue
        target=STAGE/rel; target.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(path,target)
    runtime=STAGE/'runtime'; runtime.mkdir()
    base=Path(sys.base_prefix)
    for pattern in ['python.exe','pythonw.exe','python*.dll','vcruntime*.dll','LICENSE.txt']:
        for path in base.glob(pattern): shutil.copy2(path,runtime/path.name)
    for directory in ['DLLs','tcl']:
        if (base/directory).exists(): shutil.copytree(base/directory,runtime/directory,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    shutil.copytree(base/'Lib',runtime/'Lib',ignore=shutil.ignore_patterns('site-packages','__pycache__','*.pyc','test','tests','idlelib','turtledemo'))
    packages=runtime/'Lib'/'site-packages'; packages.mkdir(parents=True,exist_ok=True)
    versions={name:copy_distribution(name,packages) for name in CORE}
    (STAGE/'bundled-runtime.json').write_text(json.dumps(dict(python=sys.version,packages=versions,optional_dependencies='requirements.txt'),indent=2),encoding='utf-8')
    compile_exe(APP/'packaging'/'Launcher.cs',STAGE/'RudezSuite.exe')
    compile_exe(APP/'packaging'/'Setup.cs',STAGE/'Uninstall.exe')
    subprocess.run([str(runtime/'python.exe'),'-c','import sys,PySide6.QtWidgets,winpty,pyte,psutil,win32com.client,pip; print(sys.prefix)'],check=True,cwd=STAGE)
    payload=BUILD/'payload.zip'
    with zipfile.ZipFile(payload,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in STAGE.rglob('*'):
            if path.is_file(): archive.write(path,path.relative_to(STAGE).as_posix())
    setup=APP.parent/f'RudezSuite-{VERSION}-Setup.exe'
    compile_exe(APP/'packaging'/'Setup.cs',setup,payload)
    print(setup)
    return setup


if __name__=='__main__': build()
