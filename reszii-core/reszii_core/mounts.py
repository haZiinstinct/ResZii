"""Mount manager for local partitions (RO/RW), SMB/CIFS, NFS, SSHFS, rclone, and LUKS."""

from __future__ import annotations

import os
import posixpath
import re
import tempfile
import uuid
from dataclasses import dataclass
from typing import Literal

from .executor import CommandExecutor, format_command
from .models import ActionPlan, JobResult, OperationEngine, PreFlightReport, utc_now
from .safety import SafetyGate


@dataclass
class MountSpec:
    protocol: Literal["local", "smb", "nfs", "sshfs", "rclone", "luks"]
    source: str
    mountpoint: str
    read_only: bool = False
    username: str | None = None
    password: str | None = None
    domain: str | None = None
    extra_options: list[str] | None = None
    luks_mapper_name: str | None = None


# Mounting over /etc, /usr, ... would shadow the live system: only dedicated mount roots are allowed.
ALLOWED_MOUNT_ROOTS = ("/mnt", "/media", "/run/reszii")
_MOUNT_OPTION_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.=:+@/-]*")
_MAPPER_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")


def validate_mount_spec(spec: MountSpec, allowed_roots: tuple[str, ...] = ALLOWED_MOUNT_ROOTS) -> None:
    """Reject specs whose fields would be parsed as options or mount over system directories."""
    if not spec.source or spec.source.startswith("-"):
        raise ValueError(f"Ungültige Mount-Quelle: {spec.source!r}")
    if spec.protocol == "luks":
        if spec.luks_mapper_name and not _MAPPER_NAME_RE.fullmatch(spec.luks_mapper_name):
            raise ValueError(f"Ungültiger LUKS-Mapper-Name: {spec.luks_mapper_name!r}")
    else:
        mp = posixpath.normpath(spec.mountpoint or "")
        if not any(mp.startswith(root + "/") for root in allowed_roots):
            raise ValueError(
                f"Mountpoint {spec.mountpoint!r} abgelehnt: erlaubt sind nur Unterverzeichnisse von "
                + ", ".join(allowed_roots)
                + "."
            )
        spec.mountpoint = mp
    for opt in spec.extra_options or []:
        # "credentials=..." / "password=..." inside extra options would bypass the secure credential handling
        if not _MOUNT_OPTION_RE.fullmatch(opt) or opt.split("=", 1)[0] in {"credentials", "password", "pass"}:
            raise ValueError(f"Ungültige Mount-Option: {opt!r}")
    for label, value in (("Benutzername", spec.username), ("Domäne", spec.domain)):
        if value and ("\n" in value or "\r" in value or "," in value):
            raise ValueError(f"{label} enthält unzulässige Zeichen.")


