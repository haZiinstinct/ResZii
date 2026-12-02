#!/bin/bash
# Helper script to initialize an encrypted LUKS persistence partition (`persistence` + `persistence.conf`)
# for permanently storing API keys, SSH keys, and Wi-Fi profiles on an ResZii USB stick.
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
cryptsetup open "$PART" reszii_persistence
mkfs.ext4 -L persistence /dev/mapper/reszii_persistence

TMP_MP=$(mktemp -d /tmp/reszii-persist.XXXXXX)
mount /dev/mapper/reszii_persistence "$TMP_MP"

# Uses non-colliding system paths that exist in SquashFS prior to live-config user creation
# (avoids bind-mounting inside /home/reszii before live-config initializes the live user).
cat << 'EOF' > "$TMP_MP/persistence.conf"
# ResZii LUKS Persistence Configuration
# Persist encrypted API keys, SSH keys, and NetworkManager Wi-Fi profiles
/etc/reszii/config union,source=reszii-config
/root/.ssh union,source=root-ssh
/etc/NetworkManager/system-connections union,source=nm-connections
EOF

sync
umount "$TMP_MP"
rmdir "$TMP_MP"
cryptsetup close reszii_persistence

echo "LUKS-Persistenz-Partition auf $PART erfolgreich eingerichtet!"
echo "Starte im GRUB-Menue mit 'ResZii Live - Persistence (persistence)'."
