"""AI Rescue Commander view: natural-language rescue control with inline 1-click Safety Gate cards."""

from __future__ import annotations

from aicilla_agent import AgentTurnResult, RescueAgent
from aicilla_core import ActionPlan
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..safety_dialog import SafetyGateDialog
from ..workers import CallableWorker, JobExecutionWorker


class SafetyApprovalCard(QFrame):
    """Inline card inside AI Rescue Commander allowing 1-click inspection/approval of an AI ActionPlan."""

    approved_and_done = Signal(str, object)  # (plan_id, JobResult)
    rejected = Signal(str)

    def __init__(self, agent: RescueAgent, plan: ActionPlan, parent=None) -> None:
        super().__init__(parent)
        self.agent = agent
        self.plan = plan
        self._worker: JobExecutionWorker | None = None
        self.setObjectName("SafetyCard")
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        kind = "DESTRUKTIV" if self.plan.destructive else "SCHREIBEND"
        header = QLabel(f"SAFETY GATE [{kind}]: {self.plan.title} ({self.plan.plan_id})")
        header.setStyleSheet("font-weight: 700; color: #fbbf24;")
        layout.addWidget(header)

        desc = QLabel(self.plan.description)
        desc.setWordWrap(True)
        layout.addWidget(desc)

        if self.plan.commands_preview:
            cmd_lbl = QLabel("$ " + " && ".join(self.plan.commands_preview))
            cmd_lbl.setWordWrap(True)
            cmd_lbl.setStyleSheet("font-family: monospace; color: #93c5fd;")
            layout.addWidget(cmd_lbl)

        self.status_lbl = QLabel(
            "Pre-Flight: BESTANDEN" if self.plan.preflight.passed else "Pre-Flight: FEHLGESCHLAGEN"
        )
        layout.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        self.btn_approve = QPushButton("Details & Freigeben")
        self.btn_approve.setProperty("variant", "success" if not self.plan.destructive else "danger")
        self.btn_approve.clicked.connect(self._on_open_gate)

        self.btn_reject = QPushButton("Ablehnen")
        self.btn_reject.clicked.connect(self._on_reject)

        btn_row.addWidget(self.btn_approve)
        btn_row.addWidget(self.btn_reject)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    def _on_open_gate(self) -> None:
        dlg = SafetyGateDialog(self.agent.engine.safety_gate, self.plan, parent=self)
        if dlg.exec() and dlg.approval_token:
            token = dlg.approval_token
            secret_pw: str | None = None
            needs_secret = (
                self.plan.action_type == "mount_targets"
                and (
                    (self.plan.parameters.get("protocol") == "smb" and self.plan.parameters.get("username"))
                    or self.plan.parameters.get("protocol") == "luks"
                )
            ) or (
                self.plan.action_type == "reset_password"
                and self.plan.parameters.get("os_type") == "linux"
            )
            if needs_secret:
                pw, ok = QInputDialog.getText(
                    self,
                    "Passwort / Passphrase erforderlich",
                    "Bitte geheimes Passwort / LUKS-Passphrase eingeben (wird nicht im Chat gespeichert):",
                    QLineEdit.EchoMode.Password,
                )
                if not ok:
                    self.status_lbl.setText("Passwort-Eingabe abgebrochen.")
                    return
                secret_pw = pw

            self.btn_approve.setEnabled(False)
            self.btn_reject.setEnabled(False)
            self.status_lbl.setText("Wird ausgeführt…")
            self._worker = JobExecutionWorker(
                lambda **kw: self.agent.registry.execute_approved_plan(
                    self.plan.plan_id,
                    token,
                    secret_password=secret_pw,
                    **kw,
                )
            )
            self._worker.progress.connect(
                lambda ev: self.status_lbl.setText(f"Fortschritt: {ev.percent:.1f}% ({ev.message})")
            )
            self._worker.finished_job.connect(self._on_finished)
            self._worker.failed.connect(lambda err: self.status_lbl.setText(f"Fehler: {err.splitlines()[0]}"))
            self._worker.start()

    def _on_finished(self, res) -> None:
        self.status_lbl.setText(f"{'Erfolgreich' if res.success else 'Fehlgeschlagen'}: {res.summary}")
        self.approved_and_done.emit(self.plan.plan_id, res)

    def _on_reject(self) -> None:
        self.agent.engine.safety_gate.reject(self.plan.plan_id)
        self.btn_approve.setEnabled(False)
        self.btn_reject.setEnabled(False)
        self.status_lbl.setText("Vom Benutzer abgelehnt.")
        self.rejected.emit(self.plan.plan_id)


