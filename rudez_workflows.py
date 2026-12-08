"""Exit-aware workflow stages with variables, conditions and parallel groups."""
import copy
import dataclasses
import datetime
import sys
import time
from PySide6 import QtCore, QtWidgets


def command_ids(workflow):
    result = []
    for stage in workflow.get('steps', []):
        steps = stage.get('parallel', [stage]) if isinstance(stage, dict) else [stage]
        for step in steps:
            result.append(step if isinstance(step, str) else step['command_id'])
    return result


def substitute(value, variables):
    if isinstance(value, str):
        for key, replacement in variables.items(): value = value.replace('${' + key + '}', str(replacement))
        return value
    if isinstance(value, list): return [substitute(v, variables) for v in value]
    if isinstance(value, dict): return {k: substitute(v, variables) for k, v in value.items()}
    return value


class WorkflowRun(QtCore.QObject):
    def __init__(self, manager, workflow):
        super().__init__(manager)
        self.manager, self.workflow = manager, copy.deepcopy(workflow)
        self.queue = list(workflow['steps'])
        self.variables = dict(workflow.get('variables', {}))
        self.pending = {}; self.stage_failed = False; self.any_failed = False
        self.pid = None; self.stopped = False; self.started = time.monotonic()
        self.dialog = QtWidgets.QDialog(manager); self.dialog.setWindowTitle('Workflow: ' + workflow.get('name', 'Workflow'))
        layout = QtWidgets.QVBoxLayout(self.dialog)
        self.log = QtWidgets.QPlainTextEdit(); self.log.setReadOnly(True)
        cancel = QtWidgets.QPushButton('Cancel Workflow'); cancel.clicked.connect(self.cancel)
        layout.addWidget(self.log); layout.addWidget(cancel); self.dialog.resize(550, 350)
        pm = manager._process_manager
        pm.finished.connect(self.finished); pm.output.connect(self.output)
        self.job = manager.jobs.start(workflow.get('name', 'Workflow'), 'Workflow', stop=self.cancel)
        self.dialog.show(); QtCore.QTimer.singleShot(0, self.advance)

    def advance(self):
        if self.stopped: return
        if not self.queue:
            self.complete(1 if self.any_failed else 0); return
        stage = self.queue.pop(0)
        steps = stage.get('parallel', [stage]) if isinstance(stage, dict) else [stage]
        self.stage_failed = False
        self.launching = True
        for raw in steps:
            spec = {'command_id': raw} if isinstance(raw, str) else raw
            condition = spec.get('condition')
            if condition and self.variables.get(condition['variable']) != condition.get('equals'): continue
            try:
                original = next(c for c in self.manager._store.all() if c.id == spec['command_id'])
                data = substitute(dataclasses.asdict(original), self.variables)
                data.update(substitute(spec.get('overrides', {}), self.variables))
                command = type(original)(**data)
                if not self.manager._confirm_preflight(command): raise RuntimeError('Cancelled preflight')
                command = self.manager._prepare_command(command)
                if command is None: raise RuntimeError('Cancelled input')
                pm = self.manager._process_manager; pm.last_started_pid = None
                self.manager._launch_command(command)
                self.pid = pm.last_started_pid
                self.log.appendPlainText('Started: ' + command.name)
                if self.pid is not None:
                    self.pending[self.pid] = dict(spec=spec, output='')
                    if spec.get('stdin_from'):
                        pm.send_input(self.pid, str(self.variables.get(spec['stdin_from'], '')))
                else:
                    self.variables[spec.get('save_as', 'last_output')] = ''
            except Exception as exc:
                self.stage_failed = self.any_failed = True; self.log.appendPlainText(str(exc))
        self.launching = False
        if not self.pending: self.stage_done()

    def output(self, pid, text):
        if pid in self.pending:
            item = self.pending[pid]; item['output'] = (item['output'] + text)[-100000:]

    def finished(self, pid, code):
        if self.stopped or pid not in self.pending: return
        item = self.pending.pop(pid)
        self.variables[item['spec'].get('save_as', 'last_output')] = item['output']
        self.variables['last_exit_code'] = code
        self.stage_failed |= bool(code); self.any_failed |= bool(code)
        self.log.appendPlainText(f'PID {pid} exit: {code}')
        self.manager.jobs.update(self.job, dict(progress=f"{len(self.workflow['steps']) - len(self.queue)}/{len(self.workflow['steps'])}", output=self.log.toPlainText()))
        if not self.pending and not self.launching: self.stage_done()

    def stage_done(self):
        if self.stage_failed and self.workflow.get('stop_on_failure', True): self.complete(1)
        else: QtCore.QTimer.singleShot(0, self.advance)

    def cancel(self, preserve_apps=False):
        if self.stopped: return
        for pid in list(self.pending):
            command = self.manager._process_manager.commands.get(pid)
            if not preserve_apps or command is None or command.type != 'application': self.manager._process_manager.terminate(pid)
        self.complete(-1)

    def complete(self, code):
        self.stopped = True
        self.log.appendPlainText('Cancelled.' if code == -1 else 'Workflow failed.' if code else 'Workflow completed.')
        self.manager.jobs.finish(self.job, code, self.log.toPlainText())
        suite = sys.modules[self.manager.__class__.__module__]
        suite.AppState.append_run_log(dict(timestamp=datetime.datetime.now().isoformat(), name=self.workflow.get('name'),
            type='workflow', exit_code=code, duration_seconds=round(time.monotonic() - self.started, 3)))
        suite.AppState.notify('error' if code else 'info', 'Workflow finished', self.workflow.get('name', 'Workflow'))
