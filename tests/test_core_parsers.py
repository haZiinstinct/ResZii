"""Unit tests for all deterministic parsers in aicilla-core."""

from __future__ import annotations

import json
from pathlib import Path

from aicilla_core import (
    parse_blkid_output,
    parse_clonezilla_image_dir,
    parse_dmesg_storage_errors,
    parse_efibootmgr_output,
    parse_fstab,
    parse_lsblk_json,
    parse_os_prober,
    parse_partclone_progress_line,
    parse_proc_mdstat,
    parse_rsync_progress2,
    parse_rsync_stats,
    parse_smartctl_json,
)


def test_parse_lsblk_and_blkid() -> None:
    lsblk_data = {
        "blockdevices": [
            {
                "kname": "nvme0n1",
                "name": "/dev/nvme0n1",
                "size": 512110190592,
                "type": "disk",
                "fstype": None,
                "mountpoint": None,
                "model": "Samsung SSD 980 PRO 500GB",
                "serial": "S5GXNX0R123456",
                "tran": "nvme",
                "rm": False,
                "ro": False,
                "pttype": "gpt",
                "children": [
                    {
                        "kname": "nvme0n1p1",
                        "name": "/dev/nvme0n1p1",
                        "size": 536870912,
                        "type": "part",
                        "fstype": "vfat",
                        "mountpoint": "/boot/efi",
                        "uuid": "ABCD-1234",
                        "partuuid": "p-1111",
                        "label": "EFI",
                        "ro": False,
                    },
                    {
                        "kname": "nvme0n1p2",
                        "name": "/dev/nvme0n1p2",
                        "size": 500000000000,
                        "type": "part",
                        "fstype": "ext4",
                        "mountpoint": "/",
                        "uuid": "1111-2222-3333",
                        "label": "linux-root",
                        "ro": False,
                    },
                ],
            },
            {
                "kname": "loop0",
                "name": "/dev/loop0",
                "size": 1000000,
                "type": "loop",
            },
        ]
    }
    blkid_raw = '/dev/nvme0n1p2: LABEL="linux-root" UUID="1111-2222-3333" TYPE="ext4" PARTUUID="p-2222"\n'
    blkid_map = parse_blkid_output(blkid_raw)
    assert blkid_map["/dev/nvme0n1p2"]["PARTUUID"] == "p-2222"

    devs = parse_lsblk_json(json.dumps(lsblk_data), blkid_map=blkid_map, include_loop=False)
    assert len(devs) == 1
    assert devs[0].device == "/dev/nvme0n1"
    assert devs[0].serial == "S5GXNX0R123456"
    assert devs[0].partition_table == "gpt"
    assert len(devs[0].partitions) == 2
    assert devs[0].partitions[1].partuuid == "p-2222"


def test_parse_proc_mdstat() -> None:
    sample = """Personalities : [raid1]
md0 : active raid1 sda1[0] sdb1[1]
      976630464 blocks super 1.2 [2/2] [UU]
"""
    arrays = parse_proc_mdstat(sample)
    assert len(arrays) == 1
    assert arrays[0]["device"] == "/dev/md0"
    assert arrays[0]["level"] == "raid1"
    assert arrays[0]["members"] == ["sda1", "sdb1"]


def test_parse_smartctl_json_nvme_and_warnings() -> None:
    payload = {
        "device": {"protocol": "NVMe"},
        "model_name": "WD Black SN850X",
        "serial_number": "WD12345",
        "smart_status": {"passed": False},
        "temperature": {"current": 64},
        "power_on_time": {"hours": 4200},
        "nvme_smart_health_information_log": {
            "critical_warning": 1,
            "percentage_used": 91,
            "media_errors": 3,
            "available_spare": 15,
        },
    }
    rep = parse_smartctl_json("/dev/nvme0n1", json.dumps(payload))
    assert rep.health_passed is False
    assert rep.health_status == "FAILED"
    assert rep.temperature_c == 64
    assert rep.nvme_media_errors == 3
    assert rep.nvme_percentage_used == 91
    assert len(rep.warnings) >= 4


def test_parse_dmesg_storage_errors() -> None:
    sample = """[ 10.1] usb 1-1: new high-speed USB device
[ 42.5] blk_update_request: I/O error, dev sda, sector 991234
[ 42.6] EXT4-fs error (device sda2): ext4_find_entry: reading directory
"""
    errs = parse_dmesg_storage_errors(sample, device_basename="sda")
    assert len(errs) == 2


