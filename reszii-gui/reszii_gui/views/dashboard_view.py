"""Dashboard View — WinZii-inspired 3-column system overview & quick-launch landing page."""

from __future__ import annotations

import os
import platform
import shutil
import socket
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from reszii_auth import AuthProfile
from reszii_core import ResZiiEngine

from ..theme import COLORS
from ..widgets import BentoCard, PageHeader, read_memory_telemetry
from ..workers import CallableWorker


def _read_cpu_model() -> str:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("model name") and ":" in line:
                    return line.split(":", 1)[1].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine() or "x86_64 Prozessor"


def _read_uptime_text() -> str:
    uptime_path = Path("/proc/uptime")
    if uptime_path.is_file():
        try:
            secs = int(float(uptime_path.read_text(encoding="utf-8").split()[0]))
            hrs, rem = divmod(secs, 3600)
            mins, _ = divmod(rem, 60)
            if hrs > 0:
                return f"{hrs} Std. {mins} Min."
            return f"{mins} Min."
        except (OSError, ValueError, IndexError):
            pass
    return "Live-Sitzung aktiv"


def _ssh_listening() -> bool | None:
    """True if something listens on TCP port 22, None if the kernel tables cannot be read."""
    readable = False
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(table).read_text(encoding="ascii", errors="replace").splitlines()[1:]
        except OSError:
            continue
        readable = True
        for row in rows:
            cols = row.split()
            # cols[1] = local address:port (hex), cols[3] = socket state (0A = LISTEN)
            if len(cols) > 3 and cols[3] == "0A" and cols[1].rsplit(":", 1)[-1].upper() == "0016":
                return True
    return False if readable else None


def _read_local_ips() -> str:
    ips: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("1.1.1.1", 80))
        ip = s.getsockname()[0]
        if ip and not ip.startswith("127."):
            ips.append(ip)
        s.close()
    except OSError:
        pass
    if not ips:
        try:
            host_ip = socket.gethostbyname(socket.gethostname())
            if host_ip and not host_ip.startswith("127."):
                ips.append(host_ip)
        except OSError:
            pass
    return ", ".join(ips) if ips else "Offline (kein Gateway)"


def _detect_boot_details() -> tuple[str, bool, bool]:
    """Return (boot_mode_label, is_toram, is_persistence)."""
    cmdline = Path("/proc/cmdline")
    if not cmdline.is_file():
        return ("Desktop / Dev-Umgebung", False, False)
    try:
        tokens = cmdline.read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        return ("Live Standard", False, False)

    is_toram = "toram" in tokens
    is_persist = "persistence" in tokens
    is_nomodeset = "nomodeset" in tokens

    parts: list[str] = []
    if is_toram:
        parts.append("To RAM (toram)")
    if is_persist:
        parts.append("LUKS Persistenz")
    if is_nomodeset:
        parts.append("Safe Graphics")
    return (" + ".join(parts) if parts else "Live Standard", is_toram, is_persist)


