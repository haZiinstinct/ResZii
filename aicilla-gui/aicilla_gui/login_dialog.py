"""Optional Login & Provider Settings Dialog in haZii aesthetic (100% skippable for offline start)."""

from __future__ import annotations

import webbrowser

from aicilla_auth import AuthProfile, AuthStore, ClaudeOAuthFlow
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

from .theme import COLORS
from .widgets import BentoCard, PageHeader


class LoginDialog(QDialog):
    """Allows configuring Claude API, Claude OAuth, OpenAI/OpenRouter, Ollama, or skipping offline."""

    def __init__(self, store: AuthStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.profile: AuthProfile = store.load()
        self._oauth_flow: ClaudeOAuthFlow | None = None

        self.setObjectName("HaziiDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle("AI-Cilla – KI-Provider & Anmeldung (Optional)")
        self.setMinimumWidth(600)
        self._build_ui()
        self._load_existing()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        persist_text = (
            f"Persistenz aktiv: Zugangsdaten werden verschlüsselt unter {self.store.config_dir} gespeichert."
            if self.store.is_persistent
            else "Live-RAM-Modus: Zugangsdaten bleiben nur für diese Sitzung im RAM (nicht auf Datenträgern)."
        )

        header = PageHeader(
            "// KI-PROVIDER · OPTIONAL",
            "AI-Cilla KI-Steuerung verbinden",
            "Jederzeit überspringbar — alle Backup-, rsync-, Clonezilla- und Rettungsfunktionen arbeiten 100 % offline.",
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

        form_card = BentoCard("// KONFIGURATION", "API-Schlüssel oder OAuth-Verbindung")
        form = QFormLayout()
        form.setSpacing(10)

        self.provider_combo = QComboBox()
        self.provider_combo.addItem("Anthropic Claude – API-Key (Empfohlen)", "anthropic_key")
        self.provider_combo.addItem("Anthropic Claude – OAuth-Flow (Browser)", "anthropic_oauth")
        self.provider_combo.addItem("OpenAI API", "openai")
        self.provider_combo.addItem("OpenRouter API", "openrouter")
        self.provider_combo.addItem("Benutzerdefinierter OpenAI-kompatibler Endpunkt", "custom")
        self.provider_combo.addItem("Lokales Ollama (ohne ISO-Gewichte)", "ollama")
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("Provider:", self.provider_combo)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("https://api.anthropic.com")
        form.addRow("Base-URL:", self.base_url_edit)

        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("claude-sonnet-4-5")
        form.addRow("Modell:", self.model_edit)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("sk-ant-... oder API-Key")
        form.addRow("API-Key:", self.api_key_edit)

        oauth_row = QHBoxLayout()
        oauth_row.setSpacing(8)
        self.oauth_start_btn = QPushButton("OAuth-URL im Browser öffnen")
        self.oauth_start_btn.setProperty("variant", "chip")
        self.oauth_start_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.oauth_start_btn.clicked.connect(self._start_oauth)
        self.oauth_code_edit = QLineEdit()
        self.oauth_code_edit.setPlaceholderText("Autorisierungscode (code#state) hier einfügen")
        oauth_row.addWidget(self.oauth_start_btn)
        oauth_row.addWidget(self.oauth_code_edit, 1)
        self.oauth_label = QLabel("Claude OAuth:")
        form.addRow(self.oauth_label, oauth_row)

        form_card.body_layout.addLayout(form)
        root.addWidget(form_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.skip_btn = QPushButton("Überspringen (Offline)")
        self.skip_btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.skip_btn.clicked.connect(self._on_skip_offline)

        self.logout_btn = QPushButton("Keys löschen")
        self.logout_btn.setProperty("variant", "danger")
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
            idx = 1 if self.profile.auth_mode == "oauth" else 0
            self.provider_combo.setCurrentIndex(idx)
        elif self.profile.provider == "openai_compatible":
            if self.profile.base_url and "openrouter" in self.profile.base_url:
                self.provider_combo.setCurrentIndex(3)
            elif self.profile.base_url and "openai.com" in self.profile.base_url:
                self.provider_combo.setCurrentIndex(2)
            else:
                self.provider_combo.setCurrentIndex(4)
        elif self.profile.provider == "ollama":
            self.provider_combo.setCurrentIndex(5)
        else:
            self.provider_combo.setCurrentIndex(0)

        self._on_provider_changed()
        if self.profile.base_url:
            self.base_url_edit.setText(self.profile.base_url)
        if self.profile.model:
            self.model_edit.setText(self.profile.model)
        if self.profile.api_key:
            self.api_key_edit.setText(self.profile.api_key)

    def _on_provider_changed(self) -> None:
        mode = self.provider_combo.currentData()
        is_oauth = mode == "anthropic_oauth"
        is_ollama = mode == "ollama"

        self.oauth_label.setVisible(is_oauth)
        self.oauth_start_btn.setVisible(is_oauth)
        self.oauth_code_edit.setVisible(is_oauth)
        self.api_key_edit.setEnabled(not is_oauth and not is_ollama)

        defaults = {
            "anthropic_key": ("https://api.anthropic.com", "claude-sonnet-4-5"),
            "anthropic_oauth": ("https://api.anthropic.com", "claude-sonnet-4-5"),
            "openai": ("https://api.openai.com/v1", "gpt-4.1"),
            "openrouter": ("https://openrouter.ai/api/v1", "anthropic/claude-sonnet-4.5"),
            "custom": ("http://127.0.0.1:8000/v1", "custom-model"),
            "ollama": ("http://127.0.0.1:11434", "qwen2.5:7b"),
        }
        url, model = defaults.get(mode, ("", ""))
        self.base_url_edit.setText(url)
        self.model_edit.setText(model)

    def _start_oauth(self) -> None:
        self._oauth_flow = ClaudeOAuthFlow()
        url = self._oauth_flow.build_authorize_url()
        webbrowser.open(url)
        QMessageBox.information(
            self,
            "Claude OAuth",
            f"Falls der Browser nicht automatisch geöffnet wurde, öffne bitte:\n\n{url}\n\n"
            "Füge anschließend den angezeigten Code in das Feld ein.",
        )

    def _on_skip_offline(self) -> None:
        self.profile = AuthProfile(provider="offline", auth_mode="none")
        self.store.save(self.profile)
        self.accept()

    def _on_logout(self) -> None:
        self.store.clear()
        self.profile = AuthProfile(provider="offline", auth_mode="none")
        self.api_key_edit.clear()
        QMessageBox.information(self, "Abgemeldet", "Gespeicherte Zugangsdaten wurden gelöscht.")

    def _on_save(self) -> None:
        mode = self.provider_combo.currentData()
        base_url = self.base_url_edit.text().strip()
        model = self.model_edit.text().strip()

        if mode == "anthropic_oauth":
            code = self.oauth_code_edit.text().strip()
            if not code or self._oauth_flow is None:
                QMessageBox.warning(self, "OAuth fehlt", "Bitte zuerst die OAuth-URL öffnen und den Code einfügen.")
                return
            try:
                profile = self._oauth_flow.exchange_code(code)
                if model:
                    profile.model = model
                self.profile = profile
            except Exception as exc:
                QMessageBox.critical(self, "OAuth-Fehler", f"Token-Austausch fehlgeschlagen:\n{exc}")
                return
        elif mode == "anthropic_key":
            key = self.api_key_edit.text().strip()
            if not key:
                QMessageBox.warning(self, "API-Key fehlt", "Bitte Anthropic API-Key eingeben oder 'Überspringen' wählen.")
                return
            self.profile = AuthProfile(
                provider="anthropic",
                auth_mode="api_key",
                api_key=key,
                base_url=base_url or "https://api.anthropic.com",
                model=model or "claude-sonnet-4-5",
            )
        elif mode in {"openai", "openrouter", "custom"}:
            key = self.api_key_edit.text().strip()
            if not key:
                QMessageBox.warning(self, "API-Key fehlt", "Bitte API-Key eingeben.")
                return
            headers = (
                {"HTTP-Referer": "https://ai-cilla.local", "X-Title": "AI-Cilla"}
                if mode == "openrouter"
                else {}
            )
            self.profile = AuthProfile(
                provider="openai_compatible",
                auth_mode="api_key",
                api_key=key,
                base_url=base_url,
                model=model,
                custom_headers=headers,
            )
        elif mode == "ollama":
            self.profile = AuthProfile(
                provider="ollama",
                auth_mode="none",
                base_url=base_url or "http://127.0.0.1:11434",
                model=model or "qwen2.5:7b",
            )

        self.store.save(self.profile)
        self.accept()
