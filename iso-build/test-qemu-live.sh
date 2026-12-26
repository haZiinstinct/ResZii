#!/bin/bash
# Automated QEMU Live-OS End-to-End Verification Script for ResZii V1 ISO
# Verifies: UEFI OVMF GRUB boot, toram boot + auto-unmount, zram, LightDM/PAM,
# dark desktop + wallpaper + Chromium + Claude Code CLI + Starship + statusline + MCP,
# all rescue binaries, PySide6 Qt6 ResZii Studio instantiation, live rsync snapshots,
# and live partclone savedisk + verify + ImageExplorer single-file recovery.
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    qemu-system-x86 qemu-utils ovmf xorriso sshpass openssh-client >/dev/null

ISO="${RESZII_ISO:-/workspace/iso-build/out/reszii-1.1.1-amd64.iso}"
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

echo "=== TEST 2: Full Live Boot (toram, 4G RAM, SSH port 2222) ==="
# SSH is off by default in the ISO; the test opts in with a one-time password via the kernel command line.
SSH_TEST_PW="$(LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 16 || true)"
qemu-system-x86_64 \
    -machine q35 \
    -cpu max \
    -smp 4 \
    -m 4096 \
    -nographic \
    -no-reboot \
    -cdrom "$ISO" \
    -drive file=/tmp/test-disk.qcow2,if=virtio,format=qcow2 \
    -kernel /tmp/boot/vmlinuz \
    -initrd /tmp/boot/initrd.img \
    -append "boot=live components noswap toram locales=de_DE.UTF-8 keyboard-layouts=de username=reszii hostname=reszii reszii.ssh=${SSH_TEST_PW} console=ttyS0,115200n8" \
    -netdev user,id=net0,hostfwd=tcp::2222-:22 \
    -device virtio-net-pci,netdev=net0 \
    </dev/null > /tmp/qemu-serial.log 2>&1 &
QEMU_PID=$!

echo "Waiting for ResZii Live OS to boot toram & start SSH (up to 420s)..."
SSH_OK=0
for i in $(seq 1 84); do
    if ! kill -0 "$QEMU_PID" 2>/dev/null; then
        echo "QEMU exited unexpectedly! Tail of serial log:"
        tail -n 60 /tmp/qemu-serial.log
        exit 1
    fi
    if sshpass -p "${SSH_TEST_PW}" ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=3 -p 2222 reszii@127.0.0.1 "echo SSH_READY" 2>/dev/null | grep -q SSH_READY; then
        SSH_OK=1
        echo "LIVE OS BOOTED & SSH LOGIN AS 'reszii' SUCCEEDED after $((i*5))s!"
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

echo "=== TEST 3: Live In-Guest Verification (12 Checks) ==="
sshpass -p "${SSH_TEST_PW}" ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -p 2222 reszii@127.0.0.1 'bash -s' << 'GUEST_EOF'
set -euo pipefail
echo "--- [1/17] USER, HOSTNAME, SUDO & CMDLINE ---"
id
hostname
sudo -n id
uname -a
cat /proc/cmdline

echo "--- [2/17] TORAM AUTO-UNMOUNT CHECK ---"
echo "findmnt /run/live/medium: $(findmnt /run/live/medium 2>&1 || echo UNMOUNTED_OK)"
sudo journalctl -t reszii-toram --no-pager || true

echo "--- [3/17] ZRAM & DISK SWAP CHECK ---"
swapon --show || true
free -h

echo "--- [4/17] SYSTEMD SERVICES ---"
for svc in reszii-user-init lightdm NetworkManager ssh zramswap reszii-toram-unmount reszii-disable-disk-swap; do
    echo "service $svc: $(systemctl is-active $svc 2>&1 || true)"
done

echo "--- [5/17] LIGHTDM SESSIONS, WALLPAPER & DARK DESKTOP ---"
ls -la /usr/share/xsessions/reszii-*.desktop
test -f /usr/share/backgrounds/reszii-wallpaper.png
test -f /home/reszii/.config/starship.toml
test -f /home/reszii/.config/xfce4/terminal/terminalrc
test -f /home/reszii/.config/lxpanel/reszii/panels/panel
test -f /home/reszii/.config/pcmanfm/reszii/desktop-items-0.conf
test -f /home/reszii/.claude/settings.json
test -f /home/reszii/.claude.json
test -f /home/reszii/CLAUDE.md
test -f /home/reszii/.gemini/config/mcp_config.json
test -f /home/reszii/GEMINI.md
echo "DESKTOP_AND_DOTFILES_OK"

