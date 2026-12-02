"""Regression tests for the hardening audit: executor, Safety Gate, Pre-Flight, Clonezilla, mounts, rescue tools."""

from __future__ import annotations

import json
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from reszii_auth import normalize_base_url
from reszii_core import (
    BlockDevice,
    ClonezillaJobConfig,
    CommandExecutor,
    CommandResult,
    MountSpec,
    OperationEngine,
    PartitionInfo,
    PreFlightReport,
    ResZiiEngine,
    RsyncJobConfig,
    StorageTopology,
)
from reszii_core.command_library import search_commands
from reszii_core.models import utc_now
from reszii_core.preflight import PreFlightChecker
from reszii_core.rsync_engine import parse_rsync_progress2
from reszii_core.safety import SafetyGate, SafetyGateError
from reszii_core.storage import parse_lsblk_json


# ----------------------------------------------------------------- executor
def test_executor_timeout_and_cancel_terminate_the_process() -> None:
    ex = CommandExecutor()
    res = ex.run([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5)
    assert res.returncode == 124
    assert res.duration_seconds < 15

    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    res = ex.run_streaming(
        [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(30)"],
        cancel_event=cancel,
    )
    assert res.cancelled is True
    assert "up" in res.stdout
    assert res.duration_seconds < 15


def test_executor_never_inherits_stdin() -> None:
    res = CommandExecutor().run([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"], timeout=20)
    assert res.stdout.strip() == "''"


def test_executor_pipeline_reports_missing_stage() -> None:
    results = CommandExecutor().run_pipeline([[sys.executable, "-c", "print(1)"], ["reszii-no-such-binary"]])
    assert results[0].returncode == 127
    assert results[0].command == ["reszii-no-such-binary"]


# -------------------------------------------------------------- safety gate
def _plan(gate: SafetyGate, **params):
    return gate.create_plan(
        action_type="secure_wipe",
        engine=OperationEngine.RESCUE,
        title="t",
        description="d",
        commands_preview=["x"],
        parameters=params or {"device": "/dev/sdb"},
        preflight=PreFlightReport(passed=True),
    )


def test_safety_gate_rejects_expired_and_mutated_plans() -> None:
    gate = SafetyGate()
    stale = _plan(gate)
    stale.created_at = utc_now() - SafetyGate.PLAN_TTL - timedelta(seconds=1)
    with pytest.raises(SafetyGateError, match="abgelaufen"):
        gate.approve(stale.plan_id)

    late = _plan(gate)
    token = gate.approve(late.plan_id)
    late.created_at = utc_now() - SafetyGate.PLAN_TTL - timedelta(seconds=1)
    with pytest.raises(SafetyGateError, match="abgelaufen"):
        gate.require_approved(late.plan_id, token)

    tampered = _plan(gate)
    token = gate.approve(tampered.plan_id)
    tampered.parameters["device"] = "/dev/sda"  # swapped after the human approved /dev/sdb
    with pytest.raises(SafetyGateError):
        gate.require_approved(tampered.plan_id, token)


def test_safety_gate_device_verifier_blocks_and_burns_the_token() -> None:
    gate = SafetyGate(device_verifier=lambda plan: "sdb ist jetzt ein anderes Gerät")
    plan = _plan(gate)
    token = gate.approve(plan.plan_id)
    with pytest.raises(SafetyGateError, match="anderes Gerät"):
        gate.require_approved(plan.plan_id, token)
    gate.device_verifier = None
    with pytest.raises(SafetyGateError, match="bereits verwendet"):
        gate.require_approved(plan.plan_id, token)


class _SwapExecutor(CommandExecutor):
    """lsblk answers with a different serial after `swap()` - like a re-plugged USB disk taking over /dev/sdb."""

    def __init__(self) -> None:
        self.serial = "AAA"
        self.mounted = ""

    def run(self, cmd, **kwargs) -> CommandResult:
        cmd_list = [str(c) for c in cmd]
        if cmd_list[0] == "lsblk" and "--help" not in cmd_list:
            payload = {
                "blockdevices": [
                    {
                        "kname": "sdb",
                        "name": "/dev/sdb",
                        "size": 1024**3,
                        "type": "disk",
                        "serial": self.serial,
                        "children": [
                            {
                                "kname": "sdb1",
                                "name": "/dev/sdb1",
                                "size": 1024**3,
                                "type": "part",
                                "mountpoint": self.mounted or None,
                            }
                        ],
                    }
                ]
            }
            return CommandResult(cmd_list, 0, json.dumps(payload), "", 0.01)
        return CommandResult(cmd_list, 1, "", "", 0.01)


def test_engine_rechecks_target_identity_and_mounts_before_execution() -> None:
    fx = _SwapExecutor()
    engine = ResZiiEngine(executor=fx)

    plan = engine.rescue.plan_manage_partitions(device="/dev/sdb", operation="mklabel", args=["gpt"])
    token = engine.safety_gate.approve(plan.plan_id)
    fx.serial = "BBB"
    with pytest.raises(SafetyGateError, match="anderes Gerät"):
        engine.rescue.execute_manage_partitions(plan.plan_id, token)

    fx.serial = "AAA"
    plan = engine.rescue.plan_manage_partitions(device="/dev/sdb", operation="mklabel", args=["gpt"])
    token = engine.safety_gate.approve(plan.plan_id)
    fx.mounted = "/mnt/data"
    with pytest.raises(SafetyGateError, match="eingehängt"):
        engine.rescue.execute_manage_partitions(plan.plan_id, token)


# ---------------------------------------------------------------- preflight
def test_preflight_detects_mounted_whole_disk_and_nested_volumes() -> None:
    lsblk = """{"blockdevices": [
      {"name": "/dev/sdb", "kname": "sdb", "type": "disk", "size": 1000, "fstype": "ext4", "mountpoint": "/mnt/raw"},
      {"name": "/dev/sdc", "kname": "sdc", "type": "disk", "size": 1000, "children": [
        {"name": "/dev/sdc1", "kname": "sdc1", "type": "part", "size": 100},
        {"name": "/dev/sdc2", "kname": "sdc2", "type": "part", "size": 900, "fstype": "crypto_LUKS", "children": [
          {"name": "/dev/mapper/crypt", "kname": "dm-0", "type": "crypt", "size": 890, "children": [
            {"name": "/dev/mapper/vg-root", "kname": "dm-1", "type": "lvm", "size": 800, "mountpoint": "/mnt/root"}
          ]}
        ]}
      ]}
    ]}"""
    topo = StorageTopology(devices=parse_lsblk_json(lsblk))
    pf = PreFlightChecker()

    whole = pf.check_block_job(mode="clone", target_device="/dev/sdb", topology=topo)
    assert any(i.code == "TARGET_MOUNTED" for i in whole.errors)

    nested = pf.check_block_job(mode="restoreparts", target_device="/dev/sdc2", topology=topo)
    assert any(i.code == "TARGET_MOUNTED" and "vg-root" in i.message for i in nested.errors)

    free = pf.check_block_job(mode="restoreparts", target_device="/dev/sdc1", topology=topo)
    assert not any(i.code == "TARGET_MOUNTED" for i in free.issues)


def test_preflight_rejects_source_inside_destination(tmp_path: Path) -> None:
    (tmp_path / "backup" / "data").mkdir(parents=True)
    report = PreFlightChecker().check_rsync_job(str(tmp_path / "backup" / "data"), str(tmp_path / "backup"))
    assert any(i.code == "SOURCE_INSIDE_DEST" for i in report.errors)


# -------------------------------------------------------------------- rsync
def test_rsync_command_ends_options_and_parses_kb_speed() -> None:
    engine = ResZiiEngine(executor=_SwapExecutor())
    cmd = engine.rsync.build_command(RsyncJobConfig(source="/mnt/src/", destination="/mnt/dst", excludes=["--delete"]))
    assert cmd[-3] == "--"
    assert "--exclude=--delete" in cmd
    assert "--delete" not in cmd

    evt = parse_rsync_progress2("      32,768   0%  512.00kB/s    0:10:00", "op")
    assert evt is not None
    assert evt.speed_mb_s == pytest.approx(0.5)


# --------------------------------------------------------------- clonezilla
def _disk_topology() -> StorageTopology:
    return StorageTopology(
        devices=[
            BlockDevice(device="/dev/sda", kname="sda", serial="A", size_bytes=10 * 1024**3),
            BlockDevice(
                device="/dev/sdb",
                kname="sdb",
                serial="B",
                size_bytes=20 * 1024**3,
                partitions=[PartitionInfo(device="/dev/sdb1", kname="sdb1", parent_device="/dev/sdb", size_bytes=1024)],
            ),
        ]
    )


def test_clonezilla_commands_use_text_mode_and_real_clone_target(tmp_path: Path) -> None:
    cz = ResZiiEngine(executor=_SwapExecutor()).clonezilla
    clone = cz.build_ocs_command(
        ClonezillaJobConfig(mode="clone", source="/dev/sda", target="/dev/sdb", image_repo_dir=str(tmp_path))
    )
    assert clone[0] == "ocs-onthefly"
    assert clone[clone.index("-f") + 1] == "sda"
    assert clone[clone.index("-d") + 1] == "sdb"
    assert "-t" not in clone  # -t means --no-restore-mbr, not "target"
    assert "-nogui" in clone

    parts = cz.build_ocs_command(
        ClonezillaJobConfig(
            mode="restoreparts", source="img", target="/dev/sdb", image_repo_dir=str(tmp_path), partitions=["sdb1"]
        )
    )
    assert "-k" in parts  # keep the existing partition table
    assert "-nogui" in parts


def test_clonezilla_plan_rejects_path_like_names_and_existing_images(tmp_path: Path, monkeypatch) -> None:
    engine = ResZiiEngine(executor=_SwapExecutor())
    monkeypatch.setattr(engine.storage, "inspect", lambda **_: _disk_topology())
    for bad in ("../escape", "/etc", "a/b", "-rf", ""):
        with pytest.raises(ValueError):
            engine.clonezilla.plan_job(
                ClonezillaJobConfig(mode="savedisk", source="/dev/sda", target=bad, image_repo_dir=str(tmp_path))
            )

    (tmp_path / "old-image").mkdir()
    (tmp_path / "old-image" / "sda1.ext4-ptcl-img.zst.aa").write_bytes(b"x")
    plan = engine.clonezilla.plan_job(
        ClonezillaJobConfig(mode="savedisk", source="/dev/sda", target="old-image", image_repo_dir=str(tmp_path))
    )
    assert any(i.code == "IMAGE_ALREADY_EXISTS" for i in plan.preflight.errors)
    with pytest.raises(SafetyGateError):
        engine.safety_gate.approve(plan.plan_id)


# ------------------------------------------------------- mounts and rescue
def test_mount_plan_rejects_system_mountpoints_and_option_smuggling() -> None:
    mounts = ResZiiEngine(executor=_SwapExecutor()).mounts
    for mountpoint in ("/etc", "/mnt", "/mnt/../usr/lib", "relative/dir", ""):
        with pytest.raises(ValueError):
            mounts.plan_mount(MountSpec(protocol="nfs", source="nas:/export", mountpoint=mountpoint))
    with pytest.raises(ValueError):
        mounts.plan_mount(MountSpec(protocol="local", source="-o", mountpoint="/mnt/x"))
    with pytest.raises(ValueError):
        mounts.plan_mount(
            MountSpec(protocol="smb", source="//nas/share", mountpoint="/mnt/x", extra_options=["credentials=/etc/shadow"])
        )
    with pytest.raises(ValueError):
        mounts.plan_mount(MountSpec(protocol="luks", source="/dev/sdb1", mountpoint="", luks_mapper_name="../x"))

    plan = mounts.plan_mount(MountSpec(protocol="sshfs", source="user@nas:/data", mountpoint="/mnt/nas"))
    assert "BatchMode=yes" in plan.commands_preview[0]
    luks = mounts.plan_mount(MountSpec(protocol="luks", source="/dev/sdb1", mountpoint=""))
    assert "/dev/mapper/reszii_crypt" in luks.description


def test_partition_tool_only_accepts_allowlisted_arguments(monkeypatch) -> None:
    engine = ResZiiEngine(executor=_SwapExecutor())
    rescue = engine.rescue
    bad_calls = [
        ("mkfs", ["ext4; reboot"]),
        ("mkfs", ["../../bin/sh"]),
        ("mkfs", ["ext4", "/dev/sda"]),
        ("mklabel", ["loop"]),
        ("mkpart", ["primary", "--script"]),
        ("mkpart", []),
        ("fsck", ["-n"]),
    ]
    for operation, args in bad_calls:
        with pytest.raises(ValueError):
            rescue.plan_manage_partitions(device="/dev/sdb", operation=operation, args=args)

    plan = rescue.plan_manage_partitions(device="/dev/sdb", operation="mkfs", args=["ext4"])
    assert plan.parameters["cmd"] == ["mkfs.ext4", "/dev/sdb"]
    assert rescue.plan_manage_partitions(device="/dev/sdb", operation="fsck").destructive is True


def test_password_reset_validates_names_before_spending_the_token(tmp_path: Path) -> None:
    engine = ResZiiEngine(executor=_SwapExecutor())
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc" / "passwd").write_text("root:x:0:0::/root:/bin/sh\n", encoding="utf-8")
    for name in ("root:x", "-u", "a\nb", ""):
        with pytest.raises(ValueError):
            engine.rescue.plan_password_reset(os_type="linux", mountpoint=str(tmp_path), username=name)

    plan = engine.rescue.plan_password_reset(os_type="linux", mountpoint=str(tmp_path), username="root")
    token = engine.safety_gate.approve(plan.plan_id)
    with pytest.raises(ValueError):
        engine.rescue.execute_password_reset(plan.plan_id, token, new_linux_password="a\nroot:b")
    # the approval is still usable after the rejected input
    assert engine.safety_gate.require_approved(plan.plan_id, token).plan_id == plan.plan_id


# ---------------------------------------------------------- auth and search
def test_base_url_is_compared_by_parsed_host() -> None:
    assert normalize_base_url("https://api.example.com/") == "https://api.example.com"
    assert normalize_base_url("http://localhost:8080") == "http://localhost:8080"
    assert normalize_base_url("http://127.0.0.1:8080/v1") == "http://127.0.0.1:8080/v1"
    for bad in (
        "http://localhost.evil.example",
        "http://127.0.0.1.evil.example",
        "http://127.0.0.1@evil.example",
        "http://localhost:80@evil.example/",
        "https://user:pw@api.example.com",
        "http://api.example.com",
        "https://",
        "ftp://localhost",
    ):
        with pytest.raises(ValueError):
            normalize_base_url(bad)


def test_command_library_search_matches_all_words() -> None:
    both = search_commands("grub uefi")
    assert both
    assert len(both) <= len(search_commands("grub"))
    assert search_commands("grub zzzznotaword") == []
