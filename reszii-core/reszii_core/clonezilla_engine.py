"""Block-level Clonezilla (ocs-sr) & Partclone imaging, verification, and Image Explorer."""

from __future__ import annotations

import glob
import os
import re
import tempfile
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import ClassVar, Literal

from .executor import CommandExecutor, format_command
from .models import (
    ActionPlan,
    ClonezillaImageInfo,
    ClonezillaPartitionImage,
    IssueSeverity,
    JobResult,
    OperationEngine,
    PreFlightIssue,
    ProgressEvent,
    utc_now,
)
from .preflight import PreFlightChecker, get_path_free_bytes
from .safety import SafetyGate

IMAGE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _hms_to_sec(hms: str) -> int | None:
    parts = hms.split(":")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        return None


def _rate_per_min_to_mb_s(rate_str: str) -> float | None:
    m = re.match(r"([0-9]+(?:\.[0-9]+)?)\s*([KMGTP]?B)/min", rate_str.strip(), re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).upper()
    mb_per_min = val
    if unit == "GB":
        mb_per_min = val * 1024.0
    elif unit == "KB":
        mb_per_min = val / 1024.0
    elif unit == "B":
        mb_per_min = val / (1024.0 * 1024.0)
    elif unit == "TB":
        mb_per_min = val * 1024.0 * 1024.0
    return round(mb_per_min / 60.0, 2)


def parse_partclone_progress_line(
    line: str,
    operation_id: str,
    current_partition: str = "",
) -> ProgressEvent | None:
    """Parse partclone stderr progress lines (same format used by Rescuezilla/Clonezilla)."""
    stripped = line.strip()
    if not stripped:
        return None

    # Elapsed: 00:01:38, Remaining: 00:00:28, Completed:  77.58%,   2.57GB/min,
    m = re.search(
        r"Elapsed:\s*([0-9]+:[0-9]+:[0-9]+),\s*Remaining:\s*([0-9]+:[0-9]+:[0-9]+),\s*Completed:\s*([0-9]+(?:\.[0-9]+)?)%,\s*(?:Rate:\s*)?([0-9]+(?:\.[0-9]+)?\s*[KMGTP]?B/min)",
        stripped,
        re.IGNORECASE,
    )
    if m:
        elapsed_s, rem_s, pct_s, rate_s = m.groups()
        pct = min(100.0, max(0.0, float(pct_s)))
        speed = _rate_per_min_to_mb_s(rate_s)
        return ProgressEvent(
            operation_id=operation_id,
            engine=OperationEngine.PARTCLONE,
            phase="imaging",
            percent=pct,
            speed_mb_s=speed,
            elapsed_seconds=_hms_to_sec(elapsed_s),
            eta_seconds=_hms_to_sec(rem_s),
            current_item=current_partition,
            message=f"{current_partition} | {pct:.1f}% | {speed or 0:.2f} MB/s | Rest {rem_s}",
            raw_line=stripped,
        )

    # current block:     121264, total block:     240127, Complete: 100.00%
    m2 = re.search(
        r"current\s+block:\s*(\d+),\s*total\s+block:\s*(\d+),\s*Complete:\s*([0-9]+(?:\.[0-9]+)?)%",
        stripped,
        re.IGNORECASE,
    )
    if m2:
        cur_blk, tot_blk, pct_s = m2.groups()
        pct = min(100.0, max(0.0, float(pct_s)))
        return ProgressEvent(
            operation_id=operation_id,
            engine=OperationEngine.PARTCLONE,
            phase="imaging",
            percent=pct,
            current_item=current_partition,
            message=f"{current_partition} | Block {cur_blk}/{tot_blk} ({pct:.1f}%)",
            raw_line=stripped,
        )

    return None


def detect_compression_from_name(filename: str) -> str:
    low = filename.lower()
    if ".zst." in low or low.endswith(".zst"):
        return "zstd"
    if ".gz." in low or low.endswith(".gz"):
        return "gzip"
    if ".xz." in low or low.endswith(".xz"):
        return "xz"
    if ".bz2." in low or low.endswith(".bz2"):
        return "bzip2"
    if ".lz4." in low or low.endswith(".lz4"):
        return "lz4"
    if ".uncomp." in low:
        return "uncompressed"
    return "unknown"


def get_compression_command(fmt: str, level: int = 3) -> tuple[list[str], str]:
    fmt = fmt.lower()
    if fmt in {"zstd", "zst"}:
        return ["zstd", f"-{level}", "-T0", "-c"], "zst"
    if fmt in {"gzip", "pigz", "gz"}:
        return ["pigz", f"-{level}", "-c"], "gz"
    if fmt in {"xz"}:
        return ["xz", f"-{min(level, 9)}", "-T0", "-c"], "xz"
    if fmt in {"uncompressed", "none"}:
        return ["cat"], "uncomp"
    raise ValueError(f"Nicht unterstütztes Kompressionsformat: {fmt}")


