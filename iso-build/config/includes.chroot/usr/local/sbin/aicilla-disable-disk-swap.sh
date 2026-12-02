#!/bin/bash
# Disable any swap residing on physical disks (forensic safety from Rescuezilla) while preserving zram swap.
set -u

if [ -r /proc/swaps ]; then
    awk 'NR>1 {print $1}' /proc/swaps | while read -r swap_dev; do
        case "$swap_dev" in
            /dev/zram*)
                ;;
            *)
                swapoff "$swap_dev" 2>/dev/null || true
                logger -t aicilla-swap "Festplatten-Swap deaktiviert (Datensicherheit): $swap_dev"
                ;;
        esac
    done
fi
exit 0
