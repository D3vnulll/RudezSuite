# file: hotkey_commander.py
"""
Hotkey Commander (Windows)

Features:
- Global hotkeys (configurable from Manager):
  - Palette hotkey (default Win+Q) -> opens command palette
  - Manager hotkey (default Alt+X) -> opens Manager GUI
- Manager GUI:
  - Add/Edit/Delete/Run commands
  - Save / Import / Export
  - Configure hotkeys
  - NEW: Minimize to tray button (and Close-to-tray behavior)
  - NEW: Dark mode toggle (applies to all windows; persisted)
- System tray icon with menu

Persistence:
- %APPDATA%\\HotkeyCommander\\commands.json
- %APPDATA%\\HotkeyCommander\\settings.json

Dependencies:
  pip install PySide6
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import datetime
import importlib.metadata
import json
import logging
import os
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
import zipfile
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtGui, QtWidgets
from rudez_execution import script_argv, split_arguments
from rudez_controls import FlowLayout
from rudez_paths import DATA_DIR

APP_NAME = "RudezSuite"
ORG_NAME = "RudezSuite"
APP_DIR = Path(__file__).resolve().parent
BUNDLED_COMMANDS_FILE = APP_DIR / "data" / "bundled_commands.json"
RUN_LOG_FILE = DATA_DIR / "run_log.jsonl"
RECENT_FILE = DATA_DIR / "recent.json"
SCRIPT_MANIFEST_FILE = APP_DIR / "data" / "script_manifest.json"
SCRIPT_AUDIT_FILE = APP_DIR / "SCRIPT_AUDIT.md"
SCRIPT_RUNNER_FILE = APP_DIR / "rudez_script_runner.py"
MONITORS_FILE = DATA_DIR / "monitors.json"
NOTIFICATIONS_FILE = DATA_DIR / "notifications.jsonl"
EVIDENCE_DIR = DATA_DIR / "evidence"
BACKUP_DIR = DATA_DIR / "backups"

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

HOTKEY_ID_PALETTE = 0xBEEF
HOTKEY_ID_MANAGER = 0xBEE0

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

logger = logging.getLogger(APP_NAME)


def app_data_dir() -> Path:
    # Keep the merged suite portable: commands/settings travel with this folder.
    p = DATA_DIR
    p.mkdir(parents=True, exist_ok=True)
    return p


def commands_path() -> Path:
    return app_data_dir() / "commands.json"


def settings_path() -> Path:
    return app_data_dir() / "settings.json"


def setup_logging() -> None:
    log_path = app_data_dir() / "app.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )
    logger.info("Logging to %s", log_path)


# --------------------------- Theme (Dark Mode) ---------------------------

THEMES: Dict[str, Dict[str, Tuple[int, int, int]]] = {
    "Light": {
        "window": (248, 250, 252),
        "base": (255, 255, 255),
        "alternate": (238, 242, 247),
        "text": (15, 23, 42),
        "disabled": (100, 116, 139),
        "button": (241, 245, 249),
        "highlight": (29, 78, 216),
        "highlighted_text": (255, 255, 255),
        "mid": (148, 163, 184),
    },
    "Dark": {
        "window": (30, 30, 30),
        "base": (20, 20, 20),
        "alternate": (35, 35, 35),
        "text": (230, 230, 230),
        "disabled": (140, 140, 140),
        "button": (45, 45, 45),
        "highlight": (55, 120, 200),
        "highlighted_text": (255, 255, 255),
        "mid": (55, 55, 55),
    },
    "Ocean": {
        "window": (18, 43, 56),
        "base": (11, 31, 43),
        "alternate": (24, 58, 74),
        "text": (226, 245, 248),
        "disabled": (130, 158, 166),
        "button": (28, 76, 96),
        "highlight": (0, 160, 176),
        "highlighted_text": (255, 255, 255),
        "mid": (42, 92, 108),
    },
    "Forest": {
        "window": (30, 45, 34),
        "base": (18, 30, 22),
        "alternate": (39, 61, 45),
        "text": (230, 242, 223),
        "disabled": (136, 158, 128),
        "button": (46, 75, 53),
        "highlight": (94, 151, 89),
        "highlighted_text": (255, 255, 255),
        "mid": (65, 91, 68),
    },
    "High Contrast": {
        "window": (0, 0, 0),
        "base": (0, 0, 0),
        "alternate": (25, 25, 25),
        "text": (255, 255, 255),
        "disabled": (170, 170, 170),
        "button": (0, 0, 0),
        "highlight": (255, 214, 10),
        "highlighted_text": (0, 0, 0),
        "mid": (255, 255, 255),
    },
    "Steampunk Brass": {
        "window": (45, 34, 24),
        "base": (31, 24, 18),
        "alternate": (65, 49, 32),
        "text": (246, 224, 177),
        "disabled": (156, 132, 95),
        "button": (92, 61, 32),
        "highlight": (198, 137, 48),
        "highlighted_text": (28, 20, 13),
        "mid": (151, 101, 45),
    },
    "Steampunk Copper": {
        "window": (57, 38, 30),
        "base": (34, 25, 22),
        "alternate": (76, 49, 39),
        "text": (252, 229, 203),
        "disabled": (170, 135, 111),
        "button": (108, 61, 45),
        "highlight": (204, 104, 52),
        "highlighted_text": (30, 19, 15),
        "mid": (150, 84, 55),
    },
    "Steampunk Verdigris": {
        "window": (28, 45, 43),
        "base": (17, 32, 31),
        "alternate": (39, 69, 64),
        "text": (232, 224, 190),
        "disabled": (126, 153, 145),
        "button": (47, 86, 78),
        "highlight": (178, 129, 55),
        "highlighted_text": (18, 27, 26),
        "mid": (92, 132, 120),
    },
}


def _color(theme: Dict[str, Tuple[int, int, int]], name: str) -> QtGui.QColor:
    return QtGui.QColor(*theme[name])


def build_theme_palette(theme_name: str) -> QtGui.QPalette:
    pal = QtGui.QPalette()
    theme = THEMES.get(theme_name, THEMES["Light"])

    bg = _color(theme, "window")
    base = _color(theme, "base")
    alt_base = _color(theme, "alternate")
    text = _color(theme, "text")
    disabled = _color(theme, "disabled")
    button = _color(theme, "button")
    highlight = _color(theme, "highlight")
    highlighted_text = _color(theme, "highlighted_text")
    mid = _color(theme, "mid")

    pal.setColor(QtGui.QPalette.ColorRole.Window, bg)
    pal.setColor(QtGui.QPalette.ColorRole.WindowText, text)
    pal.setColor(QtGui.QPalette.ColorRole.Base, base)
    pal.setColor(QtGui.QPalette.ColorRole.AlternateBase, alt_base)
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipBase, bg)
    pal.setColor(QtGui.QPalette.ColorRole.ToolTipText, text)
    pal.setColor(QtGui.QPalette.ColorRole.Text, text)
    pal.setColor(QtGui.QPalette.ColorRole.Button, button)
    pal.setColor(QtGui.QPalette.ColorRole.ButtonText, text)
    pal.setColor(QtGui.QPalette.ColorRole.BrightText, QtGui.QColor(255, 0, 0))
    pal.setColor(QtGui.QPalette.ColorRole.Highlight, highlight)
    pal.setColor(QtGui.QPalette.ColorRole.HighlightedText, highlighted_text)
    pal.setColor(QtGui.QPalette.ColorRole.Mid, mid)

    pal.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.WindowText, disabled)
    pal.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.Text, disabled)
    pal.setColor(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.ButtonText, disabled)
    return pal


def build_theme_stylesheet(theme_name: str) -> str:
    theme = THEMES.get(theme_name, THEMES["Light"])
    window = "rgb(%s, %s, %s)" % theme["window"]
    base = "rgb(%s, %s, %s)" % theme["base"]
    alternate = "rgb(%s, %s, %s)" % theme["alternate"]
    button = "rgb(%s, %s, %s)" % theme["button"]
    mid = "rgb(%s, %s, %s)" % theme["mid"]
    text = "rgb(%s, %s, %s)" % theme["text"]
    highlight = "rgb(%s, %s, %s)" % theme["highlight"]
    highlighted_text = "rgb(%s, %s, %s)" % theme["highlighted_text"]
    is_steam = theme_name.startswith("Steampunk")
    radius = "3px" if is_steam else "6px"
    button_radius = "4px" if is_steam else "8px"
    font_weight = "600" if is_steam else "400"
    return """
