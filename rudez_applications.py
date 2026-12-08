"""Application picking and saved launch groups without shell command construction."""
import json
import os
from pathlib import Path
import uuid
from PySide6 import QtCore, QtWidgets
from rudez_controls import FlowLayout, scroll_content
from rudez_execution import split_arguments
from rudez_jobs import atomic_json


def start_menu_apps():
    roots = [Path(os.environ.get(key, '')) / 'Microsoft/Windows/Start Menu/Programs' for key in ('APPDATA','PROGRAMDATA') if os.environ.get(key)]
    found = {}
    for root in roots:
        if not root.is_dir(): continue
        for path in root.rglob('*.lnk'):
            found[str(path).casefold()] = dict(name=path.stem, path=str(path))
    return sorted(found.values(), key=lambda row: row['name'].casefold())


def resolve_shortcut(path):
    """Keep the shortcut saved so its current target is resolved on each launch."""
    if Path(path).suffix.lower() != '.lnk': return str(path), [], ''
    try:
        import win32com.client
        link = win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(path))
        target = str(link.TargetPath)
        if target and Path(target).is_file() and Path(target).suffix.lower() in {'.exe','.com'}:
            return target, split_arguments(str(link.Arguments)), str(link.WorkingDirectory)
    except Exception:
        pass
    # Advertised/Store shortcuts require ShellExecute and may reuse an existing process.
    return str(path), [], ''


class ApplicationPicker(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent); self.setWindowTitle('Choose Applications from Start Menu'); self.resize(620,520)
        self.search = QtWidgets.QLineEdit(); self.search.setPlaceholderText('Find an installed application...')
        self.list = QtWidgets.QListWidget(); self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.apps = start_menu_apps()
        layout = QtWidgets.QVBoxLayout(self); layout.addWidget(self.search); layout.addWidget(self.list)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.search.textChanged.connect(self.refresh); self.refresh()

    def refresh(self):
        self.list.clear()
        for row in self.apps:
            if self.search.text().casefold() not in row['name'].casefold(): continue
            item = QtWidgets.QListWidgetItem(row['name']); item.setToolTip(row['path']); item.setData(QtCore.Qt.ItemDataRole.UserRole,row)
            self.list.addItem(item)

    def selected_apps(self): return [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()]


class ApplicationEditor(QtWidgets.QDialog):
    def __init__(self, row, parent=None):
        super().__init__(parent); self.setWindowTitle('Application Settings'); self.resize(640,350)
        self.row = dict(row)
        self.name = QtWidgets.QLineEdit(row.get('name',''))
        self.path = QtWidgets.QLineEdit(row.get('path',''))
        self.args = QtWidgets.QLineEdit(json.dumps(row.get('args',[])))
        self.cwd = QtWidgets.QLineEdit(row.get('cwd',''))
        self.env = QtWidgets.QPlainTextEdit(json.dumps(row.get('env',{}),indent=2))
        form = QtWidgets.QFormLayout()
        form.addRow('Name',self.name)
        for label,field,callback in [('Application or shortcut',self.path,self.choose_file),('Working folder (optional)',self.cwd,self.choose_folder)]:
            panel = QtWidgets.QWidget(); layout = QtWidgets.QHBoxLayout(panel); layout.setContentsMargins(0,0,0,0)
            browse = QtWidgets.QPushButton('Browse...'); browse.clicked.connect(callback)
            layout.addWidget(field,1); layout.addWidget(browse); form.addRow(label,panel)
        form.addRow('Arguments (JSON array)',self.args); form.addRow('Environment (optional JSON)',self.env)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Save | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate); buttons.rejected.connect(self.reject)
        layout = QtWidgets.QVBoxLayout(self); layout.addLayout(form); layout.addWidget(buttons); scroll_content(self)

    def choose_file(self):
        path,_ = QtWidgets.QFileDialog.getOpenFileName(self,'Choose application','','Applications (*.exe *.com *.lnk);;All files (*)')
        if path: self.path.setText(path)

    def choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self,'Choose working folder')
        if path: self.cwd.setText(path)

    def validate(self):
        try:
            if not self.name.text().strip() or not Path(self.path.text()).is_file(): raise ValueError('Enter a name and choose an existing application/shortcut')
            args = split_arguments(self.args.text()); env = json.loads(self.env.toPlainText())
            if not isinstance(env,dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in env.items()): raise ValueError('Environment must contain string names and values')
            if self.cwd.text() and not Path(self.cwd.text()).is_dir(): raise ValueError('Working folder does not exist')
            self.row.update(name=self.name.text().strip(),path=self.path.text(),args=args,cwd=self.cwd.text(),env=env)
            self.accept()
        except Exception as exc: QtWidgets.QMessageBox.warning(self,'Application Settings',str(exc))


