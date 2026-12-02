"""Main window for AI-Cilla Studio integrating all 4 rescue workspaces and optional auth."""

from __future__ import annotations

from pathlib import Path

from aicilla_agent import RescueAgent
from aicilla_auth import AuthStore
from aicilla_core import AiCillaEngine
from aicilla_llm import create_provider_from_profile
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from .login_dialog import LoginDialog
from .views.ai_commander_view import AICommanderView
from .views.backup_sync_view import BackupSyncView
from .views.rescue_view import RescueView
from .views.terminal_view import TerminalView


def detect_live_boot_mode() -> str:
    """Inspect Linux /proc/cmdline to report active boot mode in the status bar."""
    cmdline_path = Path("/proc/cmdline")
    if not cmdline_path.is_file():
        return "Desktop / Dev-Umgebung"
    try:
        raw = cmdline_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "Live Standard"

    flags: list[str] = []
    if "toram" in raw.split():
        flags.append("To RAM (USB sicher abziehbar)")
    if "persistence" in raw.split():
        flags.append("LUKS Persistence")
    if "nomodeset" in raw.split():
        flags.append("Safe Graphics")
    return " + ".join(flags) if flags else "Live Standard"


class MainWindow(QMainWindow):
    """AI-Cilla Studio main Qt6 application window."""

    def __init__(
        self,
        engine: AiCillaEngine | None = None,
        auth_store: AuthStore | None = None,
    ) -> None:
        super().__init__()
        self.engine = engine or AiCillaEngine()
        self.auth_store = auth_store or AuthStore()
        self.profile = self.auth_store.load()
        self.agent = RescueAgent(self.engine, create_provider_from_profile(self.profile))

        self.setWindowTitle("AI-Cilla Studio V1 – Backup, Cloning & AI System Rescue")
        self.resize(1240, 820)
        self._nav_buttons: list[QPushButton] = []
        self._build_ui()
        self._update_status_bar()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Left sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(230)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 18, 14, 14)
        sb_layout.setSpacing(6)

        brand = QLabel("AI-Cilla Studio")
        brand.setObjectName("BrandTitle")
        subtitle = QLabel("Live Rescue · Clonezilla · rsync · AI")
        subtitle.setObjectName("BrandSubtitle")
        sb_layout.addWidget(brand)
        sb_layout.addWidget(subtitle)
        sb_layout.addSpacing(14)

        nav_items = [
            ("Backup & Sync", 0),
            ("AI Rescue Commander", 1),
            ("Systemrettung", 2),
            ("Terminal", 3),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setProperty("nav", "true")
            btn.clicked.connect(lambda _=False, i=idx: self.switch_page(i))
            sb_layout.addWidget(btn)
            self._nav_buttons.append(btn)

        sb_layout.addStretch()

        self.btn_auth = QPushButton("KI-Login / Provider")
        self.btn_auth.clicked.connect(self.open_login_dialog)
        sb_layout.addWidget(self.btn_auth)

        self.lbl_boot_badge = QLabel(f"Modus: {detect_live_boot_mode()}")
        self.lbl_boot_badge.setWordWrap(True)
        self.lbl_boot_badge.setStyleSheet("color: #64748b; font-size: 11px; margin-top: 6px;")
        sb_layout.addWidget(self.lbl_boot_badge)

        main_layout.addWidget(sidebar)

        # Content stack
        self.stack = QStackedWidget()
        self.backup_view = BackupSyncView(self.engine, parent=self)
        self.ai_view = AICommanderView(self.agent, parent=self)
        self.ai_view.request_open_login.connect(self.open_login_dialog)
        self.rescue_view = RescueView(self.engine, parent=self)
        self.terminal_view = TerminalView(parent=self)

        self.stack.addWidget(self.backup_view)
        self.stack.addWidget(self.ai_view)
        self.stack.addWidget(self.rescue_view)
        self.stack.addWidget(self.terminal_view)

        wrapper = QWidget()
        w_layout = QVBoxLayout(wrapper)
        w_layout.setContentsMargins(16, 16, 16, 12)
        w_layout.addWidget(self.stack)
        main_layout.addWidget(wrapper, 1)

        # Status bar
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.switch_page(0)

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if i == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def open_login_dialog(self) -> None:
        dlg = LoginDialog(self.auth_store, parent=self)
        if dlg.exec():
            self.profile = dlg.profile
            self.agent.set_provider(create_provider_from_profile(self.profile))
            self.ai_view.refresh_provider_badge()
            self._update_status_bar()

    def _update_status_bar(self) -> None:
        ki_info = (
            f"KI: {self.profile.provider} ({self.profile.model})"
            if self.profile.is_configured
            else "KI: Offline-Modus (100 % manuell bereit)"
        )
        persist = "Persistenz aktiv" if self.auth_store.is_persistent else "Live-RAM"
        self.statusBar().showMessage(f"{detect_live_boot_mode()}  |  {ki_info}  |  {persist}")

    def closeEvent(self, event) -> None:
        self.terminal_view.stop_shell()
        super().closeEvent(event)
