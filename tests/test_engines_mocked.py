"""Mocked end-to-end tests for RsyncEngine, ClonezillaEngine, MountManager, and RescueToolkit."""

from __future__ import annotations

import json
from pathlib import Path

from reszii_core import (
    ClonezillaJobConfig,
    CommandExecutor,
    CommandResult,
    MountSpec,
    ResZiiEngine,
    RsyncJobConfig,
)


class FakeExecutor(CommandExecutor):
    """Deterministic fake executor recording commands and returning realistic Linux outputs."""

    def __init__(self) -> None:
        self.recorded: list[list[str]] = []

    def which(self, binary: str) -> str | None:
        return f"/usr/sbin/{binary}"

    def run(self, cmd, **kwargs) -> CommandResult:
        cmd_list = [str(c) for c in cmd]
        self.recorded.append(cmd_list)
        prog = cmd_list[0]

        if prog == "lsblk" and "--help" in cmd_list:
            return CommandResult(cmd_list, 0, "--merge", "", 0.01)
        if prog == "lsblk":
            payload = {
                "blockdevices": [
                    {
                        "kname": "sda",
                        "name": "/dev/sda",
                        "size": 1 * 1024**3,
                        "type": "disk",
                        "model": "TestSSD",
                        "serial": "SN-001",
                        "pttype": "gpt",
                        "children": [
                            {
                                "kname": "sda1",
                                "name": "/dev/sda1",
                                "size": 128 * 1024**2,
                                "type": "part",
                                "fstype": "vfat",
                            },
                            {
                                "kname": "sda2",
                                "name": "/dev/sda2",
                                "size": 896 * 1024**2,
                                "type": "part",
                                "fstype": "ext4",
                            },
                        ],
                    },
                    {
                        "kname": "sdb",
                        "name": "/dev/sdb",
                        "size": 2 * 1024**3,
                        "type": "disk",
                        "model": "BackupHDD",
                        "serial": "SN-002",
                        "pttype": "gpt",
                        "children": [],
                    },
                ]
            }
            return CommandResult(cmd_list, 0, json.dumps(payload), "", 0.01)
        if prog == "rsync" and "--dry-run" in cmd_list:
            stats = (
                "Number of files: 120\n"
                "Number of regular files transferred: 15\n"
                "Total file size: 50,000,000 bytes\n"
                "Total transferred file size: 10,000,000 bytes\n"
            )
            return CommandResult(cmd_list, 0, stats, "", 0.01)
        return CommandResult(cmd_list, 0, "", "", 0.01)

    def run_streaming(self, cmd, *, on_stdout_line=None, on_stderr_line=None, **kwargs) -> CommandResult:
        cmd_list = [str(c) for c in cmd]
        self.recorded.append(cmd_list)
        if cmd_list[0] == "rsync" and on_stdout_line:
            on_stdout_line("  5.00M  50%   50.00MB/s    0:00:01 (xfr#8, to-chk=7/15)")
            on_stdout_line(" 10.00M 100%   52.00MB/s    0:00:00 (xfr#15, to-chk=0/15)")
        if cmd_list[0] in {"ocs-sr", "ocs-onthefly"} and on_stderr_line:
            on_stderr_line("Elapsed: 00:00:10, Remaining: 00:00:00, Completed: 100.00%, 6.00GB/min,")
        return CommandResult(cmd_list, 0, "", "", 0.05)

    def run_pipeline(self, commands, *, on_stage_stderr=None, **kwargs):
        cmd_lists = [[str(c) for c in cmd] for cmd in commands]
        for c in cmd_lists:
            self.recorded.append(c)
        if on_stage_stderr:
            on_stage_stderr(len(cmd_lists) - 1, "Elapsed: 00:00:05, Remaining: 00:00:00, Completed: 100.00%, 3.00GB/min,")
        return [CommandResult(c, 0, "", "", 0.02) for c in cmd_lists]


