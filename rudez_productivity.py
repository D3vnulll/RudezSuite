"""Workspace productivity pages and validated typed command inputs."""
import copy
import dataclasses
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from PySide6 import QtCore, QtGui, QtWidgets
from rudez_controls import FlowLayout, scroll_content
from rudez_jobs import atomic_json


def load(path, default):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else copy.deepcopy(default)


def compare_outputs(first, second, ignore_patterns=()):
    def clean(text):
        for pattern in ignore_patterns: text = re.sub(pattern, '', text, flags=re.MULTILINE)
        return text.splitlines(keepends=True)
    return ''.join(difflib.unified_diff(clean(first), clean(second), fromfile='Earlier run', tofile='Later run')) or 'No differences.'


class TypedInputs(QtWidgets.QDialog):
    def __init__(self, schema, parent=None):
        super().__init__(parent); self.setWindowTitle('Command Inputs'); self.schema = schema; self.fields = {}
        form = QtWidgets.QFormLayout()
        for spec in schema:
            name, kind = spec['name'], spec.get('type', 'text')
            default = spec.get('default', '')
            if kind == 'choice':
                widget = QtWidgets.QComboBox(); widget.addItems([str(v) for v in spec.get('choices', [])]); widget.setCurrentText(str(default))
            elif kind == 'number':
                widget = QtWidgets.QSpinBox(); widget.setRange(int(spec.get('min', -1000000)), int(spec.get('max', 1000000))); widget.setValue(int(default or 0))
            elif kind == 'checkbox':
                widget = QtWidgets.QCheckBox(); widget.setChecked(bool(default))
            elif kind == 'date':
                widget = QtWidgets.QDateEdit(); widget.setCalendarPopup(True); widget.setDisplayFormat('yyyy-MM-dd')
                widget.setDate(QtCore.QDate.fromString(str(default), 'yyyy-MM-dd') if default else QtCore.QDate.currentDate())
            else:
                widget = QtWidgets.QLineEdit(str(default))
                if kind == 'password': widget.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
            self.fields[name] = widget
            if kind in {'file', 'folder'}:
                row = QtWidgets.QWidget(); layout = QtWidgets.QHBoxLayout(row); layout.setContentsMargins(0,0,0,0)
                choose = QtWidgets.QPushButton('Browse'); choose.clicked.connect(lambda checked=False, w=widget, k=kind: self.browse(w,k))
                layout.addWidget(widget); layout.addWidget(choose); form.addRow(spec.get('label', name), row)
            else: form.addRow(spec.get('label', name), widget)
        self.error = QtWidgets.QLabel(); self.error.setWordWrap(True)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate); buttons.rejected.connect(self.reject)
        layout = QtWidgets.QVBoxLayout(self); layout.addLayout(form); layout.addWidget(self.error); layout.addWidget(buttons)
        self.resize(520, 400); scroll_content(self)

    def browse(self, widget, kind):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, 'Choose folder') if kind == 'folder' else QtWidgets.QFileDialog.getOpenFileName(self, 'Choose file')[0]
        if path: widget.setText(path)

    def values(self):
        result = {}
        for spec in self.schema:
            widget = self.fields[spec['name']]; kind = spec.get('type', 'text')
            if kind == 'choice': value = widget.currentText()
            elif kind == 'number': value = widget.value()
            elif kind == 'checkbox': value = widget.isChecked()
            elif kind == 'date': value = widget.date().toString('yyyy-MM-dd')
            else: value = widget.text()
            result[spec['name']] = value
        return result

    def validate(self):
        values = self.values()
        for spec in self.schema:
            value = values[spec['name']]
            if spec.get('required') and (value == '' or value is False):
                self.error.setText('Required: ' + spec['name']); return
            if spec.get('must_exist') and spec.get('type') in {'file','folder'} and not Path(value).exists():
                self.error.setText('Path does not exist: ' + str(value)); return
            if spec.get('pattern') and not re.fullmatch(spec['pattern'], str(value)):
                self.error.setText('Invalid value: ' + spec['name']); return
        self.accept()


def prepare_inputs(command, parent):
    schema = command.input_schema or [{'name':v, 'type':'text'} for v in command.template_vars]
    if not schema: return command
    dialog = TypedInputs(schema, parent)
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted: return None
    values = dialog.values()
    def replace(value):
        if isinstance(value, str):
            for name, text in values.items(): value = value.replace('${'+name+'}', str(text)).replace('{'+name+'}', str(text))
            return value
        if isinstance(value, list): return [replace(v) for v in value]
        if isinstance(value, dict): return {k:replace(v) for k,v in value.items()}
        return value
    data = dataclasses.asdict(command)
    for key in ['payload','args','cwd','env']: data[key] = replace(data[key])
    data['template_vars'] = []; data['input_schema'] = []
    return type(command)(**data)


