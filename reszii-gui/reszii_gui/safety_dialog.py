"""1-Click Safety Gate confirmation modal in authentic haZii aesthetic."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)
from reszii_core import ActionPlan, SafetyGate, format_bytes
from reszii_core.safety import SafetyGateError

from .theme import COLORS
from .widgets import BentoCard, PageHeader


class SafetyGateDialog(QDialog):
    """Explicit confirmation dialog required before executing any write or destructive ActionPlan."""

    def __init__(
        self,
        safety_gate: SafetyGate,
        plan: ActionPlan,
        parent=None,
        *,
        reject_on_close: bool = True,
    ) -> None:
        super().__init__(parent)
        self.safety_gate = safety_gate
        self.plan = plan
        self.approval_token: str | None = None
        # False for the AI cards: closing the detail view there only postpones the decision.
        self._reject_on_close = reject_on_close

        self.setObjectName("HaziiDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle(f"Safety Gate – {plan.title}")
        self.setMinimumWidth(700)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)

        badge_text = "// SAFETY GATE · DESTRUKTIVE AKTION" if self.plan.destructive else "// SAFETY GATE · SCHREIBENDE AKTION"
        badge_color = COLORS["red_text"] if self.plan.destructive else COLORS["amber"]

        header = PageHeader(badge_text, self.plan.title, self.plan.description)
        header.eyebrow_lbl.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 700; color: {badge_color};"
        )
        layout.addWidget(header)

        # Pre-Flight & Fingerprints Card
        pf_state = "BESTANDEN" if self.plan.preflight.passed else "FEHLGESCHLAGEN"
        pf_card = BentoCard(
            "// PRE-FLIGHT & IDENTIFIKATION",
            f"Prüfbericht ({pf_state})",
        )
        pf_card.title_lbl.setStyleSheet(
            f"font-size: 15px; font-weight: 700; color: {COLORS['green'] if self.plan.preflight.passed else COLORS['red_text']};"
        )

        details: list[str] = []
        if self.plan.source_fingerprints:
            details.append("Quellgerät(e):")
            for fp in self.plan.source_fingerprints:
                details.append(f"  • {fp.summary_line()}")
        if self.plan.target_fingerprints:
            details.append("Zielgerät(e):")
            for fp in self.plan.target_fingerprints:
                details.append(f"  • {fp.summary_line()}")
        if self.plan.preflight.required_bytes is not None:
            details.append(
                f"Speicherbedarf: {format_bytes(self.plan.preflight.required_bytes)} "
                f"(Verfügbar: {format_bytes(self.plan.preflight.available_bytes)})"
            )
        if self.plan.preflight.dry_run_summary:
            dr = self.plan.preflight.dry_run_summary
            details.append(
                f"Dry-Run: {dr.get('transferred_files', 0)} Dateien zu übertragen "
                f"({format_bytes(dr.get('total_transferred_bytes', 0))}), "
                f"Gesamt: {dr.get('total_files', 0)} Dateien."
            )
        for issue in self.plan.preflight.issues:
            details.append(f"[{issue.severity.value.upper()}] {issue.message}")

        pf_view = QPlainTextEdit("\n".join(details) or "Keine Pre-Flight-Warnungen.")
        pf_view.setReadOnly(True)
        pf_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # Source and target identity must be readable without scrolling - that is what the user confirms
        pf_view.setFixedHeight(min(300, 34 + 19 * max(3, len(details))))
        pf_view.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: {COLORS['text']};"
        )
        pf_card.body_layout.addWidget(pf_view)
        layout.addWidget(pf_card)

        # Planned Commands Card
        cmd_card = BentoCard("// GEPLANTE SYSTEMBEFEHLE")
        cmd_view = QPlainTextEdit("\n".join(self.plan.commands_preview))
        cmd_view.setReadOnly(True)
        cmd_view.setMaximumHeight(105)
        cmd_view.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: {COLORS['cyan']};"
        )
        cmd_card.body_layout.addWidget(cmd_view)
        layout.addWidget(cmd_card)

        # Double confirmation for destructive block operations / wipe
        self.confirm_input: QLineEdit | None = None
        if self.plan.requires_double_confirm:
            warn_card = BentoCard("// DOPPELTE BESTÄTIGUNG ERFORDERLICH")
            warn_card.setObjectName("SafetyCard")
            warn_card.setProperty("destructive", "true")
            warn_lbl = QLabel(
                "Diese Aktion überschreibt Daten unwiderruflich. Tippe exakt 'LOESCHEN' zur Freigabe:"
            )
            warn_lbl.setWordWrap(True)
            warn_lbl.setStyleSheet(f"color: {COLORS['red_text']}; font-weight: 600;")
            warn_card.body_layout.addWidget(warn_lbl)
            self.confirm_input = QLineEdit()
            self.confirm_input.setPlaceholderText("LOESCHEN")
            self.confirm_input.textChanged.connect(self._update_approve_enabled)
            warn_card.body_layout.addWidget(self.confirm_input)
            layout.addWidget(warn_card)

        # Action row
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        cancel_btn = QPushButton("Abbrechen")
        cancel_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        cancel_btn.clicked.connect(self.reject)
        # Enter must never trigger a destructive action by accident
        cancel_btn.setDefault(True)

        self.approve_btn = QPushButton("Freigeben && Ausführen")
        self.approve_btn.setProperty("variant", "danger" if self.plan.destructive else "primary")
        self.approve_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.approve_btn.setAutoDefault(False)
        self.approve_btn.clicked.connect(self._on_approve)

        btn_row.addStretch()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.approve_btn)
        layout.addLayout(btn_row)

        self._update_approve_enabled()

    def _update_approve_enabled(self) -> None:
        can_approve = self.plan.preflight.passed
        if self.confirm_input is not None:
            can_approve = can_approve and (self.confirm_input.text().strip() == "LOESCHEN")
        self.approve_btn.setEnabled(can_approve)

    def reject(self) -> None:
        # Also reached via Esc and the window close button: an unanswered plan must not stay approvable.
        if self._reject_on_close and self.approval_token is None:
            self.safety_gate.reject(self.plan.plan_id)
        super().reject()

    def _on_approve(self) -> None:
        try:
            self.approval_token = self.safety_gate.approve(self.plan.plan_id, approved_by="gui-user")
        except SafetyGateError as exc:  # expired or already executed plan
            QMessageBox.warning(self, "Freigabe nicht möglich", str(exc))
            super().reject()
            return
        self.accept()
