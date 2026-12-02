"""Pre-Flight Checks: free disk space, mount/read-only validation, and unambiguous device identity."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .executor import CommandExecutor
from .models import (
    DeviceFingerprint,
    IssueSeverity,
    PreFlightIssue,
    PreFlightReport,
    StorageTopology,
    format_bytes,
)
from .storage import StorageInspector


def get_path_free_bytes(path: str) -> int | None:
    """Return available bytes on the filesystem containing `path` (walking up to existing parent)."""
    candidate = Path(path)
    while not candidate.exists() and candidate.parent != candidate:
        candidate = candidate.parent
    if not candidate.exists():
        return None
    try:
        return shutil.disk_usage(candidate).free
    except OSError:
        return None


def is_remote_rsync_spec(spec: str) -> bool:
    """Detect rsync remote paths like user@host:/path or host::module."""
    if "::" in spec:
        return True
    # Avoid confusing Windows drive letters like C:\foo
    if len(spec) >= 2 and spec[1] == ":" and spec[0].isalpha():
        return False
    return ":" in spec and not spec.startswith("/")


class PreFlightChecker:
    """Validates storage space, mount status, RO safety, and device identity before any job."""

    DEFAULT_SAFETY_MARGIN_RATIO = 0.05
    MIN_SAFETY_MARGIN_BYTES = 64 * 1024 * 1024  # 64 MiB

    def __init__(
        self,
        executor: CommandExecutor | None = None,
        storage_inspector: StorageInspector | None = None,
    ) -> None:
        self.executor = executor or CommandExecutor()
        self.storage = storage_inspector or StorageInspector(self.executor)

    def _compute_margin(self, required_bytes: int) -> int:
        if required_bytes <= 0:
            return 0
        return max(int(required_bytes * self.DEFAULT_SAFETY_MARGIN_RATIO), self.MIN_SAFETY_MARGIN_BYTES)

    def check_rsync_job(
        self,
        source: str,
        destination: str,
        *,
        required_bytes: int | None = None,
        dry_run_summary: dict | None = None,
        topology: StorageTopology | None = None,
    ) -> PreFlightReport:
        issues: list[PreFlightIssue] = []
        src_fps: list[DeviceFingerprint] = []
        dst_fps: list[DeviceFingerprint] = []
        read_only_recommended = False

        src_is_remote = is_remote_rsync_spec(source)
        dst_is_remote = is_remote_rsync_spec(destination)

        if not src_is_remote:
            if not os.path.exists(source):
                issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="SOURCE_NOT_FOUND",
                        message=f"Quellpfad existiert nicht: {source}",
                    )
                )
            else:
                src_dev, src_mp, src_opts = self.storage.get_mount_options(source)
                if src_dev:
                    fp = topology.find_fingerprint(src_dev) if topology else None
                    if fp is None:
                        fp = DeviceFingerprint(
                            device=src_dev,
                            mountpoint=src_mp,
                            read_only=("ro" in src_opts),
                        )
                    src_fps.append(fp)
                    if "rw" in src_opts and "ro" not in src_opts:
                        read_only_recommended = True
                        issues.append(
                            PreFlightIssue(
                                severity=IssueSeverity.WARNING,
                                code="SOURCE_MOUNTED_RW",
                                message=(
                                    f"Quelle ({src_dev} @ {src_mp}) ist schreibbar (rw) eingebunden. "
                                    "Für konsistente Backups wird ein Read-Only-Mount (`mount -o ro`) empfohlen."
                                ),
                            )
                        )

        # Prevent recursive self-backup (destination inside source)
        if not src_is_remote and not dst_is_remote:
            try:
                src_real = Path(source).resolve()
                dst_real = Path(destination).resolve()
                if dst_real == src_real or src_real in dst_real.parents:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="DEST_INSIDE_SOURCE",
                            message=(
                                f"Zielverzeichnis ({destination}) liegt innerhalb der Quelle ({source}) "
                                "– Rekursionsgefahr!"
                            ),
                        )
                    )
            except OSError:
                pass

        # Target space check
        available_bytes: int | None = None
        margin = self._compute_margin(required_bytes or 0)
        if not dst_is_remote:
            available_bytes = get_path_free_bytes(destination)
            dst_dev, dst_mp, dst_opts = self.storage.get_mount_options(destination)
            if dst_dev:
                fp = topology.find_fingerprint(dst_dev) if topology else None
                if fp is None:
                    fp = DeviceFingerprint(
                        device=dst_dev,
                        mountpoint=dst_mp,
                        read_only=("ro" in dst_opts),
                    )
                dst_fps.append(fp)
                if "ro" in dst_opts:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="DEST_READ_ONLY",
                            message=f"Ziel-Dateisystem ({dst_dev} @ {dst_mp}) ist nur lesbar (ro) gemountet.",
                        )
                    )
            if available_bytes is not None and required_bytes is not None:
                needed_total = required_bytes + margin
                if available_bytes < needed_total:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="INSUFFICIENT_SPACE",
                            message=(
                                f"Nicht genügend Speicherplatz auf dem Zielmedium: "
                                f"benötigt {format_bytes(required_bytes)} (+ {format_bytes(margin)} Sicherheitsmarge = "
                                f"{format_bytes(needed_total)}), verfügbar {format_bytes(available_bytes)}."
                            ),
                        )
                    )
                else:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.INFO,
                            code="SPACE_OK",
                            message=(
                                f"Speicherplatz ausreichend: benötigt ~{format_bytes(required_bytes)}, "
                                f"verfügbar {format_bytes(available_bytes)}."
                            ),
                        )
                    )
        else:
            issues.append(
                PreFlightIssue(
                    severity=IssueSeverity.INFO,
                    code="REMOTE_TARGET",
                    message=f"Remote-Ziel erkannt ({destination}); lokale Speicherplatzprüfung übersprungen.",
                )
            )

        passed = not any(i.severity == IssueSeverity.ERROR for i in issues)
        return PreFlightReport(
            passed=passed,
            required_bytes=required_bytes,
            available_bytes=available_bytes,
            safety_margin_bytes=margin,
            source_fingerprints=src_fps,
            target_fingerprints=dst_fps,
            read_only_recommended=read_only_recommended,
            dry_run_summary=dry_run_summary or {},
            issues=issues,
        )

    def check_block_job(
        self,
        *,
        mode: str,
        source_device: str | None = None,
        target_device: str | None = None,
        image_dir: str | None = None,
        estimated_required_bytes: int | None = None,
        topology: StorageTopology | None = None,
    ) -> PreFlightReport:
        """Validate disk-to-image, image-to-disk, or device-to-device operations."""
        issues: list[PreFlightIssue] = []
        topo = topology or self.storage.inspect()
        src_fps: list[DeviceFingerprint] = []
        dst_fps: list[DeviceFingerprint] = []
        read_only_recommended = False

        src_fp = topo.find_fingerprint(source_device) if source_device else None
        dst_fp = topo.find_fingerprint(target_device) if target_device else None

        if source_device:
            if src_fp:
                src_fps.append(src_fp)
                # Check if any partition on source device is mounted RW
                src_blk = topo.find_device(source_device)
                mounted_parts = []
                if src_blk:
                    for part in src_blk.partitions:
                        if part.mountpoint and not part.read_only:
                            mounted_parts.append(f"{part.device} ({part.mountpoint})")
                elif src_fp.mountpoint and not src_fp.read_only:
                    mounted_parts.append(f"{src_fp.device} ({src_fp.mountpoint})")

                if mounted_parts:
                    read_only_recommended = True
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.WARNING,
                            code="SOURCE_PARTITIONS_MOUNTED_RW",
                            message=(
                                "Quellpartition(en) sind schreibbar gemountet: "
                                + ", ".join(mounted_parts)
                                + ". Vor Block-Imaging aushängen oder read-only einbinden!"
                            ),
                        )
                    )
            else:
                issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="SOURCE_DEVICE_UNKNOWN",
                        message=f"Quellgerät konnte nicht eindeutig identifiziert werden: {source_device}",
                    )
                )

        if target_device:
            if dst_fp:
                dst_fps.append(dst_fp)
                if source_device and target_device == source_device:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="SOURCE_EQUALS_TARGET",
                            message=f"Quell- und Zielgerät sind identisch ({source_device})!",
                        )
                    )
                if dst_fp.read_only:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="TARGET_READ_ONLY",
                            message=f"Zielgerät {target_device} ist schreibgeschützt (read-only).",
                        )
                    )
                # Ensure target device has no mounted partitions
                dst_blk = topo.find_device(target_device)
                if dst_blk:
                    busy = [f"{p.device} @ {p.mountpoint}" for p in dst_blk.partitions if p.mountpoint]
                    if busy:
                        issues.append(
                            PreFlightIssue(
                                severity=IssueSeverity.ERROR,
                                code="TARGET_MOUNTED",
                                message=(
                                    f"Zielgerät {target_device} hat aktive Mounts ({', '.join(busy)}). "
                                    "Bitte zuerst sicher aushängen."
                                ),
                            )
                        )
                elif dst_fp.mountpoint:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="TARGET_MOUNTED",
                            message=f"Zielpartition {target_device} ist noch unter {dst_fp.mountpoint} gemountet.",
                        )
                    )
            else:
                issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="TARGET_DEVICE_UNKNOWN",
                        message=f"Zielgerät konnte nicht eindeutig identifiziert werden: {target_device}",
                    )
                )

        # Capacity check
        available_bytes: int | None = None
        required_bytes = estimated_required_bytes
        if mode in {"savedisk", "saveparts"} and image_dir:
            available_bytes = get_path_free_bytes(image_dir)
            if required_bytes is None and src_fp:
                required_bytes = src_fp.size_bytes
            margin = self._compute_margin(required_bytes or 0)
            if available_bytes is not None and required_bytes is not None and available_bytes < required_bytes:
                issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.WARNING if available_bytes >= int(required_bytes * 0.6) else IssueSeverity.ERROR,
                        code="IMAGE_SPACE_LOW",
                        message=(
                            f"Zielverzeichnis {image_dir} hat {format_bytes(available_bytes)} frei; "
                            f"geschätzter unkomprimierter Bedarf: {format_bytes(required_bytes)}."
                        ),
                    )
                )
        elif mode in {"restoredisk", "restoreparts", "clone"} and dst_fp:
            available_bytes = dst_fp.size_bytes
            if required_bytes is None and src_fp:
                required_bytes = src_fp.size_bytes
            margin = 0
            if required_bytes is not None and available_bytes < required_bytes:
                issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="TARGET_SMALLER_THAN_SOURCE",
                        message=(
                            f"Zielgerät ({dst_fp.device}: {format_bytes(available_bytes)}) ist kleiner als die Quelle "
                            f"({format_bytes(required_bytes)})."
                        ),
                    )
                )
        else:
            margin = 0

        passed = not any(i.severity == IssueSeverity.ERROR for i in issues)
        return PreFlightReport(
            passed=passed,
            required_bytes=required_bytes,
            available_bytes=available_bytes,
            safety_margin_bytes=margin,
            source_fingerprints=src_fps,
            target_fingerprints=dst_fps,
            read_only_recommended=read_only_recommended,
            issues=issues,
        )
