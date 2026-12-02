#!/bin/bash
# ResZii V1 – QEMU/KVM Test Harness
# Boots the built ResZii ISO with UEFI (OVMF) or Legacy BIOS + virtual test drives
# to verify Standard Boot, To-RAM (toram), LUKS Persistence, rsync, and Clonezilla.
#
# Usage:
#   ./run-qemu.sh [path/to/reszii.iso] [--bios] [--ram 4G] [--with-persistence]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TEST_DIR="${SCRIPT_DIR}/iso-build/qemu-test"
ISO_PATH=""
BOOT_MODE="uefi"
RAM_SIZE="4G"
CPU_CORES="2"
WITH_PERSISTENCE=0
SSH_PORT="2222"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --bios)
            BOOT_MODE="bios"
            shift
            ;;
        --uefi)
            BOOT_MODE="uefi"
            shift
            ;;
        --ram)
            RAM_SIZE="$2"
            shift 2
            ;;
        --cpus)
            CPU_CORES="$2"
            shift 2
            ;;
        --with-persistence)
            WITH_PERSISTENCE=1
            shift
            ;;
        --ssh-port)
            SSH_PORT="$2"
            shift 2
            ;;
        -h|--help)
            echo "Verwendung: $0 [ISO-PFAD] [--uefi|--bios] [--ram 4G] [--cpus 2] [--with-persistence] [--ssh-port 2222]"
            exit 0
            ;;
        *)
            ISO_PATH="$1"
            shift
            ;;
    esac
done

if [[ -z "${ISO_PATH}" ]]; then
    ISO_PATH="$(find "${SCRIPT_DIR}/iso-build/out" -maxdepth 1 -name "reszii-*.iso" 2>/dev/null | sort -r | head -n 1 || true)"
fi

if [[ -z "${ISO_PATH}" || ! -f "${ISO_PATH}" ]]; then
    echo "Fehler: Keine ISO-Datei gefunden. Bitte zuerst './build.sh' ausführen oder ISO-Pfad übergeben." >&2
    exit 1
fi

if ! command -v qemu-system-x86_64 >/dev/null 2>&1; then
    echo "Fehler: qemu-system-x86_64 nicht installiert (z. B. 'sudo apt install qemu-system-x86 ovmf')." >&2
    exit 1
fi

mkdir -p "${TEST_DIR}"

# Create two virtual test disks (Source 8G + Backup/Clone Target 12G) for testing rsync & Clonezilla
SRC_DISK="${TEST_DIR}/test-source-8g.qcow2"
DST_DISK="${TEST_DIR}/test-target-12g.qcow2"
PERSIST_DISK="${TEST_DIR}/test-persistence-2g.qcow2"

if [[ ! -f "${SRC_DISK}" ]]; then
    echo "[QEMU] Erstelle virtuelles Quell-Laufwerk (8 GB): ${SRC_DISK}"
    qemu-img create -f qcow2 "${SRC_DISK}" 8G >/dev/null
fi
if [[ ! -f "${DST_DISK}" ]]; then
    echo "[QEMU] Erstelle virtuelles Ziel-Laufwerk (12 GB): ${DST_DISK}"
    qemu-img create -f qcow2 "${DST_DISK}" 12G >/dev/null
fi

QEMU_ARGS=(
    -name "ResZii V1 Test VM (${BOOT_MODE^^} ${RAM_SIZE})"
    -machine q35
    -m "${RAM_SIZE}"
    -smp "${CPU_CORES}"
    -boot menu=on,order=d
    -cdrom "${ISO_PATH}"
    -drive "file=${SRC_DISK},if=virtio,format=qcow2,cache=writeback"
    -drive "file=${DST_DISK},if=virtio,format=qcow2,cache=writeback"
    -netdev "user,id=net0,hostfwd=tcp::${SSH_PORT}-:22"
    -device "virtio-net-pci,netdev=net0"
    -vga virtio
    -display default,show-cursor=on
    -usb
    -device usb-tablet
)

if [[ "${WITH_PERSISTENCE}" == "1" ]]; then
    if [[ ! -f "${PERSIST_DISK}" ]]; then
        echo "[QEMU] Erstelle virtuelles Persistenz-Laufwerk (2 GB): ${PERSIST_DISK}"
        qemu-img create -f qcow2 "${PERSIST_DISK}" 2G >/dev/null
    fi
    QEMU_ARGS+=(-drive "file=${PERSIST_DISK},if=virtio,format=qcow2")
fi

# Enable KVM hardware acceleration if available
if [[ -r /dev/kvm && -w /dev/kvm ]]; then
    QEMU_ARGS+=(-enable-kvm -cpu host)
else
    echo "[QEMU] Hinweis: /dev/kvm nicht verfügbar – nutze TCG Software-Emulation."
    QEMU_ARGS+=(-cpu qemu64)
fi

# Locate OVMF UEFI firmware when running in UEFI mode
if [[ "${BOOT_MODE}" == "uefi" ]]; then
    OVMF_CODE=""
    for candidate in \
        /usr/share/OVMF/OVMF_CODE_4M.secboot.fd \
        /usr/share/OVMF/OVMF_CODE_4M.fd \
        /usr/share/OVMF/OVMF_CODE.fd \
        /usr/share/edk2/ovmf/OVMF_CODE.fd \
        /usr/share/qemu/OVMF.fd; do
        if [[ -f "$candidate" ]]; then
            OVMF_CODE="$candidate"
            break
        fi
    done

    if [[ -z "${OVMF_CODE}" ]]; then
        echo "Warnung: Keine OVMF UEFI-Firmware gefunden (installiere 'ovmf'). Wechsle auf Legacy BIOS." >&2
    else
        OVMF_VARS="${TEST_DIR}/OVMF_VARS.fd"
        if [[ ! -f "${OVMF_VARS}" ]]; then
            for vars_src in \
                /usr/share/OVMF/OVMF_VARS_4M.fd \
                /usr/share/OVMF/OVMF_VARS.fd \
                /usr/share/edk2/ovmf/OVMF_VARS.fd; do
                if [[ -f "$vars_src" ]]; then
                    cp "$vars_src" "${OVMF_VARS}"
                    break
                fi
            done
        fi
        echo "[QEMU] UEFI-Firmware: ${OVMF_CODE}"
        QEMU_ARGS+=(-drive "if=pflash,format=raw,readonly=on,file=${OVMF_CODE}")
        if [[ -f "${OVMF_VARS}" ]]; then
            QEMU_ARGS+=(-drive "if=pflash,format=raw,file=${OVMF_VARS}")
        fi
    fi
fi

echo "================================================================"
echo "  Starte ResZii in QEMU (${BOOT_MODE^^} | RAM: ${RAM_SIZE})"
echo "  ISO:         ${ISO_PATH}"
echo "  Test-Disks:  /dev/vda (8 GB Quelle), /dev/vdb (12 GB Ziel)"
echo "  SSH-Forward: ssh -p ${SSH_PORT} reszii@localhost"
echo "               SSH ist standardmaessig aus: Rescue-Shell-Session waehlen oder im Gast"
echo "               'sudo reszii-ssh-enable.sh' ausfuehren (zeigt das Zufallspasswort)."
echo "================================================================"

exec qemu-system-x86_64 "${QEMU_ARGS[@]}"
