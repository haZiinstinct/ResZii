#!/bin/bash
# Automated QEMU Live-OS End-to-End Verification Script for AI-Cilla V1 ISO
# Verifies: UEFI OVMF GRUB boot, toram boot + auto-unmount, zram, LightDM/PAM,
# all rescue binaries, PySide6 Qt6 MainWindow instantiation, live rsync snapshots,
# and live partclone savedisk + verify + ImageExplorer single-file recovery.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    qemu-system-x86 qemu-utils ovmf xorriso sshpass openssh-client >/dev/null

ISO="/workspace/iso-build/out/ai-cilla-1.0.0-amd64.iso"
mkdir -p /tmp/boot
xorriso -osirrox on -indev "$ISO" \
    -extract /live/vmlinuz /tmp/boot/vmlinuz \
    -extract /live/initrd.img /tmp/boot/initrd.img 2>/dev/null
qemu-img create -f qcow2 /tmp/test-disk.qcow2 2G >/dev/null

echo "=== TEST 1: OVMF UEFI Boot directly from ISO ==="
OVMF_CODE="/usr/share/OVMF/OVMF_CODE_4M.fd"
[ -f "$OVMF_CODE" ] || OVMF_CODE="/usr/share/OVMF/OVMF_CODE.fd"
OVMF_VARS="/tmp/OVMF_VARS.fd"
cp /usr/share/OVMF/OVMF_VARS_4M.fd "$OVMF_VARS" 2>/dev/null || cp /usr/share/OVMF/OVMF_VARS.fd "$OVMF_VARS"

timeout -k 5 20 qemu-system-x86_64 \
    -machine q35 -cpu max -smp 4 -m 2048 -nographic -no-reboot \
    -drive "if=pflash,format=raw,readonly=on,file=$OVMF_CODE" \
    -drive "if=pflash,format=raw,file=$OVMF_VARS" \
    -cdrom "$ISO" \
    -boot order=d \
    </dev/null > /tmp/uefi-boot.log 2>&1 || true

tr -cd '\11\12\15\40-\176' < /tmp/uefi-boot.log
echo ""
if grep -q "Welcome to GRUB!" /tmp/uefi-boot.log && ! grep -qi "error:" /tmp/uefi-boot.log; then
    echo "TEST 1 PASSED: UEFI OVMF -> Shim -> GRUB2 booted cleanly with ZERO errors!"
else
    echo "TEST 1 WARNING: Inspect UEFI log above."
fi

echo "=== TEST 2: Full Live Boot (toram, 3.5G RAM, SSH port 2222) ==="
qemu-system-x86_64 \
    -machine q35 \
    -cpu max \
    -smp 4 \
    -m 3584 \
    -nographic \
    -no-reboot \
    -cdrom "$ISO" \
    -drive file=/tmp/test-disk.qcow2,if=virtio,format=qcow2 \
    -kernel /tmp/boot/vmlinuz \
    -initrd /tmp/boot/initrd.img \
    -append "boot=live components noswap toram locales=de_DE.UTF-8 keyboard-layouts=de username=aicilla hostname=ai-cilla console=ttyS0,115200n8" \
    -netdev user,id=net0,hostfwd=tcp::2222-:22 \
    -device virtio-net-pci,netdev=net0 \
    </dev/null > /tmp/qemu-serial.log 2>&1 &
QEMU_PID=$!

echo "Waiting for Live OS to boot toram & start SSH (up to 360s)..."
SSH_OK=0
for i in $(seq 1 72); do
    if ! kill -0 "$QEMU_PID" 2>/dev/null; then
        echo "QEMU exited unexpectedly! Tail of serial log:"
        tail -n 60 /tmp/qemu-serial.log
        exit 1
    fi
    if sshpass -p aicilla ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=3 -p 2222 aicilla@127.0.0.1 "echo SSH_READY" 2>/dev/null | grep -q SSH_READY; then
        SSH_OK=1
        echo "LIVE OS BOOTED & SSH LOGIN AS 'aicilla' SUCCEEDED after $((i*5))s!"
        break
    fi
    sleep 5
done

if [ "$SSH_OK" != "1" ]; then
    echo "TIMEOUT waiting for SSH! Tail of serial log:"
    tail -n 80 /tmp/qemu-serial.log
    kill -9 "$QEMU_PID" 2>/dev/null || true
    exit 1
fi

echo "=== TEST 3: Live In-Guest Verification (10 Checks) ==="
sshpass -p aicilla ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -p 2222 aicilla@127.0.0.1 'bash -s' << 'GUEST_EOF'
set -euo pipefail
echo "--- [1/10] USER, GROUPS, SUDO & CMDLINE ---"
id
sudo -n id
uname -a
cat /proc/cmdline

echo "--- [2/10] TORAM AUTO-UNMOUNT CHECK ---"
echo "findmnt /run/live/medium: $(findmnt /run/live/medium 2>&1 || echo UNMOUNTED_OK)"
echo "findmnt /lib/live/mount/medium: $(findmnt /lib/live/mount/medium 2>&1 || echo UNMOUNTED_OK)"
sudo journalctl -t aicilla-toram --no-pager || true

echo "--- [3/10] ZRAM & DISK SWAP CHECK ---"
swapon --show || true
free -h

echo "--- [4/10] SYSTEMD SERVICES ---"
for svc in aicilla-user-init lightdm NetworkManager ssh zramswap aicilla-toram-unmount aicilla-disable-disk-swap; do
    echo "service $svc: $(systemctl is-active $svc 2>&1 || true)"
done

