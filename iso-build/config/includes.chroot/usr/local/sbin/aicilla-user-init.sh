#!/bin/bash
# Runs right after live-config.service and before lightdm.service/ssh.service:
# Guarantees live user `aicilla` exists, has password `aicilla` (for SSH), and belongs to
# `nopasswdlogin`, `sudo`, `disk`, `netdev`, `plugdev` for 1-click LightDM multi-session login.
set -euo pipefail

if ! id aicilla >/dev/null 2>&1; then
    useradd -m -s /bin/bash -c "AI-Cilla Rescue User" aicilla
fi

echo "aicilla:aicilla" | chpasswd

for grp in sudo cdrom floppy audio dip video plugdev netdev disk nopasswdlogin; do
    if getent group "$grp" >/dev/null 2>&1; then
        usermod -aG "$grp" aicilla
    fi
done

mkdir -p /etc/aicilla/config
chown -R aicilla:aicilla /etc/aicilla/config
chmod 0700 /etc/aicilla/config

# Ensure live user home ownership is clean
chown -R aicilla:aicilla /home/aicilla 2>/dev/null || true