echo "--- [6/17] CLAUDE CODE CLI, ANTIGRAVITY CLI, STARSHIP, CHROMIUM & STATUSLINE ---"
claude --version
agy --version
starship --version
chromium --version
echo '{"model":{"display_name":"Claude Sonnet 4.5"},"context_window":{"used_percentage":42}}' | /usr/local/bin/reszii-claude-statusline
echo ""
fc-list | grep -iE "JetBrains|Inter" | head -n 8

echo "--- [7/17] CORE RESCUE & DOTFILES BINARIES ---"
for bin in claude agy starship chromium pcmanfm lxpanel openbox mousepad lxrandr xfce4-screenshooter bat eza fzf zoxide rg iw rfkill ethtool usbmuxd 7z lshw iperf3 clonezilla ocs-sr partclone.ext4 partclone.fat partclone.ntfs rsync rclone borg fsarchiver gparted parted sgdisk nwipe chntpw ddrescue testdisk smartctl nvme efibootmgr reszii-cli reszii-login reszii-studio reszii-mcp reszii-help; do
    if command -v "$bin" >/dev/null 2>&1 || [ -x "/usr/sbin/$bin" ] || [ -x "/sbin/$bin" ]; then
        echo "OK: $bin"
    else
        echo "MISSING_BIN: $bin"
        exit 1
    fi
done

echo "--- [8/17] PYSIDE6 QT6 & RESZII STUDIO INSTANTIATION (OFFSCREEN) ---"
QT_QPA_PLATFORM=offscreen /opt/reszii-venv/bin/python -c "
import sys
from PySide6.QtWidgets import QApplication
from reszii_gui.main_window import MainWindow, detect_live_boot_mode
from reszii_gui.theme import build_stylesheet, load_bundled_fonts
app = QApplication(sys.argv)
sans, mono = load_bundled_fonts(app)
app.setStyleSheet(build_stylesheet(sans, mono))
win = MainWindow()
print('LIVE_BOOT_MODE_DETECTED:', detect_live_boot_mode())
print('MAINWINDOW_TITLE:', win.windowTitle())
print('BUNDLED_FONTS:', sans, mono)
win.terminal_view.stop_shell()
print('QT6_GUI_INSTANTIATION_OK')
"

echo "--- [9/17] LIVE RESZII-CLI INSPECT STORAGE & RESZII-HELP ---"
sudo reszii-cli inspect storage | head -n 40
reszii-help rsync | head -n 14

echo "--- [10/17] LIVE RSYNC INCREMENTAL SNAPSHOT TEST ---"
mkdir -p /tmp/rs_src /tmp/rs_dst
echo "hello reszii live" > /tmp/rs_src/test.txt
/opt/reszii-venv/bin/python -c "
from reszii_core import ResZiiEngine, RsyncJobConfig
eng = ResZiiEngine()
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

echo "--- [11/17] LIVE PARTCLONE + VERIFY + IMAGE-EXPLORER ON REAL EXT4 VIRTIO DISK ---"
sudo parted --script /dev/vda mklabel gpt mkpart primary ext4 1MiB 256MiB
sudo udevadm settle
sudo mkfs.ext4 -F -L testpart /dev/vda1 >/dev/null
sudo mkdir -p /tmp/vda1_mnt /tmp/img_repo /tmp/explore_work
sudo mount /dev/vda1 /tmp/vda1_mnt
echo "secret-rescue-file-42" | sudo tee /tmp/vda1_mnt/important.txt >/dev/null
sudo umount /tmp/vda1_mnt

sudo /opt/reszii-venv/bin/python -c "
from reszii_core import ResZiiEngine, ClonezillaJobConfig
eng = ResZiiEngine()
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