def test_rsync_engine_incremental_snapshot_workflow(tmp_path: Path) -> None:
    fx = FakeExecutor()
    engine = ResZiiEngine(executor=fx)

    src = tmp_path / "home"
    src.mkdir()
    dst = tmp_path / "nas_backups"
    dst.mkdir()
    prev_snap = dst / "2026-12-01_10-00-00"
    prev_snap.mkdir()

    cfg = RsyncJobConfig(
        source=str(src),
        destination=str(dst),
        incremental_snapshot=True,
        resume_partial=True,
        verify_checksum=True,
        snapshot_name="2026-12-02_16-00-00",
    )
    plan = engine.rsync.plan_backup(cfg, run_dry_run=True)
    assert plan.preflight.passed is True
    assert plan.parameters["link_dest"] == str(prev_snap)
    assert "--append-verify" in plan.commands_preview[0]
    assert "--checksum" in plan.commands_preview[0]
    assert "-aAXHv" in plan.commands_preview[0]

    events = []
    token = engine.safety_gate.approve(plan.plan_id, approved_by="test")
    result = engine.rsync.execute_plan(plan.plan_id, token, on_progress=events.append)
    assert result.success is True
    assert (dst / "2026-12-02_16-00-00").is_dir()
    assert not (dst / "2026-12-02_16-00-00.inprogress").exists()
    assert any(ev.percent == 100.0 for ev in events)


def test_clonezilla_engine_ocs_sr_and_verify(tmp_path: Path) -> None:
    fx = FakeExecutor()
    engine = ResZiiEngine(executor=fx)

    # Disk-to-image savedisk
    cfg = ClonezillaJobConfig(
        mode="savedisk",
        source="/dev/sda",
        target="disk-img-1",
        image_repo_dir=str(tmp_path),
        compression="zstd",
        use_ocs_sr=True,
    )
    plan = engine.clonezilla.plan_job(cfg)
    assert plan.preflight.passed is True
    assert "ocs-sr" in plan.commands_preview[0]
    assert "-or" in plan.commands_preview[0]
    assert "-batch" in plan.commands_preview[0]
    assert "-z9p" in plan.commands_preview[0]
    assert "-scs" not in plan.commands_preview[0]  # verify_after_save=True by default
    assert "savedisk" in plan.commands_preview[0]

    tok = engine.safety_gate.approve(plan.plan_id, approved_by="test")
    res = engine.clonezilla.execute_plan(plan.plan_id, tok)
    assert res.success is True

    # Restore Pre-Flight must reject missing image and never pass -scr
    cfg_missing_restore = ClonezillaJobConfig(
        mode="restoredisk",
        source="does-not-exist",
        target="/dev/sdb",
        image_repo_dir=str(tmp_path),
    )
    plan_missing = engine.clonezilla.plan_job(cfg_missing_restore)
    assert plan_missing.preflight.passed is False
    assert any(i.code == "RESTORE_IMAGE_NOT_FOUND" for i in plan_missing.preflight.errors)
    assert "-scr" not in plan_missing.commands_preview[0]
    assert "-batch" in plan_missing.commands_preview[0]

    # Restore Pre-Flight must reject incomplete image with missing partition stream
    incomplete_img = tmp_path / "broken-img"
    incomplete_img.mkdir()
    (incomplete_img / "disk").write_text("sda\n", encoding="utf-8")
    (incomplete_img / "parts").write_text("sda1 sda2\n", encoding="utf-8")
    (incomplete_img / "sda1.vfat-ptcl-img.zst.aa").write_bytes(b"OK")
    cfg_inc_restore = ClonezillaJobConfig(
        mode="restoredisk",
        source="broken-img",
        target="/dev/sdb",
        image_repo_dir=str(tmp_path),
    )
    plan_inc = engine.clonezilla.plan_job(cfg_inc_restore)
    assert plan_inc.preflight.passed is False
    assert any(i.code == "RESTORE_IMAGE_INCOMPLETE" for i in plan_inc.preflight.errors)

    # Direct partclone savedisk maps `vfat` -> `partclone.fat` (never broken `partclone.vfat`)
    cfg_ptcl = ClonezillaJobConfig(
        mode="savedisk",
        source="/dev/sda",
        target="disk-ptcl-1",
        image_repo_dir=str(tmp_path),
        compression="zstd",
        use_ocs_sr=False,
    )
    plan_p = engine.clonezilla.plan_job(cfg_ptcl)
    tok_p = engine.safety_gate.approve(plan_p.plan_id, approved_by="test")
    res_p = engine.clonezilla.execute_plan(plan_p.plan_id, tok_p)
    assert res_p.success is True
    assert any("partclone.fat " in c for c in res_p.commands_executed)
    assert not any("partclone.vfat" in c for c in res_p.commands_executed)

    # Verify a Clonezilla image directory
    img_dir = tmp_path / "existing-img"
    img_dir.mkdir()
    (img_dir / "disk").write_text("sda\n", encoding="utf-8")
    (img_dir / "parts").write_text("sda2\n", encoding="utf-8")
    (img_dir / "sda2.ext4-ptcl-img.zst.aa").write_bytes(b"FAKEZST")

    ver_res = engine.clonezilla.verify_image(str(img_dir))
    assert ver_res.success is True
    assert any("partclone.chkimg" in cmd for cmd in ver_res.commands_executed)

    # ImageExplorer must pass `--restore_raw_file` to partclone.restore
    sess = engine.image_explorer.mount_partition(str(img_dir), "sda2", work_dir=str(tmp_path / "work"))
    assert any("--restore_raw_file" in c for c in fx.recorded if c and c[0] == "partclone.restore")
    engine.image_explorer.unmount_partition(sess.session_id)


