"""Tests for Pre-Flight checks and cryptographic SafetyGate enforcement."""

from __future__ import annotations

from pathlib import Path

import pytest
from aicilla_core import (
    BlockDevice,
    CommandExecutor,
    CommandResult,
    OperationEngine,
    PartitionInfo,
    PreFlightChecker,
    PreFlightReport,
    SafetyGate,
    SafetyGateError,
    StorageTopology,
)


class _DummyExecutor(CommandExecutor):
    def run(self, cmd, **kwargs) -> CommandResult:
        return CommandResult(command=list(cmd), returncode=1, stdout="", stderr="", duration_seconds=0.01)


def _sample_topology() -> StorageTopology:
    return StorageTopology(
        devices=[
            BlockDevice(
                device="/dev/sda",
                kname="sda",
                model="Samsung 870 EVO",
                serial="S111",
                size_bytes=500 * 1024**3,
                partitions=[
                    PartitionInfo(
                        device="/dev/sda1",
                        kname="sda1",
                        parent_device="/dev/sda",
                        size_bytes=500 * 1024**3,
                        fstype="ext4",
                        mountpoint="/mnt/src",
                        read_only=False,
                    )
                ],
            ),
            BlockDevice(
                device="/dev/sdb",
                kname="sdb",
                model="Crucial MX500",
                serial="C222",
                size_bytes=250 * 1024**3,
                partitions=[
                    PartitionInfo(
                        device="/dev/sdb1",
                        kname="sdb1",
                        parent_device="/dev/sdb",
                        size_bytes=250 * 1024**3,
                        fstype="ext4",
                        mountpoint="",
                        read_only=False,
                    )
                ],
            ),
            BlockDevice(
                device="/dev/sdc",
                kname="sdc",
                model="WD Blue 1TB",
                serial="W333",
                size_bytes=1000 * 1024**3,
                partitions=[],
            ),
        ]
    )


