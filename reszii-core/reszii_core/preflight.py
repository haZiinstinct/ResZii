"""Pre-Flight Checks: free disk space, mount/read-only validation, and unambiguous device identity."""

from __future__ import annotations

import os
import re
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

    @staticmethod
    def _parent_disk_for(dev: str, topo: StorageTopology) -> str:
        """Resolve a device or partition path (including btrfs /dev/sda1[/@]) to its physical parent disk."""
        if not dev:
            return ""
        clean_dev = dev.split("[", 1)[0]
        for blk in topo.devices:
            if blk.device == clean_dev:
                return blk.device
            for part in blk.partitions:
                if part.device == clean_dev:
                    return part.parent_device or blk.device
        # Fallback regex for /dev/nvme0n1p1, /dev/mmcblk0p1, /dev/sda1, /dev/vda1
        m_p = re.match(r"^(/dev/(?:nvme\d+n\d+|mmcblk\d+|loop\d+))p\d+$", clean_dev)
        if m_p:
            return m_p.group(1)
        m_s = re.match(r"^(/dev/(?:sd|vd|hd|xvd)[a-z]+)\d+$", clean_dev)
        if m_s:
            return m_s.group(1)
        return clean_dev

    def _detect_live_boot_disk(self, topo: StorageTopology) -> str:
        """Detect physical disk backing the active Live-OS USB stick (empty if running in toram)."""
        # findiso/fromiso: the medium itself is a loop device, the ISO file lives on the disk mounted below
        for live_mp in ("/run/live/medium", "/run/live/findiso", "/run/live/fromiso", "/lib/live/mount/medium"):
            if not os.path.isdir(live_mp):
                continue
            dev, _mp, _opts = self.storage.get_mount_options(live_mp)
            if dev and dev.startswith("/dev/") and not dev.startswith("/dev/shm") and not dev.startswith("/dev/loop"):
                return self._parent_disk_for(dev, topo)
        return ""

    @staticmethod
    def busy_mounts(device: str, topo: StorageTopology) -> list[str]:
        """Active mounts (incl. swap) on `device` and everything stacked on it (partitions, LUKS, LVM, RAID)."""
        blk = topo.find_device(device)
        if blk:
            busy = [f"{blk.device} @ {blk.mountpoint}"] if blk.mountpoint else []
            return busy + [f"{p.device} @ {p.mountpoint}" for p in blk.partitions if p.mountpoint]
        parent, part = topo.find_partition(device)
        if not parent or not part:
            return []
        members = {part.device}
        grew = True
        while grew:  # transitive closure over nested volumes
            grew = False
            for cand in parent.partitions:
                if cand.container_device in members and cand.device not in members:
                    members.add(cand.device)
                    grew = True
        return [f"{p.device} @ {p.mountpoint}" for p in parent.partitions if p.device in members and p.mountpoint]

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
                if dst_real != src_real and dst_real in src_real.parents:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="SOURCE_INSIDE_DEST",
                            message=(
                                f"Die Quelle ({source}) liegt innerhalb des Ziels ({destination}) - "
                                "ein Sync mit --delete würde die Quelle selbst gefährden."
                            ),
                        )
                    )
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
            dst_probe = Path(destination)
            while not dst_probe.exists() and dst_probe.parent != dst_probe:
                dst_probe = dst_probe.parent
            dst_dev, dst_mp, dst_opts = self.storage.get_mount_options(str(dst_probe))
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
                src_parent = self._parent_disk_for(source_device, topo) if source_device else ""
                dst_parent = self._parent_disk_for(target_device, topo)
                if source_device and (
                    target_device == source_device
                    or (
                        src_parent
                        and src_parent == dst_parent
                        and (mode in {"clone", "savedisk", "restoredisk"} or source_device == src_parent or target_device == dst_parent)
                    )
                ):
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="SOURCE_EQUALS_TARGET",
                            message=(
                                f"Quell- und Zielgerät kollidieren auf demselben physischen Datenträger "
                                f"({source_device} / {target_device})!"
                            ),
                        )
                    )
                # Protect active Live-OS USB stick from accidental wipe/restore when NOT in toram mode
                live_disk = self._detect_live_boot_disk(topo)
                if live_disk and dst_parent == live_disk:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="TARGET_IS_LIVE_BOOT_MEDIUM",
                            message=(
                                f"Zielgerät {target_device} ist der aktive Live-USB-Bootstick ({live_disk})! "
                                "Bitte im 'toram'-Modus starten oder ein anderes Ziel wählen."
                            ),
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
                # Ensure nothing on the target is in use: the disk itself (no partition table), its partitions,
                # swap, and volumes stacked on top (LUKS/LVM/RAID)
                busy = self.busy_mounts(target_device, topo)
                if not busy and dst_fp.mountpoint:
                    busy = [f"{target_device} @ {dst_fp.mountpoint}"]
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
            else:
                issues.append(
                    PreFlightIssue(
                        severity=IssueSeverity.ERROR,
                        code="TARGET_DEVICE_UNKNOWN",
                        message=f"Zielgerät konnte nicht eindeutig identifiziert werden: {target_device}",
                    )
                )

        # Capacity & same-disk self-imaging check
        available_bytes: int | None = None
        required_bytes = estimated_required_bytes
        if mode in {"savedisk", "saveparts"} and image_dir:
            img_probe = Path(image_dir)
            while not img_probe.exists() and img_probe.parent != img_probe:
                img_probe = img_probe.parent
            if img_probe.exists():
                img_dev, img_mp, img_opts = self.storage.get_mount_options(str(img_probe))
                if "ro" in img_opts:
                    issues.append(
                        PreFlightIssue(
                            severity=IssueSeverity.ERROR,
                            code="IMAGE_TARGET_READ_ONLY",
                            message=f"Image-Zielverzeichnis '{image_dir}' ({img_dev} @ {img_mp}) ist nur lesbar (ro) gemountet.",
                        )
                    )
                if source_device and img_dev:
                    src_parent = self._parent_disk_for(source_device, topo)
                    img_parent = self._parent_disk_for(img_dev, topo)
                    if src_parent and (img_dev.split("[", 1)[0] == source_device or img_parent == src_parent):
                        issues.append(
                            PreFlightIssue(
                                severity=IssueSeverity.ERROR,
                                code="IMAGE_TARGET_ON_SOURCE_DISK",
                                message=(
                                    f"Das Image-Zielverzeichnis '{image_dir}' ({img_dev} @ {img_mp}) liegt auf demselben "
                                    f"Datenträger wie die Quelle ({source_device})! Bitte ein externes Ziel wählen."
                                ),
                            )
                        )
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