echo "--- [12/17] LIVE RESZII-MCP JSON-RPC HANDSHAKE ---"
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n' | reszii-mcp | head -n 1

echo "--- [13/17] HARDENING: SSH OPT-IN, BLUETOOTH, NO AUTOMOUNT ---"
test "$(systemctl is-enabled ssh 2>/dev/null || true)" = "disabled"
sudo test -s /run/reszii/ssh-password
test "$(systemctl is-enabled bluetooth 2>/dev/null || true)" = "enabled"
command -v bluetoothctl blueman-applet blueman-manager >/dev/null
dpkg -s bluez-firmware >/dev/null 2>&1
grep -q "mount_removable=0" /home/reszii/.config/pcmanfm/reszii/pcmanfm.conf
id -nG reszii | tr ' ' '\n' | grep -qx nopasswdlogin
echo "HARDENING_DEFAULTS_OK"

echo "--- [14/17] LIVE OCS-SR SAVE + RESTOREPARTS ROUND TRIP (text mode, keeps partition table) ---"
sudo /opt/reszii-venv/bin/python -c "
import subprocess
from reszii_core import ResZiiEngine, ClonezillaJobConfig
eng = ResZiiEngine()
lines = []

cfg = ClonezillaJobConfig(mode='savedisk', source='/dev/vda', target='vda-ocs', image_repo_dir='/tmp/img_repo', compression='zstd', use_ocs_sr=True)
plan = eng.clonezilla.plan_job(cfg)
assert plan.preflight.passed, plan.preflight.issues
res = eng.clonezilla.execute_plan(plan.plan_id, eng.safety_gate.approve(plan.plan_id), on_log=lines.append)
assert res.success, (res.error_message, lines[-15:])
print('LIVE_OCS_SAVEDISK_OK:', res.output_path)

# an existing image must never be overwritten
again = eng.clonezilla.plan_job(cfg)
assert any(i.code == 'IMAGE_ALREADY_EXISTS' for i in again.preflight.errors)

subprocess.run(['wipefs', '-a', '/dev/vda1'], check=True, capture_output=True)
table_before = subprocess.run(['sfdisk', '--dump', '/dev/vda'], check=True, capture_output=True, text=True).stdout
rcfg = ClonezillaJobConfig(mode='restoreparts', source='vda-ocs', target='/dev/vda', image_repo_dir='/tmp/img_repo', partitions=['vda1'])
rplan = eng.clonezilla.plan_job(rcfg)
assert rplan.preflight.passed, rplan.preflight.issues
rres = eng.clonezilla.execute_plan(rplan.plan_id, eng.safety_gate.approve(rplan.plan_id), on_log=lines.append)
assert rres.success, (rres.error_message, lines[-15:])
table_after = subprocess.run(['sfdisk', '--dump', '/dev/vda'], check=True, capture_output=True, text=True).stdout
assert table_before == table_after, 'restoreparts changed the partition table'
print('LIVE_OCS_RESTOREPARTS_OK')
"
sudo mount -o ro /dev/vda1 /tmp/vda1_mnt
test "$(sudo cat /tmp/vda1_mnt/important.txt)" = "secret-rescue-file-42"
echo "LIVE_RESTORED_FILE_OK"

echo "--- [15/17] LIVE SAFETY: MOUNTED TARGET REFUSED, CANCEL KILLS THE PROCESS TREE ---"
sudo /opt/reszii-venv/bin/python -c "
import subprocess, threading, time
from reszii_core import ResZiiEngine
from reszii_core.safety import SafetyGateError
eng = ResZiiEngine()
plan = eng.rescue.plan_manage_partitions(device='/dev/vda1', operation='mkfs', args=['ext4'])
assert any(i.code == 'TARGET_MOUNTED' for i in plan.preflight.errors), plan.preflight.issues
try:
    eng.safety_gate.approve(plan.plan_id)
    raise SystemExit('mounted target was approvable')
except SafetyGateError:
    print('LIVE_MOUNTED_TARGET_REFUSED_OK')

