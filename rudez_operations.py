"""Operator pages: onboarding, command profiles, schedules, diagnostics and recovery."""
import ast
import dataclasses
import datetime
import importlib.util
import json
import shutil
import time
import uuid
from pathlib import Path
from PySide6 import QtCore, QtWidgets
from rudez_execution import runtimes
from rudez_jobs import atomic_json


def load(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def diagnose(text):
    low = text.lower()
    rules = [('modulenotfounderror', 'Install the named package into the interpreter selected for this command.'),
             ('runtime', 'Check the interpreter path and version under Run Command > Runtimes.'),
             ('permission', 'Check the target folder permissions and whether another application has locked the file.'),
             ('filenotfound', 'Check the script, working folder, and any relative data paths.'),
             ('connection', 'Check the service address, network connection, proxy settings, and service availability.'),
             ('timeout', 'Check service responsiveness and the command timeout setting.')]
    return '\n'.join(message for token, message in rules if token in low) or 'Review the complete output and exit code; no known error pattern matched.'


class Onboarding(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        self.path = QtWidgets.QLineEdit()
        self.report = QtWidgets.QPlainTextEdit(); self.report.setReadOnly(True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.path)
        for label, fn in [('Choose Script', self.choose), ('Inspect Script', self.inspect), ('Configure / Test / Save', self.configure)]:
            button = QtWidgets.QPushButton(label); button.clicked.connect(fn); layout.addWidget(button)
        layout.addWidget(self.report)

    def choose(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Choose Script')
        if path: self.path.setText(path); self.inspect()

    def inspect(self):
        try:
            path = Path(self.path.text())
            runtime = next((k for k, v in runtimes().items() if path.suffix.lower() in v['extensions']), 'custom')
            rows = [f'Script: {path}', f'Runtime: {runtime}', f'Working folder: {path.parent}']
            if runtime != 'custom': rows.append('Interpreter: ' + str(shutil.which(runtimes()[runtime]['executable']) or 'missing'))
            if path.suffix == '.py':
                tree = ast.parse(path.read_bytes())
                imports = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import): imports.update(n.name.split('.')[0] for n in node.names)
                    if isinstance(node, ast.ImportFrom) and node.module: imports.add(node.module.split('.')[0])
                for name in sorted(imports):
                    rows.append(f'{name}: ' + ('available in suite interpreter' if importlib.util.find_spec(name) else 'missing or local module'))
            self.report.setPlainText('\n'.join(rows))
        except Exception as exc: self.report.setPlainText(str(exc))

    def configure(self):
        from rudez_controls import RunCommandDialog
        dialog = RunCommandDialog(self.manager)
        dialog.payload.setText(self.path.text())
        dialog.cwd.setText(str(Path(self.path.text()).parent))
        dialog.save.setChecked(True); dialog.exec()


class CommandProfiles(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        self.path = manager.jobs.path.parent / 'command_profiles.json'
        self.profiles = load(self.path, {})
        self.list = QtWidgets.QComboBox(); self.list.addItems(self.profiles)
        self.name = QtWidgets.QLineEdit()
        self.interpreter = QtWidgets.QLineEdit()
        self.editor = QtWidgets.QPlainTextEdit()
        self.list.currentTextChanged.connect(self.select)
        form = QtWidgets.QFormLayout(self)
        form.addRow('Saved profile', self.list); form.addRow('Name', self.name)
        form.addRow('Interpreter / virtualenv python.exe', self.interpreter)
        form.addRow('Command settings', self.editor)
        for label, fn in [('Capture Selected Command', self.capture), ('Save Profile', self.save), ('Run Profile', self.run)]:
            b = QtWidgets.QPushButton(label); b.clicked.connect(fn); form.addRow(b)
        self.select()

    def select(self):
        data = self.profiles.get(self.list.currentText())
        if data:
            self.editor.setPlainText(json.dumps(data, indent=2)); self.name.setText(self.list.currentText())
            self.interpreter.setText(data.get('interpreter', ''))

    def capture(self):
        command = self.manager._selected()
        if command: self.editor.setPlainText(json.dumps(dataclasses.asdict(command), indent=2))

    def save(self):
        try:
            data = json.loads(self.editor.toPlainText()); data['interpreter'] = self.interpreter.text()
            if not self.name.text().strip(): raise ValueError('Enter a profile name')
            self.profiles[self.name.text()] = data
            atomic_json(self.path, self.profiles)
            self.list.blockSignals(True); self.list.clear(); self.list.addItems(self.profiles); self.list.setCurrentText(self.name.text()); self.list.blockSignals(False)
        except Exception as exc: QtWidgets.QMessageBox.warning(self, 'Profile', str(exc))

    def run(self):
        try:
            suite = __import__('sys').modules[self.manager.__class__.__module__]
            data = json.loads(self.editor.toPlainText()); data['interpreter'] = self.interpreter.text()
            command = suite.CommandStore._command_from_dict(data)
            if self.manager._confirm_preflight(command):
                prepared = self.manager._prepare_command(command)
                if prepared: self.manager._launch_command(prepared)
        except Exception as exc: QtWidgets.QMessageBox.warning(self, 'Profile', str(exc))


class Schedules(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        self.path = manager.jobs.path.parent / 'monitors.json'
        self.data = load(self.path, {'scheduled': [], 'monitors': []})
        for row in self.data['scheduled']: row.setdefault('id', str(uuid.uuid4()))
        self.list = QtWidgets.QComboBox()
        self.command = QtWidgets.QComboBox()
        for c in manager._store.all(): self.command.addItem(c.name, c.id)
        self.interval = QtWidgets.QSpinBox(); self.interval.setRange(0, 525600)
        self.at = QtWidgets.QTimeEdit(); self.at.setDisplayFormat('HH:mm')
        self.retries = QtWidgets.QSpinBox(); self.retries.setRange(0, 10)
        self.enabled = QtWidgets.QCheckBox(); self.enabled.setChecked(True)
        self.catchup = QtWidgets.QCheckBox(); self.catchup.setChecked(True)
        self.info = QtWidgets.QLabel(); self.info.setWordWrap(True)
        form = QtWidgets.QFormLayout(self)
        for label, field in [('Saved schedule', self.list), ('Command', self.command), ('Interval minutes (0 = daily)', self.interval), ('Daily time (local)', self.at), ('Retries', self.retries), ('Enabled', self.enabled), ('Catch up missed run', self.catchup), ('Status', self.info)]: form.addRow(label, field)
        for label, fn in [('New Schedule', self.new), ('Save Schedule', self.save), ('Delete Schedule', self.delete)]:
            b = QtWidgets.QPushButton(label); b.clicked.connect(fn); form.addRow(b)
        self.list.currentIndexChanged.connect(self.select); self.refresh()

    def refresh(self):
        self.list.clear()
        for row in self.data['scheduled']: self.list.addItem(row.get('name', row['command_id']), row['id'])

    def new(self):
        self.list.setCurrentIndex(-1); self.enabled.setChecked(True)

    def select(self):
        row = next((r for r in self.data['scheduled'] if r['id'] == self.list.currentData()), None)
        if not row: return
        self.command.setCurrentIndex(self.command.findData(row['command_id']))
        self.interval.setValue(row.get('interval_minutes', 0)); self.retries.setValue(row.get('max_retries', 0))
        self.at.setTime(QtCore.QTime.fromString(row.get('run_at', '09:00') or '09:00', 'HH:mm'))
        self.enabled.setChecked(row.get('enabled', True)); self.catchup.setChecked(row.get('catch_up', True))
        self.info.setText(f"Next run: {row.get('next_run', 'pending scheduler check')}\nLast result: {row.get('last_result', '')}")

    def save(self):
        key = self.list.currentData() or str(uuid.uuid4())
        row = dict(id=key, name=self.command.currentText(), command_id=self.command.currentData(),
                   interval_minutes=self.interval.value(), run_at=self.at.time().toString('HH:mm'),
                   max_retries=self.retries.value(), enabled=self.enabled.isChecked(), catch_up=self.catchup.isChecked())
        self.data = load(self.path, {'scheduled': [], 'monitors': []})
        self.data['scheduled'] = [r for r in self.data['scheduled'] if r.get('id') != key] + [row]
        atomic_json(self.path, self.data); self.refresh()

    def delete(self):
        self.data['scheduled'] = [r for r in self.data['scheduled'] if r.get('id') != self.list.currentData()]
        atomic_json(self.path, self.data); self.refresh()


class Diagnostics(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__()
        self.input = QtWidgets.QPlainTextEdit(); self.output = QtWidgets.QPlainTextEdit(); self.output.setReadOnly(True)
        b = QtWidgets.QPushButton('Analyze Output'); b.clicked.connect(lambda: self.output.setPlainText(diagnose(self.input.toPlainText())))
        layout = QtWidgets.QVBoxLayout(self); layout.addWidget(self.input); layout.addWidget(b); layout.addWidget(self.output)


class Recovery(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        self.viewer = QtWidgets.QPlainTextEdit(); self.viewer.setReadOnly(True)
        b = QtWidgets.QPushButton('Refresh Recovered History'); b.clicked.connect(self.refresh)
        layout = QtWidgets.QVBoxLayout(self); layout.addWidget(self.viewer); layout.addWidget(b); self.refresh()

    def refresh(self):
        self.viewer.setPlainText('\n'.join(f"{j['timestamp']} {j['name']} — {j['status']}" for j in self.manager.jobs.jobs.values()))


class Releases(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        from rudez_release import VERSION
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel('RudezSuite ' + VERSION))
        self.output = QtWidgets.QPlainTextEdit(); self.output.setReadOnly(True)
        for label, fn in [('Create Data Snapshot', self.backup), ('Verify Release Zip', self.verify), ('Restore Data Snapshot', self.restore)]:
            b = QtWidgets.QPushButton(label); b.clicked.connect(fn); layout.addWidget(b)
        layout.addWidget(self.output)

    def backup(self):
        from rudez_release import backup
        self.output.setPlainText(str(backup(data_root=self.manager.jobs.path.parent)))

    def verify(self):
        from rudez_release import verify
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Verify release', '', 'Zip (*.zip)')
        if path:
            try: self.output.setPlainText(f'Verified {verify(path)} files.')
            except Exception as exc: self.output.setPlainText(str(exc))

    def restore(self):
        from rudez_release import rollback
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Restore snapshot', '', 'Zip (*.zip)')
        if not path: return
        if QtWidgets.QMessageBox.question(self, 'Restore', 'Restore saved data? A snapshot of current data will be created first. Restart after restoring.') != QtWidgets.QMessageBox.StandardButton.Yes: return
        try:
            safety = rollback(path, data_root=self.manager.jobs.path.parent)
            self.output.setPlainText(f'Restored. Restart RudezSuite. Previous data snapshot: {safety}')
        except Exception as exc: self.output.setPlainText(str(exc))
