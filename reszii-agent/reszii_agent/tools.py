"""MCP-compatible system tool registry separating Read-Only diagnostics from Safety-Gated actions."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from reszii_core import (
    ActionPlan,
    ClonezillaJobConfig,
    JobResult,
    MountSpec,
    ProgressEvent,
    ResZiiEngine,
    RsyncJobConfig,
)
from reszii_llm import ToolDefinition

ToolCategory = Literal["read_only", "write_action"]

# Arguments that must name a block device; everything else that is a string must at least not look like an option.
_DEVICE_ARGS = frozenset({"device", "root_partition", "target_disk", "efi_partition", "boot_partition"})
_DEVICE_RE = re.compile(r"/dev/[A-Za-z0-9][A-Za-z0-9/_.:+-]*")
_FREE_TEXT_ARGS = frozenset({"notes"})


def _check_string(key: str, value: str) -> None:
    if "\x00" in value or "\n" in value or "\r" in value:
        raise ValueError(f"'{key}' enthält Steuerzeichen.")
    if key in _DEVICE_ARGS:
        if not _DEVICE_RE.fullmatch(value) or ".." in value:
            raise ValueError(f"'{key}' muss ein Blockgerät unter /dev/ sein (erhalten: {value!r}).")
    elif key not in _FREE_TEXT_ARGS and value.startswith("-"):
        # Tool arguments come from an LLM (and thus possibly from injected text such as a partition label):
        # a leading dash would be parsed as a command-line option by rsync, smartctl, mount, ...
        raise ValueError(f"'{key}' darf nicht mit '-' beginnen (erhalten: {value!r}).")


def validate_tool_arguments(schema: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """Validate/coerce LLM-supplied arguments against the tool's JSON schema (strict subset we use)."""
    props: dict[str, Any] = schema.get("properties") or {}
    unknown = sorted(set(args) - set(props))
    if unknown:
        raise ValueError(f"unbekannte Parameter: {', '.join(unknown)}")
    missing = [k for k in schema.get("required") or [] if args.get(k) in (None, "")]
    if missing:
        raise ValueError(f"Pflichtparameter fehlen: {', '.join(missing)}")

    clean: dict[str, Any] = {}
    for key, value in args.items():
        if value is None:
            continue
        spec = props[key]
        expected = spec.get("type")
        if expected == "boolean":
            # bool("false") would be True - accept real booleans and the two literal strings only.
            if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
                value = value.strip().lower() == "true"
            if not isinstance(value, bool):
                raise ValueError(f"'{key}' muss true oder false sein.")
        elif expected == "integer":
            if isinstance(value, str) and value.strip().lstrip("+").isdigit():
                value = int(value)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"'{key}' muss eine ganze Zahl sein.")
        elif expected == "string":
            if not isinstance(value, str):
                raise ValueError(f"'{key}' muss ein String sein.")
            _check_string(key, value)
        elif expected == "array":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"'{key}' muss eine Liste von Strings sein.")
            for item in value:
                _check_string(key, item)
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"'{key}' muss einer von {spec['enum']} sein.")
        clean[key] = value
    return clean


@dataclass
class RegisteredTool:
    definition: ToolDefinition
    category: ToolCategory
    handler: Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class ToolDispatchOutcome:
    tool_name: str
    category: ToolCategory
    payload: dict[str, Any]
    pending_plan: ActionPlan | None = None