QWidget {
  color: %(text)s;
  selection-background-color: %(highlight)s;
  selection-color: %(highlighted_text)s;
}
QMainWindow, QDialog {
  background: %(window)s;
}
QToolTip {
  padding: 6px;
  border: 1px solid %(mid)s;
  color: %(text)s;
  background: %(base)s;
}
QLineEdit, QPlainTextEdit, QListWidget, QComboBox, QSpinBox {
  background: %(base)s;
  color: %(text)s;
  border: 1px solid %(mid)s;
  border-radius: %(radius)s;
  padding: 6px;
}
QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus, QComboBox:focus {
  border-color: %(highlight)s;
}
QListWidget::item {
  padding: 5px;
  border-bottom: 1px solid %(alternate)s;
}
QListWidget::item:selected {
  background: %(highlight)s;
  color: %(highlighted_text)s;
}
QPushButton {
  background: %(button)s;
  color: %(text)s;
  border: 1px solid %(mid)s;
  border-radius: %(button_radius)s;
  padding: 6px 10px;
  font-weight: %(font_weight)s;
}
QPushButton:hover {
  border-color: %(highlight)s;
  background: %(alternate)s;
}
QPushButton:pressed {
  border-color: %(text)s;
  background: %(highlight)s;
  color: %(highlighted_text)s;
}
QTabWidget::pane {
  border: 1px solid %(mid)s;
}
QTabBar::tab {
  background: %(button)s;
  color: %(text)s;
  border: 1px solid %(mid)s;
  padding: 6px 10px;
  margin-right: 2px;
}
QTabBar::tab:selected {
  background: %(base)s;
  border-bottom-color: %(base)s;
}
QMenu {
  background: %(base)s;
  color: %(text)s;
  border: 1px solid %(mid)s;
}
QMenu::item:selected {
  background: %(highlight)s;
  color: %(highlighted_text)s;
}
QHeaderView::section {
  background: %(button)s;
  color: %(text)s;
  border: 1px solid %(mid)s;
  padding: 4px;
}
QCheckBox, QLabel {
  color: %(text)s;
}
""" % {
        "window": window,
        "base": base,
        "alternate": alternate,
        "button": button,
        "mid": mid,
        "text": text,
        "highlight": highlight,
        "highlighted_text": highlighted_text,
        "radius": radius,
        "button_radius": button_radius,
        "font_weight": font_weight,
    }


# --------------------------- Hotkey settings & mapping ---------------------------

@dataclass(frozen=True)
class HotkeySpec:
    modifiers: int
    vk: int

    def to_json(self) -> Dict[str, int]:
        return {"modifiers": int(self.modifiers), "vk": int(self.vk)}

    @staticmethod
    def from_json(data: Dict[str, Any]) -> "HotkeySpec":
        return HotkeySpec(modifiers=int(data["modifiers"]), vk=int(data["vk"]))


DEFAULT_PALETTE_HOTKEY = HotkeySpec(modifiers=MOD_SHIFT, vk=0x5A)  # Shift+Z
DEFAULT_MANAGER_HOTKEY = HotkeySpec(modifiers=MOD_SHIFT, vk=0x58)  # Shift+X


class SettingsStore(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        self._palette_hotkey = DEFAULT_PALETTE_HOTKEY
        self._manager_hotkey = DEFAULT_MANAGER_HOTKEY
        self._theme_name = "Dark"
        self._safety_mode = "Operator"
        self._console_font_size = 10
        self._show_detail_panel = True

    def load(self) -> None:
        if not self._path.exists():
            self.save()
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            phk = data.get("palette_hotkey")
            mhk = data.get("manager_hotkey")
            dm = data.get("dark_mode")
            if phk:
                self._palette_hotkey = HotkeySpec.from_json(phk)
            if mhk:
                self._manager_hotkey = HotkeySpec.from_json(mhk)
            theme_name = data.get("theme_name")
            if isinstance(theme_name, str) and theme_name in THEMES:
                self._theme_name = theme_name
            elif isinstance(dm, bool):
                # Backward compatibility with Hotkey Commander settings.json.
                self._theme_name = "Dark" if dm else "Light"
            self._safety_mode = str(data.get("safety_mode", self._safety_mode))
            self._console_font_size = int(data.get("console_font_size", self._console_font_size) or 10)
            self._show_detail_panel = bool(data.get("show_detail_panel", self._show_detail_panel))
        except Exception:
            logger.exception("Failed to load settings.json. Reverting to defaults.")
            self._palette_hotkey = DEFAULT_PALETTE_HOTKEY
            self._manager_hotkey = DEFAULT_MANAGER_HOTKEY
            self._theme_name = "Dark"
            self._safety_mode = "Operator"
            self._console_font_size = 10
            self._show_detail_panel = True
            self.save()

    def save(self) -> None:
        data = {
            "palette_hotkey": self._palette_hotkey.to_json(),
            "manager_hotkey": self._manager_hotkey.to_json(),
            "theme_name": self._theme_name,
            "dark_mode": self._theme_name != "Light",
            "safety_mode": self._safety_mode,
            "console_font_size": self._console_font_size,
            "show_detail_panel": self._show_detail_panel,
        }
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)
        self.changed.emit()

    def palette_hotkey(self) -> HotkeySpec:
        return self._palette_hotkey

    def manager_hotkey(self) -> HotkeySpec:
        return self._manager_hotkey

    def dark_mode(self) -> bool:
        return self._theme_name != "Light"

    def theme_name(self) -> str:
        return self._theme_name

    def safety_mode(self) -> str:
        return self._safety_mode

    def console_font_size(self) -> int:
        return self._console_font_size

    def show_detail_panel(self) -> bool:
        return self._show_detail_panel

    def set_palette_hotkey(self, hk: HotkeySpec) -> None:
        self._palette_hotkey = hk
        self.save()

    def set_manager_hotkey(self, hk: HotkeySpec) -> None:
        self._manager_hotkey = hk
        self.save()

    def set_dark_mode(self, enabled: bool) -> None:
        self._theme_name = "Dark" if enabled else "Light"
        self.save()

    def set_theme_name(self, theme_name: str) -> None:
        if theme_name not in THEMES:
            raise ValueError(f"Unknown theme: {theme_name}")
        self._theme_name = theme_name
        self.save()

    def set_safety_mode(self, mode: str) -> None:
        if mode not in {"Safe", "Operator", "Admin"}:
            raise ValueError(f"Unknown safety mode: {mode}")
        self._safety_mode = mode
        self.save()

    def set_console_font_size(self, size: int) -> None:
        self._console_font_size = max(8, min(24, int(size)))
        self.save()

    def set_show_detail_panel(self, enabled: bool) -> None:
        self._show_detail_panel = bool(enabled)
        self.save()


def hotkey_to_text(hk: HotkeySpec) -> str:
    parts: List[str] = []
    if hk.modifiers & MOD_CONTROL:
        parts.append("Ctrl")
    if hk.modifiers & MOD_ALT:
        parts.append("Alt")
    if hk.modifiers & MOD_SHIFT:
        parts.append("Shift")
    if hk.modifiers & MOD_WIN:
        parts.append("Win")

    vk = hk.vk
    if 0x41 <= vk <= 0x5A:
        key_str = chr(vk)
    elif 0x30 <= vk <= 0x39:
        key_str = chr(vk)
    elif 0x70 <= vk <= 0x87:
        key_str = f"F{vk - 0x70 + 1}"
    else:
        key_str = f"VK_{vk:02X}"

    return "+".join(parts + [key_str]) if parts else key_str


def _qt_mods_to_win_mods(qmods: QtCore.Qt.KeyboardModifiers) -> int:
    mods = 0
    if qmods & QtCore.Qt.KeyboardModifier.ControlModifier:
        mods |= MOD_CONTROL
    if qmods & QtCore.Qt.KeyboardModifier.AltModifier:
        mods |= MOD_ALT
    if qmods & QtCore.Qt.KeyboardModifier.ShiftModifier:
        mods |= MOD_SHIFT
    if qmods & QtCore.Qt.KeyboardModifier.MetaModifier:
        mods |= MOD_WIN
    return mods


def _qt_key_to_vk(key: int) -> Optional[int]:
    if QtCore.Qt.Key.Key_A <= key <= QtCore.Qt.Key.Key_Z:
        return int(key)
    if QtCore.Qt.Key.Key_0 <= key <= QtCore.Qt.Key.Key_9:
        return int(key)
    if QtCore.Qt.Key.Key_F1 <= key <= QtCore.Qt.Key.Key_F24:
        return 0x70 + (int(key) - int(QtCore.Qt.Key.Key_F1))
    mapping = {
        QtCore.Qt.Key.Key_Space: 0x20,
        QtCore.Qt.Key.Key_Tab: 0x09,
        QtCore.Qt.Key.Key_Return: 0x0D,
        QtCore.Qt.Key.Key_Enter: 0x0D,
        QtCore.Qt.Key.Key_Escape: 0x1B,
        QtCore.Qt.Key.Key_Backspace: 0x08,
        QtCore.Qt.Key.Key_Delete: 0x2E,
        QtCore.Qt.Key.Key_Insert: 0x2D,
        QtCore.Qt.Key.Key_Home: 0x24,
        QtCore.Qt.Key.Key_End: 0x23,
        QtCore.Qt.Key.Key_PageUp: 0x21,
        QtCore.Qt.Key.Key_PageDown: 0x22,
        QtCore.Qt.Key.Key_Left: 0x25,
        QtCore.Qt.Key.Key_Up: 0x26,
        QtCore.Qt.Key.Key_Right: 0x27,
        QtCore.Qt.Key.Key_Down: 0x28,
    }
    return mapping.get(QtCore.Qt.Key(key))


# --------------------------- Commands & persistence ---------------------------

@dataclass
class Command:
    id: str
    name: str
    category: str
    type: str  # "browser_tabs" | "script" | "shell"
    payload: Any
    args: List[str] = None
    cwd: str = ""
    env: Dict[str, str] = None
    open_in_terminal: bool = False
    tags: List[str] = None
    favorite: bool = False
    timeout_seconds: int = 0
    template_vars: List[str] = None
    description: str = ""
    runtime: str = 'auto'
    interpreter: str = ''
    input_schema: List[Dict[str, Any]] = None
    risk_level: str = "Safe"
    confirm_before_run: bool = False
    owner: str = ""
    notes: str = ""

    def __post_init__(self) -> None:
        if self.input_schema is None: self.input_schema = []
        if self.args is None:
            self.args = []
        if self.env is None:
            self.env = {}
        if self.tags is None:
            self.tags = []
        if self.template_vars is None:
            self.template_vars = []
        self.timeout_seconds = int(self.timeout_seconds or 0)
        self.favorite = bool(self.favorite)
        allowed_risks = {"Safe", "Writes Files", "Opens Apps", "Network", "Privileged", "Destructive", "Needs Credentials"}
        if self.risk_level not in allowed_risks:
            self.risk_level = "Safe"
        self.confirm_before_run = bool(self.confirm_before_run)


class CommandStore(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        self._commands: List[Command] = []
        self._deleted_ids = set()

    @staticmethod
    def _command_from_dict(item: Dict[str, Any]) -> Command:
        allowed = set(Command.__dataclass_fields__.keys())
        data = {key: value for key, value in item.items() if key in allowed}
        return Command(**data)

    def load(self) -> None:
        if not self._path.exists():
            self._commands = self._default_commands()
            self.save()
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self._commands = [self._command_from_dict(item) for item in data.get("commands", [])]
            self._deleted_ids = set(data.get('deleted_command_ids', []))
            self._repair_from_bundle_if_needed()
        except Exception:
            logger.exception("Failed to load commands. Backing up and recreating defaults.")
            backup = self._path.with_suffix(".json.bak")
            try:
                self._path.replace(backup)
            except Exception:
                logger.exception("Failed to backup commands.json")
            self._commands = self._default_commands()
            self.save()

    def save(self) -> None:
        data = {"commands": [asdict(c) for c in self._commands], 'deleted_command_ids': sorted(self._deleted_ids)}
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path)
        self.changed.emit()

    def export_to(self, out_path: Path) -> None:
        data = {"commands": [asdict(c) for c in self._commands], 'deleted_command_ids': sorted(self._deleted_ids)}
        out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def import_from(self, in_path: Path, mode: str) -> None:
        data = json.loads(in_path.read_text(encoding="utf-8"))
        incoming = [self._command_from_dict(item) for item in data.get("commands", [])]

        if mode == "replace":
            self._commands = incoming
            self._deleted_ids = set(data.get('deleted_command_ids', []))
            self.save()
            return
        if mode != "merge":
            raise ValueError("mode must be 'merge' or 'replace'")

        by_id: Dict[str, Command] = {c.id: c for c in self._commands}
        for c in incoming:
            by_id[c.id] = c
            self._deleted_ids.discard(c.id)
        self._commands = list(by_id.values())
        self.save()

    def all(self) -> List[Command]:
        return list(self._commands)

    def categories(self) -> List[str]:
        return sorted({c.category.strip() or "Uncategorized" for c in self._commands})

    def upsert(self, cmd: Command) -> None:
        self._deleted_ids.discard(cmd.id)
        for i, existing in enumerate(self._commands):
            if existing.id == cmd.id:
                self._commands[i] = cmd
                self.save()
                return
        self._commands.append(cmd)
        self.save()

    def delete(self, cmd_id: str) -> None:
        self.delete_many([cmd_id])

    def delete_many(self, command_ids) -> Optional[Path]:
        ids = set(command_ids)
        removed = [c for c in self._commands if c.id in ids]
        if not removed: return None
        folder = self._path.parent / 'command_deletions'
        folder.mkdir(parents=True, exist_ok=True)
        backup = folder / (datetime.datetime.now().strftime('%Y%m%d-%H%M%S-') + str(uuid.uuid4()) + '.json')
        backup.write_text(json.dumps({'commands': [asdict(c) for c in removed]}, indent=2, ensure_ascii=False), encoding='utf-8')
        previous, deleted = list(self._commands), set(self._deleted_ids)
        self._commands = [c for c in self._commands if c.id not in ids]
        self._deleted_ids.update(c.id for c in removed)
        try: self.save()
        except Exception:
            self._commands, self._deleted_ids = previous, deleted
            raise
        return backup

    def restore_bundled(self) -> None:
        """Merge the bundled command catalog back into the active catalog."""
        bundled = self._bundled_commands()
        self._deleted_ids.difference_update(command.id for command in bundled)
        by_id: Dict[str, Command] = {c.id: c for c in self._commands}
        for command in bundled:
            by_id.setdefault(command.id, command)
        self._commands = list(by_id.values())
        self.save()

    def _repair_from_bundle_if_needed(self) -> None:
        bundled = [c for c in self._bundled_commands() if c.id not in self._deleted_ids]
        if not bundled:
            return
        if len(self._commands) >= len(bundled):
            return

        logger.warning(
            "Active catalog has %s commands, bundled catalog has %s. Restoring missing bundled commands.",
            len(self._commands),
            len(bundled),
        )
        by_id: Dict[str, Command] = {c.id: c for c in self._commands}
        for command in bundled:
            by_id.setdefault(command.id, command)
        self._commands = list(by_id.values())
        self.save()

    @staticmethod
    def _bundled_commands() -> List[Command]:
        if not BUNDLED_COMMANDS_FILE.exists():
            return []
        try:
            data = json.loads(BUNDLED_COMMANDS_FILE.read_text(encoding="utf-8-sig"))
            return [Command(**item) for item in data.get("commands", [])]
        except Exception:
            logger.exception("Failed to read bundled command catalog.")
            return []

    @staticmethod
    def _default_commands() -> List[Command]:
        # Start empty; commands are added or imported by the user.
        return []


class AppState:
    @staticmethod
    def load_recent() -> List[str]:
        if not RECENT_FILE.exists():
            return []
        try:
            data = json.loads(RECENT_FILE.read_text(encoding="utf-8"))
            return [str(item) for item in data.get("recent", [])]
        except Exception:
            logger.exception("Failed to load recent command history.")
            return []

    @staticmethod
    def save_recent(command_ids: List[str]) -> None:
        RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        RECENT_FILE.write_text(json.dumps({"recent": command_ids[:50]}, indent=2), encoding="utf-8")

    @staticmethod
    def add_recent(command_id: str) -> List[str]:
        recent = [cid for cid in AppState.load_recent() if cid != command_id]
        recent.insert(0, command_id)
        AppState.save_recent(recent)
        return recent

    @staticmethod
    def append_run_log(entry: Dict[str, Any]) -> None:
        RUN_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with RUN_LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    @staticmethod
    def latest_run_for(command_id: str) -> Optional[Dict[str, Any]]:
        if not RUN_LOG_FILE.exists():
            return None
        latest = None
        try:
            for raw in RUN_LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
                if not raw.strip():
                    continue
                entry = json.loads(raw)
                if str(entry.get("command_id", "")) == command_id:
                    latest = entry
        except Exception:
            logger.exception("Failed to read run log.")
        return latest

    @staticmethod
    def notify(level: str, title: str, message: str) -> None:
        NOTIFICATIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            "level": level,
            "title": title,
            "message": message,
        }
        with NOTIFICATIONS_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


class DependencyChecker:
    PACKAGE_IMPORT_ALIASES = {
        "beautifulsoup4": "bs4",
        "extract-msg": "extract_msg",
        "flask-session": "flask_session",
        "flask-wtf": "flask_wtf",
        "pillow": "PIL",
        "pyautogui": "pyautogui",
        "pygetwindow": "pygetwindow",
        "pymupdf": "fitz",
        "python-docx": "docx",
        "pywin32": "win32com",
        "webdriver-manager": "webdriver_manager",
    }

    @staticmethod
    def requirement_names() -> List[str]:
        from packaging.requirements import Requirement
        req_path = APP_DIR / "requirements.txt"
        if not req_path.exists():
            return []
        names = []
        for raw in req_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            requirement = Requirement(line)
            if requirement.marker is None or requirement.marker.evaluate():
                names.append(requirement.name)
        return names

    @staticmethod
    def missing_requirements() -> List[str]:
        missing = []
        installed = {dist.metadata["Name"].lower().replace("_", "-") for dist in importlib.metadata.distributions()}
        for package in DependencyChecker.requirement_names():
            normalized = package.lower().replace("_", "-")
            import_name = DependencyChecker.PACKAGE_IMPORT_ALIASES.get(normalized, package.replace("-", "_"))
            try:
                __import__(import_name)
            except Exception:
                if normalized not in installed:
                    missing.append(package)
        return sorted(set(missing), key=str.lower)


class HealthChecker:
    @staticmethod
    def check(command: Command) -> Tuple[str, List[str]]:
        issues: List[str] = []
        base = Path(Runner._resolve_cwd(command.cwd) or APP_DIR)
        if command.cwd and not base.exists():
            issues.append(f"Missing working directory: {command.cwd}")

        if command.type == "browser_tabs":
            urls = command.payload if isinstance(command.payload, list) else []
            if not urls:
                issues.append("No browser URLs configured.")
        elif command.type == "script":
            payload = Path(str(command.payload))
            resolved = payload if payload.is_absolute() else base / payload
            if not resolved.exists():
                issues.append(f"Missing script: {command.payload}")
        elif command.type == 'application':
            path = Path(str(command.payload))
            resolved = path if path.is_absolute() else base / path
            if not resolved.is_file(): issues.append(f'Missing application: {command.payload}')
            elif resolved.suffix.lower() not in {'.exe','.com','.lnk'}: issues.append('Choose an executable or Windows shortcut for an application command.')
        elif command.type in {"shell", "powershell"}:
            payload_text = str(command.payload).strip()
            if not payload_text:
                issues.append("Empty command payload.")
            elif command.type == "powershell" and not shutil.which("powershell.exe") and not shutil.which("pwsh.exe"):
                issues.append("PowerShell executable not found.")

        if command.type in {"script", "shell"} and str(command.payload).lower().strip().startswith("python"):
            if not Path(Runner._child_python_executable()).exists():
                issues.append("Python executable not found.")

        if issues:
            if any("Missing" in issue for issue in issues):
                return "Broken", issues
            return "External dependency", issues
        return "Runnable", []


# --------------------------- Execution ---------------------------

class Runner:
    process_manager = None
    active_command: Optional[Command] = None

    @staticmethod
    def set_process_manager(process_manager) -> None:
        Runner.process_manager = process_manager

    @staticmethod
    def _resolve_cwd(cwd: str) -> Optional[str]:
        if not cwd:
            return None
        path = Path(cwd)
        if not path.is_absolute():
            path = APP_DIR / path
        return str(path.resolve())

    @staticmethod
    def _resolve_path(path_text: str, cwd: str = "") -> Path:
        path = Path(path_text)
        if path.is_absolute():
            return path
        base = Path(Runner._resolve_cwd(cwd) or APP_DIR)
        return base / path

    @staticmethod
    def _child_python_executable() -> str:
        """Use console Python for child tools, even when RudezSuite runs via pythonw."""
        exe = Path(sys.executable)
        if os.name == "nt" and exe.name.lower() in {"pythonw.exe", "pyw.exe"}:
            sibling = exe.with_name("python.exe")
            if sibling.exists():
                return str(sibling)
        base_exe = getattr(sys, "_base_executable", "")
        if base_exe:
            base_path = Path(base_exe)
            if base_path.exists() and base_path.name.lower() != "pythonw.exe":
                return str(base_path)
        return sys.executable

    @staticmethod
    def _legacy_python_argv(cmdline: str) -> Optional[List[str]]:
        """Convert legacy `python ...` shell payloads into a safe argv list."""
        if any(operator in cmdline for operator in ('|', '&', '>', '<')):
            return None
        lowered = cmdline.strip().lower()
        for prefix in ("python ", "python.exe "):
            if lowered.startswith(prefix):
                remainder = cmdline.strip()[len(prefix):]
                args = [arg.strip("\"'") for arg in shlex.split(remainder, posix=False)]
                if args and str(args[0]).lower().endswith(".py") and SCRIPT_RUNNER_FILE.exists():
                    return [Runner._child_python_executable(), "-u", str(SCRIPT_RUNNER_FILE), *args]
                return [Runner._child_python_executable(), *args]
        return None

    @staticmethod
    def run(command: Command) -> None:
        defaults_file = DATA_DIR / 'workspace_defaults.json'
        if defaults_file.exists():
            defaults = json.loads(defaults_file.read_text(encoding='utf-8'))
            data = asdict(command)
            data['cwd'] = command.cwd or defaults.get('cwd', '')
            data['env'] = {**defaults.get('env', {}), **command.env}
            command = Command(**data)
        # All entry points share these checks, including schedules and replay.
        settings = SettingsStore(settings_path())
        settings.load()
        if settings.safety_mode() == 'Safe' and command.risk_level in {'Privileged', 'Destructive', 'Needs Credentials'}:
            raise PermissionError('Blocked by Safe mode: ' + command.name)
        status, issues = HealthChecker.check(command)
        if status != 'Runnable':
            raise ValueError('\n'.join(issues))
        logger.info("Running command: %s (%s)", command.name, command.type)
        Runner.active_command = command
        try:
            if command.type == "browser_tabs":
                Runner._run_browser_tabs(command.payload)
                AppState.append_run_log({
                    "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
                    "command_id": command.id,
                    "name": command.name,
                    "type": command.type,
                    "duration_seconds": 0,
                    "exit_code": 0,
                    "status": "opened",
                    "command_snapshot": asdict(command),
                })
            elif command.type == "script":
                Runner._run_script(command.payload, command.args, command.cwd, command.env, command.open_in_terminal)
            elif command.type == 'application':
                Runner._run_application(command.payload, command.args, command.cwd, command.env, command.open_in_terminal)
            elif command.type == "shell":
                Runner._run_shell(command.payload, command.cwd, command.env, command.open_in_terminal)
            elif command.type == "powershell":
                Runner._run_powershell(command.payload, command.cwd, command.env, command.open_in_terminal)
            else:
                raise ValueError(f"Unknown command type: {command.type}")
        finally:
            Runner.active_command = None

    @staticmethod
    def _run_browser_tabs(urls: Any) -> None:
        if not isinstance(urls, list) or not urls:
            raise ValueError("browser_tabs payload must be a non-empty list of URLs")
        first, rest = urls[0], urls[1:]
        webbrowser.open_new(first)
        for u in rest:
            webbrowser.open_new_tab(u)

    @staticmethod
    def _find_bash() -> Optional[str]:
        candidates = [
            os.environ.get("GIT_BASH", ""),
            r"C:\Program Files\Git\bin\bash.exe",
            r"C:\Program Files\Git\usr\bin\bash.exe",
            r"C:\Program Files (x86)\Git\bin\bash.exe",
            "bash",
        ]
        for c in candidates:
            if not c:
                continue
            if c == "bash":
                return c
            if Path(c).exists():
                return c
        return None

    @staticmethod
    def _script_command(script_path: str, args: List[str]) -> List[str]:
        interpreter = getattr(Runner.active_command, 'interpreter', '')
        if interpreter:
            if not Path(interpreter).is_file(): raise FileNotFoundError('Interpreter missing: ' + interpreter)
            return [interpreter, script_path, *args]
        runtime = getattr(Runner.active_command, 'runtime', 'auto')
        if runtime != 'auto':
            return script_argv(script_path, args, runtime)
        if Path(script_path).suffix.lower() not in {'.py'}:
            return script_argv(script_path, args)
        p = Path(script_path)
        ext = p.suffix.lower()
        if ext == ".ps1":
            return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path, *args]
        if ext == ".py":
            if SCRIPT_RUNNER_FILE.exists():
                return [Runner._child_python_executable(), "-u", str(SCRIPT_RUNNER_FILE), script_path, *args]
            return [Runner._child_python_executable(), "-u", script_path, *args]
        if ext in [".bat", ".cmd"]:
            return ["cmd.exe", "/c", script_path, *args]
        if ext == ".sh":
            bash = Runner._find_bash()
            if not bash:
                raise RuntimeError("No bash found. Install Git Bash/WSL or set GIT_BASH env var.")
            return [bash, script_path, *args]
        return [script_path, *args]

    @staticmethod
    def _run_script(script_path: str, args: List[str], cwd: str, env: Dict[str, str], open_in_terminal: bool) -> None:
        resolved_script = Runner._resolve_path(script_path, cwd)
        if not script_path or not resolved_script.exists():
            raise FileNotFoundError(f"Script not found: {script_path}")
        cmd = Runner._script_command(str(resolved_script), args or [])
        Runner._spawn(cmd, cwd, env, open_in_terminal)

    @staticmethod
    def _run_application(path_text: str, args: List[str], cwd: str, env: Dict[str, str], open_in_terminal: bool) -> None:
        from rudez_applications import resolve_shortcut
        path = Runner._resolve_path(path_text, cwd).resolve()
        target, shortcut_args, shortcut_cwd = resolve_shortcut(path)
        if Path(target).suffix.lower() == '.lnk':
            if env: raise ValueError('This shortcut requires Windows Shell. Browse its executable to set environment variables.')
            os.startfile(target, arguments=subprocess.list2cmdline(args or []), cwd=Runner._resolve_cwd(cwd) or str(path.parent))
            command = Runner.active_command
            AppState.append_run_log(dict(timestamp=datetime.datetime.now().isoformat(timespec='seconds'),
                command_id=command.id if command else '', name=command.name if command else path.stem, type='application',
                exit_code=0, status='opened', duration_seconds=0, command_snapshot=asdict(command) if command else {}))
            pm = Runner.process_manager
            if pm and pm.hub:
                key = pm.hub.start(command.name if command else path.stem, 'Application')
                pm.hub.finish(key, 0, 'Opened through Windows Shell; no child process ID was returned.')
            return
        Runner._spawn([target, *shortcut_args, *(args or [])], cwd or shortcut_cwd or str(Path(target).parent), env, open_in_terminal)

    @staticmethod
    def _run_shell(cmdline: str, cwd: str, env: Dict[str, str], open_in_terminal: bool) -> None:
        if not cmdline.strip():
            raise ValueError("Shell command is empty")
        resolved_cwd = Runner._resolve_cwd(cwd)
        legacy_python_argv = Runner._legacy_python_argv(cmdline)

        if legacy_python_argv:
            if open_in_terminal:
                safe_cmdline = subprocess.list2cmdline(legacy_python_argv)
                Runner._spawn(["cmd.exe", "/d", "/k", f"call {safe_cmdline}"], resolved_cwd or "", env, True)
            else:
                Runner._spawn(legacy_python_argv, resolved_cwd or "", env, False)
            return

        if Runner._looks_like_powershell(cmdline):
            Runner._run_powershell(cmdline, cwd, env, open_in_terminal)
            return

        if open_in_terminal:
            Runner._spawn(["cmd.exe", "/d", "/k", cmdline], resolved_cwd or "", env, open_in_terminal=True)
            return
        merged_env = os.environ.copy()
        merged_env.update(env or {})
        Runner._popen(cmdline, cwd=resolved_cwd, env=merged_env, shell=True)

    @staticmethod
    def _looks_like_powershell(cmdline: str) -> bool:
        stripped = cmdline.strip()
        lowered = stripped.lower()
        if lowered.startswith(("powershell ", "powershell.exe ", "pwsh ", "pwsh.exe ")):
            return True

        ps_verbs = (
            "get-", "set-", "new-", "remove-", "where-", "select-", "foreach-",
            "invoke-", "start-", "stop-", "test-", "write-", "copy-", "move-",
        )
        ps_markers = ("$_", " | select-object", " | where-object", " | foreach-object")
        return lowered.startswith(ps_verbs) or any(marker in lowered for marker in ps_markers)

    @staticmethod
    def _run_powershell(cmdline: str, cwd: str, env: Dict[str, str], open_in_terminal: bool) -> None:
        if not cmdline.strip():
            raise ValueError("PowerShell command is empty")
        resolved_cwd = Runner._resolve_cwd(cwd)
        lowered = cmdline.strip().lower()
        if lowered.startswith(("powershell ", "powershell.exe ", "pwsh ", "pwsh.exe ")):
            ps_args = shlex.split(cmdline, posix=False)
        else:
            ps_args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmdline]
        if open_in_terminal:
            Runner._spawn(["cmd.exe", "/d", "/k", subprocess.list2cmdline(ps_args)], resolved_cwd or "", env, True)
            return
        Runner._spawn(ps_args, resolved_cwd or "", env, False)

    @staticmethod
    def _spawn(cmd: List[str], cwd: str, env: Dict[str, str], open_in_terminal: bool) -> None:
        merged_env = os.environ.copy()
        merged_env.update(env or {})
        if cmd and Path(str(cmd[0])).name.lower() in {"python.exe", "pythonw.exe", "py.exe", "pyw.exe"}:
            merged_env.setdefault("PYTHONUNBUFFERED", "1")
            merged_env.setdefault("PYTHONIOENCODING", "utf-8")
        creationflags = subprocess.CREATE_NEW_CONSOLE if open_in_terminal else subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
        Runner._popen(cmd, cwd=Runner._resolve_cwd(cwd), env=merged_env, creationflags=creationflags)

    @staticmethod
    def _popen(*args, **kwargs) -> subprocess.Popen:
        if Runner.process_manager is not None and not kwargs.get("creationflags", 0) & subprocess.CREATE_NEW_CONSOLE:  # type: ignore[attr-defined]
            return Runner.process_manager.start(*args, **kwargs)
        return subprocess.Popen(*args, **kwargs)


class ProcessManager(QtCore.QObject):
    output = QtCore.Signal(int, str)
    changed = QtCore.Signal()
    finished = QtCore.Signal(int, int)

    def __init__(self) -> None:
        super().__init__()
        self.processes: Dict[int, subprocess.Popen] = {}
        self.labels: Dict[int, str] = {}
        self.working_dirs: Dict[int, str] = {}
        self.started_at: Dict[int, float] = {}
        self.commands: Dict[int, Command] = {}
        self.had_process_output: Dict[int, bool] = {}
        self.show_success_exits = False
        self.hub = None
        self.job_ids = {}
        self.job_output = {}
        self.last_output = {}

    def set_show_success_exits(self, enabled: bool) -> None:
        self.show_success_exits = bool(enabled)

    def start(self, *args, **kwargs) -> subprocess.Popen:
        kwargs.setdefault("stdout", subprocess.PIPE)
        kwargs.setdefault("stderr", subprocess.STDOUT)
        kwargs.setdefault("stdin", subprocess.PIPE)
        kwargs.setdefault("text", True)
        kwargs.setdefault("encoding", "utf-8")
        kwargs.setdefault("errors", "replace")
        kwargs.setdefault("bufsize", 1)

        command_label = self._label_from_args(args[0] if args else kwargs.get("args", ""))
        try:
            process = subprocess.Popen(*args, **kwargs)
        except Exception as exc:
            self.output.emit(0, f"\n[launch failed] {command_label}\n{exc}\n")
            raise

        self.processes[process.pid] = process
        self.last_started_pid = process.pid
        self.last_output[process.pid] = time.monotonic()
        if self.hub:
            saved = Runner.active_command
            self.job_ids[process.pid] = self.hub.start(saved.name if saved else command_label, 'Command',
                stop=lambda pid=process.pid: self.terminate(pid),
                restart=(lambda command=saved: Runner.run(command)) if saved else None)
            self.job_output[process.pid] = ''
            self.hub.jobs[self.job_ids[process.pid]].update(pid=process.pid, cwd=str(kwargs.get('cwd') or APP_DIR))
        command_label = self._label_from_args(process.args)
        self.labels[process.pid] = command_label
        self.working_dirs[process.pid] = str(kwargs.get("cwd") or APP_DIR)
        self.started_at[process.pid] = time.time()
        self.had_process_output[process.pid] = False
        if Runner.active_command is not None:
            self.commands[process.pid] = Runner.active_command
        self.output.emit(process.pid, f"\n[started {process.pid}] {command_label}\n")
        self.changed.emit()

        timeout = int(getattr(Runner.active_command, "timeout_seconds", 0) or 0)
        if timeout > 0:
            timer = threading.Timer(timeout, self._timeout_process, args=(process.pid, timeout))
            timer.daemon = True
            timer.start()

        reader = threading.Thread(target=self._read_output, args=(process,), daemon=True)
        reader.start()
        return process

    def _label_from_args(self, args: Any) -> str:
        if isinstance(args, list):
            return subprocess.list2cmdline([str(part) for part in args])
        return str(args)

    def _read_output(self, process: subprocess.Popen) -> None:
        try:
            if process.stdout:
                while True:
                    chunk = process.stdout.read(1)
                    if chunk == "":
                        break
                    self.had_process_output[process.pid] = True
                    self.last_output[process.pid] = time.monotonic()
                    if process.pid in self.job_output:
                        self.job_output[process.pid] = (self.job_output[process.pid] + chunk)[-100000:]
                    self.output.emit(process.pid, chunk)
            return_code = process.wait()
            label = self.labels.get(process.pid, self._label_from_args(process.args))
            cwd = self.working_dirs.get(process.pid, "")
            command = self.commands.get(process.pid)
            duration = round(time.time() - self.started_at.get(process.pid, time.time()), 3)
            AppState.append_run_log({
                "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
                "pid": process.pid,
                "command_id": command.id if command else "",
                "name": command.name if command else label,
                "type": command.type if command else "",
                "duration_seconds": duration,
                "exit_code": int(return_code),
                "cwd": cwd,
                "command": label,
                "command_snapshot": asdict(command) if command else {},
            })
            if return_code != 0:
                AppState.notify("error", "Process failed", f"{command.name if command else label} exited with {return_code}")
                guidance = (
                    "Review the output above for the traceback or script-runner diagnostic.\n"
                    if self.had_process_output.get(process.pid)
                    else "No script output was captured before exit. Check dependencies and command details.\n"
                )
                self.output.emit(
                    process.pid,
                    "\n[process failed]\n"
                    f"PID: {process.pid}\n"
                    f"Exit code: {return_code}\n"
                    f"Duration: {duration}s\n"
                    f"Command: {label}\n"
                    f"Working directory: {cwd}\n"
                    f"{guidance}",
                )
            else:
                AppState.notify("info", "Process completed", command.name if command else label)
                if self.show_success_exits:
                    self.output.emit(process.pid, f"\n[process {process.pid} completed successfully]\n")
                logger.info("Process %s completed successfully: %s", process.pid, label)
        finally:
            if process.stdout: process.stdout.close()
            if process.stdin: process.stdin.close()
            self.processes.pop(process.pid, None)
            self.labels.pop(process.pid, None)
            self.working_dirs.pop(process.pid, None)
            self.started_at.pop(process.pid, None)
            self.commands.pop(process.pid, None)
            self.had_process_output.pop(process.pid, None)
            self.last_output.pop(process.pid, None)
            self.changed.emit()
            self.finished.emit(process.pid, process.returncode if process.returncode is not None else -1)
            if self.hub and process.pid in self.job_ids:
                self.hub.finish(self.job_ids.pop(process.pid), process.returncode or 0, self.job_output.pop(process.pid, ''))

    def send_input(self, pid: int, text: str) -> None:
        process = self.processes.get(pid)
        if not process or not process.stdin:
            raise RuntimeError("No active process selected.")
        process.stdin.write(text + "\n")
        process.stdin.flush()

    def terminate(self, pid: int) -> None:
        if pid not in self.processes:
            return
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            self.processes[pid].terminate()

    def restart(self, pid: int) -> None:
        command = self.commands.get(pid)
        if not command:
            raise RuntimeError("No command metadata is available for this process.")
        self.terminate(pid)
        Runner.run(command)

    def _timeout_process(self, pid: int, timeout: int) -> None:
        process = self.processes.get(pid)
        if not process or process.poll() is not None:
            return
        self.output.emit(pid, f"\n[timeout] Process exceeded {timeout}s and will be killed.\n")
        self.terminate(pid)


class SchedulerEngine(QtCore.QObject):
    """Runs simple persisted schedules from data/monitors.json."""

    def __init__(self, store: CommandStore) -> None:
        super().__init__()
        self.store = store
        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(60000)

    def tick(self) -> None:
        if not MONITORS_FILE.exists():
            return
        try:
            data = json.loads(MONITORS_FILE.read_text(encoding="utf-8"))
        except Exception:
            logger.exception("Failed to read monitors.json")
            return
        changed = False
        commands = {command.id: command for command in self.store.all()}
        now = datetime.datetime.now()
        for item in data.get("scheduled", []):
            if not item.get("enabled", True):
                continue
            command = commands.get(item.get("command_id"))
            if not command:
                continue
            interval = int(item.get("interval_minutes", 0) or 0)
            run_at = str(item.get("run_at", "")).strip()
            last_run = str(item.get("last_run", ""))
            due = False
            if interval > 0:
                if not last_run:
                    due = True
                else:
                    try:
                        due = now - datetime.datetime.fromisoformat(last_run) >= datetime.timedelta(minutes=interval)
                    except Exception:
                        due = True
            elif run_at and now.strftime("%H:%M") == run_at and not last_run.startswith(now.date().isoformat()):
                due = True
            if due:
                try:
                    Runner.run(command)
                    item["last_run"] = now.isoformat(timespec="seconds")
                    changed = True
                except Exception:
                    logger.exception("Scheduled command failed: %s", command.name)
        if changed:
            MONITORS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------- Hotkey thread (2 hotkeys) ---------------------------

class HotkeyThread(threading.Thread):
    def __init__(
        self,
        event_queue: "queue.Queue[Tuple[str, Any]]",
        palette_hotkey: HotkeySpec,
        manager_hotkey: HotkeySpec,
    ) -> None:
        super().__init__(daemon=True)
        self._q = event_queue
        self._stop = threading.Event()
        self._palette_hotkey = palette_hotkey
        self._manager_hotkey = manager_hotkey
        self._thread_id = 0

    def stop(self) -> None:
        self._stop.set()
        try:
            user32 = ctypes.windll.user32
            if self._thread_id:
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        except Exception:
            pass

    def _register(self, hotkey_id: int, hk: HotkeySpec) -> bool:
        user32 = ctypes.windll.user32
        ok = user32.RegisterHotKey(None, hotkey_id, int(hk.modifiers) | MOD_NOREPEAT, int(hk.vk))
        if ok:
            logger.info("Registered hotkey id=%s %s", hotkey_id, hotkey_to_text(hk))
            return True
        err = ctypes.GetLastError()
        logger.error("RegisterHotKey failed: id=%s winerr=%s hk=%s", hotkey_id, err, hotkey_to_text(hk))
        self._q.put(("hotkey_error", {"id": hotkey_id, "win_error": int(err), "hotkey": hk}))
        return False

    def run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        msg = ctypes.wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        palette_ok = self._register(HOTKEY_ID_PALETTE, self._palette_hotkey)
        manager_ok = self._register(HOTKEY_ID_MANAGER, self._manager_hotkey)
        if not (palette_ok or manager_ok):
            return

        try:
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0:
                    break
                if ret == -1:
                    logger.error("GetMessageW failed (ret=-1)")
                    break

                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_ID_PALETTE:
                        self._q.put(("toggle_palette", None))
                    elif msg.wParam == HOTKEY_ID_MANAGER:
                        self._q.put(("show_manager", None))

                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            try:
                user32.UnregisterHotKey(None, HOTKEY_ID_PALETTE)
            except Exception:
                pass
            try:
                user32.UnregisterHotKey(None, HOTKEY_ID_MANAGER)
            except Exception:
                pass
            logger.info("Unregistered hotkeys")


# --------------------------- UI dialogs ---------------------------

class HotkeyPickerDialog(QtWidgets.QDialog):
    def __init__(self, title: str, current: HotkeySpec, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self._picked: Optional[HotkeySpec] = None

        label = QtWidgets.QLabel(
            f"Current: <b>{hotkey_to_text(current)}</b><br><br>"
            "Press a new hotkey now (must include at least one modifier)."
        )
        label.setWordWrap(True)

        self._preview = QtWidgets.QLineEdit()
        self._preview.setReadOnly(True)
        self._preview.setPlaceholderText("Press keys…")
        self._preview.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self._preview)
        layout.addWidget(btns)
        self.resize(540, 200)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() in (
            QtCore.Qt.Key.Key_Control,
            QtCore.Qt.Key.Key_Shift,
            QtCore.Qt.Key.Key_Alt,
            QtCore.Qt.Key.Key_Meta,
        ):
            return

        win_mods = _qt_mods_to_win_mods(event.modifiers())
        vk = _qt_key_to_vk(int(event.key()))

        if vk is None:
            self._picked = None
            self._preview.setText("Unsupported key.")
            return
        if win_mods == 0:
            self._picked = None
            self._preview.setText("Add a modifier (Ctrl/Alt/Shift/Win).")
            return

        self._picked = HotkeySpec(modifiers=win_mods, vk=vk)
        self._preview.setText(hotkey_to_text(self._picked))

    def _on_save(self) -> None:
        if not self._picked:
            QtWidgets.QMessageBox.warning(self, "Validation", "Press a valid hotkey first.")
            return
        self.accept()

    def picked(self) -> HotkeySpec:
        if not self._picked:
            raise RuntimeError("No hotkey picked")
        return self._picked


class CommandPalette(QtWidgets.QDialog):
    def __init__(self, store: "CommandStore", parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            QtCore.Qt.WindowType.FramelessWindowHint
            | QtCore.Qt.WindowType.Tool
            | QtCore.Qt.WindowType.WindowStaysOnTopHint
        )
        self.setModal(False)

        self._store = store
        self._commands: List[Command] = []

        self._edit = QtWidgets.QLineEdit()
        self._edit.setPlaceholderText("Type to search commands… (Enter to run, Esc to close)")
        self._list = QtWidgets.QListWidget()
        self._list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(self._edit)
        layout.addWidget(self._list)

        self._edit.textChanged.connect(self._refresh)
        self._edit.returnPressed.connect(self._run_selected)
        self._list.itemActivated.connect(lambda _: self._run_selected())

        self._store.changed.connect(self._reload)
        self._reload()

        self.resize(520, 280)

        esc = QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), self)
        esc.activated.connect(self.hide)

    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        screen = QtGui.QGuiApplication.primaryScreen()
        if screen:
            rect = screen.availableGeometry()
            self.move(
                rect.x() + (rect.width() - self.width()) // 2,
                rect.y() + (rect.height() - self.height()) // 3,
            )
        self._edit.setFocus()
        self._edit.selectAll()

    def _reload(self) -> None:
        self._commands = self._store.all()
        self._refresh()

    def _refresh(self) -> None:
        text = self._edit.text().strip().lower()
        self._list.clear()

        filtered = [c for c in self._commands if not text or text in f"{c.name} {c.category}".lower()]
        filtered.sort(key=lambda c: (0 if c.name.lower().startswith(text) and text else 1, c.name.lower()))

        for c in filtered:
            item = QtWidgets.QListWidgetItem(f"{c.name}  —  [{c.category}]")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, c.id)
            self._list.addItem(item)

        if self._list.count():
            self._list.setCurrentRow(0)

    def _selected_command(self) -> Optional[Command]:
        item = self._list.currentItem()
        if not item:
            return None
        cmd_id = item.data(QtCore.Qt.ItemDataRole.UserRole)
        for c in self._commands:
            if c.id == cmd_id:
                return c
        return None

    def _run_selected(self) -> None:
        cmd = self._selected_command()
        if not cmd:
            return
        try:
            prepared = self._prepare_command(cmd)
            if prepared is None:
                return
            Runner.run(prepared)
            AppState.add_recent(cmd.id)
            self.hide()
        except Exception as e:
            logger.exception("Command failed")
            QtWidgets.QMessageBox.critical(self, "Command failed", f"{cmd.name}\n\n{e}")

    def _prepare_command(self, command: Command) -> Optional[Command]:
        if command.input_schema:
            from rudez_productivity import prepare_inputs
            return prepare_inputs(command, self)
        if not command.template_vars:
            return command
        values: Dict[str, str] = {}
        for variable in command.template_vars:
            value, ok = QtWidgets.QInputDialog.getText(self, "Command Template", f"{variable}:")
            if not ok:
                return None
            values[variable] = value

        def apply_template(value: Any) -> Any:
            if isinstance(value, str):
                result = value
                for key, replacement in values.items():
                    result = result.replace("{" + key + "}", replacement)
                    result = result.replace("${" + key + "}", replacement)
                return result
            if isinstance(value, list):
                return [apply_template(item) for item in value]
            if isinstance(value, dict):
                return {k: apply_template(v) for k, v in value.items()}
            return value

        data = asdict(command)
        data["payload"] = apply_template(data["payload"])
        data["args"] = apply_template(data["args"])
        data["cwd"] = apply_template(data["cwd"])
        data["env"] = apply_template(data["env"])
        return Command(**data)


class CommandEditorDialog(QtWidgets.QDialog):
    def __init__(self, cmd: Optional[Command] = None, parent: Optional[QtWidgets.QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Command Editor")
        self.setModal(True)

        self._cmd_id = cmd.id if cmd else str(uuid.uuid4())
        self.input_schema = cmd.input_schema if cmd else []

        self.name = QtWidgets.QLineEdit(cmd.name if cmd else "")
        self.category = QtWidgets.QLineEdit(cmd.category if cmd else "General")
        self.type = QtWidgets.QComboBox()
        self.type.addItems(["browser_tabs", "script", "shell", "powershell", 'application'])
        if cmd:
            idx = self.type.findText(cmd.type)
            if idx >= 0:
                self.type.setCurrentIndex(idx)

        self.payload = QtWidgets.QPlainTextEdit()
        self.args = QtWidgets.QLineEdit(json.dumps(cmd.args) if cmd and cmd.args else "[]")
        self.script_runtime = QtWidgets.QComboBox()
        from rudez_execution import runtimes
        self.script_runtime.addItems(['auto', *runtimes()])
        self.script_runtime.setCurrentText(cmd.runtime if cmd else 'auto')
        self.interpreter_path = QtWidgets.QLineEdit(cmd.interpreter if cmd else '')
        self.cwd = QtWidgets.QLineEdit(cmd.cwd if cmd else "")
        self.tags = QtWidgets.QLineEdit(", ".join(cmd.tags) if cmd and cmd.tags else "")
        self.description = QtWidgets.QLineEdit(cmd.description if cmd else "")
        self.risk_level = QtWidgets.QComboBox()
        self.risk_level.addItems(["Safe", "Writes Files", "Opens Apps", "Network", "Privileged", "Destructive", "Needs Credentials"])
        if cmd:
            idx = self.risk_level.findText(cmd.risk_level)
            self.risk_level.setCurrentIndex(idx if idx >= 0 else 0)
        self.confirm_before_run = QtWidgets.QCheckBox("Confirm before running")
        self.confirm_before_run.setChecked(bool(cmd.confirm_before_run) if cmd else False)
        self.owner = QtWidgets.QLineEdit(cmd.owner if cmd else "")
        self.notes = QtWidgets.QPlainTextEdit(cmd.notes if cmd else "")
        self.notes.setMaximumHeight(80)
        self.timeout_seconds = QtWidgets.QSpinBox()
        self.timeout_seconds.setRange(0, 86400)
        self.timeout_seconds.setSuffix(" sec")
        self.timeout_seconds.setValue(int(cmd.timeout_seconds) if cmd else 0)
        self.favorite = QtWidgets.QCheckBox("Favorite")
        self.favorite.setChecked(bool(cmd.favorite) if cmd else False)
        self.template_vars = QtWidgets.QLineEdit(", ".join(cmd.template_vars) if cmd and cmd.template_vars else "")
        self.env = QtWidgets.QPlainTextEdit()
        self.env.setPlaceholderText("KEY=value, one per line")
        if cmd and cmd.env:
            self.env.setPlainText("\n".join(f"{key}={value}" for key, value in cmd.env.items()))
        self.open_in_terminal = QtWidgets.QCheckBox("Open in terminal window (where applicable)")
        self.open_in_terminal.setChecked(bool(cmd.open_in_terminal) if cmd else False)

        self._payload_hint = QtWidgets.QLabel()
        self._payload_hint.setWordWrap(True)

        form = QtWidgets.QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Category", self.category)
        form.addRow("Type", self.type)
        form.addRow('Script runtime', self.script_runtime)
        form.addRow('Interpreter override', self.interpreter_path)
        form.addRow("Payload", self.payload)
        browse_payload = QtWidgets.QPushButton('Choose Script / Application...')
        def choose_payload():
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Choose Script or Application', '', 'All files (*)')
            if path: self.payload.setPlainText(path)
        browse_payload.clicked.connect(choose_payload)
        form.addRow('', browse_payload)
        form.addRow("Args (space-separated)", self.args)
        form.addRow("Working dir (optional)", self.cwd)
        form.addRow("Description", self.description)
        form.addRow("Risk", self.risk_level)
        form.addRow("Owner", self.owner)
        form.addRow("Notes", self.notes)
        form.addRow("Tags", self.tags)
        form.addRow("Template vars", self.template_vars)
        form.addRow("Timeout", self.timeout_seconds)
        form.addRow("Environment", self.env)
        form.addRow("", self.favorite)
        form.addRow("", self.confirm_before_run)
        form.addRow("", self.open_in_terminal)
        form.addRow("", self._payload_hint)

        btns = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(btns)

        self.type.currentTextChanged.connect(self._update_hint)

        if cmd:
            self.payload.setPlainText("\n".join(cmd.payload or []) if cmd.type == "browser_tabs" else str(cmd.payload))
        else:
            self.payload.setPlainText("")

        self._update_hint(self.type.currentText())
        self.resize(640, 420)

    def _update_hint(self, t: str) -> None:
        if t == "browser_tabs":
            self._payload_hint.setText("Payload: one URL per line.")
        elif t == "script":
            self._payload_hint.setText("Payload: full path to script file (.ps1/.py/.sh/.bat/.cmd/etc).")
        elif t == 'application':
            self._payload_hint.setText('Choose an executable or Windows shortcut using the file picker.')
        elif t == "powershell":
            self._payload_hint.setText("Payload: PowerShell command line (runs via powershell.exe).")
        else:
            self._payload_hint.setText("Payload: shell command line (runs via cmd).")

    def build_command(self) -> Command:
        t = self.type.currentText()
        raw_payload = self.payload.toPlainText().strip()
        if t == "browser_tabs":
            payload: Any = [line.strip() for line in raw_payload.splitlines() if line.strip()]
        else:
            payload = raw_payload

        args_text = self.args.text().strip()
        args_list = split_arguments(args_text) if args_text else []
        env: Dict[str, str] = {}
        for line in self.env.toPlainText().splitlines():
            if not line.strip() or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
        tags = [tag.strip() for tag in re.split(r"[,;]", self.tags.text()) if tag.strip()]
        template_vars = [item.strip() for item in re.split(r"[,;]", self.template_vars.text()) if item.strip()]

        return Command(
            id=self._cmd_id,
            name=self.name.text().strip(),
            category=self.category.text().strip() or "General",
            type=t,
            payload=payload,
            args=args_list,
            cwd=self.cwd.text().strip(),
            env=env,
            open_in_terminal=self.open_in_terminal.isChecked(),
            tags=tags,
            favorite=self.favorite.isChecked(),
            timeout_seconds=self.timeout_seconds.value(),
            template_vars=template_vars,
            description=self.description.text().strip(),
            runtime=self.script_runtime.currentText(),
            interpreter=self.interpreter_path.text().strip(),
            input_schema=self.input_schema,
            risk_level=self.risk_level.currentText(),
            confirm_before_run=self.confirm_before_run.isChecked(),
            owner=self.owner.text().strip(),
            notes=self.notes.toPlainText().strip(),
        )


class ManagerWindow(QtWidgets.QMainWindow):
    def __init__(
        self,
        store: CommandStore,
        settings: SettingsStore,
        request_palette_hotkey_change_cb,
        request_manager_hotkey_change_cb,
        minimize_to_tray_cb,
        set_theme_cb,
        quit_app_cb,
        process_manager: ProcessManager,
    ) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — Manager")
        self._store = store
        self._settings = settings
        self._request_palette_hotkey_change_cb = request_palette_hotkey_change_cb
        self._request_manager_hotkey_change_cb = request_manager_hotkey_change_cb
        self._minimize_to_tray_cb = minimize_to_tray_cb
        self._set_theme_cb = set_theme_cb
        self._quit_app_cb = quit_app_cb
        self._process_manager = process_manager
        from rudez_jobs import JobHub
        self.jobs = JobHub(RUN_LOG_FILE.parent / 'jobs.json')
        self.jobs.process_manager = process_manager
        process_manager.hub = self.jobs

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        self._build_menu_bar()

        self.category_filter = QtWidgets.QComboBox()
        self.category_filter.setEditable(False)

        self.search = QtWidgets.QLineEdit()
        self.dashboard_label = QtWidgets.QLabel()
        self.search.setPlaceholderText("Search…")

        # Hotkey controls
        self.lbl_palette_hk = QtWidgets.QLabel()
        self.btn_set_palette_hk = QtWidgets.QPushButton("Set Palette Hotkey…")
        self.lbl_manager_hk = QtWidgets.QLabel()
        self.btn_set_manager_hk = QtWidgets.QPushButton("Set Manager Hotkey…")

        # Theme selection is persisted and applies immediately across windows.
        self.theme_combo = QtWidgets.QComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.setCurrentText(self._settings.theme_name())
        self.btn_to_tray = QtWidgets.QPushButton("Minimize to Tray")
        self.btn_quit_app = QtWidgets.QPushButton("Quit Application")

        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.process_list = QtWidgets.QListWidget()
        self.process_list.setMaximumHeight(64)
        self.process_list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.console_tabs = QtWidgets.QTabWidget()
        self.console_tabs.setTabsClosable(True)
        self.console_tabs.tabCloseRequested.connect(self._close_console_tab)
        self.console = QtWidgets.QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(12000)
        self.console.setFont(QtGui.QFont("Consolas", self._settings.console_font_size()))
        self.console_tabs.addTab(self.console, "All")
        self.console_tabs.tabBar().setTabButton(0, QtWidgets.QTabBar.ButtonPosition.RightSide, None)
        self.process_consoles: Dict[int, QtWidgets.QPlainTextEdit] = {}
        self.finished_process_tabs: set[int] = set()
        self.console_input = QtWidgets.QLineEdit()
        self.stdin_history: List[str] = []
        self.stdin_history_index = -1
        self.console_input.setPlaceholderText("Input for selected running process...")
        self.console_search = QtWidgets.QLineEdit()
        self.console_search.setPlaceholderText("Search console output...")
        for field in (self.console_input, self.console_search):
            field.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
            field.setMinimumWidth(180)
        self.btn_find_console = QtWidgets.QPushButton('Find Next')
        self.btn_send_input = QtWidgets.QPushButton("Send Input")
        self.btn_kill_process = QtWidgets.QPushButton("Kill Selected Process")
        self.btn_restart_process = QtWidgets.QPushButton("Restart Selected")
        self.btn_close_done_tabs = QtWidgets.QPushButton("Close Done Tabs")
        self.btn_clear_console = QtWidgets.QPushButton("Clear Console")
        self.btn_save_output = QtWidgets.QPushButton("Save Output")
        self.btn_pin_tab = QtWidgets.QPushButton("Pin Tab")
        self.chk_show_success_exits = QtWidgets.QCheckBox("Show successful exits")
        self.detail_panel = QtWidgets.QPlainTextEdit()
        self.detail_panel.setReadOnly(True)
        self.detail_panel.setMinimumWidth(320)
        self.detail_panel.setPlaceholderText("Select a command to see details.")
        self.log_page = QtWidgets.QPlainTextEdit()
        self.log_page.setReadOnly(True)
        self.health_page = QtWidgets.QPlainTextEdit()
        self.health_page.setReadOnly(True)
        self.settings_page = QtWidgets.QPlainTextEdit()
        self.settings_page.setReadOnly(True)
        self.workspace_tabs = QtWidgets.QTabWidget()

        self.btn_add = QtWidgets.QPushButton("Add")
        self.btn_edit = QtWidgets.QPushButton("Edit")
        self.btn_delete = QtWidgets.QPushButton('Delete Selected')
        self.btn_delete.setToolTip('Remove selected commands; use Ctrl or Shift to select several')
        self.btn_select_commands = QtWidgets.QPushButton('Select...')
        selection_menu = QtWidgets.QMenu(self.btn_select_commands)
        selection_menu.addAction('Select all visible commands', self.list.selectAll)
        selection_menu.addAction('Clear selection', self.list.clearSelection)
        self.btn_select_commands.setMenu(selection_menu)
        self.btn_details = QtWidgets.QPushButton("Details")
        self.btn_run = QtWidgets.QPushButton("Run")

        self.btn_save = QtWidgets.QPushButton("Save")
        self.btn_restore_bundled = QtWidgets.QPushButton("Restore")
        self.btn_dashboard = QtWidgets.QPushButton("Dashboard")
        self.btn_cockpit = QtWidgets.QPushButton("Cockpit")
        self.btn_logs = QtWidgets.QPushButton("Logs")
        self.btn_workflows = QtWidgets.QPushButton("Workflows")
        self.btn_daily_tools = QtWidgets.QPushButton("Daily Tools")
        self.btn_setup = QtWidgets.QPushButton("Setup")
        self.btn_notifications = QtWidgets.QPushButton("Notifications")
        self.btn_replay = QtWidgets.QPushButton("Replay")
        self.btn_tools_menu = QtWidgets.QPushButton("Tools...")
        self.btn_health = QtWidgets.QPushButton("Health Check")
        self.btn_deps = QtWidgets.QPushButton("Dependencies")
        self.btn_install_deps = QtWidgets.QPushButton("Install Missing")
        self.btn_backup = QtWidgets.QPushButton("Backup Portable")
        self.btn_export = QtWidgets.QPushButton("Export")
        self.btn_import = QtWidgets.QPushButton("Import")
        for button in [
            self.btn_add,
            self.btn_edit,
            self.btn_delete,
            self.btn_details,
            self.btn_tools_menu,
            self.btn_import,
            self.btn_export,
            self.btn_restore_bundled,
            self.btn_save,
            self.btn_run,
        ]:
            button.setMinimumWidth(74)
            button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Fixed)

        top_row = FlowLayout()
        top_row.addWidget(QtWidgets.QLabel("Category:"))
        top_row.addWidget(self.category_filter, 1)
        top_row.addWidget(self.search, 2)
        top_row.addWidget(self.dashboard_label, 2)

        hk_row = FlowLayout()
        hk_row.addWidget(QtWidgets.QLabel("Palette:"))
        hk_row.addWidget(self.lbl_palette_hk)
        hk_row.addWidget(self.btn_set_palette_hk)
        hk_row.addSpacing(14)
        hk_row.addWidget(QtWidgets.QLabel("Manager:"))
        hk_row.addWidget(self.lbl_manager_hk)
        hk_row.addWidget(self.btn_set_manager_hk)
        hk_row.addStretch(1)
        hk_row.addWidget(QtWidgets.QLabel("Theme:"))
        hk_row.addWidget(self.theme_combo)
        hk_row.addWidget(self.btn_to_tray)
        hk_row.addWidget(self.btn_quit_app)

        buttons_left = QtWidgets.QHBoxLayout()
        buttons_left.addWidget(self.btn_add)
        buttons_left.addWidget(self.btn_edit)
        buttons_left.addWidget(self.btn_delete)
        buttons_left.addWidget(self.btn_select_commands)
        buttons_left.addWidget(self.btn_details)
        buttons_left.addWidget(self.btn_tools_menu)
        buttons_left.addStretch(1)

        buttons_right = QtWidgets.QHBoxLayout()
        buttons_right.addWidget(self.btn_import)
        buttons_right.addWidget(self.btn_export)
        buttons_right.addWidget(self.btn_restore_bundled)
        buttons_right.addWidget(self.btn_save)
        buttons_right.addWidget(self.btn_run)

        buttons = QtWidgets.QVBoxLayout()
        buttons.addLayout(buttons_left, 2)
        buttons.addLayout(buttons_right, 1)
        self._build_bottom_tools_menu()

        layout = QtWidgets.QVBoxLayout(central)
        layout.addLayout(top_row)
        layout.addLayout(hk_row)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        top_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        top_splitter.addWidget(self.list)
        top_splitter.addWidget(self.detail_panel)
        top_splitter.setStretchFactor(0, 3)
        top_splitter.setStretchFactor(1, 1)
        splitter.addWidget(top_splitter)

        console_panel = QtWidgets.QWidget()
        console_layout = QtWidgets.QVBoxLayout(console_panel)
        console_layout.setContentsMargins(0, 0, 0, 0)

        process_row = FlowLayout()
        process_row.addWidget(QtWidgets.QLabel("Running applications:"))
        process_row.addWidget(self.process_list, 1)
        process_row.addWidget(self.btn_restart_process)
        process_row.addWidget(self.btn_kill_process)
        process_row.addWidget(self.btn_close_done_tabs)
        console_layout.addLayout(process_row)
        console_layout.addWidget(self.console_tabs, 1)

        input_row = QtWidgets.QHBoxLayout()
        input_row.addWidget(self.console_input, 1)
        input_row.addWidget(self.btn_send_input)
        console_layout.addLayout(input_row)
        search_row = QtWidgets.QHBoxLayout()
        search_row.addWidget(self.console_search, 1)
        search_row.addWidget(self.btn_find_console)
        console_layout.addLayout(search_row)
        console_actions = FlowLayout()
        for button in (self.btn_save_output, self.btn_pin_tab, self.btn_clear_console, self.chk_show_success_exits):
            console_actions.addWidget(button)
        console_layout.addLayout(console_actions)

        splitter.addWidget(console_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        command_page = QtWidgets.QWidget()
        command_layout = QtWidgets.QVBoxLayout(command_page)
        command_layout.setContentsMargins(0, 0, 0, 0)
        command_layout.addWidget(splitter, 1)
        command_layout.addLayout(buttons)
        self.workspace_tabs.addTab(command_page, "Command Center")
        self.workspace_tabs.addTab(self.log_page, "Run Logs")
        self.workspace_tabs.addTab(self.health_page, "Health")
        self.workspace_tabs.addTab(self.settings_page, "Settings")
        from rudez_jobs import JobCenter
        from rudez_terminal import TerminalPage
        from rudez_operations import Onboarding, CommandProfiles, Schedules, Diagnostics, Recovery, Releases
        self.workspace_tabs.addTab(JobCenter(self.jobs), 'Jobs')
        self.workspace_tabs.addTab(TerminalPage(self.jobs), 'Terminal')
        from rudez_applications import Applications
        self.applications_page = Applications(self)
        self.workspace_tabs.addTab(self.applications_page, 'Applications')
        for title, page in [('Script Setup', Onboarding), ('Command Profiles', CommandProfiles),
                            ('Schedules', Schedules), ('Troubleshooting', Diagnostics), ('Recovery', Recovery), ('Releases', Releases)]:
            self.workspace_tabs.addTab(page(self), title)
        self.workspace_tabs.setUsesScrollButtons(True)
        from rudez_productivity import SearchPage, OutputComparison, FileOperations, Resources, InputDesigner, CompletionActions, Workspaces
        from rudez_connections import Connections
        self.search_page = SearchPage(self)
        self.workspace_tabs.addTab(self.search_page, 'Find Anything')
        for title, page in [('Compare Output', OutputComparison), ('File Preview / Undo', FileOperations),
                            ('Resources', Resources), ('Input Forms', InputDesigner), ('Completion Actions', CompletionActions),
                            ('Workspaces', Workspaces), ('Connections', Connections)]:
            self.workspace_tabs.addTab(page(self), title)
        self.find_shortcut = QtGui.QShortcut(QtGui.QKeySequence('Ctrl+K'), self)
        self.find_shortcut.activated.connect(lambda: (self.workspace_tabs.setCurrentWidget(self.search_page), self.search_page.query.setFocus(), self.search_page.refresh()))
        self.setAcceptDrops(True)
        from rudez_controls import DropRouter
        self.drop_router = DropRouter(self)
        QtWidgets.QApplication.instance().installEventFilter(self.drop_router)
        self.navigation = QtWidgets.QDockWidget('Navigate', self)
        nav_list = QtWidgets.QListWidget()
        for index in range(self.workspace_tabs.count()): nav_list.addItem(self.workspace_tabs.tabText(index))
        nav_list.currentRowChanged.connect(self.workspace_tabs.setCurrentIndex)
        self.workspace_tabs.currentChanged.connect(nav_list.setCurrentRow)
        self.navigation.setWidget(nav_list)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.LeftDockWidgetArea, self.navigation)
        self.navigation.setMinimumWidth(120); self.navigation.setMaximumWidth(200)
        self.menuBar().addAction(self.navigation.toggleViewAction())
        self.navigation.hide()
        layout.addWidget(self.workspace_tabs, 1)

        self.btn_add.clicked.connect(self._add)
        self.btn_edit.clicked.connect(self._edit)
        self.btn_delete.clicked.connect(self._delete)
        self.btn_details.clicked.connect(self._show_selected_details)
        self.btn_run.clicked.connect(self._run)
        self.btn_save.clicked.connect(self._store.save)
        self.btn_export.clicked.connect(self._export)
        self.btn_import.clicked.connect(self._import)
        self.btn_restore_bundled.clicked.connect(self._restore_bundled)

        self.btn_set_palette_hk.clicked.connect(self._request_palette_hotkey_change_cb)
        self.btn_set_manager_hk.clicked.connect(self._request_manager_hotkey_change_cb)

        self.btn_to_tray.clicked.connect(self._minimize_to_tray_cb)
        self.btn_quit_app.clicked.connect(self._confirm_quit)
        self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
        self.btn_send_input.clicked.connect(self._send_console_input)
        self.console_input.returnPressed.connect(self._send_console_input)
        self.btn_kill_process.clicked.connect(self._kill_selected_process)
        self.btn_restart_process.clicked.connect(self._restart_selected_process)
        self.btn_close_done_tabs.clicked.connect(self._close_finished_process_tabs)
        self.btn_clear_console.clicked.connect(self.console.clear)
        self.btn_save_output.clicked.connect(self._save_current_output)
        self.btn_pin_tab.clicked.connect(self._pin_current_console_tab)
        self.console_search.returnPressed.connect(self._search_console_output)
        self.btn_find_console.clicked.connect(self._search_console_output)
        self.chk_show_success_exits.toggled.connect(self._process_manager.set_show_success_exits)
        self.btn_dashboard.clicked.connect(self._show_dashboard)
        self.btn_cockpit.clicked.connect(lambda: self._open_cockpit_dialog("CockpitHomeDialog"))
        self.btn_logs.clicked.connect(lambda: self._open_cockpit_dialog("LogViewerDialog"))
        self.btn_workflows.clicked.connect(lambda: self._open_cockpit_dialog("WorkflowBuilderDialog"))
        self.btn_daily_tools.clicked.connect(self._show_daily_tools)
        self.btn_setup.clicked.connect(lambda: self._open_cockpit_dialog("SetupWizardDialog"))
        self.btn_notifications.clicked.connect(lambda: self._open_cockpit_dialog("NotificationCenterDialog"))
        self.btn_replay.clicked.connect(self._replay_selected_last_run)
        self.btn_health.clicked.connect(self._show_health_check)
        self.btn_deps.clicked.connect(self._show_dependencies)
        self.btn_install_deps.clicked.connect(self._install_missing_packages)
        self.btn_backup.clicked.connect(self._backup_portable)
        self.console_input.installEventFilter(self)

        self.search.textChanged.connect(self._refresh)
        self.category_filter.currentTextChanged.connect(self._refresh)
        self.list.currentItemChanged.connect(lambda _current, _previous: self._refresh_side_panel())
        self.workspace_tabs.currentChanged.connect(lambda _index: self._refresh_workspace_pages())
        self._store.changed.connect(self._reload)
        self._settings.changed.connect(self._refresh_labels)
        self._process_manager.output.connect(self._append_console_output)
        self._process_manager.changed.connect(self._refresh_processes)

        self._reload()
        self._refresh_labels()
        self._refresh_dashboard_label()
        self._refresh_processes()
        self._refresh_workspace_pages()
        self.resize(1020, 650)
        from rudez_controls import scroll_content
        scroll_content(central)
        self._setup_recovery()

    def _setup_recovery(self):
        from rudez_jobs import atomic_json
        self.workspace_file = self.jobs.path.parent / 'workspace.json'
        if self.workspace_file.exists():
            state = json.loads(self.workspace_file.read_text(encoding='utf-8'))
            self.resize(*state.get('size', [1020, 650]))
            self.console_input.setText(state.get('input', ''))
            self.workspace_tabs.setCurrentIndex(min(state.get('tab', 0), self.workspace_tabs.count() - 1))
            for entry in state.get('pinned', []):
                tab = QtWidgets.QPlainTextEdit(); tab.setReadOnly(True); tab.setPlainText(entry['output'])
                tab.setProperty('pinned', True)
                self.console_tabs.addTab(tab, entry['title'] + ' (recovered history)')
        self.workspace_timer = QtCore.QTimer(self)
        self.workspace_timer.timeout.connect(self._save_workspace); self.workspace_timer.start(3000)

    def _save_workspace(self):
        from rudez_jobs import atomic_json
        pinned = []
        for index in range(1, self.console_tabs.count()):
            widget = self.console_tabs.widget(index)
            if widget.property('pinned'):
                pinned.append(dict(title=self.console_tabs.tabText(index).replace(' (recovered history)', ''), output=widget.toPlainText()[-100000:]))
        atomic_json(self.workspace_file, dict(size=[self.width(), self.height()], tab=self.workspace_tabs.currentIndex(), input=self.console_input.text(), pinned=pinned))

    def _build_menu_bar(self) -> None:
        tools_menu = self.menuBar().addMenu("Tools")
        run_action = tools_menu.addAction('Run Command...')
        run_action.triggered.connect(self._show_run_command)
        actions = [
            ('Applications', '_show_applications'),
            ("Cockpit Home", "CockpitHomeDialog"),
            ("Run Log Viewer", "LogViewerDialog"),
            ("Workflow Builder", "WorkflowBuilderDialog"),
            ("Run Saved Workflow", "_run_saved_workflow_dialog"),
            ("Profiles", "ProfilesDialog"),
            ("First-Run Setup", "SetupWizardDialog"),
            ("Broken Script Repair", "RepairWizardDialog"),
            ("Schedulers and Monitors", "MonitorSchedulerDialog"),
            ("Credential Manager", "CredentialManagerDialog"),
            ("Command Packs", "CommandPackDialog"),
            ("Notification Center", "NotificationCenterDialog"),
            ("Extension Manager", "ExtensionManagerDialog"),
            ("Layout and Theme Editor", "LayoutThemeEditorDialog"),
        ]
        for label, dialog_name in actions:
            action = QtGui.QAction(label, self)
            if dialog_name.startswith("_"):
                action.triggered.connect(lambda _checked=False, name=dialog_name: getattr(self, name)())
            else:
                action.triggered.connect(lambda _checked=False, name=dialog_name: self._open_cockpit_dialog(name))
            tools_menu.addAction(action)

    def _build_bottom_tools_menu(self) -> None:
        menu = QtWidgets.QMenu(self)
        actions = [
            ("Dashboard", self.btn_dashboard.click),
            ("Cockpit Home", self.btn_cockpit.click),
            ("Run Logs", self.btn_logs.click),
            ("Workflows", self.btn_workflows.click),
            ("Daily Tools", self.btn_daily_tools.click),
            ("Setup Wizard", self.btn_setup.click),
            ("Notifications", self.btn_notifications.click),
            ("Replay Selected", self.btn_replay.click),
            ("Health Check", self.btn_health.click),
            ("Dependencies", self.btn_deps.click),
            ("Install Missing", self.btn_install_deps.click),
            ("Backup Portable", self.btn_backup.click),
        ]
        for label, callback in actions:
            action = menu.addAction(label)
            action.triggered.connect(lambda _checked=False, cb=callback: cb())
        self.btn_tools_menu.setMenu(menu)

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        # Close-to-tray behavior
        event.ignore()
        self._minimize_to_tray_cb()

    def show_and_focus(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_theme_changed(self, theme_name: str) -> None:
        self._set_theme_cb(theme_name)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls(): event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if not paths: return
        path = paths[0]
        from rudez_operations import Onboarding
        if path.suffix.lower() in {'.py','.pyw','.ps1','.bat','.cmd','.sh','.js','.mjs','.ts','.rb','.pl','.php','.lua','.vbs'}:
            page = self.findChild(Onboarding); page.path.setText(str(path)); page.inspect(); self.workspace_tabs.setCurrentWidget(page)
        elif path.suffix.lower() in {'.pdf','.docx','.txt'} and len(paths) == 1:
            from rudez_daily_tools import DailyToolsDialog
            dialog = DailyToolsDialog(self); dialog.tool_search.setText('Text Extractor'); dialog.input.setPlainText(str(path)); dialog.exec()
        else:
            import shutil
            folder = self.jobs.path.parent / 'evidence' / datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            folder.mkdir(parents=True, exist_ok=True)
            for item in paths:
                if item.is_file():
                    target = folder / item.name
                    index = 1
                    while target.exists():
                        target = folder / f'{index}-{item.name}'; index += 1
                    shutil.copy2(item, target)
            AppState.notify('info', 'Evidence attached', str(folder))
        event.acceptProposedAction()

    def _show_run_command(self):
        from rudez_controls import RunCommandDialog
        RunCommandDialog(self).exec()

    def _show_applications(self):
        self.workspace_tabs.setCurrentWidget(self.applications_page)

    def _launch_command(self, command):
        Runner.run(command)

    def _confirm_quit(self) -> None:
        if (
            QtWidgets.QMessageBox.question(
                self,
                "Quit RudezSuite",
                'Quit RudezSuite and stop running scripts/terminals? Launched applications will stay open.',
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            == QtWidgets.QMessageBox.StandardButton.Yes
        ):
            self._quit_app_cb()

    def _append_console_output(self, pid: int, text: str) -> None:
        text = self._highlight_console_text(text)
        self.console.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        self.console.insertPlainText(text)
        self.console.moveCursor(QtGui.QTextCursor.MoveOperation.End)
        if pid:
            tab = self.process_consoles.get(pid)
            if tab is None:
                tab = QtWidgets.QPlainTextEdit()
                tab.setReadOnly(True)
                tab.setMaximumBlockCount(12000)
                self.process_consoles[pid] = tab
                self.console_tabs.addTab(tab, str(pid))
            tab.moveCursor(QtGui.QTextCursor.MoveOperation.End)
            tab.insertPlainText(text)
            tab.moveCursor(QtGui.QTextCursor.MoveOperation.End)

    def _highlight_console_text(self, text: str) -> str:
        if not text or "\n" not in text:
            return text
        out = []
        for line in text.splitlines(keepends=True):
            low = line.lower()
            if any(token in low for token in ("traceback", "exception", " error", "failed", "fatal")):
                out.append("[ERROR] " + line)
            elif any(token in low for token in ("warning", "deprecated")):
                out.append("[WARN] " + line)
            elif "input" in low or line.rstrip().endswith(":"):
                out.append("[PROMPT] " + line)
            else:
                out.append(line)
        return "".join(out)

    def _current_console_widget(self) -> QtWidgets.QPlainTextEdit:
        widget = self.console_tabs.currentWidget()
        return widget if isinstance(widget, QtWidgets.QPlainTextEdit) else self.console

    def _search_console_output(self) -> None:
        term = self.console_search.text()
        if not term:
            return
        widget = self._current_console_widget()
        cursor = widget.textCursor()
        found = widget.find(term)
        if not found:
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start)
            widget.setTextCursor(cursor)
            widget.find(term)

    def _save_current_output(self) -> None:
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        target = EVIDENCE_DIR / f"console_output_{stamp}.txt"
        target.write_text(self._current_console_widget().toPlainText(), encoding="utf-8")
        AppState.notify("info", "Output saved", str(target))
        QtWidgets.QMessageBox.information(self, "Save Output", f"Saved:\n{target}")

    def _pin_current_console_tab(self) -> None:
        index = self.console_tabs.currentIndex()
        if index <= 0:
            return
        text = self.console_tabs.tabText(index)
        widget = self.console_tabs.widget(index)
        widget.setProperty('pinned', not bool(widget.property('pinned')))
        if not widget.property('pinned'):
            self.console_tabs.setTabText(index, text.removeprefix('PIN '))
            return
        if not text.startswith("PIN "):
            self.console_tabs.setTabText(index, "PIN " + text)

    def _refresh_processes(self) -> None:
        selected_pid = self._selected_pid()
        self.process_list.clear()
        for pid, label in sorted(self._process_manager.labels.items()):
            item = QtWidgets.QListWidgetItem(f"{pid}: {label}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, pid)
            self.process_list.addItem(item)
            if pid == selected_pid:
                item.setSelected(True)
        if self.process_list.count() and not self.process_list.selectedItems():
            self.process_list.setCurrentRow(0)
        running = set(self._process_manager.labels)
        for pid in list(self.process_consoles):
            if pid not in running:
                self.finished_process_tabs.add(pid)
                index = self.console_tabs.indexOf(self.process_consoles[pid])
                if index >= 0:
                    self.console_tabs.setTabText(index, f"{pid} done")

    def _close_console_tab(self, index: int) -> None:
        if index <= 0:
            return
        widget = self.console_tabs.widget(index)
        pid = next((pid for pid, tab in self.process_consoles.items() if tab is widget), None)
        if pid is None:
            self.console_tabs.removeTab(index)
            return
        if pid not in self.finished_process_tabs and pid in self._process_manager.processes:
            QtWidgets.QMessageBox.information(self, "Process running", "Kill the process before closing its console tab.")
            return
        self.console_tabs.removeTab(index)
        self.process_consoles.pop(pid, None)
        self.finished_process_tabs.discard(pid)

    def _close_finished_process_tabs(self) -> None:
        for pid in list(self.finished_process_tabs):
            tab = self.process_consoles.get(pid)
            if tab is not None and tab.property('pinned'):
                continue
            if tab is None:
                self.finished_process_tabs.discard(pid)
                continue
            index = self.console_tabs.indexOf(tab)
            if index >= 0:
                self.console_tabs.removeTab(index)
            self.process_consoles.pop(pid, None)
            self.finished_process_tabs.discard(pid)

    def _selected_pid(self) -> Optional[int]:
        for pid, tab in self.process_consoles.items():
            if tab is self.console_tabs.currentWidget():
                return pid if pid in self._process_manager.processes else None
        item = self.process_list.currentItem()
        if not item:
            return None
        return int(item.data(QtCore.Qt.ItemDataRole.UserRole))

    def _send_console_input(self) -> None:
        pid = self._selected_pid()
        text = self.console_input.text()
        if pid is None:
            return
        try:
            self._process_manager.send_input(pid, text)
            if text:
                self.stdin_history = [item for item in self.stdin_history if item != text]
                self.stdin_history.insert(0, text)
                self.stdin_history = self.stdin_history[:50]
                self.stdin_history_index = -1
            self.console_input.clear()
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Input failed", str(e))

    def _kill_selected_process(self) -> None:
        pid = self._selected_pid()
        if pid is None:
            return
        label = self._process_manager.labels.get(pid, str(pid))
        if (
            QtWidgets.QMessageBox.question(
                self,
                "Kill Process",
                f"Kill process {pid}?\n\n{label}",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            == QtWidgets.QMessageBox.StandardButton.Yes
        ):
            self._process_manager.terminate(pid)

    def _restart_selected_process(self) -> None:
        pid = self._selected_pid()
        if pid is None:
            return
        try:
            self._process_manager.restart(pid)
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Restart failed", str(e))

    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self.console_input and event.type() == QtCore.QEvent.Type.KeyPress:
            key_event = event
            if key_event.key() == QtCore.Qt.Key.Key_Up and self.stdin_history:
                self.stdin_history_index = min(self.stdin_history_index + 1, len(self.stdin_history) - 1)
                self.console_input.setText(self.stdin_history[self.stdin_history_index])
                return True
            if key_event.key() == QtCore.Qt.Key.Key_Down and self.stdin_history:
                self.stdin_history_index = max(self.stdin_history_index - 1, -1)
                self.console_input.setText("" if self.stdin_history_index < 0 else self.stdin_history[self.stdin_history_index])
                return True
        return super().eventFilter(watched, event)

    def _restore_bundled(self) -> None:
        if (
            QtWidgets.QMessageBox.question(
                self,
                "Restore Bundled Commands",
                "Merge all bundled RudezSuite commands back into the active catalog?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        self._store.restore_bundled()
        QtWidgets.QMessageBox.information(self, "Restore Bundled Commands", "Bundled commands restored.")

    def _refresh_labels(self) -> None:
        self.lbl_palette_hk.setText(f"<b>{hotkey_to_text(self._settings.palette_hotkey())}</b>")
        self.lbl_manager_hk.setText(f"<b>{hotkey_to_text(self._settings.manager_hotkey())}</b>")
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentText(self._settings.theme_name())
        self.theme_combo.blockSignals(False)
        self.detail_panel.setVisible(self._settings.show_detail_panel())
        font = QtGui.QFont("Consolas", self._settings.console_font_size())
        self.console.setFont(font)
        for tab in self.process_consoles.values():
            tab.setFont(font)

    def _reload(self) -> None:
        cats = ["All"] + self._store.categories()
        current = self.category_filter.currentText() or "All"
        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        self.category_filter.addItems(cats)
        idx = self.category_filter.findText(current)
        self.category_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.category_filter.blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        wanted = self.category_filter.currentText()
        term = self.search.text().strip().lower()

        cmds = self._store.all()
        self.list.clear()

        for c in sorted(cmds, key=lambda x: (x.category.lower(), x.name.lower())):
            if wanted and wanted != "All" and c.category != wanted:
                continue
            if term and term not in f"{c.name} {c.category} {c.type}".lower():
                continue
            item = QtWidgets.QListWidgetItem(f"{c.name}  —  {c.type}  —  [{c.category}]")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, c.id)
            self.list.addItem(item)

        if self.list.count() > 0:
            self.list.setCurrentRow(0)

    def _reload(self) -> None:
        cats = ["All", "Favorites", "Recent"] + self._store.categories()
        current = self.category_filter.currentText() or "All"
        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        self.category_filter.addItems(cats)
        idx = self.category_filter.findText(current)
        self.category_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.category_filter.blockSignals(False)
        self._refresh()
        self._refresh_dashboard_label()

    def _refresh(self) -> None:
        wanted = self.category_filter.currentText()
        term = self.search.text().strip().lower()
        recent_ids = AppState.load_recent()
        scored: List[Tuple[int, Command]] = []
        self.list.clear()

        for command in self._store.all():
            if wanted == "Favorites" and not command.favorite:
                continue
            if wanted == "Recent" and command.id not in recent_ids:
                continue
            if wanted and wanted not in {"All", "Favorites", "Recent"} and command.category != wanted:
                continue
            score = self._search_score(command, term)
            if term and score <= 0:
                continue
            scored.append((score, command))

        scored.sort(key=lambda item: (-item[0], 0 if item[1].favorite else 1, item[1].category.lower(), item[1].name.lower()))
        for _score, command in scored:
            health, _issues = HealthChecker.check(command)
            favorite = "*" if command.favorite else " "
            tags = f" #{' #'.join(command.tags)}" if command.tags else ""
            item = QtWidgets.QListWidgetItem(
                f"{favorite} {command.name}  -  {command.type}  -  [{command.category}]  -  {health}{tags}"
            )
            item.setData(QtCore.Qt.ItemDataRole.UserRole, command.id)
            self.list.addItem(item)

        if self.list.count() > 0:
            self.list.setCurrentRow(0)
        self._refresh_side_panel()
        self._refresh_workspace_pages()

    def _refresh_side_panel(self) -> None:
        cmd = self._selected()
        if not cmd:
            self.detail_panel.clear()
            return
        status, issues = HealthChecker.check(cmd)
        last = AppState.latest_run_for(cmd.id)
        lines = [
            cmd.name,
            f"Category: {cmd.category}",
            f"Type: {cmd.type}",
            f"Risk: {cmd.risk_level}",
            f"Health: {status}",
            f"Owner: {cmd.owner or 'unassigned'}",
            "",
            cmd.description or "No description.",
            "",
            "Payload:",
            str(cmd.payload),
        ]
        if issues:
            lines.extend(["", "Issues:", *[f"- {issue}" for issue in issues]])
        if last:
            lines.extend([
                "",
                "Latest run:",
                f"- {last.get('timestamp')}",
                f"- exit={last.get('exit_code')} duration={last.get('duration_seconds')}s",
            ])
        if cmd.notes:
            lines.extend(["", "Notes:", cmd.notes])
        self.detail_panel.setPlainText("\n".join(lines))

    def _refresh_workspace_pages(self) -> None:
        if hasattr(self, "log_page"):
            if RUN_LOG_FILE.exists():
                self.log_page.setPlainText("\n".join(RUN_LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]))
            else:
                self.log_page.setPlainText("No run log yet.")
        if hasattr(self, "health_page"):
            lines = []
            for command in self._store.all():
                status, issues = HealthChecker.check(command)
                if status != "Runnable":
                    lines.append(f"{status}: {command.name}\n  " + "\n  ".join(issues))
            self.health_page.setPlainText("\n\n".join(lines) if lines else "All active commands are runnable.")
        if hasattr(self, "settings_page"):
            self.settings_page.setPlainText(
                f"Theme: {self._settings.theme_name()}\n"
                f"Safety mode: {self._settings.safety_mode()}\n"
                f"Console font size: {self._settings.console_font_size()}\n"
                f"Detail panel: {self._settings.show_detail_panel()}\n"
                f"Commands: {commands_path()}\n"
                f"Run log: {RUN_LOG_FILE}\n"
                f"Notifications: {NOTIFICATIONS_FILE}\n"
            )

    def _search_score(self, command: Command, term: str) -> int:
        if not term:
            return 1
        haystacks = [
            (command.name.lower(), 100),
            (command.category.lower(), 40),
            (" ".join(command.tags).lower(), 60),
            (command.description.lower(), 30),
            (command.risk_level.lower(), 30),
            (command.owner.lower(), 25),
            (command.notes.lower(), 20),
            (str(command.payload).lower(), 20),
            (command.type.lower(), 10),
        ]
        score = 0
        for text, weight in haystacks:
            if text == term:
                score += weight * 3
            elif text.startswith(term):
                score += weight * 2
            elif term in text:
                score += weight
        if command.favorite:
            score += 15
        return score

    def _dashboard_counts(self) -> Dict[str, int]:
        counts = {"Runnable": 0, "Broken": 0, "External dependency": 0}
        for command in self._store.all():
            status, _issues = HealthChecker.check(command)
            counts[status] = counts.get(status, 0) + 1
        return counts

    def _refresh_dashboard_label(self) -> None:
        counts = self._dashboard_counts()
        self.dashboard_label.setText(
            f"Runnable: {counts['Runnable']} | Broken: {counts['Broken']} | External: {counts['External dependency']}"
        )

    def _selected(self) -> Optional[Command]:
        item = self.list.currentItem()
        if not item:
            return None
        cmd_id = item.data(QtCore.Qt.ItemDataRole.UserRole)
        for c in self._store.all():
            if c.id == cmd_id:
                return c
        return None

    def _script_manifest_entry(self, command_id: str) -> Optional[Dict[str, Any]]:
        if not SCRIPT_MANIFEST_FILE.exists():
            return None
        try:
            data = json.loads(SCRIPT_MANIFEST_FILE.read_text(encoding="utf-8"))
            for entry in data.get("scripts", []):
                if str(entry.get("id", "")) == command_id:
                    return entry
        except Exception:
            logger.exception("Failed to load script manifest.")
        return None

    def _add(self) -> None:
        dlg = CommandEditorDialog(None, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            cmd = dlg.build_command()
            if not cmd.name:
                QtWidgets.QMessageBox.warning(self, "Validation", "Name is required.")
                return
            self._store.upsert(cmd)

    def _edit(self) -> None:
        cmd = self._selected()
        if not cmd:
            return
        dlg = CommandEditorDialog(cmd, self)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted:
            updated = dlg.build_command()
            if not updated.name:
                QtWidgets.QMessageBox.warning(self, "Validation", "Name is required.")
                return
            self._store.upsert(updated)

    def _delete(self) -> None:
        ids = {item.data(QtCore.Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()}
        commands = [c for c in self._store.all() if c.id in ids]
        if not commands: return
        prompt = QtWidgets.QMessageBox(self)
        prompt.setWindowTitle('Delete Selected Commands')
        prompt.setText(f'Remove {len(commands)} selected command(s)? Scripts and files will not be deleted.')
        prompt.setDetailedText('\n'.join(c.name for c in commands))
        prompt.setStandardButtons(QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No)
        prompt.setDefaultButton(QtWidgets.QMessageBox.StandardButton.No)
        if prompt.exec() != QtWidgets.QMessageBox.StandardButton.Yes: return
        try:
            backup = self._store.delete_many(ids)
            AppState.notify('info', 'Commands removed', f'{len(commands)} commands removed. Recovery copy: {backup}')
            self.statusBar().showMessage(f'Removed {len(commands)} commands. Import the recovery copy to restore: {backup}', 15000)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, 'Command removal failed', str(exc))

    def _show_selected_details(self) -> None:
        cmd = self._selected()
        if not cmd:
            return

        status, issues = HealthChecker.check(cmd)
        manifest = self._script_manifest_entry(cmd.id) if cmd.type == "script" else None
        last_run = AppState.latest_run_for(cmd.id)
        lines = [
            f"Name: {cmd.name}",
            f"Category: {cmd.category}",
            f"Type: {cmd.type}",
            f"Risk: {cmd.risk_level}",
            f"Owner: {cmd.owner or 'unassigned'}",
            f"Confirm before run: {'yes' if cmd.confirm_before_run else 'no'}",
            f"Favorite: {'yes' if cmd.favorite else 'no'}",
            f"Health: {status}",
        ]
        if issues:
            lines.append("Health issues:")
            lines.extend(f"  - {issue}" for issue in issues)
        if cmd.description:
            lines.extend(["", "Description:", cmd.description])
        if cmd.notes:
            lines.extend(["", "Notes:", cmd.notes])
        if cmd.tags:
            lines.extend(["", "Tags:", ", ".join(cmd.tags)])
        lines.extend(["", "Command configuration:"])
        lines.append(f"  Payload: {cmd.payload}")
        if cmd.args:
            lines.append(f"  Args: {cmd.args}")
        lines.append(f"  Working directory: {cmd.cwd or APP_DIR}")
        if cmd.env:
            lines.append("  Environment:")
            lines.extend(f"    {key}={value}" for key, value in sorted(cmd.env.items()))
        if cmd.template_vars:
            lines.append(f"  Template prompts: {', '.join(cmd.template_vars)}")
        if cmd.timeout_seconds:
            lines.append(f"  Timeout: {cmd.timeout_seconds}s")

        if manifest:
            lines.extend(["", "Script audit:"])
            lines.append(f"  Purpose: {manifest.get('purpose', '')}")
            lines.append(f"  Resolved file: {manifest.get('resolved_path', '')}")
            lines.append(f"  Lines: {manifest.get('line_count', 0)}")
            prompts = manifest.get("input_prompts") or []
            imports = manifest.get("imports") or []
            functions = manifest.get("functions") or []
            classes = manifest.get("classes") or []
            notes = manifest.get("notes") or []
            if prompts:
                lines.append(f"  User input prompts: {', '.join(prompts)}")
            if imports:
                lines.append(f"  Key imports: {', '.join(imports[:16])}")
            if functions:
                lines.append(f"  Main functions: {', '.join(functions[:12])}")
            if classes:
                lines.append(f"  Classes: {', '.join(classes[:12])}")
            if notes:
                lines.append("  Notes:")
                lines.extend(f"    - {note}" for note in notes)
            if manifest.get("parse_error"):
                lines.append(f"  Parse/read issue: {manifest['parse_error']}")

        if last_run:
            lines.extend(["", "Latest run:"])
            lines.append(f"  Timestamp: {last_run.get('timestamp', '')}")
            lines.append(f"  Exit code: {last_run.get('exit_code', '')}")
            lines.append(f"  Duration: {last_run.get('duration_seconds', '')}s")
            if last_run.get("cwd"):
                lines.append(f"  Working directory: {last_run.get('cwd')}")
            if last_run.get("command"):
                lines.append(f"  Launched command: {last_run.get('command')}")

        if SCRIPT_AUDIT_FILE.exists():
            lines.extend(["", f"Full Python script audit: {SCRIPT_AUDIT_FILE}"])

        self._show_text_dialog("Command Details", "\n".join(lines))

    def _run(self) -> None:
        cmd = self._selected()
        if not cmd:
            return
        try:
            if not self._confirm_preflight(cmd):
                return
            prepared = self._prepare_command(cmd)
            if prepared is None:
                return
            Runner.run(prepared)
            AppState.add_recent(cmd.id)
            self._refresh()
        except Exception as e:
            logger.exception("Run failed")
            QtWidgets.QMessageBox.critical(self, "Command failed", f"{cmd.name}\n\n{e}")

    def _confirm_preflight(self, command: Command) -> bool:
        risky = command.confirm_before_run or command.risk_level not in {"Safe"}
        mode = self._settings.safety_mode()
        if mode == "Safe" and command.risk_level in {"Privileged", "Destructive", "Needs Credentials"}:
            AppState.notify("warning", "Command blocked by Safe mode", command.name)
            QtWidgets.QMessageBox.warning(
                self,
                "Blocked by Safe Mode",
                f"{command.name}\n\nRisk: {command.risk_level}\n\nSwitch safety mode to Operator/Admin to run this command.",
            )
            return False
        if mode == "Operator" and command.risk_level == "Destructive":
            risky = True
        if not risky:
            return True
        status, issues = HealthChecker.check(command)
        text = (
            f"Command: {command.name}\n"
            f"Risk: {command.risk_level}\n"
            f"Health: {status}\n"
            f"Type: {command.type}\n"
            f"Payload: {command.payload}\n"
            f"Working directory: {command.cwd or APP_DIR}\n"
        )
        if command.env:
            text += f"Environment keys: {', '.join(sorted(command.env))}\n"
        if issues:
            text += "\nHealth issues:\n" + "\n".join(f"- {issue}" for issue in issues)
        text += "\n\nRun this command?"
        return (
            QtWidgets.QMessageBox.question(
                self,
                "Command Preflight",
                text,
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            == QtWidgets.QMessageBox.StandardButton.Yes
        )

    def _replay_selected_last_run(self) -> None:
        cmd = self._selected()
        if not cmd:
            return
        last = AppState.latest_run_for(cmd.id)
        if not last:
            QtWidgets.QMessageBox.information(self, "Replay", "No previous run found for this command.")
            return
        if (
            QtWidgets.QMessageBox.question(
                self,
                "Replay Command",
                f"Replay the selected command?\n\nLast run: {last.get('timestamp')}\nExit: {last.get('exit_code')}\nCommand: {last.get('command', cmd.payload)}",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        snapshot = last.get("command_snapshot") if isinstance(last, dict) else None
        replay_cmd = CommandStore._command_from_dict(snapshot) if isinstance(snapshot, dict) and snapshot else cmd
        try:
            if not self._confirm_preflight(replay_cmd):
                return
            Runner.run(replay_cmd)
            AppState.add_recent(cmd.id)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Replay failed", str(exc))

    def _run_workflow_definition(self, workflow: Dict[str, Any]) -> None:
        from rudez_workflows import command_ids
        steps = command_ids(workflow)
        if not steps:
            QtWidgets.QMessageBox.information(self, "Run Workflow", "No workflow steps configured.")
            return
        commands_by_id = {command.id: command for command in self._store.all()}
        missing = [step for step in steps if step not in commands_by_id]
        if missing:
            QtWidgets.QMessageBox.warning(
                self,
                "Run Workflow",
                "These workflow steps do not match active commands:\n\n" + "\n".join(missing),
            )
            return
        names = [commands_by_id[step].name for step in steps]
        if (
            QtWidgets.QMessageBox.question(
                self,
                "Run Workflow",
                f"Run workflow '{workflow.get('name', 'Unnamed workflow')}'?\n\n" + "\n".join(f"- {name}" for name in names),
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return

        from rudez_workflows import WorkflowRun
        self.workflow_run = WorkflowRun(self, workflow)

    def _run_saved_workflow_dialog(self) -> None:
        workflows_file = DATA_DIR / 'workflows.json'
        if not workflows_file.exists():
            QtWidgets.QMessageBox.information(self, "Run Workflow", "No saved workflows found.")
            return
        try:
            workflows = json.loads(workflows_file.read_text(encoding="utf-8")).get("workflows", [])
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Run Workflow", f"Unable to read workflows:\n{exc}")
            return
        if not workflows:
            QtWidgets.QMessageBox.information(self, "Run Workflow", "No saved workflows found.")
            return
        names = [workflow.get("name", "Unnamed workflow") for workflow in workflows]
        name, ok = QtWidgets.QInputDialog.getItem(self, "Run Workflow", "Workflow:", names, 0, False)
        if not ok:
            return
        workflow = workflows[names.index(name)]
        self._run_workflow_definition(workflow)

    def _prepare_command(self, command: Command) -> Optional[Command]:
        if command.input_schema:
            from rudez_productivity import prepare_inputs
            return prepare_inputs(command, self)
        if not command.template_vars:
            return command
        values: Dict[str, str] = {}
        for variable in command.template_vars:
            value, ok = QtWidgets.QInputDialog.getText(self, "Command Template", f"{variable}:")
            if not ok:
                return None
            values[variable] = value

        def apply_template(value: Any) -> Any:
            if isinstance(value, str):
                result = value
                for key, replacement in values.items():
                    result = result.replace("{" + key + "}", replacement)
                    result = result.replace("${" + key + "}", replacement)
                return result
            if isinstance(value, list):
                return [apply_template(item) for item in value]
            if isinstance(value, dict):
                return {k: apply_template(v) for k, v in value.items()}
            return value

        data = asdict(command)
        data["payload"] = apply_template(data["payload"])
        data["args"] = apply_template(data["args"])
        data["cwd"] = apply_template(data["cwd"])
        data["env"] = apply_template(data["env"])
        return Command(**data)

    def _show_dashboard(self) -> None:
        counts = self._dashboard_counts()
        running = len(self._process_manager.processes)
        recent = len(AppState.load_recent())
        text = (
            f"Runnable: {counts['Runnable']}\n"
            f"Broken: {counts['Broken']}\n"
            f"External dependency: {counts['External dependency']}\n"
            f"Running processes: {running}\n"
            f"Recent commands tracked: {recent}\n"
            f"Run log: {RUN_LOG_FILE}"
        )
        QtWidgets.QMessageBox.information(self, "Dashboard", text)

    def _show_daily_tools(self) -> None:
        try:
            from rudez_daily_tools import DailyToolsDialog
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Daily Tools", f"Unable to load Daily Tools:\n{exc}")
            return
        dialog = DailyToolsDialog(self)
        from rudez_controls import scroll_content
        scroll_content(dialog)
        dialog.exec()

    def _open_cockpit_dialog(self, dialog_name: str) -> None:
        try:
            import rudez_cockpit
            dialog_class = getattr(rudez_cockpit, dialog_name)
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Cockpit", f"Unable to load {dialog_name}:\n{exc}")
            return
        dialog = dialog_class(self)
        from rudez_controls import scroll_content
        scroll_content(dialog)
        dialog.exec()

    def _show_health_check(self) -> None:
        lines = []
        for command in self._store.all():
            status, issues = HealthChecker.check(command)
            if status != "Runnable":
                lines.append(f"{status}: {command.name}\n  " + "\n  ".join(issues))
        if not lines:
            lines.append("All configured commands look runnable from static checks.")
        self._show_text_dialog("Command Health", "\n\n".join(lines))

    def _show_dependencies(self) -> None:
        missing = DependencyChecker.missing_requirements()
        if missing:
            text = "Missing packages:\n" + "\n".join(f"- {item}" for item in missing)
        else:
            text = "All packages listed in requirements.txt appear installed."
        self._show_text_dialog("Dependencies", text)

    def _install_missing_packages(self) -> None:
        missing = DependencyChecker.missing_requirements()
        if not missing:
            QtWidgets.QMessageBox.information(self, "Install Missing", "No missing packages detected.")
            return
        if (
            QtWidgets.QMessageBox.question(
                self,
                "Install Missing Packages",
                "Install missing packages with pip?\n\n" + "\n".join(missing),
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            != QtWidgets.QMessageBox.StandardButton.Yes
        ):
            return
        command = Command(
            id="internal-install-missing",
            name="Install missing Python packages",
            category="Maintenance",
            type="shell",
            payload=f"python -m pip install {' '.join(missing)}",
            cwd=".",
        )
        Runner.run(command)

    def _backup_portable(self) -> None:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        target = BACKUP_DIR / f"RudezSuite-backup-{stamp}.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for relative in [
                "data/commands.json",
                'data/applications.json',
                "data/bundled_commands.json",
                "data/disabled_commands.json",
                "data/settings.json",
                "data/script_manifest.json",
                "data/daily_tools_config.json",
                "data/daily_tools_state.json",
                "data/workflows.json",
                "data/monitors.json",
                "data/credential_placeholders.json",
                "data/notifications.jsonl",
                "requirements.txt",
                "README.md",
                "SCRIPT_AUDIT.md",
                "COMMERCIAL_ROADMAP.md",
            ]:
                path = DATA_DIR / relative[5:] if relative.startswith('data/') else APP_DIR / relative
                if path.exists():
                    archive.write(path, relative)
        QtWidgets.QMessageBox.information(self, "Backup Portable", f"Backup created:\n{target}")

    def _show_text_dialog(self, title: str, text: str) -> None:
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(title)
        layout = QtWidgets.QVBoxLayout(dialog)
        viewer = QtWidgets.QPlainTextEdit()
        viewer.setReadOnly(True)
        viewer.setPlainText(text)
        layout.addWidget(viewer)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(900, 600)
        dialog.exec()

    def _export(self) -> None:
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self,
            "Export commands",
            str(app_data_dir() / "commands_export.json"),
            "JSON (*.json)",
        )
        if not out:
            return
        try:
            self._store.export_to(Path(out))
            QtWidgets.QMessageBox.information(self, "Export", f"Exported to:\n{out}")
        except Exception as e:
            logger.exception("Export failed")
            QtWidgets.QMessageBox.critical(self, "Export failed", str(e))

    def _import(self) -> None:
        inp, _ = QtWidgets.QFileDialog.getOpenFileName(
            self,
            "Import commands",
            str(app_data_dir()),
            "JSON (*.json)",
        )
        if not inp:
            return

        mode = QtWidgets.QMessageBox.question(
            self,
            "Import mode",
            "Choose import mode:\n\n"
            "- Yes = Merge (overwrite commands if IDs collide)\n"
            "- No  = Replace (discard current commands)\n",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
        )
        chosen = "merge" if mode == QtWidgets.QMessageBox.StandardButton.Yes else "replace"

        try:
            self._store.import_from(Path(inp), chosen)
            QtWidgets.QMessageBox.information(self, "Import", f"Imported ({chosen}) from:\n{inp}")
        except Exception as e:
            logger.exception("Import failed")
            QtWidgets.QMessageBox.critical(self, "Import failed", str(e))


class TrayApp(QtCore.QObject):
    def __init__(
        self,
        store: CommandStore,
        settings: SettingsStore,
        request_palette_hotkey_change_cb,
        request_manager_hotkey_change_cb,
        minimize_manager_to_tray_cb,
        set_theme_cb,
        quit_app_cb,
        process_manager: ProcessManager,
    ) -> None:
        super().__init__()
        self._store = store
        self._settings = settings
        self._minimize_manager_to_tray_cb = minimize_manager_to_tray_cb

        self.palette = CommandPalette(store)
        self.manager = ManagerWindow(
            store,
            settings,
            request_palette_hotkey_change_cb,
            request_manager_hotkey_change_cb,
            minimize_manager_to_tray_cb,
            set_theme_cb,
            quit_app_cb,
            process_manager,
        )

        self.tray = QtWidgets.QSystemTrayIcon()
        self.tray.setToolTip(APP_NAME)
        self.tray.setIcon(QtGui.QIcon(str(APP_DIR / 'assets' / 'rudez-suite.ico')))

        menu = QtWidgets.QMenu()
        act_palette = menu.addAction("Open Palette")
        act_mgr = menu.addAction("Open Manager")
        act_hide_mgr = menu.addAction("Hide Manager to Tray")
        menu.addSeparator()
        act_hotkey_palette = menu.addAction("Set Palette Hotkey…")
        act_hotkey_mgr = menu.addAction("Set Manager Hotkey…")
        act_show = menu.addAction("Show Hotkeys")
        menu.addSeparator()
        act_quit = menu.addAction("Quit")

        act_palette.triggered.connect(self.toggle_palette)
        act_mgr.triggered.connect(self.manager.show_and_focus)
        act_hide_mgr.triggered.connect(self._minimize_manager_to_tray_cb)
        act_hotkey_palette.triggered.connect(request_palette_hotkey_change_cb)
        act_hotkey_mgr.triggered.connect(request_manager_hotkey_change_cb)
        act_show.triggered.connect(self._show_hotkeys)
        act_quit.triggered.connect(QtWidgets.QApplication.instance().quit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    @QtCore.Slot()
    def toggle_palette(self) -> None:
        if self.palette.isVisible():
            self.palette.hide()
        else:
            self.palette.show()
            self.palette.raise_()
            self.palette.activateWindow()

    def _on_tray_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        if reason == QtWidgets.QSystemTrayIcon.ActivationReason.Trigger:
            # Single click: toggle palette (fast)
            self.toggle_palette()
        elif reason == QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick:
            # Double click: open manager
            self.manager.show_and_focus()

    def _show_hotkeys(self) -> None:
        QtWidgets.QMessageBox.information(
            None,
            APP_NAME,
            f"Palette: {hotkey_to_text(self._settings.palette_hotkey())}\n"
            f"Manager: {hotkey_to_text(self._settings.manager_hotkey())}",
        )


# --------------------------- App orchestration ---------------------------

class App(QtWidgets.QApplication):
    def __init__(self, argv: List[str]) -> None:
        super().__init__(argv)
        from rudez_controls import ScreenGuard
        self.screen_guard = ScreenGuard(self)
        self.installEventFilter(self.screen_guard)
        self.setOrganizationName(ORG_NAME)
        self.setApplicationName(APP_NAME)
        self.setWindowIcon(QtGui.QIcon(str(APP_DIR / 'assets' / 'rudez-suite.ico')))

        if not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            QtWidgets.QMessageBox.critical(None, APP_NAME, "System tray is not available.")
            sys.exit(1)

        self.store = CommandStore(commands_path())
        self.store.load()

        self.settings = SettingsStore(settings_path())
        self.settings.load()

        self._apply_theme(self.settings.theme_name())
        # Ctrl+C should not tear down the GUI or the launcher batch job.
        # Use the Manager's Kill button for child processes and Quit Application for the app.
        signal.signal(signal.SIGINT, signal.SIG_IGN)

        self.event_q: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self.hotkey_thread: Optional[HotkeyThread] = None
        self.process_manager = ProcessManager()
        Runner.set_process_manager(self.process_manager)
        from rudez_schedule import ScheduleService
        self.scheduler = ScheduleService(MONITORS_FILE, self.store, self.process_manager, Runner)

        self.ui = TrayApp(
            self.store,
            self.settings,
            self.request_palette_hotkey_change,
            self.request_manager_hotkey_change,
            self.minimize_manager_to_tray,
            self.set_theme,
            self.quit,
            self.process_manager,
        )

        self.poll = QtCore.QTimer()
        self.poll.timeout.connect(self._drain_events)
        self.poll.start(50)

        self._start_hotkeys()

    def _apply_theme(self, theme_name: str) -> None:
        self.setPalette(build_theme_palette(theme_name))
        self.setStyleSheet(build_theme_stylesheet(theme_name))

    @QtCore.Slot()
    def set_dark_mode(self, enabled: bool) -> None:
        self.settings.set_dark_mode(enabled)
        self._apply_theme(self.settings.theme_name())

        # ensure palette window updates immediately
        for w in self.allWidgets():
            w.update()

        self.ui.tray.showMessage(
            APP_NAME,
            f"Theme set to {self.settings.theme_name()}",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            1500,
        )

    @QtCore.Slot()
    def set_theme(self, theme_name: str) -> None:
        self.settings.set_theme_name(theme_name)
        self._apply_theme(theme_name)

        for w in self.allWidgets():
            w.update()

        self.ui.tray.showMessage(
            APP_NAME,
            f"Theme set to {theme_name}",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            1500,
        )

    @QtCore.Slot()
    def minimize_manager_to_tray(self) -> None:
        if self.ui.manager.isVisible():
            self.ui.manager.hide()
        self.ui.tray.showMessage(
            APP_NAME,
            "Manager is in the system tray. Use the tray menu or Manager hotkey to reopen.",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            2500,
        )

    def _start_hotkeys(self) -> None:
        self._stop_hotkeys()
        phk = self.settings.palette_hotkey()
        mhk = self.settings.manager_hotkey()
        self.hotkey_thread = HotkeyThread(self.event_q, phk, mhk)
        self.hotkey_thread.start()
        logger.info("Hotkeys active: palette=%s manager=%s", hotkey_to_text(phk), hotkey_to_text(mhk))

    def _stop_hotkeys(self) -> None:
        if self.hotkey_thread:
            try:
                self.hotkey_thread.stop()
            except Exception:
                pass
            self.hotkey_thread = None

    def _drain_events(self) -> None:
        try:
            while True:
                evt, payload = self.event_q.get_nowait()
                if evt == "toggle_palette":
                    self.ui.toggle_palette()
                elif evt == "show_manager":
                    self.ui.manager.show_and_focus()
                elif evt == "hotkey_error":
                    self._handle_hotkey_error(payload)
        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt ignored by %s; use Quit Application to exit", APP_NAME)
            return
        except queue.Empty:
            return

    def _handle_hotkey_error(self, payload: Dict[str, Any]) -> None:
        hk: HotkeySpec = payload.get("hotkey", DEFAULT_PALETTE_HOTKEY)
        hotkey_id = payload.get("id")
        winerr = payload.get("win_error", 0)

        which = "Palette" if hotkey_id == HOTKEY_ID_PALETTE else "Manager"
        QtWidgets.QMessageBox.warning(
            None,
            APP_NAME,
            f"Failed to register {which} hotkey {hotkey_to_text(hk)} (WinError={winerr}).\n"
            "Choose another hotkey.",
        )
        if hotkey_id == HOTKEY_ID_PALETTE:
            self.request_palette_hotkey_change()
        else:
            self.request_manager_hotkey_change()

    @QtCore.Slot()
    def request_palette_hotkey_change(self) -> None:
        dlg = HotkeyPickerDialog("Set Palette Hotkey", self.settings.palette_hotkey(), None)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        new_hk = dlg.picked()
        self.settings.set_palette_hotkey(new_hk)
        self._start_hotkeys()
        self.ui.tray.showMessage(
            APP_NAME,
            f"Palette hotkey set to {hotkey_to_text(new_hk)}",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            2500,
        )

    @QtCore.Slot()
    def request_manager_hotkey_change(self) -> None:
        dlg = HotkeyPickerDialog("Set Manager Hotkey", self.settings.manager_hotkey(), None)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        new_hk = dlg.picked()
        self.settings.set_manager_hotkey(new_hk)
        self._start_hotkeys()
        self.ui.tray.showMessage(
            APP_NAME,
            f"Manager hotkey set to {hotkey_to_text(new_hk)}",
            QtWidgets.QSystemTrayIcon.MessageIcon.Information,
            2500,
        )

    def quit(self) -> None:
        from rudez_workflows import WorkflowRun
        from rudez_terminal import TerminalView
        from rudez_daily_tools import ToolWorker
        from rudez_connections import ConnectionWorker
        self.ui.manager._save_workspace()
        for workflow in self.ui.manager.findChildren(WorkflowRun): workflow.cancel(preserve_apps=True)
        for terminal in self.ui.manager.findChildren(TerminalView): terminal.stop()
        for worker in self.ui.manager.findChildren(ToolWorker):
            if worker.isRunning(): worker.cancel(); worker.wait(3000)
        for worker in self.ui.manager.findChildren(ConnectionWorker):
            if worker.isRunning(): worker.wait(32000)
        for pid in list(self.process_manager.processes):
            command = self.process_manager.commands.get(pid)
            if command is None or command.type != 'application': self.process_manager.terminate(pid)
        self._stop_hotkeys()
        super().quit()


def main() -> int:
    setup_logging()
    if os.name == 'nt':
        # Give Windows a stable application identity instead of grouping under Python.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('RudezSuite.Desktop')
    app = App(sys.argv)
    logger.info("Started %s", APP_NAME)
    try:
        return app.exec()
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received in main; quitting %s", APP_NAME)
        app.quit()
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
