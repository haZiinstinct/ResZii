# Reproducible Debian live-build container for building AI-Cilla V1 ISO on Linux / WSL2 / Docker Desktop
FROM debian:bookworm

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    live-build \
    debootstrap \
    squashfs-tools \
    xorriso \
    isolinux \
    syslinux-common \
    grub-pc-bin \
    grub-efi-amd64-bin \
    grub-efi-amd64-signed \
    shim-signed \
    mtools \
    dosfstools \
    cpio \
    gzip \
    xz-utils \
    file \
    openssl \
    rsync \
    ca-certificates \
    curl \
    zstd \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
ENTRYPOINT ["/workspace/build.sh"]