class SearchPage(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        self.query = QtWidgets.QLineEdit(); self.query.setPlaceholderText('Commands, tools, profiles, workflows, settings...')
        self.results = QtWidgets.QListWidget(); self.results.itemActivated.connect(self.activate)
        self.query.textChanged.connect(self.refresh); self.query.returnPressed.connect(lambda: self.activate(self.results.currentItem()))
        layout = QtWidgets.QVBoxLayout(self); layout.addWidget(self.query); layout.addWidget(self.results); self.refresh()

    def refresh(self):
        from rudez_daily_tools import TOOLS
        from rudez_workflows import command_ids
        rows = [('Command', c.name, c.id, f'{c.category} {c.description} {c.tags}') for c in self.manager._store.all()]
        rows += [('Tool', t.name, t.key, t.category) for t in TOOLS]
        base = self.manager.jobs.path.parent
        rows += [('Workflow', w.get('name','Workflow'), w, '') for w in load(base/'workflows.json', {}).get('workflows', [])]
        rows += [('Profile', name, data, '') for name,data in load(base/'command_profiles.json', {}).items()]
        rows += [('Application', row['name'], row, row['path']) for row in load(base/'applications.json', {}).get('applications', [])]
        rows += [('Workspace page', self.manager.workspace_tabs.tabText(i), i, 'theme safety font hotkeys layout runtime' if self.manager.workspace_tabs.tabText(i)=='Settings' else '') for i in range(self.manager.workspace_tabs.count())]
        term = self.query.text().casefold(); self.results.clear()
        rows.sort(key=lambda r: (not r[1].casefold().startswith(term), r[1].casefold()))
        for kind,name,key,extra in rows:
            if term and not all(token in f'{name} {kind} {extra}'.casefold() for token in term.split()): continue
            item = QtWidgets.QListWidgetItem(f'{name} — {kind}'); item.setData(QtCore.Qt.ItemDataRole.UserRole, (kind,key)); self.results.addItem(item)
        if self.results.count(): self.results.setCurrentRow(0)

    def activate(self, item):
        if not item: return
        kind,key = item.data(QtCore.Qt.ItemDataRole.UserRole)
        try:
            if kind == 'Workspace page': self.manager.workspace_tabs.setCurrentIndex(key)
            elif kind == 'Application': self.manager.applications_page.launch([key['id']])
            elif kind == 'Workflow': self.manager._run_workflow_definition(key)
            elif kind == 'Tool':
                from rudez_daily_tools import DailyToolsDialog
                dialog = DailyToolsDialog(self.manager)
                for i in range(dialog.tool_list.count()):
                    if dialog.tool_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole) == key: dialog.tool_list.setCurrentRow(i); break
                dialog.exec()
            else:
                suite = sys.modules[self.manager.__class__.__module__]
                command = suite.CommandStore._command_from_dict(key) if kind == 'Profile' else next(c for c in self.manager._store.all() if c.id == key)
                if self.manager._confirm_preflight(command):
                    prepared = self.manager._prepare_command(command)
                    if prepared: self.manager._launch_command(prepared)
        except Exception as exc: QtWidgets.QMessageBox.warning(self, 'Search', str(exc))


class OutputComparison(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager = manager
        self.first = QtWidgets.QComboBox(); self.second = QtWidgets.QComboBox()
        self.ignore = QtWidgets.QLineEdit(); self.ignore.setPlaceholderText('Optional regex to ignore changing values')
        self.output = QtWidgets.QPlainTextEdit(); self.output.setReadOnly(True)
        buttons = FlowLayout()
        for label, fn in [('Refresh runs', self.refresh), ('Compare', self.compare), ('Save comparison', self.save)]:
            b=QtWidgets.QPushButton(label); b.clicked.connect(fn); buttons.addWidget(b)
        layout=QtWidgets.QVBoxLayout(self); layout.addWidget(self.first); layout.addWidget(self.second); layout.addWidget(self.ignore); layout.addLayout(buttons); layout.addWidget(self.output); self.refresh()

    def refresh(self):
        self.first.clear(); self.second.clear()
        for key,job in reversed(list(self.manager.jobs.jobs.items())):
            title=f"{job['timestamp']} {job['name']} [{job['status']}]"
            self.first.addItem(title,key); self.second.addItem(title,key)
        if self.second.count()>1: self.second.setCurrentIndex(1)

    def compare(self):
        try:
            jobs=self.manager.jobs.jobs
            self.output.setPlainText(compare_outputs(jobs[self.first.currentData()]['output'],jobs[self.second.currentData()]['output'], [self.ignore.text()] if self.ignore.text() else []))
        except Exception as exc: self.output.setPlainText(str(exc))

    def save(self):
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,'Save comparison','','Text (*.txt)')
        if path: Path(path).write_text(self.output.toPlainText(),encoding='utf-8')


