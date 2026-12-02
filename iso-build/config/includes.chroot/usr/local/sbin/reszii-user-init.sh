#!/bin/bash
# Runs right after live-config.service and before lightdm.service/ssh.service:
# Guarantees live user `reszii` exists, gets all haZii desktop/terminal/Claude configs from /etc/skel,
# and belongs to `nopasswdlogin`. The account password is locked: the desktop login is
# passwordless via LightDM/PAM, and SSH stays off until `reszii-ssh-enable.sh` sets a per-boot password.
set -euo pipefail

if ! id reszii >/dev/null 2>&1; then
    useradd -m -s /bin/bash -c "ResZii Rescue User" reszii
fi

# Lock the password instead of keeping live-config's well-known default ("live"): the desktop login
# is passwordless via PAM, sudo is NOPASSWD, and reszii-ssh-enable.sh sets a password only on request.
passwd -l reszii >/dev/null

for grp in sudo cdrom floppy audio dip video plugdev netdev disk bluetooth nopasswdlogin; do
    if getent group "$grp" >/dev/null 2>&1; then
        usermod -aG "$grp" reszii
    fi
done

# Sync /etc/skel defaults without overwriting existing persisted configs
if [ -d /etc/skel ]; then
    cp -rn /etc/skel/. /home/reszii/ 2>/dev/null || true
    # Always ensure ResZii .bashrc, starship, terminalrc, CLAUDE.md & GEMINI.md are installed
    cp -f /etc/skel/.bashrc /home/reszii/.bashrc 2>/dev/null || true
    cp -f /etc/skel/CLAUDE.md /home/reszii/CLAUDE.md 2>/dev/null || true
    cp -f /etc/skel/GEMINI.md /home/reszii/GEMINI.md 2>/dev/null || true
    mkdir -p /home/reszii/.gemini/config
    if [ ! -f /home/reszii/.gemini/config/mcp_config.json ] && [ -f /etc/skel/.gemini/config/mcp_config.json ]; then
        cp -f /etc/skel/.gemini/config/mcp_config.json /home/reszii/.gemini/config/mcp_config.json 2>/dev/null || true
    fi
fi

# Unblock soft-blocked laptop Wi-Fi and Bluetooth (mice/keyboards) switches automatically at boot
rfkill unblock wifi 2>/dev/null || true
rfkill unblock bluetooth 2>/dev/null || true

mkdir -p /etc/reszii/config
chown -R reszii:reszii /etc/reszii/config /home/reszii 2>/dev/null || true
chmod 0700 /etc/reszii/config

# Opt-in remote access from the boot menu: `reszii.ssh` (random password, shown by
# `sudo cat /run/reszii/ssh-password`) or `reszii.ssh=<password>` for automated VM tests.
for arg in $(cat /proc/cmdline); do
    case "$arg" in
        reszii.ssh) /usr/local/sbin/reszii-ssh-enable.sh || true ;;
        reszii.ssh=*) /usr/local/sbin/reszii-ssh-enable.sh "${arg#reszii.ssh=}" || true ;;
    esac
done