class ToolRegistry:
    """MCP-compatible registry bridging ResZii Core Engine with LLMs and MCP clients."""

    def __init__(self, engine: ResZiiEngine) -> None:
        self.engine = engine
        self._tools: dict[str, RegisteredTool] = {}
        self._register_builtin_tools()

    def register(
        self,
        *,
        name: str,
        description: str,
        category: ToolCategory,
        input_schema: dict[str, Any],
        handler: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self._tools[name] = RegisteredTool(
            definition=ToolDefinition(
                name=name,
                description=description,
                input_schema=input_schema,
            ),
            category=category,
            handler=handler,
        )

    def get_definitions(self) -> list[ToolDefinition]:
        return [t.definition for t in self._tools.values()]

    def get_mcp_tools_list(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.definition.name,
                "description": t.definition.description,
                "inputSchema": t.definition.input_schema,
                "annotations": {
                    "readOnlyHint": t.category == "read_only",
                    "destructiveHint": t.category == "write_action",
                },
            }
            for t in self._tools.values()
        ]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> ToolDispatchOutcome:
        args = dict(arguments or {})
        tool = self._tools.get(name)
        if tool is None:
            return ToolDispatchOutcome(
                tool_name=name,
                category="read_only",
                payload={"error": f"Unbekanntes Tool: {name}"},
            )

        try:
            args = validate_tool_arguments(tool.definition.input_schema, args)
        except ValueError as exc:
            return ToolDispatchOutcome(
                tool_name=name,
                category=tool.category,
                payload={"error": f"Ungültige Argumente für {name}: {exc}"},
            )

        if tool.category == "read_only":
            try:
                result = tool.handler(args)
                return ToolDispatchOutcome(tool_name=name, category="read_only", payload=result)
            except Exception as exc:
                return ToolDispatchOutcome(
                    tool_name=name,
                    category="read_only",
                    payload={"error": str(exc)},
                )

        # Write / Action tool: NEVER executes directly; always builds an ActionPlan gated by SafetyGate.
        try:
            plan_payload = tool.handler(args)
            plan_id = plan_payload.get("plan_id")
            plan = self.engine.safety_gate.get_plan(plan_id) if plan_id else None
            return ToolDispatchOutcome(
                tool_name=name,
                category="write_action",
                payload=plan_payload,
                pending_plan=plan,
            )
        except Exception as exc:
            return ToolDispatchOutcome(
                tool_name=name,
                category="write_action",
                payload={"error": str(exc)},
            )

    def execute_approved_plan(
        self,
        plan_id: str,
        approval_token: str,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        secret_password: str | None = None,
    ) -> JobResult:
        """Execute a previously planned write/action tool AFTER explicit SafetyGate approval."""
        plan = self.engine.safety_gate.get_plan(plan_id)
        if plan is None:
            raise ValueError(f"Plan '{plan_id}' nicht gefunden.")

        action = plan.action_type
        if action == "run_rsync_backup":
            return self.engine.rsync.execute_plan(
                plan_id,
                approval_token,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=cancel_event,
            )
        if action == "run_clonezilla_job":
            return self.engine.clonezilla.execute_plan(
                plan_id,
                approval_token,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=cancel_event,
            )
        if action == "repair_bootloader":
            return self.engine.rescue.execute_repair_bootloader(plan_id, approval_token)
        if action == "manage_partitions":
            return self.engine.rescue.execute_manage_partitions(plan_id, approval_token)
        if action == "recover_data":
            return self.engine.rescue.execute_recover_data(
                plan_id,
                approval_token,
                on_progress=on_progress,
                on_log=on_log,
                cancel_event=cancel_event,
            )
        if action == "mount_targets":
            return self.engine.mounts.execute_mount_plan(
                plan_id,
                approval_token,
                secret_password=secret_password,
            )
        if action == "reset_password":
            return self.engine.rescue.execute_password_reset(
                plan_id,
                approval_token,
                new_linux_password=secret_password,
            )
        if action == "secure_wipe":
            return self.engine.rescue.execute_secure_wipe(
                plan_id,
                approval_token,
                on_log=on_log,
                cancel_event=cancel_event,
            )
        raise ValueError(f"Unbekannter Aktionstyp: {action}")

    @staticmethod
    def _plan_response(plan: ActionPlan) -> dict[str, Any]:
        return {
            "status": "awaiting_approval",
            "plan_id": plan.plan_id,
            "action_type": plan.action_type,
            "title": plan.title,
            "description": plan.description,
            "destructive": plan.destructive,
            "requires_double_confirm": plan.requires_double_confirm,
            "preflight_passed": plan.preflight.passed,
            "preflight_issues": [i.model_dump() for i in plan.preflight.issues],
            "dry_run_summary": plan.preflight.dry_run_summary,
            "source_fingerprints": [fp.summary_line() for fp in plan.source_fingerprints],
            "target_fingerprints": [fp.summary_line() for fp in plan.target_fingerprints],
            "commands_preview": plan.commands_preview,
            "message": (
                "Safety Gate aktiv: Diese Schreib-/Rettungsaktion wurde vorbereitet, aber noch NICHT ausgeführt. "
                "Bitte dem Benutzer den Plan und die Pre-Flight-Prüfung zur expliziten Freigabe vorlegen."
            ),
        }

    def _register_builtin_tools(self) -> None:
        # ---- READ-ONLY DIAGNOSIS TOOLS (auto-executed) ----
        self.register(
            name="inspect_storage",
            description="Liest alle lokalen Laufwerke, Partitionen, UUIDs, Seriennummern, Mountpoints, LVM, MD-RAID und ZFS (Read-Only).",
            category="read_only",
            input_schema={
                "type": "object",
                "properties": {
                    "include_loop": {
                        "type": "boolean",
                        "description": "Auch Loop-/ZRAM-Geräte einschließen (Standard: false)",
                    }
                },
            },
            handler=lambda args: self.engine.storage.inspect(
                include_loop=bool(args.get("include_loop", False))
            ).model_dump(mode="json"),
        )

        self.register(
            name="check_health",
            description="Prüft SMART-Zustand (smartctl), NVMe-Smart-Log und Kernel-I/O-Fehler (dmesg) für ein Laufwerk (Read-Only).",
            category="read_only",
            input_schema={
                "type": "object",
                "properties": {
                    "device": {
                        "type": "string",
                        "description": "Blockgerät, z. B. /dev/sda oder /dev/nvme0n1",
                    }
                },
                "required": ["device"],
            },
            handler=lambda args: self.engine.health.check_device(args["device"]).model_dump(mode="json"),
        )

        self.register(
            name="inspect_boot",
            description="Analysiert UEFI/BIOS-Modus, efibootmgr-Einträge, EFI-Partitionen, erkannte Betriebssysteme (GRUB/Windows) und fstab (Read-Only).",
            category="read_only",
            input_schema={
                "type": "object",
                "properties": {
                    "target_root": {
                        "type": "string",
                        "description": "Optionaler Mountpoint eines Ziel-Linux-Systems zur Prüfung dessen /etc/fstab",
                    }
                },
            },
            handler=lambda args: self.engine.boot.inspect(
                target_root=args.get("target_root")
            ).model_dump(mode="json"),
        )

        self.register(
            name="inspect_clonezilla_image",
            description="Liest Metadaten (Disks, Partitionen, Dateisysteme, Größe, Kompression) eines bestehenden Clonezilla-Images (Read-Only).",
            category="read_only",
            input_schema={
                "type": "object",
                "properties": {
                    "image_dir": {
                        "type": "string",
                        "description": "Pfad zum Clonezilla-Image-Verzeichnis",
                    }
                },
                "required": ["image_dir"],
            },
            handler=lambda args: self.engine.clonezilla.inspect_image(args["image_dir"]).model_dump(mode="json"),
        )

        self.register(
            name="rsync_dry_run",
            description="Führt eine sichere rsync --dry-run --stats Simulation durch, um Dateianzahl und benötigtes Datenvolumen exakt zu berechnen (Read-Only).",
            category="read_only",
            input_schema={
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "Quellpfad"},
                    "destination": {"type": "string", "description": "Zielpfad"},
                    "incremental_snapshot": {"type": "boolean", "default": True},
                    "verify_checksum": {"type": "boolean", "default": False},
                    "excludes": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["source", "destination"],
            },
            handler=self._handle_rsync_dry_run,
        )

        # ---- WRITE / ACTION TOOLS (strictly Safety-Gated) ----
        self.register(
            name="run_rsync_backup",
            description="Plant ein fehlertolerantes rsync-Backup (inkl. Dry-Run, Pre-Flight-Speicherprüfung und optionalen --link-dest Snapshots). Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "source": {"type": "string", "description": "Quellverzeichnis, z. B. /mnt/src/home/"},
                    "destination": {"type": "string", "description": "Zielverzeichnis, z. B. /mnt/nas/backups"},
                    "incremental_snapshot": {"type": "boolean", "default": True},
                    "resume_partial": {"type": "boolean", "default": False},
                    "verify_checksum": {"type": "boolean", "default": False},
                    "delete_extraneous": {"type": "boolean", "default": False},
                    "excludes": {"type": "array", "items": {"type": "string"}},
                    "run_dry_run": {"type": "boolean", "default": True},
                },
                "required": ["source", "destination"],
            },
            handler=self._handle_plan_rsync,
        )

        self.register(
            name="run_clonezilla_job",
            description="Plant einen Clonezilla/Partclone Block-Job (savedisk, saveparts, restoredisk, restoreparts, clone) inkl. Pre-Flight-Prüfung. Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["savedisk", "saveparts", "restoredisk", "restoreparts", "clone"],
                    },
                    "source": {"type": "string", "description": "Quellgerät (/dev/...) oder Image-Name bei Restore"},
                    "target": {"type": "string", "description": "Image-Name bei Save oder Zielgerät (/dev/...) bei Restore/Clone"},
                    "image_repo_dir": {"type": "string", "default": "/home/partimag"},
                    "compression": {"type": "string", "enum": ["zstd", "gzip", "xz", "uncompressed"], "default": "zstd"},
                    "use_ocs_sr": {"type": "boolean", "default": True},
                    "rescue_mode": {"type": "boolean", "default": False},
                    "notes": {"type": "string", "default": ""},
                },
                "required": ["mode", "source", "target"],
            },
            handler=self._handle_plan_clonezilla,
        )

        self.register(
            name="repair_bootloader",
            description="Plant eine automatische GRUB2 UEFI- oder Legacy-BIOS-Bootloader-Reparatur per Chroot. Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "root_partition": {"type": "string", "description": "Linux Root-Partition, z. B. /dev/nvme0n1p2"},
                    "target_disk": {"type": "string", "description": "Ziel-Laufwerk, z. B. /dev/nvme0n1"},
                    "mode": {"type": "string", "enum": ["auto", "uefi", "bios"], "default": "auto"},
                    "efi_partition": {"type": "string", "description": "EFI-Systempartition bei UEFI, z. B. /dev/nvme0n1p1"},
                    "boot_partition": {"type": "string", "description": "Separate /boot-Partition, falls vorhanden (sonst wird die fstab des Zielsystems ausgewertet)"},
                },
                "required": ["root_partition", "target_disk"],
            },
            handler=self._handle_plan_repair_boot,
        )

        self.register(
            name="manage_partitions",
            description="Plant eine Partitions- oder Dateisystem-Aktion (mklabel, mkpart, fsck, mkfs). Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "device": {"type": "string", "description": "Zielgerät oder Partition"},
                    "operation": {"type": "string", "enum": ["mklabel", "mkpart", "fsck", "mkfs"]},
                    "args": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["device", "operation"],
            },
            handler=self._handle_plan_partitions,
        )

        self.register(
            name="recover_data",
            description="Plant eine Datenrettung per ddrescue (mit Mapfile), photorec oder testdisk. Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "tool": {"type": "string", "enum": ["ddrescue", "testdisk", "photorec"]},
                    "source": {"type": "string", "description": "Defektes Quellgerät oder Image"},
                    "destination": {"type": "string", "description": "Ziel-Image, Ziel-Gerät oder Ziel-Ordner"},
                    "mapfile": {"type": "string", "description": "Optionaler Pfad zum ddrescue Mapfile"},
                    "retry_passes": {"type": "integer", "default": 3},
                },
                "required": ["tool", "source", "destination"],
            },
            handler=self._handle_plan_recover,
        )

        self.register(
            name="mount_targets",
            description="Plant das Einhängen eines lokalen Geräts, SMB-, NFS-, SSHFS-, rclone- oder LUKS-Ziels. Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "protocol": {"type": "string", "enum": ["local", "smb", "nfs", "sshfs", "rclone", "luks"]},
                    "source": {"type": "string", "description": "Gerät, Share (//nas/share), NFS-Export, SSHFS-Ziel oder rclone Remote"},
                    "mountpoint": {"type": "string", "description": "Lokaler Ziel-Mountpoint, z. B. /mnt/nas"},
                    "read_only": {"type": "boolean", "default": False},
                    "username": {"type": "string"},
                    "domain": {"type": "string"},
                },
                "required": ["protocol", "source", "mountpoint"],
            },
            handler=self._handle_plan_mount,
        )

        self.register(
            name="reset_password",
            description="Plant das Zurücksetzen eines Windows- (chntpw) oder Linux-Benutzerpassworts. Erfordert Safety-Gate-Freigabe.",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "os_type": {"type": "string", "enum": ["windows", "linux"]},
                    "mountpoint": {"type": "string"},
                    "username": {"type": "string"},
                },
                "required": ["os_type", "mountpoint", "username"],
            },
            handler=lambda args: self._plan_response(
                self.engine.rescue.plan_password_reset(
                    os_type=args["os_type"],
                    mountpoint=args["mountpoint"],
                    username=args["username"],
                )
            ),
        )

        self.register(
            name="secure_wipe",
            description="Plant das unwiderrufliche sichere Löschen eines Laufwerks via nwipe (erfordert doppelte Bestätigung).",
            category="write_action",
            input_schema={
                "type": "object",
                "properties": {
                    "device": {"type": "string"},
                    "method": {"type": "string", "enum": ["zero", "dodshort", "prng", "gutmann"], "default": "dodshort"},
                    "verify": {"type": "string", "enum": ["off", "last", "all"], "default": "last"},
                },
                "required": ["device"],
            },
            handler=lambda args: self._plan_response(
                self.engine.rescue.plan_secure_wipe(
                    device=args["device"],
                    method=args.get("method", "dodshort"),
                    verify=args.get("verify", "last"),
                )
            ),
        )

    def _handle_rsync_dry_run(self, args: dict[str, Any]) -> dict[str, Any]:
        cfg = RsyncJobConfig(
            source=args["source"],
            destination=args["destination"],
            incremental_snapshot=bool(args.get("incremental_snapshot", True)),
            verify_checksum=bool(args.get("verify_checksum", False)),
            excludes=list(args.get("excludes") or []),
        )
        stats, cmd = self.engine.rsync.dry_run(cfg)
        return {"command": cmd, "stats": stats.model_dump(mode="json")}

    def _handle_plan_rsync(self, args: dict[str, Any]) -> dict[str, Any]:
        cfg = RsyncJobConfig(
            source=args["source"],
            destination=args["destination"],
            incremental_snapshot=bool(args.get("incremental_snapshot", True)),
            resume_partial=bool(args.get("resume_partial", False)),
            verify_checksum=bool(args.get("verify_checksum", False)),
            delete_extraneous=bool(args.get("delete_extraneous", False)),
            excludes=list(args.get("excludes") or []),
        )
        plan = self.engine.rsync.plan_backup(cfg, run_dry_run=bool(args.get("run_dry_run", True)))
        return self._plan_response(plan)

    def _handle_plan_clonezilla(self, args: dict[str, Any]) -> dict[str, Any]:
        cfg = ClonezillaJobConfig(
            mode=args["mode"],
            source=args["source"],
            target=args["target"],
            image_repo_dir=args.get("image_repo_dir", "/home/partimag"),
            compression=args.get("compression", "zstd"),
            use_ocs_sr=bool(args.get("use_ocs_sr", True)),
            rescue_mode=bool(args.get("rescue_mode", False)),
            notes=args.get("notes", ""),
        )
        plan = self.engine.clonezilla.plan_job(cfg)
        return self._plan_response(plan)

    def _handle_plan_repair_boot(self, args: dict[str, Any]) -> dict[str, Any]:
        plan = self.engine.rescue.plan_repair_bootloader(
            root_partition=args["root_partition"],
            target_disk=args["target_disk"],
            mode=args.get("mode", "auto"),
            efi_partition=args.get("efi_partition"),
            boot_partition=args.get("boot_partition"),
        )
        return self._plan_response(plan)

    def _handle_plan_partitions(self, args: dict[str, Any]) -> dict[str, Any]:
        plan = self.engine.rescue.plan_manage_partitions(
            device=args["device"],
            operation=args["operation"],
            args=args.get("args"),
        )
        return self._plan_response(plan)

    def _handle_plan_recover(self, args: dict[str, Any]) -> dict[str, Any]:
        plan = self.engine.rescue.plan_recover_data(
            tool=args["tool"],
            source=args["source"],
            destination=args["destination"],
            mapfile=args.get("mapfile"),
            retry_passes=int(args.get("retry_passes", 3)),
        )
        return self._plan_response(plan)

    def _handle_plan_mount(self, args: dict[str, Any]) -> dict[str, Any]:
        spec = MountSpec(
            protocol=args["protocol"],
            source=args["source"],
            mountpoint=args["mountpoint"],
            read_only=bool(args.get("read_only", False)),
            username=args.get("username"),
            domain=args.get("domain"),
        )
        plan = self.engine.mounts.plan_mount(spec)
        return self._plan_response(plan)
