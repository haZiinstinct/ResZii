"""System rescue toolkit: GRUB/EFI repair, Windows/Linux password reset, ddrescue, partitions, nwipe."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import uuid
from collections.abc import Callable
from typing import Literal

from .executor import CommandExecutor, format_command
from .models import (
    ActionPlan,
    IssueSeverity,
    JobResult,
    OperationEngine,
    PreFlightIssue,
    PreFlightReport,
    ProgressEvent,
    utc_now,
)
from .preflight import PreFlightChecker
from .safety import SafetyGate

_WINDOWS_USER_RE = re.compile(r"[^\W_-][\w .@$-]{0,63}")
_LINUX_USER_RE = re.compile(r"[a-z_][a-z0-9_.-]{0,31}\$?", re.IGNORECASE)
_PART_ARG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.%_-]*")
_PART_LABELS = frozenset({"gpt", "msdos"})
_FSTAB_TAG_RE = re.compile(r"(UUID|LABEL|PARTUUID|PARTLABEL)=[\w.:+-]{1,80}")
_DEV_PATH_RE = re.compile(r"/dev/[A-Za-z0-9][A-Za-z0-9/_.:+-]{0,119}")
_MKFS_TYPES = frozenset({"ext2", "ext3", "ext4", "vfat", "exfat", "ntfs", "xfs", "btrfs", "f2fs"})


class RescueToolkit:
    """High-reliability system rescue actions gated by Pre-Flight and SafetyGate."""

    def __init__(
        self,
        executor: CommandExecutor | None = None,
        preflight: PreFlightChecker | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        self.executor = executor or CommandExecutor()
        self.preflight = preflight or PreFlightChecker(self.executor)
        self.safety_gate = safety_gate or SafetyGate()

    # ------------------------------------------------------------------
    # 1. Bootloader Repair (GRUB2 UEFI & Legacy BIOS)
    # ------------------------------------------------------------------
    def plan_repair_bootloader(
        self,
        *,
        root_partition: str,
        target_disk: str,
        mode: Literal["auto", "uefi", "bios"] = "auto",
        efi_partition: str | None = None,
        boot_partition: str | None = None,
    ) -> ActionPlan:
        resolved_mode = mode
        if resolved_mode == "auto":
            resolved_mode = "uefi" if (efi_partition or os.path.isdir("/sys/firmware/efi")) else "bios"

        topo = self.preflight.storage.inspect()
        issues: list[PreFlightIssue] = []
        src_fps = []
        dst_fps = []
        root_fp = topo.find_fingerprint(root_partition)
        disk_fp = topo.find_fingerprint(target_disk)
        if root_fp:
            src_fps.append(root_fp)
        else:
            issues.append(PreFlightIssue(severity=IssueSeverity.WARNING, code="ROOT_NOT_IN_LSBLK", message=f"Root-Partition {root_partition} nicht in lsblk gefunden."))
        if disk_fp:
            dst_fps.append(disk_fp)
        if resolved_mode == "bios" and topo.find_device(target_disk) is None:
            issues.append(
                PreFlightIssue(
                    severity=IssueSeverity.ERROR,
                    code="TARGET_NOT_A_DISK",
                    message=(
                        f"BIOS-Modus: {target_disk} ist kein ganzer Datenträger. "
                        "GRUB gehört in den MBR der Platte (z. B. /dev/sda), nicht in eine Partition."
                    ),
                )
            )
        if resolved_mode == "uefi" and not efi_partition:
            issues.append(PreFlightIssue(severity=IssueSeverity.ERROR, code="EFI_PART_MISSING", message="Für UEFI-Reparatur muss eine EFI-Systempartition (ESP) angegeben werden."))

        # GRUB writes into /boot and the ESP: both are targets whose identity is re-verified before execution
        for label, code, part in (("Boot-Partition", "BOOT_PART_UNKNOWN", boot_partition), ("EFI-Partition", "EFI_PART_UNKNOWN", efi_partition)):
            if not part:
                continue
            part_fp = topo.find_fingerprint(part)
            if part_fp:
                dst_fps.append(part_fp)
            else:
                issues.append(PreFlightIssue(severity=IssueSeverity.ERROR, code=code, message=f"{label} {part} nicht in lsblk gefunden."))

        cmds = [
            f"mount {root_partition} /mnt/reszii-bootfix",
            # A separate /boot must be mounted first: otherwise GRUB lands in the empty directory below it
            f"mount {boot_partition} /mnt/reszii-bootfix/boot"
            if boot_partition
            else "mount <separates /boot laut /etc/fstab der Root-Partition, nur vom selben Datenträger> /mnt/reszii-bootfix/boot",
            "mount --bind /dev /mnt/reszii-bootfix/dev && mount --bind /proc /mnt/reszii-bootfix/proc && mount --bind /sys /mnt/reszii-bootfix/sys",
        ]
        if resolved_mode == "uefi" and efi_partition:
            cmds.append(f"mount {efi_partition} /mnt/reszii-bootfix/boot/efi")
            cmds.append("chroot /mnt/reszii-bootfix grub-install --target=x86_64-efi --efi-directory=/boot/efi --recheck")
        else:
            cmds.append(f"chroot /mnt/reszii-bootfix grub-install --target=i386-pc --recheck {target_disk}")
        cmds.append("chroot /mnt/reszii-bootfix update-grub")

        pf = PreFlightReport(
            passed=not any(i.severity == IssueSeverity.ERROR for i in issues),
            source_fingerprints=src_fps,
            target_fingerprints=dst_fps,
            issues=issues,
        )
        return self.safety_gate.create_plan(
            action_type="repair_bootloader",
            engine=OperationEngine.RESCUE,
            title=f"Bootloader-Reparatur ({resolved_mode.upper()})",
            description=f"Installiert GRUB2 neu für Root={root_partition} auf Ziel={target_disk} (Modus: {resolved_mode}).",
            commands_preview=cmds,
            parameters={
                "root_partition": root_partition,
                "target_disk": target_disk,
                "mode": resolved_mode,
                "efi_partition": efi_partition,
                "boot_partition": boot_partition,
            },
            preflight=pf,
            destructive=True,
        )

    def _fstab_boot_device(self, root_dir: str, root_partition: str, target_disk: str) -> str | None:
        """Separate /boot from the target system's own /etc/fstab, or None.

        The fstab is untrusted content of the disk under repair: the entry is only accepted when it
        resolves to a real partition on the same disk as the approved root partition or target disk.
        """
        try:
            with open(os.path.join(root_dir, "etc", "fstab"), encoding="utf-8", errors="replace") as fh:
                rows = [line.split() for line in fh if line.strip() and not line.lstrip().startswith("#")]
        except OSError:
            return None
        spec = next((row[0] for row in rows if len(row) >= 2 and row[1].rstrip("/") == "/boot"), None)
        if spec is None:
            return None
        device = None
        if _DEV_PATH_RE.fullmatch(spec) and ".." not in spec:
            device = spec
        elif _FSTAB_TAG_RE.fullmatch(spec):
            r = self.executor.run(["findfs", spec], timeout=15)
            if r.returncode == 0 and _DEV_PATH_RE.fullmatch(r.stdout.strip()):
                device = r.stdout.strip()
        if device:
            topo = self.preflight.storage.inspect()
            allowed_disks = {target_disk}
            for dev in topo.devices:
                if any(part.device == root_partition for part in dev.partitions):
                    allowed_disks.add(dev.device)
            for dev in topo.devices:
                for part in dev.partitions:
                    if device in (part.device, os.path.realpath(part.device)) and dev.device in allowed_disks:
                        return part.device
        # Installing into the empty /boot directory would leave the system just as unbootable.
        # The raw fstab field is not echoed: it is untrusted text that would reach logs and the AI agent.
        raise RuntimeError(
            "Die fstab des Zielsystems nennt ein separates /boot, das sich keiner Partition auf dem "
            "freigegebenen Datenträger zuordnen lässt. Bitte die Boot-Partition ausdrücklich angeben."
        )

    @staticmethod
    def _chroot_mountpoint(chroot_dir: str, *parts: str) -> str:
        """Mount point inside the mounted target; refuses symlinks that would redirect the mount to the live system."""
        path = chroot_dir
        for part in parts:
            path = os.path.join(path, part)
            if os.path.islink(path):
                raise RuntimeError(f"/{'/'.join(parts)} im Zielsystem ist ein symbolischer Link - Abbruch.")
            os.makedirs(path, exist_ok=True)
        root_real = os.path.realpath(chroot_dir)
        if not os.path.realpath(path).startswith(root_real + os.sep):
            raise RuntimeError(f"/{'/'.join(parts)} verlässt das Zielsystem - Abbruch.")
        return path

    def execute_repair_bootloader(self, plan_id: str, approval_token: str) -> JobResult:
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        p = plan.parameters
        op_id = f"bootfix-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        chroot_dir = tempfile.mkdtemp(prefix="reszii-bootfix-")
        mounted: list[str] = []
        executed: list[str] = []
        stderr_all: list[str] = []

        try:
            steps: list[list[str]] = [["mount", p["root_partition"], chroot_dir]]
            steps.extend(["mount", "--bind", f"/{sub}", os.path.join(chroot_dir, sub)] for sub in ("dev", "proc", "sys", "run"))

            for cmd in steps:
                if cmd[1] == "--bind":
                    # only after the root mount: otherwise the directories land in the temp dir below it
                    os.makedirs(cmd[-1], exist_ok=True)
                r = self.executor.run(cmd, timeout=30)
                executed.append(r.command_str)
                if r.returncode != 0:
                    raise RuntimeError(f"Mount fehlgeschlagen: {r.command_str} -> {r.stderr}")
                mounted.append(cmd[-1])

            boot_dev = p.get("boot_partition") or self._fstab_boot_device(chroot_dir, p["root_partition"], p["target_disk"])
            if boot_dev:
                boot_mp = self._chroot_mountpoint(chroot_dir, "boot")
                r = self.executor.run(["mount", boot_dev, boot_mp], timeout=30)
                executed.append(r.command_str)
                if r.returncode != 0:
                    raise RuntimeError(f"/boot-Mount fehlgeschlagen ({boot_dev}): {r.stderr}")
                mounted.append(boot_mp)

            if p["mode"] == "uefi" and p.get("efi_partition"):
                efi_mp = self._chroot_mountpoint(chroot_dir, "boot", "efi")
                r = self.executor.run(["mount", p["efi_partition"], efi_mp], timeout=30)
                executed.append(r.command_str)
                if r.returncode != 0:
                    raise RuntimeError(f"ESP-Mount fehlgeschlagen: {r.stderr}")
                mounted.append(efi_mp)
                # Bind efivarfs into chroot so grub-install can update UEFI NVRAM cleanly
                if os.path.isdir("/sys/firmware/efi/efivars"):
                    efivars_mp = os.path.join(chroot_dir, "sys", "firmware", "efi", "efivars")
                    os.makedirs(efivars_mp, exist_ok=True)
                    r_ev = self.executor.run(["mount", "--bind", "/sys/firmware/efi/efivars", efivars_mp], timeout=15)
                    executed.append(r_ev.command_str)
                    if r_ev.returncode == 0:
                        mounted.append(efivars_mp)
                grub_cmd = [
                    "chroot",
                    chroot_dir,
                    "grub-install",
                    "--target=x86_64-efi",
                    "--efi-directory=/boot/efi",
                    "--recheck",
                ]
            else:
                grub_cmd = [
                    "chroot",
                    chroot_dir,
                    "grub-install",
                    "--target=i386-pc",
                    "--recheck",
                    p["target_disk"],
                ]

            r_grub = self.executor.run(grub_cmd, timeout=120)
            executed.append(r_grub.command_str)
            stderr_all.append(r_grub.stderr)
            if r_grub.returncode != 0:
                raise RuntimeError(f"grub-install fehlgeschlagen: {r_grub.stderr}")

            # Try update-grub, fallback to grub-mkconfig
            r_upd = self.executor.run(["chroot", chroot_dir, "update-grub"], timeout=120)
            executed.append(r_upd.command_str)
            if r_upd.returncode != 0:
                r_mk = self.executor.run(
                    ["chroot", chroot_dir, "grub-mkconfig", "-o", "/boot/grub/grub.cfg"],
                    timeout=120,
                )
                executed.append(r_mk.command_str)
                stderr_all.append(r_mk.stderr)
                if r_mk.returncode != 0:
                    raise RuntimeError(f"grub-mkconfig fehlgeschlagen: {r_mk.stderr}")

            if hasattr(os, "sync"):
                try:
                    os.sync()
                except OSError:
                    pass
            finished = utc_now()
            return JobResult(
                operation_id=op_id,
                engine=OperationEngine.RESCUE,
                success=True,
                returncode=0,
                summary=f"GRUB2 ({p['mode'].upper()}) erfolgreich repariert auf {p['target_disk']}.",
                started_at=started,
                finished_at=finished,
                duration_seconds=(finished - started).total_seconds(),
                commands_executed=executed,
            )
        except Exception as exc:
            if hasattr(os, "sync"):
                try:
                    os.sync()
                except OSError:
                    pass
            finished = utc_now()
            return JobResult(
                operation_id=op_id,
                engine=OperationEngine.RESCUE,
                success=False,
                returncode=1,
                summary="Bootloader-Reparatur fehlgeschlagen.",
                started_at=started,
                finished_at=finished,
                duration_seconds=(finished - started).total_seconds(),
                commands_executed=executed,
                stderr_tail="\n".join(stderr_all)[-1000:],
                error_message=str(exc),
            )
        finally:
            for mp in reversed(mounted):
                self.executor.run(["umount", "-l", mp], timeout=15)
            try:
                os.rmdir(chroot_dir)
            except OSError:
                pass

    # ------------------------------------------------------------------
    # 2. Windows / Linux Password Reset (chntpw / chpasswd)
    # ------------------------------------------------------------------
    def list_windows_users(self, windows_mountpoint: str) -> list[str]:
        sam = os.path.join(windows_mountpoint, "Windows", "System32", "config", "SAM")
        res = self.executor.run(["chntpw", "-l", sam], timeout=15)
        users: list[str] = []
        for line in res.stdout.splitlines():
            m = re.match(r"^\|\s*[0-9a-fA-F]+\s*\|\s*([^|]+?)\s*\|", line)
            if m and m.group(1).strip().lower() != "username":
                users.append(m.group(1).strip())
        return users

    def plan_password_reset(
        self,
        *,
        os_type: Literal["windows", "linux"],
        mountpoint: str,
        username: str,
    ) -> ActionPlan:
        # The name ends up in argv (chntpw -u) or in a "user:password" line for chpasswd.
        name_re = _WINDOWS_USER_RE if os_type == "windows" else _LINUX_USER_RE
        if not name_re.fullmatch(username):
            raise ValueError(f"Ungültiger Benutzername: {username!r}")
        if os_type == "windows":
            sam = os.path.join(mountpoint, "Windows", "System32", "config", "SAM")
            preview = [f"chntpw -u {username} {sam} (Passwort leeren & Konto entsperren)"]
            issues = []
            if not os.path.isfile(sam):
                issues.append(PreFlightIssue(severity=IssueSeverity.ERROR, code="SAM_NOT_FOUND", message=f"Windows SAM-Datenbank nicht gefunden: {sam}"))
        else:
            preview = [f"chroot {mountpoint} chpasswd (Benutzer: {username})"]
            issues = []
            if not os.path.isfile(os.path.join(mountpoint, "etc", "passwd")):
                issues.append(PreFlightIssue(severity=IssueSeverity.ERROR, code="PASSWD_NOT_FOUND", message=f"/etc/passwd nicht gefunden unter {mountpoint}"))

        pf = PreFlightReport(passed=not any(i.severity == IssueSeverity.ERROR for i in issues), issues=issues)
        return self.safety_gate.create_plan(
            action_type="reset_password",
            engine=OperationEngine.RESCUE,
            title=f"{os_type.capitalize()}-Passwort-Reset ({username})",
            description=f"Setzt das Passwort für Benutzer '{username}' unter {mountpoint} zurück.",
            commands_preview=preview,
            parameters={"os_type": os_type, "mountpoint": mountpoint, "username": username},
            preflight=pf,
            destructive=True,
        )

    def execute_password_reset(
        self,
        plan_id: str,
        approval_token: str,
        *,
        new_linux_password: str | None = None,
    ) -> JobResult:
        # Validate before the single-use token is consumed, so a typo does not burn the approval.
        pending = self.safety_gate.get_plan(plan_id)
        if pending is not None and pending.parameters.get("os_type") == "linux":
            if not new_linux_password:
                raise ValueError("Für Linux-Passwort-Reset muss `new_linux_password` übergeben werden.")
            if "\n" in new_linux_password or "\r" in new_linux_password:
                raise ValueError("Das neue Passwort darf keine Zeilenumbrüche enthalten.")
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        p = plan.parameters
        op_id = f"pwreset-{uuid.uuid4().hex[:8]}"
        started = utc_now()

        if p["os_type"] == "windows":
            sam = os.path.join(p["mountpoint"], "Windows", "System32", "config", "SAM")
            _dev, _mp, m_opts = self.preflight.storage.get_mount_options(sam)
            if "ro" in m_opts:
                finished = utc_now()
                return JobResult(
                    operation_id=op_id,
                    engine=OperationEngine.RESCUE,
                    success=False,
                    returncode=1,
                    summary="Windows-Partition ist nur lesbar (ro) gemountet — Passwort-Reset abgebrochen.",
                    started_at=started,
                    finished_at=finished,
                    duration_seconds=(finished - started).total_seconds(),
                    error_message=(
                        "Windows wurde vermutlich mit Schnellstart/Ruhezustand heruntergefahren. "
                        "Vorher mit `ntfsfix` prüfen oder Windows normal herunterfahren, bevor SAM geändert wird."
                    ),
                )
            # Create automatic safety backup of Windows SAM hive before modifying it
            sam_bak = f"{sam}.reszii.bak"
            if os.path.isfile(sam) and not os.path.exists(sam_bak):
                try:
                    shutil.copy2(sam, sam_bak)
                except OSError as exc:
                    # Never edit the hive without a way back.
                    finished = utc_now()
                    return JobResult(
                        operation_id=op_id,
                        engine=OperationEngine.RESCUE,
                        success=False,
                        returncode=1,
                        summary="SAM-Sicherung fehlgeschlagen - Passwort-Reset abgebrochen.",
                        started_at=started,
                        finished_at=finished,
                        duration_seconds=(finished - started).total_seconds(),
                        error_message=f"Konnte {sam_bak} nicht anlegen: {exc}",
                    )
            # chntpw interactive script: 1 (clear password), 2 (unlock), q (quit), y (write hive)
            res = self.executor.run(
                ["chntpw", "-u", p["username"], sam],
                stdin_text="1\n2\nq\ny\n",
                timeout=30,
            )
            cmd_str = format_command(["chntpw", "-u", p["username"], sam])
        else:
            if not new_linux_password:
                raise ValueError("Für Linux-Passwort-Reset muss `new_linux_password` übergeben werden.")
            res = self.executor.run(
                ["chroot", p["mountpoint"], "chpasswd"],
                stdin_text=f"{p['username']}:{new_linux_password}\n",
                timeout=30,
            )
            cmd_str = format_command(["chroot", p["mountpoint"], "chpasswd"])

        finished = utc_now()
        ok = res.returncode == 0
        if ok and hasattr(os, "sync"):
            try:
                os.sync()
            except OSError:
                pass
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.RESCUE,
            success=ok,
            returncode=res.returncode,
            summary=(
                f"Passwort für '{p['username']}' ({p['os_type']}) erfolgreich zurückgesetzt."
                if ok
                else f"Passwort-Reset fehlgeschlagen (Exit {res.returncode})."
            ),
            started_at=started,
            finished_at=finished,
            duration_seconds=res.duration_seconds,
            commands_executed=[cmd_str],
            error_message="" if ok else res.stderr.strip()[:1000],
        )

    # ------------------------------------------------------------------
    # 3. Data Recovery (ddrescue / testdisk)
    # ------------------------------------------------------------------
    def plan_recover_data(
        self,
        *,
        tool: Literal["ddrescue", "testdisk", "photorec"],
        source: str,
        destination: str,
        mapfile: str | None = None,
        retry_passes: int = 3,
    ) -> ActionPlan:
        topo = self.preflight.storage.inspect()
        pf = self.preflight.check_block_job(
            mode="clone" if destination.startswith("/dev/") else "savedisk",
            source_device=source if source.startswith("/dev/") else None,
            target_device=destination if destination.startswith("/dev/") else None,
            image_dir=os.path.dirname(destination) if not destination.startswith("/dev/") else None,
            topology=topo,
        )

        if tool == "ddrescue":
            mf = mapfile or f"{destination}.mapfile"
            cmd1 = ["ddrescue", "-f", "-n", source, destination, mf]
            cmd2 = ["ddrescue", "-d", "-f", f"-r{retry_passes}", source, destination, mf]
            preview = [format_command(cmd1), format_command(cmd2)]
        elif tool == "photorec":
            mf = None
            preview = [format_command(["photorec", "/d", destination, "/cmd", source, "search"])]
        else:
            mf = None
            preview = [format_command(["testdisk", source])]

        return self.safety_gate.create_plan(
            action_type="recover_data",
            engine=OperationEngine.RESCUE,
            title=f"Datenrettung ({tool})",
            description=f"Rettet Daten von {source} nach {destination} mittels {tool}.",
            commands_preview=preview,
            parameters={
                "tool": tool,
                "source": source,
                "destination": destination,
                "mapfile": mf,
                "retry_passes": retry_passes,
            },
            preflight=pf,
            destructive=destination.startswith("/dev/"),
        )

    def execute_recover_data(
        self,
        plan_id: str,
        approval_token: str,
        *,
        on_progress: Callable[[ProgressEvent], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobResult:
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        p = plan.parameters
        op_id = f"rec-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        executed: list[str] = []

        def _parse_ddrescue(line: str) -> None:
            m = re.search(r"pct rescued:\s*([0-9]+(?:\.[0-9]+)?)%", line)
            if m and on_progress:
                pct = float(m.group(1))
                on_progress(
                    ProgressEvent(
                        operation_id=op_id,
                        engine=OperationEngine.RESCUE,
                        phase="recovering",
                        percent=min(100.0, pct),
                        message=line.strip(),
                        raw_line=line.strip(),
                    )
                )
            elif on_log:
                on_log(line)

        if p["tool"] == "ddrescue":
            mf = p["mapfile"]
            # Pass 1: fast scrape without splitting bad sectors
            r1 = self.executor.run_streaming(
                ["ddrescue", "-f", "-n", p["source"], p["destination"], mf],
                on_stdout_line=_parse_ddrescue,
                on_stderr_line=_parse_ddrescue,
                cancel_event=cancel_event,
            )
            executed.append(r1.command_str)
            if r1.returncode != 0 or r1.cancelled:
                finished = utc_now()
                return JobResult(
                    operation_id=op_id,
                    engine=OperationEngine.RESCUE,
                    success=False,
                    returncode=r1.returncode,
                    summary="ddrescue Pass 1 abgebrochen/fehlgeschlagen.",
                    started_at=started,
                    finished_at=finished,
                    duration_seconds=(finished - started).total_seconds(),
                    commands_executed=executed,
                    error_message=r1.stderr[:1000],
                )
            # Pass 2: direct sector retries
            r2 = self.executor.run_streaming(
                ["ddrescue", "-d", "-f", f"-r{p['retry_passes']}", p["source"], p["destination"], mf],
                on_stdout_line=_parse_ddrescue,
                on_stderr_line=_parse_ddrescue,
                cancel_event=cancel_event,
            )
            executed.append(r2.command_str)
            ok = r2.returncode == 0 and not r2.cancelled
            rc = r2.returncode
            err = r2.stderr
        elif p["tool"] == "photorec":
            os.makedirs(p["destination"], exist_ok=True)
            r = self.executor.run_streaming(
                ["photorec", "/d", p["destination"], "/cmd", p["source"], "search"],
                on_stdout_line=on_log,
                on_stderr_line=on_log,
                cancel_event=cancel_event,
            )
            executed.append(r.command_str)
            ok = r.returncode == 0 and not r.cancelled
            rc = r.returncode
            err = r.stderr
        else:
            r = self.executor.run(["testdisk", "/log", p["source"]], timeout=30)
            executed.append(r.command_str)
            ok = r.returncode == 0
            rc = r.returncode
            err = r.stderr

        finished = utc_now()
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.RESCUE,
            success=ok,
            returncode=rc,
            summary=f"Datenrettung ({p['tool']}) abgeschlossen." if ok else f"Datenrettung fehlgeschlagen (Exit {rc}).",
            started_at=started,
            finished_at=finished,
            duration_seconds=(finished - started).total_seconds(),
            output_path=p["destination"],
            commands_executed=executed,
            error_message="" if ok else err[:1000],
        )

    # ------------------------------------------------------------------
    # 4. Partition Management (parted / fsck / mkfs)
    # ------------------------------------------------------------------
    def plan_manage_partitions(
        self,
        *,
        device: str,
        operation: Literal["mklabel", "mkpart", "fsck", "mkfs"],
        args: list[str] | None = None,
    ) -> ActionPlan:
        extra = [str(a) for a in (args or [])]
        # These tokens become argv of parted/mkfs: allow plain words only (no options, no paths, no second device).
        for token in extra:
            if not _PART_ARG_RE.fullmatch(token):
                raise ValueError(f"Ungültiges Argument für {operation}: {token!r}")
        if operation == "mklabel" and (len(extra) > 1 or (extra and extra[0] not in _PART_LABELS)):
            raise ValueError(f"mklabel erlaubt nur: {', '.join(sorted(_PART_LABELS))}")
        if operation == "mkfs" and extra and extra[0] not in _MKFS_TYPES:
            # The type is part of the program name (mkfs.<type>): never build it from free text.
            raise ValueError(f"mkfs unterstützt nur: {', '.join(sorted(_MKFS_TYPES))}")
        if operation == "mkfs" and len(extra) > 1:
            raise ValueError("mkfs akzeptiert nur den Dateisystemtyp als Argument.")
        if operation == "fsck" and extra:
            raise ValueError("fsck akzeptiert keine zusätzlichen Argumente.")
        if operation == "mkpart" and not extra:
            raise ValueError("mkpart benötigt Argumente, z. B. ['primary', 'ext4', '1MiB', '100%'].")
        topo = self.preflight.storage.inspect()
        pf = self.preflight.check_block_job(
            mode="clone",
            target_device=device,
            topology=topo,
        )
        if operation == "mklabel":
            cmd = ["parted", "--script", device, "mklabel", *(extra or ["gpt"])]
        elif operation == "mkpart":
            cmd = ["parted", "--script", device, "mkpart", *extra]
        elif operation == "fsck":
            cmd = ["fsck", "-f", "-y", device]
        elif operation == "mkfs":
            fstype = extra[0] if extra else "ext4"
            cmd = [f"mkfs.{fstype}", device]
        else:
            raise ValueError(f"Unbekannte Partitions-Operation: {operation}")

        return self.safety_gate.create_plan(
            action_type="manage_partitions",
            engine=OperationEngine.RESCUE,
            title=f"Partitionsverwaltung: {operation} auf {device}",
            description=f"Führt {operation} auf {device} aus.",
            commands_preview=[format_command(cmd)],
            parameters={"device": device, "operation": operation, "cmd": cmd},
            preflight=pf,
            # fsck -y rewrites filesystem structures without asking: that is a write action, too
            destructive=True,
            requires_double_confirm=(operation in {"mklabel", "mkfs"}),
        )

    def execute_manage_partitions(self, plan_id: str, approval_token: str) -> JobResult:
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        cmd = plan.parameters["cmd"]
        op_id = f"part-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        # fsck/mkfs on large or failing disks takes far longer than a few minutes; killing it midway is worse
        res = self.executor.run(cmd, timeout=6 * 3600)
        finished = utc_now()
        # fsck: bit 0 (errors corrected) and bit 1 (reboot suggested) are success, >= 4 means errors remain
        ok = res.returncode == 0 or (plan.parameters["operation"] == "fsck" and 0 < res.returncode < 4)
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.RESCUE,
            success=ok,
            returncode=res.returncode,
            summary=f"Partitionsaktion '{plan.parameters['operation']}' erfolgreich." if ok else f"Fehler (Exit {res.returncode}).",
            started_at=started,
            finished_at=finished,
            duration_seconds=res.duration_seconds,
            commands_executed=[res.command_str],
            stderr_tail=res.stderr[:1000],
            error_message="" if ok else res.stderr[:1000],
        )

    # ------------------------------------------------------------------
    # 5. Secure Wipe (nwipe)
    # ------------------------------------------------------------------
    def plan_secure_wipe(
        self,
        *,
        device: str,
        method: Literal["zero", "dodshort", "prng", "gutmann"] = "dodshort",
        verify: Literal["off", "last", "all"] = "last",
    ) -> ActionPlan:
        topo = self.preflight.storage.inspect()
        pf = self.preflight.check_block_job(mode="clone", target_device=device, topology=topo)
        cmd = ["nwipe", "--autonuke", "--nogui", f"--method={method}", f"--verify={verify}", device]
        return self.safety_gate.create_plan(
            action_type="secure_wipe",
            engine=OperationEngine.RESCUE,
            title=f"Sicheres Löschen (nwipe) – {device}",
            description=f"ACHTUNG: Überschreibt {device} UNWIDERRUFLICH mit Methode '{method}' (Verify: {verify}).",
            commands_preview=[format_command(cmd)],
            parameters={"device": device, "method": method, "verify": verify, "cmd": cmd},
            preflight=pf,
            destructive=True,
            requires_double_confirm=True,
        )

    def execute_secure_wipe(
        self,
        plan_id: str,
        approval_token: str,
        *,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> JobResult:
        plan = self.safety_gate.require_approved(plan_id, approval_token)
        cmd = plan.parameters["cmd"]
        op_id = f"nwipe-{uuid.uuid4().hex[:8]}"
        started = utc_now()
        res = self.executor.run_streaming(
            cmd,
            on_stdout_line=on_log,
            on_stderr_line=on_log,
            cancel_event=cancel_event,
        )
        finished = utc_now()
        ok = res.returncode == 0 and not res.cancelled
        return JobResult(
            operation_id=op_id,
            engine=OperationEngine.RESCUE,
            success=ok,
            returncode=res.returncode,
            summary=f"Sicheres Löschen von {plan.parameters['device']} abgeschlossen." if ok else f"nwipe abgebrochen/fehlgeschlagen (Exit {res.returncode}).",
            started_at=started,
            finished_at=finished,
            duration_seconds=res.duration_seconds,
            commands_executed=[res.command_str],
            stderr_tail=res.stderr[-1000:],
            error_message="" if ok else res.stderr[-1000:],
        )
