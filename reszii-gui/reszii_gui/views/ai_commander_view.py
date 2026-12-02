"""AI Rescue Commander view: haZii-styled natural-language rescue control with inline Safety Gate cards."""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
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
from reszii_agent import AgentTurnResult, RescueAgent
from reszii_core import ActionPlan

from ..safety_dialog import SafetyGateDialog
from ..theme import COLORS
from ..widgets import BentoCard, PageHeader, StatusPill
from ..workers import CallableWorker, JobExecutionWorker, write_job_running


class SafetyApprovalCard(QFrame):
    """Inline haZii Safety Gate card inside AI Rescue Commander."""

    approved_and_done = Signal(str, object)  # (plan_id, JobResult)
    rejected = Signal(str)

    def __init__(self, agent: RescueAgent, plan: ActionPlan, parent=None, *, is_dry_run=lambda: False) -> None:
        super().__init__(parent)
        self.agent = agent
        self.plan = plan
        self._is_dry_run = is_dry_run
        self._worker: JobExecutionWorker | None = None
        self.setObjectName("SafetyCard")
        self.setProperty("destructive", "true" if plan.destructive else "false")
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        kind = "DESTRUKTIV" if self.plan.destructive else "SCHREIBEND"
        badge_col = COLORS["red_text"] if self.plan.destructive else COLORS["amber"]

        header = QLabel(f"// SAFETY GATE · {kind} · {self.plan.plan_id}")
        header.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; color: {badge_col};"
        )
        layout.addWidget(header)

        title = QLabel(self.plan.title)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setObjectName("CardTitle")
        layout.addWidget(title)

        desc = QLabel(self.plan.description)
        desc.setTextFormat(Qt.TextFormat.PlainText)
        desc.setWordWrap(True)
        desc.setObjectName("PageLead")
        layout.addWidget(desc)

        if self.plan.commands_preview:
            cmd_lbl = QLabel("$ " + " && ".join(self.plan.commands_preview))
            cmd_lbl.setTextFormat(Qt.TextFormat.PlainText)
            cmd_lbl.setWordWrap(True)
            cmd_lbl.setStyleSheet(
                f"font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: {COLORS['cyan']}; "
                f"background-color: {COLORS['bg_darker']}; padding: 8px 10px; border-radius: 8px;"
            )
            layout.addWidget(cmd_lbl)

        pf_col = COLORS["green"] if self.plan.preflight.passed else COLORS["red_text"]
        self.status_lbl = QLabel(
            "Pre-Flight: BESTANDEN" if self.plan.preflight.passed else "Pre-Flight: FEHLGESCHLAGEN"
        )
        self.status_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11px; color: {pf_col};"
        )
        layout.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_approve = QPushButton("Details && Freigeben")
        self.btn_approve.setProperty("variant", "danger" if self.plan.destructive else "primary")
        self.btn_approve.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_approve.clicked.connect(self._on_open_gate)

        self.btn_reject = QPushButton("Ablehnen")
        self.btn_reject.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_reject.clicked.connect(self._on_reject)

        btn_row.addWidget(self.btn_approve)
        btn_row.addWidget(self.btn_reject)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    def _on_open_gate(self) -> None:
        if self._is_dry_run():
            self.status_lbl.setText("Testmodus aktiv: Plan wird nur angezeigt, nicht ausgeführt.")
            return
        if write_job_running():
            self.status_lbl.setText("Es läuft bereits eine schreibende Aufgabe - bitte warten.")
            return
        dlg = SafetyGateDialog(self.agent.engine.safety_gate, self.plan, parent=self, reject_on_close=False)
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
            self._worker.failed.connect(self._on_failed)
            self._worker.start()

    def _on_failed(self, err: str) -> None:
        first = err.splitlines()[0]
        self.status_lbl.setText(f"Fehler: {first}")
        self.agent.record_plan_outcome(self.plan, f"Ausführung fehlgeschlagen: {first}")

    def _on_finished(self, res) -> None:
        self.status_lbl.setText(f"{'Erfolgreich' if res.success else 'Fehlgeschlagen'}: {res.summary}")
        # The model only saw the plan: tell it what really happened so the next answer is not a guess.
        self.agent.record_plan_outcome(
            self.plan,
            f"vom Benutzer freigegeben und ausgeführt - {'Erfolg' if res.success else 'FEHLGESCHLAGEN'}: {res.summary}"
            + (f" ({res.error_message})" if res.error_message else ""),
        )
        self.approved_and_done.emit(self.plan.plan_id, res)

    def _on_reject(self) -> None:
        self.agent.engine.safety_gate.reject(self.plan.plan_id)
        self.btn_approve.setEnabled(False)
        self.btn_reject.setEnabled(False)
        self.status_lbl.setText("Vom Benutzer abgelehnt.")
        self.agent.record_plan_outcome(self.plan, "vom Benutzer abgelehnt, nichts wurde ausgeführt.")
        self.rejected.emit(self.plan.plan_id)


