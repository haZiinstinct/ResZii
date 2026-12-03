"""Validation tests for ISO live-build config, boot modes, LightDM sessions, hardening, and GUI AST syntax."""

from __future__ import annotations

import ast
import re
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_required_iso_packages_and_firmware_present() -> None:
    pkg_file = REPO_ROOT / "iso-build/config/package-lists/reszii.list.chroot"
    pkgs = {
        line.strip()
        for line in pkg_file.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    required = {
        "clonezilla",
        "partclone",
        "fsarchiver",
        "rsync",
        "rclone",
        "borgbackup",
        "zstd",
        "pigz",
        "gparted",
        "parted",
        "gdisk",
        "dosfstools",
        "ntfs-3g",
        "btrfs-progs",
        "xfsprogs",
        "e2fsprogs",
        "lvm2",
        "mdadm",
        "cryptsetup",
        "cryptsetup-initramfs",
        "gddrescue",
        "testdisk",
        "smartmontools",
        "nvme-cli",
        "efibootmgr",
        "grub-efi-amd64-bin",
        "grub-pc-bin",
        "os-prober",
        "chntpw",
        "nwipe",
        "zram-tools",
        "network-manager",
        "openssh-server",
        "cifs-utils",
        "nfs-common",
        "sshfs",
        "wireguard-tools",
        "openvpn",
        "shim-signed",
        "grub-efi-amd64-signed",
        # Critical laptop firmware & locale support from audit
        "firmware-iwlwifi",
        "firmware-realtek",
        "firmware-brcm80211",
        "firmware-amd-graphics",
        "firmware-misc-nonfree",
        "locales",
        "keyboard-configuration",
        "user-setup",
        "live-tools",
        # ResZii desktop, browser, Wi-Fi/tethering & haZii dotfiles terminal helpers
        "wireless-regdb",
        "iw",
        "rfkill",
        "ethtool",
        "usbmuxd",
        "chromium",
        "gvfs",
        "gvfs-backends",
        "mousepad",
        "lxrandr",
        "xfce4-screenshooter",
        "p7zip-full",
        "bat",
        "fzf",
        "zoxide",
        "exa",
        "ripgrep",
    }
    missing = required - pkgs
    assert not missing, f"Fehlende Pflichtpakete: {missing}"


def test_boot_menus_and_binary_hook_have_all_four_modes() -> None:
    for rel in [
        "iso-build/config/bootloaders/syslinux_common/live.cfg.in",
        "iso-build/config/hooks/normal/0200-reszii-boot-menus.hook.binary",
    ]:
        content = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "toram" in content, rel
        assert "persistence" in content, rel
        assert "persistence-encryption=luks" in content, rel
        assert "nomodeset" in content, rel

    # The GRUB menu (UEFI, BIOS loopback, Ventoy) has one source: the binary hook writes boot/grub/grub.cfg
    assert not (REPO_ROOT / "iso-build/config/bootloaders/grub-pc").exists()
    assert not (REPO_ROOT / "iso-build/config/bootloaders/grub-efi").exists()

    iso_tpl = (REPO_ROOT / "iso-build/config/bootloaders/syslinux_common/live.cfg.in").read_text(encoding="utf-8")
    assert "@LINUX@" in iso_tpl
    assert "@INITRD@" in iso_tpl
    assert not (REPO_ROOT / "iso-build/config/bootloaders/isolinux/live.cfg").exists()

    loopback = (REPO_ROOT / "iso-build/config/includes.binary/boot/grub/loopback.cfg").read_text(encoding="utf-8")
    assert "grub.cfg" in loopback


def test_lightdm_three_sessions_and_pam_hardening() -> None:
    xsessions = REPO_ROOT / "iso-build/config/includes.chroot/usr/share/xsessions"
    bins = REPO_ROOT / "iso-build/config/includes.chroot/usr/local/bin"

    for session_name, bin_name in [
        ("reszii-desktop.desktop", "reszii-session-desktop"),
        ("reszii-clonezilla.desktop", "reszii-session-clonezilla"),
        ("reszii-rescue-shell.desktop", "reszii-session-rescue-shell"),
    ]:
        desktop = xsessions / session_name
        launcher = bins / bin_name
        assert desktop.is_file(), f"Session fehlt: {desktop}"
        assert launcher.is_file(), f"Launcher fehlt: {launcher}"
        assert bin_name in desktop.read_text(encoding="utf-8")

    # Audit regression guards
    assert "xhost +SI:localuser:root" in (bins / "reszii-session-desktop").read_text(encoding="utf-8")
    assert "--disable-server" in (bins / "reszii-session-clonezilla").read_text(encoding="utf-8")
    assert "--disable-server" in (bins / "reszii-session-rescue-shell").read_text(encoding="utf-8")
    assert (REPO_ROOT / "iso-build/config/includes.chroot/usr/share/applications/reszii-studio.desktop").is_file()
    assert (REPO_ROOT / "iso-build/config/includes.chroot/lib/live/config/0035-reszii-user-setup").is_file()

    hook = (REPO_ROOT / "iso-build/config/hooks/live/0100-install-reszii.hook.chroot").read_text(encoding="utf-8")
    assert "pam_succeed_if.so user ingroup nopasswdlogin" in hook

    build_sh = (REPO_ROOT / "build.sh").read_text(encoding="utf-8")
    assert "/usr/share/live/build/bootloaders/*" in build_sh
    assert "xorriso -indev" in build_sh


def test_ssh_is_opt_in_without_fixed_password() -> None:
    chroot = REPO_ROOT / "iso-build/config/includes.chroot"
    hook = (REPO_ROOT / "iso-build/config/hooks/live/0100-install-reszii.hook.chroot").read_text(encoding="utf-8")
    assert "systemctl enable ssh" not in hook
    assert "systemctl disable ssh.service" in hook

    scripts = [
        chroot / "usr/local/sbin/reszii-user-init.sh",
        chroot / "lib/live/config/0035-reszii-user-setup",
        chroot / "usr/local/bin/reszii-session-rescue-shell",
        REPO_ROOT / "run-qemu.sh",
        REPO_ROOT / "iso-build/test-qemu-live.sh",
        REPO_ROOT / "README.md",
    ]
    for path in scripts:
        text = path.read_text(encoding="utf-8")
        assert "reszii:reszii\" | chpasswd" not in text, path
        assert "Passwort: reszii" not in text, path
        assert "sshpass -p reszii" not in text, path

    enable = (chroot / "usr/local/sbin/reszii-ssh-enable.sh").read_text(encoding="utf-8")
    assert "/dev/urandom" in enable
    assert "--no-block" in enable  # called from a unit that ssh.service is ordered after
    assert "reszii-ssh-enable.sh" in (chroot / "usr/local/bin/reszii-session-rescue-shell").read_text(encoding="utf-8")

    sudoers = (chroot / "etc/sudoers.d/90-reszii-live").read_text(encoding="utf-8").strip().splitlines()
    assert sudoers == ["reszii ALL=(ALL:ALL) NOPASSWD: ALL"]


def test_bluetooth_and_no_automount() -> None:
    chroot = REPO_ROOT / "iso-build/config/includes.chroot"
    pkgs = (REPO_ROOT / "iso-build/config/package-lists/reszii.list.chroot").read_text(encoding="utf-8").split()
    for pkg in ("bluez", "blueman", "bluez-firmware"):
        assert pkg in pkgs
    hook = (REPO_ROOT / "iso-build/config/hooks/live/0100-install-reszii.hook.chroot").read_text(encoding="utf-8")
    assert "systemctl enable bluetooth.service" in hook
    assert "rfkill unblock bluetooth" in (chroot / "usr/local/sbin/reszii-user-init.sh").read_text(encoding="utf-8")
    assert "blueman-applet" in (chroot / "usr/local/bin/reszii-session-desktop").read_text(encoding="utf-8")
    assert "org.blueman." in (chroot / "usr/share/polkit-1/rules.d/60-reszii.rules").read_text(encoding="utf-8")
    assert "/var/lib/bluetooth" in (chroot / "usr/local/sbin/reszii-setup-persistence.sh").read_text(encoding="utf-8")

    pcmanfm = (chroot / "etc/skel/.config/pcmanfm/reszii/pcmanfm.conf").read_text(encoding="utf-8")
    for setting in ("mount_on_startup=0", "mount_removable=0", "autorun=0"):
        assert setting in pcmanfm

    workflow = (REPO_ROOT / ".github/workflows/ci-and-iso.yml").read_text(encoding="utf-8")
    assert "permissions:" in workflow
    assert "contents: read" in workflow


def test_all_python_files_parse_cleanly() -> None:
    py_files = [
        p
        for p in REPO_ROOT.rglob("*.py")
        if "reference" not in p.parts and ".venv" not in p.parts
    ]
    assert len(py_files) >= 20
    for path in py_files:
        source = path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(path))


