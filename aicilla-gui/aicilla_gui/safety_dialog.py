"""1-Click Safety Gate confirmation modal displaying fingerprints, Pre-Flight report, and commands."""

from __future__ import annotations

from aicilla_core import ActionPlan, SafetyGate, format_bytes
from PySide6.QtWidgets import (
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)


class SafetyGateDialog(QDialog):
    """Explicit confirmation dialog required before executing any write or destructive ActionPlan."""

    def __init__(self, safety_gate: SafetyGate, plan: ActionPlan, parent=None) -> None:
        super().__init__(parent)
        self.safety_gate = safety_gate
        self.plan = plan
        self.approval_token: str | None = None

        self.setWindowTitle(f"Safety Gate – {plan.title}")
        self.setMinimumWidth(680)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        badge_color = "#dc2626" if self.plan.destructive else "#d97706"
        badge_text = "DESTRUKTIVE AKTION" if self.plan.destructive else "SCHREIBENDE AKTION"
        title = QLabel(f"[{badge_text}]  {self.plan.title}")
        title.setStyleSheet(f"font-size: 16px; font-weight: 700; color: {badge_color};")
        layout.addWidget(title)

        desc = QLabel(self.plan.description)
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Fingerprints & Pre-Flight summary
        pf_box = QGroupBox(
            "Pre-Flight-Prüfung & Geräte-Identifikation "
            + ("(BESTANDEN)" if self.plan.preflight.passed else "(FEHLGESCHLAGEN)")
        )
        pf_layout = QVBoxLayout(pf_box)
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
        pf_view.setMaximumHeight(160)
        pf_layout.addWidget(pf_view)
        layout.addWidget(pf_box)

        # Command preview
        cmd_box = QGroupBox("Geplante Systembefehle")
        cmd_layout = QVBoxLayout(cmd_box)
        cmd_view = QPlainTextEdit("\n".join(self.plan.commands_preview))
        cmd_view.setReadOnly(True)
        cmd_view.setMaximumHeight(110)
        cmd_view.setStyleSheet("font-family: 'JetBrains Mono', 'DejaVu Sans Mono', monospace;")
        cmd_layout.addWidget(cmd_view)
        layout.addWidget(cmd_box)

        # Double confirmation for destructive block operations / wipe
        self.confirm_input: QLineEdit | None = None
        if self.plan.requires_double_confirm:
            warn = QLabel("WARNUNG: Diese Aktion überschreibt Daten unwiderruflich. Tippe 'LOESCHEN' zur Bestätigung:")
            warn.setStyleSheet("color: #f87171; font-weight: 700;")
            layout.addWidget(warn)
            self.confirm_input = QLineEdit()
            self.confirm_input.setPlaceholderText("LOESCHEN")
            self.confirm_input.textChanged.connect(self._update_approve_enabled)
            layout.addWidget(self.confirm_input)

        # Actions
        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("Abbrechen")
        cancel_btn.clicked.connect(self._on_reject)

        self.approve_btn = QPushButton("Freigeben & Ausführen")
        self.approve_btn.setProperty("variant", "danger" if self.plan.destructive else "success")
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

    def _on_reject(self) -> None:
        self.safety_gate.reject(self.plan.plan_id)
        self.reject()

    def _on_approve(self) -> None:
        self.approval_token = self.safety_gate.approve(self.plan.plan_id, approved_by="gui-user")
        self.accept()