class FileOperations(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager=manager; self.plan=[]
        self.folder=QtWidgets.QLineEdit(); self.output=QtWidgets.QPlainTextEdit(); self.output.setReadOnly(True)
        self.journals=QtWidgets.QComboBox()
        layout=QtWidgets.QVBoxLayout(self); layout.addWidget(self.folder)
        row=FlowLayout()
        for label,fn in [('Choose folder',self.choose),('Preview renames',self.preview),('Apply preview',self.apply),('Refresh undo history',self.refresh),('Undo selected',self.undo)]:
            b=QtWidgets.QPushButton(label); b.clicked.connect(fn); row.addWidget(b)
        layout.addLayout(row); layout.addWidget(self.output); layout.addWidget(self.journals); self.refresh()

    def choose(self):
        path=QtWidgets.QFileDialog.getExistingDirectory(self,'Choose folder')
        if path: self.folder.setText(path)

    def preview(self):
        from rudez_fileops import rename_plan
        try:
            self.plan=rename_plan(self.folder.text()); self.output.setPlainText('\n'.join(r['source']+' → '+r['target'] for r in self.plan))
        except Exception as exc: self.output.setPlainText(str(exc))

    def apply(self):
        from rudez_fileops import apply_plan
        if not self.plan: return
        if QtWidgets.QMessageBox.question(self,'Apply renames',f'Apply {len(self.plan)} previewed file renames?') != QtWidgets.QMessageBox.StandardButton.Yes: return
        try:
            journal=apply_plan(self.plan,self.manager.jobs.path.parent/'file_operations'); self.plan=[]; self.output.appendPlainText('Saved undo journal: '+str(journal)); self.refresh()
        except Exception as exc: self.output.appendPlainText(str(exc))

    def refresh(self):
        self.journals.clear()
        for path in sorted((self.manager.jobs.path.parent/'file_operations').glob('*.json'),reverse=True):
            data=load(path,{}); self.journals.addItem(f"{data.get('created')} {data.get('status')}",str(path))

    def undo(self):
        from rudez_fileops import undo
        if not self.journals.currentData(): return
        try: undo(self.journals.currentData()); self.output.appendPlainText('Undo completed.'); self.refresh()
        except Exception as exc: self.output.appendPlainText(str(exc))


class Resources(QtWidgets.QWidget):
    def __init__(self, manager):
        super().__init__(); self.manager=manager; self.samples={}
        self.table=QtWidgets.QTreeWidget(); self.table.setHeaderLabels(['Process','CPU %','Memory MiB','Output inactivity','State'])
        self.quiet=QtWidgets.QSpinBox(); self.quiet.setRange(10,86400); self.quiet.setValue(120); self.quiet.setSuffix(' sec')
        layout=QtWidgets.QVBoxLayout(self); layout.addWidget(self.quiet); layout.addWidget(self.table)
        self.timer=QtCore.QTimer(self); self.timer.timeout.connect(self.refresh); self.timer.start(2000)

    def refresh(self):
        import psutil
        self.table.clear(); pm=self.manager._process_manager
        processes=dict(pm.labels)
        from rudez_terminal import TerminalView
        for view in self.manager.findChildren(TerminalView):
            if view.proc.isalive(): processes[view.proc.pid]='Terminal'
        for pid,label in processes.items():
            try:
                sample=self.samples.setdefault(pid,dict(process=psutil.Process(pid),length=0,last=time.monotonic()))
                process=sample['process']; children=process.children(recursive=True)
                cpu=process.cpu_percent(); memory=process.memory_info().rss+sum(c.memory_info().rss for c in children)
                length=len(pm.job_output.get(pid,''))
                if length != sample['length']: sample.update(length=length,last=time.monotonic())
                quiet=int(time.monotonic()-pm.last_output.get(pid,sample['last']))
                self.table.addTopLevelItem(QtWidgets.QTreeWidgetItem([f'{pid}: {label}',f'{cpu:.1f}',f'{memory/1048576:.1f}',f'{quiet}s','Quiet / waiting (not proof of a stall)' if quiet>=self.quiet.value() else 'Active']))
            except (psutil.Error, OSError): continue
        self.samples={pid:data for pid,data in self.samples.items() if pid in processes}


class InputDesigner(QtWidgets.QWidget):
    def __init__(self,manager):
        super().__init__(); self.manager=manager
        self.command=QtWidgets.QComboBox()
        for c in manager._store.all(): self.command.addItem(c.name,c.id)
        self.table=QtWidgets.QTableWidget(0,5); self.table.setHorizontalHeaderLabels(['Name','Type','Required','Default','Choices (comma separated)'])
        layout=QtWidgets.QVBoxLayout(self); layout.addWidget(self.command); layout.addWidget(self.table)
        row=FlowLayout()
        for label,fn in [('Add field',lambda:self.add()),('Remove field',self.remove),('Save inputs',self.save),('Preview form',self.preview)]:
            b=QtWidgets.QPushButton(label); b.clicked.connect(fn); row.addWidget(b)
        layout.addLayout(row); self.command.currentIndexChanged.connect(self.select); self.select()

    def add(self,spec=None):
        spec=spec or {}; row=self.table.rowCount(); self.table.insertRow(row)
        name_item=QtWidgets.QTableWidgetItem(spec.get('name','')); name_item.setData(QtCore.Qt.ItemDataRole.UserRole,spec)
        self.table.setItem(row,0,name_item)
        kind=QtWidgets.QComboBox(); kind.addItems(['text','file','folder','choice','number','date','checkbox','password']); kind.setCurrentText(spec.get('type','text')); self.table.setCellWidget(row,1,kind)
        required=QtWidgets.QCheckBox(); required.setChecked(spec.get('required',False)); self.table.setCellWidget(row,2,required)
        self.table.setItem(row,3,QtWidgets.QTableWidgetItem(str(spec.get('default',''))))
        self.table.setItem(row,4,QtWidgets.QTableWidgetItem(','.join(spec.get('choices',[]))))

    def select(self):
        self.table.setRowCount(0)
        command=next((c for c in self.manager._store.all() if c.id==self.command.currentData()),None)
        if command:
            for spec in command.input_schema: self.add(spec)

    def remove(self):
        if self.table.currentRow()>=0: self.table.removeRow(self.table.currentRow())

    def schema(self):
        result=[]; names=set()
        for row in range(self.table.rowCount()):
            name=self.table.item(row,0).text().strip(); kind=self.table.cellWidget(row,1).currentText()
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',name) or name in names: raise ValueError('Field names must be unique identifiers')
            names.add(name); default=self.table.item(row,3).text()
            if kind=='number': default=int(default or 0)
            if kind=='checkbox': default=default.lower() in {'true','yes','1'}
            spec=dict(self.table.item(row,0).data(QtCore.Qt.ItemDataRole.UserRole) or {})
            spec.update(name=name,type=kind,required=self.table.cellWidget(row,2).isChecked(),default=default,choices=[v.strip() for v in self.table.item(row,4).text().split(',') if v.strip()]); result.append(spec)
        return result

    def save(self):
        try:
            command=next(c for c in self.manager._store.all() if c.id==self.command.currentData())
            self.manager._store.upsert(dataclasses.replace(command,input_schema=self.schema()))
        except Exception as exc: QtWidgets.QMessageBox.warning(self,'Inputs',str(exc))

    def preview(self):
        try: TypedInputs(self.schema(),self).exec()
        except Exception as exc: QtWidgets.QMessageBox.warning(self,'Inputs',str(exc))


class CompletionActions(QtWidgets.QWidget):
    def __init__(self,manager):
        super().__init__(); self.manager=manager; self.path=manager.jobs.path.parent/'completion_actions.json'
        config=load(self.path,{})
        self.open_folder=QtWidgets.QCheckBox('Open working folder after a successful command'); self.open_folder.setChecked(config.get('open_folder',False))
        self.copy=QtWidgets.QCheckBox('Copy completion summary'); self.copy.setChecked(config.get('copy_summary',False))
        self.result_folder=QtWidgets.QLineEdit(config.get('result_folder','')); self.result_folder.setPlaceholderText('Result folder (blank uses the command working folder)')
        self.failures=QtWidgets.QCheckBox('Open Troubleshooting after a failed command'); self.failures.setChecked(config.get('show_failures',False))
        layout=QtWidgets.QVBoxLayout(self)
        for w in [self.open_folder,self.copy,self.failures]: layout.addWidget(w)
        layout.addWidget(self.result_folder)
        save=QtWidgets.QPushButton('Save completion actions'); save.clicked.connect(self.save); layout.addWidget(save); layout.addStretch()
        manager.jobs.changed.connect(self.changed); self.seen=set(manager.jobs.jobs)

    def save(self): atomic_json(self.path,dict(open_folder=self.open_folder.isChecked(),copy_summary=self.copy.isChecked(),show_failures=self.failures.isChecked(),result_folder=self.result_folder.text()))

    def changed(self):
        config=load(self.path,{})
        for key,job in list(self.manager.jobs.jobs.items()):
            if job['status']=='Running': self.seen.discard(key); continue
            if key in self.seen: continue
            self.seen.add(key)
            if job['kind']!='Command': continue
            if config.get('copy_summary'): QtWidgets.QApplication.clipboard().setText(f"{job['name']}: {job['status']} (exit {job.get('exit_code')})")
            folder=config.get('result_folder') or job.get('cwd')
            if config.get('open_folder') and job['status']=='Completed' and folder and Path(folder).is_dir(): os.startfile(folder)
            if config.get('show_failures') and job['status']=='Failed':
                from rudez_operations import Diagnostics
                page=self.manager.findChild(Diagnostics)
                if page:
                    page.input.setPlainText(job.get('output','')); page.output.setPlainText(__import__('rudez_operations').diagnose(job.get('output','')))
                    self.manager.workspace_tabs.setCurrentWidget(page)


class Workspaces(QtWidgets.QWidget):
    def __init__(self,manager):
        super().__init__(); self.manager=manager
        from rudez_paths import REGISTRY,workspace_registry
        self.registry_path=REGISTRY; self.registry=workspace_registry()
        self.list=QtWidgets.QComboBox(); self.list.addItems(self.registry['workspaces']); self.list.setCurrentText(self.registry['active'])
        self.name=QtWidgets.QLineEdit(); self.folder=QtWidgets.QLineEdit()
        self.defaults=QtWidgets.QPlainTextEdit('{}')
        form=QtWidgets.QFormLayout(self)
        for label,w in [('Workspace',self.list),('New workspace name',self.name),('New data folder',self.folder),('Defaults (cwd and env JSON)',self.defaults)]: form.addRow(label,w)
        for label,fn in [('Create Workspace',self.create),('Save Defaults',self.save),('Switch and Restart',self.switch)]:
            b=QtWidgets.QPushButton(label); b.clicked.connect(fn); form.addRow(b)
        self.list.currentTextChanged.connect(self.select); self.select()

    def select(self):
        base=Path(self.registry['workspaces'][self.list.currentText()]); self.defaults.setPlainText(json.dumps(load(base/'workspace_defaults.json',{}),indent=2))

    def create(self):
        try:
            name=self.name.text().strip(); target=Path(self.folder.text()).expanduser().resolve()
            if not name or not self.folder.text().strip(): raise ValueError('Enter a name and a data folder')
            if name in self.registry['workspaces'] or target.exists() and any(target.iterdir()): raise ValueError('Choose a new name and empty folder')
            target.mkdir(parents=True,exist_ok=True)
            for filename in ['commands.json','settings.json','daily_tools_config.json','workflows.json','command_profiles.json','runtimes.json','applications.json']:
                source=self.manager.jobs.path.parent/filename
                if source.exists(): shutil.copy2(source,target/filename)
            self.registry['workspaces'][name]=str(target); atomic_json(self.registry_path,self.registry)
            self.list.addItem(name); self.list.setCurrentText(name)
        except Exception as exc: QtWidgets.QMessageBox.warning(self,'Workspace',str(exc))

    def save(self):
        try:
            config=json.loads(self.defaults.toPlainText())
            if not isinstance(config.get('env',{}),dict): raise ValueError('env must be an object')
            atomic_json(Path(self.registry['workspaces'][self.list.currentText()])/'workspace_defaults.json',config)
        except Exception as exc: QtWidgets.QMessageBox.warning(self,'Workspace',str(exc))

    def switch(self):
        if QtWidgets.QMessageBox.question(self,'Switch workspace','Restart in this workspace? Scripts/terminals will stop; launched applications will stay open.') != QtWidgets.QMessageBox.StandardButton.Yes: return
        self.registry['active']=self.list.currentText(); atomic_json(self.registry_path,self.registry)
        env=os.environ.copy(); env['RUDEZ_DATA_DIR']=self.registry['workspaces'][self.list.currentText()]
        # Delay startup until the current instance has released its global hotkeys.
        subprocess.Popen([sys.executable,'-c','import time,subprocess,sys; time.sleep(1); subprocess.Popen(sys.argv[1:])',sys.executable,str(Path(__file__).parent/'rudez_suite.py')],env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        QtWidgets.QApplication.instance().quit()
