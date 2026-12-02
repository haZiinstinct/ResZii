"""ResZii Core Engine: unified Python API for GUI, CLI, and AI Agent."""

from __future__ import annotations

from .boot import BootInspector, parse_efibootmgr_output, parse_fstab, parse_os_prober
from .clonezilla_engine import (
    ClonezillaEngine,
    ClonezillaJobConfig,
    ImageExplorer,
    MountedImageSession,
    parse_clonezilla_image_dir,
    parse_partclone_progress_line,
)
from .command_library import (
    CATEGORIES,
    COMMAND_LIBRARY,
    CommandEntry,
    format_cli_library,
    search_commands,
)
from .executor import CommandExecutor, CommandResult, c_locale_env, format_command
from .health import HealthInspector, parse_dmesg_storage_errors, parse_smartctl_json
from .models import (
    ActionPlan,
    BlockDevice,
    BootInspectionReport,
    ClonezillaImageInfo,
    ClonezillaPartitionImage,
    DeviceFingerprint,
    EfiBootEntry,
    IssueSeverity,
    JobResult,
    OperationEngine,
    PartitionInfo,
    PreFlightIssue,
    PreFlightReport,
    ProgressEvent,
    RsyncDryRunStats,
    SmartHealthReport,
    StorageTopology,
    format_bytes,
)
from .mounts import MountManager, MountSpec
from .preflight import PreFlightChecker, get_path_free_bytes, is_remote_rsync_spec
from .rescue_tools import RescueToolkit
from .rsync_engine import (
    RsyncEngine,
    RsyncJobConfig,
    parse_rsync_progress2,
    parse_rsync_stats,
)
from .safety import SafetyGate, SafetyGateError
from .storage import (
    StorageInspector,
    parse_blkid_output,
    parse_lsblk_json,
    parse_proc_mdstat,
)


class ResZiiEngine:
    """Single cohesive facade binding storage, health, boot, rsync, Clonezilla, mounts, and rescue tools."""

    def __init__(self, executor: CommandExecutor | None = None) -> None:
        self.executor = executor or CommandExecutor()
        self.safety_gate = SafetyGate()
        self.storage = StorageInspector(self.executor)
        self.health = HealthInspector(self.executor)
        self.boot = BootInspector(self.executor, self.storage)
        self.preflight = PreFlightChecker(self.executor, self.storage)
        self.safety_gate.device_verifier = self._verify_plan_devices
        self.rsync = RsyncEngine(self.executor, self.preflight, self.safety_gate)
        self.clonezilla = ClonezillaEngine(self.executor, self.preflight, self.safety_gate)
        self.image_explorer = ImageExplorer(self.executor)
        self.mounts = MountManager(self.executor, self.safety_gate)
        self.rescue = RescueToolkit(self.executor, self.preflight, self.safety_gate)

    def _verify_plan_devices(self, plan: ActionPlan) -> str | None:
        """Guard against /dev/sdX renumbering (USB re-plug) and new mounts between approval and execution."""
        planned = [fp for fp in plan.target_fingerprints if fp.device.startswith("/dev/")]
        if not planned:
            return None
        topo = self.storage.inspect()
        for old in planned:
            new = topo.find_fingerprint(old.device)
            if new is None:
                return f"{old.device} ist nicht mehr vorhanden."
            if (old.serial, old.size_bytes) != (new.serial, new.size_bytes):
                return (
                    f"{old.device} ist jetzt ein anderes Gerät "
                    f"(geplant: {old.model} S/N {old.serial}, {old.human_size}; "
                    f"jetzt: {new.model} S/N {new.serial}, {new.human_size})."
                )
            if not old.mountpoint:
                busy = self.preflight.busy_mounts(old.device, topo)
                if busy:
                    return f"{old.device} wurde inzwischen eingehängt ({', '.join(busy)})."
        return None


__all__ = [
    "CATEGORIES",
    "COMMAND_LIBRARY",
    "ActionPlan",
    "BlockDevice",
    "BootInspectionReport",
    "BootInspector",
    "ClonezillaEngine",
    "ClonezillaImageInfo",
    "ClonezillaJobConfig",
    "ClonezillaPartitionImage",
    "CommandEntry",
    "CommandExecutor",
    "CommandResult",
    "DeviceFingerprint",
    "EfiBootEntry",
    "HealthInspector",
    "ImageExplorer",
    "IssueSeverity",
    "JobResult",
    "MountManager",
    "MountSpec",
    "MountedImageSession",
    "OperationEngine",
    "PartitionInfo",
    "PreFlightChecker",
    "PreFlightIssue",
    "PreFlightReport",
    "ProgressEvent",
    "ResZiiEngine",
    "RescueToolkit",
    "RsyncDryRunStats",
    "RsyncEngine",
    "RsyncJobConfig",
    "SafetyGate",
    "SafetyGateError",
    "SmartHealthReport",
    "StorageInspector",
    "StorageTopology",
    "c_locale_env",
    "format_bytes",
    "format_cli_library",
    "format_command",
    "get_path_free_bytes",
    "is_remote_rsync_spec",
    "parse_blkid_output",
    "parse_clonezilla_image_dir",
    "parse_dmesg_storage_errors",
    "parse_efibootmgr_output",
    "parse_fstab",
    "parse_lsblk_json",
    "parse_os_prober",
    "parse_partclone_progress_line",
    "parse_proc_mdstat",
    "parse_rsync_progress2",
    "parse_rsync_stats",
    "parse_smartctl_json",
    "search_commands",
]
