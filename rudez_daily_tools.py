from __future__ import annotations

import datetime as _dt
import base64
import csv
import html
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List

from PySide6 import QtCore, QtGui, QtWidgets


APP_DIR = Path(__file__).resolve().parent
from rudez_paths import DATA_DIR
CONFIG_FILE = DATA_DIR / "daily_tools_config.json"
COMMANDS_FILE = DATA_DIR / "commands.json"
RUN_LOG_FILE = DATA_DIR / "run_log.jsonl"
DAILY_TOOLS_HISTORY_FILE = DATA_DIR / "daily_tools_history.jsonl"
DAILY_TOOLS_STATE_FILE = DATA_DIR / "daily_tools_state.json"


DEFAULT_CONFIG: Dict[str, Any] = {
    "startup": {
        "urls": [],
        "apps": [],
        "folders": [],
    },
    "end_of_day": {
        "ticket_keywords": ["ticket", "incident", "case"],
        "watch_folders": [],
    },
    "redaction": {
        "extra_patterns": [],
        "mask": "[REDACTED]",
    },
    "file_tools": {
        "rename_prefix_date_format": "%Y%m%d",
        "snapshot_dir": "data/folder_snapshots",
    },
    "dependency_doctor": {
        "required_folders": [],
        "required_executables": ["python", "powershell.exe"],
    },
    "jira_snapshot": {
        "queue_urls": [],
    },
    "outlook": {
        "attachment_save_dir": "data/outlook_attachments",
        "default_days_back": 7,
    },
    "network_checks": {
        "default_ports": [80, 443, 3389],
        "timeout_seconds": 5,
    },
    "worknote": {
        "default_owner": "",
        "default_status": "In progress",
    },
    "reputation": {
        "virustotal_url": "https://www.virustotal.com/gui/search/{indicator}",
        "abuseipdb_url": "https://www.abuseipdb.com/check/{indicator}",
        "urlscan_url": "https://urlscan.io/search/#{indicator}",
    },
    "timezone_helper": {
        "timezones": ["UTC", "Europe/Berlin", "Europe/London", "US/Eastern", "US/Pacific"],
    },
    "sla": {
        "business_start": "09:00",
        "business_end": "17:00",
        "priority_hours": {"P1": 4, "P2": 8, "P3": 24, "P4": 72},
        "skip_weekends": True,
    },
    "change_windows": {
        "windows": [
            {"name": "Default weekday window", "days": ["Mon", "Tue", "Wed", "Thu"], "start": "18:00", "end": "22:00"}
        ],
    },
    "query_builders": {
        "kql_table": "DeviceEvents",
        "splunk_index": "main",
        "splunk_sourcetype": "*",
        "time_range": "24h",
    },
    "firewall": {
        "default_protocol": "TCP",
        "default_action": "Allow",
        "default_environment": "Production",
    },
    "evidence": {
        "bundle_dir": "data/evidence_bundles",
    },
    "table_formatter": {
        "format": "markdown",
    },
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = json.loads(json.dumps(base))
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config() -> Dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        current = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return deep_merge(DEFAULT_CONFIG, current)
    except Exception:
        backup = CONFIG_FILE.with_suffix(".broken.json")
        shutil.copy2(CONFIG_FILE, backup)
        save_config(DEFAULT_CONFIG)
        return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(config: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG_FILE.with_suffix('.tmp')
    temporary.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(CONFIG_FILE)


def load_tool_state() -> Dict[str, Any]:
    return load_json_file(DAILY_TOOLS_STATE_FILE, {"favorites": []})


def save_tool_state(state: Dict[str, Any]) -> None:
    DAILY_TOOLS_STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def load_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def append_tool_history(entry: Dict[str, Any]) -> None:
    DAILY_TOOLS_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with DAILY_TOOLS_HISTORY_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def lines(value: str) -> List[str]:
    return [line.strip() for line in value.splitlines() if line.strip()]


def workspace_output(value):
    path = Path(value)
    if path.is_absolute(): return path
    return DATA_DIR.joinpath(*path.parts[1:]) if path.parts and path.parts[0] == 'data' else APP_DIR / path


def bullet(items: List[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- None found"


def read_commands() -> List[Dict[str, Any]]:
    if not COMMANDS_FILE.exists():
        return []
    try:
        return json.loads(COMMANDS_FILE.read_text(encoding="utf-8")).get("commands", [])
    except Exception:
        return []


def read_run_log(limit: int = 2000) -> List[Dict[str, Any]]:
    if not RUN_LOG_FILE.exists():
        return []
    entries: List[Dict[str, Any]] = []
    for raw in RUN_LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
        try:
            entries.append(json.loads(raw))
        except Exception:
            continue
    return entries


def clipboard_text() -> str:
    clip = QtWidgets.QApplication.clipboard()
    return clip.text()


def set_clipboard_text(text: str) -> None:
    QtWidgets.QApplication.clipboard().setText(text)


def clean_clipboard_text(text: str, config: Dict[str, Any]) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"https?://\S*?(utm_[^=\s]+|fbclid|gclid)[^\s]*", lambda m: m.group(0).split("?")[0], text)
    return text.strip()


def redact_text(text: str, config: Dict[str, Any]) -> str:
    mask = str(config.get("redaction", {}).get("mask", "[REDACTED]"))
    patterns = [
        r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
        r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*\S+",
        r"\b\+?\d[\d\s().-]{7,}\d\b",
    ]
    patterns.extend(str(p) for p in config.get("redaction", {}).get("extra_patterns", []))
    result = text
    for pattern in patterns:
        result = re.sub(pattern, mask, result, flags=re.IGNORECASE)
    return result


def tool_daily_startup(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    cfg = config.get("startup", {})
    actions = []
    for url in cfg.get("urls", []):
        actions.append(f"Open URL: {url}")
        if allow_changes:
            webbrowser.open_new_tab(str(url))
    for folder in cfg.get("folders", []):
        actions.append(f"Open folder: {folder}")
        if allow_changes and Path(folder).exists():
            os.startfile(str(folder))  # type: ignore[attr-defined]
    for app in cfg.get("apps", []):
        actions.append(f"Launch app: {app}")
        if allow_changes:
            subprocess.Popen(str(app), shell=True)
    return "Daily startup actions:\n" + bullet(actions)


def tool_end_of_day(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    commands = read_commands()
    logs = read_run_log(500)
    today = _dt.datetime.now().date().isoformat()
    today_logs = [e for e in logs if str(e.get("timestamp", "")).startswith(today)]
    failures = [e for e in today_logs if int(e.get("exit_code", 0) or 0) != 0]
    long_runs = sorted(today_logs, key=lambda e: float(e.get("duration_seconds", 0) or 0), reverse=True)[:5]
    open_items = [line for line in lines(input_text) if re.search(r"\b(todo|follow|blocked|next|ticket|incident)\b", line, re.I)]
    return "\n".join([
        f"End-of-day report for {today}",
        "",
        f"Commands configured: {len(commands)}",
        f"Commands run today: {len(today_logs)}",
        f"Failures today: {len(failures)}",
        "",
        "Noted open items:",
        bullet(open_items),
        "",
        "Top long-running commands:",
        bullet([f"{e.get('name', 'unknown')} - {e.get('duration_seconds')}s exit={e.get('exit_code')}" for e in long_runs]),
    ])


def tool_clipboard_cleaner(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    source = input_text.strip() or clipboard_text()
    result = clean_clipboard_text(source, config)
    if allow_changes:
        set_clipboard_text(result)
    return result


def tool_ticket_summary(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    text = input_text.strip()
    errors = re.findall(r"(?im).*(error|failed|exception|denied|timeout|critical).*", text)
    ids = re.findall(r"\b(?:INC|REQ|CHG|CASE|TICKET)[-_\s]?\d+\b", text, flags=re.I)
    return "\n".join([
        "Ticket summary",
        "",
        f"Reference IDs: {', '.join(sorted(set(ids))) or 'None found'}",
        f"Impact: {first_sentence(text) or 'Needs assessment'}",
        f"Evidence: {len(errors)} suspicious/error lines found",
        "Actions taken:",
        "- Reviewed supplied details",
        "- Extracted indicators and errors",
        "Next step:",
        "- Validate owner, impact, and required follow-up",
        "",
        "Notable lines:",
        bullet(errors[:12]),
    ])


def first_sentence(text: str) -> str:
    match = re.search(r"(.{20,220}?)(?:[.!?]\s|$)", re.sub(r"\s+", " ", text.strip()))
    return match.group(1).strip() if match else ""


def tool_email_actions(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    items = []
    for line in lines(input_text):
        if re.search(r"\b(please|can you|action|todo|follow up|by \w+day|deadline|due)\b", line, re.I):
            owner = re.search(r"\b(?:owner|assigned to|for)\s*[:=-]?\s*([A-Z][\w .-]+)", line)
            date = re.search(r"\b(?:by|due|before|on)\s+([A-Za-z]+\s+\d{1,2}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})", line, re.I)
            items.append(f"{line} | owner={owner.group(1).strip() if owner else 'unknown'} | due={date.group(1) if date else 'unknown'}")
    return "Extracted actions:\n" + bullet(items)


def tool_meeting_notes(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    decisions, actions, blockers, notes = [], [], [], []
    for line in lines(input_text):
        if re.search(r"\b(decided|decision|agreed)\b", line, re.I):
            decisions.append(line)
        elif re.search(r"\b(action|todo|follow|owner|due)\b", line, re.I):
            actions.append(line)
        elif re.search(r"\b(blocked|blocker|risk|issue|waiting)\b", line, re.I):
            blockers.append(line)
        else:
            notes.append(line)
    return "\n".join([
        "Meeting notes",
        "",
        "Decisions:",
        bullet(decisions),
        "",
        "Action items:",
        bullet(actions),
        "",
        "Blockers / risks:",
        bullet(blockers),
        "",
        "Notes:",
        bullet(notes[:30]),
    ])


def tool_log_analyzer(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    text = input_text
    findings = {
        "Errors": re.findall(r"(?im)^.*(?:error|exception|failed|fatal|critical|traceback).*$", text),
        "Warnings": re.findall(r"(?im)^.*(?:warn|warning|deprecated|retry).*$", text),
        "IPs": sorted(set(re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", text))),
        "URLs": sorted(set(re.findall(r"https?://[^\s)>\"]+", text))),
        "Timestamps": sorted(set(re.findall(r"\b\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}\b", text)))[:20],
    }
    sections = []
    for name, values in findings.items():
        sections.extend([name + ":", bullet(values[:25]), ""])
    return "\n".join(sections).strip()


def tool_bulk_renamer(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    from rudez_fileops import rename_plan, apply_plan
    rows = rename_plan(input_text.strip().strip('"'), config.get('file_tools', {}).get('rename_prefix_date_format', '%Y%m%d'))
    result = ('Applied changes:\n' if allow_changes else 'Dry run changes:\n') + bullet([f"{r['source']} -> {r['target']}" for r in rows])
    if allow_changes: result += '\nUndo journal: ' + str(apply_plan(rows, DATA_DIR / 'file_operations'))
    return result


def folder_snapshot(folder: Path) -> Dict[str, Dict[str, Any]]:
    result = {}
    for path in folder.rglob("*"):
        if path.is_file():
            stat = path.stat()
            result[str(path.relative_to(folder))] = {"size": stat.st_size, "mtime": int(stat.st_mtime)}
    return result


def tool_folder_diff(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    folder = Path(input_text.strip().strip('"'))
    if not folder.exists() or not folder.is_dir():
        return "Enter a valid folder path to snapshot/diff."
    snap_dir = workspace_output(config.get("file_tools", {}).get("snapshot_dir", "data/folder_snapshots"))
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_file = snap_dir / (re.sub(r"[^A-Za-z0-9_.-]+", "_", str(folder.resolve())) + ".json")
    current = folder_snapshot(folder)
    if not snap_file.exists():
        snap_file.write_text(json.dumps(current, indent=2), encoding="utf-8")
        return f"Baseline snapshot created: {snap_file}"
    previous = json.loads(snap_file.read_text(encoding="utf-8"))
    added = sorted(set(current) - set(previous))
    removed = sorted(set(previous) - set(current))
    changed = sorted(k for k in set(current) & set(previous) if current[k] != previous[k])
    if allow_changes:
        snap_file.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return "\n".join([
        f"Snapshot: {snap_file}",
        "Added:",
        bullet(added[:100]),
        "",
        "Removed:",
        bullet(removed[:100]),
        "",
        "Changed:",
        bullet(changed[:100]),
        "",
        "Check 'Allow file changes' to update the baseline after this diff.",
    ])


def tool_screenshot(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    if not allow_changes:
        return "Check 'Allow file changes' to capture a screenshot."
    try:
        import pyautogui  # type: ignore
    except Exception as exc:
        return f"PyAutoGUI is required for screenshots: {exc}"
    out_dir = DATA_DIR / 'screenshots'
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (_dt.datetime.now().strftime("screenshot_%Y%m%d_%H%M%S.png"))
    image = pyautogui.screenshot()
    image.save(target)
    return f"Screenshot saved: {target}"


def tool_redactor(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    result = redact_text(input_text.strip() or clipboard_text(), config)
    if allow_changes:
        set_clipboard_text(result)
    return result


def tool_dependency_doctor(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    req_path = APP_DIR / "requirements.txt"
    packages = []
    if req_path.exists():
        packages = [re.split(r"[<>=!~\[]", raw.strip(), 1)[0] for raw in req_path.read_text().splitlines() if raw.strip() and not raw.startswith("#")]
    missing_packages = []
    for package in packages:
        module = {"beautifulsoup4": "bs4", "python-docx": "docx", "pymupdf": "fitz", "pywin32": "win32com"}.get(package.lower(), package.replace("-", "_"))
        try:
            __import__(module)
        except Exception:
            missing_packages.append(package)
    missing_exec = [exe for exe in config.get("dependency_doctor", {}).get("required_executables", []) if not shutil.which(str(exe))]
    missing_folders = [folder for folder in config.get("dependency_doctor", {}).get("required_folders", []) if not Path(folder).exists()]
    return "\n".join([
        "Dependency doctor",
        "",
        "Missing Python packages:",
        bullet(sorted(set(missing_packages))),
        "",
        "Missing executables:",
        bullet(missing_exec),
        "",
        "Missing configured folders:",
        bullet(missing_folders),
    ])


def tool_command_pack(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    if not allow_changes:
        return "Check 'Allow file changes' to export a command pack."
    out_dir = APP_DIR / "exports"
    out_dir.mkdir(exist_ok=True)
    target = out_dir / f"command_pack_{_dt.datetime.now():%Y%m%d_%H%M%S}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel in ["data/commands.json", "data/settings.json", "data/daily_tools_config.json", 'data/applications.json', "README.md"]:
            path = DATA_DIR / rel[5:] if rel.startswith('data/') else APP_DIR / rel
            if path.exists():
                archive.write(path, rel)
    return f"Command pack exported: {target}"


def tool_reminder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    parts = input_text.strip().splitlines()
    if not parts:
        return "Enter reminder text on the first line. Optional second line: minutes from now."
    minutes = 15
    if len(parts) > 1 and parts[1].strip().isdigit():
        minutes = int(parts[1].strip())
    due = _dt.datetime.now() + _dt.timedelta(minutes=minutes)
    reminder = {"due": due.isoformat(timespec="seconds"), "text": parts[0]}
    path = DATA_DIR / "reminders.jsonl"
    if allow_changes:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(reminder, ensure_ascii=False) + "\n")
    return f"Reminder {'saved' if allow_changes else 'preview'} for {due:%Y-%m-%d %H:%M}: {parts[0]}"


def tool_jira_snapshot(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    urls = config.get("jira_snapshot", {}).get("queue_urls", [])
    if allow_changes:
        for url in urls:
            webbrowser.open_new_tab(str(url))
    return "Configured queue URLs:\n" + bullet([str(url) for url in urls])


def tool_outlook_attachments(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    try:
        import win32com.client  # type: ignore
    except Exception as exc:
        return f"Outlook COM is unavailable: {exc}"
    if not allow_changes:
        return "Check 'Allow file changes' to save matching Outlook attachments."
    terms = [term.lower() for term in lines(input_text)]
    save_dir = workspace_output(config.get("outlook", {}).get("attachment_save_dir", "data/outlook_attachments"))
    save_dir.mkdir(parents=True, exist_ok=True)
    outlook = win32com.client.Dispatch("Outlook.Application").GetNamespace("MAPI")
    inbox = outlook.GetDefaultFolder(6)
    saved = []
    for item in list(inbox.Items)[-200:]:
        subject = str(getattr(item, "Subject", ""))
        if terms and not any(term in subject.lower() for term in terms):
            continue
        for attachment in getattr(item, "Attachments", []):
            target = save_dir / str(attachment.FileName)
            attachment.SaveAsFile(str(target))
            saved.append(str(target))
    return "Saved attachments:\n" + bullet(saved)


def tool_doc_extract(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    path = Path(input_text.strip().strip('"'))
    if not path.exists():
        return "Enter a valid PDF, DOCX, or TXT path."
    if path.suffix.lower() == ".txt":
        return path.read_text(encoding="utf-8", errors="replace")[:20000]
    if path.suffix.lower() == ".docx":
        try:
            import docx  # type: ignore
        except Exception as exc:
            return f"python-docx is required: {exc}"
        doc = docx.Document(str(path))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())[:20000]
    if path.suffix.lower() == ".pdf":
        try:
            import fitz  # type: ignore
        except Exception as exc:
            return f"PyMuPDF is required: {exc}"
        with fitz.open(str(path)) as pdf:
            return "\n".join(page.get_text() for page in pdf)[:20000]
    return "Unsupported file type. Use PDF, DOCX, or TXT."


def tool_network_checks(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    targets = lines(input_text)
    if not targets:
        return "Enter hostnames or URLs, one per line."
    timeout = float(config.get("network_checks", {}).get("timeout_seconds", 5))
    ports = [int(p) for p in config.get("network_checks", {}).get("default_ports", [80, 443])]
    rows = []
    for target in targets:
        host = re.sub(r"^https?://", "", target).split("/")[0].split(":")[0]
        try:
            ip = socket.gethostbyname(host)
        except Exception as exc:
            rows.append(f"{host}: DNS failed: {exc}")
            continue
        rows.append(f"{host}: {ip}")
        for port in ports:
            started = time.time()
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                code = sock.connect_ex((host, port))
                rows.append(f"  port {port}: {'open' if code == 0 else 'closed'} ({round((time.time() - started) * 1000)} ms)")
        if 443 in ports:
            rows.append("  TLS: " + tls_expiry(host, timeout))
    return "\n".join(rows)


def tls_expiry(host: str, timeout: float) -> str:
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
        not_after = cert.get("notAfter", "")
        return not_after or "certificate found"
    except Exception as exc:
        return f"unavailable: {exc}"


def tool_worknote(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    cfg = config.get("worknote", {})
    return "\n".join([
        f"Worknote - {_dt.datetime.now():%Y-%m-%d %H:%M}",
        f"Owner: {cfg.get('default_owner', '')}",
        f"Status: {cfg.get('default_status', 'In progress')}",
        "",
        "Summary:",
        first_sentence(input_text) or "Add summary.",
        "",
        "Evidence / output:",
        textwrap.indent(input_text.strip()[:4000] or "No evidence supplied.", "  "),
        "",
        "Next actions:",
        "- Confirm impact and owner",
        "- Attach relevant evidence",
    ])


def tool_automation_dashboard(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    commands = read_commands()
    logs = read_run_log(1000)
    used = {e.get("command_id") for e in logs if e.get("command_id")}
    failures = [e for e in logs if int(e.get("exit_code", 0) or 0) != 0]
    scripts = [c for c in commands if c.get("type") == "script"]
    missing = []
    for command in scripts:
        cwd = Path(command.get("cwd") or APP_DIR)
        if not cwd.is_absolute():
            cwd = APP_DIR / cwd
        payload = Path(str(command.get("payload", "")))
        path = payload if payload.is_absolute() else cwd / payload
        if not path.exists():
            missing.append(f"{command.get('name')}: {path}")
    never_used = [c.get("name", "") for c in commands if c.get("id") not in used][:40]
    return "\n".join([
        "Automation dashboard",
        "",
        f"Commands: {len(commands)}",
        f"Scripts: {len(scripts)}",
        f"Recent failures: {len(failures)}",
        f"Missing script files: {len(missing)}",
        "",
        "Missing script files:",
        bullet(missing[:30]),
        "",
        "Recently failed commands:",
        bullet([f"{e.get('timestamp')} {e.get('name')} exit={e.get('exit_code')}" for e in failures[-30:]]),
        "",
        "Never used commands:",
        bullet(never_used),
    ])


def extract_iocs(text: str) -> Dict[str, List[str]]:
    url_pattern = r"https?://[^\s<>\")']+"
    urls = sorted(set(re.findall(url_pattern, text, flags=re.I)))
    stripped = re.sub(url_pattern, " ", text, flags=re.I)
    ips = sorted(set(re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", stripped)))
    domains = sorted(set(
        value.lower()
        for value in re.findall(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", stripped, flags=re.I)
        if "@" not in value
    ))
    hashes = sorted(set(re.findall(r"\b[a-fA-F0-9]{32}\b|\b[a-fA-F0-9]{40}\b|\b[a-fA-F0-9]{64}\b", text)))
    emails = sorted(set(re.findall(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", text, flags=re.I)))
    cves = sorted(set(re.findall(r"\bCVE-\d{4}-\d{4,7}\b", text, flags=re.I)))
    file_paths = sorted(set(re.findall(r"(?:[A-Za-z]:\\[^\n\r\t<>|\"']+|/[A-Za-z0-9_./-]+)", text)))
    registry = sorted(set(re.findall(r"\bHK(?:LM|CU|CR|U|CC)\\[^\n\r]+", text, flags=re.I)))
    return {
        "URLs": urls,
        "IPs": ips,
        "Domains": domains,
        "Hashes": hashes,
        "Emails": emails,
        "CVEs": cves,
        "File paths": file_paths,
        "Registry keys": registry,
    }


def tool_link_collector(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    found = sorted(set(re.findall(r"https?://[^\s<>\")']+", input_text or clipboard_text(), flags=re.I)))
    grouped: Dict[str, List[str]] = {}
    for url in found:
        host = urllib.parse.urlparse(url).netloc.lower()
        grouped.setdefault(host, []).append(url)
    sections = []
    for host, urls in sorted(grouped.items()):
        sections.extend([host + ":", bullet(urls), ""])
    return "\n".join(sections).strip() or "No links found."


def tool_reputation_prep(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    indicators = []
    iocs = extract_iocs(input_text)
    for key in ("IPs", "Domains", "URLs", "Hashes"):
        indicators.extend(iocs[key])
    templates = config.get("reputation", {})
    rows = []
    for indicator in sorted(set(indicators)):
        quoted = urllib.parse.quote(indicator, safe="")
        rows.append(indicator)
        for name, template in sorted(templates.items()):
            rows.append(f"  {name}: {str(template).format(indicator=quoted)}")
        rows.append(f"  KQL: has_any('{indicator}')")
        rows.append(f"  Splunk: \"{indicator}\"")
    return "\n".join(rows) or "No indicators found."


def tool_ioc_extractor(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    iocs = extract_iocs(input_text or clipboard_text())
    return "\n\n".join(f"{name}:\n{bullet(values)}" for name, values in iocs.items())


def defang(value: str) -> str:
    value = re.sub(r"(?i)https://", "hxxps://", value)
    value = re.sub(r"(?i)http://", "hxxp://", value)
    value = value.replace(".", "[.]").replace(":", "[:]")
    return value


def refang(value: str) -> str:
    value = value.replace("[.]", ".").replace("(.)", ".").replace("[dot]", ".")
    value = value.replace("[:]", ":").replace("[colon]", ":")
    value = re.sub(r"(?i)hxxps://", "https://", value)
    value = re.sub(r"(?i)hxxp://", "http://", value)
    return value


def tool_defang_refang(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    text = input_text or clipboard_text()
    if "[.]" in text or "hxxp" in text.lower() or "[:]" in text:
        result = refang(text)
    else:
        result = defang(text)
    if allow_changes:
        set_clipboard_text(result)
    return result


def tool_hash_identifier(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    rows = []
    for value in re.findall(r"\b[a-fA-F0-9]{16,128}\b", input_text):
        length = len(value)
        kind = {32: "MD5 / NTLM", 40: "SHA1", 56: "SHA224", 64: "SHA256", 96: "SHA384", 128: "SHA512"}.get(length, "unknown hex hash")
        rows.append(f"{value}: {kind} ({length} hex chars)")
    for value in re.findall(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}", input_text):
        rows.append(f"{value}: bcrypt")
    return "\n".join(rows) or "No common hashes found."


def tool_decoder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    text = input_text.strip() or clipboard_text().strip()
    outputs = []
    outputs.append("URL decoded:\n" + urllib.parse.unquote_plus(text))
    outputs.append("HTML decoded:\n" + html.unescape(text))
    try:
        padded = text + "=" * (-len(text) % 4)
        outputs.append("Base64 decoded:\n" + base64.b64decode(padded, validate=False).decode("utf-8", "replace"))
    except Exception as exc:
        outputs.append(f"Base64 decoded:\nUnavailable: {exc}")
    return "\n\n".join(outputs)


def tool_json_formatter(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    try:
        data = json.loads(input_text or clipboard_text())
        result = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False)
        if allow_changes:
            set_clipboard_text(result)
        return result
    except Exception as exc:
        return f"Invalid JSON: {exc}"


def tool_csv_cleaner(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    raw = input_text or clipboard_text()
    sample = raw[:2048]
    dialect = csv.Sniffer().sniff(sample) if sample.strip() else csv.excel
    reader = csv.reader(raw.splitlines(), dialect)
    rows = []
    seen = set()
    for row in reader:
        cleaned = tuple(cell.strip() for cell in row)
        if not any(cleaned) or cleaned in seen:
            continue
        seen.add(cleaned)
        rows.append(cleaned)
    out = tempfile.SpooledTemporaryFile(mode="w+", newline="", encoding="utf-8")
    writer = csv.writer(out)
    writer.writerows(rows)
    out.seek(0)
    result = out.read()
    if allow_changes:
        set_clipboard_text(result)
    return result


def parse_table(text: str) -> List[List[str]]:
    rows = []
    for raw in text.splitlines():
        if "\t" in raw:
            rows.append([cell.strip() for cell in raw.split("\t")])
        elif "," in raw:
            rows.append([cell.strip() for cell in next(csv.reader([raw]))])
        elif raw.strip():
            rows.append(re.split(r"\s{2,}", raw.strip()))
    return rows


def tool_table_formatter(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    rows = parse_table(input_text or clipboard_text())
    if not rows:
        return "No table rows found."
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    fmt = str(config.get("table_formatter", {}).get("format", "markdown")).lower()
    if fmt == "jira":
        result = "||" + "||".join(rows[0]) + "||\n" + "\n".join("|" + "|".join(row) + "|" for row in rows[1:])
    elif fmt == "html":
        result = "<table>\n" + "\n".join("  <tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>" for row in rows) + "\n</table>"
    else:
        header = "| " + " | ".join(rows[0]) + " |"
        sep = "| " + " | ".join("---" for _ in rows[0]) + " |"
        body = "\n".join("| " + " | ".join(row) + " |" for row in rows[1:])
        result = "\n".join([header, sep, body]).strip()
    if allow_changes:
        set_clipboard_text(result)
    return result


def tool_regex_tester(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    parts = input_text.split("\n", 1)
    if len(parts) < 2:
        return "Line 1: regex pattern. Remaining lines: text to test."
    pattern, text = parts
    try:
        matches = list(re.finditer(pattern, text, flags=re.MULTILINE))
    except Exception as exc:
        return f"Invalid regex: {exc}"
    rows = [f"Matches: {len(matches)}"]
    for idx, match in enumerate(matches[:100], 1):
        groups = ", ".join(f"{i}={value!r}" for i, value in enumerate(match.groups(), 1))
        rows.append(f"{idx}. {match.group(0)!r} at {match.span()} {groups}")
    return "\n".join(rows)


def tool_timestamp_converter(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    values = lines(input_text)
    if not values:
        values = [_dt.datetime.now().isoformat()]
    rows = []
    for value in values:
        try:
            if re.fullmatch(r"\d{10,13}", value):
                ts = int(value) / (1000 if len(value) == 13 else 1)
                dt = _dt.datetime.fromtimestamp(ts, tz=_dt.timezone.utc)
            elif re.fullmatch(r"\d{17,18}", value):
                dt = _dt.datetime(1601, 1, 1, tzinfo=_dt.timezone.utc) + _dt.timedelta(microseconds=int(value) / 10)
            else:
                dt = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.astimezone()
            rows.append(f"{value} -> UTC {dt.astimezone(_dt.timezone.utc).isoformat()} | Local {dt.astimezone().isoformat()} | epoch {int(dt.timestamp())}")
        except Exception as exc:
            rows.append(f"{value}: unable to parse ({exc})")
    return "\n".join(rows)


def tool_timezone_helper(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    try:
        from zoneinfo import ZoneInfo
    except Exception as exc:
        return f"zoneinfo unavailable: {exc}"
    source = input_text.strip()
    dt = _dt.datetime.now().astimezone()
    if source:
        try:
            dt = _dt.datetime.fromisoformat(source.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.astimezone()
        except Exception as exc:
            return f"Enter ISO datetime, for example 2026-07-13 14:30. Error: {exc}"
    rows = []
    for zone in config.get("timezone_helper", {}).get("timezones", []):
        try:
            rows.append(f"{zone}: {dt.astimezone(ZoneInfo(zone)):%Y-%m-%d %H:%M %Z}")
        except Exception as exc:
            rows.append(f"{zone}: {exc}")
    return "\n".join(rows)


def parse_hhmm(value: str) -> _dt.time:
    hour, minute = [int(part) for part in value.split(":", 1)]
    return _dt.time(hour, minute)


def add_business_hours(start: _dt.datetime, hours: float, config: Dict[str, Any]) -> _dt.datetime:
    sla = config.get("sla", {})
    day_start = parse_hhmm(sla.get("business_start", "09:00"))
    day_end = parse_hhmm(sla.get("business_end", "17:00"))
    skip_weekends = bool(sla.get("skip_weekends", True))
    current = start
    remaining = hours
    while remaining > 0:
        if skip_weekends and current.weekday() >= 5:
            current = _dt.datetime.combine((current + _dt.timedelta(days=1)).date(), day_start)
            continue
        open_at = _dt.datetime.combine(current.date(), day_start)
        close_at = _dt.datetime.combine(current.date(), day_end)
        if current < open_at:
            current = open_at
        if current >= close_at:
            current = _dt.datetime.combine((current + _dt.timedelta(days=1)).date(), day_start)
            continue
        available = (close_at - current).total_seconds() / 3600
        if remaining <= available:
            return current + _dt.timedelta(hours=remaining)
        remaining -= available
        current = _dt.datetime.combine((current + _dt.timedelta(days=1)).date(), day_start)
    return current


def tool_sla_calculator(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    parts = lines(input_text)
    priority = parts[0].upper() if parts else "P3"
    start = _dt.datetime.now()
    if len(parts) > 1:
        start = _dt.datetime.fromisoformat(parts[1])
    hours = float(config.get("sla", {}).get("priority_hours", {}).get(priority, 24))
    due = add_business_hours(start, hours, config)
    return f"{priority}: {hours:g} business hours\nStart: {start:%Y-%m-%d %H:%M}\nDue: {due:%Y-%m-%d %H:%M}"


def tool_ticket_aging(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    rows = parse_table(input_text)
    now = _dt.datetime.now()
    results = []
    for row in rows:
        joined = " ".join(row)
        date_match = re.search(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?", joined)
        if not date_match:
            continue
        created = _dt.datetime.fromisoformat(date_match.group(0))
        age_h = round((now - created).total_seconds() / 3600, 1)
        priority = next((cell for cell in row if re.fullmatch(r"P[1-4]|High|Medium|Low", cell, re.I)), "unknown")
        results.append((age_h, priority, joined))
    results.sort(reverse=True)
    return "Oldest tickets:\n" + bullet([f"{age}h {prio}: {text[:180]}" for age, prio, text in results[:50]])


def tool_priority_matrix(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    text = input_text.lower()
    impact = 3 if "enterprise" in text or "outage" in text else 2 if "team" in text or "multiple" in text else 1
    urgency = 3 if "critical" in text or "now" in text or "blocked" in text else 2 if "today" in text else 1
    score = impact + urgency
    priority = "P1" if score >= 6 else "P2" if score == 5 else "P3" if score >= 3 else "P4"
    return f"Impact: {impact}/3\nUrgency: {urgency}/3\nSuggested priority: {priority}\nReason: score={score}"


def tool_change_window(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    now = _dt.datetime.now()
    day = now.strftime("%a")
    current = now.time()
    rows = []
    inside = []
    for window in config.get("change_windows", {}).get("windows", []):
        start = parse_hhmm(window.get("start", "00:00"))
        end = parse_hhmm(window.get("end", "23:59"))
        days = window.get("days", [])
        ok = day in days and start <= current <= end
        rows.append(f"{window.get('name')}: {'OPEN' if ok else 'closed'} ({','.join(days)} {start}-{end})")
        if ok:
            inside.append(window.get("name", "unnamed"))
    return f"Now: {now:%Y-%m-%d %H:%M %a}\nInside window: {', '.join(inside) or 'no'}\n\n" + "\n".join(rows)


def tool_certificate_inspector(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    host = (lines(input_text) or [""])[0].replace("https://", "").split("/")[0].split(":")[0]
    if not host:
        return "Enter a hostname or HTTPS URL."
    try:
        context = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=5) as sock:
            with context.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
                der = ssock.getpeercert(binary_form=True)
        not_after = cert.get("notAfter", "")
        expiry = _dt.datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z") if not_after else None
        days = (expiry - _dt.datetime.utcnow()).days if expiry else "unknown"
        return "\n".join([
            f"Host: {host}",
            f"Subject: {cert.get('subject')}",
            f"Issuer: {cert.get('issuer')}",
            f"Expires: {not_after}",
            f"Days remaining: {days}",
            f"Fingerprint SHA256: {__import__('hashlib').sha256(der).hexdigest()}",
            "SANs: " + ", ".join(value for kind, value in cert.get("subjectAltName", []) if kind == "DNS"),
        ])
    except Exception as exc:
        return f"Certificate inspection failed: {exc}"


def fetch_url(url: str, method: str = "GET") -> urllib.response.addinfourl:
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "RudezSuite/1.0"})
    return urllib.request.urlopen(req, timeout=10)


def tool_http_header(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    rows = []
    for url in lines(input_text):
        try:
            with fetch_url(url, "HEAD") as response:
                rows.append(f"{url}: {response.status} {response.reason}")
                for key, value in response.headers.items():
                    rows.append(f"  {key}: {value}")
        except Exception as exc:
            rows.append(f"{url}: {exc}")
    return "\n".join(rows) or "Enter one or more URLs."


def tool_redirect_chain(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    rows = []
    for url in lines(input_text):
        current = url if re.match(r"^https?://", url, re.I) else "https://" + url
        for _ in range(10):
            try:
                req = urllib.request.Request(current, headers={"User-Agent": "RudezSuite/1.0"})
                with opener.open(req, timeout=10) as response:
                    rows.append(f"{response.status}: {current}")
                    break
            except urllib.error.HTTPError as exc:
                rows.append(f"{exc.code}: {current}")
                location = exc.headers.get("Location")
                if not location or exc.code not in {301, 302, 303, 307, 308}:
                    break
                current = urllib.parse.urljoin(current, location)
            except Exception as exc:
                rows.append(f"{current}: {exc}")
                break
    return "\n".join(rows) or "Enter one or more URLs."


def tool_dns_lookup(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    rows = []
    for host in lines(input_text):
        host = host.replace("https://", "").replace("http://", "").split("/")[0]
        try:
            rows.append(f"{host} A/AAAA:")
            for family, _, _, _, sockaddr in socket.getaddrinfo(host, None):
                rows.append(f"  {sockaddr[0]} ({'IPv6' if family == socket.AF_INET6 else 'IPv4'})")
        except Exception as exc:
            rows.append(f"{host}: DNS failed: {exc}")
        if shutil.which("nslookup"):
            for rtype in ("MX", "TXT", "NS", "CNAME"):
                proc = subprocess.run(["nslookup", "-type=" + rtype, host], capture_output=True, text=True, timeout=8)
                interesting = [line.strip() for line in proc.stdout.splitlines() if line.strip() and "Server:" not in line and "Address:" not in line]
                rows.append(f"{rtype}: " + (" | ".join(interesting[-6:]) if interesting else "none"))
    return "\n".join(rows) or "Enter hostnames."


def tool_subnet_calc(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    rows = []
    for value in lines(input_text):
        try:
            net = ipaddress.ip_network(value, strict=False)
            hosts = net.hosts()
            first = next(hosts, None)
            last = net.broadcast_address - (1 if net.version == 4 and net.prefixlen < 31 else 0)
            rows.append(f"{net}")
            rows.append(f"  Netmask: {net.netmask}")
            rows.append(f"  Broadcast: {getattr(net, 'broadcast_address', 'n/a')}")
            rows.append(f"  Host count: {max(net.num_addresses - (2 if net.version == 4 and net.num_addresses > 2 else 0), 0)}")
            rows.append(f"  First usable: {first}")
            rows.append(f"  Last usable: {last}")
        except Exception as exc:
            rows.append(f"{value}: {exc}")
    return "\n".join(rows) or "Enter CIDR ranges, one per line."


def parse_ports(text: str) -> List[int]:
    ports = set()
    for token in re.split(r"[,;\s]+", text.strip()):
        if not token:
            continue
        if "-" in token:
            start, end = [int(x) for x in token.split("-", 1)]
            ports.update(range(start, end + 1))
        elif token.isdigit():
            ports.add(int(token))
    return sorted(p for p in ports if 0 < p <= 65535)


def compress_ports(ports: List[int]) -> str:
    if not ports:
        return ""
    ranges = []
    start = prev = ports[0]
    for port in ports[1:]:
        if port == prev + 1:
            prev = port
            continue
        ranges.append(f"{start}-{prev}" if start != prev else str(start))
        start = prev = port
    ranges.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(ranges)


def tool_port_normalizer(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    ports = parse_ports(input_text)
    return "\n".join([
        "Sorted unique:",
        ",".join(str(p) for p in ports),
        "Compressed:",
        compress_ports(ports),
        "PowerShell array:",
        "@(" + ",".join(str(p) for p in ports) + ")",
    ])


def tool_firewall_rule_builder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    cfg = config.get("firewall", {})
    vals = dict(line.split("=", 1) for line in lines(input_text) if "=" in line)
    return "\n".join([
        "Firewall rule request",
        f"Action: {vals.get('action', cfg.get('default_action', 'Allow'))}",
        f"Environment: {vals.get('environment', cfg.get('default_environment', 'Production'))}",
        f"Protocol: {vals.get('protocol', cfg.get('default_protocol', 'TCP'))}",
        f"Source: {vals.get('source', '<source>')}",
        f"Destination: {vals.get('destination', '<destination>')}",
        f"Ports: {compress_ports(parse_ports(vals.get('ports', '')))}",
        f"Business justification: {vals.get('justification', '<justification>')}",
    ])


def tool_powershell_builder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    vals = dict(line.split("=", 1) for line in lines(input_text) if "=" in line)
    path = vals.get("path", "C:\\")
    pattern = vals.get("pattern", "*.log")
    service = vals.get("service", "Spooler")
    process_name = vals.get("process", "python")
    return "\n".join([
        f"Get-ChildItem -LiteralPath {path!r} -Recurse -Filter {pattern!r} -ErrorAction SilentlyContinue",
        f"Get-Service -Name {service!r}",
        f"Get-Process -Name {process_name!r} -ErrorAction SilentlyContinue",
        "Get-ComputerInfo | Select-Object OsName, OsVersion, CsName",
    ])


def tool_event_query_builder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    vals = {"log": "Security", "ids": "4624,4625", "hours": "24"}
    vals.update(dict(line.split("=", 1) for line in lines(input_text) if "=" in line))
    ids = ",".join(str(int(x)) for x in re.findall(r"\d+", vals.get("ids", "")))
    return (
        f"$start=(Get-Date).AddHours(-{int(vals.get('hours', '24'))}); "
        f"Get-WinEvent -FilterHashtable @{{LogName='{vals['log']}'; Id=@({ids}); StartTime=$start}} | "
        "Select-Object TimeCreated,ProviderName,Id,Message"
    )


def quote_list(values: List[str]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def tool_kql_builder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    cfg = config.get("query_builders", {})
    iocs = extract_iocs(input_text)
    values = sorted(set(iocs["IPs"] + iocs["Domains"] + iocs["URLs"] + iocs["Hashes"] + iocs["Emails"]))
    table = cfg.get("kql_table", "DeviceEvents")
    return "\n".join([
        f"let indicators = dynamic([{quote_list(values)}]);",
        f"{table}",
        f"| where TimeGenerated > ago({cfg.get('time_range', '24h')})",
        "| where tostring(*) has_any (indicators)",
        "| take 100",
    ])


def tool_splunk_builder(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    cfg = config.get("query_builders", {})
    iocs = extract_iocs(input_text)
    values = sorted(set(iocs["IPs"] + iocs["Domains"] + iocs["URLs"] + iocs["Hashes"] + iocs["Emails"]))
    terms = " OR ".join(f'"{v}"' for v in values) or '"<indicator>"'
    return f"index={cfg.get('splunk_index', 'main')} sourcetype={cfg.get('splunk_sourcetype', '*')} earliest=-{cfg.get('time_range', '24h')} ({terms})"


def tool_email_header_parser(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    headers = {}
    current = None
    for raw in input_text.splitlines():
        if raw[:1].isspace() and current:
            headers[current] += " " + raw.strip()
        elif ":" in raw:
            key, value = raw.split(":", 1)
            current = key.strip()
            headers.setdefault(current, "")
            headers[current] += value.strip()
    received = [line for line in input_text.splitlines() if line.lower().startswith("received:")]
    auth = [headers.get(key, "") for key in ("Authentication-Results", "Received-SPF", "DKIM-Signature") if headers.get(key)]
    iocs = extract_iocs(input_text)
    return "\n".join([
        f"From: {headers.get('From', '')}",
        f"Return-Path: {headers.get('Return-Path', '')}",
        f"Reply-To: {headers.get('Reply-To', '')}",
        f"Subject: {headers.get('Subject', '')}",
        f"Date: {headers.get('Date', '')}",
        "",
        "Authentication hints:",
        bullet(auth),
        "",
        "Received hops:",
        bullet(received[:20]),
        "",
        "Extracted IPs/domains:",
        bullet(iocs["IPs"] + iocs["Domains"]),
    ])


def tool_phishing_triage(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    iocs = extract_iocs(input_text)
    urgency = []
    if re.search(r"\b(password|mfa|invoice|payment|wire|gift card|urgent|verify)\b", input_text, re.I):
        urgency.append("Social-engineering keywords present")
    if iocs["URLs"]:
        urgency.append("Contains URLs")
    if iocs["File paths"] or re.search(r"\.(html|hta|js|vbs|exe|scr|iso|img|zip)\b", input_text, re.I):
        urgency.append("Possible attachment or executable lure")
    return "\n".join([
        "Phishing triage",
        "",
        "Risk hints:",
        bullet(urgency),
        "",
        "Sender / header review:",
        "- Verify From, Return-Path, Reply-To alignment",
        "- Check SPF, DKIM, and DMARC results",
        "",
        "Indicators:",
        bullet(iocs["URLs"] + iocs["Domains"] + iocs["IPs"] + iocs["Emails"]),
        "",
        "Suggested actions:",
        "- Detonate or reputation-check links safely",
        "- Search mailboxes for matching sender, subject, URL, and hashes",
        "- Preserve headers and message source",
    ])


def tool_evidence_bundle(input_text: str, config: Dict[str, Any], allow_changes: bool) -> str:
    base = workspace_output(config.get("evidence", {}).get("bundle_dir", "data/evidence_bundles"))
    target = base / _dt.datetime.now().strftime("evidence_%Y%m%d_%H%M%S")
    if not allow_changes:
        return f"Check 'Allow file changes' to create evidence bundle:\n{target}"
    target.mkdir(parents=True, exist_ok=True)
    (target / "notes.txt").write_text(input_text, encoding="utf-8")
    (target / "iocs.json").write_text(json.dumps(extract_iocs(input_text), indent=2), encoding="utf-8")
    (target / "README.txt").write_text("Evidence bundle created by RudezSuite Daily Tools.\n", encoding="utf-8")
    return f"Evidence bundle created: {target}"


@dataclass(frozen=True)
class ToolSpec:
    key: str
    name: str
    category: str
    description: str
    input_hint: str
    needs_config: bool
    safe_by_default: bool
    handler: Callable[[str, Dict[str, Any], bool], str]


TOOLS: List[ToolSpec] = [
    ToolSpec("daily_startup", "Daily Startup Launcher", "Routine", "Open configured apps, folders, and URLs.", "Optional notes; uses startup config.", True, False, tool_daily_startup),
    ToolSpec("end_of_day", "End-of-Day Shutdown Report", "Routine", "Summarize today's command activity and open notes.", "Paste loose notes or TODOs.", True, True, tool_end_of_day),
    ToolSpec("clipboard_cleaner", "Smart Clipboard Cleaner", "Text", "Clean copied text and optional clipboard replacement.", "Paste text or leave empty to use clipboard.", False, True, tool_clipboard_cleaner),
    ToolSpec("ticket_summary", "Ticket Summary Generator", "SOC", "Turn raw ticket text into a concise work summary.", "Paste ticket text, logs, or email.", False, True, tool_ticket_summary),
    ToolSpec("email_actions", "Email-to-Action Extractor", "Mail", "Extract owners, deadlines, and follow-up lines.", "Paste email body.", False, True, tool_email_actions),
    ToolSpec("meeting_notes", "Meeting Notes Formatter", "Meetings", "Structure raw meeting notes.", "Paste rough notes.", False, True, tool_meeting_notes),
    ToolSpec("log_analyzer", "Log Snippet Analyzer", "SOC", "Highlight errors, warnings, IPs, URLs, and timestamps.", "Paste logs.", False, True, tool_log_analyzer),
    ToolSpec("bulk_renamer", "Bulk File Renamer", "Files", "Clean and date-prefix filenames in a folder.", "Enter folder path.", True, False, tool_bulk_renamer),
    ToolSpec("folder_diff", "Folder Snapshot / Diff", "Files", "Compare a folder against its last snapshot.", "Enter folder path.", True, True, tool_folder_diff),
    ToolSpec("screenshot", "Quick Screenshot Capture", "Files", "Capture the current screen to data/screenshots.", "No input needed.", False, False, tool_screenshot),
    ToolSpec("redactor", "Sensitive Data Redactor", "Security", "Mask emails, IPs, tokens, GUIDs, phones, and custom patterns.", "Paste text or leave empty to use clipboard.", True, True, tool_redactor),
    ToolSpec("dependency_doctor", "Dependency Doctor", "Maintenance", "Check packages, executables, and required folders.", "No input needed.", True, True, tool_dependency_doctor),
    ToolSpec("command_pack", "Command Pack Builder", "Maintenance", "Export commands and settings into a portable zip.", "No input needed.", False, False, tool_command_pack),
    ToolSpec("reminder", "Recurring Reminder Note", "Routine", "Save a local reminder note.", "Line 1: reminder text. Line 2: minutes from now.", False, False, tool_reminder),
    ToolSpec("jira_snapshot", "Jira/Service Desk Queue Snapshot", "SOC", "Open configured queue URLs.", "Optional notes; uses queue URL config.", True, False, tool_jira_snapshot),
    ToolSpec("outlook_attachments", "Outlook Attachment Harvester", "Mail", "Save attachments from recent matching inbox messages.", "Subject keywords, one per line.", True, False, tool_outlook_attachments),
    ToolSpec("doc_extract", "PDF/DOCX/TXT Text Extractor", "Documents", "Extract text from documents.", "Enter file path.", False, True, tool_doc_extract),
    ToolSpec("network_checks", "Network Quick Checks", "Network", "DNS, port checks, and TLS expiry.", "Hostnames or URLs, one per line.", True, True, tool_network_checks),
    ToolSpec("worknote", "Worknote Builder", "SOC", "Convert output and notes into a reusable worknote.", "Paste notes, output, or evidence.", True, True, tool_worknote),
    ToolSpec("automation_dashboard", "Automation Health Dashboard", "Maintenance", "Review missing scripts, failures, and unused commands.", "No input needed.", False, True, tool_automation_dashboard),
    ToolSpec("link_collector", "Link Collector", "Text", "Extract, deduplicate, and group URLs by domain.", "Paste text containing links.", False, True, tool_link_collector),
    ToolSpec("reputation_prep", "Domain/IP Reputation Prep", "Security", "Format indicators for reputation portals and searches.", "Paste IPs, domains, URLs, hashes, or email text.", True, True, tool_reputation_prep),
    ToolSpec("ioc_extractor", "IOC Extractor", "Security", "Extract IPs, domains, URLs, hashes, emails, CVEs, file paths, and registry keys.", "Paste logs, email, alerts, or notes.", False, True, tool_ioc_extractor),
    ToolSpec("defang_refang", "IOC Defanger / Refanger", "Security", "Defang normal indicators or refang already-defanged indicators.", "Paste indicators or leave empty to use clipboard.", False, True, tool_defang_refang),
    ToolSpec("hash_identifier", "Hash Identifier", "Security", "Identify common hash types from length and format.", "Paste hashes or mixed text.", False, True, tool_hash_identifier),
    ToolSpec("decoder", "Base64 / URL / HTML Decoder", "Text", "Decode common encodings from pasted text.", "Paste encoded text or leave empty to use clipboard.", False, True, tool_decoder),
    ToolSpec("json_formatter", "JSON Beautifier / Minifier", "Text", "Validate and pretty-print JSON with sorted keys.", "Paste JSON or leave empty to use clipboard.", False, True, tool_json_formatter),
    ToolSpec("csv_cleaner", "CSV Cleaner", "Text", "Trim cells, remove empty rows, and deduplicate rows.", "Paste CSV/TSV data or leave empty to use clipboard.", False, True, tool_csv_cleaner),
    ToolSpec("table_formatter", "Table Formatter", "Text", "Convert pasted rows into Markdown, Jira, or HTML table format.", "Paste CSV, TSV, or aligned rows.", True, True, tool_table_formatter),
    ToolSpec("regex_tester", "Regex Tester", "Text", "Test a regex against pasted text and show matches/groups.", "Line 1: regex. Remaining lines: test text.", False, True, tool_regex_tester),
    ToolSpec("timestamp_converter", "Timestamp Converter", "Time", "Convert epoch, FILETIME, and ISO timestamps to local/UTC.", "One timestamp per line, or blank for current time.", False, True, tool_timestamp_converter),
    ToolSpec("timezone_helper", "Timezone Meeting Helper", "Time", "Show one meeting time across configured time zones.", "ISO datetime, or blank for now.", True, True, tool_timezone_helper),
    ToolSpec("sla_calculator", "SLA Calculator", "Operations", "Calculate business-hour due time from priority.", "Line 1: P1/P2/P3/P4. Optional line 2: ISO start datetime.", True, True, tool_sla_calculator),
    ToolSpec("ticket_aging", "Ticket Aging View", "Operations", "Find old tickets and priority hints from pasted rows.", "Paste ticket rows with created date.", False, True, tool_ticket_aging),
    ToolSpec("priority_matrix", "Priority Matrix Builder", "Operations", "Suggest priority from impact and urgency text.", "Describe impact and urgency.", False, True, tool_priority_matrix),
    ToolSpec("change_window", "Change Window Checker", "Operations", "Check whether now is inside a configured maintenance window.", "No input needed; uses change window config.", True, True, tool_change_window),
    ToolSpec("certificate_inspector", "Certificate Inspector", "Network", "Inspect HTTPS certificate subject, issuer, expiry, SANs, and fingerprint.", "Enter hostname or HTTPS URL.", False, True, tool_certificate_inspector),
    ToolSpec("http_header", "HTTP Header Inspector", "Network", "Fetch status and response headers.", "URLs or hostnames, one per line.", False, True, tool_http_header),
    ToolSpec("redirect_chain", "Redirect Chain Checker", "Network", "Show redirect hops and final response.", "URLs or hostnames, one per line.", False, True, tool_redirect_chain),
    ToolSpec("dns_lookup", "DNS Record Lookup", "Network", "Resolve A/AAAA and use nslookup for MX/TXT/NS/CNAME when available.", "Hostnames, one per line.", False, True, tool_dns_lookup),
    ToolSpec("subnet_calc", "Subnet Calculator", "Network", "Calculate netmask, broadcast, host count, and usable range.", "CIDR ranges, one per line.", False, True, tool_subnet_calc),
    ToolSpec("port_normalizer", "Port List Normalizer", "Network", "Normalize messy port lists/ranges into sorted and compressed formats.", "Example: 443,80,1000-1005.", False, True, tool_port_normalizer),
    ToolSpec("firewall_rule_builder", "Firewall Rule Builder", "Network", "Create a standard firewall request from key=value input.", "source=, destination=, ports=, justification=.", True, True, tool_firewall_rule_builder),
    ToolSpec("powershell_builder", "PowerShell Command Builder", "Windows", "Generate common PowerShell checks from simple key=value input.", "Optional: path=, pattern=, service=, process=.", False, True, tool_powershell_builder),
    ToolSpec("event_query_builder", "Windows Event Query Builder", "Windows", "Build a Get-WinEvent query.", "Optional: log=Security, ids=4624,4625, hours=24.", False, True, tool_event_query_builder),
    ToolSpec("kql_builder", "KQL Query Builder", "Security", "Build a Sentinel/Defender-style KQL search from indicators.", "Paste indicators, alert text, or email.", True, True, tool_kql_builder),
    ToolSpec("splunk_builder", "Splunk Query Builder", "Security", "Build a Splunk search from indicators.", "Paste indicators, alert text, or email.", True, True, tool_splunk_builder),
    ToolSpec("email_header_parser", "Email Header Parser", "Mail", "Parse headers, hops, authentication hints, and extracted indicators.", "Paste raw email headers.", False, True, tool_email_header_parser),
    ToolSpec("phishing_triage", "Phishing Triage Helper", "Mail", "Generate a structured phishing triage checklist.", "Paste email body, headers, or URLs.", False, True, tool_phishing_triage),
    ToolSpec("evidence_bundle", "Evidence Bundle Creator", "SOC", "Create a timestamped evidence folder with notes and extracted IOCs.", "Paste notes, logs, headers, or IOCs.", True, False, tool_evidence_bundle),
]


class ToolWorker(QtCore.QThread):
    result = QtCore.Signal(str)

    def __init__(self, tool, text, config, changes, parent):
        super().__init__(parent)
        self.tool, self.text, self.config, self.changes = tool, text, config, changes
        self.process = None
        self.cancelled = False

    def run(self):
        try:
            executable = Path(sys.executable)
            if executable.name.lower() == 'pythonw.exe': executable = executable.with_name('python.exe')
            self.process = subprocess.Popen([str(executable), '-u', str(APP_DIR / 'rudez_tool_worker.py')],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if self.cancelled: self.process.terminate()
            out, err = self.process.communicate(json.dumps(dict(tool=self.tool.key, text=self.text, config=self.config, changes=self.changes)))
            self.result.emit('Cancelled.' if self.cancelled else out if self.process.returncode == 0 else err or out)
        except Exception as exc:
            self.result.emit(f'{type(exc).__name__}: {exc}')

    def cancel(self):
        self.cancelled = True
        if self.process and self.process.poll() is None: self.process.terminate()


class DailyToolsDialog(QtWidgets.QDialog):
    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Daily Tools")
        self.resize(1100, 760)
        self.config = load_config()
        self.state = load_tool_state()

        self.tabs = QtWidgets.QTabWidget()
        self.tool_search = QtWidgets.QLineEdit()
        self.tool_search.setPlaceholderText("Search tools by name, category, or description...")
        self.show_favorites = QtWidgets.QCheckBox("Favorites only")
        self.tool_list = QtWidgets.QListWidget()
        self.tool_list.setMinimumWidth(310)
        self.tool_list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self._refresh_tool_list()

        self.description = QtWidgets.QLabel()
        self.description.setWordWrap(True)
        self.input = QtWidgets.QPlainTextEdit()
        self.input.setPlaceholderText("Select a tool to see what input it expects.")
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Tool output appears here.")
        self.allow_changes = QtWidgets.QCheckBox("Allow file/app/clipboard changes")
        self.btn_run = QtWidgets.QPushButton("Run Tool")
        self.btn_cancel = QtWidgets.QPushButton('Cancel Tool')
        self.btn_cancel.clicked.connect(lambda: self.worker.cancel() if hasattr(self, 'worker') and self.worker.isRunning() else None)
        self.btn_favorite = QtWidgets.QPushButton("Toggle Favorite")
        self.btn_clip = QtWidgets.QPushButton("Use Clipboard")
        self.btn_copy = QtWidgets.QPushButton("Copy Output")
        self.btn_send_console = QtWidgets.QPushButton("Send To Console Input")
        self.btn_file = QtWidgets.QPushButton("Choose File")
        self.btn_folder = QtWidgets.QPushButton("Choose Folder")

        tool_buttons = QtWidgets.QHBoxLayout()
        tool_buttons.addWidget(self.allow_changes)
        tool_buttons.addStretch(1)
        tool_buttons.addWidget(self.btn_file)
        tool_buttons.addWidget(self.btn_folder)
        tool_buttons.addWidget(self.btn_clip)
        tool_buttons.addWidget(self.btn_copy)
        tool_buttons.addWidget(self.btn_send_console)
        tool_buttons.addWidget(self.btn_favorite)
        tool_buttons.addWidget(self.btn_run)
        tool_buttons.addWidget(self.btn_cancel)

        right = QtWidgets.QVBoxLayout()
        right.addWidget(self.description)
        right.addWidget(QtWidgets.QLabel("Input"))
        right.addWidget(self.input, 2)
        right.addLayout(tool_buttons)
        right.addWidget(QtWidgets.QLabel("Output"))
        right.addWidget(self.output, 3)

        run_page = QtWidgets.QWidget()
        run_layout = QtWidgets.QHBoxLayout(run_page)
        left = QtWidgets.QVBoxLayout()
        left.addWidget(self.tool_search)
        left.addWidget(self.show_favorites)
        left.addWidget(self.tool_list, 1)
        run_layout.addLayout(left, 1)
        run_layout.addLayout(right, 3)

        self.config_editor = QtWidgets.QPlainTextEdit()
        self.config_editor.setPlainText(json.dumps(self.config, indent=2, ensure_ascii=False))
        self.raw_config_changed = False
        self.config_editor.textChanged.connect(lambda: setattr(self, 'raw_config_changed', True))
        self.config_forms = self._build_config_forms()
        self.btn_save_config = QtWidgets.QPushButton("Save Configuration")
        self.btn_reset_config = QtWidgets.QPushButton("Reset Defaults")
        config_buttons = QtWidgets.QHBoxLayout()
        config_buttons.addStretch(1)
        config_buttons.addWidget(self.btn_reset_config)
        config_buttons.addWidget(self.btn_save_config)
        config_page = QtWidgets.QWidget()
        config_layout = QtWidgets.QVBoxLayout(config_page)
        config_layout.addWidget(QtWidgets.QLabel(f"Configuration file: {CONFIG_FILE}"))
        config_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        config_split.addWidget(self.config_forms)
        config_split.addWidget(self.config_editor)
        config_layout.addWidget(config_split, 1)
        config_layout.addLayout(config_buttons)

        self.history = QtWidgets.QPlainTextEdit()
        self.history.setReadOnly(True)
        self.btn_refresh_history = QtWidgets.QPushButton("Refresh History")
        history_page = QtWidgets.QWidget()
        history_layout = QtWidgets.QVBoxLayout(history_page)
        history_layout.addWidget(self.history, 1)
        history_layout.addWidget(self.btn_refresh_history)

        self.tabs.addTab(run_page, "Run Tools")
        self.tabs.addTab(config_page, "Configuration")
        self.tabs.addTab(history_page, "History")

        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(close)

        self.tool_list.currentItemChanged.connect(self._select_tool)
        self.tool_search.textChanged.connect(self._refresh_tool_list)
        self.show_favorites.toggled.connect(self._refresh_tool_list)
        self.btn_run.clicked.connect(self._run_tool)
        self.btn_favorite.clicked.connect(self._toggle_favorite)
        self.btn_clip.clicked.connect(lambda: self.input.setPlainText(clipboard_text()))
        self.btn_copy.clicked.connect(lambda: set_clipboard_text(self.output.toPlainText()))
        self.btn_send_console.clicked.connect(self._send_to_parent_console)
        self.btn_file.clicked.connect(self._choose_file)
        self.btn_folder.clicked.connect(self._choose_folder)
        self.btn_save_config.clicked.connect(self._save_config)
        self.btn_reset_config.clicked.connect(self._reset_config)
        self.btn_refresh_history.clicked.connect(self._refresh_history)
        if self.tool_list.count():
            self.tool_list.setCurrentRow(0)
        self._refresh_history()

    def _build_config_forms(self) -> QtWidgets.QTabWidget:
        tabs = QtWidgets.QTabWidget()
        self.cfg_startup_urls = QtWidgets.QPlainTextEdit("\n".join(self.config.get("startup", {}).get("urls", [])))
        self.cfg_startup_apps = QtWidgets.QPlainTextEdit("\n".join(self.config.get("startup", {}).get("apps", [])))
        self.cfg_startup_folders = QtWidgets.QPlainTextEdit("\n".join(self.config.get("startup", {}).get("folders", [])))
        startup = QtWidgets.QWidget()
        startup_layout = QtWidgets.QFormLayout(startup)
        startup_layout.addRow("Startup URLs", self.cfg_startup_urls)
        startup_layout.addRow("Startup apps", self.cfg_startup_apps)
        startup_layout.addRow("Startup folders", self.cfg_startup_folders)
        tabs.addTab(startup, "Startup")

        self.cfg_timezones = QtWidgets.QPlainTextEdit("\n".join(self.config.get("timezone_helper", {}).get("timezones", [])))
        self.cfg_sla_start = QtWidgets.QLineEdit(self.config.get("sla", {}).get("business_start", "09:00"))
        self.cfg_sla_end = QtWidgets.QLineEdit(self.config.get("sla", {}).get("business_end", "17:00"))
        self.cfg_sla_priorities = QtWidgets.QPlainTextEdit(json.dumps(self.config.get("sla", {}).get("priority_hours", {}), indent=2))
        ops = QtWidgets.QWidget()
        ops_layout = QtWidgets.QFormLayout(ops)
        ops_layout.addRow("Time zones", self.cfg_timezones)
        ops_layout.addRow("Business start", self.cfg_sla_start)
        ops_layout.addRow("Business end", self.cfg_sla_end)
        ops_layout.addRow("Priority hours JSON", self.cfg_sla_priorities)
        tabs.addTab(ops, "Time/SLA")

        self.cfg_reputation = QtWidgets.QPlainTextEdit(json.dumps(self.config.get("reputation", {}), indent=2))
        self.cfg_query = QtWidgets.QPlainTextEdit(json.dumps(self.config.get("query_builders", {}), indent=2))
        self.cfg_redaction = QtWidgets.QPlainTextEdit("\n".join(self.config.get("redaction", {}).get("extra_patterns", [])))
        security = QtWidgets.QWidget()
        security_layout = QtWidgets.QFormLayout(security)
        security_layout.addRow("Reputation URL templates JSON", self.cfg_reputation)
        security_layout.addRow("Query defaults JSON", self.cfg_query)
        security_layout.addRow("Extra redaction regexes", self.cfg_redaction)
        tabs.addTab(security, "Security")

        self.cfg_required_folders = QtWidgets.QPlainTextEdit("\n".join(self.config.get("dependency_doctor", {}).get("required_folders", [])))
        self.cfg_required_exec = QtWidgets.QPlainTextEdit("\n".join(self.config.get("dependency_doctor", {}).get("required_executables", [])))
        self.cfg_network_ports = QtWidgets.QLineEdit(",".join(str(p) for p in self.config.get("network_checks", {}).get("default_ports", [])))
        system = QtWidgets.QWidget()
        system_layout = QtWidgets.QFormLayout(system)
        system_layout.addRow("Required folders", self.cfg_required_folders)
        system_layout.addRow("Required executables", self.cfg_required_exec)
        system_layout.addRow("Default network ports", self.cfg_network_ports)
        tabs.addTab(system, "System")
        return tabs

    def _sync_config_forms(self) -> Dict[str, Any]:
        data = json.loads(self.config_editor.toPlainText())
        data = deep_merge(DEFAULT_CONFIG, data)
        data["startup"]["urls"] = lines(self.cfg_startup_urls.toPlainText())
        data["startup"]["apps"] = lines(self.cfg_startup_apps.toPlainText())
        data["startup"]["folders"] = lines(self.cfg_startup_folders.toPlainText())
        data["timezone_helper"]["timezones"] = lines(self.cfg_timezones.toPlainText())
        data["sla"]["business_start"] = self.cfg_sla_start.text().strip() or "09:00"
        data["sla"]["business_end"] = self.cfg_sla_end.text().strip() or "17:00"
        data["sla"]["priority_hours"] = json.loads(self.cfg_sla_priorities.toPlainText())
        data["reputation"] = json.loads(self.cfg_reputation.toPlainText())
        data["query_builders"] = json.loads(self.cfg_query.toPlainText())
        data["redaction"]["extra_patterns"] = lines(self.cfg_redaction.toPlainText())
        data["dependency_doctor"]["required_folders"] = lines(self.cfg_required_folders.toPlainText())
        data["dependency_doctor"]["required_executables"] = lines(self.cfg_required_exec.toPlainText())
        data["network_checks"]["default_ports"] = [int(p.strip()) for p in self.cfg_network_ports.text().split(",") if p.strip()]
        return data

    def _refresh_tool_list(self) -> None:
        current_key = self.tool_list.currentItem().data(QtCore.Qt.ItemDataRole.UserRole) if self.tool_list.currentItem() else None
        term = getattr(self, "tool_search", QtWidgets.QLineEdit()).text().strip().lower()
        favs = set(self.state.get("favorites", []))
        favorites_only = getattr(self, "show_favorites", QtWidgets.QCheckBox()).isChecked()
        self.tool_list.clear()
        ordered = sorted(TOOLS, key=lambda tool: (tool.key not in favs, tool.category, tool.name))
        for tool in ordered:
            hay = f"{tool.name} {tool.category} {tool.description} {tool.input_hint}".lower()
            if term and term not in hay:
                continue
            if favorites_only and tool.key not in favs:
                continue
            star = "* " if tool.key in favs else ""
            item = QtWidgets.QListWidgetItem(f"{star}{tool.category} - {tool.name}")
            item.setData(QtCore.Qt.ItemDataRole.UserRole, tool.key)
            self.tool_list.addItem(item)
            if tool.key == current_key:
                self.tool_list.setCurrentItem(item)
        if self.tool_list.count() and not self.tool_list.currentItem():
            self.tool_list.setCurrentRow(0)

    def _current_tool(self) -> ToolSpec | None:
        item = self.tool_list.currentItem()
        if not item:
            return None
        key = item.data(QtCore.Qt.ItemDataRole.UserRole)
        return next((tool for tool in TOOLS if tool.key == key), None)

    def _select_tool(self) -> None:
        tool = self._current_tool()
        if not tool:
            return
        config_note = " Uses Configuration tab." if tool.needs_config else ""
        change_note = " Requires 'Allow file/app/clipboard changes' to perform changes." if not tool.safe_by_default else ""
        self.description.setText(f"{tool.name}: {tool.description}\nInput: {tool.input_hint}{config_note}{change_note}")
        self.input.setPlaceholderText(tool.input_hint)
        self.allow_changes.setChecked(tool.safe_by_default)

    def _run_tool(self) -> None:
        tool = self._current_tool()
        if not tool:
            return
        if tool.key in {'network_checks', 'certificate_inspector', 'http_header', 'redirect_chain', 'dns_lookup', 'doc_extract', 'folder_diff', 'dependency_doctor'}:
            self.worker = ToolWorker(tool, self.input.toPlainText(), load_config(), self.allow_changes.isChecked(), self)
            hub = getattr(self.parent(), 'jobs', None)
            if hub:
                key = hub.start(tool.name, 'Daily Tool', stop=self.worker.cancel, restart=self._run_tool)
                self.worker.result.connect(lambda result, k=key, w=self.worker: hub.finish(k, -1 if w.cancelled else w.process.returncode if w.process else 1, result))
            self.worker.result.connect(lambda result, name=tool.name, key=tool.key: append_tool_history(dict(
                timestamp=_dt.datetime.now().isoformat(), tool=key, name=name, output_chars=len(result), status='finished')))
            self.btn_run.setEnabled(False)
            self.worker.result.connect(self.output.setPlainText)
            self.worker.finished.connect(lambda: self.btn_run.setEnabled(True))
            self.worker.start()
            return
        try:
            self.config = load_config()
            started = time.time()
            hub = getattr(self.parent(), 'jobs', None)
            key = hub.start(tool.name, 'Daily Tool') if hub else None
            result = tool.handler(self.input.toPlainText(), self.config, self.allow_changes.isChecked())
            self.output.setPlainText(result)
            if hub: hub.finish(key, 0, result)
            append_tool_history({
                "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
                "tool": tool.key,
                "name": tool.name,
                "duration_seconds": round(time.time() - started, 3),
                "input_chars": len(self.input.toPlainText()),
                "output_chars": len(result),
                "allow_changes": self.allow_changes.isChecked(),
                "status": "ok",
            })
            self._refresh_history()
        except Exception as exc:
            self.output.setPlainText(f"{tool.name} failed:\n{type(exc).__name__}: {exc}")
            if 'hub' in locals() and hub and key: hub.finish(key, 1, str(exc))
            append_tool_history({
                "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
                "tool": tool.key,
                "name": tool.name,
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            })

    def _toggle_favorite(self) -> None:
        tool = self._current_tool()
        if not tool:
            return
        favs = set(self.state.get("favorites", []))
        if tool.key in favs:
            favs.remove(tool.key)
        else:
            favs.add(tool.key)
        self.state["favorites"] = sorted(favs)
        save_tool_state(self.state)
        self._refresh_tool_list()

    def _send_to_parent_console(self) -> None:
        parent = self.parent()
        if parent and hasattr(parent, "console_input"):
            parent.console_input.setText(self.output.toPlainText())

    def _refresh_history(self) -> None:
        if not DAILY_TOOLS_HISTORY_FILE.exists():
            self.history.setPlainText("No Daily Tools history yet.")
            return
        lines_out = []
        for raw in DAILY_TOOLS_HISTORY_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]:
            try:
                entry = json.loads(raw)
                lines_out.append(
                    f"{entry.get('timestamp')} {entry.get('name')} status={entry.get('status')} "
                    f"duration={entry.get('duration_seconds', '')}s changes={entry.get('allow_changes', '')}"
                )
            except Exception:
                continue
        self.history.setPlainText("\n".join(lines_out))

    def _choose_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose file")
        if path:
            self.input.setPlainText(path)

    def reject(self):
        if hasattr(self, 'worker') and self.worker.isRunning():
            self.output.appendPlainText('Wait for the current operation to finish before closing.')
            return
        super().reject()

    def _choose_folder(self) -> None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose folder")
        if path:
            self.input.setPlainText(path)

    def _save_config(self) -> None:
        try:
            self.config = deep_merge(DEFAULT_CONFIG, json.loads(self.config_editor.toPlainText())) if self.raw_config_changed else self._sync_config_forms()
            parse_hhmm(self.config['sla']['business_start'])
            parse_hhmm(self.config['sla']['business_end'])
            if self.config['sla']['business_start'] >= self.config['sla']['business_end']:
                raise ValueError('Business end must follow business start')
            old_forms = self.config_forms
            splitter = old_forms.parentWidget()
            self.config_forms = self._build_config_forms()
            splitter.replaceWidget(0, self.config_forms)
            old_forms.deleteLater()
            save_config(self.config)
            self.config_editor.setPlainText(json.dumps(self.config, indent=2, ensure_ascii=False))
            self.raw_config_changed = False
            QtWidgets.QMessageBox.information(self, "Configuration", "Daily tools configuration saved.")
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, "Configuration", f"Invalid JSON:\n{exc}")

    def _reset_config(self) -> None:
        if QtWidgets.QMessageBox.question(self, "Reset", "Reset daily tools configuration to defaults?") != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.config = json.loads(json.dumps(DEFAULT_CONFIG))
        save_config(self.config)
        self.config_editor.setPlainText(json.dumps(self.config, indent=2, ensure_ascii=False))
