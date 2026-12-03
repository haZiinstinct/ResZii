#!/bin/bash
# ResZii V1 – Reproducible Hybrid ISO Build Script (Debian Bookworm live-build)
# Generates a Ventoy-compatible, UEFI (incl. Secure Boot) + Legacy BIOS hybrid .iso image.
#
# Usage:
#   sudo ./build.sh                     # Native Linux build (Debian/Ubuntu with live-build)
#   ./build.sh --docker                 # Build inside Docker container (Linux/WSL2/Windows Docker Desktop)
#   DEBIAN_RELEASE=bookworm FAST_BUILD=1 sudo ./build.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ISO_BUILD_DIR="${SCRIPT_DIR}/iso-build"
if [[ -n "${WORK_DIR:-}" ]]; then
    WORK_DIR="${WORK_DIR}"
elif [[ -f "/.dockerenv" ]]; then
    # Use native Linux container filesystem (avoids Windows NTFS/9p mknod, chmod & symlink issues)
    WORK_DIR="/tmp/reszii-lb-work"
else
    WORK_DIR="${ISO_BUILD_DIR}/work"
fi
OUT_DIR="${ISO_BUILD_DIR}/out"

DEBIAN_RELEASE="${DEBIAN_RELEASE:-bookworm}"
ARCH="${ARCH:-amd64}"
VERSION="${VERSION:-1.1.0}"
FAST_BUILD="${FAST_BUILD:-0}"
ISO_NAME="reszii-${VERSION}-${ARCH}.iso"

if [[ "${1:-}" == "--docker" ]]; then
    shift
    echo "[ResZii] Baue Builder-Docker-Image..."
    docker build -f "${ISO_BUILD_DIR}/Dockerfile.builder" -t reszii-builder:latest "${ISO_BUILD_DIR}"
    echo "[ResZii] Starte privilegierten live-build Container..."
    # MSYS_NO_PATHCONV: Git Bash on Windows would rewrite the container path "/workspace" to C:/Program Files/Git/...
    MSYS_NO_PATHCONV=1 docker run --rm --privileged \
        -v "${SCRIPT_DIR}:/workspace" \
        -e "DEBIAN_RELEASE=${DEBIAN_RELEASE}" \
        -e "ARCH=${ARCH}" \
        -e "VERSION=${VERSION}" \
        -e "FAST_BUILD=${FAST_BUILD}" \
        reszii-builder:latest "$@"
    exit 0
fi

if [[ $EUID -ne 0 ]]; then
    echo "Fehler: build.sh muss als root ausgefuehrt werden (oder nutze './build.sh --docker')." >&2
    exit 1
fi

for req in lb xorriso mksquashfs rsync; do
    if ! command -v "$req" >/dev/null 2>&1; then
        echo "Fehler: Benoetigtes Werkzeug fehlt: $req (installiere live-build, xorriso, squashfs-tools, rsync)" >&2
        exit 1
    fi
done

echo "================================================================"
echo "  ResZii V1 ISO Build (Debian ${DEBIAN_RELEASE} / ${ARCH})"
echo "================================================================"

mkdir -p "${WORK_DIR}" "${OUT_DIR}"
cd "${WORK_DIR}"

# Clean previous build tree while keeping apt cache if present
lb clean --purge || true

SQUASH_LEVEL="19"
if [[ "${FAST_BUILD}" == "1" ]]; then
    echo "[ResZii] FAST_BUILD=1 aktiv: Zstd-Kompressionsstufe 1 fuer schnelle Test-Builds."
    SQUASH_LEVEL="1"
fi
export MKSQUASHFS_OPTIONS="-comp zstd -b 1M -Xcompression-level ${SQUASH_LEVEL}"

lb config \
    --distribution "${DEBIAN_RELEASE}" \
    --architectures "${ARCH}" \
    --archive-areas "main contrib non-free non-free-firmware" \
    --binary-images iso-hybrid \
    --bootloaders "syslinux,grub-efi" \
    --uefi-secure-boot enable \
    --debian-installer none \
    --apt-recommends false \
    --firmware-chroot false \
    --firmware-binary false \
    --iso-application "ResZii V1 Live Rescue" \
    --iso-publisher "haZii.org" \
    --iso-volume "RESZII_LIVE" \
    --bootappend-live "boot=live components noswap locales=de_DE.UTF-8 keyboard-layouts=de username=reszii hostname=reszii" \
    --chroot-filesystem squashfs \
    --chroot-squashfs-compression-type zstd \
    --checksums sha256 \
    --security true \
    --updates true

