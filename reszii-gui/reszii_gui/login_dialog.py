"""Optional Claude Login Dialog in haZii aesthetic (Claude Account CLI primary, optional API-Key, 100% skippable)."""

from __future__ import annotations

import os
import shutil
import subprocess

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)
from reszii_auth import (
    DEFAULT_API_BASE_URL,
    DEFAULT_API_MODEL,
    AuthProfile,
    AuthStore,
    is_claude_cli_available,
    normalize_base_url,
)

from .theme import COLORS
from .widgets import BentoCard, PageHeader


def _launch_claude_browser_login() -> bool:
    """Launch interactive `claude auth login` in xfce4-terminal as desktop user `reszii`."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        return False

    term = shutil.which("xfce4-terminal")
    shell_cmd = (
        f"{claude_bin} auth login; echo; "
        "echo 'Anmeldung abgeschlossen — du kannst dieses Fenster jetzt schließen.'; "
        "read -rp 'Enter zum Schliessen...'"
    )
    if term:
        cmd = [term, "--title=Claude-Account Anmeldung — ResZii", "-x", "bash", "-lc", shell_cmd]
    else:
        cmd = [claude_bin, "auth", "login"]

    if getattr(os, "geteuid", lambda: -1)() == 0 and shutil.which("sudo"):
        try:
            import pwd  # noqa: PLC0415

            pwd.getpwnam("reszii")
            display = os.environ.get("DISPLAY", ":0")
            xauth = os.environ.get("XAUTHORITY", "/home/reszii/.Xauthority")
            cmd = ["sudo", "-u", "reszii", "-H", "env", f"DISPLAY={display}", f"XAUTHORITY={xauth}", *cmd]
        except (ImportError, KeyError):
            pass

    subprocess.Popen(cmd)
    return True


class LoginDialog(QDialog):
    """Lean Claude-only connection dialog: Claude Account (CLI) or optional Anthropic API-Key."""

    def __init__(self, store: AuthStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        # Only the saved profile: an API key from the environment must not be written to disk on "Speichern".
        self.profile: AuthProfile = store.load(include_env=False)

        self.setObjectName("HaziiDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("ResZii – Claude Anmeldung (Optional)")
        self.setMinimumWidth(610)
        self._build_ui()
        self._load_existing()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        persist_text = (
            f"Persistenz aktiv: Profil wird verschlüsselt unter {self.store.config_dir} gespeichert."
            if self.store.is_persistent
            else "Live-RAM-Modus: Anmeldung gilt nur für diese Sitzung im Arbeitsspeicher."
        )

        header = PageHeader(
            "// CLAUDE · OPTIONAL",
            "ResZii mit Claude verbinden",
            "Jederzeit überspringbar — alle Backup-, rsync-, Clonezilla- und Rettungsfunktionen laufen 100 % offline.",
        )
        root.addWidget(header)

        persist_lbl = QLabel(persist_text)
        persist_lbl.setWordWrap(True)
        persist_lbl.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11px; "
            f"color: {COLORS['green'] if self.store.is_persistent else COLORS['cyan']}; "
            f"background-color: {COLORS['bg_card']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 10px; padding: 8px 12px;"
        )
        root.addWidget(persist_lbl)

        form_card = BentoCard("// ANMELDEMODUS", "Claude-Account (Empfohlen) oder API-Key")
        form = QFormLayout()
        form.setSpacing(10)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem(
            "Claude-Account via CLI (Empfohlen · kein API-Key)",
            "claude_cli",
        )
        self.provider_combo.addItem(
            "Anthropic Claude API-Key (optional · sk-ant-...)",
            "anthropic_key",
        )
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("Modus:", self.provider_combo)

        # Claude Account helper box + 1-click browser sign-in button
        cli_ok = is_claude_cli_available()
        self.account_hint = QLabel(
            "Nutzt dein normales Claude Pro/Max Abo direkt über die installierte Claude Code CLI.\n"
            "Klicke auf 'Im Browser anmelden', bestätige in Chromium und klicke dann auf 'Speichern & Verbinden'."
            if cli_ok
            else "Hinweis: Die lokale `claude` CLI ist erst im gebooteten ResZii Live-OS installiert."
        )
        self.account_hint.setWordWrap(True)
        self.account_hint.setObjectName("HintLabel")
        form.addRow("", self.account_hint)

        self.account_login_label = QLabel("Browser-Login:")
        self.btn_browser_login = QPushButton("Im Browser anmelden (claude auth login)")
        self.btn_browser_login.setProperty("variant", "chip-primary")
        self.btn_browser_login.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_browser_login.clicked.connect(self._start_browser_login)
        form.addRow(self.account_login_label, self.btn_browser_login)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(["sonnet", "opus", "haiku", DEFAULT_API_MODEL])
        form.addRow("Modell:", self.model_combo)

        self.api_key_label = QLabel("API-Key:")
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("sk-ant-...")
        form.addRow(self.api_key_label, self.api_key_edit)

        self.base_url_label = QLabel("Base-URL:")
        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText(DEFAULT_API_BASE_URL)
        form.addRow(self.base_url_label, self.base_url_edit)

        form_card.body_layout.addLayout(form)
        root.addWidget(form_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.skip_btn = QPushButton("Überspringen (Offline)")
        self.skip_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.skip_btn.clicked.connect(self._on_skip_offline)

        self.logout_btn = QPushButton("Abmelden")
        self.logout_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.logout_btn.clicked.connect(self._on_logout)

        self.save_btn = QPushButton("Speichern && Verbinden")
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.save_btn.clicked.connect(self._on_save)

        btn_row.addWidget(self.skip_btn)
        btn_row.addWidget(self.logout_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

    def _load_existing(self) -> None:
        if self.profile.provider == "anthropic":
            self.provider_combo.setCurrentIndex(1)
        else:
            self.provider_combo.setCurrentIndex(0)

        self._on_provider_changed()
        if self.profile.model:
            self.model_combo.setCurrentText(self.profile.model)
        if self.profile.base_url:
            self.base_url_edit.setText(self.profile.base_url)
        if self.profile.api_key:
            self.api_key_edit.setText(self.profile.api_key)

    def _on_provider_changed(self) -> None:
        mode = self.provider_combo.currentData()
        is_cli = mode == "claude_cli"

        self.account_hint.setVisible(is_cli)
        self.account_login_label.setVisible(is_cli)
        self.btn_browser_login.setVisible(is_cli)

        self.api_key_label.setVisible(not is_cli)
        self.api_key_edit.setVisible(not is_cli)
        self.base_url_label.setVisible(not is_cli)
        self.base_url_edit.setVisible(not is_cli)

        if is_cli:
            if self.model_combo.currentText() in {"", DEFAULT_API_MODEL}:
                self.model_combo.setCurrentText("sonnet")
        else:
            if not self.base_url_edit.text().strip():
                self.base_url_edit.setText(DEFAULT_API_BASE_URL)
            if self.model_combo.currentText() in {"", "sonnet", "opus", "haiku"}:
                self.model_combo.setCurrentText(DEFAULT_API_MODEL)

    def _start_browser_login(self) -> None:
        if _launch_claude_browser_login():
            QMessageBox.information(
                self,
                "Claude-Account Anmeldung gestartet",
                "Das Anmelde-Terminal (`claude auth login`) wurde geöffnet.\n\n"
                "Melde dich im Browser bei claude.ai an und klicke anschließend hier auf 'Speichern & Verbinden'.",
            )
        else:
            QMessageBox.warning(
                self,
                "Claude CLI nicht gefunden",
                "Die `claude` Binary ist auf diesem Host nicht im PATH. "
                "Im gebooteten ResZii Live-OS ist sie unter /usr/local/bin/claude vorinstalliert.",
            )

    def _on_skip_offline(self) -> None:
        # Offline for this session only - a saved profile stays untouched ("Abmelden" removes it).
        self.profile = AuthProfile(provider="offline", auth_mode="none")
        self.accept()

    def _on_logout(self) -> None:
        self.store.clear()
        self.profile = AuthProfile(provider="offline", auth_mode="none")
        self.api_key_edit.clear()
        QMessageBox.information(self, "Abgemeldet", "Gespeichertes ResZii-Profil wurde zurückgesetzt.")
        self.accept()  # the main window drops the provider right away

    def _on_save(self) -> None:
        mode = self.provider_combo.currentData()
        model = self.model_combo.currentText().strip()

        if mode == "claude_cli":
            self.profile = AuthProfile(
                provider="claude_cli",
                auth_mode="claude_account",
                model=model or "sonnet",
            )
        else:
            key = self.api_key_edit.text().strip()
            if not key:
                QMessageBox.warning(
                    self,
                    "API-Key fehlt",
                    "Bitte Anthropic API-Key eingeben oder auf 'Claude-Account via CLI' wechseln.",
                )
                return
            try:
                base_url = normalize_base_url(self.base_url_edit.text())
            except ValueError as exc:
                QMessageBox.warning(self, "Base-URL abgelehnt", str(exc))
                return
            self.profile = AuthProfile(
                provider="anthropic",
                auth_mode="api_key",
                api_key=key,
                base_url=base_url,
                # CLI aliases are not valid API model IDs
                model=DEFAULT_API_MODEL if model in {"", "sonnet", "opus", "haiku"} else model,
            )

        try:
            self.store.save(self.profile)
        except OSError as exc:
            QMessageBox.critical(self, "Speichern fehlgeschlagen", f"Profil konnte nicht gespeichert werden: {exc}")
            return
        self.accept()
