"""Persistent job records. Qt signals marshal process events to the UI thread."""
import datetime
import json
import time
import uuid
from pathlib import Path
from PySide6 import QtCore, QtWidgets


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


class JobHub(QtCore.QObject):
    changed = QtCore.Signal()
    update_requested = QtCore.Signal(str, dict)

    def __init__(self, path):
        super().__init__()
        self.path = Path(path)
        self.jobs, self.controls = {}, {}
        if self.path.exists():
            self.jobs = json.loads(self.path.read_text(encoding='utf-8'))
            for job in self.jobs.values():
                if job['status'] in {'Running', 'Queued'}:
                    job['status'] = 'Interrupted (recovered history)'
        self.update_requested.connect(self.update)

    def start(self, name, kind, stop=None, restart=None):
        key = str(uuid.uuid4())
        self.jobs[key] = dict(id=key, name=name, kind=kind, status='Running',
            started=time.time(), timestamp=datetime.datetime.now().isoformat(), output='', progress='')
        self.controls[key] = dict(stop=stop, restart=restart)
        self.update(key, {})
        return key

    def update(self, key, values):
        if key not in self.jobs:
            return
        self.jobs[key].update(values)
        if self.jobs[key]['status'] != 'Running':
            self.jobs[key]['duration'] = round(time.time() - self.jobs[key]['started'], 2)
        # Bound retained history and output while keeping live jobs.
        self.jobs = dict(list(self.jobs.items())[-500:])
        atomic_json(self.path, self.jobs)
        self.changed.emit()

    def finish(self, key, code, output=''):
        self.update_requested.emit(key, dict(status='Completed' if code == 0 else 'Failed',
                                            exit_code=code, output=output[-100000:]))


class JobCenter(QtWidgets.QWidget):
    def __init__(self, hub, parent=None):
        super().__init__(parent)
        self.hub = hub
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText('Find jobs')
        self.table = QtWidgets.QTreeWidget()
        self.table.setHeaderLabels(['Job', 'Type', 'Status', 'Elapsed', 'Progress'])
        self.output = QtWidgets.QPlainTextEdit(); self.output.setReadOnly(True)
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        split.addWidget(self.table); split.addWidget(self.output)
        buttons = QtWidgets.QHBoxLayout()
        for title, action in [('Stop', 'stop'), ('Restart', 'restart'), ('Close Finished', 'close')]:
            button = QtWidgets.QPushButton(title)
            button.clicked.connect(lambda checked=False, a=action: self.act(a))
            buttons.addWidget(button)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.search); layout.addWidget(split); layout.addLayout(buttons)
        self.table.currentItemChanged.connect(self.select)
        hub.changed.connect(self.refresh); self.search.textChanged.connect(self.refresh)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(1000)
        self.refresh()

    def refresh(self):
        pm = getattr(self.hub, 'process_manager', None)
        if pm:
            for pid, key in list(pm.job_ids.items()):
                if key in self.hub.jobs: self.hub.jobs[key]['output'] = pm.job_output.get(pid, '')
        item = self.table.currentItem()
        selected = item.data(0, QtCore.Qt.ItemDataRole.UserRole) if item else None
        self.table.clear()
        for key, job in reversed(list(self.hub.jobs.items())):
            if self.search.text().lower() not in (job['name'] + job['kind'] + job['status']).lower():
                continue
            elapsed = job.get('duration', round(time.time() - job['started'], 1))
            item = QtWidgets.QTreeWidgetItem([job['name'], job['kind'], job['status'], str(elapsed), str(job.get('progress', ''))])
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, key)
            self.table.addTopLevelItem(item)
            if key == selected: self.table.setCurrentItem(item)

    def select(self):
        item = self.table.currentItem()
        if item:
            job = self.hub.jobs[item.data(0, QtCore.Qt.ItemDataRole.UserRole)]
            self.output.setPlainText(job.get('output', ''))

    def act(self, action):
        item = self.table.currentItem()
        if not item: return
        key = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        if action == 'close':
            if self.hub.jobs[key]['status'] != 'Running':
                del self.hub.jobs[key]; self.hub.controls.pop(key, None)
                atomic_json(self.hub.path, self.hub.jobs); self.refresh()
            return
        callback = self.hub.controls.get(key, {}).get(action)
        if callback: callback()
