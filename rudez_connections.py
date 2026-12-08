"""Read-only connection checks with bounded timeouts and environment-based credentials."""
import json
import os
import time
import urllib.request
from pathlib import Path
from PySide6 import QtCore, QtWidgets
from rudez_jobs import atomic_json


def test_connection(config):
    started=time.monotonic(); kind=config.get('type','HTTP')
    if kind=='Outlook':
        import pythoncom
        pythoncom.CoInitialize()
        try:
            import win32com.client
            namespace=win32com.client.Dispatch('Outlook.Application').GetNamespace('MAPI')
            return f'Outlook connected: {namespace.Folders.Count} store(s)'
        finally: pythoncom.CoUninitialize()
    url=config.get('url','')
    if not url.startswith(('https://','http://')): raise ValueError('Enter an HTTP or HTTPS endpoint')
    headers={'User-Agent':'RudezSuite-Connection-Test'}
    variable=config.get('credential_env','').strip()
    if variable:
        token=os.environ.get(variable)
        if not token: raise ValueError('Credential environment variable is not set: '+variable)
        headers['Authorization']='Bearer '+token
    request=urllib.request.Request(url,headers=headers)
    with urllib.request.urlopen(request,timeout=min(30,max(1,int(config.get('timeout',10))))) as response:
        return f'Connected: HTTP {response.status}, {response.headers.get("Content-Type", "unknown type")}, {time.monotonic()-started:.2f}s'


class ConnectionWorker(QtCore.QThread):
    result=QtCore.Signal(str,bool)
    def __init__(self,config,parent): super().__init__(parent); self.config=config
    def run(self):
        try: self.result.emit(test_connection(self.config),True)
        except Exception as exc:
            # Do not echo URLs or header values, which may contain secrets.
            self.result.emit('Connection failed: '+type(exc).__name__+('. Check endpoint, credentials, proxy, and service availability.'),False)


class Connections(QtWidgets.QWidget):
    def __init__(self,manager):
        super().__init__(); self.manager=manager; self.path=manager.jobs.path.parent/'connections.json'
        self.config=json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        self.list=QtWidgets.QComboBox(); self.list.addItems(self.config)
        self.name=QtWidgets.QLineEdit(); self.kind=QtWidgets.QComboBox(); self.kind.addItems(['HTTP','Outlook'])
        self.url=QtWidgets.QLineEdit(); self.credential=QtWidgets.QLineEdit()
        self.timeout=QtWidgets.QSpinBox(); self.timeout.setRange(1,30); self.timeout.setValue(10)
        self.output=QtWidgets.QPlainTextEdit(); self.output.setReadOnly(True)
        form=QtWidgets.QFormLayout(self)
        for label,w in [('Saved connection',self.list),('Name',self.name),('Type',self.kind),('Endpoint URL',self.url),('Bearer token environment variable',self.credential),('Timeout (seconds)',self.timeout)]: form.addRow(label,w)
        save=QtWidgets.QPushButton('Save connection'); save.clicked.connect(self.save); form.addRow(save)
        self.test=QtWidgets.QPushButton('Test connection'); self.test.clicked.connect(self.run); form.addRow(self.test); form.addRow(self.output)
        self.list.currentTextChanged.connect(self.select); self.select()

    def values(self): return dict(type=self.kind.currentText(),url=self.url.text(),credential_env=self.credential.text(),timeout=self.timeout.value())
    def select(self):
        name=self.list.currentText(); config=self.config.get(name,{})
        self.name.setText(name); self.kind.setCurrentText(config.get('type','HTTP')); self.url.setText(config.get('url','')); self.credential.setText(config.get('credential_env','')); self.timeout.setValue(config.get('timeout',10))

    def save(self):
        if not self.name.text().strip(): return
        name=self.name.text().strip(); self.config[name]=self.values(); atomic_json(self.path,self.config)
        self.list.blockSignals(True); self.list.clear(); self.list.addItems(self.config); self.list.setCurrentText(name); self.list.blockSignals(False)

    def run(self):
        self.test.setEnabled(False); self.worker=ConnectionWorker(self.values(),self)
        job=self.manager.jobs.start('Connection: '+self.name.text(),'Integration')
        self.worker.result.connect(lambda text,ok:self.manager.jobs.finish(job,0 if ok else 1,text))
        self.worker.result.connect(lambda text,ok:self.output.setPlainText(text))
        self.worker.finished.connect(lambda:self.test.setEnabled(True)); self.worker.start()
