from __future__ import annotations

import datetime as _dt
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6 import QtCore, QtWidgets


APP_DIR = Path(__file__).resolve().parent
from rudez_paths import DATA_DIR
RUN_LOG_FILE = DATA_DIR / "run_log.jsonl"
COMMANDS_FILE = DATA_DIR / "commands.json"
SCRIPT_MANIFEST_FILE = DATA_DIR / "script_manifest.json"
PROFILES_DIR = DATA_DIR / "profiles"
WORKFLOWS_FILE = DATA_DIR / "workflows.json"
MONITORS_FILE = DATA_DIR / "monitors.json"
CREDENTIALS_FILE = DATA_DIR / "credential_placeholders.json"
NOTIFICATIONS_FILE = DATA_DIR / "notifications.jsonl"
EXTENSIONS_DIR = APP_DIR / "extensions"
SETTINGS_FILE = DATA_DIR / "settings.json"


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def extract_validated(archive, target):
    root = Path(target).resolve()
    entries = []
    for member in archive.infolist():
        parts = Path(member.filename).parts
        destination_root = DATA_DIR.resolve() if root == APP_DIR.resolve() and parts and parts[0] == 'data' else root
        relative = Path(*parts[1:]) if destination_root != root else Path(member.filename)
        path = (destination_root / relative).resolve()
        if not path.is_relative_to(destination_root) or (member.external_attr >> 16) & 0o170000 == 0o120000:
            raise ValueError('Unsafe archive entry: ' + member.filename)
        if member.is_dir(): continue
        if member.filename.endswith('.json'):
            json.loads(archive.read(member))
        entries.append((member, path))
    for member, path in entries:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            shutil.copy2(path, path.with_suffix(path.suffix + '.before-import'))
        with archive.open(member) as source, path.open('wb') as destination:
            shutil.copyfileobj(source, destination)


def load_commands() -> List[Dict[str, Any]]:
    return load_json(COMMANDS_FILE, {}).get("commands", [])


def load_run_log() -> List[Dict[str, Any]]:
    rows = []
    if RUN_LOG_FILE.exists():
        for raw in RUN_LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(raw))
            except Exception:
                continue
    return rows


class LogViewerDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Run Log Viewer")
        self.resize(1100, 650)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Filter by command, type, cwd, exit code...")
        self.table = QtWidgets.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Time", "Name", "Type", "Exit", "Duration", "CWD", "Command"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_export = QtWidgets.QPushButton("Export CSV")
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.btn_refresh)
        top.addWidget(self.btn_export)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        self.search.textChanged.connect(self.refresh)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_export.clicked.connect(self.export_csv)
        self.refresh()

    def refresh(self) -> None:
        term = self.search.text().strip().lower()
        rows = load_run_log()
        self.table.setRowCount(0)
        for entry in rows[-2000:]:
            hay = json.dumps(entry, ensure_ascii=False).lower()
            if term and term not in hay:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            values = [
                entry.get("timestamp", ""),
                entry.get("name", ""),
                entry.get("type", ""),
                str(entry.get("exit_code", "")),
                str(entry.get("duration_seconds", "")),
                entry.get("cwd", ""),
                entry.get("command", ""),
            ]
            for col, value in enumerate(values):
                self.table.setItem(row, col, QtWidgets.QTableWidgetItem(str(value)))

    def export_csv(self) -> None:
        target, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export run log", str(DATA_DIR / "run_log_export.csv"), "CSV (*.csv)")
        if not target:
            return
        import csv

        with open(target, "w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["timestamp", "name", "type", "exit_code", "duration_seconds", "cwd", "command"])
            for entry in load_run_log():
                writer.writerow([
                    entry.get("timestamp", ""),
                    entry.get("name", ""),
                    entry.get("type", ""),
                    entry.get("exit_code", ""),
                    entry.get("duration_seconds", ""),
                    entry.get("cwd", ""),
                    entry.get("command", ""),
                ])


class CockpitHomeDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cockpit Home")
        self.resize(900, 600)
        viewer = QtWidgets.QPlainTextEdit()
        viewer.setReadOnly(True)
        viewer.setPlainText(self.summary())
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(viewer)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def summary(self) -> str:
        commands = load_commands()
        logs = load_run_log()
        failures = [e for e in logs[-200:] if int(e.get("exit_code", 0) or 0) != 0]
        running_note = "Running processes are shown in the Manager process list."
        favorites = [c for c in commands if c.get("favorite")]
        missing = []
        for c in commands:
            if c.get("type") != "script":
                continue
            cwd = Path(c.get("cwd") or APP_DIR)
            if not cwd.is_absolute():
                cwd = APP_DIR / cwd
            path = Path(str(c.get("payload", "")))
            resolved = path if path.is_absolute() else cwd / path
            if not resolved.exists():
                missing.append(f"{c.get('name')}: {resolved}")
        return "\n".join([
            "RudezSuite cockpit",
            "",
            f"Commands: {len(commands)}",
            f"Favorites: {len(favorites)}",
            f"Recent failures: {len(failures)}",
            f"Missing script files: {len(missing)}",
            running_note,
            "",
            "Recent failures:",
            "\n".join(f"- {e.get('timestamp')} {e.get('name')} exit={e.get('exit_code')}" for e in failures[-20:]) or "- None",
            "",
            "Missing scripts:",
            "\n".join(f"- {item}" for item in missing[:30]) or "- None",
        ])


class WorkflowBuilderDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Workflow Builder")
        self.resize(1000, 700)
        self.workflows = load_json(WORKFLOWS_FILE, {"workflows": []})
        self.commands = load_commands()
        self.workflow_list = QtWidgets.QListWidget()
        self.command_list = QtWidgets.QListWidget()
        self.steps = QtWidgets.QPlainTextEdit()
        self.advanced_steps = QtWidgets.QPlainTextEdit()
        self.variables = QtWidgets.QPlainTextEdit('{}')
        self.name = QtWidgets.QLineEdit()
        self.stop_on_failure = QtWidgets.QCheckBox("Stop on failure")
        self.stop_on_failure.setChecked(True)
        for c in self.commands:
            item = QtWidgets.QListWidgetItem(f"{c.get('category')} - {c.get('name')}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, c.get("id"))
            self.command_list.addItem(item)
        self.refresh_workflows()
        self.btn_add_step = QtWidgets.QPushButton("Add Selected Command")
        self.btn_save = QtWidgets.QPushButton("Save Workflow")
        self.btn_delete = QtWidgets.QPushButton("Delete Workflow")
        self.btn_preview = QtWidgets.QPushButton("Preview Run Order")
        self.btn_run = QtWidgets.QPushButton("Run Workflow")
        left = QtWidgets.QVBoxLayout()
        left.addWidget(QtWidgets.QLabel("Workflows"))
        left.addWidget(self.workflow_list, 1)
        left.addWidget(self.btn_delete)
        middle = QtWidgets.QVBoxLayout()
        middle.addWidget(QtWidgets.QLabel("Commands"))
        middle.addWidget(self.command_list, 1)
        middle.addWidget(self.btn_add_step)
        right = QtWidgets.QVBoxLayout()
        right.addWidget(QtWidgets.QLabel("Workflow name"))
        right.addWidget(self.name)
        right.addWidget(self.stop_on_failure)
        right.addWidget(QtWidgets.QLabel("Step command IDs, one per line"))
        right.addWidget(self.steps, 1)
        right.addWidget(QtWidgets.QLabel('Advanced stages (JSON array, optional)'))
        right.addWidget(self.advanced_steps, 1)
        right.addWidget(QtWidgets.QLabel('Workflow variables (JSON)'))
        right.addWidget(self.variables)
        right.addWidget(self.btn_save)
        right.addWidget(self.btn_preview)
        right.addWidget(self.btn_run)
        body = QtWidgets.QHBoxLayout()
        body.addLayout(left, 1)
        body.addLayout(middle, 1)
        body.addLayout(right, 2)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(body)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.workflow_list.currentItemChanged.connect(self.load_selected)
        self.btn_add_step.clicked.connect(self.add_step)
        self.btn_save.clicked.connect(self.save_workflow)
        self.btn_delete.clicked.connect(self.delete_workflow)
        self.btn_preview.clicked.connect(self.preview_run)
        self.btn_run.clicked.connect(self.run_workflow)

    def refresh_workflows(self) -> None:
        self.workflow_list.clear()
        for wf in self.workflows.get("workflows", []):
            item = QtWidgets.QListWidgetItem(wf.get("name", "Unnamed"))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, wf.get("id"))
            self.workflow_list.addItem(item)

    def load_selected(self) -> None:
        item = self.workflow_list.currentItem()
        if not item:
            return
        wf = next((w for w in self.workflows.get("workflows", []) if w.get("id") == item.data(QtCore.Qt.ItemDataRole.UserRole)), None)
        if not wf:
            return
        self.name.setText(wf.get("name", ""))
        self.stop_on_failure.setChecked(bool(wf.get("stop_on_failure", True)))
        steps = wf.get('steps', [])
        self.steps.setPlainText('\n'.join(s for s in steps if isinstance(s, str)))
        self.advanced_steps.setPlainText(json.dumps(steps, indent=2) if any(isinstance(s, dict) for s in steps) else '')
        self.variables.setPlainText(json.dumps(wf.get('variables', {}), indent=2))

    def add_step(self) -> None:
        item = self.command_list.currentItem()
        if not item:
            return
        self.steps.appendPlainText(str(item.data(QtCore.Qt.ItemDataRole.UserRole)))

    def save_workflow(self) -> None:
        import uuid

        current_id = self.workflow_list.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) if self.workflow_list.currentItem() else str(uuid.uuid4())
        try:
            workflow = self._workflow_from_editor()
            workflow['id'] = current_id
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Workflow', str(exc)); return
        workflows = [w for w in self.workflows.get("workflows", []) if w.get("id") != current_id]
        workflows.append(workflow)
        self.workflows = {"workflows": workflows}
        save_json(WORKFLOWS_FILE, self.workflows)
        self.refresh_workflows()

    def delete_workflow(self) -> None:
        item = self.workflow_list.currentItem()
        if not item:
            return
        self.workflows["workflows"] = [w for w in self.workflows.get("workflows", []) if w.get("id") != item.data(QtCore.Qt.ItemDataRole.UserRole)]
        save_json(WORKFLOWS_FILE, self.workflows)
        self.refresh_workflows()

    def preview_run(self) -> None:
        by_id = {c.get("id"): c for c in self.commands}
        from rudez_workflows import command_ids
        try:
            names = [by_id.get(step, {}).get('name', step) for step in command_ids(self._workflow_from_editor())]
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Workflow', str(exc)); return
        QtWidgets.QMessageBox.information(self, "Workflow Preview", "\n".join(names) or "No steps configured.")

    def _workflow_from_editor(self) -> Dict[str, Any]:
        return {
            "id": self.workflow_list.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) if self.workflow_list.currentItem() else "",
            "name": self.name.text().strip() or "Unsaved workflow",
            "stop_on_failure": self.stop_on_failure.isChecked(),
            "steps": json.loads(self.advanced_steps.toPlainText()) if self.advanced_steps.toPlainText().strip() else [line.strip() for line in self.steps.toPlainText().splitlines() if line.strip()],
            'variables': json.loads(self.variables.toPlainText()),
        }

    def run_workflow(self) -> None:
        try:
            workflow = self._workflow_from_editor()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Workflow', str(exc)); return
        if not workflow["steps"]:
            QtWidgets.QMessageBox.information(self, "Run Workflow", "No steps configured.")
            return
        parent = self.parent()
        runner = getattr(parent, "_run_workflow_definition", None)
        if not callable(runner):
            QtWidgets.QMessageBox.warning(self, "Run Workflow", "Workflow runner is not available from this window.")
            return
        runner(workflow)
        self.accept()


class ProfilesDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Profiles")
        self.resize(850, 520)
        PROFILES_DIR.mkdir(parents=True, exist_ok=True)
        self.list = QtWidgets.QListWidget()
        self.name = QtWidgets.QLineEdit()
        self.btn_save = QtWidgets.QPushButton("Save Current Profile")
        self.btn_load = QtWidgets.QPushButton("Load Selected Profile")
        self.btn_delete = QtWidgets.QPushButton("Delete Selected")
        self.refresh()
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel("Profiles snapshot commands/settings/daily tools config."))
        layout.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel("Name"))
        row.addWidget(self.name, 1)
        row.addWidget(self.btn_save)
        row.addWidget(self.btn_load)
        row.addWidget(self.btn_delete)
        layout.addLayout(row)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_save.clicked.connect(self.save_profile)
        self.btn_load.clicked.connect(self.load_profile)
        self.btn_delete.clicked.connect(self.delete_profile)

    def refresh(self) -> None:
        self.list.clear()
        for path in sorted(PROFILES_DIR.glob("*.zip")):
            self.list.addItem(path.name)

    def _selected_path(self) -> Optional[Path]:
        item = self.list.currentItem()
        return PROFILES_DIR / item.text() if item else None

    def save_profile(self) -> None:
        name = self.name.text().strip() or _dt.datetime.now().strftime("profile_%Y%m%d_%H%M%S")
        target = PROFILES_DIR / (name.replace(" ", "_") + ".zip")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for rel in ["data/commands.json", "data/settings.json", "data/daily_tools_config.json", 'data/applications.json']:
                path = DATA_DIR / rel[5:] if rel.startswith('data/') else APP_DIR / rel
                if path.exists():
                    archive.write(path, rel)
        self.refresh()

    def load_profile(self) -> None:
        path = self._selected_path()
        if not path:
            return
        if QtWidgets.QMessageBox.question(self, "Load Profile", "Overwrite active commands/settings with this profile?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        with zipfile.ZipFile(path) as archive:
            extract_validated(archive, APP_DIR)
        QtWidgets.QMessageBox.information(self, "Profiles", "Profile loaded. Restart RudezSuite to reload settings cleanly.")

    def delete_profile(self) -> None:
        path = self._selected_path()
        if path and path.exists():
            path.unlink()
            self.refresh()


class SetupWizardDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("First-Run Setup Wizard")
        self.resize(900, 620)
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.btn_run = QtWidgets.QPushButton("Run Checks")
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.output, 1)
        layout.addWidget(self.btn_run)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_run.clicked.connect(self.run_checks)
        self.run_checks()

    def run_checks(self) -> None:
        req_path = APP_DIR / "requirements.txt"
        packages = []
        if req_path.exists():
            packages = [line.strip().split("=")[0].split("<")[0].split(">")[0] for line in req_path.read_text().splitlines() if line.strip() and not line.startswith("#")]
        missing_packages = []
        aliases = {"beautifulsoup4": "bs4", "python-docx": "docx", "pymupdf": "fitz", "pywin32": "win32com"}
        for package in packages:
            module = aliases.get(package.lower(), package.replace("-", "_"))
            if importlib.util.find_spec(module) is None:
                missing_packages.append(package)
        checks = [
            f"Python: {sys.executable}",
            f"PowerShell: {shutil.which('powershell.exe') or 'missing'}",
            f"Commands file: {'ok' if COMMANDS_FILE.exists() else 'missing'}",
            f"Missing packages: {', '.join(sorted(set(missing_packages))) or 'none'}",
            f"Outlook COM: {self._check_import('win32com.client')}",
            f"PyAutoGUI: {self._check_import('pyautogui')}",
        ]
        self.output.setPlainText("\n".join(checks))

    def _check_import(self, name: str) -> str:
        try:
            __import__(name)
            return "available"
        except Exception as exc:
            return f"unavailable ({exc})"


class RepairWizardDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Broken Script Repair Wizard")
        self.resize(900, 620)
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.output, 1)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.output.setPlainText(self.scan())

    def scan(self) -> str:
        manifest = load_json(SCRIPT_MANIFEST_FILE, {}).get("scripts", [])
        rows = []
        for entry in manifest:
            if not entry.get("exists") or entry.get("parse_error"):
                rows.append(entry.get("name", "Unknown"))
                rows.append(f"  File: {entry.get('resolved_path')}")
                rows.append(f"  Issue: {entry.get('parse_error') or 'missing file'}")
                rows.append("  Suggested fix: update command path, restore external tool folder, or remove stale command.")
        return "\n".join(rows) or "No missing or parse-broken scripts were found in the manifest."


class MonitorSchedulerDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Schedulers and Background Monitors")
        self.resize(900, 620)
        self.data = load_json(MONITORS_FILE, {"scheduled": [], "monitors": []})
        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setPlainText(json.dumps(self.data, indent=2, ensure_ascii=False))
        self.btn_save = QtWidgets.QPushButton("Save")
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel("Define scheduled command IDs and monitor definitions here. Execution engine scaffold is persisted for the next runtime step."))
        layout.addWidget(self.editor, 1)
        layout.addWidget(self.btn_save)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_save.clicked.connect(self.save)

    def save(self) -> None:
        try:
            self.data = json.loads(self.editor.toPlainText())
            save_json(MONITORS_FILE, self.data)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Schedulers", f"Invalid JSON:\n{exc}")


class CredentialManagerDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Credential Manager Integration")
        self.resize(850, 520)
        self.data = load_json(CREDENTIALS_FILE, {"placeholders": []})
        self.editor = QtWidgets.QPlainTextEdit()
        self.editor.setPlainText(json.dumps(self.data, indent=2, ensure_ascii=False))
        self.btn_save = QtWidgets.QPushButton("Save Placeholder Map")
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel("Map env/template names to Windows Credential Manager target names. Secrets are not stored here."))
        layout.addWidget(self.editor, 1)
        layout.addWidget(self.btn_save)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_save.clicked.connect(self.save)

    def save(self) -> None:
        try:
            self.data = json.loads(self.editor.toPlainText())
            save_json(CREDENTIALS_FILE, self.data)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Credentials", f"Invalid JSON:\n{exc}")


class CommandPackDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Command Pack Manager")
        self.resize(760, 420)
        self.info = QtWidgets.QPlainTextEdit()
        self.info.setReadOnly(True)
        self.btn_export = QtWidgets.QPushButton("Export Pack")
        self.btn_import = QtWidgets.QPushButton("Import Pack")
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.info, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.btn_export)
        row.addWidget(self.btn_import)
        layout.addLayout(row)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_export.clicked.connect(self.export_pack)
        self.btn_import.clicked.connect(self.import_pack)
        self.info.setPlainText("Command packs include commands, settings, daily tool config, workflows, and monitor definitions.")

    def export_pack(self) -> None:
        target, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Export command pack", str(APP_DIR / "exports" / "rudez_command_pack.zip"), "Zip (*.zip)")
        if not target:
            return
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for rel in ["data/commands.json", "data/settings.json", "data/daily_tools_config.json", "data/workflows.json", "data/monitors.json", 'data/applications.json']:
                path = DATA_DIR / rel[5:] if rel.startswith('data/') else APP_DIR / rel
                if path.exists():
                    archive.write(path, rel)
        self.info.setPlainText(f"Exported: {target}")

    def import_pack(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import command pack", "", "Zip (*.zip)")
        if not path:
            return
        if QtWidgets.QMessageBox.question(self, "Import Pack", "Importing may overwrite current suite data. Continue?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        with zipfile.ZipFile(path) as archive:
            extract_validated(archive, APP_DIR)
        self.info.setPlainText("Imported. Restart RudezSuite to reload everything cleanly.")


class NotificationCenterDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Notification Center")
        self.resize(900, 620)
        self.viewer = QtWidgets.QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.btn_refresh = QtWidgets.QPushButton("Refresh")
        self.btn_clear = QtWidgets.QPushButton("Clear")
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.btn_refresh)
        row.addWidget(self.btn_clear)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.viewer, 1)
        layout.addLayout(row)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_clear.clicked.connect(self.clear)
        self.refresh()

    def refresh(self) -> None:
        if not NOTIFICATIONS_FILE.exists():
            self.viewer.setPlainText("No notifications yet.")
            return
        rows = []
        for raw in NOTIFICATIONS_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-500:]:
            try:
                entry = json.loads(raw)
                rows.append(f"{entry.get('timestamp')} [{entry.get('level')}] {entry.get('title')}\n  {entry.get('message')}")
            except Exception:
                continue
        self.viewer.setPlainText("\n\n".join(rows) or "No notifications yet.")

    def clear(self) -> None:
        NOTIFICATIONS_FILE.write_text("", encoding="utf-8")
        self.refresh()


class ExtensionManagerDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Plugin / Extension Manager")
        self.resize(850, 520)
        EXTENSIONS_DIR.mkdir(exist_ok=True)
        self.list = QtWidgets.QListWidget()
        self.btn_install = QtWidgets.QPushButton("Install Zip")
        self.btn_remove = QtWidgets.QPushButton("Remove Selected")
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(QtWidgets.QLabel(f"Extensions folder: {EXTENSIONS_DIR}"))
        layout.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.btn_install)
        row.addWidget(self.btn_remove)
        layout.addLayout(row)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_install.clicked.connect(self.install_zip)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        for path in sorted(EXTENSIONS_DIR.iterdir()):
            self.list.addItem(path.name)

    def install_zip(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Install extension zip", "", "Zip (*.zip)")
        if not path:
            return
        target = EXTENSIONS_DIR / Path(path).stem
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path) as archive:
            extract_validated(archive, target)
        self.refresh()

    def remove_selected(self) -> None:
        item = self.list.currentItem()
        if not item:
            return
        target = EXTENSIONS_DIR / item.text()
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        self.refresh()


class LayoutThemeEditorDialog(QtWidgets.QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Layout and Theme Editor")
        self.resize(620, 360)
        self.settings = load_json(SETTINGS_FILE, {})
        self.safety = QtWidgets.QComboBox()
        self.safety.addItems(["Safe", "Operator", "Admin"])
        self.safety.setCurrentText(self.settings.get("safety_mode", "Operator"))
        self.font_size = QtWidgets.QSpinBox()
        self.font_size.setRange(8, 24)
        self.font_size.setValue(int(self.settings.get("console_font_size", 10) or 10))
        self.detail_panel = QtWidgets.QCheckBox("Show command detail side panel")
        self.detail_panel.setChecked(bool(self.settings.get("show_detail_panel", True)))
        self.btn_save = QtWidgets.QPushButton("Save Layout Preferences")
        form = QtWidgets.QFormLayout()
        form.addRow("Safety mode", self.safety)
        form.addRow("Console font size", self.font_size)
        form.addRow("", self.detail_panel)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.btn_save)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.btn_save.clicked.connect(self.save)

    def save(self) -> None:
        self.settings["safety_mode"] = self.safety.currentText()
        self.settings["console_font_size"] = self.font_size.value()
        self.settings["show_detail_panel"] = self.detail_panel.isChecked()
        save_json(SETTINGS_FILE, self.settings)
        QtWidgets.QMessageBox.information(self, "Layout", "Saved. Reopen Manager or restart RudezSuite for all layout changes.")
