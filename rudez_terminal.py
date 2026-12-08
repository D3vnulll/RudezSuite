"""ConPTY terminal with VT parsing, direct keyboard input and resize handling."""
import os
import json
import threading
from PySide6 import QtCore, QtGui, QtWidgets
from rudez_controls import FlowLayout
from rudez_jobs import atomic_json


class RainbowHighlighter(QtGui.QSyntaxHighlighter):
    """Color the rendered screen without modifying terminal input, VT state or logs."""
    def __init__(self, terminal):
        super().__init__(terminal.document())
        self.terminal = terminal
        self.enabled = False

    def highlightBlock(self, text):
        if not self.enabled: return
        dark = self.terminal.palette().color(QtGui.QPalette.ColorRole.Base).lightnessF() < .5
        row = self.currentBlock().blockNumber()
        for column in range(len(text)):
            hue = (row * .055 + column * .012) % 1.0
            color = QtGui.QColor.fromHsvF(hue, .72 if dark else .88, 1.0 if dark else .62)
            self.setFormat(column, 1, color)


class TerminalView(QtWidgets.QPlainTextEdit):
    received = QtCore.Signal(str)
    ended = QtCore.Signal(int)

    def __init__(self, command, hub, cwd=None):
        super().__init__()
        import pyte
        from winpty import PtyProcess
        self.setReadOnly(True)
        self.setFont(QtGui.QFont('Consolas', 11))
        self.screen_model = pyte.Screen(100, 30)
        self.stream = pyte.Stream(self.screen_model)
        self.rainbow = RainbowHighlighter(self)
        self.proc = PtyProcess.spawn(command, cwd=cwd or os.getcwd(), dimensions=(30, 100), backend=1)
        self.hub = hub
        self.job = hub.start(command, 'Terminal', stop=self.stop)
        self.transcript = ''
        self.received.connect(self.render)
        self.ended.connect(lambda code: hub.finish(self.job, code, self.transcript))
        threading.Thread(target=self.read_loop, daemon=True).start()

    def read_loop(self):
        try:
            while True:
                text = self.proc.read(4096)
                if not text: break
                self.received.emit(text)
        except EOFError:
            pass
        except Exception as exc:
            self.received.emit(str(exc))
        self.ended.emit(self.proc.exitstatus or 0)

    def render(self, text):
        self.transcript = (self.transcript + text)[-100000:]
        self.stream.feed(text)
        self.setPlainText('\n'.join(self.screen_model.display))
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Down, n=self.screen_model.cursor.y)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.Right, n=self.screen_model.cursor.x)
        self.setTextCursor(cursor)

    def set_rainbow(self, enabled):
        self.rainbow.enabled = bool(enabled)
        self.rainbow.rehighlight()

    def keyPressEvent(self, event):
        keys = {QtCore.Qt.Key.Key_Return:'\r', QtCore.Qt.Key.Key_Enter:'\r', QtCore.Qt.Key.Key_Backspace:'\x7f',
                QtCore.Qt.Key.Key_Up:'\x1b[A', QtCore.Qt.Key.Key_Down:'\x1b[B', QtCore.Qt.Key.Key_Right:'\x1b[C',
                QtCore.Qt.Key.Key_Left:'\x1b[D', QtCore.Qt.Key.Key_Tab:'\t', QtCore.Qt.Key.Key_Escape:'\x1b'}
        if event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier:
            if event.key() == QtCore.Qt.Key.Key_V:
                self.proc.write(QtWidgets.QApplication.clipboard().text()); return
            if event.key() == QtCore.Qt.Key.Key_C and self.textCursor().hasSelection():
                self.copy(); return
            if QtCore.Qt.Key.Key_A <= event.key() <= QtCore.Qt.Key.Key_Z:
                self.proc.write(chr(event.key() - QtCore.Qt.Key.Key_A + 1)); return
        self.proc.write(keys.get(event.key(), event.text()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'proc') and self.proc.isalive():
            metrics = self.fontMetrics()
            cols = max(20, self.viewport().width() // max(1, metrics.horizontalAdvance('M')))
            rows = max(5, self.viewport().height() // metrics.height())
            self.screen_model.resize(rows, cols)
            self.proc.setwinsize(rows, cols)

    def stop(self):
        if self.proc.isalive(): self.proc.terminate(force=True)


class TerminalPage(QtWidgets.QWidget):
    def __init__(self, hub):
        super().__init__()
        self.hub = hub
        self.tabs = QtWidgets.QTabWidget(); self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.command = QtWidgets.QLineEdit('powershell.exe -NoLogo')
        self.settings_path = hub.path.parent / 'terminal_settings.json'
        try:
            settings = json.loads(self.settings_path.read_text(encoding='utf-8')) if self.settings_path.exists() else {}
        except (ValueError, OSError): settings = {}
        self.rainbow_toggle = QtWidgets.QCheckBox('Rainbow')
        self.rainbow_toggle.setToolTip('Apply lolcat-style rainbow colors to terminal output')
        self.rainbow_toggle.setChecked(bool(settings.get('rainbow', False)))
        self.rainbow_toggle.toggled.connect(self.set_rainbow)
        button = QtWidgets.QPushButton('Open Terminal'); button.clicked.connect(self.open_terminal)
        row = FlowLayout(); row.addWidget(self.command); row.addWidget(button); row.addWidget(self.rainbow_toggle)
        layout = QtWidgets.QVBoxLayout(self); layout.addLayout(row); layout.addWidget(self.tabs, 1)

    def open_terminal(self):
        try:
            terminal = TerminalView(self.command.text(), self.hub)
            terminal.set_rainbow(self.rainbow_toggle.isChecked())
            self.tabs.addTab(terminal, 'Terminal'); self.tabs.setCurrentWidget(terminal); terminal.setFocus()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, 'Terminal', str(exc))

    def set_rainbow(self, enabled):
        atomic_json(self.settings_path, {'rainbow': bool(enabled)})
        for index in range(self.tabs.count()): self.tabs.widget(index).set_rainbow(enabled)

    def close_tab(self, index):
        terminal = self.tabs.widget(index)
        terminal.stop(); self.tabs.removeTab(index); terminal.deleteLater()
