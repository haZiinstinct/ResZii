"""System Rescue view: SMART/NVMe Health Dashboard, 1-Click Boot Repair, Password Reset, GParted, nwipe."""

from __future__ import annotations

import shutil
import subprocess

from aicilla_core import AiCillaEngine
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..safety_dialog import SafetyGateDialog
from ..workers import CallableWorker, JobExecutionWorker


class RescueView(QWidget):
    """System rescue hub consolidating Health Dashboard, Boot Repair, Password Reset, GParted, and nwipe."""

    def __init__(self, engine: AiCillaEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._worker: CallableWorker | None = None
        self._job_worker: JobExecutionWorker | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Systemrettung & Hardware-Diagnose")
        title.setObjectName("SectionTitle")
        btn_gparted = QPushButton("GParted starten")
        btn_gparted.setProperty("variant", "primary")
        btn_gparted.clicked.connect(self._launch_gparted)
        top.addWidget(title)
        top.addStretch()
        top.addWidget(btn_gparted)
        root.addLayout(top)

        tabs = QTabWidget()
        tabs.addTab(self._build_health_tab(), "Laufwerks-Health-Dashboard")
        tabs.addTab(self._build_boot_repair_tab(), "Ein-Klick-Boot-Reparatur (GRUB/EFI)")
        tabs.addTab(self._build_password_tab(), "Passwort-Reset (Windows / Linux)")
        tabs.addTab(self._build_wipe_tab(), "Sicheres Löschen (nwipe)")
        root.addWidget(tabs, 1)

    # ------------------------------------------------------------------
    # Tab 1: SMART / NVMe Health Dashboard
    # ------------------------------------------------------------------
    def _build_health_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        bar = QHBoxLayout()
        self.lbl_health_status = QLabel("Klicke auf 'Alle Laufwerke prüfen' für SMART-, NVMe- und dmesg-Diagnose.")
        btn_scan = QPushButton("Alle Laufwerke prüfen")
        btn_scan.setProperty("variant", "primary")
        btn_scan.clicked.connect(self._scan_all_health)
        bar.addWidget(self.lbl_health_status, 1)
        bar.addWidget(btn_scan)
        layout.addLayout(bar)

        self.health_table = QTableWidget(0, 7)
        self.health_table.setHorizontalHeaderLabels(
            ["Gerät", "Modell", "SMART-Status", "Temp (°C)", "Realloc / Media-Err", "NVMe Wear %", "Warnungen"]
        )
        self.health_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.health_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.health_table)
        return tab

    def _scan_all_health(self) -> None:
        self.lbl_health_status.setText("Prüfe SMART- und NVMe-Werte…")

        def _do_scan():
            topo = self.engine.storage.inspect()
            return [self.engine.health.check_device(d.device) for d in topo.devices]

        self._worker = CallableWorker(_do_scan)
        self._worker.finished_ok.connect(self._populate_health_table)
        self._worker.failed.connect(lambda err: self.lbl_health_status.setText(f"Fehler: {err.splitlines()[0]}"))
        self._worker.start()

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
                self.health_table.setItem(row, c, QTableWidgetItem(v))
        self.lbl_health_status.setText(f"{len(reports)} Laufwerk(e) analysiert.")

    # ------------------------------------------------------------------
    # Tab 2: 1-Click Boot Repair (GRUB / EFI)
    # ------------------------------------------------------------------
    def _build_boot_repair_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        box = QGroupBox("Automatische GRUB2 UEFI / Legacy BIOS Bootloader-Reparatur")
        form = QFormLayout(box)

        self.br_root = QLineEdit()
        self.br_root.setPlaceholderText("/dev/nvme0n1p2 (Linux Root-Partition)")
        form.addRow("Linux Root-Partition:", self.br_root)

        self.br_disk = QLineEdit()
        self.br_disk.setPlaceholderText("/dev/nvme0n1 (Ziel-Datenträger)")
        form.addRow("Ziel-Datenträger:", self.br_disk)

        self.br_efi = QLineEdit()
        self.br_efi.setPlaceholderText("/dev/nvme0n1p1 (EFI-Systempartition, nur bei UEFI)")
        form.addRow("EFI-Partition (ESP):", self.br_efi)

        self.br_mode = QComboBox()
        self.br_mode.addItems(["auto", "uefi", "bios"])
        form.addRow("Boot-Modus:", self.br_mode)

        btns = QHBoxLayout()
        btn_detect = QPushButton("Boot-Umgebung automatisch erkennen")
        btn_detect.clicked.connect(self._detect_boot)
        btn_repair = QPushButton("Boot-Reparatur planen & ausführen")
        btn_repair.setProperty("variant", "success")
        btn_repair.clicked.connect(self._run_boot_repair)
        btns.addWidget(btn_detect)
        btns.addStretch()
        btns.addWidget(btn_repair)
        form.addRow(btns)

        self.lbl_boot_info = QLabel("")
        self.lbl_boot_info.setWordWrap(True)
        form.addRow(self.lbl_boot_info)

        layout.addWidget(box)
        layout.addStretch()
        return tab

    def _detect_boot(self) -> None:
        self.lbl_boot_info.setText("Analysiere UEFI/efibootmgr/os-prober…")
        self._worker = CallableWorker(self.engine.boot.inspect)
        self._worker.finished_ok.connect(self._on_boot_detected)
        self._worker.failed.connect(lambda err: self.lbl_boot_info.setText(f"Fehler: {err.splitlines()[0]}"))
        self._worker.start()

    def _on_boot_detected(self, report) -> None:
        if report.efi_partitions and not self.br_efi.text().strip():
            self.br_efi.setText(report.efi_partitions[0].device)
        lines = [
            f"Firmware: {'UEFI' if report.is_uefi else 'Legacy BIOS'} | Secure Boot: {report.secure_boot_enabled}",
            f"EFI-Partitionen: {', '.join(p.device for p in report.efi_partitions) or 'keine'}",
            f"Bootloader: {', '.join(report.bootloaders_found) or 'keine erkannt'}",
        ]
        self.lbl_boot_info.setText("\n".join(lines))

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
        )
        dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
        if dlg.exec() and dlg.approval_token:
            token = dlg.approval_token
            self.lbl_boot_info.setText("Führe Bootloader-Reparatur im Hintergrund aus…")
            self._worker = CallableWorker(
                self.engine.rescue.execute_repair_bootloader,
                plan.plan_id,
                token,
            )
            self._worker.finished_ok.connect(
                lambda res: (
                    self.lbl_boot_info.setText(res.summary),
                    QMessageBox.information(
                        self,
                        "Boot-Reparatur",
                        res.summary + ("\n" + res.error_message if res.error_message else ""),
                    ),
                )
            )
            self._worker.failed.connect(lambda err: QMessageBox.critical(self, "Boot-Reparatur Fehler", err.splitlines()[0]))
            self._worker.start()

    # ------------------------------------------------------------------
    # Tab 3: Windows / Linux Password Reset (chntpw / chpasswd)
    # ------------------------------------------------------------------
    def _build_password_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        box = QGroupBox("Windows (chntpw) & Linux (passwd / chpasswd) Passwort-Reset")
        form = QFormLayout(box)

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

        btns = QHBoxLayout()
        btn_list_win = QPushButton("Windows-Benutzer aus SAM lesen")
        btn_list_win.clicked.connect(self._list_win_users)
        btn_reset = QPushButton("Passwort-Reset planen & ausführen")
        btn_reset.setProperty("variant", "danger")
        btn_reset.clicked.connect(self._run_password_reset)
        btns.addWidget(btn_list_win)
        btns.addStretch()
        btns.addWidget(btn_reset)
        form.addRow(btns)

        layout.addWidget(box)
        layout.addStretch()
        return tab

    def _list_win_users(self) -> None:
        mp = self.pw_mount.text().strip()
        if not mp:
            return
        users = self.engine.rescue.list_windows_users(mp)
        QMessageBox.information(
            self,
            "Windows-Benutzer (SAM)",
            "Gefundene Benutzer:\n" + ("\n".join(users) if users else "Keine Benutzer gefunden."),
        )

    def _run_password_reset(self) -> None:
        os_type = self.pw_os.currentData()
        mp = self.pw_mount.text().strip()
        user = self.pw_user.text().strip()
        if not mp or not user:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Mountpoint und Benutzername angeben.")
            return
        plan = self.engine.rescue.plan_password_reset(os_type=os_type, mountpoint=mp, username=user)
        dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
        if dlg.exec() and dlg.approval_token:
            token = dlg.approval_token
            new_pw = self.pw_new.text() if os_type == "linux" else None
            self._worker = CallableWorker(
                self.engine.rescue.execute_password_reset,
                plan.plan_id,
                token,
                new_linux_password=new_pw,
            )
            self._worker.finished_ok.connect(
                lambda res: QMessageBox.information(
                    self,
                    "Passwort-Reset",
                    res.summary + ("\n" + res.error_message if res.error_message else ""),
                )
            )
            self._worker.failed.connect(lambda err: QMessageBox.critical(self, "Fehler", err.splitlines()[0]))
            self._worker.start()

    # ------------------------------------------------------------------
    # Tab 4: Secure Wipe (nwipe)
    # ------------------------------------------------------------------
    def _build_wipe_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        box = QGroupBox("Sicheres Löschen von Datenträgern (nwipe – doppelte Safety-Gate-Bestätigung)")
        form = QFormLayout(box)

        self.wipe_dev = QLineEdit()
        self.wipe_dev.setPlaceholderText("/dev/sdb")
        form.addRow("Ziel-Datenträger:", self.wipe_dev)

        self.wipe_method = QComboBox()
        self.wipe_method.addItems(["dodshort", "zero", "prng", "gutmann"])
        form.addRow("Löschmethode:", self.wipe_method)

        self.wipe_verify = QComboBox()
        self.wipe_verify.addItems(["last", "off", "all"])
        form.addRow("Verifikation:", self.wipe_verify)

        btn_wipe = QPushButton("Sicheres Löschen planen (nwipe)")
        btn_wipe.setProperty("variant", "danger")
        btn_wipe.clicked.connect(self._run_secure_wipe)
        form.addRow(btn_wipe)

        layout.addWidget(box)
        layout.addStretch()
        return tab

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
        dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
        if dlg.exec() and dlg.approval_token:
            token = dlg.approval_token
            self._job_worker = JobExecutionWorker(
                lambda **kw: self.engine.rescue.execute_secure_wipe(
                    plan.plan_id, token, on_log=kw.get("on_log"), cancel_event=kw.get("cancel_event")
                )
            )
            self._job_worker.finished_job.connect(
                lambda res: QMessageBox.information(self, "nwipe abgeschlossen", res.summary)
            )
            self._job_worker.start()

    def _launch_gparted(self) -> None:
        if shutil.which("gparted"):
            subprocess.Popen(["gparted"])
        elif shutil.which("pkexec"):
            subprocess.Popen(["pkexec", "gparted"])
        else:
            QMessageBox.warning(
                self,
                "GParted nicht gefunden",
                "GParted ist in dieser Umgebung nicht installiert (im AI-Cilla Live-ISO vorinstalliert).",
            )
