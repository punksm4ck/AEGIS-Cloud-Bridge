#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════════════╗
║  AEGIS CLOUD-BRIDGE  ·  v3.0.0-PHALANX                                     ║
║  Enterprise Microservice Intercept Orchestrator                              ║
║  PUNKS © tsann / punksm4ck                                                  ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  Architecture:                                                               ║
║    · GUI orchestrates mirrord + systemd user services                        ║
║    · aegis_proxy_stub.py is the ExecStart target (NOT sleep infinity)        ║
║    · Stub emits JSON telemetry over Unix domain socket (IPC)                 ║
║    · IPCServer thread in GUI reads socket → routes to Live Inspector tab     ║
║    · All subprocess calls use list-form (no shell injection)                 ║
║    · All file writes are atomic (write-to-tmp → os.replace)                  ║
║    · All active intercepts tracked in self._active_intercepts dict           ║
╚══════════════════════════════════════════════════════════════════════════════╝
"""

import sys
import os
import re
import json
import socket
import shutil
import signal
import tempfile
import threading
import subprocess
import traceback
from pathlib import Path
from datetime import datetime
from typing import Optional

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QComboBox, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QHeaderView, QLineEdit, QAbstractItemView,
    QSplitter, QFrame, QStatusBar, QSizePolicy, QToolButton, QMenu,
    QMessageBox, QCheckBox, QSpinBox, QGroupBox
)
from PyQt6.QtCore import (
    Qt, QThread, pyqtSignal, QObject, QTimer, QSize
)
from PyQt6.QtGui import QFont, QColor, QTextCharFormat, QTextCursor, QAction

# ─── Constants ────────────────────────────────────────────────────────────────
VERSION       = "3.0.0-PHALANX"
APP_NAME      = "AEGIS Cloud-Bridge"
IPC_SOCK_PATH = Path(tempfile.gettempdir()) / "aegis_ipc.sock"
HOME          = Path.home()
MIRRORD_BIN   = HOME / ".local" / "bin" / "mirrord"
STUB_PATH     = Path(__file__).resolve().parent / "aegis_proxy_stub.py"
KUBECONFIG    = HOME / ".kube" / "config"
MIRRORD_CONF  = HOME / ".config" / "mirrord"
SYSTEMD_USER  = HOME / ".config" / "systemd" / "user"

# Deployment name validation — alphanumeric + hyphens only
DEPLOY_RE     = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9\-]{0,62}$')

# Palette
C_BG          = "#0d1117"
C_PANEL       = "#161b22"
C_BORDER      = "#30363d"
C_MUTED       = "#8b949e"
C_FG          = "#c9d1d9"
C_GREEN       = "#56d364"
C_BLUE        = "#58a6ff"
C_RED         = "#da3633"
C_ORANGE      = "#e3b341"
C_SUCCESS_BG  = "#238636"
C_SUCCESS_HOV = "#2ea043"

STYLESHEET = f"""
QMainWindow, QDialog {{
    background-color: {C_BG};
    color: {C_FG};
}}
QWidget {{
    background-color: {C_BG};
    color: {C_FG};
}}
QPushButton {{
    background-color: {C_PANEL};
    color: {C_FG};
    padding: 9px 18px;
    border-radius: 6px;
    font-weight: bold;
    border: 1px solid {C_BORDER};
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: {C_BORDER};
    border-color: {C_MUTED};
}}
QPushButton:disabled {{
    color: {C_MUTED};
    background-color: {C_PANEL};
    border-color: {C_BORDER};
}}
QPushButton#btn_primary {{
    background-color: {C_SUCCESS_BG};
    border: 1px solid {C_SUCCESS_HOV};
    color: #ffffff;
}}
QPushButton#btn_primary:hover {{
    background-color: {C_SUCCESS_HOV};
}}
QPushButton#btn_danger {{
    background-color: {C_RED};
    border: 1px solid #b62324;
    color: #ffffff;
    font-size: 14px;
    padding: 14px 24px;
}}
QPushButton#btn_danger:hover {{
    background-color: #f85149;
}}
QPushButton#btn_stop {{
    background-color: {C_PANEL};
    border: 1px solid {C_BORDER};
    color: {C_FG};
    font-size: 14px;
    padding: 14px 24px;
}}
QPushButton#btn_stop:hover {{
    background-color: {C_BORDER};
}}
QTableWidget {{
    background-color: {C_PANEL};
    color: {C_FG};
    border: 1px solid {C_BORDER};
    gridline-color: {C_BORDER};
    selection-background-color: #1f6feb;
    selection-color: #ffffff;
    outline: none;
}}
QTableWidget::item:selected {{
    background-color: #1f6feb;
}}
QHeaderView::section {{
    background-color: #21262d;
    color: {C_MUTED};
    padding: 6px 10px;
    border: 1px solid {C_BORDER};
    font-weight: bold;
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}}
QTextEdit, QLineEdit, QSpinBox {{
    background-color: #010409;
    color: {C_GREEN};
    font-family: 'JetBrains Mono', 'Fira Code', 'Courier New', monospace;
    border: 1px solid {C_BORDER};
    padding: 8px;
    border-radius: 4px;
    font-size: 12px;
}}
QLineEdit, QSpinBox {{
    color: {C_FG};
}}
QLabel {{
    color: {C_FG};
    font-size: 13px;
}}
QLabel#label_section {{
    color: {C_MUTED};
    font-size: 11px;
    font-weight: bold;
    text-transform: uppercase;
    letter-spacing: 1px;
}}
QComboBox {{
    background-color: {C_PANEL};
    color: {C_FG};
    border: 1px solid {C_BORDER};
    padding: 7px 10px;
    border-radius: 4px;
    min-width: 120px;
}}
QComboBox::drop-down {{
    border: none;
    padding-right: 8px;
}}
QComboBox QAbstractItemView {{
    background-color: {C_PANEL};
    color: {C_FG};
    border: 1px solid {C_BORDER};
    selection-background-color: #1f6feb;
}}
QTabWidget::pane {{
    border: 1px solid {C_BORDER};
    border-top: none;
}}
QTabBar::tab {{
    background: {C_PANEL};
    color: {C_MUTED};
    padding: 10px 22px;
    border: 1px solid {C_BORDER};
    border-bottom: none;
    margin-right: 2px;
    font-size: 12px;
    font-weight: bold;
}}
QTabBar::tab:selected {{
    background: {C_BG};
    color: {C_FG};
    border-bottom-color: {C_BG};
}}
QTabBar::tab:hover:!selected {{
    background: #21262d;
    color: {C_FG};
}}
QGroupBox {{
    border: 1px solid {C_BORDER};
    border-radius: 6px;
    margin-top: 12px;
    padding-top: 12px;
    font-weight: bold;
    color: {C_MUTED};
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}}
QCheckBox {{
    color: {C_FG};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {C_BORDER};
    border-radius: 3px;
    background-color: {C_PANEL};
}}
QCheckBox::indicator:checked {{
    background-color: {C_SUCCESS_BG};
    border-color: {C_SUCCESS_HOV};
}}
QSplitter::handle {{
    background-color: {C_BORDER};
    width: 1px;
}}
QStatusBar {{
    background-color: {C_PANEL};
    color: {C_MUTED};
    border-top: 1px solid {C_BORDER};
    padding: 4px 10px;
    font-size: 11px;
}}
QScrollBar:vertical {{
    background: {C_PANEL};
    width: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical {{
    background: {C_BORDER};
    border-radius: 4px;
    min-height: 20px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{
    background: {C_PANEL};
    height: 8px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal {{
    background: {C_BORDER};
    border-radius: 4px;
    min-width: 20px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
"""


# ─── Input Validation ─────────────────────────────────────────────────────────
def validate_deployment_name(name: str) -> Optional[str]:
    """Returns sanitized name or None if invalid."""
    name = name.strip()
    if not name or not DEPLOY_RE.match(name):
        return None
    return name

def validate_port(port_str: str) -> Optional[int]:
    """Returns valid port int or None."""
    try:
        p = int(port_str.strip())
        return p if 1024 <= p <= 65535 else None
    except (ValueError, AttributeError):
        return None

def validate_upstream(url: str) -> Optional[str]:
    """Returns stripped URL or None."""
    url = url.strip()
    if not url:
        return None
    if not url.startswith(("http://", "https://")):
        return None
    return url


# ─── Atomic Write Helper ──────────────────────────────────────────────────────
def atomic_write_text(path: Path, content: str):
    """Write content atomically: tmp file → os.replace (POSIX-atomic)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".aegis_tmp_")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

def atomic_write_json(path: Path, data: dict):
    atomic_write_text(path, json.dumps(data, indent=4))


# ─── Workers ──────────────────────────────────────────────────────────────────
class KubeWorker(QThread):
    """Runs a kubectl command, emits each output line."""
    output_signal = pyqtSignal(str)
    done_signal   = pyqtSignal(int)  # exit code

    def __init__(self, cmd: list):
        super().__init__()
        self._cmd = cmd
        self._proc = None

    def run(self):
        try:
            self._proc = subprocess.Popen(
                self._cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env={**os.environ, "KUBECONFIG": str(KUBECONFIG)}
            )
            for line in self._proc.stdout:
                stripped = line.rstrip()
                if stripped:
                    self.output_signal.emit(stripped)
            self._proc.wait()
            self.done_signal.emit(self._proc.returncode)
        except FileNotFoundError:
            self.output_signal.emit("[ERROR] kubectl not found in PATH.")
            self.done_signal.emit(1)
        except Exception as e:
            self.output_signal.emit(f"[ERROR] {e}")
            self.done_signal.emit(1)

    def abort(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()


class ServiceWorker(QThread):
    """Runs systemctl commands asynchronously."""
    log_signal  = pyqtSignal(str)
    done_signal = pyqtSignal(bool, str)  # success, message

    def __init__(self, ops: list):
        """ops: list of (action, service_name) tuples"""
        super().__init__()
        self._ops = ops

    def run(self):
        for action, svc in self._ops:
            cmd = ["systemctl", "--user", action, svc]
            try:
                res = subprocess.run(
                    cmd,
                    capture_output=True, text=True, timeout=15
                )
                if res.returncode != 0 and res.stderr:
                    self.log_signal.emit(f"[WARN] systemctl {action} {svc}: {res.stderr.strip()}")
            except subprocess.TimeoutExpired:
                self.log_signal.emit(f"[ERROR] Timeout on systemctl {action} {svc}")
            except FileNotFoundError:
                self.log_signal.emit("[ERROR] systemctl not found — systemd required.")
                self.done_signal.emit(False, "systemd not available")
                return
        self.done_signal.emit(True, "OK")


# ─── IPC Server (Unix Domain Socket) ─────────────────────────────────────────
class IPCServer(QObject):
    """
    Listens on a Unix domain socket for JSON telemetry from aegis_proxy_stub
    instances. Emits structured signals into the Qt event loop.
    Thread: dedicated daemon thread, signals cross back to main via Qt queued connection.
    """
    packet_received = pyqtSignal(dict)

    def __init__(self, sock_path: Path, parent=None):
        super().__init__(parent)
        self.sock_path    = sock_path
        self._stop_evt    = threading.Event()
        self._server_sock = None
        self._thread      = threading.Thread(target=self._serve, daemon=True, name="AegisIPC")
        self._thread.start()

    def _serve(self):
        # Clean up stale socket
        try:
            self.sock_path.unlink()
        except FileNotFoundError:
            pass

        try:
            self._server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._server_sock.bind(str(self.sock_path))
            self._server_sock.listen(16)
            self._server_sock.settimeout(1.0)
        except OSError as e:
            # Can't bind IPC socket — non-fatal, GUI just won't get live telemetry
            return

        while not self._stop_evt.is_set():
            try:
                conn, _ = self._server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_conn, args=(conn,),
                             daemon=True).start()

    def _handle_conn(self, conn: socket.socket):
        buf = b""
        try:
            conn.settimeout(5.0)
            while True:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
        except (socket.timeout, OSError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

        # Parse newline-delimited JSON packets
        for line in buf.split(b"\n"):
            line = line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line.decode("utf-8"))
                self.packet_received.emit(payload)
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass

    def stop(self):
        self._stop_evt.set()
        if self._server_sock:
            try:
                self._server_sock.close()
            except OSError:
                pass
        try:
            self.sock_path.unlink()
        except FileNotFoundError:
            pass


# ─── Intercept State ──────────────────────────────────────────────────────────
class InterceptRecord:
    """Tracks a single active intercept session."""
    def __init__(self, deployment: str, port: int, upstream: Optional[str], service_name: str):
        self.deployment   = deployment
        self.port         = port
        self.upstream     = upstream
        self.service_name = service_name
        self.started_at   = datetime.now()
        self.packet_count = 0

    def age_str(self) -> str:
        delta = datetime.now() - self.started_at
        s = int(delta.total_seconds())
        if s < 60:    return f"{s}s"
        if s < 3600:  return f"{s//60}m {s%60}s"
        return f"{s//3600}h {(s%3600)//60}m"


# ─── Console Widget ───────────────────────────────────────────────────────────
class AegisConsole(QTextEdit):
    """Styled monospace console with colored log levels."""

    COLORS = {
        "system":  C_BLUE,
        "success": C_GREEN,
        "error":   C_RED,
        "warn":    C_ORANGE,
        "info":    C_FG,
        "muted":   C_MUTED,
        "inspect": "#e6edf3",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.document().setMaximumBlockCount(5000)  # Rolling buffer

    def _append_colored(self, text: str, color: str):
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.document().isEmpty():
            cursor.insertText("\n")
        cursor.insertText(text, fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def log(self, msg: str, level: str = "info"):
        ts    = datetime.now().strftime("%H:%M:%S")
        color = self.COLORS.get(level, C_FG)
        self._append_colored(f"[{ts}] {msg}", color)

    def clear_console(self):
        self.clear()


# ─── Active Intercepts Table ──────────────────────────────────────────────────
class InterceptTable(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(0, 5, parent)
        self.setHorizontalHeaderLabels(
            ["Deployment", "Port", "Upstream", "Age", "Packets"]
        )
        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.verticalHeader().setVisible(False)

    def refresh(self, records: dict):
        self.setRowCount(0)
        for deployment, rec in records.items():
            row = self.rowCount()
            self.insertRow(row)
            items = [
                deployment,
                str(rec.port),
                rec.upstream or "Inspect Mode",
                rec.age_str(),
                str(rec.packet_count),
            ]
            for col, text in enumerate(items):
                item = QTableWidgetItem(text)
                item.setForeground(QColor(C_GREEN if col == 0 else C_FG))
                self.setItem(row, col, item)


# ─── Main Window ──────────────────────────────────────────────────────────────
class AegisCloudBridge(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{VERSION} | Enterprise Microservice Orchestrator")
        self.setGeometry(80, 80, 1500, 960)
        self.setStyleSheet(STYLESHEET)

        # State
        self._active_intercepts: dict[str, InterceptRecord] = {}
        self._workers = []   # keep references to prevent GC
        self._scan_worker: Optional[KubeWorker] = None

        # IPC server (receives JSON from aegis_proxy_stub instances)
        self._ipc = IPCServer(IPC_SOCK_PATH)
        self._ipc.packet_received.connect(self._on_ipc_packet)

        # Timer to refresh intercept table age/packets
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_intercept_table)
        self._refresh_timer.start(2000)

        self._build_ui()
        self._status("AEGIS v{} initialized. IPC socket: {}".format(VERSION, IPC_SOCK_PATH))

    # ── UI Construction ───────────────────────────────────────────────────────
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header bar
        header = self._build_header()
        root.addWidget(header)

        # Main tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        self._build_topology_tab()
        self._build_intercept_tab()
        self._build_inspector_tab()
        self._build_active_tab()
        self._build_telemetry_tab()

        # Status bar
        self.setStatusBar(QStatusBar())

    def _build_header(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(52)
        bar.setStyleSheet(f"background-color: {C_PANEL}; border-bottom: 1px solid {C_BORDER};")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 0, 16, 0)

        title = QLabel(f"⬡ {APP_NAME}")
        title.setStyleSheet(f"color: {C_BLUE}; font-size: 16px; font-weight: bold; letter-spacing: 1px;")
        layout.addWidget(title)

        ver_label = QLabel(f"v{VERSION}")
        ver_label.setStyleSheet(f"color: {C_MUTED}; font-size: 11px; margin-left: 8px;")
        layout.addWidget(ver_label)

        layout.addStretch()

        self._ipc_indicator = QLabel("● IPC ONLINE")
        self._ipc_indicator.setStyleSheet(f"color: {C_GREEN}; font-size: 11px; font-weight: bold;")
        layout.addWidget(self._ipc_indicator)

        return bar

    def _build_topology_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Controls row
        ctrl = QHBoxLayout()
        ctrl.setSpacing(10)

        ns_label = QLabel("Namespace:")
        ns_label.setObjectName("label_section")
        ctrl.addWidget(ns_label)

        self.ns_combo = QComboBox()
        self.ns_combo.addItems(["default", "kube-system", "dev", "staging", "prod"])
        self.ns_combo.setEditable(True)
        ctrl.addWidget(self.ns_combo)

        self.scan_btn = QPushButton("Synchronize Cluster Topology")
        self.scan_btn.setObjectName("btn_primary")
        self.scan_btn.clicked.connect(self._scan_cluster)
        ctrl.addWidget(self.scan_btn)

        self.abort_scan_btn = QPushButton("Abort")
        self.abort_scan_btn.setEnabled(False)
        self.abort_scan_btn.clicked.connect(self._abort_scan)
        ctrl.addWidget(self.abort_scan_btn)

        ctrl.addStretch()
        layout.addLayout(ctrl)

        # Pod table
        self.pod_table = QTableWidget(0, 5)
        self.pod_table.setHorizontalHeaderLabels(
            ["Pod Name", "Status", "Ready", "Internal IP", "Node"]
        )
        hdr = self.pod_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.pod_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pod_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.pod_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pod_table.verticalHeader().setVisible(False)
        layout.addWidget(self.pod_table)

        self.tabs.addTab(tab, "Topology Discovery")

    def _build_intercept_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        # ── Proxy Configuration ───────────────────────────────────────────
        proxy_group = QGroupBox("Proxy Stub Configuration")
        proxy_form  = QVBoxLayout(proxy_group)
        proxy_form.setSpacing(10)

        # Port row
        port_row = QHBoxLayout()
        port_lbl = QLabel("Intercept Port:")
        port_lbl.setObjectName("label_section")
        port_row.addWidget(port_lbl)
        self.port_input = QLineEdit("9999")
        self.port_input.setMaximumWidth(100)
        self.port_input.setPlaceholderText("1024–65535")
        port_row.addWidget(self.port_input)
        port_row.addSpacing(24)

        # Upstream row
        ups_lbl = QLabel("Upstream URL (optional):")
        ups_lbl.setObjectName("label_section")
        port_row.addWidget(ups_lbl)
        self.upstream_input = QLineEdit()
        self.upstream_input.setPlaceholderText("http://localhost:8080  — leave blank for Inspect Mode")
        port_row.addWidget(self.upstream_input)
        proxy_form.addLayout(port_row)

        # Remote port row
        rport_row = QHBoxLayout()
        rport_lbl = QLabel("Remote Pod Port:")
        rport_lbl.setObjectName("label_section")
        rport_row.addWidget(rport_lbl)
        self.remote_port_input = QLineEdit("80")
        self.remote_port_input.setMaximumWidth(80)
        rport_row.addWidget(self.remote_port_input)
        rport_row.addStretch()
        proxy_form.addLayout(rport_row)

        layout.addWidget(proxy_group)

        # ── Action Buttons ────────────────────────────────────────────────
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)

        self.engage_btn = QPushButton("⚡  ENGAGE INTERCEPT")
        self.engage_btn.setObjectName("btn_danger")
        self.engage_btn.clicked.connect(self._engage_interception)
        btn_layout.addWidget(self.engage_btn)

        self.stop_btn = QPushButton("⏹  TERMINATE INTERCEPTS")
        self.stop_btn.setObjectName("btn_stop")
        self.stop_btn.clicked.connect(self._stop_interception)
        btn_layout.addWidget(self.stop_btn)

        layout.addLayout(btn_layout)

        # ── Info label ────────────────────────────────────────────────────
        info = QLabel(
            "Select one or more pods from Topology Discovery, then click ENGAGE INTERCEPT.\n"
            "AEGIS will generate a mirrord config and launch the embedded proxy stub via systemd.\n"
            "All intercepted traffic streams live to the Payload Inspector tab."
        )
        info.setStyleSheet(f"color: {C_MUTED}; font-size: 12px;")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch()

        self.tabs.addTab(tab, "Traffic Interception")

    def _build_inspector_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Inspector toolbar
        toolbar = QWidget()
        toolbar.setFixedHeight(40)
        toolbar.setStyleSheet(f"background-color: {C_PANEL}; border-bottom: 1px solid {C_BORDER};")
        tbar_layout = QHBoxLayout(toolbar)
        tbar_layout.setContentsMargins(12, 0, 12, 0)
        tbar_layout.setSpacing(10)

        tbar_layout.addWidget(QLabel("LIVE PAYLOAD INSPECTOR"))

        self.inspector_count = QLabel("0 packets")
        self.inspector_count.setStyleSheet(f"color: {C_MUTED}; font-size: 11px;")
        tbar_layout.addWidget(self.inspector_count)

        tbar_layout.addStretch()

        clear_btn = QPushButton("Clear")
        clear_btn.setMaximumWidth(80)
        clear_btn.clicked.connect(lambda: (self.inspector_console.clear(), self._reset_inspector_count()))
        tbar_layout.addWidget(clear_btn)

        layout.addWidget(toolbar)

        # Inspector console — blue tinted for visual distinction
        self.inspector_console = AegisConsole()
        self.inspector_console.setStyleSheet(
            f"QTextEdit {{ background-color: #010d1a; color: {C_BLUE}; "
            f"font-family: 'JetBrains Mono','Fira Code','Courier New',monospace; "
            f"border: none; padding: 12px; font-size: 11px; }}"
        )
        layout.addWidget(self.inspector_console)

        self._inspector_packet_count = 0
        self.tabs.addTab(tab, "Payload Inspector")

    def _build_active_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        lbl = QLabel("Active intercept sessions managed by AEGIS systemd services.")
        lbl.setStyleSheet(f"color: {C_MUTED}; font-size: 12px;")
        layout.addWidget(lbl)

        self.intercept_table = InterceptTable()
        layout.addWidget(self.intercept_table)

        btn_row = QHBoxLayout()
        kill_all_btn = QPushButton("Terminate All Active Intercepts")
        kill_all_btn.setObjectName("btn_stop")
        kill_all_btn.clicked.connect(self._terminate_all)
        btn_row.addWidget(kill_all_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.tabs.addTab(tab, "Active Intercepts")

    def _build_telemetry_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)

        # Telemetry toolbar
        toolbar = QWidget()
        toolbar.setFixedHeight(40)
        toolbar.setStyleSheet(f"background-color: {C_PANEL}; border-bottom: 1px solid {C_BORDER};")
        tbar_layout = QHBoxLayout(toolbar)
        tbar_layout.setContentsMargins(12, 0, 12, 0)

        tbar_layout.addWidget(QLabel("SYSTEM TELEMETRY"))
        tbar_layout.addStretch()
        clear_btn = QPushButton("Clear")
        clear_btn.setMaximumWidth(80)
        clear_btn.clicked.connect(self.telemetry_console.clear_console if hasattr(self, 'telemetry_console') else lambda: None)
        tbar_layout.addWidget(clear_btn)

        layout.addWidget(toolbar)

        self.telemetry_console = AegisConsole()
        layout.addWidget(self.telemetry_console)

        # Reconnect clear button now that console exists
        clear_btn.clicked.disconnect()
        clear_btn.clicked.connect(self.telemetry_console.clear_console)

        self.tabs.addTab(tab, "System Telemetry")

    # ── Logging helpers ───────────────────────────────────────────────────────
    def _tlog(self, msg: str, level: str = "info"):
        self.telemetry_console.log(msg, level)

    def _status(self, msg: str):
        self.statusBar().showMessage(msg)

    def _reset_inspector_count(self):
        self._inspector_packet_count = 0
        self.inspector_count.setText("0 packets")

    # ── Cluster Scan ──────────────────────────────────────────────────────────
    def _scan_cluster(self):
        self.pod_table.setRowCount(0)
        ns = self.ns_combo.currentText().strip()

        if not ns or not re.match(r'^[a-z0-9][a-z0-9\-]*$', ns):
            self._tlog("[ERROR] Invalid namespace name.", "error")
            return

        self._tlog(f"[SCAN] Enumerating pods in namespace: {ns}", "system")
        self.scan_btn.setEnabled(False)
        self.abort_scan_btn.setEnabled(True)

        self._scan_worker = KubeWorker(
            ["kubectl", "get", "pods", "-n", ns, "--no-headers", "-o", "wide"]
        )
        self._scan_worker.output_signal.connect(self._on_scan_output)
        self._scan_worker.done_signal.connect(self._on_scan_done)
        self._workers.append(self._scan_worker)
        self._scan_worker.start()
        self._status(f"Scanning namespace: {ns}...")

    def _abort_scan(self):
        if self._scan_worker:
            self._scan_worker.abort()
        self.scan_btn.setEnabled(True)
        self.abort_scan_btn.setEnabled(False)
        self._tlog("[SCAN] Aborted by user.", "warn")

    def _on_scan_output(self, line: str):
        self._tlog(f"[KUBE] {line}", "muted")
        parts = line.split()
        if len(parts) >= 6:
            row = self.pod_table.rowCount()
            self.pod_table.insertRow(row)
            values = [
                parts[0],                          # name
                parts[2],                          # status
                parts[1],                          # ready
                parts[5] if len(parts) > 5 else "",  # ip
                parts[6] if len(parts) > 6 else "",  # node
            ]
            status_colors = {"Running": C_GREEN, "Pending": C_ORANGE, "Error": C_RED,
                             "CrashLoopBackOff": C_RED, "Terminating": C_ORANGE}
            for col, val in enumerate(values):
                item = QTableWidgetItem(val)
                if col == 1:
                    item.setForeground(QColor(status_colors.get(val, C_FG)))
                self.pod_table.setItem(row, col, item)

    def _on_scan_done(self, exit_code: int):
        self.scan_btn.setEnabled(True)
        self.abort_scan_btn.setEnabled(False)
        count = self.pod_table.rowCount()
        if exit_code == 0:
            self._tlog(f"[SCAN] Complete. {count} pod(s) discovered.", "success")
            self._status(f"Topology synchronized — {count} pod(s) in view.")
        else:
            self._tlog("[SCAN] kubectl returned non-zero. Check cluster connection.", "error")
            self._status("Scan failed — check kubectl context.")

    # ── Engage Interception ───────────────────────────────────────────────────
    def _engage_interception(self):
        selected_rows = sorted(set(item.row() for item in self.pod_table.selectedItems()))
        if not selected_rows:
            self._tlog("[ERROR] No pods selected in Topology Discovery.", "error")
            self.tabs.setCurrentIndex(0)
            return

        # Validate inputs
        local_port = validate_port(self.port_input.text())
        if local_port is None:
            self._tlog("[ERROR] Invalid intercept port. Must be 1024–65535.", "error")
            return

        remote_port = validate_port(self.remote_port_input.text())
        if remote_port is None:
            self._tlog("[ERROR] Invalid remote pod port.", "error")
            return

        upstream = validate_upstream(self.upstream_input.text())
        # upstream=None is valid (inspect mode)

        # Verify stub exists
        if not STUB_PATH.exists():
            self._tlog(f"[ERROR] aegis_proxy_stub.py not found at {STUB_PATH}", "error")
            self._tlog("[ERROR] Place aegis_proxy_stub.py in the same directory as this script.", "error")
            return

        # Process each selected pod
        ops = []   # collect systemd ops for the worker
        for row in selected_rows:
            pod_name = self.pod_table.item(row, 0)
            if not pod_name:
                continue
            pod_name = pod_name.text().strip()

            # Derive deployment name: strip last two ReplicaSet + Pod hash segments
            parts = pod_name.split("-")
            deployment_name = "-".join(parts[:-2]) if len(parts) > 2 else pod_name
            deployment_name = validate_deployment_name(deployment_name)
            if not deployment_name:
                self._tlog(f"[WARN] Cannot derive valid deployment name from pod: {pod_name}. Skipping.", "warn")
                continue

            if deployment_name in self._active_intercepts:
                self._tlog(f"[WARN] Intercept already active for {deployment_name}. Skipping.", "warn")
                continue

            ok = self._write_service_files(deployment_name, local_port, remote_port, upstream)
            if not ok:
                continue

            svc = f"aegis-{deployment_name}.service"
            ops += [
                ("daemon-reload", ""),
                ("enable", svc),
                ("restart", svc),
            ]

            # Register in state
            rec = InterceptRecord(deployment_name, local_port, upstream, svc)
            self._active_intercepts[deployment_name] = rec
            self._tlog(f"[ENGAGE] Shield raised for {deployment_name} → port {remote_port} → local:{local_port}", "system")

        if not ops:
            return

        self.engage_btn.setEnabled(False)
        worker = ServiceWorker(ops)
        worker.log_signal.connect(lambda m: self._tlog(m, "warn"))
        worker.done_signal.connect(self._on_engage_done)
        self._workers.append(worker)
        worker.start()

    def _write_service_files(self, deployment: str, local_port: int,
                             remote_port: int, upstream: Optional[str]) -> bool:
        """Write mirrord JSON config + systemd unit. Returns True on success."""
        try:
            # ── mirrord config ────────────────────────────────────────────
            config_path = MIRRORD_CONF / f"aegis-{deployment}.json"
            config_data = {
                "target": f"deployment/{deployment}",
                "feature": {
                    "network": {
                        "incoming": {
                            "mode": "steal",
                            "port_mapping": [[local_port, remote_port]]
                        }
                    }
                }
            }
            atomic_write_json(config_path, config_data)

            # ── systemd unit ──────────────────────────────────────────────
            python_bin = shutil.which("python3") or sys.executable
            stub_path  = str(STUB_PATH)
            env_upstream = f"--upstream {upstream}" if upstream else ""

            exec_start = (
                f"{str(MIRRORD_BIN)} exec -f {config_path} -- "
                f"{python_bin} {stub_path} "
                f"--port {local_port} "
                f"--deployment {deployment} "
                f"--sock {IPC_SOCK_PATH} "
                f"{env_upstream}"
            ).strip()

            service_content = f"""[Unit]
Description=AEGIS Cloud-Bridge Intercept: {deployment}
After=network.target

[Service]
Type=notify
Environment="KUBECONFIG={KUBECONFIG}"
Environment="PATH={HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
Environment="AEGIS_PORT={local_port}"
Environment="AEGIS_DEPLOYMENT={deployment}"
Environment="AEGIS_SOCK={IPC_SOCK_PATH}"
{f'Environment="AEGIS_UPSTREAM={upstream}"' if upstream else ''}
ExecStart={exec_start}
Restart=on-failure
RestartSec=3
WatchdogSec=30
TimeoutStartSec=30
TimeoutStopSec=10

[Install]
WantedBy=default.target
"""
            service_path = SYSTEMD_USER / f"aegis-{deployment}.service"
            atomic_write_text(service_path, service_content)

            self._tlog(f"[CONFIG] mirrord config: {config_path}", "muted")
            self._tlog(f"[CONFIG] systemd unit: {service_path}", "muted")
            return True

        except (OSError, IOError) as e:
            self._tlog(f"[ERROR] Failed to write service files for {deployment}: {e}", "error")
            return False

    def _on_engage_done(self, success: bool, msg: str):
        self.engage_btn.setEnabled(True)
        if success:
            self._tlog("[SUCCESS] All intercept services started.", "success")
            self._status(f"{len(self._active_intercepts)} active intercept(s)")
            self.tabs.setCurrentIndex(3)  # Switch to Active Intercepts
            self._refresh_intercept_table()
        else:
            self._tlog(f"[ERROR] Service start failed: {msg}", "error")

    # ── Stop Interception ─────────────────────────────────────────────────────
    def _stop_interception(self):
        selected_rows = sorted(set(item.row() for item in self.pod_table.selectedItems()))
        if not selected_rows:
            self._tlog("[ERROR] No pods selected to terminate.", "error")
            return

        ops = []
        for row in selected_rows:
            pod_name = self.pod_table.item(row, 0)
            if not pod_name:
                continue
            parts = pod_name.text().strip().split("-")
            deployment_name = "-".join(parts[:-2]) if len(parts) > 2 else parts[0]
            deployment_name = validate_deployment_name(deployment_name)
            if not deployment_name:
                continue

            svc = f"aegis-{deployment_name}.service"
            ops += [("stop", svc), ("disable", svc)]

            if deployment_name in self._active_intercepts:
                del self._active_intercepts[deployment_name]

            self._tlog(f"[STOP] Terminating intercept for {deployment_name}", "system")

        if not ops:
            return

        worker = ServiceWorker(ops)
        worker.log_signal.connect(lambda m: self._tlog(m, "warn"))
        worker.done_signal.connect(lambda ok, _: (
            self._tlog("[SUCCESS] Intercepts terminated. Traffic restored to cloud pods.", "success"),
            self._refresh_intercept_table()
        ))
        self._workers.append(worker)
        worker.start()

    def _terminate_all(self):
        if not self._active_intercepts:
            self._tlog("[INFO] No active intercepts to terminate.", "muted")
            return

        ops = []
        for dep in list(self._active_intercepts.keys()):
            svc = f"aegis-{dep}.service"
            ops += [("stop", svc), ("disable", svc)]
            self._tlog(f"[STOP] Terminating {dep}", "system")

        self._active_intercepts.clear()

        worker = ServiceWorker(ops)
        worker.log_signal.connect(lambda m: self._tlog(m, "warn"))
        worker.done_signal.connect(lambda ok, _: (
            self._tlog("[SUCCESS] All intercepts terminated.", "success"),
            self._refresh_intercept_table()
        ))
        self._workers.append(worker)
        worker.start()

    # ── IPC Packet Handler ────────────────────────────────────────────────────
    def _on_ipc_packet(self, packet: dict):
        event = packet.get("event")

        if event == "stub_started":
            dep = packet.get("deployment", "unknown")
            self._tlog(f"[IPC] Stub online: {dep} on port {packet.get('port')}", "success")
            return

        if event == "stub_stopped":
            dep = packet.get("deployment", "unknown")
            self._tlog(f"[IPC] Stub offline: {dep}", "warn")
            return

        # It's a captured HTTP request — render to inspector
        dep     = packet.get("deployment", "?")
        method  = packet.get("method", "?")
        path    = packet.get("path", "?")
        body    = packet.get("body", "")
        headers = packet.get("headers", {})
        ts      = packet.get("ts", "")
        ups_s   = packet.get("upstream_status")
        ups_err = packet.get("upstream_err")

        # Update packet counter for the deployment
        if dep in self._active_intercepts:
            self._active_intercepts[dep].packet_count += 1

        self._inspector_packet_count += 1
        self.inspector_count.setText(f"{self._inspector_packet_count} packets")

        # Format rich inspector output
        hdr_lines = "\n".join(f"  {k}: {v}" for k, v in headers.items())
        ups_info  = f"→ upstream: HTTP {ups_s}" if ups_s else ("→ upstream error: " + ups_err if ups_err else "→ Inspect Mode")
        entry = (
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"[{ts}] [{dep}] {method} {path}  {ups_info}\n"
            f"─ Headers ─────────────────────────────────────────────────────\n"
            f"{hdr_lines}\n"
            f"─ Body ────────────────────────────────────────────────────────\n"
            f"{body if body else '{ No body }'}\n"
        )
        self.inspector_console.log(entry, "inspect")

        # Auto-switch to inspector on first packet
        if self._inspector_packet_count == 1:
            self.tabs.setCurrentIndex(2)

    # ── Refresh Timer ─────────────────────────────────────────────────────────
    def _refresh_intercept_table(self):
        self.intercept_table.refresh(self._active_intercepts)
        count = len(self._active_intercepts)
        tab_label = f"Active Intercepts ({count})" if count else "Active Intercepts"
        self.tabs.setTabText(3, tab_label)

    # ── Cleanup ───────────────────────────────────────────────────────────────
    def closeEvent(self, event):
        self._tlog("[SYSTEM] Shutting down AEGIS...", "system")
        self._refresh_timer.stop()
        self._ipc.stop()
        # Note: we intentionally leave systemd services running on close
        # so intercepts survive GUI restart. Terminate via Active Intercepts tab.
        event.accept()


# ─── Entry Point ──────────────────────────────────────────────────────────────
def main():
    app = QApplication(sys.argv)

    # Font stack: prefer JetBrains Mono for mono, fallback gracefully
    app.setFont(QFont("Inter", 11))

    # High-DPI
    app.setStyle("Fusion")

    window = AegisCloudBridge()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