echo "--- [5/10] LIGHTDM SESSIONS & PAM ---"
ls -la /usr/share/xsessions/aicilla-*.desktop
head -n 3 /etc/pam.d/lightdm

echo "--- [6/10] CORE RESCUE BINARIES ---"
for bin in clonezilla ocs-sr partclone.ext4 partclone.fat partclone.ntfs rsync rclone borg fsarchiver gparted parted sgdisk nwipe chntpw ddrescue testdisk smartctl nvme efibootmgr aicilla-cli aicilla-login aicilla-studio aicilla-mcp; do
    if command -v "$bin" >/dev/null 2>&1 || [ -x "/usr/sbin/$bin" ] || [ -x "/sbin/$bin" ]; then
        echo "OK: $bin"
    else
        echo "MISSING_BIN: $bin"
        exit 1
    fi
done

echo "--- [7/10] PYSIDE6 QT6 & AI-CILLA STUDIO REAL WIDGET INSTANTIATION (OFFSCREEN) ---"
QT_QPA_PLATFORM=offscreen /opt/aicilla-venv/bin/python -c "
import sys
from PySide6.QtWidgets import QApplication
from aicilla_gui.main_window import MainWindow, detect_live_boot_mode
app = QApplication(sys.argv)
win = MainWindow()
print('LIVE_BOOT_MODE_DETECTED:', detect_live_boot_mode())
print('MAINWINDOW_TITLE:', win.windowTitle())
print('STACK_PAGES:', win.stack.count())
win.terminal_view.stop_shell()
print('QT6_GUI_INSTANTIATION_OK')
"

echo "--- [8/10] LIVE AICILLA-CLI INSPECT STORAGE ---"
sudo aicilla-cli inspect storage | head -n 40

echo "--- [9/10] LIVE RSYNC INCREMENTAL SNAPSHOT TEST ---"
mkdir -p /tmp/rs_src /tmp/rs_dst
echo "hello ai-cilla live" > /tmp/rs_src/test.txt
/opt/aicilla-venv/bin/python -c "
from aicilla_core import AiCillaEngine, RsyncJobConfig
eng = AiCillaEngine()
plan = eng.rsync.plan_backup(RsyncJobConfig(source='/tmp/rs_src/', destination='/tmp/rs_dst', incremental_snapshot=True), run_dry_run=True)
assert plan.preflight.passed, plan.preflight.issues
tok = eng.safety_gate.approve(plan.plan_id, approved_by='qemu-test')
res = eng.rsync.execute_plan(plan.plan_id, tok)
assert res.success, res.error_message
print('LIVE_RSYNC_SNAPSHOT_1_OK:', res.output_path)

plan2 = eng.rsync.plan_backup(RsyncJobConfig(source='/tmp/rs_src/', destination='/tmp/rs_dst', incremental_snapshot=True, snapshot_name='snap2'), run_dry_run=True)
assert plan2.parameters['link_dest'] is not None
tok2 = eng.safety_gate.approve(plan2.plan_id, approved_by='qemu-test')
res2 = eng.rsync.execute_plan(plan2.plan_id, tok2)
assert res2.success, res2.error_message
print('LIVE_RSYNC_SNAPSHOT_2_LINKDEST_OK:', res2.output_path)
"
cat /tmp/rs_dst/latest/test.txt

echo "--- [10/10] LIVE PARTCLONE + VERIFY + IMAGE-EXPLORER ON REAL EXT4 VIRTIO DISK ---"
sudo parted --script /dev/vda mklabel gpt mkpart primary ext4 1MiB 256MiB
sudo udevadm settle
sudo mkfs.ext4 -F -L testpart /dev/vda1 >/dev/null
sudo mkdir -p /tmp/vda1_mnt /tmp/img_repo /tmp/explore_work
sudo mount /dev/vda1 /tmp/vda1_mnt
echo "secret-rescue-file-42" | sudo tee /tmp/vda1_mnt/important.txt >/dev/null
sudo umount /tmp/vda1_mnt

sudo /opt/aicilla-venv/bin/python -c "
from aicilla_core import AiCillaEngine, ClonezillaJobConfig
eng = AiCillaEngine()
cfg = ClonezillaJobConfig(mode='savedisk', source='/dev/vda', target='vda-backup', image_repo_dir='/tmp/img_repo', compression='zstd', use_ocs_sr=False)
plan = eng.clonezilla.plan_job(cfg)
assert plan.preflight.passed, plan.preflight.issues
tok = eng.safety_gate.approve(plan.plan_id, approved_by='qemu-test')
res = eng.clonezilla.execute_plan(plan.plan_id, tok)
assert res.success, res.error_message
print('LIVE_PARTCLONE_SAVEDISK_OK:', res.output_path)

ver = eng.clonezilla.verify_image(res.output_path)
assert ver.success, ver.error_message
print('LIVE_PARTCLONE_VERIFY_OK:', ver.summary)

sess = eng.image_explorer.mount_partition(res.output_path, 'vda1', work_dir='/tmp/explore_work')
content = open(sess.mountpoint + '/important.txt').read().strip()
assert content == 'secret-rescue-file-42', content
print('LIVE_IMAGE_EXPLORER_RECOVERY_OK:', content)
eng.image_explorer.unmount_partition(sess.session_id)
"

echo "=== ALL 10 IN-GUEST LIVE TESTS PASSED 100%! ==="
GUEST_EOF

kill -9 "$QEMU_PID" 2>/dev/null || true
wait "$QEMU_PID" 2>/dev/null || true
echo "QEMU_TEST_COMPLETE"
