"""Backup & Sync Studio: haZii-styled Rescuezilla workflow with rsync & Clonezilla/Partclone."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from reszii_core import (
    ClonezillaJobConfig,
    ProgressEvent,
    ResZiiEngine,
    RsyncJobConfig,
    format_bytes,
)

from ..safety_dialog import SafetyGateDialog
from ..theme import COLORS
from ..widgets import BentoCard, HaziiCheckBox, PageHeader, SegmentedSwitch
from ..workers import CallableWorker, JobExecutionWorker, write_job_running


class BackupSyncView(QWidget):
    """Unified manual Backup & Sync view with File-Sync (rsync) & System-Image (Clonezilla/Partclone)."""

    log_message = Signal(str, str)  # (message, level)
    busy_changed = Signal(bool, str)  # (is_busy, status_text)

    def __init__(self, engine: ResZiiEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._active_worker: JobExecutionWorker | None = None
        self._aux_worker: CallableWorker | None = None
        self._plan_worker: CallableWorker | None = None
        self._mounted_explorer_session_id: str | None = None
        self._dry_run_forced = False
        self._build_ui()

    def set_dry_run_mode(self, enabled: bool) -> None:
        self._dry_run_forced = enabled

    def set_mode(self, index: int) -> None:
        """Switch between 0 = rsync and 1 = Clonezilla/Partclone."""
        self.mode_switch.set_current(index, emit=False)
        self._switch_engine(index)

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

        # Page Header + VoZii-style Segmented Mode Switch
        self.header = PageHeader(
            "// SICHERUNG",
            "Backup, Sync & Klonen",
            "Fehlertoleranter Datei-Sync via rsync oder 100 % ocs-kompatible System-Images via Clonezilla & Partclone.",
        )
        self.mode_switch = SegmentedSwitch(["Datei-Sync (rsync)", "System-Image (Clonezilla)"])
        self.mode_switch.changed.connect(self._switch_engine)
        self.header.add_action(self.mode_switch)
        root.addWidget(self.header)

        # Stacked Mode Pages
        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(self._build_rsync_page())
        self.mode_stack.addWidget(self._build_clonezilla_page())
        root.addWidget(self.mode_stack)

        # Shared Live Progress & Telemetry Bento Card
        prog_card = BentoCard("// LIVE-TELEMETRIE", "Fortschritt & Durchsatz")
        telemetry_row = QHBoxLayout()
        telemetry_row.setSpacing(16)

        self.lbl_phase = QLabel("Bereit")
        self.lbl_phase.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {COLORS['text_bright']};"
        )
        self.lbl_speed = QLabel("Durchsatz: – MB/s")
        self.lbl_speed.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {COLORS['cyan']};"
        )
        self.lbl_eta = QLabel("Restzeit: –")
        self.lbl_eta.setObjectName("MonoMuted")

        self.btn_cancel = QPushButton("Abbrechen")
        self.btn_cancel.setProperty("variant", "danger")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_cancel.clicked.connect(self._cancel_active_job)

        telemetry_row.addWidget(self.lbl_phase, 1)
        telemetry_row.addWidget(self.lbl_speed)
        telemetry_row.addWidget(self.lbl_eta)
        telemetry_row.addWidget(self.btn_cancel)
        prog_card.body_layout.addLayout(telemetry_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("JobProgressBar")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%p %")
        prog_card.body_layout.addWidget(self.progress_bar)

        root.addWidget(prog_card)
        root.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

    def _switch_engine(self, index: int) -> None:
        self.mode_stack.setCurrentIndex(index)
        if index == 0:
            self.header.eyebrow_lbl.setText("// SICHERUNG · RSYNC")
        else:
            self.header.eyebrow_lbl.setText("// SICHERUNG · CLONEZILLA")
            self.refresh_drives()

    # ------------------------------------------------------------------
    # Page 0: File-Level Sync & Backup (rsync)
    # ------------------------------------------------------------------
    def _build_rsync_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        cfg_card = BentoCard(
            "// DATEI-SYNC",
            "rsync-Backup & Inkrementelle Snapshots",
        )
        hint = QLabel("Standard-Flags: -aAXHv --info=progress2 --partial --human-readable (erhält ACLs, xattrs & Symlinks)")
        hint.setObjectName("MonoMuted")
        cfg_card.body_layout.addWidget(hint)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        src_row = QHBoxLayout()
        src_row.setSpacing(8)
        self.rs_source = QLineEdit()
        self.rs_source.setPlaceholderText("/mnt/source/home/")
        btn_src = QPushButton("Wählen…")
        btn_src.setProperty("variant", "chip")
        btn_src.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_src.clicked.connect(lambda: self._pick_dir(self.rs_source))
        src_row.addWidget(self.rs_source, 1)
        src_row.addWidget(btn_src)
        form.addRow("Quelle:", src_row)

        dst_row = QHBoxLayout()
        dst_row.setSpacing(8)
        self.rs_dest = QLineEdit()
        self.rs_dest.setPlaceholderText("/mnt/nas/backups oder user@nas:/backups")
        btn_dst = QPushButton("Wählen…")
        btn_dst.setProperty("variant", "chip")
        btn_dst.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_dst.clicked.connect(lambda: self._pick_dir(self.rs_dest))
        dst_row.addWidget(self.rs_dest, 1)
        dst_row.addWidget(btn_dst)
        form.addRow("Ziel:", dst_row)

        opts_grid = QGridLayout()
        opts_grid.setContentsMargins(0, 2, 0, 2)
        opts_grid.setHorizontalSpacing(22)
        opts_grid.setVerticalSpacing(6)
        self.rs_chk_snapshot = HaziiCheckBox("Inkrementeller Snapshot (--link-dest)")
        self.rs_chk_snapshot.setChecked(True)
        self.rs_chk_resume = HaziiCheckBox("Resume (--partial --append-verify)")
        self.rs_chk_checksum = HaziiCheckBox("Prüfsumme (--checksum)")
        self.rs_chk_delete = HaziiCheckBox("Ziel bereinigen (--delete)")
        opts_grid.addWidget(self.rs_chk_snapshot, 0, 0)
        opts_grid.addWidget(self.rs_chk_resume, 0, 1)
        opts_grid.addWidget(self.rs_chk_checksum, 1, 0)
        opts_grid.addWidget(self.rs_chk_delete, 1, 1)
        opts_grid.setColumnStretch(0, 1)
        opts_grid.setColumnStretch(1, 1)
        form.addRow("Optionen:", opts_grid)

        self.rs_excludes = QLineEdit()
        self.rs_excludes.setPlaceholderText("Kommagetrennte Ausschlüsse, z. B. *.tmp, .cache/, Trash/")
        form.addRow("Ausschließen:", self.rs_excludes)

        cfg_card.body_layout.addLayout(form)
        layout.addWidget(cfg_card)

        # Dry-Run preview card
        dry_card = BentoCard("// VORSCHAU & FREIGABE", "Pflicht-Dry-Run vor Schreibzugriff")
        self.lbl_dry_preview = QLabel(
            "Noch keine Dry-Run-Simulation durchgeführt. Starte 'Dry-Run Vorschau', um Dateianzahl "
            "und exaktes Transfervolumen vorab zu berechnen."
        )
        self.lbl_dry_preview.setWordWrap(True)
        self.lbl_dry_preview.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {COLORS['text_dim']};"
        )
        dry_card.body_layout.addWidget(self.lbl_dry_preview)

        act_row = QHBoxLayout()
        act_row.setSpacing(10)
        btn_dry = QPushButton("Dry-Run Vorschau berechnen")
        btn_dry.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_dry.clicked.connect(self._run_rsync_dry_run)

        btn_start = QPushButton("Pre-Flight && rsync Backup starten")
        btn_start.setProperty("variant", "primary")
        btn_start.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_start.clicked.connect(self._plan_and_start_rsync)

        act_row.addWidget(btn_dry)
        act_row.addStretch()
        act_row.addWidget(btn_start)
        dry_card.body_layout.addLayout(act_row)

        layout.addWidget(dry_card)
        layout.addStretch()
        return page

    # ------------------------------------------------------------------
    # Page 1: System-Image (Clonezilla / Partclone) + Image Explorer
    # ------------------------------------------------------------------
    def _build_clonezilla_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        # Detected drives card (Rescuezilla + WinZii WzDataGrid)
        drv_card = BentoCard("// DATENTRÄGER", "Erkannte Laufwerke (lsblk + blkid)")
        btn_refresh = QPushButton("Aktualisieren")
        btn_refresh.setProperty("variant", "chip")
        btn_refresh.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_refresh.clicked.connect(self.refresh_drives)
        drv_card.header_actions.addWidget(btn_refresh)

        self.drive_table = QTableWidget(0, 6)
        self.drive_table.setHorizontalHeaderLabels(
            ["GERÄT", "MODELL", "SERIENNUMMER", "KAPAZITÄT", "TABELLE", "PARTITIONEN"]
        )
        self.drive_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.drive_table.verticalHeader().setVisible(False)
        self.drive_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.drive_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.drive_table.setAlternatingRowColors(True)
        self.drive_table.setMinimumHeight(130)
        self.drive_table.setMaximumHeight(165)
        drv_card.body_layout.addWidget(self.drive_table)

        drv_btns = QHBoxLayout()
        drv_btns.setSpacing(8)
        btn_as_src = QPushButton("Markiertes Gerät als Quelle")
        btn_as_src.setProperty("variant", "chip")
        btn_as_src.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_as_src.clicked.connect(lambda: self._fill_from_selected_drive(self.cz_source))

        btn_as_dst = QPushButton("Markiertes Gerät als Ziel")
        btn_as_dst.setProperty("variant", "chip")
        btn_as_dst.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_as_dst.clicked.connect(lambda: self._fill_from_selected_drive(self.cz_target))

        drv_btns.addWidget(btn_as_src)
        drv_btns.addWidget(btn_as_dst)
        drv_btns.addStretch()
        drv_card.body_layout.addLayout(drv_btns)
        layout.addWidget(drv_card)

        # Clonezilla job card
        cz_card = BentoCard("// BLOCK-LEVEL IMAGE", "Clonezilla / Partclone Aufgabe (100 % ocs-kompatibel)")
        form = QFormLayout()
        form.setSpacing(10)

        self.cz_mode = QComboBox()
        self.cz_mode.addItem("Disk-to-Image sichern (savedisk)", "savedisk")
        self.cz_mode.addItem("Partitionen sichern (saveparts)", "saveparts")
        self.cz_mode.addItem("Image-to-Disk wiederherstellen (restoredisk)", "restoredisk")
        self.cz_mode.addItem("Device-to-Device klonen (clone)", "clone")
        form.addRow("Modus:", self.cz_mode)

        self.cz_source = QLineEdit()
        self.cz_source.setPlaceholderText("/dev/nvme0n1 (oder Image-Name bei Restore)")
        form.addRow("Quelle:", self.cz_source)

        self.cz_target = QLineEdit()
        self.cz_target.setPlaceholderText("backup-2026-12-02 (oder /dev/sdb bei Restore/Clone)")
        form.addRow("Ziel:", self.cz_target)

        repo_row = QHBoxLayout()
        repo_row.setSpacing(8)
        self.cz_repo = QLineEdit("/home/partimag")
        btn_repo = QPushButton("Wählen…")
        btn_repo.setProperty("variant", "chip")
        btn_repo.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_repo.clicked.connect(lambda: self._pick_dir(self.cz_repo))
        repo_row.addWidget(self.cz_repo, 1)
        repo_row.addWidget(btn_repo)
        form.addRow("Image-Repository:", repo_row)

        opt_col = QVBoxLayout()
        opt_col.setContentsMargins(0, 2, 0, 2)
        opt_col.setSpacing(6)

        comp_row = QHBoxLayout()
        comp_row.setSpacing(12)
        self.cz_comp = QComboBox()
        self.cz_comp.addItems(["zstd", "gzip", "xz", "uncompressed"])
        self.cz_comp.setMinimumWidth(130)
        self.cz_use_ocs = HaziiCheckBox("Natives ocs-sr verwenden")
        self.cz_use_ocs.setChecked(True)
        comp_row.addWidget(QLabel("Kompression:"))
        comp_row.addWidget(self.cz_comp)
        comp_row.addWidget(self.cz_use_ocs)
        comp_row.addStretch()
        opt_col.addLayout(comp_row)

        chk_row = QHBoxLayout()
        chk_row.setSpacing(18)
        self.cz_verify = HaziiCheckBox("Nach Backup verifizieren (chkimg)")
        self.cz_verify.setChecked(True)
        self.cz_rescue = HaziiCheckBox("Rescue-Modus (defekte Sektoren überspringen)")
        chk_row.addWidget(self.cz_verify)
        chk_row.addWidget(self.cz_rescue)
        chk_row.addStretch()
        opt_col.addLayout(chk_row)

        form.addRow("Optionen:", opt_col)
        cz_card.body_layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_verify = QPushButton("Image verifizieren (chkimg)")
        btn_verify.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_verify.clicked.connect(self._verify_clonezilla_image)

        self.btn_explore = QPushButton("Image-Explorer (Mount RO)")
        self.btn_explore.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_explore.clicked.connect(self._toggle_image_explorer)

        btn_run_cz = QPushButton("Pre-Flight && Clonezilla-Job starten")
        btn_run_cz.setProperty("variant", "primary")
        btn_run_cz.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_run_cz.clicked.connect(self._plan_and_start_clonezilla)

        btn_row.addWidget(btn_verify)
        btn_row.addWidget(self.btn_explore)
        btn_row.addStretch()
        btn_row.addWidget(btn_run_cz)
        cz_card.body_layout.addLayout(btn_row)

        layout.addWidget(cz_card)
        return page

    # ------------------------------------------------------------------
    # Actions & Telemetry
    # ------------------------------------------------------------------
    def _pick_dir(self, target_edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Verzeichnis wählen")
        if chosen:
            target_edit.setText(chosen)

    def _emit_log(self, text: str, level: str = "info") -> None:
        self.log_message.emit(text, level)

    def _on_progress(self, ev: ProgressEvent) -> None:
        self.progress_bar.setValue(int(ev.percent))
        phase_txt = f"{ev.phase} ({ev.current_item})" if ev.current_item else ev.phase
        self.lbl_phase.setText(phase_txt)
        if ev.speed_mb_s is not None:
            self.lbl_speed.setText(f"Durchsatz: {ev.speed_mb_s:.2f} MB/s")
        if ev.eta_seconds is not None:
            mins, secs = divmod(ev.eta_seconds, 60)
            self.lbl_eta.setText(f"Restzeit: {mins:02d}:{secs:02d}")

    def _build_rsync_config(self) -> RsyncJobConfig:
        excludes = [x.strip() for x in self.rs_excludes.text().split(",") if x.strip()]
        return RsyncJobConfig(
            source=self.rs_source.text().strip(),
            destination=self.rs_dest.text().strip(),
            incremental_snapshot=self.rs_chk_snapshot.isChecked(),
            resume_partial=self.rs_chk_resume.isChecked(),
            verify_checksum=self.rs_chk_checksum.isChecked(),
            delete_extraneous=self.rs_chk_delete.isChecked(),
            excludes=excludes,
        )

    def _run_rsync_dry_run(self) -> None:
        cfg = self._build_rsync_config()
        if not cfg.source or not cfg.destination:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Quelle und Ziel für rsync angeben.")
            return
        self.lbl_dry_preview.setText("Berechne Dry-Run-Simulation…")
        self._emit_log(f"Starte rsync Dry-Run: {cfg.source} -> {cfg.destination}", "test")
        self._aux_worker = CallableWorker(self.engine.rsync.dry_run, cfg)
        self._aux_worker.finished_ok.connect(self._on_dry_run_done)
        self._aux_worker.failed.connect(self._on_dry_run_failed)
        self._aux_worker.start()

    def _on_dry_run_done(self, payload) -> None:
        stats, cmd = payload
        self.lbl_dry_preview.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {COLORS['green']};"
        )
        self.lbl_dry_preview.setText(
            f"Dateien gesamt: {stats.total_files}  ·  Zu übertragen: {stats.transferred_files}  ·  "
            f"Transfervolumen: {format_bytes(stats.total_transferred_bytes)}  ·  "
            f"Gesamtgröße: {format_bytes(stats.total_file_size_bytes)}"
        )
        self._emit_log(f"Dry-Run OK: {cmd}", "ok")

    def _on_dry_run_failed(self, err: str) -> None:
        msg = err.splitlines()[0]
        self.lbl_dry_preview.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {COLORS['red_text']};"
        )
        self.lbl_dry_preview.setText(f"Dry-Run-Fehler: {msg}")
        self._emit_log(f"Dry-Run fehlgeschlagen: {msg}", "err")

    def _plan_and_start_rsync(self) -> None:
        cfg = self._build_rsync_config()
        if not cfg.source or not cfg.destination:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Quelle und Ziel für rsync angeben.")
            return
        if self._dry_run_forced:
            self._emit_log(
                "Testmodus aktiv: Schreibzugriff blockiert — führe stattdessen Dry-Run-Simulation aus.",
                "test",
            )
            self._run_rsync_dry_run()
            return

        def _approve(plan) -> None:
            dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
            if dlg.exec() and dlg.approval_token:
                token = dlg.approval_token
                self._emit_log(f"Safety-Gate freigegeben ({plan.plan_id}): Starte rsync-Backup.", "ok")
                self._start_job_worker(
                    lambda **kw: self.engine.rsync.execute_plan(plan.plan_id, token, **kw),
                    "rsync-Backup läuft…",
                )

        # The dry run walks the whole source tree: minutes on large disks, so never on the GUI thread
        self._plan_async(
            lambda: self.engine.rsync.plan_backup(cfg, run_dry_run=True),
            _approve,
            "Pre-Flight & Dry-Run laufen…",
            "Pre-Flight / Dry-Run Fehler",
        )

    def _plan_async(self, plan_fn, on_plan, status_label: str, error_title: str) -> None:
        """Build an ActionPlan in a worker thread and hand it to `on_plan` on the GUI thread."""
        if self._plan_worker is not None and self._plan_worker.isRunning():
            QMessageBox.information(self, "Planung läuft", "Die Prüfung läuft bereits. Bitte einen Moment warten.")
            return
        if write_job_running():
            QMessageBox.warning(self, "Job aktiv", "Es läuft bereits eine Aufgabe. Bitte warten oder abbrechen.")
            return
        self.lbl_phase.setText(status_label)
        self.progress_bar.setRange(0, 0)  # indeterminate while planning
        self.busy_changed.emit(True, status_label)

        def _idle() -> None:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.lbl_phase.setText("Bereit")
            self.busy_changed.emit(False, "Bereit")

        def _done(plan) -> None:
            _idle()
            on_plan(plan)

        def _failed(err: str) -> None:
            _idle()
            msg = err.splitlines()[0]
            self._emit_log(f"Planung abgebrochen: {msg}", "err")
            QMessageBox.critical(self, error_title, msg)

        self._plan_worker = CallableWorker(plan_fn)
        self._plan_worker.finished_ok.connect(_done)
        self._plan_worker.failed.connect(_failed)
        self._plan_worker.start()

    def refresh_drives(self) -> None:
        self._aux_worker = CallableWorker(self.engine.storage.inspect)
        self._aux_worker.finished_ok.connect(self._populate_drive_table)
        self._aux_worker.failed.connect(
            lambda err: self._emit_log(f"lsblk-Scan: {err.splitlines()[0]}", "warn")
        )
        self._aux_worker.start()

    def _populate_drive_table(self, topo) -> None:
        self.drive_table.setRowCount(0)
        for dev in topo.devices:
            row = self.drive_table.rowCount()
            self.drive_table.insertRow(row)
            parts_desc = ", ".join(f"{p.kname}({p.fstype or '?'})" for p in dev.partitions)
            values = [
                dev.device,
                dev.model,
                dev.serial,
                dev.human_size,
                dev.partition_table or "-",
                parts_desc or "-",
            ]
            for col, val in enumerate(values):
                self.drive_table.setItem(row, col, QTableWidgetItem(val))
        self._emit_log(f"Laufwerkstabelle aktualisiert ({len(topo.devices)} Geräte).", "info")

    def _plan_and_start_clonezilla(self) -> None:
        src = self.cz_source.text().strip()
        dst = self.cz_target.text().strip()
        if not src or not dst:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Quelle und Ziel für den Clonezilla-Job angeben.")
            return
        if self._dry_run_forced:
            self._emit_log(
                f"Testmodus aktiv: Clonezilla-Job ({self.cz_mode.currentData()} {src} -> {dst}) nur simuliert.",
                "test",
            )
            QMessageBox.information(
                self,
                "Testmodus aktiv",
                "Im Testmodus werden keine Block-Level-Schreibvorgänge gestartet.\n"
                "Deaktiviere 'Testmodus' in der Statusleiste für echte Clonezilla-Ausführung.",
            )
            return

        cfg = ClonezillaJobConfig(
            mode=self.cz_mode.currentData(),
            source=src,
            target=dst,
            image_repo_dir=self.cz_repo.text().strip() or "/home/partimag",
            compression=self.cz_comp.currentText(),
            use_ocs_sr=self.cz_use_ocs.isChecked(),
            verify_after_save=self.cz_verify.isChecked(),
            rescue_mode=self.cz_rescue.isChecked(),
        )

        def _approve(plan) -> None:
            dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
            if dlg.exec() and dlg.approval_token:
                token = dlg.approval_token
                self._emit_log(f"Safety-Gate freigegeben ({plan.plan_id}): Starte Clonezilla-Job.", "ok")
                self._start_job_worker(
                    lambda **kw: self.engine.clonezilla.execute_plan(plan.plan_id, token, **kw),
                    f"Clonezilla ({cfg.mode}) läuft…",
                )

        # Errors such as an invalid image name surface through the worker's failed signal
        self._plan_async(
            lambda: self.engine.clonezilla.plan_job(cfg),
            _approve,
            "Pre-Flight-Prüfung läuft…",
            "Clonezilla-Job nicht möglich",
        )

    def _verify_clonezilla_image(self) -> None:
        img_dir = QFileDialog.getExistingDirectory(self, "Clonezilla-Image-Verzeichnis zum Prüfen wählen")
        if not img_dir:
            return
        self._emit_log(f"Verifiziere Clonezilla-Image: {img_dir}", "info")
        self._start_job_worker(
            lambda **kw: self.engine.clonezilla.verify_image(
                img_dir,
                on_progress=kw.get("on_progress"),
                cancel_event=kw.get("cancel_event"),
            ),
            "Image-Verifikation läuft…",
        )

    def _fill_from_selected_drive(self, target_edit: QLineEdit) -> None:
        row = self.drive_table.currentRow()
        if row < 0:
            QMessageBox.information(
                self, "Kein Laufwerk gewählt", "Bitte zuerst eine Zeile in der Laufwerkstabelle markieren."
            )
            return
        item = self.drive_table.item(row, 0)
        if item:
            target_edit.setText(item.text())

    def _toggle_image_explorer(self) -> None:
        if self._mounted_explorer_session_id:
            try:
                self.engine.image_explorer.unmount_partition(self._mounted_explorer_session_id)
            except RuntimeError as exc:  # still in use, e.g. open in the file manager
                self._emit_log(str(exc), "err")
                QMessageBox.warning(self, "Image-Explorer", str(exc))
                return
            self._mounted_explorer_session_id = None
            self.btn_explore.setText("Image-Explorer (Mount RO)")
            self._emit_log("Image-Explorer: Partition sicher ausgehängt.", "ok")
            return

        img_dir = QFileDialog.getExistingDirectory(self, "Clonezilla-Image-Verzeichnis wählen")
        if not img_dir:
            return
        try:
            info = self.engine.clonezilla.inspect_image(img_dir)
            mountable = [p for p in info.partitions if p.image_type == "partclone"]
            if not mountable:
                QMessageBox.warning(self, "Image-Explorer", "Keine mountbare Partclone-Partition im Image gefunden.")
                return
            if len(mountable) == 1:
                part_name = mountable[0].partition_name
            else:
                labels = [
                    f"{p.partition_name} ({p.filesystem}, {p.compression}, {format_bytes(p.estimated_size_bytes)})"
                    for p in mountable
                ]
                chosen, ok = QInputDialog.getItem(
                    self,
                    "Partition wählen",
                    "Welche Partition soll im Image-Explorer (read-only) eingebunden werden?",
                    labels,
                    0,
                    False,
                )
                if not ok:
                    return
                part_name = mountable[labels.index(chosen)].partition_name

            sess = self.engine.image_explorer.mount_partition(img_dir, part_name)
            self._mounted_explorer_session_id = sess.session_id
            self.btn_explore.setText(f"Image aushängen ({part_name})")
            self._emit_log(f"Image-Explorer: {part_name} read-only gemountet unter {sess.mountpoint}", "ok")
            QMessageBox.information(
                self,
                "Image-Explorer bereit",
                f"Partition '{part_name}' wurde read-only eingebunden unter:\n{sess.mountpoint}",
            )
        except Exception as exc:
            self._emit_log(f"Image-Explorer Fehler: {exc}", "err")
            QMessageBox.critical(self, "Image-Explorer Fehler", str(exc))

    def _start_job_worker(self, run_fn, status_label: str) -> None:
        if write_job_running():
            # Also covers jobs started from the Rescue view or an AI card: never two writers at once.
            QMessageBox.warning(self, "Job aktiv", "Es läuft bereits eine Aufgabe. Bitte warten oder abbrechen.")
            return
        self.progress_bar.setValue(0)
        self.btn_cancel.setEnabled(True)
        self.lbl_phase.setText(status_label)
        self.busy_changed.emit(True, status_label)
        self._active_worker = JobExecutionWorker(run_fn)
        self._active_worker.progress.connect(self._on_progress)
        self._active_worker.log_line.connect(lambda line: self._emit_log(line, "info"))
        self._active_worker.finished_job.connect(self._on_job_finished)
        self._active_worker.failed.connect(self._on_job_failed)
        self._active_worker.start()

    def _cancel_active_job(self) -> None:
        if self._active_worker and self._active_worker.isRunning():
            self._active_worker.request_cancel()
            self._emit_log("Abbruchsignal an laufenden Prozess gesendet…", "warn")

    def _on_job_finished(self, res) -> None:
        self.btn_cancel.setEnabled(False)
        self.progress_bar.setValue(100 if res.success else self.progress_bar.value())
        self.lbl_phase.setText("Erfolgreich abgeschlossen" if res.success else "Fehlgeschlagen")
        self.busy_changed.emit(False, "Bereit")
        self._emit_log(res.summary, "ok" if res.success else "err")
        if not res.success and res.error_message:
            self._emit_log(res.error_message, "err")

    def _on_job_failed(self, err: str) -> None:
        self.btn_cancel.setEnabled(False)
        self.lbl_phase.setText("Fehler")
        self.busy_changed.emit(False, "Bereit")
        self._emit_log(f"Ausnahme: {err.splitlines()[0]}", "err")