def test_parse_boot_helpers() -> None:
    efi_txt = """BootCurrent: 0002
BootOrder: 0002,0001
Boot0001* Windows Boot Manager\tHD(1,GPT,abc)/File(\\EFI\\Microsoft\\Boot\\bootmgfw.efi)
Boot0002* debian\tHD(1,GPT,abc)/File(\\EFI\\debian\\shimx64.efi)
"""
    cur, order, entries = parse_efibootmgr_output(efi_txt)
    assert cur == "0002"
    assert order == ["0002", "0001"]
    assert len(entries) == 2
    assert entries[0].label == "Windows Boot Manager"

    fstab = parse_fstab("# comment\nUUID=1111 / ext4 defaults 0 1\n")
    assert fstab[0]["mountpoint"] == "/"

    os_list = parse_os_prober("/dev/sda2:Windows 11:Windows:efi\n")
    assert os_list[0]["name"] == "Windows 11"


def test_parse_rsync_progress2_and_stats() -> None:
    line = "  1.25G  62%   84.50MB/s    0:00:45 (xfr#18, to-chk=12/500)"
    ev = parse_rsync_progress2(line, "op-1")
    assert ev is not None
    assert ev.percent == 62.0
    assert ev.speed_mb_s == 84.5
    assert ev.eta_seconds == 45
    assert ev.bytes_transferred == 1_250_000_000

    stats_txt = """Number of files: 1,240 (reg: 1,100, dir: 140)
Number of created files: 35 (reg: 30, dir: 5)
Number of deleted files: 2
Number of regular files transferred: 42
Total file size: 4,294,967,296 bytes
Total transferred file size: 524,288,000 bytes
Literal data: 524,288,000 bytes
Matched data: 0 bytes
"""
    stats = parse_rsync_stats(stats_txt)
    assert stats.total_files == 1240
    assert stats.transferred_files == 42
    assert stats.total_transferred_bytes == 524_288_000


def test_parse_partclone_progress_line() -> None:
    line1 = "Elapsed: 00:01:30, Remaining: 00:00:30, Completed:  75.00%,   3.60GB/min,"
    ev1 = parse_partclone_progress_line(line1, "op-2", current_partition="/dev/sda2")
    assert ev1 is not None
    assert ev1.percent == 75.0
    assert ev1.elapsed_seconds == 90
    assert ev1.eta_seconds == 30
    assert ev1.speed_mb_s == 61.44

    line2 = "current block:     121264, total block:     240127, Complete: 50.50%"
    ev2 = parse_partclone_progress_line(line2, "op-2", current_partition="/dev/sda2")
    assert ev2 is not None
    assert ev2.percent == 50.5


def test_parse_clonezilla_image_dir(tmp_path: Path) -> None:
    img = tmp_path / "2026-12-02-ubuntu-img"
    img.mkdir()
    (img / "disk").write_text("nvme0n1\n", encoding="utf-8")
    (img / "parts").write_text("nvme0n1p1 nvme0n1p2\n", encoding="utf-8")
    (img / "nvme0n1-pt.parted").write_text(
        "Disk /dev/nvme0n1: 2097152s\nSector size (logical/physical): 512B/512B\nPartition Table: gpt\n",
        encoding="utf-8",
    )
    (img / "nvme0n1-mbr").write_bytes(b"\x00" * 512)
    (img / "nvme0n1-gpt.gdisk").write_bytes(b"GPT")
    (img / "efi-nvram.dat").write_text("BootCurrent: 0001\n", encoding="utf-8")
    (img / "nvme0n1p1.vfat-ptcl-img.zst.aa").write_bytes(b"ZSTDATA1")
    (img / "nvme0n1p2.ext4-ptcl-img.zst.aa").write_bytes(b"ZSTDATA2" * 100)
    (img / "swappt-nvme0n1p3.info").write_text('UUID="swap-uuid"\n', encoding="utf-8")
    (img / "aicilla.description.txt").write_text("Produktiv-Backup", encoding="utf-8")

    info = parse_clonezilla_image_dir(str(img))
    assert info.disks == ["nvme0n1"]
    assert info.partition_table_type == "gpt"
    assert info.has_mbr is True
    assert info.has_gpt_backup is True
    assert info.has_efi_nvram is True
    assert info.total_disk_bytes == 2097152 * 512
    assert info.notes == "Produktiv-Backup"
    assert len(info.partitions) == 3
    assert info.partitions[1].filesystem == "ext4"
    assert info.partitions[1].compression == "zstd"
    assert info.partitions[2].image_type == "swap"
