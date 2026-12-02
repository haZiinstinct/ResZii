#!/bin/bash
# Starts the SSH server for remote rescue access. SSH is OFF by default: this script is run by the
# Rescue-Shell session, by the boot parameter `reszii.ssh`, or manually (`sudo reszii-ssh-enable.sh`).
# Every boot gets a fresh random password for user `reszii` - there is no fixed default password.
#
# Usage: reszii-ssh-enable.sh [PASSWORD]   (PASSWORD only for automated VM tests via `reszii.ssh=<pw>`)
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
    echo "Bitte als root ausfuehren: sudo $0" >&2
    exit 1
fi

PW_FILE="/run/reszii/ssh-password"
mkdir -p /run/reszii
chmod 0700 /run/reszii

if [[ -n "${1:-}" ]]; then
    PASSWORD="$1"
elif [[ -s "${PW_FILE}" ]]; then
    PASSWORD="$(cat "${PW_FILE}")"
else
    # 12 characters without look-alikes (0/O, 1/l/I), easy to type from another machine
    PASSWORD="$(LC_ALL=C tr -dc 'a-hj-km-np-zA-HJ-NP-Z2-9' < /dev/urandom | head -c 12 || true)"
fi
if [[ ${#PASSWORD} -lt 8 ]]; then
    echo "Fehler: SSH-Passwort zu kurz (mindestens 8 Zeichen)." >&2
    exit 1
fi

umask 077
printf '%s\n' "${PASSWORD}" > "${PW_FILE}"
printf 'reszii:%s\n' "${PASSWORD}" | chpasswd

# --no-block: at boot this runs inside reszii-user-init.service, which ssh.service is ordered after
systemctl start --no-block ssh.service

echo "SSH aktiv:  ssh reszii@$(hostname -I 2>/dev/null | awk '{print $1}')"
if [[ -t 1 ]]; then
    echo "Passwort:   ${PASSWORD}   (gilt nur bis zum Neustart)"
else
    # Not a terminal (boot service, pipe): keep the secret out of the journal
    echo "Passwort:   sudo cat ${PW_FILE}"
fi
