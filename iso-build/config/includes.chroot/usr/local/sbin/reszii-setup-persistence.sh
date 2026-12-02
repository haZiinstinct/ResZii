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

# Only a plain, unused partition: never a whole disk, never something that is mounted or in use.
PART_TYPE="$(lsblk -dno TYPE "$PART" 2>/dev/null || true)"
if [[ "$PART_TYPE" != "part" ]]; then
    echo "Fehler: $PART ist keine Partition (Typ: ${PART_TYPE:-unbekannt}). Ganze Datentraeger werden abgelehnt." >&2
    exit 1
fi
if [[ -n "$(lsblk -no MOUNTPOINT "$PART" 2>/dev/null | tr -d '[:space:]')" ]]; then
    echo "Fehler: $PART (oder ein Volume darauf) ist eingehaengt. Bitte zuerst aushaengen." >&2
    exit 1
fi
if [[ -e /dev/mapper/reszii_persistence ]]; then
    echo "Fehler: /dev/mapper/reszii_persistence ist bereits geoeffnet." >&2
    exit 1
fi

echo "Ziel:"
lsblk -o NAME,SIZE,FSTYPE,LABEL,MODEL,SERIAL "$PART" "/dev/$(lsblk -no PKNAME "$PART" | head -n 1)" 2>/dev/null || true

echo "WARNUNG: Alle Daten auf $PART werden unwiderruflich ueberschrieben und mit LUKS2 verschluesselt!"
read -rp "Fortfahren? [J/n]: " ans
if [[ "${ans,,}" != "j" && "${ans,,}" != "ja" ]]; then
    echo "Abgebrochen."
    exit 1
fi

TMP_MP=""
cleanup() {
    # Never leave the mapper open or the temp mount behind when a step fails
    if [[ -n "$TMP_MP" ]]; then
        mountpoint -q "$TMP_MP" && umount "$TMP_MP" || true
        rmdir "$TMP_MP" 2>/dev/null || true
    fi
    [[ -e /dev/mapper/reszii_persistence ]] && cryptsetup close reszii_persistence || true
}
trap cleanup EXIT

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
/var/lib/bluetooth union,source=bluetooth
EOF

sync

echo "LUKS-Persistenz-Partition auf $PART erfolgreich eingerichtet!"
echo "Starte im GRUB-Menue mit 'ResZii Live - Persistence (persistence)'."
