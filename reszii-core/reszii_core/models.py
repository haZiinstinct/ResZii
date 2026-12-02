"""Core data models for ResZii Engine, Safety Gate, Storage Inspection, and Progress Events."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_bytes(num_bytes: int | float | None) -> str:
    """Format byte counts in IEC/SI human-readable form."""
    if num_bytes is None or num_bytes < 0:
        return "unbekannt"
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if abs(value) < 1024.0 or unit == "PiB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} PiB"


class OperationEngine(str, Enum):
    RSYNC = "rsync"
    CLONEZILLA_OCS = "clonezilla_ocs"
    PARTCLONE = "partclone"
    RESCUE = "rescue"
    MOUNT = "mount"
    SYSTEM = "system"


class IssueSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class DeviceFingerprint(BaseModel):
    """Unambiguous hardware and filesystem identity of a storage device or partition."""

    device: str = Field(..., description="Block device path, e.g. /dev/nvme0n1 or /dev/sda1")
    model: str = Field(default="Unbekanntes Modell")
    serial: str = Field(default="N/A")
    size_bytes: int = Field(default=0)
    uuid: str = Field(default="")
    partuuid: str = Field(default="")
    fstype: str = Field(default="")
    label: str = Field(default="")
    mountpoint: str = Field(default="")
    transport: str = Field(default="")
    removable: bool = Field(default=False)
    read_only: bool = Field(default=False)

    @property
    def human_size(self) -> str:
        return format_bytes(self.size_bytes)

    def summary_line(self) -> str:
        parts = [self.device, self.model]
        if self.serial and self.serial != "N/A":
            parts.append(f"S/N: {self.serial}")
        parts.append(self.human_size)
        if self.fstype:
            parts.append(f"FS: {self.fstype}")
        if self.uuid:
            parts.append(f"UUID: {self.uuid}")
        if self.mountpoint:
            parts.append(f"Mount: {self.mountpoint}")
        return " | ".join(parts)


class PartitionInfo(BaseModel):
    device: str
    kname: str = ""
    parent_device: str = ""
    # Direct parent node (differs from parent_device for LUKS/LVM/RAID volumes stacked on a partition)
    container_device: str = ""
    size_bytes: int = 0
    fstype: str = ""
    uuid: str = ""
    partuuid: str = ""
    label: str = ""
    mountpoint: str = ""
    read_only: bool = False
    flags: list[str] = Field(default_factory=list)
    os_name: str = ""
    used_bytes: int | None = None
    available_bytes: int | None = None

    def to_fingerprint(self, parent_model: str = "", parent_serial: str = "") -> DeviceFingerprint:
        return DeviceFingerprint(
            device=self.device,
            model=parent_model or "Partition",
            serial=parent_serial or "N/A",
            size_bytes=self.size_bytes,
            uuid=self.uuid,
            partuuid=self.partuuid,
            fstype=self.fstype,
            label=self.label,
            mountpoint=self.mountpoint,
            read_only=self.read_only,
        )


class BlockDevice(BaseModel):
    device: str
    kname: str = ""
    type: str = "disk"
    model: str = "Unbekannt"
    serial: str = "N/A"
    size_bytes: int = 0
    transport: str = ""
    removable: bool = False
    read_only: bool = False
    partition_table: str = ""
    fstype: str = ""
    uuid: str = ""
    mountpoint: str = ""
    partitions: list[PartitionInfo] = Field(default_factory=list)

    @property
    def human_size(self) -> str:
        return format_bytes(self.size_bytes)

    def to_fingerprint(self) -> DeviceFingerprint:
        return DeviceFingerprint(
            device=self.device,
            model=self.model,
            serial=self.serial,
            size_bytes=self.size_bytes,
            uuid=self.uuid,
            fstype=self.fstype,
            mountpoint=self.mountpoint,
            transport=self.transport,
            removable=self.removable,
            read_only=self.read_only,
        )


class StorageTopology(BaseModel):
    """Complete view of local disks, partitions, LVM, MD RAID, and ZFS pools."""

    timestamp: datetime = Field(default_factory=utc_now)
    devices: list[BlockDevice] = Field(default_factory=list)
    lvm_vgs: list[dict[str, Any]] = Field(default_factory=list)
    lvm_lvs: list[dict[str, Any]] = Field(default_factory=list)
    raid_arrays: list[dict[str, Any]] = Field(default_factory=list)
    zfs_pools: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def find_device(self, device_path: str) -> BlockDevice | None:
        for dev in self.devices:
            if dev.device == device_path or dev.kname == device_path:
                return dev
        return None

    def find_partition(self, device_path: str) -> tuple[BlockDevice | None, PartitionInfo | None]:
        for dev in self.devices:
            for part in dev.partitions:
                if part.device == device_path or part.kname == device_path:
                    return dev, part
        return None, None

    def find_fingerprint(self, device_path: str) -> DeviceFingerprint | None:
        dev = self.find_device(device_path)
        if dev:
            return dev.to_fingerprint()
        parent, part = self.find_partition(device_path)
        if part:
            return part.to_fingerprint(
                parent_model=parent.model if parent else "",
                parent_serial=parent.serial if parent else "",
            )
        return None


class SmartHealthReport(BaseModel):
    device: str
    protocol: str = "unknown"
    model: str = "Unbekannt"
    serial: str = "N/A"
    firmware: str = ""
    health_passed: bool | None = None
    health_status: str = "UNBEKANNT"
    temperature_c: int | None = None
    power_on_hours: int | None = None
    reallocated_sectors: int | None = None
    pending_sectors: int | None = None
    uncorrectable_sectors: int | None = None
    nvme_percentage_used: int | None = None
    nvme_media_errors: int | None = None
    nvme_available_spare: int | None = None
    dmesg_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    raw_summary: str = ""


class EfiBootEntry(BaseModel):
    boot_id: str
    label: str
    active: bool = True
    path: str = ""


class BootInspectionReport(BaseModel):
    is_uefi: bool = False
    secure_boot_enabled: bool | None = None
    boot_current: str = ""
    boot_order: list[str] = Field(default_factory=list)
    efi_entries: list[EfiBootEntry] = Field(default_factory=list)
    efi_partitions: list[DeviceFingerprint] = Field(default_factory=list)
    detected_os: list[dict[str, str]] = Field(default_factory=list)
    fstab_entries: list[dict[str, str]] = Field(default_factory=list)
    bootloaders_found: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ProgressEvent(BaseModel):
    """Unified progress event emitted by rsync, partclone, ocs-sr, and ddrescue."""

    operation_id: str
    engine: OperationEngine
    phase: str = "running"
    percent: float = Field(default=0.0, ge=0.0, le=100.0)
    bytes_transferred: int | None = None
    total_bytes: int | None = None
    speed_mb_s: float | None = None
    eta_seconds: int | None = None
    elapsed_seconds: int | None = None
    current_item: str = ""
    message: str = ""
    raw_line: str = ""
    timestamp: datetime = Field(default_factory=utc_now)


class PreFlightIssue(BaseModel):
    severity: IssueSeverity
    code: str
    message: str


class PreFlightReport(BaseModel):
    passed: bool
    checked_at: datetime = Field(default_factory=utc_now)
    required_bytes: int | None = None
    available_bytes: int | None = None
    safety_margin_bytes: int = 0
    source_fingerprints: list[DeviceFingerprint] = Field(default_factory=list)
    target_fingerprints: list[DeviceFingerprint] = Field(default_factory=list)
    read_only_recommended: bool = False
    dry_run_summary: dict[str, Any] = Field(default_factory=dict)
    issues: list[PreFlightIssue] = Field(default_factory=list)

    @property
    def errors(self) -> list[PreFlightIssue]:
        return [i for i in self.issues if i.severity == IssueSeverity.ERROR]

    @property
    def warnings(self) -> list[PreFlightIssue]:
        return [i for i in self.issues if i.severity == IssueSeverity.WARNING]


class ActionPlan(BaseModel):
    """Immutable proposal for a write or destructive operation gated by SafetyGate."""

    plan_id: str
    action_type: str
    engine: OperationEngine
    title: str
    description: str
    destructive: bool = True
    requires_double_confirm: bool = False
    commands_preview: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)
    source_fingerprints: list[DeviceFingerprint] = Field(default_factory=list)
    target_fingerprints: list[DeviceFingerprint] = Field(default_factory=list)
    preflight: PreFlightReport
    parameter_digest: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    approved: bool = False
    approval_token: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None


class JobResult(BaseModel):
    operation_id: str
    engine: OperationEngine
    success: bool
    returncode: int = 0
    summary: str = ""
    started_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime = Field(default_factory=utc_now)
    duration_seconds: float = 0.0
    output_path: str = ""
    log_path: str = ""
    metrics: dict[str, Any] = Field(default_factory=dict)
    commands_executed: list[str] = Field(default_factory=list)
    stderr_tail: str = ""
    error_message: str = ""


class RsyncDryRunStats(BaseModel):
    total_files: int = 0
    created_files: int = 0
    deleted_files: int = 0
    transferred_files: int = 0
    total_file_size_bytes: int = 0
    total_transferred_bytes: int = 0
    literal_data_bytes: int = 0
    matched_data_bytes: int = 0
    raw_output: str = ""


class ClonezillaPartitionImage(BaseModel):
    partition_name: str
    image_type: Literal["partclone", "dd", "ntfsclone", "partimage", "swap", "missing"]
    filesystem: str = "unknown"
    compression: str = "unknown"
    files: list[str] = Field(default_factory=list)
    estimated_size_bytes: int = 0
    is_lvm: bool = False
    vg_name: str = ""
    lv_path: str = ""


class ClonezillaImageInfo(BaseModel):
    image_dir: str
    image_name: str
    disks: list[str] = Field(default_factory=list)
    parts: list[str] = Field(default_factory=list)
    partition_table_type: str = "unknown"
    has_mbr: bool = False
    has_gpt_backup: bool = False
    has_efi_nvram: bool = False
    encrypted_ecryptfs: bool = False
    total_disk_bytes: int = 0
    total_image_file_bytes: int = 0
    partitions: list[ClonezillaPartitionImage] = Field(default_factory=list)
    notes: str = ""
    warnings: list[str] = Field(default_factory=list)