class DashboardView(QWidget):
    """Default landing page matching WinZii's signature 3-column bento dashboard."""

    navigate_requested = Signal(str)  # page key: rsync, clonezilla, ai, health, rescue, terminal
    login_requested = Signal()
    log_message = Signal(str, str)  # (message, level)

    def __init__(
        self,
        engine: ResZiiEngine,
        profile: AuthProfile,
        is_persistent: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.engine = engine
        self._profile = profile
        self._is_persistent = is_persistent
        self._dry_run_mode = False
        self._disk_worker: CallableWorker | None = None
        self._build_ui()
        self.refresh_static_cards()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("PageCanvas")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 22, 28, 20)
        layout.setSpacing(14)

        # Page header (exact WinZii hierarchy)
        header = PageHeader(
            "// ÜBERSICHT",
            "Dashboard",
            "Zustand dieses Systems auf einen Blick — Ausgangspunkt für jede Rettung und Sicherung.",
        )
        btn_refresh = QPushButton("Aktualisieren")
        btn_refresh.setProperty("variant", "chip")
        btn_refresh.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_refresh.clicked.connect(self.refresh_all)
        header.add_action(btn_refresh)
        layout.addWidget(header)

        # Optional Testmodus notice banner
        self.notice_banner = QFrame()
        self.notice_banner.setObjectName("NoticeBanner")
        nb_l = QHBoxLayout(self.notice_banner)
        nb_l.setContentsMargins(16, 10, 16, 10)
        self.lbl_notice = QLabel(
            "TESTMODUS AKTIV: rsync-Sicherungen laufen ausschließlich als Dry-Run-Simulation ohne Schreibzugriffe."
        )
        self.lbl_notice.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11px; color: {COLORS['amber']};"
        )
        self.lbl_notice.setWordWrap(True)
        nb_l.addWidget(self.lbl_notice)
        self.notice_banner.setVisible(False)
        layout.addWidget(self.notice_banner)

        # 3-Column Bento Grid (2 rows x 3 cards = 6 core telemetry cards)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        for col in range(3):
            grid.setColumnStretch(col, 1)

        self.card_system = BentoCard("// LIVE-SYSTEM", "ResZii Live OS")
        self.card_hardware = BentoCard("// HARDWARE & RAM", _read_cpu_model())
        self.card_security = BentoCard("// SICHERHEIT & KI", "Safety-Gate aktiv")
        self.card_disks = BentoCard("// DATENTRÄGER", "Speicherplatz & Laufwerke")
        self.card_network = BentoCard("// NETZWERK", "Verbindungen & SSH")
        self.card_session = BentoCard("// SITZUNG", "Laufzeit & Werkzeuge")

        grid.addWidget(self.card_system, 0, 0)
        grid.addWidget(self.card_hardware, 0, 1)
        grid.addWidget(self.card_security, 0, 2)
        grid.addWidget(self.card_disks, 1, 0)
        grid.addWidget(self.card_network, 1, 1)
        grid.addWidget(self.card_session, 1, 2)
        layout.addLayout(grid)

        # Bottom Quick Actions Card (exact WinZii_Dashboard.xaml bottom card)
        quick_card = BentoCard("// SCHNELLAKTIONEN", "Direkt loslegen")
        q_grid = QGridLayout()
        q_grid.setContentsMargins(0, 4, 0, 0)
        q_grid.setHorizontalSpacing(10)
        q_grid.setVerticalSpacing(8)

        quick_actions: list[tuple[str, str, str]] = [
            ("Claude Code CLI (claude)", "primary", "claude_cli"),
            ("Antigravity CLI (agy)", "", "agy_cli"),
            ("Befehls-Bibliothek", "", "library"),
            ("Datei-Sync (rsync)", "", "rsync"),
            ("System-Image (Clonezilla)", "", "clonezilla"),
            ("SMART-Diagnose starten", "", "health"),
        ]
        for idx, (label, variant, target) in enumerate(quick_actions):
            btn = QPushButton(label.replace("&", "&&"))
            if variant:
                btn.setProperty("variant", variant)
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _=False, t=target: self.navigate_requested.emit(t))
            q_grid.addWidget(btn, idx // 3, idx % 3)
        for c in range(3):
            q_grid.setColumnStretch(c, 1)
        quick_card.body_layout.addLayout(q_grid)
        layout.addWidget(quick_card)

        layout.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def set_profile(self, profile: AuthProfile, is_persistent: bool) -> None:
        self._profile = profile
        self._is_persistent = is_persistent
        self._populate_security_card()

    def set_dry_run_mode(self, enabled: bool) -> None:
        self._dry_run_mode = enabled
        self.notice_banner.setVisible(enabled)

    def refresh_all(self) -> None:
        self.refresh_static_cards()
        self.refresh_disks_async()

    def refresh_static_cards(self) -> None:
        boot_label, is_toram, is_persist_cmd = _detect_boot_details()
        mem = read_memory_telemetry()

        # 1. Live-System Card
        self.card_system.clear_kv_rows()
        os_name = f"{platform.system()} {platform.release()}"
        self.card_system.set_title("ResZii Live OS v1.1.1")
        self.card_system.add_kv_row("Boot-Modus", boot_label, COLORS["cyan"] if is_toram else None)
        self.card_system.add_kv_row("Kernel", os_name)
        self.card_system.add_kv_row("Architektur", platform.machine() or "x86_64")
        self.card_system.add_kv_row("Hostname", socket.gethostname())
        persist_active = self._is_persistent or is_persist_cmd
        self.card_system.add_kv_row(
            "Persistenz",
            "LUKS aktiv" if persist_active else "Live-RAM (flüchtig)",
            COLORS["green"] if persist_active else COLORS["text_dim"],
        )

        # 2. Hardware & RAM Card
        self.card_hardware.clear_kv_rows()
        cpu_name = _read_cpu_model()
        self.card_hardware.set_title(cpu_name[:46] + ("…" if len(cpu_name) > 46 else ""))
        cores = os.cpu_count() or 1
        self.card_hardware.add_kv_row("CPU-Threads", f"{cores} logische Kerne")
        ram_tot = float(mem["ram_total_gb"])
        ram_avail = float(mem["ram_avail_gb"])
        ram_pct = int(mem["ram_pct"])
        self.card_hardware.add_kv_row(
            "Arbeitsspeicher",
            f"{ram_tot:.1f} GB" if ram_tot > 0 else "n/v",
        )
        if ram_tot > 0:
            self.card_hardware.add_progress_meter(
                ram_pct,
                f"{ram_pct} % belegt · {ram_avail:.1f} GB frei",
                COLORS["amber"] if ram_pct >= 85 else COLORS["cyan"],
            )
        z_tot = float(mem["zram_total_gb"])
        self.card_hardware.add_kv_row(
            "ZRAM",
            f"aktiv · {z_tot:.1f} GB" if mem["zram_active"] else ("Swap " + f"{z_tot:.1f} GB" if z_tot > 0 else "inaktiv"),
            COLORS["green"] if mem["zram_active"] else COLORS["text_dim"],
        )
        self.card_hardware.add_kv_row(
            "USB-Medium",
            "sicher abziehbar (toram)" if is_toram else "eingebunden (Live-Stick)",
            COLORS["green"] if is_toram else COLORS["text_dim"],
        )

        # 3. Security & AI Card
        self._populate_security_card()

        # 4. Disks placeholder (updated async by lsblk)
        if self.card_disks._kv_row_count == 0:
            self.card_disks.add_kv_row("Status", "Klicke 'Aktualisieren' oder lade lsblk…", COLORS["text_faint"])

        # 5. Network Card
        self.card_network.clear_kv_rows()
        ip_str = _read_local_ips()
        online = not ip_str.startswith("Offline")
        self.card_network.add_kv_row("IP-Adresse", ip_str, COLORS["green"] if online else COLORS["text_dim"])
        # The live system only starts sshd on request (reszii-ssh-enable.sh): show the real state
        ssh_on = _ssh_listening()
        if ssh_on is None:
            ssh_text, ssh_color = "unbekannt", COLORS["amber"]
        elif ssh_on:
            ssh_text, ssh_color = "aktiv (Port 22)", COLORS["amber"]
        else:
            ssh_text, ssh_color = "aus · sudo reszii-ssh-enable.sh", COLORS["text_dim"]
        self.card_network.add_kv_row("SSH-Server", ssh_text, ssh_color)
        nm_bin = shutil.which("nmcli")
        self.card_network.add_kv_row(
            "Netzwerk",
            "NetworkManager bereit" if nm_bin else "Host-Netzwerk",
        )

        # 6. Session & Tools Card
        self.card_session.clear_kv_rows()
        self.card_session.add_kv_row("Laufzeit", _read_uptime_text())
        is_root = getattr(os, "geteuid", lambda: -1)() == 0
        self.card_session.add_kv_row(
            "Rechte",
            "Root (vollständig)" if is_root else "Standardbenutzer (sudo bereit)",
            COLORS["green"] if is_root else COLORS["text_dim"],
        )
        tools_present = [
            name
            for name in ("rsync", "ocs-sr", "partclone.ext4", "smartctl", "gparted")
            if shutil.which(name)
        ]
        self.card_session.add_kv_row(
            "Kern-Binaries",
            f"{len(tools_present)}/5 lokal gefunden" if tools_present else "Live-ISO-Werkzeuge",
            COLORS["green"] if len(tools_present) >= 4 else COLORS["cyan"],
        )

    def _populate_security_card(self) -> None:
        self.card_security.clear_kv_rows()
        self.card_security.set_title("Safety-Gate & Pre-Flight aktiv")
        self.card_security.add_kv_row("Safety-Gate", "aktiv · 1-Klick-Freigabe", COLORS["green"])
        self.card_security.add_kv_row("Dry-Run-Pflicht", "vor rsync-Schreibzugriff", COLORS["green"])
        if self._profile.is_configured:
            label = "Claude-Account" if self._profile.provider == "claude_cli" else "Claude API"
            self.card_security.add_kv_row(
                "KI-Assistent",
                f"{label} · {self._profile.model}",
                COLORS["green"],
            )
        else:
            self.card_security.add_kv_row(
                "KI-Assistent",
                "Offline-Modus (optional)",
                COLORS["text_dim"],
            )
        self.card_security.add_kv_row("Offline-Betrieb", "100 % ohne Login nutzbar", COLORS["green"])

    def refresh_disks_async(self) -> None:
        if self._disk_worker and self._disk_worker.isRunning():
            return
        self._disk_worker = CallableWorker(self.engine.storage.inspect)
        self._disk_worker.finished_ok.connect(self._on_disks_loaded)
        self._disk_worker.failed.connect(self._on_disks_failed)
        self._disk_worker.start()

    def _on_disks_loaded(self, topo) -> None:
        self.card_disks.clear_kv_rows()
        if not topo.devices:
            self.card_disks.set_title("Keine Blockgeräte erkannt")
            self.card_disks.add_kv_row("Hinweis", "lsblk meldete keine Datenträger.", COLORS["text_faint"])
            return

        self.card_disks.set_title(f"{len(topo.devices)} Datenträger erkannt")
        for dev in topo.devices[:4]:
            parts = len(dev.partitions)
            meta = f"{dev.human_size} · {dev.model or 'Disk'} · {parts} Part."
            self.card_disks.add_kv_row(dev.device, meta)
        if len(topo.devices) > 4:
            self.card_disks.add_kv_row("Weitere", f"+{len(topo.devices) - 4} Laufwerke unter Clonezilla/SMART", COLORS["text_faint"])
        self.log_message.emit(f"Laufwerksscan abgeschlossen: {len(topo.devices)} Datenträger erkannt.", "ok")

    def _on_disks_failed(self, err: str) -> None:
        self.card_disks.clear_kv_rows()
        self.card_disks.set_title("Speicher-Scan (Host-Modus)")
        self.card_disks.add_kv_row("Hinweis", "lsblk nur im Linux-Live-System verfügbar.", COLORS["text_faint"])
        self.log_message.emit(f"Laufwerksscan übersprungen ({err.splitlines()[0]}).", "info")
