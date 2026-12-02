#!/bin/bash
# Automatically unmount physical USB/optical boot media when booted with `toram`
# so the USB stick can be safely unplugged (never unmounts RAM tmpfs / /dev/shm).
set -u

if ! grep -qw "toram" /proc/cmdline; then
    exit 0
fi

logger -t aicilla-toram "toram-Modus erkannt: Pruefe auf noch gemountete physische Bootmedien..."

for mp in /run/live/medium /lib/live/mount/medium /isodevice; do
    if mountpoint -q "$mp" 2>/dev/null; then
        SRC_DEV=$(findmnt -no SOURCE "$mp" 2>/dev/null || true)
        case "$SRC_DEV" in
            /dev/sd*|/dev/nvme*|/dev/mmcblk*|/dev/sr*|/dev/vd*|/dev/hd*)
                sync
                umount -lf "$mp" 2>/dev/null || true
                logger -t aicilla-toram "Physisches Bootmedium $mp ($SRC_DEV) sicher ausgehaengt – USB-Stick kann entfernt werden."
                ;;
            *)
                logger -t aicilla-toram "$mp liegt bereits im RAM ($SRC_DEV) – USB-Stick bereits freigegeben."
                ;;
        esac
    fi
done

exit 0