class AICommanderView(QWidget):
    """Natural-language AI Rescue Commander chat & Safety Gate workspace in haZii aesthetic."""

    request_open_login = Signal()
    log_message = Signal(str, str)

    QUICK_PROMPTS: tuple[tuple[str, str], ...] = (
        (
            "Datenträger prüfen",
            "Prüfe alle Datenträger und zeige Modell, Seriennummer, Größe und Partitionen.",
        ),
        (
            "SMART + rsync Plan",
            "Prüfe die SSD auf SMART-Fehler und erstelle einen inkrementellen rsync-Plan für /home auf mein NAS.",
        ),
        (
            "Bootloader & UEFI",
            "Analysiere UEFI/BIOS, efibootmgr und Bootloader auf Fehler.",
        ),
    )

    def __init__(self, agent: RescueAgent, parent=None) -> None:
        super().__init__(parent)
        self.agent = agent
        self._chat_worker: CallableWorker | None = None
        self._dry_run_forced = False
        self._build_ui()

    def set_dry_run_mode(self, enabled: bool) -> None:
        self._dry_run_forced = enabled

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 16)
        root.setSpacing(12)

        header = PageHeader(
            "// INTELLIGENZ",
            "AI Rescue Commander",
            "Steuere Diagnose, rsync-Backups und Clonezilla per natürlicher Sprache — Schreibzugriffe immer über das Safety-Gate.",
        )
        self.provider_pill = StatusPill("OFFLINE-MODUS", variant="amber", show_dot=True)
        btn_login = QPushButton("Claude verbinden")
        btn_login.setProperty("variant", "chip")
        btn_login.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_login.clicked.connect(self.request_open_login.emit)

        btn_reset = QPushButton("Neuer Chat")
        btn_reset.setProperty("variant", "chip")
        btn_reset.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_reset.clicked.connect(self._reset_chat)

        header.add_action(self.provider_pill)
        header.add_action(btn_login)
        header.add_action(btn_reset)
        root.addWidget(header)

        # Quick-prompt chip bar
        chips = QHBoxLayout()
        chips.setSpacing(8)
        lbl_q = QLabel("// VORLAGEN:")
        lbl_q.setObjectName("Eyebrow")
        chips.addWidget(lbl_q)
        for label, prompt_text in self.QUICK_PROMPTS:
            btn = QPushButton(label.replace("&", "&&"))
            btn.setProperty("variant", "chip")
            btn.setToolTip(prompt_text)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _=False, p=prompt_text: self._send_prompt(p))
            chips.addWidget(btn)
        chips.addStretch()
        root.addLayout(chips)

        # Chat transcript inside BentoCard
        chat_card = BentoCard("// KONVERSATION")
        chat_card.root_layout.setContentsMargins(14, 12, 14, 14)

        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(True)
        self.transcript.setStyleSheet(
            f"QTextBrowser {{ background-color: {COLORS['bg_darker']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 10px; padding: 12px; font-size: 13px; color: {COLORS['text']}; }}"
        )
        chat_card.body_layout.addWidget(self.transcript, 1)

        # Pending Safety Gate cards container
        self.cards_scroll = QScrollArea()
        self.cards_scroll.setObjectName("CardsScroll")
        self.cards_scroll.setWidgetResizable(True)
        self.cards_scroll.setMaximumHeight(210)
        self.cards_container = QWidget()
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(0, 4, 0, 0)
        self.cards_layout.setSpacing(8)
        self.cards_layout.addStretch()
        self.cards_scroll.setWidget(self.cards_container)
        self.cards_scroll.setVisible(False)
        chat_card.body_layout.addWidget(self.cards_scroll)

        # Input row
        in_row = QHBoxLayout()
        in_row.setSpacing(10)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText(
            "z. B.: Prüfe /dev/nvme0n1 auf SMART-Fehler und erstelle einen rsync-Plan für /home…"
        )
        self.input_edit.returnPressed.connect(self._on_send_clicked)
        self.btn_send = QPushButton("Senden")
        self.btn_send.setProperty("variant", "primary")
        self.btn_send.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_send.clicked.connect(self._on_send_clicked)

        in_row.addWidget(self.input_edit, 1)
        in_row.addWidget(self.btn_send)
        chat_card.body_layout.addLayout(in_row)

        root.addWidget(chat_card, 1)

        self._render_welcome()
        self.refresh_provider_badge()

    def _render_welcome(self) -> None:
        self.transcript.setHtml(
            f"<div style='color:{COLORS['text_dim']}; font-size:12.5px; line-height:1.5;'>"
            f"<span style='color:{COLORS['cyan']}; font-family:JetBrains Mono, monospace; font-weight:700;'>"
            f"// RESZII RESCUE AGENT BEREIT</span><br>"
            f"Read-Only-Diagnose (<code>lsblk</code>, <code>smartctl</code>, <code>efibootmgr</code>) "
            f"läuft automatisch. Jeder Schreibzugriff (<code>rsync</code>, <code>ocs-sr</code>, "
            f"<code>grub-install</code>, <code>nwipe</code>) erstellt einen überprüfbaren Safety-Gate-Plan.<br>"
            f"<span style='color:{COLORS['text_faint']};'>Tipp: Im Terminal stehen dir zusätzlich die nativen CLIs "
            f"<code>claude</code> (Claude-Account) und <code>agy</code> (Antigravity / Google-Account) inkl. ResZii-MCP bereit.</span>"
            f"</div>"
        )

    def refresh_provider_badge(self) -> None:
        if self.agent.provider is None:
            self.provider_pill.setProperty("pill", "amber")
            self.provider_pill.set_text("OFFLINE-MODUS")
            self.provider_pill.label.setStyleSheet(
                f"font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; color: {COLORS['amber']};"
            )
            if self.provider_pill._dot:
                self.provider_pill._dot.set_color(COLORS["amber"])
        else:
            self.provider_pill.setProperty("pill", "green")
            self.provider_pill.set_text(
                f"{self.agent.provider.provider_name.upper()} · {self.agent.provider.model}"
            )
            self.provider_pill.label.setStyleSheet(
                f"font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; color: {COLORS['green']};"
            )
            if self.provider_pill._dot:
                self.provider_pill._dot.set_color(COLORS["green"])
        self.provider_pill.style().unpolish(self.provider_pill)
        self.provider_pill.style().polish(self.provider_pill)

    def _append_html(self, html: str) -> None:
        self.transcript.append(html)

    def _reset_chat(self) -> None:
        if (self._chat_worker and self._chat_worker.isRunning()) or write_job_running():
            # The running turn/job still writes into the history that would be replaced.
            QMessageBox.information(self, "Bitte warten", "Es läuft noch eine Anfrage oder ein Job.")
            return
        self.agent.reset_conversation()
        self._clear_cards()
        self._render_welcome()
        self.log_message.emit("AI Rescue Commander Konversation zurückgesetzt.", "info")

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
        self._append_html(
            f"<p style='margin-top:10px;'><span style='color:{COLORS['cyan']}; "
            f"font-family:JetBrains Mono, monospace; font-weight:700;'>DU &gt;</span> "
            f"<span style='color:{COLORS['text_bright']};'>{escape(text)}</span></p>"
        )
        self.btn_send.setEnabled(False)
        self.input_edit.setEnabled(False)
        self.log_message.emit(f"AI Commander Anfrage gesendet ({len(text)} Zeichen).", "info")

        self._chat_worker = CallableWorker(self.agent.chat, text)
        self._chat_worker.finished_ok.connect(self._on_turn_done)
        self._chat_worker.failed.connect(self._on_turn_failed)
        self._chat_worker.start()

    def _on_turn_done(self, turn: AgentTurnResult) -> None:
        self.btn_send.setEnabled(True)
        self.input_edit.setEnabled(True)

        for rec in turn.tool_records:
            badge_color = COLORS["green"] if rec.category == "read_only" else COLORS["amber"]
            self._append_html(
                f"<p style='color:{badge_color}; font-family:JetBrains Mono, monospace; font-size:11.5px; margin:2px 0;'>"
                f"[{escape(rec.category.upper())}] {escape(rec.tool_name)}({escape(str(rec.arguments))})</p>"
            )
            self.log_message.emit(f"AI-Tool ausgeführt: {rec.tool_name} ({rec.category})", "ok")

        safe_reply = escape(turn.reply).replace("\n", "<br>")
        self._append_html(
            f"<p style='margin-top:6px;'><span style='color:{COLORS['text_bright']}; "
            f"font-family:JetBrains Mono, monospace; font-weight:700;'>RESZII &gt;</span> "
            f"<span style='color:{COLORS['text']};'>{safe_reply}</span></p>"
        )

        if turn.pending_plans:
            self.cards_scroll.setVisible(True)
            for plan in turn.pending_plans:
                card = SafetyApprovalCard(self.agent, plan, parent=self, is_dry_run=lambda: self._dry_run_forced)
                card.approved_and_done.connect(
                    lambda pid, res: (
                        self._append_html(
                            f"<p style='color:{COLORS['green']}; font-family:JetBrains Mono, monospace;'>"
                            f"<b>[SAFETY GATE {escape(pid)}]</b> {escape(res.summary)}</p>"
                        ),
                        self.log_message.emit(f"Safety-Gate {pid}: {res.summary}", "ok" if res.success else "err"),
                    )
                )
                self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
                self.log_message.emit(f"Safety-Gate-Plan erstellt: {plan.title} ({plan.plan_id})", "warn")

    def _on_turn_failed(self, err: str) -> None:
        self.btn_send.setEnabled(True)
        self.input_edit.setEnabled(True)
        first = err.splitlines()[0]
        self.log_message.emit(f"AI Commander Fehler: {first}", "err")
        QMessageBox.critical(self, "AI Commander Fehler", first)
        self._append_html(
            f"<p style='color:{COLORS['red_text']}; font-family:JetBrains Mono, monospace;'>"
            f"<b>[FEHLER]</b> {escape(first)}</p>"
        )