def test_rsync_auto_fallback_on_non_posix_destination(tmp_path: Path) -> None:
    class FatDestExecutor(FakeExecutor):
        def run(self, cmd, **kwargs):
            cmd_list = [str(c) for c in cmd]
            if cmd_list[:3] == ["findmnt", "-no", "FSTYPE"]:
                self.recorded.append(cmd_list)
                return CommandResult(cmd_list, 0, "exfat\n", "", 0.01)
            return super().run(cmd, **kwargs)

    fx = FatDestExecutor()
    engine = ResZiiEngine(executor=fx)
    src = tmp_path / "src"
    src.mkdir()
    dst = tmp_path / "exfat_usb"
    dst.mkdir()
    prev_snap = dst / "2026-12-01_10-00-00"
    prev_snap.mkdir()

    cfg = RsyncJobConfig(source=str(src), destination=str(dst), incremental_snapshot=True)
    plan = engine.rsync.plan_backup(cfg, run_dry_run=True)
    assert plan.parameters["preserve_acls_xattrs"] is False
    assert plan.parameters["fat_safe_mode"] is True
    assert plan.parameters["link_dest"] is None  # exFAT does not support hardlinks
    assert "--modify-window=2" in plan.commands_preview[0]
    assert "--no-perms" in plan.commands_preview[0]
    assert "--no-links" in plan.commands_preview[0]
    assert "-aAXHv" not in plan.commands_preview[0]
    assert any(w.code == "NON_POSIX_DEST_FS" and "Hardlinks" in w.message for w in plan.preflight.warnings)
    # Dry-run targeted .inprogress subdir rather than snapshot root
    dry_cmd = plan.preflight.dry_run_summary["dry_run_command"]
    assert ".inprogress" in dry_cmd

    # NTFS / SMB destination uses NTFS_SMB_SAFE_FLAGS (--modify-window=1 --no-perms)
    class NtfsDestExecutor(FakeExecutor):
        def run(self, cmd, **kwargs):
            cmd_list = [str(c) for c in cmd]
            if cmd_list[:3] == ["findmnt", "-no", "FSTYPE"]:
                self.recorded.append(cmd_list)
                return CommandResult(cmd_list, 0, "ntfs3\n", "", 0.01)
            return super().run(cmd, **kwargs)

    engine_ntfs = ResZiiEngine(executor=NtfsDestExecutor())
    plan_ntfs = engine_ntfs.rsync.plan_backup(cfg, run_dry_run=True)
    assert plan_ntfs.parameters["ntfs_smb_safe_mode"] is True
    assert "--modify-window=1" in plan_ntfs.commands_preview[0]
    assert "--no-perms" in plan_ntfs.commands_preview[0]
    assert any(w.code == "NON_POSIX_DEST_FS" for w in plan_ntfs.preflight.warnings)


