"""VYRONIX PySide6 Main Desktop Dashboard Window."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtNetwork import QAbstractSocket
from PySide6.QtWebSockets import QWebSocket
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from vyronix import __app_name__, __version__
from vyronix.config import VyronixSettings
from vyronix.tools.desktop import parse_command
from vyronix.ui.client import VyronixApiClient
from vyronix.ui.components.approval_modal import ApprovalDialog
from vyronix.ui.workspace import Workspace

_STYLES_PATH = Path(__file__).resolve().parent / "styles" / "dark_theme.qss"

_LOGGER = logging.getLogger("vyronix.ui")


class VyronixMainWindow(QMainWindow):
    """Unified VYRONIX Desktop Console connecting securely to the FastAPI core."""

    def __init__(
        self,
        api_client: VyronixApiClient,
        settings: VyronixSettings,
        *,
        enable_polling: bool = True,
    ) -> None:
        super().__init__()
        self._client = api_client
        self._settings = settings
        self._emergency_stopped = False
        self._tools_cache: list[dict[str, Any]] = []
        self._pending_cache: list[dict[str, Any]] = []

        self.setWindowTitle(f"{__app_name__} v{__version__} — Desktop Assistant")
        self.resize(1240, 780)
        self._apply_stylesheet()
        self._build_ui()
        self.refresh_all()
        self._stream = QWebSocket(parent=self)
        self._stream.textMessageReceived.connect(self._receive_state)
        self._connect_stream()

        if enable_polling:
            self._timer = QTimer(self)
            self._timer.setInterval(3000)
            self._timer.timeout.connect(self._connect_stream)
            self._timer.timeout.connect(self.refresh_live_state)
            self._timer.start()

    def _connect_stream(self) -> None:
        if self._stream.state() == QAbstractSocket.SocketState.UnconnectedState:
            self._stream.open(self._client.state_stream_request())

    def _receive_state(self, message: str) -> None:
        self._update_state_badge(json.loads(message))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if hasattr(self, "_timer"):
            self._timer.stop()
        self.workspace.pool.shutdown(wait=False, cancel_futures=True)
        self._stream.close()
        super().closeEvent(event)

    def _apply_stylesheet(self) -> None:
        if _STYLES_PATH.exists():
            self.setStyleSheet(_STYLES_PATH.read_text(encoding="utf-8"))

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Header Bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        header.setFixedHeight(62)
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(20, 8, 20, 8)

        brand_box = QVBoxLayout()
        brand_title = QLabel("VYRONIX")
        brand_title.setObjectName("BrandTitle")
        brand_sub = QLabel("Voice-Verified Intelligent Operating System eXecutor • Local assistant")
        brand_sub.setObjectName("SubTitle")
        brand_box.addWidget(brand_title)
        brand_box.addWidget(brand_sub)

        self.state_pill = QLabel("IDLE")
        self.state_pill.setObjectName("StatePill")

        self.conn_pill = QLabel("CONNECTED")
        self.conn_pill.setObjectName("StatePill")

        self.estop_btn = QPushButton("EMERGENCY STOP")
        self.estop_btn.setObjectName("DangerButton")
        self.estop_btn.clicked.connect(self._toggle_emergency_stop)

        h_layout.addLayout(brand_box)
        h_layout.addStretch()
        h_layout.addWidget(self.conn_pill)
        h_layout.addWidget(self.state_pill)
        h_layout.addWidget(self.estop_btn)
        root_layout.addWidget(header)

        # Body: Sidebar + Stacked Pages
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self.sidebar = QListWidget()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(240)
        self.sidebar.addItems(
            [
                "Home Dashboard",
                "Pending Approvals",
                "Tool Registry",
                "Security & Audit",
                "Settings & Paths",
                "Voice & Speaker",
                "Desktop Sandbox",
                "Workspace",
            ]
        )
        self.sidebar.currentRowChanged.connect(self._on_nav_changed)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_dashboard_page())
        self.pages.addWidget(self._build_approvals_page())
        self.pages.addWidget(self._build_tools_page())
        self.pages.addWidget(self._build_security_page())
        self.pages.addWidget(self._build_settings_page())
        voice_page = QScrollArea()
        voice_page.setWidgetResizable(True)
        voice_page.setWidget(self._build_voice_page())
        self.pages.addWidget(voice_page)
        self.pages.addWidget(self._build_desktop_page())
        self.workspace = Workspace(self._client, self._run_quick_tool)
        self.pages.addWidget(self.workspace)

        self.sidebar.setCurrentRow(0)

        body.addWidget(self.sidebar)
        body.addWidget(self.pages, stretch=1)
        root_layout.addLayout(body, stretch=1)

    def _make_metric_card(self, title: str) -> tuple[QFrame, QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("Card")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        t_lbl = QLabel(title)
        t_lbl.setObjectName("CardTitle")
        val_lbl = QLabel("--")
        val_lbl.setObjectName("MetricValue")
        sub_lbl = QLabel("")
        sub_lbl.setObjectName("SubTitle")
        v.addWidget(t_lbl)
        v.addWidget(val_lbl)
        v.addWidget(sub_lbl)
        return card, val_lbl, sub_lbl

    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(18)

        heading_row = QHBoxLayout()
        heading = QLabel("System Overview & Deterministic Execution Sandbox")
        heading.setObjectName("SectionHeading")
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_all)
        heading_row.addWidget(heading)
        heading_row.addStretch()
        heading_row.addWidget(refresh_btn)
        layout.addLayout(heading_row)

        # Telemetry grid
        grid = QGridLayout()
        grid.setSpacing(14)
        cpu_card, self.cpu_val, self.cpu_sub = self._make_metric_card("CPU Utilization")
        ram_card, self.ram_val, self.ram_sub = self._make_metric_card("Memory Usage")
        disk_card, self.disk_val, self.disk_sub = self._make_metric_card("Workspace Disk")
        app_card, self.approvals_val, self.approvals_sub = self._make_metric_card(
            "Pending Approvals"
        )
        grid.addWidget(cpu_card, 0, 0)
        grid.addWidget(ram_card, 0, 1)
        grid.addWidget(disk_card, 0, 2)
        grid.addWidget(app_card, 0, 3)
        layout.addLayout(grid)

        # Quick Safe Action Sandbox
        sandbox = QFrame()
        sandbox.setObjectName("Card")
        sb_layout = QVBoxLayout(sandbox)
        sb_layout.setContentsMargins(16, 16, 16, 16)
        sb_layout.setSpacing(10)

        sb_title = QLabel("Quick Deterministic Tool Verification")
        sb_title.setObjectName("CardTitle")
        sb_layout.addWidget(sb_title)

        btn_row = QHBoxLayout()
        btn_time = QPushButton("Run Level 0: system.get_time")
        btn_time.setObjectName("PrimaryButton")
        btn_time.clicked.connect(lambda: self._run_quick_tool("system.get_time", {}))

        btn_health = QPushButton("Run Level 1: system.get_health")
        btn_health.clicked.connect(lambda: self._run_quick_tool("system.get_health", {}))

        btn_note = QPushButton("Run Level 2: Create Diagnostic Note")
        btn_note.clicked.connect(
            lambda: self._run_quick_tool(
                "system.create_diagnostic_note",
                {"filename": "phase1_health_check", "content": "Phase 1 diagnostic verified."},
            )
        )

        btn_purge = QPushButton("Test Level 3 Approval Gate: Purge Notes")
        btn_purge.setObjectName("DangerButton")
        btn_purge.clicked.connect(
            lambda: self._run_quick_tool(
                "system.purge_diagnostic_notes", {"confirm_label": "diagnostics"}
            )
        )

        btn_row.addWidget(btn_time)
        btn_row.addWidget(btn_health)
        btn_row.addWidget(btn_note)
        btn_row.addWidget(btn_purge)
        sb_layout.addLayout(btn_row)

        self.sandbox_output = QPlainTextEdit()
        self.sandbox_output.setReadOnly(True)
        self.sandbox_output.setPlaceholderText(
            "Tool execution results and approval outcomes appear here..."
        )
        self.sandbox_output.setMaximumHeight(180)
        sb_layout.addWidget(self.sandbox_output)
        layout.addWidget(sandbox)

        # Recent audit feed
        feed_title = QLabel("Recent Audit Events")
        feed_title.setObjectName("CardTitle")
        layout.addWidget(feed_title)

        self.recent_audit_table = self._create_audit_table()
        layout.addWidget(self.recent_audit_table, stretch=1)
        return page

    def _build_approvals_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        top = QHBoxLayout()
        h = QLabel("Pending Human Approvals (Level 3 & Level 4 Gate)")
        h.setObjectName("SectionHeading")
        review_btn = QPushButton("Review Selected Request")
        review_btn.setObjectName("PrimaryButton")
        review_btn.clicked.connect(self._review_selected_approval)
        top.addWidget(h)
        top.addStretch()
        top.addWidget(review_btn)
        layout.addLayout(top)

        self.approvals_table = QTableWidget(0, 5)
        self.approvals_table.setHorizontalHeaderLabels(
            ["Request ID", "Tool Name", "Risk Level", "Summary", "Expires At"]
        )
        self.approvals_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.approvals_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.approvals_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.approvals_table, stretch=1)
        return page

    def _build_tools_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        h = QLabel("Deterministic Tool Registry")
        h.setObjectName("SectionHeading")
        layout.addWidget(h)

        self.tools_table = QTableWidget(0, 5)
        self.tools_table.setHorizontalHeaderLabels(
            ["Tool Name", "Category", "Risk Tier", "Auth Required", "Approval Required"]
        )
        self.tools_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tools_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tools_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tools_table.itemSelectionChanged.connect(self._on_tool_selected)
        layout.addWidget(self.tools_table, stretch=2)

        schema_lbl = QLabel("Selected Tool Schema & Description")
        schema_lbl.setObjectName("CardTitle")
        layout.addWidget(schema_lbl)

        self.tool_schema_view = QPlainTextEdit()
        self.tool_schema_view.setReadOnly(True)
        self.tool_schema_view.setMaximumHeight(200)
        layout.addWidget(self.tool_schema_view, stretch=1)
        return page

    def _build_security_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        h = QLabel("Security Center & Tamper-Evident Audit Chain")
        h.setObjectName("SectionHeading")
        layout.addWidget(h)

        pin_card = QFrame()
        pin_card.setObjectName("Card")
        p_layout = QHBoxLayout(pin_card)
        p_layout.setContentsMargins(14, 14, 14, 14)
        self.current_pin = QLineEdit()
        self.current_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.current_pin.setPlaceholderText("Current PIN if set")
        p_layout.addWidget(self.current_pin, stretch=1)
        self.pin_input = QLineEdit()
        self.pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin_input.setPlaceholderText("New four-digit PIN")
        pin_btn = QPushButton("Save PIN to Windows Vault")
        pin_btn.setObjectName("PrimaryButton")
        pin_btn.clicked.connect(self._save_security_pin)
        verify_btn = QPushButton("Verify Audit SHA-256 Chain")
        verify_btn.setObjectName("SuccessButton")
        verify_btn.clicked.connect(self._verify_audit_chain)
        p_layout.addWidget(self.pin_input, stretch=1)
        p_layout.addWidget(pin_btn)
        p_layout.addWidget(verify_btn)
        layout.addWidget(pin_card)

        self.integrity_banner = QLabel("Audit chain status: Not checked yet.")
        layout.addWidget(self.integrity_banner)

        self.full_audit_table = self._create_audit_table()
        layout.addWidget(self.full_audit_table, stretch=1)
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        h = QLabel("Runtime Configuration & Boundary Paths (Secrets Hidden)")
        h.setObjectName("SectionHeading")
        layout.addWidget(h)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 16, 16, 16)
        c_layout.setSpacing(8)
        c_layout.addWidget(QLabel(f"<b>Environment:</b> {self._settings.env}"))
        c_layout.addWidget(
            QLabel(f"<b>Local API Binding:</b> {self._settings.host}:{self._settings.port}")
        )
        c_layout.addWidget(QLabel(f"<b>Database Path:</b> {self._settings.resolved_db_path}"))
        c_layout.addWidget(
            QLabel(f"<b>Audit Log Path:</b> {self._settings.resolved_audit_log_path}")
        )
        roots = "<br>".join(str(p) for p in self._settings.allowed_workspace_roots)
        roots_lbl = QLabel(f"<b>Allowed Workspace Roots:</b><br>{roots}")
        roots_lbl.setWordWrap(True)
        c_layout.addWidget(roots_lbl)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_voice_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        title = QLabel("Voice and face verification")
        title.setObjectName("SectionHeading")
        layout.addWidget(title)
        info = QLabel(
            "In Hands-free sandbox, say “Hey Vyronex, can you open notebook?” or “Hey Vyronix, "
            "what time is it?” Speak command accepts one request without a wake name. "
            "Apps are simulated. Stop / clear ends listening."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.profile_label = QLabel()
        layout.addWidget(self.profile_label)
        self.voice_warning = QLabel()
        self.voice_warning.setWordWrap(True)
        layout.addWidget(self.voice_warning)
        self.voice_prompt = QLabel("Microphone off.")
        self.voice_prompt.setWordWrap(True)
        self.voice_prompt.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.voice_prompt)
        self.voice_details = QLabel()
        self.voice_details.setTextFormat(Qt.TextFormat.PlainText)
        self.voice_details.setWordWrap(True)
        layout.addWidget(self.voice_details)
        self.voice_pin = QLineEdit()
        self.voice_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.voice_pin.setPlaceholderText("Four-digit PIN for enrollment or switching modes")
        self.voice_pin.setMaxLength(32)
        layout.addWidget(self.voice_pin)
        self.voice_buttons = {}
        modes = QHBoxLayout()
        for mode, label in [
            ("enroll", "Enroll voice"),
            ("face_enroll", "Enroll face"),
            ("voice", "Voice only"),
            ("combined", "Voice + face"),
            ("confirm_mode", "Confirm switch"),
        ]:
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, action=mode: self._voice_action(action))
            self.voice_buttons[mode] = button
            modes.addWidget(button)
        layout.addLayout(modes)
        guidance = QLabel(
            "Enroll face takes five samples with the camera. In combined mode, look at the "
            "camera after speaking. To switch by voice, say “Hey Vyronex, switch on both "
            "mode” or “Hey Vyronex, switch to voice only”."
        )
        guidance.setWordWrap(True)
        layout.addWidget(guidance)
        buttons = QHBoxLayout()
        for mode, label in [
            ("test", "Test my voice"),
            ("vyronix", "Hey Vyronix"),
            ("jarvis", "Hey Jarvis"),
            ("stop", "Stop / clear"),
        ]:
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, action=mode: self._voice_action(action))
            self.voice_buttons[mode] = button
            buttons.addWidget(button)
        layout.addLayout(buttons)
        trials = QHBoxLayout()
        for mode, label in [
            ("handsfree", "Hands-free sandbox"),
            ("command", "Speak command"),
            ("owner_trial", "Owner trial"),
            ("other_trial", "Other speaker trial"),
        ]:
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, action=mode: self._voice_action(action))
            self.voice_buttons[mode] = button
            trials.addWidget(button)
        layout.addLayout(trials)
        trial_note = QLabel(
            "Trials save results, no audio. Use consenting speakers and new sentences."
        )
        trial_note.setWordWrap(True)
        layout.addWidget(trial_note)
        self.voice_trials = QLabel()
        layout.addWidget(self.voice_trials)
        self.voice_response = QLabel()
        self.voice_response.setObjectName("SectionHeading")
        self.voice_response.setWordWrap(True)
        self.voice_response.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.voice_response)
        self.voice_text = QPlainTextEdit()
        self.voice_text.setReadOnly(True)
        self.voice_text.setPlaceholderText("Verified transcript")
        layout.addWidget(self.voice_text)
        preview = QPushButton("Review transcript in Desktop Sandbox")
        preview.clicked.connect(self._review_transcript)
        layout.addWidget(preview)
        self.voice_timer = QTimer(self)
        self.voice_timer.setInterval(250)
        self.voice_timer.timeout.connect(self._voice_action)
        return page

    def _voice_action(self, mode: str = "status") -> None:
        pin = ""
        if mode in {"enroll", "face_enroll", "combined", "voice", "confirm_mode"}:
            pin = self.voice_pin.text()
            self.voice_pin.clear()
            if not (len(pin) == 4 and pin.isascii() and pin.isdigit()):
                self.voice_prompt.setText("Enter your four-digit security PIN first.")
                self.voice_pin.setFocus()
                return
        try:
            result = self._client.voice(mode, pin)
        except Exception as exc:
            self.voice_prompt.setText(str(exc))
            return
        enrolled = result["enrolled"]
        combined = result["biometric_mode"] == "combined"
        face = result["face_enrolled"]
        active = "Voice + face" if combined else "Voice only"
        self.profile_label.setText(
            f"Active mode — {active}    |    Voice saved    |    Face "
            + ("saved" if face else "not enrolled")
            if enrolled
            else "No saved voice profile"
        )
        self.voice_buttons["face_enroll"].setText("Re-enroll face" if face else "Enroll face")
        self.voice_buttons["enroll"].setText("Re-enroll voice" if enrolled else "Enroll voice")
        self.voice_warning.setText(result.get("output_warning", ""))
        self.voice_trials.setText(result.get("trials", ""))
        self.voice_response.setText(result.get("response", ""))
        self.voice_prompt.setText(result["message"])
        if (
            result["pending_mode"]
            and not result["busy"]
            and not self.voice_buttons["confirm_mode"].isEnabled()
        ):
            self.voice_pin.setFocus()
        self.voice_details.setText(result.get("details", ""))
        self.voice_text.setPlainText(result["transcript"])
        for name, button in self.voice_buttons.items():
            ready = name == "enroll" or result["enrolled"]
            if name == "confirm_mode":
                ready = bool(result["pending_mode"])
            elif name == "combined":
                ready = face and enrolled and not combined
            elif name == "voice":
                ready = combined
            button.setEnabled(name == "stop" or (ready and not result["busy"]))
        if result["busy"] or result["pending_mode"]:
            self.voice_timer.start()
        else:
            self.voice_timer.stop()

    def _review_transcript(self) -> None:
        transcript = self.voice_text.toPlainText().strip()
        if not transcript:
            self.voice_prompt.setText("Complete a voice check first.")
            return
        self.sidebar.setCurrentRow(6)
        self.desktop_input.setText(transcript)
        self.desktop_output.setPlainText("Review the command, then select Run.")

    def _build_desktop_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        title = QLabel("Desktop Sandbox")
        title.setObjectName("SectionHeading")
        layout.addWidget(title)
        note = QLabel(
            "CPU, memory, disk and battery readings are live. Files, applications, volume "
            "and power are simulated in memory and reset when the backend restarts."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.desktop_input = QLineEdit()
        self.desktop_input.setPlaceholderText("Type a command or select an example")
        for examples in [
            ("Check CPU", "Organize Downloads", "Undo organize", "Show status"),
            ("Open Notepad", "Close Notepad", "Set volume to 35%", "Mute", "Sleep", "Wake"),
        ]:
            row = QHBoxLayout()
            for example in examples:
                button = QPushButton(example)
                button.clicked.connect(
                    lambda checked=False, text=example: self.desktop_input.setText(text)
                )
                row.addWidget(button)
            layout.addLayout(row)
        controls = QHBoxLayout()
        controls.addWidget(self.desktop_input, stretch=1)
        run = QPushButton("Run")
        run.setObjectName("PrimaryButton")
        run.clicked.connect(self._run_desktop)
        self.desktop_input.returnPressed.connect(self._run_desktop)
        controls.addWidget(run)
        layout.addLayout(controls)
        self.desktop_output = QPlainTextEdit()
        self.desktop_output.setReadOnly(True)
        self.desktop_output.setPlaceholderText("Run Show status to inspect the sample desktop.")
        layout.addWidget(self.desktop_output)
        return page

    def _run_desktop(self) -> None:
        try:
            name, params = parse_command(self.desktop_input.text())
            if name == "sandbox.organize":
                preview = self._client.execute_tool(tool_name="sandbox.preview")
                if preview["status"] != "SUCCESS":
                    self.desktop_output.setPlainText(preview["error_message"])
                    return
                if not preview["result_data"]:
                    self.desktop_output.setPlainText("No more sample files to organize.")
                    return
                params = {"moves": preview["result_data"]}
            self.desktop_output.setPlainText("Waiting for review.")
            self._run_quick_tool(name, params, self.desktop_output)
        except Exception as exc:
            self.desktop_output.setPlainText(str(exc))

    def _create_audit_table(self) -> QTableWidget:
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(["Timestamp", "Actor", "Action", "Risk", "Status"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        return table

    def _on_nav_changed(self, idx: int) -> None:
        if self.pages.currentIndex() == 6 and idx != 6:
            self.desktop_input.clear()
        if self.pages.currentIndex() == 5 and idx != 5:
            self.voice_pin.clear()
            self._voice_action("stop")
        self.pages.setCurrentIndex(idx)
        if idx == 5:
            self._voice_action()
        if idx in {1, 3}:
            self.refresh_all()

    def refresh_all(self) -> None:
        """Refresh live state, telemetry, tools, pending approvals, and audit tables."""
        self.refresh_live_state()
        try:
            self._tools_cache = self._client.get_tools()
            self._populate_tools_table()
        except Exception as exc:
            _LOGGER.debug("Failed to refresh tools catalog: %s", exc)

    def refresh_live_state(self) -> None:
        """Poll backend state, telemetry, pending approvals, and audit feed cleanly."""
        try:
            state = self._client.get_state()
            self.conn_pill.setText("CONNECTED")
            self.conn_pill.setObjectName("StatePill")
            self._update_state_badge(state)

            telemetry = self._client.get_telemetry()
            self.cpu_val.setText(f"{telemetry['cpu_percent']:.1f}%")
            self.cpu_sub.setText(f"{telemetry.get('cpu_cores_logical') or '?'} logical cores")
            self.ram_val.setText(f"{telemetry['memory_percent']:.1f}%")
            self.ram_sub.setText(
                f"{telemetry['memory_used_gb']} / {telemetry['memory_total_gb']} GB"
            )
            self.disk_val.setText(f"{telemetry['disk_percent']:.1f}%")
            self.disk_sub.setText(f"{telemetry['disk_free_gb']} GB free")

            self._pending_cache = self._client.get_pending_approvals()
            self.approvals_val.setText(str(len(self._pending_cache)))
            self.approvals_sub.setText("Awaiting explicit review")
            self._populate_approvals_table()

            logs = self._client.get_audit_logs(limit=25)
            self._populate_audit_table(self.recent_audit_table, logs[:8])
            self._populate_audit_table(self.full_audit_table, logs)
        except Exception:
            self.conn_pill.setText("DISCONNECTED")
            self.conn_pill.setObjectName("StatePillDanger")
            self._repolish(self.conn_pill)

    def _update_state_badge(self, state: dict[str, Any]) -> None:
        self._emergency_stopped = bool(state.get("emergency_stopped", False))
        state_name = str(state.get("state", "IDLE"))
        self.state_pill.setText(state_name)
        if self._emergency_stopped:
            self.voice_text.clear()
            self.voice_pin.clear()
            self.voice_prompt.setText("Emergency stop active.")
            self.state_pill.setObjectName("StatePillDanger")
            self.estop_btn.setText("RESET EMERGENCY STOP")
            self.estop_btn.setObjectName("SuccessButton")
        elif state_name == "AWAITING_APPROVAL":
            self.state_pill.setObjectName("StatePillAlert")
            self.estop_btn.setText("EMERGENCY STOP")
            self.estop_btn.setObjectName("DangerButton")
        else:
            self.state_pill.setObjectName("StatePill")
            self.estop_btn.setText("EMERGENCY STOP")
            self.estop_btn.setObjectName("DangerButton")
        self._repolish(self.state_pill)
        self._repolish(self.estop_btn)

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _populate_tools_table(self) -> None:
        self.tools_table.setRowCount(len(self._tools_cache))
        for row, tool in enumerate(self._tools_cache):
            self.tools_table.setItem(row, 0, QTableWidgetItem(str(tool["name"])))
            self.tools_table.setItem(row, 1, QTableWidgetItem(str(tool["category"])))
            self.tools_table.setItem(row, 2, QTableWidgetItem(str(tool["risk_label"])))
            self.tools_table.setItem(
                row, 3, QTableWidgetItem("Yes" if tool["requires_voice_auth"] else "No")
            )
            self.tools_table.setItem(
                row, 4, QTableWidgetItem("Yes" if tool["requires_explicit_approval"] else "No")
            )

    def _on_tool_selected(self) -> None:
        selected = self.tools_table.selectedItems()
        if not selected:
            return
        row_idx = selected[0].row()
        if 0 <= row_idx < len(self._tools_cache):
            tool = self._tools_cache[row_idx]
            self.tool_schema_view.setPlainText(json.dumps(tool, indent=2, ensure_ascii=False))

    def _populate_approvals_table(self) -> None:
        self.approvals_table.setRowCount(len(self._pending_cache))
        for row, item in enumerate(self._pending_cache):
            self.approvals_table.setItem(row, 0, QTableWidgetItem(str(item["request_id"])))
            self.approvals_table.setItem(row, 1, QTableWidgetItem(str(item["tool_name"])))
            self.approvals_table.setItem(row, 2, QTableWidgetItem(f"LEVEL {item['risk_level']}"))
            self.approvals_table.setItem(row, 3, QTableWidgetItem(str(item["summary"])))
            self.approvals_table.setItem(row, 4, QTableWidgetItem(str(item["expires_at"])))

    @staticmethod
    def _populate_audit_table(table: QTableWidget, entries: list[dict[str, Any]]) -> None:
        table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            table.setItem(row, 0, QTableWidgetItem(str(entry["timestamp"])))
            table.setItem(row, 1, QTableWidgetItem(str(entry["actor"])))
            table.setItem(row, 2, QTableWidgetItem(str(entry["action_name"])))
            table.setItem(row, 3, QTableWidgetItem(f"L{entry['risk_level']}"))
            table.setItem(row, 4, QTableWidgetItem(str(entry["execution_status"])))

    def _run_quick_tool(
        self, tool_name: str, parameters: dict[str, Any], output: QPlainTextEdit | None = None
    ) -> None:
        output = output or self.sandbox_output
        try:
            res = self._client.execute_tool(tool_name=tool_name, parameters=parameters)
            if res.get("status") == "AWAITING_APPROVAL":
                req_id = str(res["approval_request_id"])
                self.refresh_live_state()
                matching = next(
                    (x for x in self._pending_cache if x["request_id"] == req_id),
                    None,
                )
                if matching is not None:
                    self._open_approval_modal(matching, output)
                    return
            output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            self.refresh_live_state()
        except Exception as exc:
            output.setPlainText(f"Execution error: {exc}")

    def _review_selected_approval(self) -> None:
        selected = self.approvals_table.selectedItems()
        if not selected:
            QMessageBox.information(
                self, "No Selection", "Select a pending approval request first."
            )
            return
        row_idx = selected[0].row()
        if 0 <= row_idx < len(self._pending_cache):
            self._open_approval_modal(self._pending_cache[row_idx])

    def _open_approval_modal(
        self, item: dict[str, Any], output: QPlainTextEdit | None = None
    ) -> None:
        output = output or self.sandbox_output
        dialog = ApprovalDialog(item, parent=self)
        dialog.exec()
        if dialog.decision is None:
            return
        try:
            self._client.resolve_approval(
                request_id=str(item["request_id"]),
                decision=dialog.decision,
                reason=dialog.reason,
            )
            if dialog.decision == "APPROVED":
                res = self._client.execute_tool(
                    tool_name=str(item["tool_name"]),
                    parameters=dict(item.get("parameters", {})),
                    approval_request_id=str(item["request_id"]),
                )
                output.setPlainText(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                output.setPlainText(f"Request {item['request_id']} explicitly rejected by user.")
            self.refresh_live_state()
        except Exception as exc:
            QMessageBox.warning(self, "Approval Error", str(exc))

    def _toggle_emergency_stop(self) -> None:
        try:
            if self._emergency_stopped:
                self._client.reset_emergency_stop()
            else:
                self._client.trigger_emergency_stop("Triggered via Desktop Header.")
            self.refresh_live_state()
        except Exception as exc:
            QMessageBox.warning(self, "Security Control Error", str(exc))

    def _save_security_pin(self) -> None:
        pin = self.pin_input.text().strip()
        if not (len(pin) == 4 and pin.isascii() and pin.isdigit()):
            QMessageBox.warning(self, "Invalid PIN", "Enter exactly four digits.")
            return
        try:
            current = self.current_pin.text()
            self.current_pin.clear()
            self._client.configure_pin(pin, current)
            self.pin_input.clear()
            QMessageBox.information(
                self, "PIN Saved", "Security PIN stored in OS Credential Vault."
            )
            self.refresh_live_state()
        except Exception as exc:
            QMessageBox.warning(self, "PIN Error", str(exc))

    def _verify_audit_chain(self) -> None:
        try:
            res = self._client.verify_audit_chain()
            if res.get("valid"):
                self.integrity_banner.setText(
                    "Audit chain integrity verified: VALID (0 tampering errors)."
                )
            else:
                self.integrity_banner.setText(
                    f"WARNING: Audit chain verification found {res.get('error_count')} error(s)!"
                )
        except Exception as exc:
            self.integrity_banner.setText(f"Verification failed: {exc}")