def test_hazii_gui_theme_tokens_and_bundled_ofl_fonts() -> None:
    fonts_dir = REPO_ROOT / "reszii-gui/reszii_gui/assets/fonts"
    expected_fonts = {
        "Inter-Regular.ttf",
        "Inter-Bold.ttf",
        "JetBrainsMono-Regular.ttf",
        "JetBrainsMono-Bold.ttf",
        "OFL-Inter.txt",
        "OFL-JetBrainsMono.txt",
    }
    present = {p.name for p in fonts_dir.iterdir()} if fonts_dir.is_dir() else set()
    assert not (expected_fonts - present), f"Fehlende gebündelte OFL-Schriften: {expected_fonts - present}"

    pyproject = (REPO_ROOT / "reszii-gui/pyproject.toml").read_text(encoding="utf-8")
    assert "assets/fonts/*.ttf" in pyproject

    theme_src = (REPO_ROOT / "reszii-gui/reszii_gui/theme.py").read_text(encoding="utf-8")
    for token in ("#0A0A0F", "#06060A", "#12121A", "#00D4FF", "#59636F"):
        assert token in theme_src

    mw_src = (REPO_ROOT / "reszii-gui/reszii_gui/main_window.py").read_text(encoding="utf-8")
    assert "CommandPaletteDialog" in mw_src
    assert "CollapsibleConsole" in mw_src
    assert "DashboardView" in mw_src
    assert "hazii.org" in mw_src
    assert "ResZii" in mw_src