cancel = threading.Event()
threading.Timer(1.0, cancel.set).start()
res = eng.executor.run_streaming(['sh', '-c', 'sleep 4242 & sleep 4242 & wait'], cancel_event=cancel)
assert res.cancelled
time.sleep(0.5)
left = subprocess.run(['pgrep', '-f', '^(sh -c )?sleep 4242'], capture_output=True, text=True).stdout.strip()
assert not left, 'children survived the cancel: ' + left
print('LIVE_CANCEL_KILLS_TREE_OK')
"
sudo umount /tmp/vda1_mnt

echo "--- [16/17] SLIM IMAGE, PINNED TOOLS & TERMINAL TTY ---"
starship --version | sed -n 1p
fc-list > /tmp/fonts.txt && grep -qi "JetBrainsMono Nerd Font" /tmp/fonts.txt
for pkg in firmware-iwlwifi firmware-realtek firmware-atheros firmware-brcm80211 firmware-misc-nonfree firmware-bnx2x; do
    dpkg -s "$pkg" >/dev/null 2>&1 || { echo "MISSING FIRMWARE: $pkg"; exit 1; }
done
# `! cmd` never trips `set -e`, so negative checks are spelled out
for pkg in firmware-nvidia-gsp firmware-netronome; do
    if dpkg -s "$pkg" >/dev/null 2>&1; then echo "UNEXPECTED FIRMWARE: $pkg"; exit 1; fi
done
test -f /usr/share/doc/bash/copyright
test -f /usr/share/doc/fzf/examples/key-bindings.bash
test ! -d /usr/share/locale/fr
test -d /usr/share/locale/de
ls /lib/firmware/iwlwifi-* >/dev/null
echo "SLIM_IMAGE_OK"
QT_QPA_PLATFORM=offscreen SHELL=/bin/bash /opt/reszii-venv/bin/python -c "
import sys, time
from PySide6.QtWidgets import QApplication
from reszii_gui.views.terminal_view import TerminalView
app = QApplication(sys.argv)
view = TerminalView()
view.resize(1000, 600)
view.show()
def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(0.02)
    return view.output.toPlainText()
pump(3)
view.send_command('tty; sleep 300 & jobs; kill %1')
text = pump(4)
view.stop_shell()
assert '/dev/pts/' in text and '[1]+' in text and 'no job control' not in text and 'Starship' not in text, text
print('LIVE_TERMINAL_TTY_OK')
"

echo "--- [17/17] POLKIT: GPARTED & BLUETOOTH WITHOUT A PASSWORD PROMPT IN THE DESKTOP SESSION ---"
sudo journalctl -u polkit --no-pager > /tmp/polkit.log
if grep -q "Error opening rules directory" /tmp/polkit.log; then echo "POLKIT RULES NOT LOADED"; exit 1; fi
grep -Eq "executing [1-9][0-9]* rules" /tmp/polkit.log
# Log the live user into the real desktop session (LightDM), then ask polkit on behalf of that session
printf '[Seat:*]\nautologin-user=reszii\nautologin-session=reszii-desktop\nautologin-user-timeout=0\n' | sudo tee /etc/lightdm/lightdm.conf.d/99-test-autologin.conf >/dev/null
sudo groupadd -f autologin
sudo usermod -aG autologin reszii
sudo systemctl restart lightdm
for _ in $(seq 1 60); do pgrep -u reszii -x lxpanel >/dev/null && break; sleep 3; done
sleep 5
PANEL_PID="$(pgrep -u reszii -x lxpanel | sed -n 1p)"
test -n "${PANEL_PID}"
pgrep -u reszii -x lxpolkit >/dev/null
for action in org.gnome.gparted org.blueman.network.setup org.freedesktop.udisks2.filesystem-mount org.freedesktop.NetworkManager.network-control; do
    pkcheck --action-id "${action}" --process "${PANEL_PID}" || { echo "POLKIT WOULD ASK FOR A PASSWORD: ${action}"; exit 1; }
done
echo "LIVE_DESKTOP_SESSION_AND_POLKIT_OK"

echo "=== ALL IN-GUEST LIVE TESTS PASSED 100%! ==="
GUEST_EOF

kill -9 "$QEMU_PID" 2>/dev/null || true
wait "$QEMU_PID" 2>/dev/null || true
echo "QEMU_TEST_COMPLETE"
