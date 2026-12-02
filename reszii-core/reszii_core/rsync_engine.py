"""Fault-tolerant rsync file-level backup & incremental snapshot engine."""

from __future__ import annotations

import os
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .executor import CommandExecutor, format_command
from .models import (
    ActionPlan,
    IssueSeverity,
    JobResult,
    OperationEngine,
    PreFlightIssue,
    ProgressEvent,
    RsyncDryRunStats,
    utc_now,
)
from .preflight import PreFlightChecker, is_remote_rsync_spec
from .safety import SafetyGate

_UNIT_MULT = {
    "": 1,
    "B": 1,
    "K": 1000,
    "KB": 1000,
    "KIB": 1024,
    "M": 1000**2,
    "MB": 1000**2,
    "MIB": 1024**2,
    "G": 1000**3,
    "GB": 1000**3,
    "GIB": 1024**3,
    "T": 1000**4,
    "TB": 1000**4,
    "TIB": 1024**4,
}


def _parse_size_token(value_str: str, unit_str: str = "") -> int:
    clean = value_str.replace(",", "").strip()
    num = float(clean)
    mult = _UNIT_MULT.get(unit_str.strip().upper(), 1)
    return int(num * mult)


def _parse_speed_mb_s(value_str: str, unit_str: str) -> float:
    clean = value_str.replace(",", "").strip()
    val = float(clean)
    u = unit_str.strip().upper()
    if u.startswith("GB"):
        return round(val * 1024.0, 2)
    if u.startswith("MB"):
        return round(val, 2)
    if u.startswith("KB"):
        return round(val / 1024.0, 3)
    if u.startswith("B"):
        return round(val / (1024.0 * 1024.0), 4)
    return round(val, 2)


def _parse_hms_to_seconds(hms: str) -> int | None:
    parts = hms.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        return None


def parse_rsync_progress2(line: str, operation_id: str) -> ProgressEvent | None:
    """Parse a single line from `rsync --info=progress2 --human-readable`."""
    # Example outputs:
    #   1,234,567  45%   12.34MB/s    0:01:23 (xfr#42, to-chk=10/100)
    #   1.45G  78%  110.20MB/s    0:00:12 (xfr#120, ir-chk=1002/5000)
    pattern = re.compile(
        r"^\s*([0-9][0-9,\.]*)([KMGTP]?i?B?)?\s+(\d{1,3})%\s+([0-9][0-9,\.]*)([kKMGTP]?B/s)\s+(\d+:\d{2}:\d{2})(?:\s+\(([^)]*)\))?"
    )
    m = pattern.match(line)
    if not m:
        return None
    size_val, size_unit, pct_str, speed_val, speed_unit, eta_str, extra = m.groups()
    bytes_tx = _parse_size_token(size_val, size_unit or "")
    pct = min(100.0, max(0.0, float(pct_str)))
    speed_mb_s = _parse_speed_mb_s(speed_val, speed_unit)
    eta_sec = _parse_hms_to_seconds(eta_str)

    return ProgressEvent(
        operation_id=operation_id,
        engine=OperationEngine.RSYNC,
        phase="transferring",
        percent=pct,
        bytes_transferred=bytes_tx,
        speed_mb_s=speed_mb_s,
        eta_seconds=eta_sec,
        current_item=extra or "",
        message=f"{pct:.0f}% | {speed_mb_s:.2f} MB/s | ETA {eta_str}",
        raw_line=line.strip(),
    )


def parse_rsync_stats(output: str) -> RsyncDryRunStats:
    """Parse `rsync --stats --dry-run` summary lines."""
    stats = RsyncDryRunStats(raw_output=output)

    def _extract_int(pattern: str) -> int:
        m = re.search(pattern, output, re.MULTILINE)
        if not m:
            return 0
        return int(m.group(1).replace(",", ""))

    def _extract_bytes(pattern: str) -> int:
        m = re.search(pattern, output, re.MULTILINE)
        if not m:
            return 0
        return _parse_size_token(m.group(1), m.group(2) or "")

    stats.total_files = _extract_int(r"Number of files:\s+([0-9,]+)")
    stats.created_files = _extract_int(r"Number of created files:\s+([0-9,]+)")
    stats.deleted_files = _extract_int(r"Number of deleted files:\s+([0-9,]+)")
    stats.transferred_files = _extract_int(r"Number of regular files transferred:\s+([0-9,]+)")
    stats.total_file_size_bytes = _extract_bytes(
        r"Total file size:\s+([0-9,\.]+)\s*([KMGTP]?i?B?)?\s*(?:bytes)?"
    )
    stats.total_transferred_bytes = _extract_bytes(
        r"Total transferred file size:\s+([0-9,\.]+)\s*([KMGTP]?i?B?)?\s*(?:bytes)?"
    )
    stats.literal_data_bytes = _extract_bytes(
        r"Literal data:\s+([0-9,\.]+)\s*([KMGTP]?i?B?)?\s*(?:bytes)?"
    )
    stats.matched_data_bytes = _extract_bytes(
        r"Matched data:\s+([0-9,\.]+)\s*([KMGTP]?i?B?)?\s*(?:bytes)?"
    )
    return stats