class MountManager:
    """Safely mounts local and network backup targets with SafetyGate support."""

    def __init__(
        self,
        executor: CommandExecutor | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        self.executor = executor or CommandExecutor()
        self.safety_gate = safety_gate or SafetyGate()
        self.allowed_mount_roots = ALLOWED_MOUNT_ROOTS

    def build_command_preview(self, spec: MountSpec) -> list[str]:
        opts = list(spec.extra_options or [])
        if spec.read_only and "ro" not in opts:
            opts.append("ro")

        if spec.protocol == "local":
            cmd = ["mount"]
            if opts:
                cmd.extend(["-o", ",".join(opts)])
            cmd.extend([spec.source, spec.mountpoint])
            return cmd

        if spec.protocol == "smb":
            cifs_opts = list(opts)
            if spec.username:
                cifs_opts.append("credentials=<secure-temp-file>")
            else:
                cifs_opts.append("guest")
            return ["mount", "-t", "cifs", spec.source, spec.mountpoint, "-o", ",".join(cifs_opts)]

        if spec.protocol == "nfs":
            cmd = ["mount", "-t", "nfs"]
            if opts:
                cmd.extend(["-o", ",".join(opts)])
            cmd.extend([spec.source, spec.mountpoint])
            return cmd

        if spec.protocol == "sshfs":
            cmd = ["sshfs", spec.source, spec.mountpoint]
            # Without a password only key auth can work: never wait for an interactive prompt.
            sshfs_opts = [*opts, "password_stdin" if spec.password else "BatchMode=yes"]
            cmd.extend(["-o", ",".join(sshfs_opts)])
            return cmd

        if spec.protocol == "rclone":
            cmd = ["rclone", "mount", spec.source, spec.mountpoint, "--daemon"]
            if spec.read_only:
                cmd.append("--read-only")
            return cmd

        if spec.protocol == "luks":
            mapper = spec.luks_mapper_name or "reszii_crypt"
            cmd = ["cryptsetup", "open", spec.source, mapper]
            if spec.read_only:
                cmd.append("--readonly")
            return cmd

        raise ValueError(f"Unbekanntes Mount-Protokoll: {spec.protocol}")

    def plan_mount(self, spec: MountSpec) -> ActionPlan:
        validate_mount_spec(spec, self.allowed_mount_roots)
        preview = format_command(self.build_command_preview(spec))
        pf = PreFlightReport(passed=True)
        # Never store raw password in serialized ActionPlan parameters
        safe_params = {
            "protocol": spec.protocol,
            "source": spec.source,
            "mountpoint": spec.mountpoint,
            "read_only": spec.read_only,
            "username": spec.username,
            "domain": spec.domain,
            "extra_options": spec.extra_options,
            "luks_mapper_name": spec.luks_mapper_name,
        }
        return self.safety_gate.create_plan(
            action_type="mount_targets",
            engine=OperationEngine.MOUNT,
            title=f"Mount ({spec.protocol.upper()}): {spec.source}",
            description=(
                f"Entsperrt {spec.source} als /dev/mapper/{spec.luks_mapper_name or 'reszii_crypt'} "
                "(wird nicht eingehängt - danach separat als 'local' mounten)."
                if spec.protocol == "luks"
                else f"Bindet {spec.source} nach {spec.mountpoint} ein ({'ro' if spec.read_only else 'rw'})."
            ),
            commands_preview=[preview],
            parameters=safe_params,
            preflight=pf,
            destructive=False,
        )

    def execute_mount_plan(
        self,
        plan_id: str,
        approval_token: str,
        *,
        secret_password: str | None = None,
    ) -> JobResult:
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        p = plan.parameters
        spec = MountSpec(
            protocol=p["protocol"],
            source=p["source"],
            mountpoint=p["mountpoint"],
            read_only=p["read_only"],
            username=p["username"],
            password=secret_password,
            domain=p["domain"],
            extra_options=p["extra_options"],
            luks_mapper_name=p["luks_mapper_name"],
        )
        return self._run_mount(spec)

    def _run_mount(self, spec: MountSpec) -> JobResult:
        validate_mount_spec(spec, self.allowed_mount_roots)
        op_id = f"mnt-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        if spec.protocol != "luks":
            os.makedirs(spec.mountpoint, exist_ok=True)

        cred_file: str | None = None
        try:
            opts = list(spec.extra_options or [])
            if spec.read_only and "ro" not in opts:
                opts.append("ro")

            if spec.protocol == "smb":
                cifs_opts = list(opts)
                if spec.username:
                    fd, cred_file = tempfile.mkstemp(prefix="reszii-smb-", suffix=".cred")
                    os.chmod(cred_file, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(f"username={spec.username}\n")
                        fh.write(f"password={spec.password or ''}\n")
                        if spec.domain:
                            fh.write(f"domain={spec.domain}\n")
                    cifs_opts.append(f"credentials={cred_file}")
                else:
                    cifs_opts.append("guest")
                cmd = ["mount", "-t", "cifs", spec.source, spec.mountpoint, "-o", ",".join(cifs_opts)]
                res = self.executor.run(cmd, timeout=30)
            elif spec.protocol == "luks" or (spec.protocol == "sshfs" and spec.password):
                cmd = self.build_command_preview(spec)
                res = self.executor.run(cmd, stdin_text=(spec.password or "") + "\n", timeout=30)
            else:
                cmd = self.build_command_preview(spec)
                res = self.executor.run(cmd, timeout=30)
        finally:
            if cred_file and os.path.exists(cred_file):
                try:
                    os.remove(cred_file)
                except OSError:
                    pass

        finished = utc_now()
        ok = res.returncode == 0
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.MOUNT,
            success=ok,
            returncode=res.returncode,
            summary=(
                f"Mount fehlgeschlagen (Exit {res.returncode})."
                if not ok
                else f"{spec.source} entsperrt als /dev/mapper/{spec.luks_mapper_name or 'reszii_crypt'}."
                if spec.protocol == "luks"
                else f"{spec.source} erfolgreich unter {spec.mountpoint} eingebunden."
            ),
            started_at=started,
            finished_at=finished,
            duration_seconds=res.duration_seconds,
            output_path=(
                f"/dev/mapper/{spec.luks_mapper_name or 'reszii_crypt'}" if spec.protocol == "luks" else spec.mountpoint
            ),
            commands_executed=[format_command(self.build_command_preview(spec))],
            stderr_tail=res.stderr.strip()[:1000],
            error_message="" if ok else res.stderr.strip()[:1000],
        )

    def unmount(self, mountpoint: str, *, lazy: bool = False) -> JobResult:
        op_id = f"umnt-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        cmd = ["umount", "-l", mountpoint] if lazy else ["umount", mountpoint]
        res = self.executor.run(cmd, timeout=20)
        finished = utc_now()
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.MOUNT,
            success=res.returncode == 0,
            returncode=res.returncode,
            summary=f"{mountpoint} ausgehängt." if res.returncode == 0 else f"Aushängen fehlgeschlagen: {res.stderr.strip()}",
            started_at=started,
            finished_at=finished,
            duration_seconds=res.duration_seconds,
            commands_executed=[res.command_str],
            error_message="" if res.returncode == 0 else res.stderr.strip(),
        )
