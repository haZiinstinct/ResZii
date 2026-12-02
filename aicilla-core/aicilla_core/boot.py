"""Boot environment inspection: UEFI/BIOS mode, efibootmgr, fstab, GRUB & Windows bootloaders."""

from __future__ import annotations

import os
import re

from .executor import CommandExecutor
from .models import BootInspectionReport, EfiBootEntry
from .storage import StorageInspector


def parse_efibootmgr_output(stdout: str) -> tuple[str, list[str], list[EfiBootEntry]]:
    """Parse `efibootmgr -v` output into (boot_current, boot_order, entries)."""
    boot_current = ""
    boot_order: list[str] = []
    entries: list[EfiBootEntry] = []

    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("BootCurrent:"):
            boot_current = line.split(":", 1)[1].strip()
        elif line.startswith("BootOrder:"):
            raw = line.split(":", 1)[1].strip()
            boot_order = [x.strip() for x in raw.split(",") if x.strip()]
        else:
            m = re.match(r"^Boot([0-9A-Fa-f]{4})(\*?)\s+(.+)$", line)
            if m:
                boot_id, star, rest = m.groups()
                parts = rest.split("\t", 1)
                label = parts[0].strip()
                path = parts[1].strip() if len(parts) > 1 else ""
                entries.append(
                    EfiBootEntry(
                        boot_id=boot_id,
                        label=label,
                        active=(star == "*"),
                        path=path,
                    )
                )
    return boot_current, boot_order, entries


def parse_fstab(content: str) -> list[dict[str, str]]:
    """Parse /etc/fstab into structured dicts."""
    entries: list[dict[str, str]] = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cols = stripped.split()
        if len(cols) >= 4:
            entries.append(
                {
                    "spec": cols[0],
                    "mountpoint": cols[1],
                    "fstype": cols[2],
                    "options": cols[3],
                    "dump": cols[4] if len(cols) > 4 else "0",
                    "pass": cols[5] if len(cols) > 5 else "0",
                }
            )
    return entries


def parse_os_prober(stdout: str) -> list[dict[str, str]]:
    """Parse `os-prober` lines of form `device:long_name:short_name:loader`."""
    results: list[dict[str, str]] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped or ":" not in stripped:
            continue
        parts = stripped.split(":")
        results.append(
            {
                "device": parts[0],
                "name": parts[1] if len(parts) > 1 else "",
                "short_name": parts[2] if len(parts) > 2 else "",
                "loader": parts[3] if len(parts) > 3 else "",
            }
        )
    return results


class BootInspector:
    """Inspects UEFI/BIOS boot configuration, EFI entries, fstab, and installed OS bootloaders."""

    def __init__(
        self,
        executor: CommandExecutor | None = None,
        storage_inspector: StorageInspector | None = None,
    ) -> None:
        self.executor = executor or CommandExecutor()
        self.storage = storage_inspector or StorageInspector(self.executor)

    def inspect(self, target_root: str | None = None) -> BootInspectionReport:
        warnings: list[str] = []
        is_uefi = os.path.isdir("/sys/firmware/efi")
        secure_boot: bool | None = None

        if is_uefi and self.executor.which("mokutil"):
            sb = self.executor.run(["mokutil", "--sb-state"], timeout=10)
            if sb.returncode == 0:
                if "SecureBoot enabled" in sb.stdout:
                    secure_boot = True
                elif "SecureBoot disabled" in sb.stdout:
                    secure_boot = False

        boot_current = ""
        boot_order: list[str] = []
        efi_entries: list[EfiBootEntry] = []
        if is_uefi and self.executor.which("efibootmgr"):
            efi_res = self.executor.run(["efibootmgr", "-v"], timeout=10)
            if efi_res.returncode == 0:
                boot_current, boot_order, efi_entries = parse_efibootmgr_output(efi_res.stdout)
            else:
                warnings.append(f"efibootmgr fehlgeschlagen: {efi_res.stderr.strip()}")

        # Find EFI System Partitions from topology
        topo = self.storage.inspect()
        efi_partitions = []
        for dev in topo.devices:
            for part in dev.partitions:
                if part.fstype.lower() in {"vfat", "fat32", "fat16"} and part.size_bytes <= 2 * 1024**3:
                    efi_partitions.append(part.to_fingerprint(dev.model, dev.serial))

        # os-prober
        detected_os: list[dict[str, str]] = []
        if self.executor.which("os-prober"):
            prober = self.executor.run(["os-prober"], timeout=30)
            if prober.returncode == 0 and prober.stdout.strip():
                detected_os = parse_os_prober(prober.stdout)

        # fstab (from target_root if given, else /etc/fstab)
        fstab_path = os.path.join(target_root, "etc", "fstab") if target_root else "/etc/fstab"
        fstab_entries: list[dict[str, str]] = []
        if os.path.isfile(fstab_path):
            try:
                with open(fstab_path, encoding="utf-8", errors="replace") as fh:
                    fstab_entries = parse_fstab(fh.read())
            except OSError as exc:
                warnings.append(f"Konnte {fstab_path} nicht lesen: {exc}")

        bootloaders_found: list[str] = []
        for entry in efi_entries:
            low = (entry.label + " " + entry.path).lower()
            if "microsoft" in low or "bootmgfw" in low:
                bootloaders_found.append(f"Windows Boot Manager ({entry.boot_id}: {entry.label})")
            elif "grub" in low or "ubuntu" in low or "debian" in low or "shim" in low:
                bootloaders_found.append(f"GRUB/Linux EFI ({entry.boot_id}: {entry.label})")

        return BootInspectionReport(
            is_uefi=is_uefi,
            secure_boot_enabled=secure_boot,
            boot_current=boot_current,
            boot_order=boot_order,
            efi_entries=efi_entries,
            efi_partitions=efi_partitions,
            detected_os=detected_os,
            fstab_entries=fstab_entries,
            bootloaders_found=bootloaders_found,
            warnings=warnings,
        )
