"""Headless PySide6 Desktop UI integration tests."""

from __future__ import annotations

import os
import time

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from vyronix.core.container import ApplicationContainer
from vyronix.ui.client import EmbeddedBackendServer, VyronixApiClient
from vyronix.ui.components.approval_modal import ApprovalDialog
from vyronix.ui.main_window import VyronixMainWindow

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.mark.ui
def test_desktop_window_and_approval_modal_offscreen(
    unstarted_container: ApplicationContainer,
) -> None:
    backend = EmbeddedBackendServer(unstarted_container, port=0)
    backend.start()

    qt_app = QApplication.instance() or QApplication([])
    api_client = VyronixApiClient(
        base_url=backend.base_url,
        local_api_token=unstarted_container.local_api_token,
    )
    try:
        window = VyronixMainWindow(
            api_client=api_client,
            settings=unstarted_container.settings,
            enable_polling=False,
        )
        events = QSignalSpy(window._stream.textMessageReceived)
        window.show()

        def wait_for_state(count: int, state: str) -> None:
            deadline = time.monotonic() + 4
            while events.count() < count and time.monotonic() < deadline:
                qt_app.processEvents()
                time.sleep(0.01)
            assert events.count() >= count
            assert window.state_pill.text() == state

        # External API changes must reach the visible dashboard without polling.
        wait_for_state(1, "IDLE")
        assert window.isVisible()
        api_client.trigger_emergency_stop()
        wait_for_state(2, "CANCELLED")
        assert window.estop_btn.text() == "RESET EMERGENCY STOP"
        api_client.reset_emergency_stop()
        wait_for_state(3, "IDLE")
        assert window.conn_pill.text() == "CONNECTED"
        assert window.tools_table.rowCount() >= 6
        assert window.sidebar.count() == 8
        window.sidebar.setCurrentRow(5)
        assert window.voice_buttons["enroll"].isEnabled()
        assert not window.voice_buttons["vyronix"].isEnabled()
        assert not window.voice_buttons["test"].isEnabled()
        assert window.profile_label.text() == "No saved voice profile"
        window.voice_text.setPlainText("Check CPU.")
        window._review_transcript()
        assert window.pages.currentIndex() == 6
        assert window.desktop_input.text() == "Check CPU."
        assert "cpu_percent" not in window.desktop_output.toPlainText()
        window._run_desktop()
        assert "cpu_percent" in window.desktop_output.toPlainText()
        window.desktop_input.setText("Open Notepad")
        window._run_desktop()
        assert '"notepad"' in window.desktop_output.toPlainText()
        window.desktop_input.setText("Organize Downloads")

        def approve_sample_moves() -> None:
            modal = qt_app.activeModalWidget()
            if isinstance(modal, ApprovalDialog):
                modal.approve_btn.click()

        QTimer.singleShot(0, approve_sample_moves)
        window._run_desktop()
        assert "Documents/Budget (1).pdf" in window.desktop_output.toPlainText()
        window._run_desktop()
        assert "No more sample files" in window.desktop_output.toPlainText()
        window.sidebar.setCurrentRow(0)

        window.sidebar.setCurrentRow(7)
        ws = window.workspace
        assert ws.tabs.count() == 5

        def finish():
            assert ws.job
            ws.job.result(timeout=10)
            ws.poll()

        ws.preview()
        finish()
        assert ws.run_button.isEnabled(), ws.output.toPlainText()
        ws.execute()
        finish()
        assert '"status": "SUCCESS"' in ws.output.toPlainText(), ws.output.toPlainText()
        ws.tool("tasks.remind", title="Review", minutes=5)
        finish()
        ws.tool("tasks.agenda")
        finish()
        assert "Review" in ws.output.toPlainText()
        ws.tool("browser.pair")
        finish()
        assert len(ws.output.toPlainText()) >= 30
        window.sidebar.setCurrentRow(0)

        # Run Level 0 tool from UI helper
        window._run_quick_tool("system.get_time", {})
        assert '"status": "SUCCESS"' in window.sandbox_output.toPlainText()

        # Verify audit chain UI check
        window._verify_audit_chain()
        assert "VALID" in window.integrity_banner.text()

        # Emergency stop UI toggle
        window._toggle_emergency_stop()
        assert window.state_pill.text() == "CANCELLED"
        window._toggle_emergency_stop()
        assert window.state_pill.text() == "IDLE"

        # Approval modal rendering & explicit button logic
        dialog = ApprovalDialog(
            {
                "request_id": "req-test-123",
                "tool_name": "system.purge_diagnostic_notes",
                "risk_level": 3,
                "summary": "Delete test notes",
                "expires_at": "2026-12-25T03:00:00Z",
                "affected_resources": ["data/diagnostics"],
                "parameters": {"confirm_label": "diagnostics"},
            }
        )
        dialog.approve_btn.click()
        assert dialog.decision == "APPROVED"

        dialog2 = ApprovalDialog(
            {
                "request_id": "req-test-456",
                "tool_name": "system.purge_diagnostic_notes",
                "risk_level": 3,
                "summary": "Delete test notes",
                "expires_at": "2026-12-25T03:00:00Z",
                "parameters": {},
            }
        )
        dialog2.reject_btn.click()
        assert dialog2.decision == "REJECTED"

        window.close()
        qt_app.processEvents()
    finally:
        api_client.close()
        backend.stop()