def test_preflight_rsync_recursion_and_insufficient_space(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    nested_dst = src / "backup"
    nested_dst.mkdir()

    pf = PreFlightChecker(_DummyExecutor())
    rep_nested = pf.check_rsync_job(str(src), str(nested_dst), required_bytes=1024)
    assert rep_nested.passed is False
    assert any(i.code == "DEST_INSIDE_SOURCE" for i in rep_nested.errors)

    valid_dst = tmp_path / "dst"
    valid_dst.mkdir()
    rep_huge = pf.check_rsync_job(str(src), str(valid_dst), required_bytes=10**18)
    assert rep_huge.passed is False
    assert any(i.code == "INSUFFICIENT_SPACE" for i in rep_huge.errors)

    rep_ok = pf.check_rsync_job(str(src), str(valid_dst), required_bytes=1024)
    assert rep_ok.passed is True


def test_preflight_block_clone_safety_rules() -> None:
    topo = _sample_topology()
    pf = PreFlightChecker(_DummyExecutor())

    # 1. Source == Target (or parent/child partition collision) must fail
    r_same = pf.check_block_job(mode="clone", source_device="/dev/sda", target_device="/dev/sda", topology=topo)
    assert r_same.passed is False
    assert any(i.code == "SOURCE_EQUALS_TARGET" for i in r_same.errors)

    r_parent_child = pf.check_block_job(mode="clone", source_device="/dev/sda", target_device="/dev/sda1", topology=topo)
    assert r_parent_child.passed is False
    assert any(i.code == "SOURCE_EQUALS_TARGET" for i in r_parent_child.errors)

    # 2. Target smaller than source must fail
    r_small = pf.check_block_job(mode="clone", source_device="/dev/sda", target_device="/dev/sdb", topology=topo)
    assert r_small.passed is False
    assert any(i.code == "TARGET_SMALLER_THAN_SOURCE" for i in r_small.errors)

    # 3. Valid larger target passes, but warns that source is mounted RW
    r_ok = pf.check_block_job(mode="clone", source_device="/dev/sda", target_device="/dev/sdc", topology=topo)
    assert r_ok.passed is True
    assert r_ok.read_only_recommended is True
    assert any(i.code == "SOURCE_PARTITIONS_MOUNTED_RW" for i in r_ok.warnings)


def test_preflight_blocks_image_on_source_disk_and_live_boot_usb(tmp_path: Path, monkeypatch) -> None:
    topo = _sample_topology()

    class _MountExecutor(CommandExecutor):
        def run(self, cmd, **kwargs) -> CommandResult:
            cmd_list = [str(c) for c in cmd]
            if cmd_list[:3] == ["findmnt", "-no", "SOURCE,TARGET,OPTIONS"]:
                target = cmd_list[-1]
                if target == "/run/live/medium":
                    return CommandResult(cmd_list, 0, "/dev/sdc1 /run/live/medium ro,relatime\n", "", 0.01)
                return CommandResult(cmd_list, 0, "/dev/sda1 /mnt/src rw,relatime\n", "", 0.01)
            return CommandResult(cmd_list, 1, "", "", 0.01)

    pf = PreFlightChecker(_MountExecutor())

    # Saving disk image of /dev/sda onto a directory located on /dev/sda1 must fail!
    nonexistent_sub = tmp_path / "new_image_folder"
    r_self_img = pf.check_block_job(
        mode="savedisk",
        source_device="/dev/sda",
        image_dir=str(nonexistent_sub),
        estimated_required_bytes=1024,
        topology=topo,
    )
    assert r_self_img.passed is False
    assert any(i.code == "IMAGE_TARGET_ON_SOURCE_DISK" for i in r_self_img.errors)

    # Restoring/cloning onto the active Live-OS USB stick (/dev/sdc) must be blocked!
    monkeypatch.setattr("aicilla_core.preflight.os.path.isdir", lambda p: p == "/run/live/medium")
    r_live = pf.check_block_job(mode="clone", source_device="/dev/sda", target_device="/dev/sdc", topology=topo)
    assert r_live.passed is False
    assert any(i.code == "TARGET_IS_LIVE_BOOT_MEDIUM" for i in r_live.errors)


def test_safety_gate_single_use_and_forgery_protection() -> None:
    gate = SafetyGate()
    plan = gate.create_plan(
        action_type="run_rsync_backup",
        engine=OperationEngine.RSYNC,
        title="Test Backup",
        description="Sync /a to /b",
        commands_preview=["rsync -aAXHv /a /b"],
        parameters={"source": "/a", "destination": "/b"},
        preflight=PreFlightReport(passed=True),
    )

    # Unapproved execution must fail
    with pytest.raises(SafetyGateError):
        gate.require_approved(plan.plan_id, None)

    with pytest.raises(SafetyGateError):
        gate.require_approved(plan.plan_id, "forged-token")

    token = gate.approve(plan.plan_id, approved_by="pytest")
    verified = gate.require_approved(plan.plan_id, token)
    assert verified.plan_id == plan.plan_id

    # Reusing single-use token must fail
    with pytest.raises(SafetyGateError):
        gate.require_approved(plan.plan_id, token)


def test_safety_gate_cli_prompt_double_confirm() -> None:
    gate = SafetyGate()
    plan = gate.create_plan(
        action_type="secure_wipe",
        engine=OperationEngine.RESCUE,
        title="Wipe /dev/sdb",
        description="Erase",
        commands_preview=["nwipe /dev/sdb"],
        parameters={"device": "/dev/sdb"},
        preflight=PreFlightReport(passed=True),
        destructive=True,
        requires_double_confirm=True,
    )

    answers = iter(["j", "WRONG"])
    assert gate.prompt_cli_confirmation(plan, input_fn=lambda _: next(answers), print_fn=lambda _: None) is None

    # Create fresh plan and pass both confirmations
    plan2 = gate.create_plan(
        action_type="secure_wipe",
        engine=OperationEngine.RESCUE,
        title="Wipe /dev/sdb",
        description="Erase",
        commands_preview=["nwipe /dev/sdb"],
        parameters={"device": "/dev/sdb"},
        preflight=PreFlightReport(passed=True),
        destructive=True,
        requires_double_confirm=True,
    )
    answers2 = iter(["J", "LOESCHEN"])
    tok = gate.prompt_cli_confirmation(plan2, input_fn=lambda _: next(answers2), print_fn=lambda _: None)
    assert tok is not None