def test_mount_manager_smb_hides_password_and_cleans_cred_file(tmp_path: Path) -> None:
    fx = FakeExecutor()
    engine = ResZiiEngine(executor=fx)

    engine.mounts.allowed_mount_roots = (tmp_path.as_posix(),)
    mp = tmp_path / "nas"
    spec = MountSpec(
        protocol="smb",
        source="//192.168.1.10/backups",
        mountpoint=mp.as_posix(),
        username="admin",
        password="super-secret-password",
    )
    plan = engine.mounts.plan_mount(spec)
    assert "super-secret-password" not in plan.commands_preview[0]
    assert "password" not in plan.parameters

    tok = engine.safety_gate.approve(plan.plan_id, approved_by="test")
    res = engine.mounts.execute_mount_plan(plan.plan_id, tok, secret_password="super-secret-password")
    assert res.success is True
    # Confirm temporary credentials file was deleted after mount
    smb_cmd = next(c for c in fx.recorded if c[0] == "mount" and "cifs" in c)
    cred_arg = next(part for part in smb_cmd[-1].split(",") if part.startswith("credentials="))
    cred_path = Path(cred_arg.split("=", 1)[1])
    assert not cred_path.exists()


def test_rescue_toolkit_boot_repair_and_ddrescue(tmp_path: Path) -> None:
    fx = FakeExecutor()
    engine = ResZiiEngine(executor=fx)

    plan = engine.rescue.plan_repair_bootloader(
        root_partition="/dev/sda2",
        target_disk="/dev/sda",
        mode="uefi",
        efi_partition="/dev/sda1",
    )
    assert plan.preflight.passed is True
    tok = engine.safety_gate.approve(plan.plan_id, approved_by="test")
    res = engine.rescue.execute_repair_bootloader(plan.plan_id, tok)
    assert res.success is True
    assert any("grub-install" in c for c in res.commands_executed)

    # ddrescue with mapfile
    rec_plan = engine.rescue.plan_recover_data(
        tool="ddrescue",
        source="/dev/sda",
        destination=str(tmp_path / "rescued.img"),
    )
    assert rec_plan.preflight.passed is True
    tok2 = engine.safety_gate.approve(rec_plan.plan_id, approved_by="test")
    rec_res = engine.rescue.execute_recover_data(rec_plan.plan_id, tok2)
    assert rec_res.success is True
    assert len(rec_res.commands_executed) == 2

    # Windows SAM password reset creates automatic .reszii.bak backup and blocks read-only mounts
    win_mp = tmp_path / "win"
    sam_file = win_mp / "Windows" / "System32" / "config" / "SAM"
    sam_file.parent.mkdir(parents=True)
    sam_file.write_bytes(b"REGF_MOCK_SAM")

    pw_plan = engine.rescue.plan_password_reset(os_type="windows", mountpoint=str(win_mp), username="Admin")
    assert pw_plan.preflight.passed is True
    pw_tok = engine.safety_gate.approve(pw_plan.plan_id, approved_by="test")
    pw_res = engine.rescue.execute_password_reset(pw_plan.plan_id, pw_tok)
    assert pw_res.success is True
    assert (sam_file.parent / "SAM.reszii.bak").read_bytes() == b"REGF_MOCK_SAM"

    # Read-only Windows mount (Fast Startup / Hibernation) must abort safely
    class RoWinExecutor(FakeExecutor):
        def run(self, cmd, **kwargs):
            cmd_list = [str(c) for c in cmd]
            if cmd_list[:3] == ["findmnt", "-no", "SOURCE,TARGET,OPTIONS"]:
                return CommandResult(cmd_list, 0, "/dev/sda2 /mnt/win ro,relatime\n", "", 0.01)
            return super().run(cmd, **kwargs)

    eng_ro = ResZiiEngine(executor=RoWinExecutor())
    ro_plan = eng_ro.rescue.plan_password_reset(os_type="windows", mountpoint=str(win_mp), username="Admin")
    ro_tok = eng_ro.safety_gate.approve(ro_plan.plan_id, approved_by="test")
    ro_res = eng_ro.rescue.execute_password_reset(ro_plan.plan_id, ro_tok)
    assert ro_res.success is False
    assert "ro" in ro_res.summary.lower() or "schnellstart" in ro_res.error_message.lower()


