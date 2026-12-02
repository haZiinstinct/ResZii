"""Backup & Sync Studio: Rescuezilla-style wizard with Clonezilla/Partclone & rsync toggle."""

from __future__ import annotations

from aicilla_core import (
    AiCillaEngine,
    ClonezillaJobConfig,
    ProgressEvent,
    RsyncJobConfig,
    format_bytes,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..safety_dialog import SafetyGateDialog
from ..workers import CallableWorker, JobExecutionWorker


class BackupSyncView(QWidget):
    """Unified manual Backup & Sync view with System-Image (Clonezilla/Partclone) & File-Sync (rsync)."""

    def __init__(self, engine: AiCillaEngine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._active_worker: JobExecutionWorker | None = None
        self._aux_worker: CallableWorker | None = None
        self._mounted_explorer_session_id: str | None = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Header + prominent mode switch
        top_row = QHBoxLayout()
        title = QLabel("Backup, Sync & Klonen (Manueller Modus)")
        title.setObjectName("SectionTitle")
        top_row.addWidget(title)
        top_row.addStretch()

        self.btn_mode_rsync = QPushButton("Datei-Sync (rsync)")
        self.btn_mode_rsync.setCheckable(True)
        self.btn_mode_rsync.setChecked(True)
        self.btn_mode_rsync.setProperty("variant", "primary")
        self.btn_mode_rsync.clicked.connect(lambda: self._switch_engine(0))

        self.btn_mode_clonezilla = QPushButton("System-Image (Clonezilla / Partclone)")
        self.btn_mode_clonezilla.setCheckable(True)
        self.btn_mode_clonezilla.clicked.connect(lambda: self._switch_engine(1))

        top_row.addWidget(self.btn_mode_rsync)
        top_row.addWidget(self.btn_mode_clonezilla)
        root.addLayout(top_row)

        # Stacked mode pages
        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(self._build_rsync_page())
        self.mode_stack.addWidget(self._build_clonezilla_page())
        root.addWidget(self.mode_stack, 1)

        # Live Telemetry + Progress + Log Console (shared)
        prog_box = QGroupBox("Live-Fortschritt, Durchsatz & Log")
        prog_layout = QVBoxLayout(prog_box)

        telemetry_row = QHBoxLayout()
        self.lbl_phase = QLabel("Status: Bereit")
        self.lbl_speed = QLabel("Durchsatz: – MB/s")
        self.lbl_eta = QLabel("Restzeit: –")
        self.btn_cancel = QPushButton("Abbrechen")
        self.btn_cancel.setProperty("variant", "danger")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_active_job)

        telemetry_row.addWidget(self.lbl_phase, 1)
        telemetry_row.addWidget(self.lbl_speed)
        telemetry_row.addWidget(self.lbl_eta)
        telemetry_row.addWidget(self.btn_cancel)
        prog_layout.addLayout(telemetry_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        prog_layout.addWidget(self.progress_bar)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setMaximumHeight(150)
        self.log_console.setStyleSheet("font-family: 'JetBrains Mono', 'DejaVu Sans Mono', monospace; font-size: 12px;")
        prog_layout.addWidget(self.log_console)

        root.addWidget(prog_box)

    def _switch_engine(self, index: int) -> None:
        self.mode_stack.setCurrentIndex(index)
        self.btn_mode_rsync.setChecked(index == 0)
        self.btn_mode_clonezilla.setChecked(index == 1)
        self.btn_mode_rsync.setProperty("variant", "primary" if index == 0 else "")
        self.btn_mode_clonezilla.setProperty("variant", "primary" if index == 1 else "")
        self.btn_mode_rsync.style().unpolish(self.btn_mode_rsync)
        self.btn_mode_rsync.style().polish(self.btn_mode_rsync)
        self.btn_mode_clonezilla.style().unpolish(self.btn_mode_clonezilla)
        self.btn_mode_clonezilla.style().polish(self.btn_mode_clonezilla)
        if index == 1:
            self.refresh_drives()

    # ------------------------------------------------------------------
    # Page 0: File-Level Sync & Backup (rsync)
    # ------------------------------------------------------------------
    def _build_rsync_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        cfg_box = QGroupBox("rsync-Backup & Inkrementelle Snapshots (-aAXHv --info=progress2 --partial)")
        form = QFormLayout(cfg_box)

        src_row = QHBoxLayout()
        self.rs_source = QLineEdit()
        self.rs_source.setPlaceholderText("/mnt/source/home/")
        btn_src = QPushButton("Wählen…")
        btn_src.clicked.connect(lambda: self._pick_dir(self.rs_source))
        src_row.addWidget(self.rs_source, 1)
        src_row.addWidget(btn_src)
        form.addRow("Quelle:", src_row)

        dst_row = QHBoxLayout()
        self.rs_dest = QLineEdit()
        self.rs_dest.setPlaceholderText("/mnt/nas/backups oder user@nas:/backups")
        btn_dst = QPushButton("Wählen…")
        btn_dst.clicked.connect(lambda: self._pick_dir(self.rs_dest))
        dst_row.addWidget(self.rs_dest, 1)
        dst_row.addWidget(btn_dst)
        form.addRow("Ziel:", dst_row)

        opts_row = QHBoxLayout()
        self.rs_chk_snapshot = QCheckBox("Inkrementeller Snapshot (--link-dest)")
        self.rs_chk_snapshot.setChecked(True)
        self.rs_chk_resume = QCheckBox("Resume (--partial --append-verify)")
        self.rs_chk_checksum = QCheckBox("Prüfsumme (--checksum)")
        self.rs_chk_delete = QCheckBox("Ziel bereinigen (--delete)")
        opts_row.addWidget(self.rs_chk_snapshot)
        opts_row.addWidget(self.rs_chk_resume)
        opts_row.addWidget(self.rs_chk_checksum)
        opts_row.addWidget(self.rs_chk_delete)
        form.addRow("Optionen:", opts_row)

        self.rs_excludes = QLineEdit()
        self.rs_excludes.setPlaceholderText("Kommagetrennte Ausschlüsse, z. B. *.tmp, .cache/, Trash/")
        form.addRow("Ausschließen:", self.rs_excludes)

        layout.addWidget(cfg_box)

        # Dry-Run preview card
        dry_box = QGroupBox("Dry-Run-Vorschau (Pflicht vor Start)")
        dry_layout = QVBoxLayout(dry_box)
        self.lbl_dry_preview = QLabel(
            "Noch keine Dry-Run-Simulation durchgeführt. Klicke auf 'Dry-Run Vorschau', um Dateianzahl "
            "und exakte Datenmenge vorab zu berechnen."
        )
        self.lbl_dry_preview.setWordWrap(True)
        dry_layout.addWidget(self.lbl_dry_preview)

        act_row = QHBoxLayout()
        btn_dry = QPushButton("Dry-Run Vorschau berechnen")
        btn_dry.clicked.connect(self._run_rsync_dry_run)

        btn_start = QPushButton("Pre-Flight & rsync Backup starten")
        btn_start.setProperty("variant", "success")
        btn_start.clicked.connect(self._plan_and_start_rsync)

        act_row.addWidget(btn_dry)
        act_row.addStretch()
        act_row.addWidget(btn_start)
        dry_layout.addLayout(act_row)

        layout.addWidget(dry_box)
        layout.addStretch()
        return page

    # ------------------------------------------------------------------
    # Page 1: System-Image (Clonezilla / Partclone) + Image Explorer
    # ------------------------------------------------------------------
    def _build_clonezilla_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        # Detected drives table (Rescuezilla-style)
        drv_box = QGroupBox("Erkannte Datenträger (lsblk + blkid)")
        drv_layout = QVBoxLayout(drv_box)
        self.drive_table = QTableWidget(0, 6)
        self.drive_table.setHorizontalHeaderLabels(
            ["Gerät", "Modell", "Seriennummer", "Kapazität", "Tabelle", "Partitionen"]
        )
        self.drive_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.drive_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.drive_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.drive_table.setMaximumHeight(140)
        drv_layout.addWidget(self.drive_table)

        drv_btns = QHBoxLayout()
        btn_as_src = QPushButton("Markiertes Gerät als Quelle")
        btn_as_src.clicked.connect(lambda: self._fill_from_selected_drive(self.cz_source))
        btn_as_dst = QPushButton("Markiertes Gerät als Ziel")
        btn_as_dst.clicked.connect(lambda: self._fill_from_selected_drive(self.cz_target))
        btn_refresh = QPushButton("Laufwerke aktualisieren")
        btn_refresh.clicked.connect(self.refresh_drives)
        drv_btns.addWidget(btn_as_src)
        drv_btns.addWidget(btn_as_dst)
        drv_btns.addStretch()
        drv_btns.addWidget(btn_refresh)
        drv_layout.addLayout(drv_btns)
        layout.addWidget(drv_box)

        # Clonezilla job form
        cz_box = QGroupBox("Clonezilla / Partclone Aufgabe (100 % ocs-kompatibel)")
        form = QFormLayout(cz_box)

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
        self.cz_repo = QLineEdit("/home/partimag")
        btn_repo = QPushButton("Wählen…")
        btn_repo.clicked.connect(lambda: self._pick_dir(self.cz_repo))
        repo_row.addWidget(self.cz_repo, 1)
        repo_row.addWidget(btn_repo)
        form.addRow("Image-Repository:", repo_row)

        opt_row = QHBoxLayout()
        self.cz_comp = QComboBox()
        self.cz_comp.addItems(["zstd", "gzip", "xz", "uncompressed"])
        self.cz_use_ocs = QCheckBox("Natives ocs-sr verwenden")
        self.cz_use_ocs.setChecked(True)
        self.cz_rescue = QCheckBox("Rescue-Modus (defekte Sektoren überspringen)")
        opt_row.addWidget(QLabel("Kompression:"))
        opt_row.addWidget(self.cz_comp)
        opt_row.addWidget(self.cz_use_ocs)
        opt_row.addWidget(self.cz_rescue)
        form.addRow("Optionen:", opt_row)

        btn_row = QHBoxLayout()
        btn_verify = QPushButton("Image verifizieren (chkimg)")
        btn_verify.clicked.connect(self._verify_clonezilla_image)

        self.btn_explore = QPushButton("Image-Explorer (Mount RO)")
        self.btn_explore.clicked.connect(self._toggle_image_explorer)

        btn_run_cz = QPushButton("Pre-Flight & Clonezilla-Job starten")
        btn_run_cz.setProperty("variant", "success")
        btn_run_cz.clicked.connect(self._plan_and_start_clonezilla)

        btn_row.addWidget(btn_verify)
        btn_row.addWidget(self.btn_explore)
        btn_row.addStretch()
        btn_row.addWidget(btn_run_cz)
        form.addRow(btn_row)

        layout.addWidget(cz_box)
        return page

    def _pick_dir(self, target_edit: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Verzeichnis wählen")
        if chosen:
            target_edit.setText(chosen)

    def _append_log(self, text: str) -> None:
        self.log_console.appendPlainText(text)

    def _on_progress(self, ev: ProgressEvent) -> None:
        self.progress_bar.setValue(int(ev.percent))
        self.lbl_phase.setText(f"Status: {ev.phase} ({ev.current_item})" if ev.current_item else f"Status: {ev.phase}")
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
        self._aux_worker = CallableWorker(self.engine.rsync.dry_run, cfg)
        self._aux_worker.finished_ok.connect(self._on_dry_run_done)
        self._aux_worker.failed.connect(lambda err: self.lbl_dry_preview.setText(f"Dry-Run-Fehler: {err.splitlines()[0]}"))
        self._aux_worker.start()

    def _on_dry_run_done(self, payload) -> None:
        stats, cmd = payload
        self.lbl_dry_preview.setText(
            f"Dateien gesamt: {stats.total_files} | Zu übertragen: {stats.transferred_files} "
            f"| Transfervolumen: {format_bytes(stats.total_transferred_bytes)} "
            f"| Gesamtgröße: {format_bytes(stats.total_file_size_bytes)}"
        )
        self._append_log(f"[Dry-Run OK] {cmd}")

    def _plan_and_start_rsync(self) -> None:
        cfg = self._build_rsync_config()
        if not cfg.source or not cfg.destination:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Quelle und Ziel für rsync angeben.")
            return
        try:
            plan = self.engine.rsync.plan_backup(cfg, run_dry_run=True)
        except Exception as exc:
            QMessageBox.critical(self, "Pre-Flight / Dry-Run Fehler", str(exc))
            return

        dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
        if dlg.exec() and dlg.approval_token:
            token = dlg.approval_token
            self._start_job_worker(
                lambda **kw: self.engine.rsync.execute_plan(plan.plan_id, token, **kw)
            )

    def refresh_drives(self) -> None:
        self._aux_worker = CallableWorker(self.engine.storage.inspect)
        self._aux_worker.finished_ok.connect(self._populate_drive_table)
        self._aux_worker.failed.connect(lambda err: self._append_log(f"[lsblk Fehler] {err.splitlines()[0]}"))
        self._aux_worker.start()

    def _populate_drive_table(self, topo) -> None:
        self.drive_table.setRowCount(0)
        for dev in topo.devices:
            row = self.drive_table.rowCount()
            self.drive_table.insertRow(row)
            parts_desc = ", ".join(
                f"{p.kname}({p.fstype or '?'})" for p in dev.partitions
            )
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

    def _plan_and_start_clonezilla(self) -> None:
        src = self.cz_source.text().strip()
        dst = self.cz_target.text().strip()
        if not src or not dst:
            QMessageBox.warning(self, "Eingabe fehlt", "Bitte Quelle und Ziel für den Clonezilla-Job angeben.")
            return
        cfg = ClonezillaJobConfig(
            mode=self.cz_mode.currentData(),
            source=src,
            target=dst,
            image_repo_dir=self.cz_repo.text().strip() or "/home/partimag",
            compression=self.cz_comp.currentText(),
            use_ocs_sr=self.cz_use_ocs.isChecked(),
            rescue_mode=self.cz_rescue.isChecked(),
        )
        plan = self.engine.clonezilla.plan_job(cfg)
        dlg = SafetyGateDialog(self.engine.safety_gate, plan, parent=self)
        if dlg.exec() and dlg.approval_token:
            token = dlg.approval_token
            self._start_job_worker(
                lambda **kw: self.engine.clonezilla.execute_plan(plan.plan_id, token, **kw)
            )

    def _verify_clonezilla_image(self) -> None:
        img_dir = QFileDialog.getExistingDirectory(self, "Clonezilla-Image-Verzeichnis zum Prüfen wählen")
        if not img_dir:
            return
        self._start_job_worker(
            lambda **kw: self.engine.clonezilla.verify_image(
                img_dir,
                on_progress=kw.get("on_progress"),
                cancel_event=kw.get("cancel_event"),
            )
        )

    def _fill_from_selected_drive(self, target_edit: QLineEdit) -> None:
        row = self.drive_table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Kein Laufwerk gewählt", "Bitte zuerst eine Zeile in der Laufwerkstabelle markieren.")
            return
        item = self.drive_table.item(row, 0)
        if item:
            target_edit.setText(item.text())

    def _toggle_image_explorer(self) -> None:
        if self._mounted_explorer_session_id:
            self.engine.image_explorer.unmount_partition(self._mounted_explorer_session_id)
            self._mounted_explorer_session_id = None
            self.btn_explore.setText("Image-Explorer (Mount RO)")
            self._append_log("[Image-Explorer] Partition sicher ausgehängt.")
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
            self._append_log(f"[Image-Explorer] {part_name} read-only gemountet unter: {sess.mountpoint}")
            QMessageBox.information(
                self,
                "Image-Explorer bereit",
                f"Partition '{part_name}' wurde read-only eingebunden unter:\n{sess.mountpoint}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Image-Explorer Fehler", str(exc))

    def _start_job_worker(self, run_fn) -> None:
        if self._active_worker and self._active_worker.isRunning():
            QMessageBox.warning(self, "Job aktiv", "Es läuft bereits eine Aufgabe. Bitte warten oder abbrechen.")
            return
        self.progress_bar.setValue(0)
        self.btn_cancel.setEnabled(True)
        self.lbl_phase.setText("Status: Läuft…")
        self._active_worker = JobExecutionWorker(run_fn)
        self._active_worker.progress.connect(self._on_progress)
        self._active_worker.log_line.connect(self._append_log)
        self._active_worker.finished_job.connect(self._on_job_finished)
        self._active_worker.failed.connect(self._on_job_failed)
        self._active_worker.start()

    def _cancel_active_job(self) -> None:
        if self._active_worker and self._active_worker.isRunning():
            self._active_worker.request_cancel()
            self._append_log("[Abbruch] Abbruchsignal an laufenden Prozess gesendet…")

    def _on_job_finished(self, res) -> None:
        self.btn_cancel.setEnabled(False)
        self.progress_bar.setValue(100 if res.success else self.progress_bar.value())
        self.lbl_phase.setText(f"Status: {'Erfolgreich' if res.success else 'Fehlgeschlagen'}")
        self._append_log(f"[Ergebnis] {res.summary}")
        if not res.success and res.error_message:
            self._append_log(f"[Fehler] {res.error_message}")

    def _on_job_failed(self, err: str) -> None:
        self.btn_cancel.setEnabled(False)
        self.lbl_phase.setText("Status: Fehler")
        self._append_log(f"[Ausnahme] {err}")