# CRITICAL: Seed config/bootloaders with full official live-build templates FIRST so isolinux.cfg,
# menu.cfg, vesamenu.c32, and grub-efi support files are all present before overlaying ResZii menus!
mkdir -p "${WORK_DIR}/config/bootloaders"
if [[ -d /usr/share/live/build/bootloaders ]]; then
    cp -a /usr/share/live/build/bootloaders/* "${WORK_DIR}/config/bootloaders/"
fi

# Overlay curated ResZii live-build configuration (packages, boot templates, LightDM, systemd, hooks)
rsync -a "${ISO_BUILD_DIR}/config/" "${WORK_DIR}/config/"

# Stage ResZii Python packages into chroot source directory (cleaned up inside 0100-install-reszii.hook.chroot)
SRC_STAGE="${WORK_DIR}/config/includes.chroot/opt/reszii-src"
rm -rf "${SRC_STAGE}"
mkdir -p "${SRC_STAGE}"
for pkg in reszii-core reszii-auth reszii-llm reszii-agent reszii-gui; do
    rsync -a --exclude '__pycache__' --exclude '*.egg-info' --exclude '.pytest_cache' \
        "${SCRIPT_DIR}/${pkg}" "${SRC_STAGE}/"
done

# Ensure Unix executable bits on chroot hooks, binary hooks, and live scripts
chmod +x "${WORK_DIR}/config/hooks/live/"*.hook.chroot
chmod +x "${WORK_DIR}/config/hooks/normal/"*.hook.binary
chmod +x "${WORK_DIR}/config/includes.chroot/usr/local/bin/reszii-session-"*
chmod +x "${WORK_DIR}/config/includes.chroot/usr/local/bin/reszii-claude-statusline"
chmod +x "${WORK_DIR}/config/includes.chroot/usr/local/sbin/reszii-"*.sh
chmod +x "${WORK_DIR}/config/includes.chroot/lib/live/config/0035-reszii-user-setup"

echo "[ResZii] Starte lb build..."
lb build 2>&1 | tee "${OUT_DIR}/build.log"

BUILT_ISO=$(find "${WORK_DIR}" -maxdepth 1 -name "*.iso" | head -n 1)
if [[ -z "${BUILT_ISO}" || ! -f "${BUILT_ISO}" ]]; then
    echo "Fehler: Keine ISO-Datei erzeugt. Pruefe ${OUT_DIR}/build.log" >&2
    exit 1
fi

# An ISO that is still open elsewhere (VM, Rufus, mounted image) cannot be replaced on Windows hosts:
# keep the fresh build under a second name instead of losing a 40-minute build.
if ! mv -f "${BUILT_ISO}" "${OUT_DIR}/${ISO_NAME}"; then
    # CI must never publish under a second name next to a stale artifact
    if [[ -n "${CI:-}" ]]; then
        echo "FEHLER: ${OUT_DIR}/${ISO_NAME} konnte nicht ersetzt werden." >&2
        exit 1
    fi
    LOCKED_NAME="${ISO_NAME}"
    ISO_NAME="reszii-${VERSION}-${ARCH}-$(date +%Y%m%d-%H%M%S).iso"
    echo "WARNUNG: ${OUT_DIR}/${LOCKED_NAME} ist gesperrt (VM/Rufus/eingehaengt?) und VERALTET." >&2
    echo "WARNUNG: Der neue Build liegt unter ${OUT_DIR}/${ISO_NAME} - die alte Datei nicht mehr verwenden." >&2
    mv -f "${BUILT_ISO}" "${OUT_DIR}/${ISO_NAME}"
fi
(cd "${OUT_DIR}" && sha256sum "${ISO_NAME}" > "${ISO_NAME}.sha256")

# Post-build ISO structure sanity verification (UEFI Secure Boot, Legacy BIOS, Ventoy, SquashFS)
echo "[ResZii] Verifiziere ISO-Struktur mit xorriso..."
ISO_LISTING=$(xorriso -indev "${OUT_DIR}/${ISO_NAME}" -find / -maxdepth 4 2>/dev/null || true)
for must_have in \
    "/live/filesystem.squashfs" \
    "/boot/grub/grub.cfg" \
    "/boot/grub/loopback.cfg" \
    "/isolinux/isolinux.cfg"; do
    if ! grep -Fq "${must_have}" <<< "${ISO_LISTING}"; then
        echo "FEHLER: Erwartete Boot-Datei fehlt im ISO: ${must_have}" >&2
        exit 1
    fi
done
if ! grep -Eiq "/efi/boot/bootx64\.efi" <<< "${ISO_LISTING}"; then
    echo "FEHLER: UEFI Bootloader /EFI/boot/bootx64.efi fehlt im ISO!" >&2
    exit 1
fi

ISO_SIZE=$(du -h "${OUT_DIR}/${ISO_NAME}" | cut -f1)
echo "================================================================"
echo "  FERTIG & VERIFIZIERT: ${OUT_DIR}/${ISO_NAME} (${ISO_SIZE})"
echo "  SHA256: $(cat "${OUT_DIR}/${ISO_NAME}.sha256")"
echo "  Testen: ./run-qemu.sh ${OUT_DIR}/${ISO_NAME}"
echo "================================================================"
