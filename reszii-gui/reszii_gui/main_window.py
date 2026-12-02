"""Main window for ResZii Studio in the authentic haZii (WinZii / DoZii / hazii.org) aesthetic."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import webbrowser
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from reszii_agent import RescueAgent
from reszii_auth import AuthStore
from reszii_core import ResZiiEngine
from reszii_llm import create_provider_from_profile

from .icons import make_icon
from .login_dialog import LoginDialog
from .theme import COLORS
from .views.ai_commander_view import AICommanderView
from .views.backup_sync_view import BackupSyncView
from .views.command_library_view import CommandLibraryView
from .views.dashboard_view import DashboardView
from .views.rescue_view import RescueView
from .views.terminal_view import TerminalView
from .widgets import (
    CollapsibleConsole,
    CommandPaletteDialog,
    HaziiToggleSwitch,
    PaletteEntry,
    PulseDot,
    ResourceTelemetryCard,
    StatusPill,
)
from .workers import stop_all_workers, write_job_running

APP_VERSION = "1.0.0"


def detect_live_boot_mode() -> str:
    """Inspect Linux /proc/cmdline to report active boot mode."""
    cmdline_path = Path("/proc/cmdline")
    if not cmdline_path.is_file():
        return "DESKTOP · DEV"
    try:
        raw = cmdline_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "LIVE STANDARD"

    tokens = raw.split()
    flags: list[str] = []
    if "toram" in tokens:
        flags.append("TORAM · USB ABZIEHBAR")
    if "persistence" in tokens:
        flags.append("LUKS PERSISTENCE")
    if "nomodeset" in tokens:
        flags.append("SAFE GRAPHICS")
    return " · ".join(flags) if flags else "LIVE STANDARD"


class MainWindow(QMainWindow):
    """ResZii Studio main Qt6 window styled 1:1 after haZii's WinZii & DoZii tools."""

    # Ordered navigation registry: (key, label, icon_name, stack_index)
    _NAV_GROUPS: tuple[tuple[str, tuple[tuple[str, str, str], ...]], ...] = (
        (
            "// ÜBERSICHT",
            (
                ("dashboard", "Dashboard", "dashboard"),
                ("health", "Hardware & SMART", "health"),
            ),
        ),
        (
            "// SICHERUNG",
            (
                ("rsync", "Datei-Sync (rsync)", "rsync"),
                ("clonezilla", "System-Image (Clonezilla)", "clonezilla"),
            ),
        ),
        (
            "// INTELLIGENZ",
            (("ai", "AI Commander", "ai"),),
        ),
        (
            "// RETTUNG",
            (("rescue", "Systemrettung", "rescue"),),
        ),
        (
            "// WERKZEUG",
            (
                ("library", "Befehls-Bibliothek", "book"),
                ("terminal", "Terminal", "terminal"),
            ),
        ),
    )

    def __init__(
        self,
        engine: ResZiiEngine | None = None,
        auth_store: AuthStore | None = None,
    ) -> None:
        super().__init__()
        self.engine = engine or ResZiiEngine()
        self.auth_store = auth_store or AuthStore()
        self.profile = self.auth_store.load()
        self.agent = RescueAgent(self.engine, create_provider_from_profile(self.profile))

        self.setWindowTitle("ResZii Studio – Live Rescue, Backup & Claude CLI")
        self.resize(1280, 820)
        self.setMinimumSize(1000, 620)

        self._nav_buttons: dict[str, tuple[QPushButton, str]] = {}
        self._active_nav_key: str = "dashboard"
        self._build_ui()
        self._register_shortcuts()
        self._update_provider_indicators()
        self._log_startup_banner()

        # Live RAM/ZRAM refresh timer for DoZii sidebar telemetry
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.setInterval(3000)
        self._telemetry_timer.timeout.connect(self.telemetry_card.refresh_memory)
        self._telemetry_timer.start()

        # Initial async disk scan on Dashboard after event loop starts
        QTimer.singleShot(250, self.dashboard_view.refresh_disks_async)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ------------------------------------------------------------------
        # Left Sidebar (256px, #06060A, exact WinZii + DoZii fusion)
        # ------------------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(256)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(0, 0, 0, 0)
        sb_layout.setSpacing(0)

        # Wordmark block
        brand_box = QWidget()
        bl = QVBoxLayout(brand_box)
        bl.setContentsMargins(20, 22, 20, 14)
        bl.setSpacing(6)

        wordmark = QLabel(
            f"<span style='color:{COLORS['cyan']};'>Res</span>"
            f"<span style='color:{COLORS['text_bright']};'>Z</span>"
            f"<span style='color:{COLORS['cyan']};'>ii</span>"
        )
        wordmark.setObjectName("BrandWordmark")
        bl.addWidget(wordmark)

        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(7)
        sub_row.addWidget(PulseDot(color=COLORS["cyan"], size=7, animate=True, parent=brand_box))
        subtitle = QLabel("live rescue os")
        subtitle.setObjectName("BrandSubtitle")
        sub_row.addWidget(subtitle)
        sub_row.addStretch()
        bl.addLayout(sub_row)
        sb_layout.addWidget(brand_box)

        # Scrollable grouped navigation
        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("NavScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        nav_host = QWidget()
        nav_layout = QVBoxLayout(nav_host)
        nav_layout.setContentsMargins(12, 2, 12, 10)
        nav_layout.setSpacing(2)

        for cat_title, items in self._NAV_GROUPS:
            cat_lbl = QLabel(cat_title)
            cat_lbl.setObjectName("NavCategory")
            nav_layout.addWidget(cat_lbl)

            for key, label, icon_name in items:
                btn = QPushButton(f"  {label.replace('&', '&&')}")
                btn.setProperty("nav", "true")
                btn.setIcon(make_icon(icon_name, color=COLORS["text_dim"], size=15))
                btn.setIconSize(QSize(15, 15))
                btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
                btn.clicked.connect(lambda _=False, k=key: self.navigate(k))
                nav_layout.addWidget(btn)
                self._nav_buttons[key] = (btn, icon_name)

        nav_layout.addStretch()
        nav_scroll.setWidget(nav_host)
        sb_layout.addWidget(nav_scroll, 1)

        # Sidebar Footer: DoZii Telemetry Card + Version + haZii.org Credit
        footer_box = QWidget()
        fl = QVBoxLayout(footer_box)
        fl.setContentsMargins(14, 8, 14, 16)
        fl.setSpacing(10)

        self.telemetry_card = ResourceTelemetryCard(parent=footer_box)
        self.telemetry_card.provider_clicked.connect(self.open_login_dialog)
        fl.addWidget(self.telemetry_card)

        div = QFrame()
        div.setObjectName("HairlineDivider")
        fl.addWidget(div)

        meta_col = QVBoxLayout()
        meta_col.setContentsMargins(4, 0, 4, 0)
        meta_col.setSpacing(4)

        ver_lbl = QLabel(f"v{APP_VERSION}")
        ver_lbl.setObjectName("MonoMuted")
        meta_col.addWidget(ver_lbl)

        self.hazii_credit = QLabel(
            f"<span style='color:{COLORS['text_dim']};'>// code: </span>"
            f"<span style='color:{COLORS['cyan']}; font-weight:700;'>ha</span>"
            f"<span style='color:{COLORS['text_bright']}; font-weight:700;'>Z</span>"
            f"<span style='color:{COLORS['cyan']}; font-weight:700;'>ii</span>"
            f"<span style='color:{COLORS['cyan_dim']}; font-weight:700;'>.org</span>"
        )
        self.hazii_credit.setObjectName("HaziiCredit")
        self.hazii_credit.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.hazii_credit.setToolTip("https://hazii.org")
        self.hazii_credit.installEventFilter(self)
        meta_col.addWidget(self.hazii_credit)

        fl.addLayout(meta_col)
        sb_layout.addWidget(footer_box)

        main_layout.addWidget(sidebar)

        # ------------------------------------------------------------------
        # Right Main Column: Header Bar + Splitter(Pages / Console) + Footer
        # ------------------------------------------------------------------
        right_col = QWidget()
        right_col.setObjectName("RightColumn")
        right_layout = QVBoxLayout(right_col)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        # Top Header Bar (52px, exact WinZii pill & Ctrl+K search layout)
        header_bar = QFrame()
        header_bar.setObjectName("HeaderBar")
        header_bar.setFixedHeight(52)
        hl = QHBoxLayout(header_bar)
        hl.setContentsMargins(24, 0, 20, 0)
        hl.setSpacing(9)

        self.pill_host = StatusPill(
            socket.gethostname().upper(), variant="host", icon_name="host", parent=header_bar
        )
        self.pill_boot = StatusPill(
            detect_live_boot_mode(), variant="cyan", show_dot=True, parent=header_bar
        )
        self.pill_dryrun = StatusPill(
            "TESTMODUS · DRY-RUN", variant="amber", show_dot=False, parent=header_bar
        )
        self.pill_dryrun.setVisible(False)

        hl.addWidget(self.pill_host)
        hl.addWidget(self.pill_boot)
        hl.addWidget(self.pill_dryrun)
        hl.addStretch()

        self.btn_header_provider = QPushButton("  Claude verbinden")
        self.btn_header_provider.setProperty("variant", "chip")
        self.btn_header_provider.setIcon(make_icon("key", color=COLORS["text_dim"], size=12))
        self.btn_header_provider.setIconSize(QSize(12, 12))
        self.btn_header_provider.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_header_provider.clicked.connect(self.open_login_dialog)
        hl.addWidget(self.btn_header_provider)

        self.btn_header_search = QPushButton("  Suche   Strg+K")
        self.btn_header_search.setProperty("variant", "chip")
        self.btn_header_search.setIcon(make_icon("search", color=COLORS["text_dim"], size=12))
        self.btn_header_search.setIconSize(QSize(12, 12))
        self.btn_header_search.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_header_search.setToolTip("Schnellsuche & Befehle öffnen (Strg+K)")
        self.btn_header_search.clicked.connect(self.open_command_palette)
        hl.addWidget(self.btn_header_search)

        right_layout.addWidget(header_bar)

        # Page Stack + Collapsible Console inside Vertical QSplitter
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)

        self.stack = QStackedWidget()
        self.dashboard_view = DashboardView(
            self.engine, self.profile, is_persistent=self.auth_store.is_persistent, parent=self
        )
        self.backup_view = BackupSyncView(self.engine, parent=self)
        self.ai_view = AICommanderView(self.agent, parent=self)
        self.rescue_view = RescueView(self.engine, parent=self)
        self.library_view = CommandLibraryView(parent=self)
        self.terminal_view = TerminalView(parent=self)

        self.stack.addWidget(self.dashboard_view)  # 0
        self.stack.addWidget(self.backup_view)     # 1
        self.stack.addWidget(self.ai_view)         # 2
        self.stack.addWidget(self.rescue_view)     # 3
        self.stack.addWidget(self.terminal_view)   # 4
        self.stack.addWidget(self.library_view)    # 5

        self.console = CollapsibleConsole(parent=self)
        self.console.toggled.connect(self._on_console_toggled)

        # Connect cross-view signals
        self.dashboard_view.navigate_requested.connect(self._on_dashboard_quick_nav)
        self.dashboard_view.login_requested.connect(self.open_login_dialog)
        self.dashboard_view.log_message.connect(self.console.log)

        self.backup_view.log_message.connect(self.console.log)
        self.backup_view.busy_changed.connect(self._set_busy_state)

        self.ai_view.request_open_login.connect(self.open_login_dialog)
        self.ai_view.log_message.connect(self.console.log)

        self.rescue_view.log_message.connect(self.console.log)

        self.library_view.send_to_terminal.connect(self._prefill_terminal_command)
        self.library_view.log_message.connect(self.console.log)
        self.terminal_view.open_library_requested.connect(lambda: self.navigate("library"))

        self.splitter.addWidget(self.stack)
        self.splitter.addWidget(self.console)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([560, 148])

        right_layout.addWidget(self.splitter, 1)

        # Bottom Status Footer (30px, exact WinZii bottom bar with Testmodus toggle)
        footer_bar = QFrame()
        footer_bar.setObjectName("StatusFooter")
        footer_bar.setFixedHeight(32)
        fb_outer = QVBoxLayout(footer_bar)
        fb_outer.setContentsMargins(0, 0, 0, 0)
        fb_outer.setSpacing(0)

        self.busy_stripe = QProgressBar()
        self.busy_stripe.setObjectName("BusyStripe")
        self.busy_stripe.setRange(0, 0)  # indeterminate pulsing bar
        self.busy_stripe.setTextVisible(False)
        self.busy_stripe.setVisible(False)
        fb_outer.addWidget(self.busy_stripe)

        fl_row = QHBoxLayout()
        fl_row.setContentsMargins(24, 0, 22, 0)
        fl_row.setSpacing(14)

        self.lbl_status = QLabel("Bereit")
        self.lbl_status.setObjectName("StatusText")
        fl_row.addWidget(self.lbl_status)
        fl_row.addStretch()

        self.toggle_dryrun = HaziiToggleSwitch("Testmodus", parent=footer_bar)
        self.toggle_dryrun.setToolTip(
            "Testmodus (Dry-Run): Blockiert echte Schreibvorgänge in rsync & Clonezilla und simuliert nur."
        )
        self.toggle_dryrun.toggled.connect(self._on_dryrun_toggled)
        fl_row.addWidget(self.toggle_dryrun)

        persist_tag = "LUKS PERSISTENZ" if self.auth_store.is_persistent else "LIVE-RAM"
        self.lbl_persist_footer = QLabel(persist_tag)
        self.lbl_persist_footer.setObjectName("MonoMuted")
        fl_row.addWidget(self.lbl_persist_footer)

        fb_outer.addLayout(fl_row, 1)
        right_layout.addWidget(footer_bar)

        main_layout.addWidget(right_col, 1)

        self.navigate("dashboard")

    def eventFilter(self, obj, event) -> bool:
        if obj is self.hazii_credit and event.type() == QEvent.Type.MouseButtonRelease:
            webbrowser.open("https://hazii.org")
            return True
        return super().eventFilter(obj, event)

    def _register_shortcuts(self) -> None:
        sc = QShortcut(QKeySequence("Ctrl+K"), self)
        sc.activated.connect(self.open_command_palette)

    def _log_startup_banner(self) -> None:
        self.console.log(
            f"ResZii Studio v{APP_VERSION} gestartet — {socket.gethostname()}",
            level="ok",
        )
        self.console.log(f"Boot-Modus: {detect_live_boot_mode()}", level="info")
        if shutil.which("claude"):
            self.console.log("Claude Code CLI erkannt (/usr/local/bin/claude) — startbereit im Terminal.", level="ok")
        if shutil.which("agy"):
            self.console.log("Antigravity CLI erkannt (/usr/local/bin/agy) — startbereit im Terminal.", level="ok")
        if self.profile.is_configured:
            label = "Claude-Account" if self.profile.provider == "claude_cli" else "Claude API"
            self.console.log(
                f"KI-Assistent verbunden: {label} ({self.profile.model})",
                level="ok",
            )
        else:
            self.console.log(
                "Offline-Modus aktiv: Alle manuellen Backup-, rsync-, Clonezilla- und Rettungsfunktionen sind bereit.",
                level="info",
            )

    @staticmethod
    def _spawn_desktop_app(cmd: list[str]) -> None:
        """Spawn GUI/terminal apps as desktop user `reszii` when ResZii Studio runs as root.

        Ensures Chromium runs cleanly with sandbox enabled and shares `/home/reszii` logins
        for Claude Code CLI (`~/.claude`) and Antigravity CLI (`~/.gemini`).
        """
        full_cmd = list(cmd)
        if getattr(os, "geteuid", lambda: -1)() == 0 and shutil.which("sudo"):
            try:
                import pwd  # noqa: PLC0415

                pwd.getpwnam("reszii")
                display = os.environ.get("DISPLAY", ":0")
                xauth = os.environ.get("XAUTHORITY", "/home/reszii/.Xauthority")
                full_cmd = [
                    "sudo",
                    "-u",
                    "reszii",
                    "-H",
                    "env",
                    f"DISPLAY={display}",
                    f"XAUTHORITY={xauth}",
                    *cmd,
                ]
            except (ImportError, KeyError):
                pass
        subprocess.Popen(full_cmd)

    def launch_claude_cli(self) -> None:
        """Launch native Claude Code CLI in xfce4-terminal (or embedded terminal fallback)."""
        if shutil.which("xfce4-terminal") and shutil.which("claude"):
            self._spawn_desktop_app(
                [
                    "xfce4-terminal",
                    "--title=Claude Rescue CLI — ResZii",
                    "-x",
                    "bash",
                    "-lc",
                    "claude; echo; read -rp 'Claude beendet. Enter zum Schliessen...'",
                ]
            )
            self.console.log("Claude Rescue CLI im Catppuccin-Terminal gestartet.", level="ok")
            return
        self.navigate("terminal")
        self.terminal_view.send_command("claude")
        self.console.log("Befehl 'claude' im integrierten Terminal ausgeführt.", level="info")

    def launch_agy_cli(self) -> None:
        """Launch native Antigravity CLI (`agy`) in xfce4-terminal (or embedded terminal fallback)."""
        if shutil.which("xfce4-terminal") and shutil.which("agy"):
            self._spawn_desktop_app(
                [
                    "xfce4-terminal",
                    "--title=Antigravity Rescue CLI (agy) — ResZii",
                    "-x",
                    "bash",
                    "-lc",
                    "agy; echo; read -rp 'Antigravity CLI beendet. Enter zum Schliessen...'",
                ]
            )
            self.console.log("Antigravity CLI (agy) im Catppuccin-Terminal gestartet.", level="ok")
            return
        self.navigate("terminal")
        self.terminal_view.send_command("agy")
        self.console.log("Befehl 'agy' im integrierten Terminal ausgeführt.", level="info")

    def launch_claude_web(self) -> None:
        """Open claude.ai in Chromium frameless app mode (or default browser)."""
        if shutil.which("chromium"):
            self._spawn_desktop_app(["chromium", "--app=https://claude.ai", "--no-first-run"])
            self.console.log("Claude Web-App (Chromium App-Fenster) geöffnet.", level="ok")
        else:
            webbrowser.open("https://claude.ai")
            self.console.log("https://claude.ai im Standardbrowser geöffnet.", level="info")

    def launch_gemini_web(self) -> None:
        """Open gemini.google.com in Chromium frameless app mode (or default browser)."""
        if shutil.which("chromium"):
            self._spawn_desktop_app(["chromium", "--app=https://gemini.google.com", "--no-first-run"])
            self.console.log("Gemini Web-App (Chromium App-Fenster) geöffnet.", level="ok")
        else:
            webbrowser.open("https://gemini.google.com")
            self.console.log("https://gemini.google.com im Standardbrowser geöffnet.", level="info")

    def _on_console_toggled(self, collapsed: bool) -> None:
        if collapsed:
            self.splitter.setSizes([max(400, self.height() - 120), 34])
        else:
            self.splitter.setSizes([max(360, self.height() - 250), 150])

    def _on_dryrun_toggled(self, checked: bool) -> None:
        self.pill_dryrun.setVisible(checked)
        self.dashboard_view.set_dry_run_mode(checked)
        self.backup_view.set_dry_run_mode(checked)
        self.rescue_view.set_dry_run_mode(checked)
        self.ai_view.set_dry_run_mode(checked)
        if checked:
            self.console.log(
                "Testmodus (Dry-Run) aktiviert — Schreibzugriffe werden nur simuliert.",
                level="test",
            )
        else:
            self.console.log(
                "Testmodus beendet — reale Schreibvorgänge über Safety-Gate wieder freigeschaltet.",
                level="warn",
            )

    def _set_busy_state(self, is_busy: bool, status_text: str) -> None:
        self.busy_stripe.setVisible(is_busy)
        self.lbl_status.setText(status_text)

    def _on_dashboard_quick_nav(self, key: str) -> None:
        if key == "claude_cli":
            self.launch_claude_cli()
            return
        if key == "agy_cli":
            self.launch_agy_cli()
            return
        if key == "claude_web":
            self.launch_claude_web()
            return
        if key == "gemini_web":
            self.launch_gemini_web()
            return
        self.navigate(key)
        if key == "health":
            self.rescue_view.scan_all_health()

    def _prefill_terminal_command(self, cmd: str) -> None:
        self.navigate("terminal")
        self.terminal_view.prefill_command(cmd)

    def navigate(self, key: str) -> None:
        """Navigate to a named workspace and sync sidebar active styling + icon tint."""
        self._active_nav_key = key
        if key == "dashboard":
            self.stack.setCurrentWidget(self.dashboard_view)
        elif key == "rsync":
            self.backup_view.set_mode(0)
            self.stack.setCurrentWidget(self.backup_view)
        elif key == "clonezilla":
            self.backup_view.set_mode(1)
            self.stack.setCurrentWidget(self.backup_view)
        elif key == "ai":
            self.stack.setCurrentWidget(self.ai_view)
        elif key == "health":
            self.rescue_view.set_tab(0)
            self.stack.setCurrentWidget(self.rescue_view)
        elif key == "rescue":
            self.rescue_view.set_tab(1)
            self.stack.setCurrentWidget(self.rescue_view)
        elif key == "library":
            self.stack.setCurrentWidget(self.library_view)
        elif key == "terminal":
            self.stack.setCurrentWidget(self.terminal_view)

        for nav_key, (btn, icon_name) in self._nav_buttons.items():
            is_active = nav_key == key
            btn.setProperty("active", "true" if is_active else "false")
            btn.setIcon(
                make_icon(
                    icon_name,
                    color=COLORS["cyan"] if is_active else COLORS["text_dim"],
                    size=15,
                )
            )
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def switch_page(self, index: int) -> None:
        """Backwards-compatible index navigation helper."""
        index_map = {
            0: "dashboard",
            1: "rsync",
            2: "ai",
            3: "rescue",
            4: "terminal",
            5: "library",
        }
        self.navigate(index_map.get(index, "dashboard"))

    def open_login_dialog(self) -> None:
        dlg = LoginDialog(self.auth_store, parent=self)
        if dlg.exec():
            self.profile = dlg.profile
            self.agent.set_provider(create_provider_from_profile(self.profile))
            self.ai_view.refresh_provider_badge()
            self._update_provider_indicators()
            if self.profile.is_configured:
                self.console.log(
                    f"KI-Provider aktualisiert: {self.profile.provider} ({self.profile.model})",
                    level="ok",
                )
            else:
                self.console.log("KI-Provider getrennt — Offline-Modus aktiv.", level="info")

    def _update_provider_indicators(self) -> None:
        self.telemetry_card.set_provider_status(
            self.profile.is_configured, self.profile.provider, self.profile.model
        )
        self.dashboard_view.set_profile(self.profile, self.auth_store.is_persistent)
        if self.profile.is_configured:
            label = "Claude-Account" if self.profile.provider == "claude_cli" else "Claude API"
            self.btn_header_provider.setText(f"  {label}")
            self.btn_header_provider.setIcon(make_icon("key", color=COLORS["green"], size=12))
        else:
            self.btn_header_provider.setText("  Claude verbinden")
            self.btn_header_provider.setIcon(make_icon("key", color=COLORS["text_dim"], size=12))

    def open_command_palette(self) -> None:
        entries = [
            PaletteEntry("Claude Code CLI starten (Terminal)", "CLAUDE", "claude cli cc code terminal rescue", self.launch_claude_cli),
            PaletteEntry("Antigravity CLI starten (agy)", "ANTIGRAVITY", "agy antigravity gemini google cli terminal", self.launch_agy_cli),
            PaletteEntry("Claude Web-App öffnen (Chromium)", "CLAUDE", "claude.ai browser web app", self.launch_claude_web),
            PaletteEntry("Gemini Web-App öffnen (Chromium)", "GEMINI", "gemini.google.com browser web app", self.launch_gemini_web),
            PaletteEntry("Dashboard (Systemübersicht)", "ÜBERSICHT", "status ram zram boot", lambda: self.navigate("dashboard")),
            PaletteEntry("Hardware & SMART-Diagnose starten", "DIAGNOSE", "smartctl nvme ssd health", lambda: self._on_dashboard_quick_nav("health")),
            PaletteEntry("Datei-Sync & Backup (rsync)", "SICHERUNG", "rsync snapshot link-dest dry-run", lambda: self.navigate("rsync")),
            PaletteEntry("System-Image & Klonen (Clonezilla)", "SICHERUNG", "partclone ocs-sr image explorer", lambda: self.navigate("clonezilla")),
            PaletteEntry("AI Rescue Commander (Chat)", "INTELLIGENZ", "claude ki llm prompt", lambda: self.navigate("ai")),
            PaletteEntry("Ein-Klick-Boot-Reparatur (GRUB/EFI)", "RETTUNG", "grub uefi bios bootloader", lambda: (self.navigate("rescue"), self.rescue_view.set_tab(1))),
            PaletteEntry("Windows / Linux Passwort-Reset", "RETTUNG", "chntpw sam passwd", lambda: (self.navigate("rescue"), self.rescue_view.set_tab(2))),
            PaletteEntry("Sicheres Löschen (nwipe)", "RETTUNG", "wipe erase dodshort", lambda: (self.navigate("rescue"), self.rescue_view.set_tab(3))),
            PaletteEntry("Befehls-Bibliothek (Cheat-Sheet & Erklärungen)", "WERKZEUG", "hilfe befehle cheatsheet rsync ddrescue smart restore", lambda: self.navigate("library")),
            PaletteEntry("Integriertes Rescue-Terminal", "WERKZEUG", "bash shell clonezilla cli", lambda: self.navigate("terminal")),
            PaletteEntry("Claude-Account / Anmeldung öffnen", "EINSTELLUNGEN", "anthropic claude account login browser api key", self.open_login_dialog),
            PaletteEntry("Testmodus (Dry-Run) umschalten", "SICHERHEIT", "dry-run simulation test", self.toggle_dryrun.toggle),
            PaletteEntry("Konsole ein- oder ausklappen", "ANSICHT", "log protokoll konsole", lambda: self.console.set_collapsed(not self.console.is_collapsed())),
        ]
        dlg = CommandPaletteDialog(entries, parent=self)
        # Center relative to MainWindow
        geo = self.frameGeometry()
        dlg.move(
            geo.x() + max(0, (geo.width() - dlg.width()) // 2),
            geo.y() + max(40, (geo.height() - dlg.height()) // 3),
        )
        dlg.exec()

    def closeEvent(self, event) -> None:
        if write_job_running():
            answer = QMessageBox.warning(
                self,
                "Aufgabe läuft noch",
                "Es läuft noch ein Backup-, Restore- oder Reparatur-Job.\n"
                "Beim Beenden wird er abgebrochen - ein halb geschriebenes Ziel ist dann unbrauchbar.\n\n"
                "ResZii Studio trotzdem beenden?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._telemetry_timer.stop()
        stop_all_workers()
        self.terminal_view.stop_shell()
        # Loop devices and temp images of the Image-Explorer must not outlive the application
        self.engine.image_explorer.close_all()
        super().closeEvent(event)