class AICommanderView(QWidget):
    """Natural-language AI Rescue Commander chat & Safety Gate panel."""

    request_open_login = Signal()

    QUICK_PROMPTS: tuple[str, ...] = (
        "Prüfe alle Datenträger und zeige Modell, Seriennummer, Größe und Partitionen.",
        "Prüfe die SSD auf SMART-Fehler und sichere /home per rsync inkrementell auf mein NAS.",
        "Analysiere UEFI/BIOS, efibootmgr und Bootloader auf Fehler.",
    )

    def __init__(self, agent: RescueAgent, parent=None) -> None:
        super().__init__(parent)
        self.agent = agent
        self._chat_worker: CallableWorker | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("AI Rescue Commander")
        title.setObjectName("SectionTitle")
        self.lbl_provider = QLabel()
        self.btn_login = QPushButton("Provider / Login")
        self.btn_login.clicked.connect(self.request_open_login.emit)
        btn_reset = QPushButton("Neuer Chat")
        btn_reset.clicked.connect(self._reset_chat)

        top.addWidget(title)
        top.addStretch()
        top.addWidget(self.lbl_provider)
        top.addWidget(self.btn_login)
        top.addWidget(btn_reset)
        root.addLayout(top)

        # Quick action chips
        chips = QHBoxLayout()
        for prompt_text in self.QUICK_PROMPTS:
            short = prompt_text if len(prompt_text) <= 44 else prompt_text[:41] + "…"
            btn = QPushButton(short)
            btn.setToolTip(prompt_text)
            btn.clicked.connect(lambda _=False, p=prompt_text: self._send_prompt(p))
            chips.addWidget(btn)
        root.addLayout(chips)

        # Chat transcript
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(True)
        root.addWidget(self.transcript, 3)

        # Pending Safety Gate cards container
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setMaximumHeight(220)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.addStretch()
        self.cards_scroll.setWidget(self.cards_container)
        self.cards_scroll.setVisible(False)
        root.addWidget(self.cards_scroll, 1)

        # Input bar
        in_row = QHBoxLayout()
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText(
            "z. B.: Prüfe /dev/nvme0n1 auf SMART-Fehler und erstelle einen rsync-Plan für /home…"
        )
        self.input_edit.returnPressed.connect(self._on_send_clicked)
        self.btn_send = QPushButton("Senden")
        self.btn_send.setProperty("variant", "primary")
        self.btn_send.clicked.connect(self._on_send_clicked)
        in_row.addWidget(self.input_edit, 1)
        in_row.addWidget(self.btn_send)
        root.addLayout(in_row)

        self.refresh_provider_badge()

    def refresh_provider_badge(self) -> None:
        if self.agent.provider is None:
            self.lbl_provider.setText("Status: Offline-Modus (kein KI-Provider)")
            self.lbl_provider.setStyleSheet("color: #f59e0b; font-weight: 600;")
        else:
            self.lbl_provider.setText(
                f"KI aktiv: {self.agent.provider.provider_name} ({self.agent.provider.model})"
            )
            self.lbl_provider.setStyleSheet("color: #22c55e; font-weight: 600;")

    def _append_html(self, html: str) -> None:
        self.transcript.append(html)

    def _reset_chat(self) -> None:
        self.agent.reset_conversation()
        self.transcript.clear()
        self._clear_cards()

    def _clear_cards(self) -> None:
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.cards_scroll.setVisible(False)

    def _on_send_clicked(self) -> None:
        text = self.input_edit.text().strip()
        if text:
            self.input_edit.clear()
            self._send_prompt(text)

    def _send_prompt(self, text: str) -> None:
        if self._chat_worker and self._chat_worker.isRunning():
            return
        self._append_html(f"<p><b style='color:#38bdf8;'>Du:</b> {text}</p>")
        self.btn_send.setEnabled(False)
        self.input_edit.setEnabled(False)

        self._chat_worker = CallableWorker(self.agent.chat, text)
        self._chat_worker.finished_ok.connect(self._on_turn_done)
        self._chat_worker.failed.connect(self._on_turn_failed)
        self._chat_worker.start()

    def _on_turn_done(self, turn: AgentTurnResult) -> None:
        self.btn_send.setEnabled(True)
        self.input_edit.setEnabled(True)

        for rec in turn.tool_records:
            badge_color = "#22c55e" if rec.category == "read_only" else "#f59e0b"
            self._append_html(
                f"<p style='color:{badge_color}; font-family:monospace; font-size:12px;'>"
                f"[{rec.category.upper()}] {rec.tool_name}({rec.arguments})</p>"
            )

        safe_reply = turn.reply.replace("\n", "<br>")
        self._append_html(f"<p><b style='color:#a78bfa;'>AI-Cilla:</b> {safe_reply}</p>")

        if turn.pending_plans:
            self.cards_scroll.setVisible(True)
            for plan in turn.pending_plans:
                card = SafetyApprovalCard(self.agent, plan, parent=self)
                card.approved_and_done.connect(
                    lambda pid, res: self._append_html(
                        f"<p style='color:#22c55e;'><b>Safety Gate ({pid}) ausgeführt:</b> {res.summary}</p>"
                    )
                )
                self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)

    def _on_turn_failed(self, err: str) -> None:
        self.btn_send.setEnabled(True)
        self.input_edit.setEnabled(True)
        QMessageBox.critical(self, "AI Commander Fehler", err.splitlines()[0])
        self._append_html(f"<p style='color:#f87171;'><b>Fehler:</b> {err.splitlines()[0]}</p>")
