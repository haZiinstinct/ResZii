#!/bin/bash
# Helper script to initialize an encrypted LUKS persistence partition (`persistence` + `persistence.conf`)
# for permanently storing API keys, SSH keys, and Wi-Fi profiles on an AI-Cilla USB stick.
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Bitte als root ausfuehren: sudo $0 /dev/sdX3" >&2
    exit 1
fi

PART="${1:-}"
if [[ -z "$PART" || ! -b "$PART" ]]; then
    echo "Verwendung: sudo $0 <Block-Partition, z. B. /dev/sdb3>" >&2
    exit 1
fi

echo "WARNUNG: Alle Daten auf $PART werden unwiderruflich ueberschrieben und mit LUKS2 verschluesselt!"
read -rp "Fortfahren? [J/n]: " ans
if [[ "${ans,,}" != "j" && "${ans,,}" != "ja" ]]; then
    echo "Abgebrochen."
    exit 1
fi

cryptsetup luksFormat --type luks2 --label persistence "$PART"
cryptsetup open "$PART" aicilla_persistence
mkfs.ext4 -L persistence /dev/mapper/aicilla_persistence

TMP_MP=$(mktemp -d /tmp/aicilla-persist.XXXXXX)
mount /dev/mapper/aicilla_persistence "$TMP_MP"

# Uses non-colliding system paths that exist in SquashFS prior to live-config user creation
# (avoids bind-mounting inside /home/aicilla before live-config initializes the live user).
cat << 'EOF' > "$TMP_MP/persistence.conf"
# AI-Cilla LUKS Persistence Configuration
# Persist encrypted API keys, SSH keys, and NetworkManager Wi-Fi profiles
/etc/aicilla/config union,source=aicilla-config
/root/.ssh union,source=root-ssh
/etc/NetworkManager/system-connections union,source=nm-connections
EOF

sync
umount "$TMP_MP"
rmdir "$TMP_MP"
cryptsetup close aicilla_persistence

echo "LUKS-Persistenz-Partition auf $PART erfolgreich eingerichtet!"
echo "Starte im GRUB-Menue mit 'AI-Cilla Live - Persistence (persistence)'."
