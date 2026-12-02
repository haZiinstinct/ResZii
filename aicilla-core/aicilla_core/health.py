"""Drive health inspection via smartctl, nvme-cli, and kernel dmesg storage error scans."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from .executor import CommandExecutor
from .models import SmartHealthReport


def parse_smartctl_json(device: str, raw_json: str) -> SmartHealthReport:
    """Parse `smartctl -H -A -i -j <device>` JSON output into a SmartHealthReport."""
    data: dict[str, Any] = json.loads(raw_json)
    protocol = str(data.get("device", {}).get("protocol") or data.get("device", {}).get("type") or "unknown")
    model = str(data.get("model_name") or data.get("scsi_model_name") or "Unbekannt")
    serial = str(data.get("serial_number") or "N/A")
    firmware = str(data.get("firmware_version") or "")

    smart_status = data.get("smart_status") or {}
    passed = smart_status.get("passed")
    health_status = "PASSED" if passed is True else ("FAILED" if passed is False else "UNBEKANNT")

    temperature = None
    if isinstance(data.get("temperature"), dict):
        temperature = data["temperature"].get("current")

    power_on_hours = None
    if isinstance(data.get("power_on_time"), dict):
        power_on_hours = data["power_on_time"].get("hours")

    reallocated = None
    pending = None
    uncorrectable = None
    nvme_used = None
    nvme_media_errors = None
    nvme_spare = None
    warnings: list[str] = []

    # ATA SMART attributes table
    ata_table = (data.get("ata_smart_attributes") or {}).get("table") or []
    for attr in ata_table:
        attr_id = attr.get("id")
        raw_val = (attr.get("raw") or {}).get("value")
        if attr_id == 5:
            reallocated = raw_val
        elif attr_id == 197:
            pending = raw_val
        elif attr_id == 198:
            uncorrectable = raw_val
        elif attr_id == 9 and power_on_hours is None:
            power_on_hours = raw_val
        elif attr_id in (190, 194) and temperature is None and isinstance(raw_val, int):
            temperature = raw_val & 0xFF

    # NVMe SMART log
    nvme_log = data.get("nvme_smart_health_information_log") or {}
    if nvme_log:
        protocol = "NVMe"
        nvme_used = nvme_log.get("percentage_used")
        nvme_media_errors = nvme_log.get("media_errors")
        nvme_spare = nvme_log.get("available_spare")
        if temperature is None and "temperature" in nvme_log:
            temperature = nvme_log.get("temperature")
        if power_on_hours is None and "power_on_hours" in nvme_log:
            power_on_hours = nvme_log.get("power_on_hours")
        if nvme_log.get("critical_warning", 0):
            warnings.append(f"NVMe Critical Warning Bitmask: {nvme_log['critical_warning']}")

    if passed is False:
        warnings.append("KRITISCH: SMART-Gesamtstatus meldet FAILED – Datenträger sofort sichern!")
    if reallocated and reallocated > 0:
        warnings.append(f"Warnung: {reallocated} wiederzugewiesene Sektoren (Reallocated Sectors).")
    if pending and pending > 0:
        warnings.append(f"Warnung: {pending} schwebende/defekte Sektoren (Current Pending Sectors).")
    if uncorrectable and uncorrectable > 0:
        warnings.append(f"Warnung: {uncorrectable} nicht korrigierbare Sektoren.")
    if nvme_media_errors and nvme_media_errors > 0:
        warnings.append(f"Warnung: {nvme_media_errors} NVMe Media/Data-Integrity-Fehler.")
    if nvme_used is not None and nvme_used >= 85:
        warnings.append(f"Warnung: NVMe Verschleißgrad bei {nvme_used}%.")
    if temperature is not None and temperature >= 60:
        warnings.append(f"Warnung: Erhöhte Laufwerkstemperatur ({temperature} °C).")

    return SmartHealthReport(
        device=device,
        protocol=protocol,
        model=model,
        serial=serial,
        firmware=firmware,
        health_passed=passed,
        health_status=health_status,
        temperature_c=temperature,
        power_on_hours=power_on_hours,
        reallocated_sectors=reallocated,
        pending_sectors=pending,
        uncorrectable_sectors=uncorrectable,
        nvme_percentage_used=nvme_used,
        nvme_media_errors=nvme_media_errors,
        nvme_available_spare=nvme_spare,
        warnings=warnings,
    )


def parse_dmesg_storage_errors(dmesg_stdout: str, device_basename: str | None = None) -> list[str]:
    """Extract I/O, SATA, NVMe, and filesystem errors from dmesg output."""
    pattern = re.compile(
        r"(I/O error|blk_update_request|Buffer I/O error|EXT4-fs error|BTRFS error|XFS.*error|nvme\d+.*error|ata\d+.*(error|failed|reset)|medium error|unrecovered read error)",
        re.IGNORECASE,
    )
    matches: list[str] = []
    for line in dmesg_stdout.splitlines():
        if not pattern.search(line):
            continue
        if device_basename and device_basename not in line and not any(
            tok in line.lower() for tok in ("ata", "nvme", "blk_", "i/o error")
        ):
            continue
        matches.append(line.strip())
    return matches[-50:]


class HealthInspector:
    """Checks drive health via smartctl, nvme-cli, and kernel dmesg logs."""

    def __init__(self, executor: CommandExecutor | None = None) -> None:
        self.executor = executor or CommandExecutor()

    def check_device(self, device: str) -> SmartHealthReport:
        report: SmartHealthReport | None = None

        # 1. smartctl JSON mode
        res = self.executor.run(["smartctl", "-H", "-A", "-i", "-j", device], timeout=20)
        if res.stdout.strip().startswith("{"):
            try:
                report = parse_smartctl_json(device, res.stdout)
            except json.JSONDecodeError:
                report = None

        if report is None:
            # Fallback to classic text smartctl
            txt = self.executor.run(["smartctl", "-H", "-i", device], timeout=20)
            passed: bool | None = None
            if "PASSED" in txt.stdout or "OK" in txt.stdout:
                passed = True
            elif "FAILED" in txt.stdout:
                passed = False
            report = SmartHealthReport(
                device=device,
                health_passed=passed,
                health_status="PASSED" if passed else ("FAILED" if passed is False else "UNBEKANNT"),
                raw_summary=(txt.stdout or txt.stderr)[:2000],
            )
            if txt.returncode != 0 and passed is None:
                report.warnings.append(f"smartctl lieferte Exit-Code {txt.returncode}: {txt.stderr.strip()[:200]}")

        # 2. Additional nvme-cli smart-log if NVMe device
        if "nvme" in os.path.basename(device).lower() and self.executor.which("nvme"):
            nvme_res = self.executor.run(["nvme", "smart-log", "-o", "json", device], timeout=15)
            if nvme_res.returncode == 0 and nvme_res.stdout.strip().startswith("{"):
                try:
                    nv = json.loads(nvme_res.stdout)
                    report.protocol = "NVMe"
                    if report.nvme_percentage_used is None and "percent_used" in nv:
                        report.nvme_percentage_used = int(nv["percent_used"])
                    if report.nvme_media_errors is None and "media_errors" in nv:
                        report.nvme_media_errors = int(nv["media_errors"])
                    if report.nvme_available_spare is None and "avail_spare" in nv:
                        report.nvme_available_spare = int(nv["avail_spare"])
                    if report.temperature_c is None and "temperature" in nv:
                        temp_k = int(nv["temperature"])
                        report.temperature_c = temp_k - 273 if temp_k > 200 else temp_k
                except (json.JSONDecodeError, ValueError, TypeError):
                    pass

        # 3. dmesg storage I/O errors
        dmesg_res = self.executor.run(["dmesg", "--level=err,crit,alert,emerg"], timeout=10)
        if dmesg_res.returncode == 0 and dmesg_res.stdout:
            report.dmesg_errors = parse_dmesg_storage_errors(
                dmesg_res.stdout, device_basename=os.path.basename(device)
            )
            if report.dmesg_errors:
                report.warnings.append(
                    f"{len(report.dmesg_errors)} Kernel-I/O-/Speicherfehler in dmesg gefunden."
                )

        return report
