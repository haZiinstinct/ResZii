"""Storage topology inspection: lsblk -J, blkid, LVM, Linux MD RAID, and ZFS."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from .executor import CommandExecutor
from .models import BlockDevice, PartitionInfo, StorageTopology


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def _to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes"}
    return False


def parse_blkid_output(blkid_stdout: str) -> dict[str, dict[str, str]]:
    """Parse `blkid` output into {device_path: {UUID, PARTUUID, TYPE, LABEL, ...}}."""
    result: dict[str, dict[str, str]] = {}
    for line in blkid_stdout.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        dev, attrs_raw = line.split(":", 1)
        attrs: dict[str, str] = {}
        for match in re.finditer(r'([A-Z0-9_]+)="([^"]*)"', attrs_raw):
            attrs[match.group(1)] = match.group(2)
        result[dev.strip()] = attrs
    return result


def parse_proc_mdstat(content: str) -> list[dict[str, Any]]:
    """Parse /proc/mdstat for software RAID arrays."""
    arrays: list[dict[str, Any]] = []
    lines = content.splitlines()
    for idx, line in enumerate(lines):
        m = re.match(r"^(md\d+)\s*:\s*(\S+)\s+(\S+)\s+(.*)$", line.strip())
        if not m:
            continue
        name, state, level, members_raw = m.groups()
        members = re.findall(r"([a-zA-Z0-9_]+)\[\d+\]", members_raw)
        detail = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
        arrays.append(
            {
                "device": f"/dev/{name}",
                "name": name,
                "state": state,
                "level": level,
                "members": members,
                "status_detail": detail,
            }
        )
    return arrays


def parse_lsblk_json(
    lsblk_stdout: str,
    blkid_map: dict[str, dict[str, str]] | None = None,
    include_loop: bool = False,
) -> list[BlockDevice]:
    """Parse `lsblk --json --bytes --paths` output into structured BlockDevice models."""
    blkid_map = blkid_map or {}
    payload = json.loads(lsblk_stdout) if lsblk_stdout.strip() else {"blockdevices": []}
    devices: list[BlockDevice] = []

    def _collect_partitions(
        node: dict[str, Any], parent_dev: str, out: list[PartitionInfo]
    ) -> None:
        node_path = str(node.get("name") or node.get("kname") or "")
        for child in node.get("children") or []:
            cpath = str(child.get("name") or child.get("kname") or "")
            blk = blkid_map.get(cpath, {})
            mountpoint = child.get("mountpoint") or ""
            if not mountpoint and isinstance(child.get("mountpoints"), list):
                mps = [m for m in child["mountpoints"] if m]
                mountpoint = mps[0] if mps else ""
            part = PartitionInfo(
                device=cpath,
                kname=str(child.get("kname") or os.path.basename(cpath)),
                parent_device=parent_dev,
                container_device=node_path,
                size_bytes=_to_int(child.get("size")),
                fstype=str(child.get("fstype") or blk.get("TYPE") or ""),
                uuid=str(child.get("uuid") or blk.get("UUID") or ""),
                partuuid=str(child.get("partuuid") or blk.get("PARTUUID") or ""),
                label=str(child.get("label") or blk.get("LABEL") or ""),
                mountpoint=str(mountpoint),
                read_only=_to_bool(child.get("ro")),
            )
            out.append(part)
            # Recurse into LVM/crypt/RAID children so nested volumes are visible too
            if child.get("children"):
                _collect_partitions(child, parent_dev, out)

    for raw in payload.get("blockdevices", []):
        dev_type = str(raw.get("type") or "")
        dev_path = str(raw.get("name") or raw.get("kname") or "")
        if not include_loop and (dev_type in {"loop", "zram"} or "/dev/loop" in dev_path or "/dev/zram" in dev_path):
            continue
        blk = blkid_map.get(dev_path, {})
        mountpoint = raw.get("mountpoint") or ""
        if not mountpoint and isinstance(raw.get("mountpoints"), list):
            mps = [m for m in raw["mountpoints"] if m]
            mountpoint = mps[0] if mps else ""

        parts: list[PartitionInfo] = []
        _collect_partitions(raw, dev_path, parts)

        devices.append(
            BlockDevice(
                device=dev_path,
                kname=str(raw.get("kname") or os.path.basename(dev_path)),
                type=dev_type or "disk",
                model=str(raw.get("model") or "Unbekannt").strip() or "Unbekannt",
                serial=str(raw.get("serial") or "N/A").strip() or "N/A",
                size_bytes=_to_int(raw.get("size")),
                transport=str(raw.get("tran") or "").strip(),
                removable=_to_bool(raw.get("rm")),
                read_only=_to_bool(raw.get("ro")),
                partition_table=str(raw.get("pttype") or ""),
                fstype=str(raw.get("fstype") or blk.get("TYPE") or ""),
                uuid=str(raw.get("uuid") or blk.get("UUID") or ""),
                mountpoint=str(mountpoint),
                partitions=parts,
            )
        )
    return devices


class StorageInspector:
    """Inspects local block devices, partitions, blkid, LVM, MD RAID, and ZFS."""

    LSBLK_COLUMNS = (
        "KNAME,NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,SERIAL,UUID,PARTUUID,LABEL,TRAN,RM,RO,PTTYPE"
    )

    def __init__(self, executor: CommandExecutor | None = None) -> None:
        self.executor = executor or CommandExecutor()

    def _supports_lsblk_merge(self) -> bool:
        res = self.executor.run(["lsblk", "--help"], timeout=5)
        return res.returncode == 0 and "--merge" in res.stdout

    def inspect(self, *, include_loop: bool = False) -> StorageTopology:
        warnings: list[str] = []

        # 1. lsblk -J
        cmd = [
            "lsblk",
            "-o",
            self.LSBLK_COLUMNS,
            "--paths",
            "--bytes",
            "--json",
        ]
        if self._supports_lsblk_merge():
            cmd.append("--merge")

        lsblk_res = self.executor.run(cmd, timeout=20)
        if lsblk_res.returncode != 0:
            # Fallback without PTTYPE for older util-linux
            fallback_cols = "KNAME,NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,SERIAL,UUID,PARTUUID,LABEL,TRAN,RM,RO"
            lsblk_res = self.executor.run(
                ["lsblk", "-o", fallback_cols, "--paths", "--bytes", "--json"],
                timeout=20,
            )
        if lsblk_res.returncode != 0:
            warnings.append(f"lsblk fehlgeschlagen: {lsblk_res.stderr.strip()}")
            return StorageTopology(warnings=warnings)

        # 2. blkid
        blkid_map: dict[str, dict[str, str]] = {}
        blkid_res = self.executor.run(["blkid"], timeout=15)
        if blkid_res.returncode == 0 and blkid_res.stdout.strip():
            blkid_map = parse_blkid_output(blkid_res.stdout)

        devices = parse_lsblk_json(lsblk_res.stdout, blkid_map=blkid_map, include_loop=include_loop)

        # 3. LVM
        lvm_vgs, lvm_lvs = self._inspect_lvm()

        # 4. MD RAID
        raid_arrays = self._inspect_raid()

        # 5. ZFS
        zfs_pools = self._inspect_zfs()

        return StorageTopology(
            devices=devices,
            lvm_vgs=lvm_vgs,
            lvm_lvs=lvm_lvs,
            raid_arrays=raid_arrays,
            zfs_pools=zfs_pools,
            warnings=warnings,
        )

    def _inspect_lvm(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        vgs: list[dict[str, Any]] = []
        lvs: list[dict[str, Any]] = []
        if not self.executor.which("vgs"):
            return vgs, lvs

        vg_res = self.executor.run(["vgs", "--reportformat", "json", "--units", "b", "--nosuffix"], timeout=10)
        if vg_res.returncode == 0 and vg_res.stdout.strip():
            try:
                data = json.loads(vg_res.stdout)
                for report in data.get("report", []):
                    vgs.extend(report.get("vg", []))
            except json.JSONDecodeError:
                pass

        lv_res = self.executor.run(["lvs", "--reportformat", "json", "--units", "b", "--nosuffix"], timeout=10)
        if lv_res.returncode == 0 and lv_res.stdout.strip():
            try:
                data = json.loads(lv_res.stdout)
                for report in data.get("report", []):
                    lvs.extend(report.get("lv", []))
            except json.JSONDecodeError:
                pass

        return vgs, lvs

    def _inspect_raid(self) -> list[dict[str, Any]]:
        if os.path.isfile("/proc/mdstat"):
            try:
                with open("/proc/mdstat", encoding="utf-8", errors="replace") as fh:
                    return parse_proc_mdstat(fh.read())
            except OSError:
                return []
        return []

    def _inspect_zfs(self) -> list[dict[str, Any]]:
        if not self.executor.which("zpool"):
            return []
        res = self.executor.run(["zpool", "list", "-Hp", "-o", "name,size,alloc,free,health"], timeout=10)
        if res.returncode != 0:
            return []
        pools: list[dict[str, Any]] = []
        for line in res.stdout.splitlines():
            cols = line.strip().split("\t")
            if len(cols) >= 5:
                pools.append(
                    {
                        "name": cols[0],
                        "size_bytes": _to_int(cols[1]),
                        "allocated_bytes": _to_int(cols[2]),
                        "free_bytes": _to_int(cols[3]),
                        "health": cols[4],
                    }
                )
        return pools

    def get_mount_options(self, path_or_device: str) -> tuple[str, str, list[str]]:
        """Return (source_device, target_mountpoint, options_list) via findmnt."""
        res = self.executor.run(
            ["findmnt", "-no", "SOURCE,TARGET,OPTIONS", "-T", path_or_device],
            timeout=10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            res = self.executor.run(
                ["findmnt", "-no", "SOURCE,TARGET,OPTIONS", "-S", path_or_device],
                timeout=10,
            )
        if res.returncode != 0 or not res.stdout.strip():
            return "", "", []
        line = res.stdout.strip().splitlines()[0]
        parts = line.split(None, 2)
        if len(parts) < 3:
            return parts[0] if parts else "", parts[1] if len(parts) > 1 else "", []
        return parts[0], parts[1], [opt.strip() for opt in parts[2].split(",") if opt.strip()]
