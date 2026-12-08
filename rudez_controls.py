"""Command entry, runtime settings and screen-aware window sizing."""
import json
import uuid
from PySide6 import QtCore, QtWidgets
from rudez_execution import CONFIG, runtimes, script_argv, split_arguments


class FlowLayout(QtWidgets.QLayout):
    """Wrap controls at their natural width instead of clipping a horizontal row."""
    def __init__(self, parent=None):
        super().__init__(parent); self.items = []; self.setSpacing(6)

    def addItem(self, item): self.items.append(item)
    def addWidget(self, widget, *args): super().addWidget(widget)
    def count(self): return len(self.items)
    def itemAt(self, index): return self.items[index] if index < len(self.items) else None
    def takeAt(self, index): return self.items.pop(index) if index < len(self.items) else None
    def addStretch(self, stretch=0): pass
    def addSpacing(self, size): pass
    def hasHeightForWidth(self): return True
    def expandingDirections(self): return QtCore.Qt.Orientation(0)
    def heightForWidth(self, width): return self.arrange(QtCore.QRect(0, 0, width, 0), True)
    def sizeHint(self): return self.minimumSize()
    def minimumSize(self):
        size = QtCore.QSize()
        for item in self.items: size = size.expandedTo(item.minimumSize())
        return size

    def setGeometry(self, rect):
        super().setGeometry(rect); self.arrange(rect, False)

    def arrange(self, rect, test):
        x, y, height = rect.x(), rect.y(), 0
        for item in self.items:
            if item.isEmpty(): continue
            size = item.sizeHint()
            if item.widget(): size = size.boundedTo(item.widget().maximumSize())
            size.setWidth(min(size.width(), max(1, rect.width())))
            if x > rect.x() and x + size.width() > rect.right():
                x = rect.x(); y += height + self.spacing(); height = 0
            if not test: item.setGeometry(QtCore.QRect(QtCore.QPoint(x, y), size))
            x += size.width() + self.spacing(); height = max(height, size.height())
        return y + height - rect.y()


class ScreenGuard(QtCore.QObject):
    def eventFilter(self, obj, event):
        if event.type() != QtCore.QEvent.Type.Show: return False
        from shiboken6 import isValid
        if not isValid(obj): return False
        if isinstance(obj, QtWidgets.QWidget) and obj.isWindow() and event.type() == QtCore.QEvent.Type.Show:
            if isinstance(obj, QtWidgets.QDialog) and not isinstance(obj, QtWidgets.QMessageBox) and not obj.property('screenScrollable'):
                scroll_content(obj)
            for combo in obj.findChildren(QtWidgets.QComboBox):
                combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(12)
                combo.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
            screen = obj.screen().availableGeometry()
            obj.setMinimumSize(0, 0)
            obj.resize(min(obj.width(), screen.width() - 24), min(obj.height(), screen.height() - 48))
            frame = obj.frameGeometry()
            obj.move(max(screen.left(), min(obj.x(), screen.right() - frame.width())),
                     max(screen.top(), min(obj.y(), screen.bottom() - frame.height())))
        return False


class DropRouter(QtCore.QObject):
    def __init__(self, manager): super().__init__(manager); self.manager = manager
    def eventFilter(self, obj, event):
        if event.type() not in {QtCore.QEvent.Type.DragEnter, QtCore.QEvent.Type.Drop}: return False
        from shiboken6 import isValid
        if not isValid(self.manager) or not isValid(obj): return False
        if isinstance(obj, QtWidgets.QWidget) and (obj is self.manager or self.manager.isAncestorOf(obj)):
            if event.type() == QtCore.QEvent.Type.DragEnter and event.mimeData().hasUrls():
                event.acceptProposedAction(); return True
            if event.type() == QtCore.QEvent.Type.Drop and event.mimeData().hasUrls():
                self.manager.dropEvent(event); return True
        return False


def scroll_content(widget):
    """Keep every control reachable when a layout exceeds the available screen."""
    layout = widget.layout()
    if layout is None or widget.property('screenScrollable'):
        return
    widget.setProperty('screenScrollable', True)
    contents = QtWidgets.QWidget()
    contents.setLayout(layout)
    scroll = QtWidgets.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(contents)
    outer = QtWidgets.QVBoxLayout(widget)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addWidget(scroll)


class RunCommandDialog(QtWidgets.QDialog):
    def __init__(self, manager):
        super().__init__(manager)
        self.manager = manager
        self.setWindowTitle('Run Command')
        self.resize(700, 550)
        tabs = QtWidgets.QTabWidget()
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        self.mode = QtWidgets.QComboBox()
        self.mode.addItems(['Script (auto)', 'Shell command', *runtimes()])
        self.payload = QtWidgets.QLineEdit()
        self.args = QtWidgets.QLineEdit('[]')
        self.cwd = QtWidgets.QLineEdit()
        self.env = QtWidgets.QPlainTextEdit('{}')
        self.save = QtWidgets.QCheckBox('Save as command')
        for label, field in [('Runtime', self.mode), ('Script or command', self.payload), ('Arguments (JSON array)', self.args), ('Working folder', self.cwd), ('Environment (JSON)', self.env), ('', self.save)]:
            form.addRow(label, field)
        browse = QtWidgets.QPushButton('Choose Script')
        browse.clicked.connect(self.browse)
        form.addRow(browse)
        run = QtWidgets.QPushButton('Run')
        run.clicked.connect(self.run)
        form.addRow(run)
        self.editor = QtWidgets.QPlainTextEdit(json.dumps(runtimes(), indent=2))
        runtime_page = QtWidgets.QWidget()
        runtime_layout = QtWidgets.QVBoxLayout(runtime_page)
        runtime_layout.addWidget(self.editor)
        save = QtWidgets.QPushButton('Save Runtimes')
        save.clicked.connect(self.save_runtimes)
        runtime_layout.addWidget(save)
        tabs.addTab(page, 'Run')
        tabs.addTab(runtime_page, 'Runtimes')
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(tabs)
        scroll_content(self)

    def browse(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Choose Script')
        if path:
            self.payload.setText(path)

    def save_runtimes(self):
        try:
            data = json.loads(self.editor.toPlainText())
            for entry in data.values():
                assert isinstance(entry['executable'], str) and isinstance(entry['extensions'], list)
                assert isinstance(entry.get('args', []), list)
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            temp = CONFIG.with_suffix('.tmp')
            temp.write_text(json.dumps(data, indent=2), encoding='utf-8')
            temp.replace(CONFIG)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Runtimes', str(exc))

    def run(self):
        try:
            from rudez_suite import Command
            command = Command(id=str(uuid.uuid4()), name=self.payload.text(), category='User Commands',
                              type='shell' if self.mode.currentText() == 'Shell command' else 'script',
                              payload=self.payload.text(), args=split_arguments(self.args.text()),
                              cwd=self.cwd.text(), env=json.loads(self.env.toPlainText()),
                              runtime='auto' if self.mode.currentIndex() < 2 else self.mode.currentText())
            if self.manager._confirm_preflight(command):
                if self.save.isChecked():
                    self.manager._store.upsert(command)
                # Use the running application's Runner, including when started as __main__.
                self.manager._launch_command(command)
                self.accept()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Run Command', str(exc))
