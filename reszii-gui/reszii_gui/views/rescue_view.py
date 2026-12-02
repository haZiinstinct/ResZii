"""System Rescue view: haZii-styled SMART/NVMe Health Dashboard, Boot Repair, Password Reset, GParted, nwipe."""

from __future__ import annotations

import shutil
import subprocess

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from reszii_core import ResZiiEngine

from ..safety_dialog import SafetyGateDialog
from ..theme import COLORS
from ..widgets import BentoCard, PageHeader, SegmentedSwitch
from ..workers import CallableWorker, JobExecutionWorker, write_job_running


def _guarded(method):
    """Planning runs in the GUI thread and validates user input: show errors instead of crashing the slot."""

    def wrapper(self, *args, **kwargs):
        try:
            return method(self)
        except Exception as exc:
            self.log_message.emit(f"Aktion abgebrochen: {exc}", "err")
            QMessageBox.critical(self, "Aktion nicht möglich", str(exc))
            return None

    wrapper.__name__ = method.__name__
    return wrapper


class RescueView(QWidget):
    """System rescue hub consolidating Health Dashboard, Boot Repair, Password Reset, GParted, and nwipe."""

    log_message = Signal(str, str)

    def __init__(self, engine: ResZiiEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._worker: CallableWorker | None = None
        self._job_worker: JobExecutionWorker | None = None
        self._dry_run_forced = False
        self._build_ui()

    def set_dry_run_mode(self, enabled: bool) -> None:
        self._dry_run_forced = enabled

    def _request_approval(self, plan) -> str | None:
        """Safety Gate dialog; in Testmodus only the plan is shown and nothing is executed."""
        gate = self.engine.safety_gate
        if self._dry_run_forced:
            gate.reject(plan.plan_id)
            self.log_message.emit(f"Testmodus: '{plan.title}' nur simuliert, nichts ausgeführt.", "test")
            QMessageBox.information(
                self,
                "Testmodus aktiv",
                f"{plan.title}\n\nGeplante Befehle (nicht ausgeführt):\n" + "\n".join(plan.commands_preview),
            )
            return None
        if write_job_running():
            gate.reject(plan.plan_id)
            QMessageBox.warning(self, "Job aktiv", "Es läuft bereits eine schreibende Aufgabe. Bitte warten.")
            return None
        dlg = SafetyGateDialog(gate, plan, parent=self)
        return dlg.approval_token if dlg.exec() else None

    def set_tab(self, index: int) -> None:
        """Select sub-tool: 0=Health, 1=Boot Repair, 2=Password Reset, 3=Secure Wipe."""
        self.tab_switch.set_current(index, emit=False)
        self.tab_stack.setCurrentIndex(index)
        eyebrows = [
            "// DIAGNOSE · SMART & NVME",
            "// RETTUNG · BOOTLOADER",
            "// RETTUNG · PASSWORT-RESET",
            "// RETTUNG · SICHERES LÖSCHEN",
        ]
        if 0 <= index < len(eyebrows):
            self.header.eyebrow_lbl.setText(eyebrows[index])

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
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 22, 28, 20)
        root.setSpacing(14)

        self.header = PageHeader(
            "// RETTUNG",
            "Systemrettung & Hardware-Diagnose",
            "SMART/NVMe-Laufwerksprüfung, Ein-Klick-Boot-Reparatur (GRUB/EFI), Passwort-Reset, GParted und nwipe.",
        )
        btn_gparted = QPushButton("GParted starten")
        btn_gparted.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_gparted.clicked.connect(self._launch_gparted)
        self.header.add_action(btn_gparted)
        root.addWidget(self.header)

        # Clean haZii segmented switcher for the 4 rescue tools
        self.tab_switch = SegmentedSwitch(
            ["Health & SMART", "Boot-Reparatur (GRUB/EFI)", "Passwort-Reset", "Sicheres Löschen (nwipe)"]
        )
        self.tab_switch.changed.connect(self.set_tab)
        root.addWidget(self.tab_switch, 0, Qt.AlignmentFlag.AlignLeft)

        self.tab_stack = QStackedWidget()
        self.tab_stack.addWidget(self._build_health_tab())
        self.tab_stack.addWidget(self._build_boot_repair_tab())
        self.tab_stack.addWidget(self._build_password_tab())
        self.tab_stack.addWidget(self._build_wipe_tab())
        root.addWidget(self.tab_stack)
        root.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ------------------------------------------------------------------
    # Tab 0: SMART / NVMe Health Dashboard
    # ------------------------------------------------------------------
    def _build_health_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)

        card = BentoCard("// HARDWARE-GESUNDHEIT", "SMART-, NVMe- & Kernel-Diagnose")
        btn_scan = QPushButton("Alle Laufwerke prüfen")
        btn_scan.setProperty("variant", "primary")
        btn_scan.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_scan.clicked.connect(self._scan_all_health)
        card.header_actions.addWidget(btn_scan)

        self.lbl_health_status = QLabel(
            "Klicke auf 'Alle Laufwerke prüfen', um SMART-Attribute, NVMe-Verschleiß und dmesg-I/O-Fehler auszulesen."
        )
        self.lbl_health_status.setObjectName("MonoMuted")
        card.body_layout.addWidget(self.lbl_health_status)

        self.health_table = QTableWidget(0, 7)
        self.health_table.setHorizontalHeaderLabels(
            ["GERÄT", "MODELL", "SMART-STATUS", "TEMP (°C)", "REALLOC / MEDIA", "NVME WEAR %", "WARNUNGEN"]
        )
        self.health_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.health_table.verticalHeader().setVisible(False)
        self.health_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.health_table.setAlternatingRowColors(True)
        self.health_table.setMinimumHeight(230)
        card.body_layout.addWidget(self.health_table)

        layout.addWidget(card)
        return tab

    def scan_all_health(self) -> None:
        """Public trigger callable from Dashboard quick actions & Ctrl+K palette."""
        self.set_tab(0)
        self._scan_all_health()

    def _scan_all_health(self) -> None:
        self.lbl_health_status.setText("Prüfe SMART- und NVMe-Werte…")
        self.log_message.emit("Starte SMART/NVMe-Laufwerksdiagnose…", "info")

        def _do_scan():
            topo = self.engine.storage.inspect()
            return [self.engine.health.check_device(d.device) for d in topo.devices]

        self._worker = CallableWorker(_do_scan)
        self._worker.finished_ok.connect(self._populate_health_table)
        self._worker.failed.connect(self._on_health_error)
        self._worker.start()

    def _on_health_error(self, err: str) -> None:
        first = err.splitlines()[0]
        self.lbl_health_status.setText(f"Fehler: {first}")
        self.log_message.emit(f"SMART-Diagnose fehlgeschlagen: {first}", "err")

    def _populate_health_table(self, reports) -> None:
        self.health_table.setRowCount(0)
        for rep in reports:
            row = self.health_table.rowCount()
            self.health_table.insertRow(row)
            errs = rep.reallocated_sectors if rep.reallocated_sectors is not None else rep.nvme_media_errors
            vals = [
                rep.device,
                rep.model,
                rep.health_status,
                str(rep.temperature_c) if rep.temperature_c is not None else "-",
                str(errs) if errs is not None else "-",
                f"{rep.nvme_percentage_used}%" if rep.nvme_percentage_used is not None else "-",
                "; ".join(rep.warnings) or "OK",
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 2:
                    up = v.upper()
                    if "PASS" in up or "OK" in up:
                        item.setForeground(QColor(COLORS["green"]))
                    elif "FAIL" in up:
                        item.setForeground(QColor(COLORS["red_text"]))
                    else:
                        item.setForeground(QColor(COLORS["amber"]))
                self.health_table.setItem(row, c, item)
        self.lbl_health_status.setText(f"{len(reports)} Laufwerk(e) analysiert.")
        self.log_message.emit(f"SMART-Diagnose abgeschlossen: {len(reports)} Laufwerk(e) geprüft.", "ok")

    # ------------------------------------------------------------------
    # Tab 1: 1-Click Boot Repair (GRUB / EFI)
    # ------------------------------------------------------------------
    def _build_boot_repair_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)

        card = BentoCard("// BOOTLOADER", "Automatische GRUB2 UEFI / Legacy BIOS Boot-Reparatur")
        form = QFormLayout()
        form.setSpacing(10)

        self.br_root = QLineEdit()
        self.br_root.setPlaceholderText("/dev/nvme0n1p2 (Linux Root-Partition)")
        form.addRow("Linux Root-Partition:", self.br_root)

        self.br_disk = QLineEdit()
        self.br_disk.setPlaceholderText("/dev/nvme0n1 (Ziel-Datenträger)")
        form.addRow("Ziel-Datenträger:", self.br_disk)

        self.br_efi = QLineEdit()
        self.br_efi.setPlaceholderText("/dev/nvme0n1p1 (EFI-Systempartition, nur bei UEFI)")
        form.addRow("EFI-Partition (ESP):", self.br_efi)

        self.br_boot = QLineEdit()
        self.br_boot.setPlaceholderText("leer = automatisch aus der fstab des Zielsystems")
        form.addRow("Separate /boot-Partition:", self.br_boot)

        self.br_mode = QComboBox()
        self.br_mode.addItems(["auto", "uefi", "bios"])
        form.addRow("Boot-Modus:", self.br_mode)
        card.body_layout.addLayout(form)

        self.lbl_boot_info = QLabel("Klicke 'Boot-Umgebung erkennen', um UEFI/ESP & Bootloader zu analysieren.")
        self.lbl_boot_info.setWordWrap(True)
        self.lbl_boot_info.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: {COLORS['text_dim']}; "
            f"background-color: {COLORS['bg_darker']}; padding: 10px 12px; border-radius: 9px;"
        )
        card.body_layout.addWidget(self.lbl_boot_info)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btn_detect = QPushButton("Boot-Umgebung automatisch erkennen")
        btn_detect.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_detect.clicked.connect(self._detect_boot)

        btn_repair = QPushButton("Boot-Reparatur planen && ausführen")
        btn_repair.setProperty("variant", "primary")
        btn_repair.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_repair.clicked.connect(self._run_boot_repair)

        btns.addWidget(btn_detect)
        btns.addStretch()
        btns.addWidget(btn_repair)
        card.body_layout.addLayout(btns)

        layout.addWidget(card)
        return tab

    def _detect_boot(self) -> None:
        self.lbl_boot_info.setText("Analysiere UEFI / efibootmgr / os-prober…")
        self.log_message.emit("Analysiere Boot-Umgebung (UEFI/BIOS & ESP)…", "info")
        self._worker = CallableWorker(self.engine.boot.inspect)
        self._worker.finished_ok.connect(self._on_boot_detected)
        self._worker.failed.connect(lambda err: self.lbl_boot_info.setText(f"Fehler: {err.splitlines()[0]}"))
        self._worker.start()

    def _on_boot_detected(self, report) -> None:
        if report.efi_partitions and not self.br_efi.text().strip():
            self.br_efi.setText(report.efi_partitions[0].device)
        lines = [
            f"Firmware:    {'UEFI' if report.is_uefi else 'Legacy BIOS'}  ·  Secure Boot: {report.secure_boot_enabled}",
            f"ESP:         {', '.join(p.device for p in report.efi_partitions) or 'keine'}",
            f"Bootloader:  {', '.join(report.bootloaders_found) or 'keine erkannt'}",
        ]
        self.lbl_boot_info.setText("\n".join(lines))
        self.log_message.emit("Boot-Umgebung erfolgreich analysiert.", "ok")

    @_guarded
    def _run_boot_repair(self) -> None:
        root_part = self.br_root.text().strip()
        disk = self.br_disk.text().strip()
        if not root_part or not disk:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Root-Partition und Ziel-Datenträger angeben.")
            return
        plan = self.engine.rescue.plan_repair_bootloader(
            root_partition=root_part,
            target_disk=disk,
            mode=self.br_mode.currentText(),
            efi_partition=self.br_efi.text().strip() or None,
            boot_partition=self.br_boot.text().strip() or None,
        )
        token = self._request_approval(plan)
        if token:
            self.lbl_boot_info.setText("Führe Bootloader-Reparatur im Hintergrund aus…")
            self.log_message.emit(f"Starte Bootloader-Reparatur ({plan.plan_id})…", "ok")
            self._worker = CallableWorker(
                self.engine.rescue.execute_repair_bootloader,
                plan.plan_id,
                token,
                write_job=True,
            )
            self._worker.finished_ok.connect(
                lambda res: (
                    self.lbl_boot_info.setText(res.summary),
                    self.log_message.emit(res.summary, "ok" if res.success else "err"),
                    QMessageBox.information(
                        self,
                        "Boot-Reparatur",
                        res.summary + ("\n" + res.error_message if res.error_message else ""),
                    ),
                )
            )
            self._worker.failed.connect(
                lambda err: QMessageBox.critical(self, "Boot-Reparatur Fehler", err.splitlines()[0])
            )
            self._worker.start()

    # ------------------------------------------------------------------
    # Tab 2: Windows / Linux Password Reset (chntpw / chpasswd)
    # ------------------------------------------------------------------
    def _build_password_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)

        card = BentoCard("// ZUGANGSRETTUNG", "Windows (chntpw) & Linux (chpasswd) Passwort-Reset")
        form = QFormLayout()
        form.setSpacing(10)

        self.pw_os = QComboBox()
        self.pw_os.addItem("Windows (SAM via chntpw – Passwort leeren & entsperren)", "windows")
        self.pw_os.addItem("Linux (chroot chpasswd)", "linux")
        form.addRow("Ziel-System:", self.pw_os)

        self.pw_mount = QLineEdit()
        self.pw_mount.setPlaceholderText("/mnt/windows oder /mnt/linux-root")
        form.addRow("Mountpoint:", self.pw_mount)

        self.pw_user = QLineEdit()
        self.pw_user.setPlaceholderText("Administrator / Benutzername")
        form.addRow("Benutzername:", self.pw_user)

        self.pw_new = QLineEdit()
        self.pw_new.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw_new.setPlaceholderText("Neues Passwort (nur für Linux erforderlich)")
        form.addRow("Neues Passwort (Linux):", self.pw_new)
        # chntpw only clears the Windows password: the field is meaningless there
        self.pw_new.setEnabled(False)
        self.pw_os.currentIndexChanged.connect(lambda _i: self.pw_new.setEnabled(self.pw_os.currentData() == "linux"))
        card.body_layout.addLayout(form)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btn_list_win = QPushButton("Windows-Benutzer aus SAM lesen")
        btn_list_win.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_list_win.clicked.connect(self._list_win_users)

        btn_reset = QPushButton("Passwort-Reset planen && ausführen")
        btn_reset.setProperty("variant", "danger")
        btn_reset.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_reset.clicked.connect(self._run_password_reset)

        btns.addWidget(btn_list_win)
        btns.addStretch()
        btns.addWidget(btn_reset)
        card.body_layout.addLayout(btns)

        layout.addWidget(card)
        return tab

    @_guarded
    def _list_win_users(self) -> None:
        mp = self.pw_mount.text().strip()
        if not mp:
            return
        users = self.engine.rescue.list_windows_users(mp)
        self.log_message.emit(f"SAM-Benutzer unter {mp} ausgelesen ({len(users)} gefunden).", "info")
        QMessageBox.information(
            self,
            "Windows-Benutzer (SAM)",
            "Gefundene Benutzer:\n" + ("\n".join(users) if users else "Keine Benutzer gefunden."),
        )

    @_guarded
    def _run_password_reset(self) -> None:
        os_type = self.pw_os.currentData()
        mp = self.pw_mount.text().strip()
        user = self.pw_user.text().strip()
        if not mp or not user:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Mountpoint und Benutzername angeben.")
            return
        plan = self.engine.rescue.plan_password_reset(os_type=os_type, mountpoint=mp, username=user)
        token = self._request_approval(plan)
        if token:
            new_pw = self.pw_new.text() if os_type == "linux" else None
            self.log_message.emit(f"Starte Passwort-Reset ({os_type}, Benutzer '{user}')…", "warn")
            self._worker = CallableWorker(
                self.engine.rescue.execute_password_reset,
                plan.plan_id,
                token,
                new_linux_password=new_pw,
                write_job=True,
            )
            self._worker.finished_ok.connect(
                lambda res: (
                    self.log_message.emit(res.summary, "ok" if res.success else "err"),
                    QMessageBox.information(
                        self,
                        "Passwort-Reset",
                        res.summary + ("\n" + res.error_message if res.error_message else ""),
                    ),
                )
            )
            self._worker.failed.connect(lambda err: QMessageBox.critical(self, "Fehler", err.splitlines()[0]))
            self._worker.start()

    # ------------------------------------------------------------------
    # Tab 3: Secure Wipe (nwipe)
    # ------------------------------------------------------------------
    def _build_wipe_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(0, 0, 0, 0)

        card = BentoCard("// DATENVERNICHTUNG", "Sicheres Löschen von Datenträgern (nwipe)")
        warn = QLabel(
            "ACHTUNG: Überschreibt den gesamten Ziel-Datenträger unwiderruflich. "
            "Erfordert doppelte Safety-Gate-Bestätigung ('LOESCHEN')."
        )
        warn.setWordWrap(True)
        warn.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 11.5px; color: {COLORS['red_text']};"
        )
        card.body_layout.addWidget(warn)

        form = QFormLayout()
        form.setSpacing(10)

        self.wipe_dev = QLineEdit()
        self.wipe_dev.setPlaceholderText("/dev/sdb")
        form.addRow("Ziel-Datenträger:", self.wipe_dev)

        self.wipe_method = QComboBox()
        self.wipe_method.addItems(["dodshort", "zero", "prng", "gutmann"])
        form.addRow("Löschmethode:", self.wipe_method)

        self.wipe_verify = QComboBox()
        self.wipe_verify.addItems(["last", "off", "all"])
        form.addRow("Verifikation:", self.wipe_verify)
        card.body_layout.addLayout(form)

        row = QHBoxLayout()
        row.addStretch()
        btn_wipe = QPushButton("Sicheres Löschen planen (nwipe)")
        btn_wipe.setProperty("variant", "danger")
        btn_wipe.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_wipe.clicked.connect(self._run_secure_wipe)
        row.addWidget(btn_wipe)
        card.body_layout.addLayout(row)

        layout.addWidget(card)
        return tab

    @_guarded
    def _run_secure_wipe(self) -> None:
        dev = self.wipe_dev.text().strip()
        if not dev:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Ziel-Datenträger angeben.")
            return
        plan = self.engine.rescue.plan_secure_wipe(
            device=dev,
            method=self.wipe_method.currentText(),
            verify=self.wipe_verify.currentText(),
        )
        token = self._request_approval(plan)
        if token:
            self.log_message.emit(f"Starte nwipe auf {dev} ({plan.plan_id})…", "warn")
            self._job_worker = JobExecutionWorker(
                lambda **kw: self.engine.rescue.execute_secure_wipe(
                    plan.plan_id, token, on_log=kw.get("on_log"), cancel_event=kw.get("cancel_event")
                )
            )
            self._job_worker.finished_job.connect(
                lambda res: (
                    self.log_message.emit(res.summary, "ok" if res.success else "err"),
                    QMessageBox.information(self, "nwipe abgeschlossen", res.summary),
                )
            )
            self._job_worker.log_line.connect(lambda line: self.log_message.emit(line, "info"))
            self._job_worker.failed.connect(
                lambda err: (
                    self.log_message.emit(f"nwipe Fehler: {err.splitlines()[0]}", "err"),
                    QMessageBox.critical(self, "nwipe Fehler", err.splitlines()[0]),
                )
            )
            self._job_worker.start()

    def _launch_gparted(self) -> None:
        if shutil.which("gparted"):
            subprocess.Popen(["gparted"])
            self.log_message.emit("GParted gestartet.", "ok")
        elif shutil.which("pkexec"):
            subprocess.Popen(["pkexec", "gparted"])
            self.log_message.emit("GParted via pkexec gestartet.", "ok")
        else:
            self.log_message.emit("GParted lokal nicht installiert (im Live-ISO enthalten).", "warn")
            QMessageBox.warning(
                self,
                "GParted nicht gefunden",
                "GParted ist in dieser Umgebung nicht installiert (im ResZii Live-ISO vorinstalliert).",
            )
