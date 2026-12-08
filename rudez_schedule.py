"""Schedule calculations and exit-aware retries; runs only while the app is open."""
import datetime as dt
import json
import uuid
from PySide6 import QtCore
from rudez_jobs import atomic_json


def next_due(row, now):
    minutes = int(row.get('interval_minutes', 0))
    if minutes > 0: return now + dt.timedelta(minutes=minutes)
    hour, minute = map(int, (row.get('run_at') or '09:00').split(':'))
    result = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return result if result > now else result + dt.timedelta(days=1)


class ScheduleService(QtCore.QObject):
    def __init__(self, path, store, process_manager, runner):
        super().__init__()
        self.path, self.store, self.pm, self.runner = path, store, process_manager, runner
        self.active = {}
        self.pm.finished.connect(self.finished)
        self.timer = QtCore.QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(10000)

    def read(self):
        return json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'scheduled': []}

    def tick(self):
        try:
            data = self.read(); now = dt.datetime.now()
            commands = {c.id: c for c in self.store.all()}
            for row in data.get('scheduled', []):
                row.setdefault('id', str(uuid.uuid4()))
                if not row.get('enabled', True) or row['id'] in self.active.values(): continue
                command = commands.get(row.get('command_id'))
                if not command: row['last_result'] = 'Command missing'; continue
                if not row.get('next_run'):
                    # Preserve a daily run missed earlier today when catch-up is enabled.
                    due = next_due(row, now)
                    if row.get('catch_up', True) and not row.get('last_run'):
                        if int(row.get('interval_minutes', 0)) > 0: due = now
                        elif due.date() > now.date(): due -= dt.timedelta(days=1)
                    row['next_run'] = due.isoformat()
                due = dt.datetime.fromisoformat(row['next_run'])
                if now < due: continue
                if not row.get('catch_up', True) and (now - due).total_seconds() > 60:
                    row['next_run'] = next_due(row, now).isoformat(); continue
                if any(c.id == command.id for c in self.pm.commands.values()): continue
                try:
                    if command.template_vars or command.input_schema: raise ValueError('Save a profile with resolved input values for scheduling')
                    self.pm.last_started_pid = None
                    self.runner.run(command)
                    pid = self.pm.last_started_pid
                    row['last_run'] = now.isoformat(); row['next_run'] = next_due(row, now).isoformat()
                    if pid is not None: self.active[pid] = row['id']
                    else: row['last_result'] = 'Completed'; row['attempt'] = 0
                except Exception as exc:
                    self.failed(row, str(exc), now)
            atomic_json(self.path, data)
        except Exception as exc:
            # Keep timer alive and report configuration failures through the existing log.
            import logging
            logging.getLogger('RudezSuite').exception('Schedule check failed: %s', exc)

    def failed(self, row, message, now):
        row['last_result'] = message
        attempt = int(row.get('attempt', 0))
        if attempt < int(row.get('max_retries', 0)):
            row['attempt'] = attempt + 1
            row['next_run'] = (now + dt.timedelta(seconds=30 * (attempt + 1))).isoformat()
        else:
            row['attempt'] = 0; row['next_run'] = next_due(row, now).isoformat()

    def finished(self, pid, code):
        key = self.active.pop(pid, None)
        if key is None: return
        data = self.read()
        row = next((r for r in data['scheduled'] if r['id'] == key), None)
        if row:
            if code: self.failed(row, f'Exit {code}', dt.datetime.now())
            else: row.update(last_result='Completed', attempt=0)
            atomic_json(self.path, data)
