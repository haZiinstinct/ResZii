#!/bin/bash
# Automatically unmount the USB boot medium when booted with `toram` so the stick can be safely removed.
set -u

if ! grep -qw "toram" /proc/cmdline; then
    exit 0
fi

logger -t aicilla-toram "toram-Modus erkannt: Hänge USB-Bootmedium sicher aus..."

for mp in /run/live/medium /lib/live/mount/medium /isodevice; do
    if mountpoint -q "$mp" 2>/dev/null; then
        SRC_DEV=$(findmnt -no SOURCE "$mp" 2>/dev/null || true)
        sync
        umount -lf "$mp" 2>/dev/null || true
        logger -t aicilla-toram "Bootmedium $mp ($SRC_DEV) erfolgreich ausgehängt – USB-Stick kann sicher entfernt werden."
    fi
done

exit 0