def get_decompression_command(fmt: str) -> list[str]:
    fmt = fmt.lower()
    if fmt in {"zstd", "zst"}:
        return ["zstd", "-d", "-c"]
    if fmt in {"gzip", "pigz", "gz"}:
        return ["pigz", "-d", "-c"]
    if fmt in {"xz"}:
        return ["xz", "-d", "-c"]
    if fmt in {"bzip2", "bz2"}:
        return ["bzip2", "-d", "-c"]
    if fmt in {"lz4"}:
        return ["lz4", "-d", "-c"]
    return ["cat"]


def parse_clonezilla_image_dir(image_dir: str) -> ClonezillaImageInfo:
    """Parse a standard Clonezilla / Rescuezilla `ocs`-format image directory."""
    root = Path(image_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Clonezilla-Image-Verzeichnis nicht gefunden: {image_dir}")

    warnings: list[str] = []
    encrypted = (root / "ecryptfs.info").is_file()

    disks: list[str] = []
    disk_file = root / "disk"
    if disk_file.is_file():
        disks = disk_file.read_text(encoding="utf-8", errors="replace").split()
    else:
        for p in root.glob("*-pt.parted"):
            disks.append(p.name.replace("-pt.parted", ""))

    parts: list[str] = []
    parts_file = root / "parts"
    if parts_file.is_file():
        parts = parts_file.read_text(encoding="utf-8", errors="replace").split()
    elif not encrypted:
        warnings.append("Datei 'parts' fehlt – möglicherweise unvollständiges Clonezilla-Image.")

    # Partition table type & total disk size from *-pt.parted
    pt_type = "unknown"
    total_disk_bytes = 0
    for d in disks:
        parted_file = root / f"{d}-pt.parted"
        if parted_file.is_file():
            txt = parted_file.read_text(encoding="utf-8", errors="replace")
            m_pt = re.search(r"Partition Table:\s*(\S+)", txt)
            if m_pt:
                pt_type = m_pt.group(1).lower()
            m_sz = re.search(r"Disk\s+/dev/\S+:\s*(\d+)s", txt)
            m_sec = re.search(r"Sector size \(logical/physical\):\s*(\d+)B/", txt)
            if m_sz:
                sec_size = int(m_sec.group(1)) if m_sec else 512
                total_disk_bytes += int(m_sz.group(1)) * sec_size

    # Parse dev-fs.list if available
    dev_fs: dict[str, str] = {}
    dev_fs_file = root / "dev-fs.list"
    if dev_fs_file.is_file():
        for line in dev_fs_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            cols = line.split()
            if len(cols) >= 2:
                dev_fs[os.path.basename(cols[0])] = cols[1]

    partitions: list[ClonezillaPartitionImage] = []
    total_file_bytes = 0

    for part in parts:
        ptcl_files = sorted(glob.glob(str(root / f"{part}.*-ptcl-img.*")))
        dd_files = sorted(glob.glob(str(root / f"{part}.dd-img.*")))
        ntfs_files = sorted(glob.glob(str(root / f"{part}.ntfs-img.*")))

        if ptcl_files:
            base = os.path.basename(ptcl_files[0])
            m = re.match(rf"^{re.escape(part)}\.([a-zA-Z0-9+_]+)-ptcl-img\.", base)
            fs = m.group(1) if m else dev_fs.get(part, "unknown")
            comp = detect_compression_from_name(base)
            sz = sum(os.path.getsize(f) for f in ptcl_files if os.path.isfile(f))
            total_file_bytes += sz
            partitions.append(
                ClonezillaPartitionImage(
                    partition_name=part,
                    image_type="partclone",
                    filesystem=fs,
                    compression=comp,
                    files=ptcl_files,
                    estimated_size_bytes=sz,
                )
            )
        elif dd_files:
            sz = sum(os.path.getsize(f) for f in dd_files if os.path.isfile(f))
            total_file_bytes += sz
            partitions.append(
                ClonezillaPartitionImage(
                    partition_name=part,
                    image_type="dd",
                    filesystem=dev_fs.get(part, "dd"),
                    compression=detect_compression_from_name(dd_files[0]),
                    files=dd_files,
                    estimated_size_bytes=sz,
                )
            )
        elif ntfs_files:
            sz = sum(os.path.getsize(f) for f in ntfs_files if os.path.isfile(f))
            total_file_bytes += sz
            partitions.append(
                ClonezillaPartitionImage(
                    partition_name=part,
                    image_type="ntfsclone",
                    filesystem="ntfs",
                    compression=detect_compression_from_name(ntfs_files[0]),
                    files=ntfs_files,
                    estimated_size_bytes=sz,
                )
            )
        else:
            partitions.append(
                ClonezillaPartitionImage(
                    partition_name=part,
                    image_type="missing",
                    filesystem=dev_fs.get(part, "unknown"),
                )
            )
            warnings.append(f"Keine Image-Dateien für Partition {part} gefunden.")

    # Swap partitions stored separately in swappt-*.info
    for swap_file in sorted(root.glob("swappt-*.info")):
        part_name = swap_file.name.removeprefix("swappt-").removesuffix(".info")
        partitions.append(
            ClonezillaPartitionImage(
                partition_name=part_name,
                image_type="swap",
                filesystem="swap",
                files=[str(swap_file)],
            )
        )

    notes = ""
    for note_name in ("reszii.description.txt", "rescuezilla.description.txt"):
        np = root / note_name
        if np.is_file():
            notes = np.read_text(encoding="utf-8", errors="replace").strip()
            break

    return ClonezillaImageInfo(
        image_dir=str(root),
        image_name=root.name,
        disks=disks,
        parts=parts,
        partition_table_type=pt_type,
        has_mbr=any(root.glob("*-mbr")),
        has_gpt_backup=any(root.glob("*-gpt.gdisk")) or any(root.glob("*-gpt-1st")),
        has_efi_nvram=(root / "efi-nvram.dat").is_file(),
        encrypted_ecryptfs=encrypted,
        total_disk_bytes=total_disk_bytes,
        total_image_file_bytes=total_file_bytes,
        partitions=partitions,
        notes=notes,
        warnings=warnings,
    )


@dataclass
class ClonezillaJobConfig:
    mode: Literal["savedisk", "saveparts", "restoredisk", "restoreparts", "clone"]
    source: str  # /dev/sda (for save/clone) OR image_name (for restore)
    target: str  # image_name (for save) OR /dev/sdb (for restore/clone)
    image_repo_dir: str = "/home/partimag"
    partitions: list[str] | None = None
    compression: Literal["zstd", "gzip", "xz", "uncompressed"] = "zstd"
    compression_level: int = 3
    split_mb: int = 4096
    use_ocs_sr: bool = True
    rescue_mode: bool = False
    verify_after_save: bool = True
    notes: str = ""


class ClonezillaEngine:
    """Unified Clonezilla (`ocs-sr`) & direct `partclone` engine with 100% `ocs`-format compatibility."""

    OCS_COMP_FLAGS: ClassVar[dict[str, str]] = {
        "zstd": "-z9p",
        "gzip": "-z1p",
        "xz": "-z5p",
        "uncompressed": "-z0",
    }

    # Map lsblk/blkid FSTYPE names to actual partclone.<fs> binary suffixes
    PARTCLONE_FS_MAP: ClassVar[dict[str, str]] = {
        "ext2": "ext2",
        "ext3": "ext3",
        "ext4": "ext4",
        "vfat": "fat",
        "fat": "fat",
        "fat12": "fat12",
        "fat16": "fat16",
        "fat32": "fat32",
        "exfat": "exfat",
        "ntfs": "ntfs",
        "ntfs-3g": "ntfs",
        "ntfs3": "ntfs",
        "btrfs": "btrfs",
        "xfs": "xfs",
        "f2fs": "f2fs",
        "hfsplus": "hfsp",
        "hfsp": "hfsp",
        "reiserfs": "reiserfs",
        "jfs": "jfs",
    }

    def __init__(
        self,
        executor: CommandExecutor | None = None,
        preflight: PreFlightChecker | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        self.executor = executor or CommandExecutor()
        self.preflight = preflight or PreFlightChecker(self.executor)
        self.safety_gate = safety_gate or SafetyGate()

    @staticmethod
    def _short_dev(dev: str) -> str:
        return dev.removeprefix("/dev/")

    def build_ocs_command(self, config: ClonezillaJobConfig) -> list[str]:
        """Construct an unattended Clonezilla `ocs-sr` or `ocs-onthefly` command."""
        comp_flag = self.OCS_COMP_FLAGS.get(config.compression, "-z9p")
        repo_args = ["-or", config.image_repo_dir] if config.image_repo_dir else []

        if config.mode == "savedisk":
            cmd = [
                "ocs-sr",
                *repo_args,
                "-q2",
                "-j2",
                comp_flag,
                "-i",
                str(config.split_mb),
                "-sfsck",
                "-senc",
                "-batch",
                "-nogui",
                "-p",
                "command",
            ]
            if config.rescue_mode:
                cmd.append("-rescue")
            if not config.verify_after_save:
                cmd.append("-scs")
            cmd.extend(["savedisk", config.target, self._short_dev(config.source)])
            return cmd

        if config.mode == "saveparts":
            parts = [self._short_dev(p) for p in (config.partitions or [config.source])]
            cmd = [
                "ocs-sr",
                *repo_args,
                "-q2",
                "-j2",
                comp_flag,
                "-i",
                str(config.split_mb),
                "-sfsck",
                "-senc",
                "-batch",
                "-nogui",
                "-p",
                "command",
            ]
            if config.rescue_mode:
                cmd.append("-rescue")
            if not config.verify_after_save:
                cmd.append("-scs")
            cmd.extend(["saveparts", config.target, " ".join(parts)])
            return cmd

        if config.mode == "restoredisk":
            # Deliberately omit -scr so Clonezilla ALWAYS verifies the image is restorable BEFORE wiping target!
            cmd = [
                "ocs-sr",
                *repo_args,
                "-g",
                "auto",
                "-e1",
                "auto",
                "-e2",
                "-r",
                "-j2",
                "-batch",
                "-nogui",
                "-p",
                "command",
            ]
            if config.rescue_mode:
                cmd.append("-rescue")
            cmd.extend(["restoredisk", config.source, self._short_dev(config.target)])
            return cmd

        if config.mode == "restoreparts":
            parts = [self._short_dev(p) for p in (config.partitions or [config.target])]
            # -k: never re-create the target disk's partition table when only restoring single partitions
            cmd = [
                "ocs-sr",
                *repo_args,
                "-e1",
                "auto",
                "-e2",
                "-r",
                "-j2",
                "-k",
                "-batch",
                "-nogui",
                "-p",
                "command",
            ]
            if config.rescue_mode:
                cmd.append("-rescue")
            cmd.extend(["restoreparts", config.source, " ".join(parts)])
            return cmd

        if config.mode == "clone":
            cmd = [
                "ocs-onthefly",
                "-b",
                "-g",
                "auto",
                "-e1",
                "auto",
                "-e2",
                "-r",
                "-j2",
                "-sfsck",
                "-nogui",
                "-f",
                self._short_dev(config.source),
                # -d is the target; `-t` would mean --no-restore-mbr and leave the clone without a destination
                "-d",
                self._short_dev(config.target),
            ]
            if config.rescue_mode:
                cmd.append("-rescue")
            return cmd

        raise ValueError(f"Unbekannter Clonezilla-Modus: {config.mode}")

    def inspect_image(self, image_dir: str) -> ClonezillaImageInfo:
        return parse_clonezilla_image_dir(image_dir)

    def verify_image(
        self,
        image_dir: str,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobResult:
        """Verify all partclone partition streams in a Clonezilla image using `partclone.chkimg`."""
        op_id = f"verify-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        info = parse_clonezilla_image_dir(image_dir)
        commands: list[str] = []
        failed_parts: list[str] = []

        for part in info.partitions:
            if part.image_type == "missing" or (part.image_type == "partclone" and not part.files):
                failed_parts.append(f"{part.partition_name} (Datei fehlt)")
                continue
            if part.image_type != "partclone":
                continue
            cat_cmd = ["cat", *part.files]
            decomp_cmd = get_decompression_command(part.compression)
            # partclone.dd streams are raw (no partclone header): only the compressed stream can be checked
            is_raw_dd = part.filesystem == "dd"
            chk_cmd = ["sh", "-c", "cat >/dev/null"] if is_raw_dd else ["partclone.chkimg", "--source", "-"]
            commands.append(
                f"{format_command(cat_cmd)} | {format_command(decomp_cmd)} | {format_command(chk_cmd)}"
            )

            def _stage_err(stage_idx: int, line: str, p_name: str = part.partition_name) -> None:
                if stage_idx == 2 and on_progress:
                    ev = parse_partclone_progress_line(line, op_id, current_partition=p_name)
                    if ev:
                        ev.phase = "verifying"
                        on_progress(ev)

            results = self.executor.run_pipeline(
                [cat_cmd, decomp_cmd, chk_cmd],
                on_stage_stderr=_stage_err,
                cancel_event=cancel_event,
            )
            if any(r.returncode != 0 or r.cancelled for r in results):
                failed_parts.append(part.partition_name)

        finished = utc_now()
        ok = len(failed_parts) == 0
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.PARTCLONE,
            success=ok,
            returncode=0 if ok else 1,
            summary=(
                f"Image '{info.image_name}' vollständig verifiziert ({len(info.partitions)} Partitionen)."
                if ok
                else f"Verifizierung fehlgeschlagen für Partition(en): {', '.join(failed_parts)}"
            ),
            started_at=started,
            finished_at=finished,
            duration_seconds=(finished - started).total_seconds(),
            output_path=image_dir,
            commands_executed=commands,
            error_message="" if ok else f"Fehlerhafte Partitionen: {', '.join(failed_parts)}",
        )

    def plan_job(self, config: ClonezillaJobConfig) -> ActionPlan:
        """Run Pre-Flight checks and create a Safety-Gate ActionPlan for Clonezilla/Partclone."""
        topology = self.preflight.storage.inspect()
        src_dev: str | None = None
        dst_dev: str | None = None
        est_bytes: int | None = None

        extra_pf_issues: list[PreFlightIssue] = []

        image_name = config.target if config.mode in {"savedisk", "saveparts"} else config.source
        if config.mode != "clone" and not IMAGE_NAME_RE.fullmatch(image_name):
            # The name is joined onto the repository path: "../x" or "/etc" would escape it.
            raise ValueError(
                f"Ungültiger Image-Name '{image_name}': erlaubt sind Buchstaben, Ziffern, '.', '_' und '-' "
                "(kein Pfad)."
            )

        if config.mode in {"savedisk", "saveparts"}:
            src_dev = config.source
            image_dir = config.image_repo_dir
            existing = os.path.join(config.image_repo_dir, config.target)
            if os.path.isdir(existing) and os.listdir(existing):
                # Mixing old and new split files (*.aa, *.ab, ...) silently corrupts the image.
                extra_pf_issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="IMAGE_ALREADY_EXISTS",
                        message=f"Image-Verzeichnis existiert bereits und ist nicht leer: {existing}",
                        remediation="Anderen Image-Namen wählen oder das alte Image vorher bewusst löschen.",
                    )
                )
        elif config.mode in {"restoredisk", "restoreparts"}:
            dst_dev = config.target
            image_dir = os.path.join(config.image_repo_dir, config.source)
            if not os.path.isdir(image_dir):
                extra_pf_issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="RESTORE_IMAGE_NOT_FOUND",
                        message=f"Clonezilla-Image nicht gefunden: {image_dir}",
                    )
                )
            else:
                try:
                    info = parse_clonezilla_image_dir(image_dir)
                    est_bytes = info.total_disk_bytes or None
                    missing_parts = [p.partition_name for p in info.partitions if p.image_type == "missing"]
                    if missing_parts:
                        extra_pf_issues.append(
                            PreFlightIssue(
                                severity=IssueSeverity.ERROR,
                                code="RESTORE_IMAGE_INCOMPLETE",
                                message=f"Image ist unvollständig — fehlende Partitionsdateien: {', '.join(missing_parts)}",
                            )
                        )
                    if not info.partitions and not info.encrypted_ecryptfs:
                        extra_pf_issues.append(
                            PreFlightIssue(
                                severity=IssueSeverity.ERROR,
                                code="RESTORE_IMAGE_EMPTY",
                                message=f"Keine wiederherstellbaren Partitionen im Image '{image_dir}' gefunden.",
                            )
                        )
                except Exception as exc:
                    extra_pf_issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="RESTORE_IMAGE_INVALID",
                            message=f"Image-Metadaten ungültig: {exc}",
                        )
                    )
        else:  # clone
            src_dev = config.source
            dst_dev = config.target
            image_dir = None

        pf = self.preflight.check_block_job(
            mode=config.mode,
            source_device=src_dev,
            target_device=dst_dev,
            image_dir=image_dir,
            estimated_required_bytes=est_bytes,
            topology=topology,
        )
        if extra_pf_issues:
            pf.issues.extend(extra_pf_issues)
            pf.passed = not any(i.severity == IssueSeverity.ERROR for i in pf.issues)

        runs_direct_partclone = config.mode == "savedisk" and not config.use_ocs_sr
        if runs_direct_partclone:
            # Show what really runs, not the ocs-sr command that is skipped in this mode.
            comp_preview = format_command(get_compression_command(config.compression, config.compression_level)[0])
            preview = [
                f"partclone.<fs> --clone --source {config.source}<N> --output - | {comp_preview} | "
                f"split --bytes={config.split_mb}MB - {os.path.join(config.image_repo_dir, config.target)}/<part>...",
            ]
        else:
            preview = [format_command(self.build_ocs_command(config))]
        destructive = config.mode in {"restoredisk", "restoreparts", "clone"}

        return self.safety_gate.create_plan(
            action_type="run_clonezilla_job",
            engine=OperationEngine.PARTCLONE if runs_direct_partclone else OperationEngine.CLONEZILLA_OCS,
            title=f"Clonezilla Job ({config.mode})",
            description=(
                f"Block-Operation '{config.mode}': Quelle={config.source} -> Ziel={config.target} "
                f"(Repo: {config.image_repo_dir}, Kompression: {config.compression})"
            ),
            commands_preview=preview,
            parameters={
                "mode": config.mode,
                "source": config.source,
                "target": config.target,
                "image_repo_dir": config.image_repo_dir,
                "partitions": config.partitions,
                "compression": config.compression,
                "compression_level": config.compression_level,
                "split_mb": config.split_mb,
                "use_ocs_sr": config.use_ocs_sr,
                "rescue_mode": config.rescue_mode,
                "verify_after_save": config.verify_after_save,
                "notes": config.notes,
            },
            preflight=pf,
            destructive=destructive,
            requires_double_confirm=destructive,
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
        """Execute an approved Clonezilla/Partclone ActionPlan."""
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        p = plan.parameters
        cfg = ClonezillaJobConfig(
            mode=p["mode"],
            source=p["source"],
            target=p["target"],
            image_repo_dir=p["image_repo_dir"],
            partitions=p["partitions"],
            compression=p["compression"],
            compression_level=p["compression_level"],
            split_mb=p["split_mb"],
            use_ocs_sr=p["use_ocs_sr"],
            rescue_mode=p["rescue_mode"],
            verify_after_save=p["verify_after_save"],
            notes=p["notes"],
        )

        if cfg.use_ocs_sr or cfg.mode != "savedisk":
            return self._execute_ocs_sr(cfg, on_progress=on_progress, on_log=on_log, cancel_event=cancel_event)
        return self._execute_partclone_savedisk(cfg, on_progress=on_progress, on_log=on_log, cancel_event=cancel_event)

    def _execute_ocs_sr(
        self,
        cfg: ClonezillaJobConfig,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobResult:
        op_id = f"ocs-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        cmd = self.build_ocs_command(cfg)

        def _on_line(line: str) -> None:
            ev = parse_partclone_progress_line(line, op_id, current_partition=cfg.source)
            if ev and on_progress:
                ev.engine = OperationEngine.CLONEZILLA_OCS
                on_progress(ev)
            elif on_log:
                on_log(line)

        res = self.executor.run_streaming(
            cmd,
            on_stdout_line=_on_line,
            on_stderr_line=_on_line,
            cancel_event=cancel_event,
        )
        finished = utc_now()
        ok = res.returncode == 0 and not res.cancelled

        out_path = (
            os.path.join(cfg.image_repo_dir, cfg.target)
            if cfg.mode in {"savedisk", "saveparts"}
            else cfg.target
        )
        if ok and cfg.notes and cfg.mode in {"savedisk", "saveparts"} and os.path.isdir(out_path):
            try:
                Path(out_path, "reszii.description.txt").write_text(cfg.notes, encoding="utf-8")
            except OSError:
                pass
        if ok and hasattr(os, "sync"):
            try:
                os.sync()
            except OSError:
                pass

        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.CLONEZILLA_OCS,
            success=ok,
            returncode=res.returncode,
            summary=(
                f"Clonezilla '{cfg.mode}' erfolgreich abgeschlossen."
                if ok
                else f"Clonezilla '{cfg.mode}' fehlgeschlagen (Exit {res.returncode})."
            ),
            started_at=started,
            finished_at=finished,
            duration_seconds=res.duration_seconds,
            output_path=out_path,
            commands_executed=[res.command_str],
            stderr_tail="\n".join(res.stderr.splitlines()[-25:]),
            error_message="" if ok else (res.stderr.strip()[:1000] or f"Exit-Code {res.returncode}"),
        )

    def _execute_partclone_savedisk(
        self,
        cfg: ClonezillaJobConfig,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobResult:
        """Direct Rescuezilla-style partclone backup producing 100% Clonezilla-compatible metadata."""
        op_id = f"ptcl-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        dest_dir = Path(cfg.image_repo_dir) / cfg.target
        dest_dir.mkdir(parents=True, exist_ok=True)
        short_disk = self._short_dev(cfg.source)
        commands: list[str] = []

        topo = self.preflight.storage.inspect()
        blk = topo.find_device(cfg.source)
        if blk is None:
            return JobResult(
                operation_id=op_id,
                engine=OperationEngine.PARTCLONE,
                success=False,
                returncode=1,
                error_message=f"Quelllaufwerk {cfg.source} nicht gefunden.",
            )

        # Write Clonezilla standard metadata files
        (dest_dir / "clonezilla-img").write_text(
            f"This image was saved by ResZii V1 at {datetime.now():%Y-%m-%d-%H%M}\n",
            encoding="utf-8",
        )
        (dest_dir / "disk").write_text(f"{short_disk}\n", encoding="utf-8")
        part_names = [self._short_dev(p.device) for p in blk.partitions]
        (dest_dir / "parts").write_text(" ".join(part_names) + "\n", encoding="utf-8")
        if cfg.notes:
            (dest_dir / "reszii.description.txt").write_text(cfg.notes, encoding="utf-8")

        # Save partition table dumps (sfdisk, parted, MBR, GPT, EFI NVRAM)
        meta_cmds = [
            (["sfdisk", "--dump", cfg.source], dest_dir / f"{short_disk}-pt.sf"),
            (["parted", "--script", cfg.source, "unit", "s", "print"], dest_dir / f"{short_disk}-pt.parted"),
            (["parted", "--script", cfg.source, "unit", "compact", "print"], dest_dir / f"{short_disk}-pt.parted.compact"),
            (["blkid"], dest_dir / "blkid.list"),
        ]
        meta_errors: list[str] = []
        for idx, (mcmd, out_file) in enumerate(meta_cmds):
            r = self.executor.run(mcmd, timeout=30)
            commands.append(r.command_str)
            if r.returncode == 0:
                out_file.write_text(r.stdout, encoding="utf-8")
            elif idx == 0:
                meta_errors.append(f"sfdisk --dump: {r.stderr.strip()[:200]}")

        mbr_cmd = ["dd", f"if={cfg.source}", f"of={dest_dir / (short_disk + '-mbr')}", "bs=512", "count=1"]
        r_mbr = self.executor.run(mbr_cmd, timeout=30)
        commands.append(r_mbr.command_str)
        if r_mbr.returncode != 0:
            meta_errors.append(f"MBR-Sicherung: {r_mbr.stderr.strip()[:200]}")
        if meta_errors:
            # Without the partition table the image cannot be restored as a disk: fail loudly, not silently.
            return JobResult(
                operation_id=op_id,
                engine=OperationEngine.PARTCLONE,
                success=False,
                returncode=1,
                summary="Partitionstabelle konnte nicht gesichert werden - Image wäre nicht wiederherstellbar.",
                started_at=started,
                finished_at=utc_now(),
                output_path=str(dest_dir),
                commands_executed=commands,
                error_message="; ".join(meta_errors),
            )

        if blk.partition_table.lower() == "gpt" and self.executor.which("sgdisk"):
            sg_cmd = ["sgdisk", "--backup", str(dest_dir / f"{short_disk}-gpt.gdisk"), cfg.source]
            r_sg = self.executor.run(sg_cmd, timeout=30)
            commands.append(r_sg.command_str)

        if os.path.isdir("/sys/firmware/efi/efivars") and self.executor.which("efibootmgr"):
            r_efi = self.executor.run(["efibootmgr", "--verbose"], timeout=15)
            commands.append(r_efi.command_str)
            if r_efi.returncode == 0:
                (dest_dir / "efi-nvram.dat").write_text(r_efi.stdout, encoding="utf-8")

        comp_cmd, comp_suffix = get_compression_command(cfg.compression, cfg.compression_level)
        dev_fs_lines: list[str] = []
        failed_parts: list[str] = []

        for part in blk.partitions:
            short_part = self._short_dev(part.device)
            fs = (part.fstype or "dd").lower()
            dev_fs_lines.append(f"{part.device} {fs}")

            if fs == "swap":
                (dest_dir / f"swappt-{short_part}.info").write_text(
                    f'UUID="{part.uuid}"\nLABEL="{part.label}"\n',
                    encoding="utf-8",
                )
                continue

            mapped_fs = self.PARTCLONE_FS_MAP.get(fs, fs)
            ptcl_bin = f"partclone.{mapped_fs}"
            if fs != "dd" and self.executor.which(ptcl_bin):
                ptcl_cmd = [ptcl_bin, "--clone", "--source", part.device, "--output", "-"]
                if cfg.rescue_mode:
                    ptcl_cmd.append("--rescue")
                prefix = str(dest_dir / f"{short_part}.{mapped_fs}-ptcl-img.{comp_suffix}.")
            else:
                ptcl_cmd = ["partclone.dd", "--source", part.device, "--output", "-"]
                if cfg.rescue_mode:
                    ptcl_cmd.append("--rescue")
                prefix = str(dest_dir / f"{short_part}.dd-ptcl-img.{comp_suffix}.")

            # Decimal MB like Clonezilla: 4096 MiB would be exactly 4 GiB and exceed the FAT32 file size limit
            split_cmd = ["split", "--suffix-length=2", f"--bytes={cfg.split_mb}MB", "-", prefix]
            commands.append(
                f"{format_command(ptcl_cmd)} | {format_command(comp_cmd)} | {format_command(split_cmd)}"
            )

            def _stage_err(stage_idx: int, line: str, p_dev: str = part.device) -> None:
                if stage_idx == 0:
                    ev = parse_partclone_progress_line(line, op_id, current_partition=p_dev)
                    if ev and on_progress:
                        on_progress(ev)
                    elif on_log:
                        on_log(line)

            results = self.executor.run_pipeline(
                [ptcl_cmd, comp_cmd, split_cmd],
                on_stage_stderr=_stage_err,
                cancel_event=cancel_event,
            )
            if any(r.returncode != 0 or r.cancelled for r in results):
                failed_parts.append(part.device)

        (dest_dir / "dev-fs.list").write_text("\n".join(dev_fs_lines) + "\n", encoding="utf-8")

        finished = utc_now()
        ok = len(failed_parts) == 0
        if ok and hasattr(os, "sync"):
            try:
                os.sync()
            except OSError:
                pass
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.PARTCLONE,
            success=ok,
            returncode=0 if ok else 1,
            summary=(
                f"Partclone-Image '{cfg.target}' erfolgreich erstellt."
                if ok
                else f"Fehler bei Partition(en): {', '.join(failed_parts)}"
            ),
            started_at=started,
            finished_at=finished,
            duration_seconds=(finished - started).total_seconds(),
            output_path=str(dest_dir),
            commands_executed=commands,
            error_message="" if ok else f"Fehlgeschlagen: {', '.join(failed_parts)}",
        )


@dataclass
class MountedImageSession:
    session_id: str
    image_dir: str
    partition_name: str
    mountpoint: str
    method: Literal["loop"]
    loop_device: str | None = None
    temp_raw_file: str | None = None


class ImageExplorer:
    """Temporarily mounts Clonezilla/partclone partition images read-only for single-file recovery."""

    def __init__(self, executor: CommandExecutor | None = None) -> None:
        self.executor = executor or CommandExecutor()
        self._sessions: dict[str, MountedImageSession] = {}

    def mount_partition(
        self,
        image_dir: str,
        partition_name: str,
        mountpoint: str | None = None,
        *,
        work_dir: str | None = None,
    ) -> MountedImageSession:
        """Mount a single partition image read-only via partclone + loop mount."""
        info = parse_clonezilla_image_dir(image_dir)
        target_part = next(
            (p for p in info.partitions if p.partition_name == partition_name), None
        )
        if target_part is None or not target_part.files:
            raise FileNotFoundError(
                f"Partition '{partition_name}' nicht in Clonezilla-Image '{image_dir}' gefunden."
            )

        mp = mountpoint or tempfile.mkdtemp(prefix=f"reszii-explore-{partition_name}-")
        os.makedirs(mp, exist_ok=True)
        session_id = f"explore-{uuid.uuid4().hex[:8]}"

        # Universal path: decompress -> partclone.restore --restore_raw_file (-W) -> losetup + mount -o ro
        staging_dir = work_dir or tempfile.mkdtemp(prefix="reszii-imgraw-")
        os.makedirs(staging_dir, exist_ok=True)
        # Guard against exhausting Live-OS RAM tmpfs when unpacking large compressed partition images
        free_bytes = get_path_free_bytes(staging_dir)
        min_needed = max(target_part.estimated_size_bytes * 2, 64 * 1024 * 1024)
        if free_bytes is not None and target_part.estimated_size_bytes > 0 and free_bytes < min_needed:
            raise RuntimeError(
                f"Zu wenig temporärer Speicher unter '{staging_dir}' für Image-Explorer "
                f"(verfügbar: {free_bytes // (1024**2)} MiB, geschätzt benötigt: >= {min_needed // (1024**2)} MiB). "
                "Bitte ein externes Arbeitsverzeichnis (`work_dir`) auf einem Datenträger angeben."
            )

        raw_img = os.path.join(staging_dir, f"{partition_name}.raw")
        loop_dev: str | None = None
        try:
            cat_cmd = ["cat", *target_part.files]
            decomp_cmd = get_decompression_command(target_part.compression)
            restore_cmd = ["partclone.restore", "-C", "--restore_raw_file", "--source", "-", "--output", raw_img]

            results = self.executor.run_pipeline([cat_cmd, decomp_cmd, restore_cmd])
            if any(r.returncode != 0 for r in results):
                err = "\n".join(r.stderr for r in results if r.stderr)
                raise RuntimeError(f"Konnte Partclone-Image nicht für Loop-Mount entpacken: {err}")

            lo = self.executor.run(["losetup", "-fP", "--show", "--read-only", raw_img], timeout=20, check=True)
            loop_dev = lo.stdout.strip()
            fs_name = target_part.filesystem.lower()
            mount_opts = "ro,noload" if fs_name.startswith("ext") else "ro,norecovery" if fs_name == "xfs" else "ro"
            res_mnt = self.executor.run(["mount", "-o", mount_opts, loop_dev, mp], timeout=20)
            if res_mnt.returncode != 0 and "ntfs" in target_part.filesystem.lower():
                # Fallback for hibernated/dirty Windows NTFS volumes (read-only mount via ntfs-3g)
                res_mnt = self.executor.run(["mount", "-t", "ntfs-3g", "-o", "ro", loop_dev, mp], timeout=20)
            if res_mnt.returncode != 0:
                raise RuntimeError(f"Mount für Image-Explorer fehlgeschlagen: {res_mnt.stderr.strip()}")
        except Exception:
            if loop_dev:
                self.executor.run(["losetup", "-d", loop_dev], timeout=15)
            if os.path.isfile(raw_img):
                try:
                    os.remove(raw_img)
                except OSError:
                    pass
            if mountpoint is None:
                try:
                    os.rmdir(mp)
                except OSError:
                    pass
            raise

        sess = MountedImageSession(
            session_id=session_id,
            image_dir=image_dir,
            partition_name=partition_name,
            mountpoint=mp,
            method="loop",
            loop_device=loop_dev,
            temp_raw_file=raw_img,
        )
        self._sessions[session_id] = sess
        return sess

    def unmount_partition(self, session_id: str) -> None:
        sess = self._sessions.get(session_id)
        if sess is None:
            return
        res = self.executor.run(["umount", sess.mountpoint], timeout=20)
        if res.returncode != 0 and os.path.ismount(sess.mountpoint):
            # Keep the session so the user can retry: deleting the raw file under a live mount leaks the space.
            raise RuntimeError(
                f"Aushängen von {sess.mountpoint} fehlgeschlagen (noch in Benutzung?): {res.stderr.strip()}"
            )
        del self._sessions[session_id]
        if sess.loop_device:
            self.executor.run(["losetup", "-d", sess.loop_device], timeout=20)
        if sess.temp_raw_file and os.path.isfile(sess.temp_raw_file):
            try:
                os.remove(sess.temp_raw_file)
            except OSError:
                pass
        try:
            os.rmdir(sess.mountpoint)
        except OSError:
            pass

    def close_all(self) -> None:
        """Unmount every open explorer session (called on application exit)."""
        for session_id in list(self._sessions):
            try:
                self.unmount_partition(session_id)
            except RuntimeError:
                pass