class Applications(QtWidgets.QWidget):
    def __init__(self,manager):
        super().__init__(); self.manager = manager
        self.path = manager.jobs.path.parent / 'applications.json'
        self.data = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {'applications':[],'groups':[]}
        self.group = QtWidgets.QComboBox()
        self.search = QtWidgets.QLineEdit(); self.search.setPlaceholderText('Find a saved application...')
        self.list = QtWidgets.QListWidget(); self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.status = QtWidgets.QLabel(); self.status.setWordWrap(True)
        self.icons = QtWidgets.QFileIconProvider()
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout(); form.addRow('Launch group',self.group); form.addRow('Search',self.search); layout.addLayout(form)
        buttons = FlowLayout()
        for label,callback in [('Browse Applications...',self.browse),('Choose from Start Menu...',self.pick),('Edit Selected',self.edit),('Remove Selected',self.remove),('Save Selected as Group',self.save_group),('Delete Group',self.delete_group),('Add Selected to Commands',self.add_commands),('Start Selected',self.launch)]:
            button = QtWidgets.QPushButton(label); button.clicked.connect(callback); buttons.addWidget(button)
        layout.addLayout(buttons); layout.addWidget(self.list,1); layout.addWidget(self.status)
        self.search.textChanged.connect(self.refresh_apps); self.group.currentIndexChanged.connect(self.select_group)
        self.list.itemDoubleClicked.connect(lambda item:self.launch([item.data(QtCore.Qt.ItemDataRole.UserRole)]))
        self.refresh_groups(); self.refresh_apps()

    def save(self): atomic_json(self.path,self.data)

    def refresh_groups(self):
        key = self.group.currentData(); self.group.blockSignals(True)
        self.group.clear(); self.group.addItem('Select applications manually',None)
        for group in self.data['groups']: self.group.addItem(group['name'],group['id'])
        index = self.group.findData(key); self.group.setCurrentIndex(max(0,index)); self.group.blockSignals(False)

    def refresh_apps(self):
        selected = set(self.selected_ids()); self.list.clear()
        for row in self.data['applications']:
            if self.search.text().casefold() not in (row['name']+' '+row['path']).casefold(): continue
            item = QtWidgets.QListWidgetItem(self.icons.icon(QtCore.QFileInfo(row['path'])),row['name'])
            item.setData(QtCore.Qt.ItemDataRole.UserRole,row['id']); item.setToolTip(row['path']); self.list.addItem(item)
            if row['id'] in selected: item.setSelected(True)

    def selected_ids(self): return [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()]

    def add_apps(self,rows):
        existing = {str(Path(r['path']).resolve()).casefold():r for r in self.data['applications']}
        selected = set()
        for row in rows:
            key = str(Path(row['path']).resolve()).casefold()
            if key not in existing:
                row = dict(id=str(uuid.uuid4()),args=[],cwd='',env={},**row)
                self.data['applications'].append(row); existing[key]=row
            selected.add(existing[key]['id'])
        self.save(); self.search.clear(); self.refresh_apps(); self.list.clearSelection()
        for index in range(self.list.count()):
            item=self.list.item(index); item.setSelected(item.data(QtCore.Qt.ItemDataRole.UserRole) in selected)

    def browse(self):
        paths,_ = QtWidgets.QFileDialog.getOpenFileNames(self,'Choose one or more applications','','Applications (*.exe *.com *.lnk);;All files (*)')
        self.add_apps([dict(name=Path(path).stem,path=path) for path in paths])

    def pick(self):
        dialog = ApplicationPicker(self)
        if dialog.exec()==QtWidgets.QDialog.DialogCode.Accepted: self.add_apps(dialog.selected_apps())

    def edit(self):
        ids=self.selected_ids()
        if len(ids)!=1: self.status.setText('Select one application to edit.'); return
        row=next(r for r in self.data['applications'] if r['id']==ids[0]); dialog=ApplicationEditor(row,self)
        if dialog.exec()==QtWidgets.QDialog.DialogCode.Accepted:
            row.update(dialog.row); self.save(); self.refresh_apps()

    def remove(self):
        ids=set(self.selected_ids())
        if not ids: return
        if QtWidgets.QMessageBox.question(self,'Remove applications',f'Remove {len(ids)} saved application(s)? Installed applications will not be uninstalled.')!=QtWidgets.QMessageBox.StandardButton.Yes:return
        self.data['applications']=[r for r in self.data['applications'] if r['id'] not in ids]
        for group in self.data['groups']: group['applications']=[key for key in group['applications'] if key not in ids]
        self.save();self.refresh_apps()

    def save_group(self):
        ids=self.selected_ids()
        if not ids: self.status.setText('Select one or more applications first.');return
        name,ok=QtWidgets.QInputDialog.getText(self,'Save Launch Group','Group name:',text=self.group.currentText() if self.group.currentData() else '')
        if not ok or not name.strip():return
        group=next((g for g in self.data['groups'] if g['name']==name.strip()),None)
        if group is None:
            group=dict(id=str(uuid.uuid4()),name=name.strip());self.data['groups'].append(group)
        group['applications']=ids;self.save();self.refresh_groups();self.group.setCurrentIndex(self.group.findData(group['id']))

    def delete_group(self):
        key=self.group.currentData()
        if not key:return
        if QtWidgets.QMessageBox.question(self,'Delete Group','Remove this saved launch group?')!=QtWidgets.QMessageBox.StandardButton.Yes:return
        self.data['groups']=[g for g in self.data['groups'] if g['id']!=key];self.save();self.refresh_groups()

    def select_group(self):
        group=next((g for g in self.data['groups'] if g['id']==self.group.currentData()),None)
        if group is None:return
        self.search.clear();self.list.clearSelection()
        for index in range(self.list.count()):
            item=self.list.item(index);item.setSelected(item.data(QtCore.Qt.ItemDataRole.UserRole) in group['applications'])

    def command(self,row):
        import sys
        suite=sys.modules[self.manager.__class__.__module__]
        return suite.Command(id='application-'+row['id'],name=row['name'],category='Applications',type='application',payload=row['path'],args=row.get('args',[]),cwd=row.get('cwd',''),env=row.get('env',{}),risk_level='Opens Apps',description='Saved application launcher')

    def add_commands(self):
        ids=set(self.selected_ids())
        for row in self.data['applications']:
            if row['id'] in ids:self.manager._store.upsert(self.command(row))
        self.status.setText(f'{len(ids)} application command(s) saved in Command Center.')

    def launch(self,ids=None):
        if not isinstance(ids,list):ids=self.selected_ids()
        rows=[r for r in self.data['applications'] if r['id'] in ids]
        if not rows:self.status.setText('Select one or more applications, or choose a saved group.');return
        started=[];failed=[]
        if QtWidgets.QMessageBox.question(self,'Start Applications','Start these applications?\n\n'+'\n'.join(r['name'] for r in rows))!=QtWidgets.QMessageBox.StandardButton.Yes:return
        for row in rows:
            try:self.manager._launch_command(self.command(row));started.append(row['name'])
            except Exception as exc:failed.append(row['name']+': '+str(exc))
        self.status.setText('Started: '+(', '.join(started) or 'none')+ ('\nFailed: '+'; '.join(failed) if failed else ''))