def test_reszii_desktop_wallpaper_claude_cli_and_dotfiles_present() -> None:
    chroot = REPO_ROOT / "iso-build/config/includes.chroot"
    required_files = [
        chroot / "usr/share/backgrounds/reszii-wallpaper.png",
        chroot / "usr/local/bin/reszii-claude-statusline",
        chroot / "usr/share/applications/reszii-claude-cli.desktop",
        chroot / "usr/share/applications/reszii-agy-cli.desktop",
        chroot / "usr/share/applications/reszii-clonezilla.desktop",
        chroot / "usr/share/applications/reszii-help.desktop",
        chroot / "usr/share/applications/reszii-claude-web.desktop",
        chroot / "usr/share/applications/reszii-gemini-web.desktop",
        chroot / "usr/share/applications/reszii-browser.desktop",
        chroot / "usr/share/applications/reszii-explorer.desktop",
        REPO_ROOT / "docs/banner.svg",
        REPO_ROOT / "LICENSE",
        chroot / "etc/skel/.bashrc",
        chroot / "etc/skel/.config/starship.toml",
        chroot / "etc/skel/.config/xfce4/terminal/terminalrc",
        chroot / "etc/skel/.config/gtk-3.0/settings.ini",
        chroot / "etc/skel/.config/pcmanfm/reszii/desktop-items-0.conf",
        chroot / "etc/skel/.config/lxpanel/reszii/panels/panel",
        chroot / "etc/skel/.claude/settings.json",
        chroot / "etc/skel/.claude.json",
        chroot / "etc/skel/CLAUDE.md",
        chroot / "etc/skel/.gemini/config/mcp_config.json",
        chroot / "etc/skel/GEMINI.md",
    ]
    for path in required_files:
        assert path.is_file(), f"ResZii Desktop-/Dotfiles-Datei fehlt: {path}"

    hook = (REPO_ROOT / "iso-build/config/hooks/live/0100-install-reszii.hook.chroot").read_text(encoding="utf-8")
    assert "claude.ai/install.sh" in hook
    assert "antigravity.google/cli/install.sh" in hook
    assert "starship/starship/releases/download/${STARSHIP_VERSION}" in hook
    # no piping of downloads into a shell, pinned third-party artefacts are checksum-verified
    assert not re.search(r"\|\s*(ba)?sh\b", hook)
    assert "releases/latest" not in hook
    # polkitd must be able to read the rules directory again after includes were copied as root
    assert "chown --reference=/etc/polkit-1/rules.d /usr/share/polkit-1/rules.d" in hook
    assert hook.count("fetch_verified") >= 3
    assert "JetBrainsMono.tar.xz" in hook

    # Confirm docs/banner.svg parses as valid XML for GitHub rendering
    ET.fromstring((REPO_ROOT / "docs/banner.svg").read_text(encoding="utf-8"))

    # Confirm OpenAI & Ollama bloat providers were cleanly removed
    assert not (REPO_ROOT / "reszii-llm/reszii_llm/openai_provider.py").exists()
    assert not (REPO_ROOT / "reszii-llm/reszii_llm/ollama_provider.py").exists()

    desktop_sess = (chroot / "usr/local/bin/reszii-session-desktop").read_text(encoding="utf-8")
    assert "pcmanfm --desktop --profile reszii" in desktop_sess
    assert "lxpanel --profile reszii" in desktop_sess