@dataclass
class RsyncJobConfig:
    source: str
    destination: str
    incremental_snapshot: bool = True
    resume_partial: bool = False
    verify_checksum: bool = False
    delete_extraneous: bool = False
    preserve_acls_xattrs: bool = True
    fat_safe_mode: bool = False
    ntfs_smb_safe_mode: bool = False
    excludes: list[str] = field(default_factory=list)
    bandwidth_limit_kbps: int | None = None
    extra_args: list[str] = field(default_factory=list)
    snapshot_name: str | None = None


class RsyncEngine:
    """Fault-tolerant rsync engine with mandatory dry-run, incremental snapshots, and Safety Gate."""

    STANDARD_FLAGS: tuple[str, ...] = ("-aAXHv", "--info=progress2", "--partial", "--human-readable")
    PORTABLE_FLAGS: tuple[str, ...] = ("-aHv", "--info=progress2", "--partial", "--human-readable")
    FAT_SAFE_FLAGS: tuple[str, ...] = (
        "-rv",
        "--times",
        "--modify-window=2",
        "--no-perms",
        "--no-owner",
        "--no-group",
        "--no-links",
        "--info=progress2",
        "--partial",
        "--human-readable",
    )
    NTFS_SMB_SAFE_FLAGS: tuple[str, ...] = (
        "-rltHv",
        "--modify-window=1",
        "--no-perms",
        "--no-owner",
        "--no-group",
        "--info=progress2",
        "--partial",
        "--human-readable",
    )
    FAT_FSTYPES: frozenset[str] = frozenset({"vfat", "fat", "msdos", "exfat"})
    NTFS_SMB_FSTYPES: frozenset[str] = frozenset({"ntfs", "ntfs3", "fuseblk", "cifs", "smb3", "smbfs"})
    NON_POSIX_FSTYPES: frozenset[str] = FAT_FSTYPES | NTFS_SMB_FSTYPES

    def __init__(
        self,
        executor: CommandExecutor | None = None,
        preflight: PreFlightChecker | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        self.executor = executor or CommandExecutor()
        self.preflight = preflight or PreFlightChecker(self.executor)
        self.safety_gate = safety_gate or SafetyGate()

    def detect_destination_fstype(self, destination: str) -> str:
        """Detect filesystem type of a local destination path via `findmnt -no FSTYPE`."""
        if is_remote_rsync_spec(destination):
            return ""
        candidate = Path(destination)
        while not candidate.exists() and candidate.parent != candidate:
            candidate = candidate.parent
        res = self.executor.run(["findmnt", "-no", "FSTYPE", "-T", str(candidate)], timeout=10)
        if res.returncode != 0 or not res.stdout.strip():
            return ""
        return res.stdout.strip().splitlines()[0].strip().lower()

    @staticmethod
    def _normalize_source(source: str) -> str:
        # Keep trailing slash semantics intact if explicitly set by caller
        return source

    @staticmethod
    def find_latest_snapshot(dest_root: str) -> str | None:
        """Locate the most recent completed snapshot under `dest_root` for `--link-dest`."""
        if is_remote_rsync_spec(dest_root):
            return None
        root = Path(dest_root)
        if not root.is_dir():
            return None
        latest_link = root / "latest"
        if latest_link.is_symlink() or latest_link.is_dir():
            resolved = latest_link.resolve()
            if resolved.is_dir() and not resolved.name.endswith(".inprogress"):
                return str(resolved)
        # Fallback: highest lexically sorted YYYY-MM-DD_HH-MM-SS directory
        candidates = sorted(
            [
                p
                for p in root.iterdir()
                if p.is_dir()
                and not p.name.endswith(".inprogress")
                and re.match(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}$", p.name)
            ],
            reverse=True,
        )
        return str(candidates[0]) if candidates else None

    def build_command(
        self,
        config: RsyncJobConfig,
        *,
        dry_run: bool = False,
        target_dir_override: str | None = None,
        link_dest: str | None = None,
    ) -> list[str]:
        if config.fat_safe_mode:
            flags = list(self.FAT_SAFE_FLAGS)
        elif config.ntfs_smb_safe_mode:
            flags = list(self.NTFS_SMB_SAFE_FLAGS)
        elif config.preserve_acls_xattrs:
            flags = list(self.STANDARD_FLAGS)
        else:
            flags = list(self.PORTABLE_FLAGS)
        if config.resume_partial:
            flags.append("--append-verify")
        if config.verify_checksum:
            flags.append("--checksum")
        if config.delete_extraneous:
            flags.append("--delete")
        if config.bandwidth_limit_kbps:
            flags.append(f"--bwlimit={config.bandwidth_limit_kbps}")
        if link_dest and not config.fat_safe_mode:
            flags.append(f"--link-dest={link_dest}")
        for pattern in config.excludes:
            flags.append(f"--exclude={pattern}")
        if dry_run:
            flags.extend(["--dry-run", "--stats"])
        if config.extra_args:
            flags.extend(config.extra_args)

        target = target_dir_override or config.destination
        # "--" ends option parsing: a path starting with "-" can never be read as an rsync option
        return ["rsync", *flags, "--", self._normalize_source(config.source), target]

    def dry_run(
        self,
        config: RsyncJobConfig,
        *,
        target_dir_override: str | None = None,
        link_dest_override: str | None = None,
    ) -> tuple[RsyncDryRunStats, str]:
        """Execute mandatory dry-run simulation to calculate exact transfer size."""
        link_dest = (
            link_dest_override
            if link_dest_override is not None
            else (self.find_latest_snapshot(config.destination) if config.incremental_snapshot else None)
        )
        # For incremental snapshots, simulate against the new snapshot subdir (never against the root containing old snapshots)
        if target_dir_override is not None:
            dry_target = target_dir_override
        elif config.incremental_snapshot and not is_remote_rsync_spec(config.destination):
            stamp = config.snapshot_name or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            dry_target = str(Path(config.destination) / f"{stamp}.dryrun")
        else:
            dry_target = config.destination

        cmd = self.build_command(
            config,
            dry_run=True,
            target_dir_override=dry_target,
            link_dest=link_dest,
        )
        res = self.executor.run(cmd, timeout=600)
        combined = (res.stdout + "\n" + res.stderr).strip()
        if res.returncode != 0:
            raise RuntimeError(f"rsync Dry-Run fehlgeschlagen (Exit {res.returncode}): {combined[:1000]}")
        stats = parse_rsync_stats(combined)
        return stats, format_command(cmd)

    def plan_backup(
        self,
        config: RsyncJobConfig,
        *,
        run_dry_run: bool = True,
    ) -> ActionPlan:
        """Run Dry-Run + Pre-Flight checks and create a Safety-Gate ActionPlan."""
        dry_stats: RsyncDryRunStats | None = None
        dry_summary: dict = {}
        required_bytes: int | None = None

        # Auto-adapt ACL/xattr/permission/symlink flags for FAT32/exFAT/NTFS/SMB destinations
        dest_fstype = self.detect_destination_fstype(config.destination)
        is_fat_dest = dest_fstype in self.FAT_FSTYPES
        is_ntfs_smb_dest = dest_fstype in self.NTFS_SMB_FSTYPES
        non_posix_fallback = bool(
            (config.preserve_acls_xattrs and dest_fstype in self.NON_POSIX_FSTYPES)
            or is_fat_dest
            or is_ntfs_smb_dest
        )
        effective_cfg = (
            RsyncJobConfig(
                source=config.source,
                destination=config.destination,
                incremental_snapshot=config.incremental_snapshot,
                resume_partial=config.resume_partial,
                verify_checksum=config.verify_checksum,
                delete_extraneous=config.delete_extraneous,
                preserve_acls_xattrs=False,
                fat_safe_mode=is_fat_dest,
                ntfs_smb_safe_mode=is_ntfs_smb_dest,
                excludes=list(config.excludes),
                bandwidth_limit_kbps=config.bandwidth_limit_kbps,
                extra_args=list(config.extra_args),
                snapshot_name=config.snapshot_name,
            )
            if non_posix_fallback
            else config
        )

        link_dest = (
            self.find_latest_snapshot(effective_cfg.destination)
            if (effective_cfg.incremental_snapshot and not is_fat_dest)
            else None
        )
        # When resume_partial is active, reuse an existing unfinished .inprogress snapshot directory
        resumed_stamp: str | None = None
        if (
            effective_cfg.incremental_snapshot
            and effective_cfg.resume_partial
            and not effective_cfg.snapshot_name
            and not is_remote_rsync_spec(effective_cfg.destination)
            and os.path.isdir(effective_cfg.destination)
        ):
            unfinished = sorted(
                [
                    p
                    for p in Path(effective_cfg.destination).iterdir()
                    if p.is_dir() and p.name.endswith(".inprogress")
                ],
                reverse=True,
            )
            if unfinished:
                resumed_stamp = unfinished[0].name.removesuffix(".inprogress")

        snapshot_stamp = effective_cfg.snapshot_name or resumed_stamp or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        if effective_cfg.incremental_snapshot and not is_remote_rsync_spec(effective_cfg.destination):
            final_target = str(Path(effective_cfg.destination) / snapshot_stamp)
            staging_target = f"{final_target}.inprogress"
        else:
            final_target = effective_cfg.destination
            staging_target = effective_cfg.destination

        if run_dry_run:
            dry_stats, dry_cmd = self.dry_run(
                effective_cfg,
                target_dir_override=staging_target,
                link_dest_override=link_dest,
            )
            required_bytes = dry_stats.total_transferred_bytes or dry_stats.literal_data_bytes
            dry_summary = {
                "dry_run_command": dry_cmd,
                "total_files": dry_stats.total_files,
                "transferred_files": dry_stats.transferred_files,
                "created_files": dry_stats.created_files,
                "deleted_files": dry_stats.deleted_files,
                "total_file_size_bytes": dry_stats.total_file_size_bytes,
                "total_transferred_bytes": dry_stats.total_transferred_bytes,
                "literal_data_bytes": dry_stats.literal_data_bytes,
            }

        real_cmd = self.build_command(
            effective_cfg,
            dry_run=False,
            target_dir_override=staging_target,
            link_dest=link_dest,
        )

        topology = self.preflight.storage.inspect()
        pf = self.preflight.check_rsync_job(
            effective_cfg.source,
            effective_cfg.destination,
            required_bytes=required_bytes,
            dry_run_summary=dry_summary,
            topology=topology,
        )
        if non_posix_fallback:
            extra_note = (
                " FAT/exFAT unterstützt keine Hardlinks (--link-dest deaktiviert, Zeitstempel-Toleranz 2s)."
                if is_fat_dest
                else " Linux-UID/GID/ACLs deaktiviert (--no-perms --no-owner --no-group) für fehlerfreies Kopieren."
            )
            pf.issues.append(
                PreFlightIssue(
                    severity=IssueSeverity.WARNING,
                    code="NON_POSIX_DEST_FS",
                    message=(
                        f"Ziel-Dateisystem '{dest_fstype}' unterstützt keine POSIX-Berechtigungen/ACLs/xattrs. "
                        f"Automatisch auf kompatible rsync-Flags umgeschaltet.{extra_note}"
                    ),
                )
            )

        params = {
            "source": effective_cfg.source,
            "destination": effective_cfg.destination,
            "final_target": final_target,
            "staging_target": staging_target,
            "link_dest": link_dest,
            "incremental_snapshot": effective_cfg.incremental_snapshot,
            "resume_partial": effective_cfg.resume_partial,
            "verify_checksum": effective_cfg.verify_checksum,
            "delete_extraneous": effective_cfg.delete_extraneous,
            "preserve_acls_xattrs": effective_cfg.preserve_acls_xattrs,
            "fat_safe_mode": effective_cfg.fat_safe_mode,
            "ntfs_smb_safe_mode": effective_cfg.ntfs_smb_safe_mode,
            "excludes": list(effective_cfg.excludes),
            "bandwidth_limit_kbps": effective_cfg.bandwidth_limit_kbps,
            "extra_args": list(effective_cfg.extra_args),
            "snapshot_name": snapshot_stamp,
        }

        mode_label = (
            "Inkrementelles Snapshot-Backup"
            if effective_cfg.incremental_snapshot
            else "Datei-Synchronisation"
        )
        return self.safety_gate.create_plan(
            action_type="run_rsync_backup",
            engine=OperationEngine.RSYNC,
            title=f"rsync {mode_label}",
            description=(
                f"Synchronisiert '{effective_cfg.source}' nach '{final_target}'"
                + (f" (Hardlink-Basis: {link_dest})" if link_dest else "")
                + (" [Prüfsummen-Modus]" if effective_cfg.verify_checksum else "")
                + (" [Resume --append-verify]" if effective_cfg.resume_partial else "")
            ),
            commands_preview=[format_command(real_cmd)],
            parameters=params,
            preflight=pf,
            destructive=effective_cfg.delete_extraneous,
        )

    def execute_plan(
        self,
        plan_id: str,
        approval_token: str,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobResult:
        """Execute an approved rsync ActionPlan with live progress and atomic snapshot promotion."""
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        params = plan.parameters
        op_id = f"rsync-{uuid.uuid4().hex[:8]}"
        started_at = utc_now()

        cfg = RsyncJobConfig(
            source=params["source"],
            destination=params["destination"],
            incremental_snapshot=params["incremental_snapshot"],
            resume_partial=params["resume_partial"],
            verify_checksum=params["verify_checksum"],
            delete_extraneous=params["delete_extraneous"],
            preserve_acls_xattrs=params["preserve_acls_xattrs"],
            fat_safe_mode=params.get("fat_safe_mode", False),
            ntfs_smb_safe_mode=params.get("ntfs_smb_safe_mode", False),
            excludes=params["excludes"],
            bandwidth_limit_kbps=params["bandwidth_limit_kbps"],
            extra_args=params["extra_args"],
            snapshot_name=params["snapshot_name"],
        )

        staging_target = params["staging_target"]
        final_target = params["final_target"]
        link_dest = params["link_dest"]

        if not is_remote_rsync_spec(staging_target):
            os.makedirs(staging_target, exist_ok=True)

        cmd = self.build_command(
            cfg,
            dry_run=False,
            target_dir_override=staging_target,
            link_dest=link_dest,
        )

        last_progress: ProgressEvent | None = None

        def _handle_out(line: str) -> None:
            nonlocal last_progress
            ev = parse_rsync_progress2(line, op_id)
            if ev is not None:
                last_progress = ev
                if on_progress:
                    on_progress(ev)
            elif on_log:
                on_log(line)

        def _handle_err(line: str) -> None:
            if on_log:
                on_log(f"[stderr] {line}")

        res = self.executor.run_streaming(
            cmd,
            on_stdout_line=_handle_out,
            on_stderr_line=_handle_err,
            cancel_event=cancel_event,
        )

        # Exit code 24 = "Partial transfer due to vanished source files" (common on live FS, non-fatal warning)
        succeeded = (res.returncode in {0, 24}) and not res.cancelled

        if succeeded and cfg.incremental_snapshot and not is_remote_rsync_spec(final_target):
            if staging_target != final_target and os.path.exists(staging_target):
                if os.path.exists(final_target):
                    final_target = f"{final_target}_{uuid.uuid4().hex[:4]}"
                os.replace(staging_target, final_target)
            # Update `latest` symlink atomically
            latest_link = Path(cfg.destination) / "latest"
            tmp_link = Path(cfg.destination) / f".latest.{uuid.uuid4().hex[:6]}"
            try:
                os.symlink(os.path.basename(final_target), tmp_link)
                os.replace(tmp_link, latest_link)
            except OSError:
                # Filesystem (e.g. FAT/exFAT) may not support symlinks
                if tmp_link.exists() or tmp_link.is_symlink():
                    tmp_link.unlink(missing_ok=True)

        # Flush kernel write buffers to physical USB/external disks before reporting completion
        if succeeded and hasattr(os, "sync"):
            try:
                os.sync()
            except OSError:
                pass

        finished_at = utc_now()
        if on_progress and succeeded:
            on_progress(
                ProgressEvent(
                    operation_id=op_id,
                    engine=OperationEngine.RSYNC,
                    phase="completed",
                    percent=100.0,
                    bytes_transferred=last_progress.bytes_transferred if last_progress else None,
                    speed_mb_s=last_progress.speed_mb_s if last_progress else None,
                    eta_seconds=0,
                    message="rsync Backup erfolgreich abgeschlossen.",
                )
            )

        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.RSYNC,
            success=succeeded,
            returncode=res.returncode,
            summary=(
                f"rsync abgeschlossen nach {final_target}"
                if succeeded
                else ("rsync vom Benutzer abgebrochen." if res.cancelled else f"rsync fehlgeschlagen (Exit {res.returncode}).")
            ),
            started_at=started_at,
            finished_at=finished_at,
            duration_seconds=res.duration_seconds,
            output_path=final_target if succeeded else staging_target,
            metrics={
                "dry_run": plan.preflight.dry_run_summary,
                "last_speed_mb_s": last_progress.speed_mb_s if last_progress else None,
                "bytes_transferred": last_progress.bytes_transferred if last_progress else None,
                "vanished_files_warning": res.returncode == 24,
            },
            commands_executed=[res.command_str],
            stderr_tail="\n".join(res.stderr.splitlines()[-20:]),
            error_message="" if succeeded else (res.stderr.strip()[:1000] or f"Exit-Code {res.returncode}"),
        )
