"""Blocking human approval modal dialog for Level 3 and Level 4 actions."""

from __future__ import annotations

import json
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ApprovalDialog(QDialog):
    """Explicit confirmation dialog preventing autonomous execution of sensitive actions."""

    def __init__(self, approval_item: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item = approval_item
        self.decision: str | None = None
        self.reason: str = ""

        self.setWindowTitle("VYRONIX — Action Approval Required")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        risk_level = int(self._item.get("risk_level", 3))
        header_row = QHBoxLayout()
        title = QLabel("Approval Required Before Execution")
        title.setObjectName("SectionHeading")
        badge = QLabel(f"RISK LEVEL {risk_level}")
        badge.setObjectName("StatePillAlert" if risk_level == 3 else "StatePillDanger")
        header_row.addWidget(title)
        header_row.addStretch()
        header_row.addWidget(badge)
        layout.addLayout(header_row)

        info_card = QFrame()
        info_card.setObjectName("Card")
        card_layout = QVBoxLayout(info_card)
        card_layout.setSpacing(6)
        card_layout.setContentsMargins(14, 14, 14, 14)

        tool_name = str(self._item.get("tool_name", "unknown"))
        req_id = str(self._item.get("request_id", ""))
        summary = str(self._item.get("summary", ""))
        expires_at = str(self._item.get("expires_at", ""))
        affected = self._item.get("affected_resources", [])

        card_layout.addWidget(QLabel(f"<b>Tool:</b> {tool_name}"))
        card_layout.addWidget(QLabel(f"<b>Request ID:</b> {req_id}"))
        card_layout.addWidget(QLabel(f"<b>Expires At:</b> {expires_at}"))

        summary_lbl = QLabel(f"<b>Summary:</b> {summary}")
        summary_lbl.setWordWrap(True)
        card_layout.addWidget(summary_lbl)

        if affected:
            affected_lbl = QLabel(f"<b>Affected Resources:</b> {', '.join(map(str, affected))}")
            affected_lbl.setWordWrap(True)
            card_layout.addWidget(affected_lbl)

        layout.addWidget(info_card)

        params_label = QLabel("Validated Parameters:")
        params_label.setObjectName("CardTitle")
        layout.addWidget(params_label)

        params_box = QPlainTextEdit()
        params_box.setReadOnly(True)
        params_box.setMaximumHeight(130)
        params_box.setPlainText(
            json.dumps(self._item.get("parameters", {}), indent=2, ensure_ascii=False)
        )
        layout.addWidget(params_box)

        self._reason_input = QLineEdit()
        self._reason_input.setPlaceholderText("Optional audit note / decision reason...")
        layout.addWidget(self._reason_input)

        notice = QLabel(
            "Security Policy: Automated AI self-approval is disabled. "
            "Execution remains blocked until you explicitly approve."
        )
        notice.setWordWrap(True)
        notice.setAlignment(Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(notice)

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        self.reject_btn = QPushButton("CANCEL / REJECT")
        self.reject_btn.setObjectName("DangerButton")
        self.reject_btn.clicked.connect(self._on_reject)

        self.approve_btn = QPushButton("APPROVE & EXECUTE")
        self.approve_btn.setObjectName("SuccessButton")
        self.approve_btn.clicked.connect(self._on_approve)

        btn_row.addWidget(self.reject_btn)
        btn_row.addWidget(self.approve_btn)
        layout.addLayout(btn_row)

    def _on_approve(self) -> None:
        self.decision = "APPROVED"
        self.reason = self._reason_input.text().strip()
        self.accept()

    def _on_reject(self) -> None:
        self.decision = "REJECTED"
        self.reason = self._reason_input.text().strip() or "Rejected by user."
        self.reject()