def test_bootloader_repair_mounts_separate_boot(tmp_path, monkeypatch) -> None:
    chroot = tmp_path / "chroot"
    (chroot / "etc").mkdir(parents=True)
    (chroot / "etc" / "fstab").write_text(
        "# <fs> <mp> <type>\nUUID=aaaa-1111 / ext4 defaults 0 1\nUUID=bbbb-2222 /boot ext4 defaults 0 2\n", encoding="utf-8"
    )
    monkeypatch.setattr("reszii_core.rescue_tools.tempfile.mkdtemp", lambda **_: str(chroot))

    class Fx(FakeExecutor):
        def run(self, cmd, **kwargs):
            cmd_list = [str(c) for c in cmd]
            if cmd_list[0] == "findfs":
                self.recorded.append(cmd_list)
                return CommandResult(cmd_list, 0, self.findfs_answer, "", 0.01)
            return super().run(cmd, **kwargs)

    fx = Fx()
    fx.findfs_answer = "/dev/sda1\n"
    engine = ResZiiEngine(executor=fx)
    plan = engine.rescue.plan_repair_bootloader(root_partition="/dev/sda2", target_disk="/dev/sda", mode="bios")
    res = engine.rescue.execute_repair_bootloader(plan.plan_id, engine.safety_gate.approve(plan.plan_id))
    assert res.success, res.error_message
    mounts = [c for c in fx.recorded if c[0] == "mount"]
    boot_idx = next(i for i, c in enumerate(mounts) if c[1] == "/dev/sda1")
    assert mounts[boot_idx][-1].replace("\\", "/").endswith("/boot")
    grub_idx = next(i for i, c in enumerate(fx.recorded) if "grub-install" in c)
    assert fx.recorded.index(mounts[boot_idx]) < grub_idx

    # An fstab /boot that cannot be resolved must abort instead of installing into the empty directory
    (chroot / "etc" / "fstab").write_text("UUID=$(reboot) /boot ext4 defaults 0 2\n", encoding="utf-8")
    plan = engine.rescue.plan_repair_bootloader(root_partition="/dev/sda2", target_disk="/dev/sda", mode="bios")
    res = engine.rescue.execute_repair_bootloader(plan.plan_id, engine.safety_gate.approve(plan.plan_id))
    assert not res.success and "fstab" in res.error_message and "reboot" not in res.error_message

    # A partition on another disk (or anything outside the topology) is never taken from the fstab
    (chroot / "etc" / "fstab").write_text("UUID=bbbb-2222 /boot ext4 defaults 0 2\n", encoding="utf-8")
    fx.findfs_answer = "/dev/sdz9\n"
    plan = engine.rescue.plan_repair_bootloader(root_partition="/dev/sda2", target_disk="/dev/sda", mode="bios")
    res = engine.rescue.execute_repair_bootloader(plan.plan_id, engine.safety_gate.approve(plan.plan_id))
    assert not res.success
    assert not any(c[0] == "mount" and c[1] == "/dev/sdz9" for c in fx.recorded)
