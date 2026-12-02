# Changelog

Alle nennenswerten Änderungen an **ResZii** werden in dieser Datei dokumentiert.

## [1.0.0] – 2026-12-02

### Neu
- **Reproduzierbare Debian Bookworm x86_64 Hybrid-ISO** (UEFI inkl. Secure Boot, Legacy BIOS & Ventoy `loopback.cfg`, Zstd-19 SquashFS, ~1,5 GB).
- **4 Boot-Modi:** Standard, `To RAM (toram)` inkl. automatischem Auswerfen des Live-USB-Sticks (`reszii-toram-unmount.service`), `LUKS-Persistenz` und `Safe Graphics (nomodeset)`.
- **3 LightDM-Sessions:** ResZii Desktop (Standard), Clonezilla Native (`sudo clonezilla`) und ResZii Rescue Shell (`tmux` + `claude` + `agy` + SSH).
- **ResZii Studio (Qt6 / PySide6)** im einheitlichen haZii-Designsystem (`WinZii` · `DoZii` · `VoZii` · `ResZii`) mit gebündelten OFL-Schriften (`Inter`, `JetBrains Mono`), klappbarer `// KONSOLE`, Schnellsuche (`Strg+K`) und globalem Testmodus (Dry-Run).
- **Gehärtete Backup- & Restore-Engine:**
  - `rsync`-Snapshots (`--link-dest`), automatische Anpassung für FAT32/exFAT (`--modify-window=2 --no-perms --no-links`) & NTFS/SMB, Resume abgebrochener `.inprogress`-Snapshots, Pflicht-Dry-Run und `os.sync()`.
  - 100 % `ocs-sr`-kompatible Clonezilla-/Partclone-Engine mit Standard-Verifikation (`chkimg`), strengem Restore-Pre-Flight (ohne `-scr`), schreibgeschütztem **Image-Explorer** (inkl. NTFS-Ruhezustands-Fallback) und `os.sync()`.
  - Pre-Flight-Schutz gegen Parent/Child-Kollisionen, Selbst-Imaging auf Quelldisks, Read-Only-Ziele und destruktive Eingriffe auf das aktive Live-USB-Medium.
  - Systemrettung: UEFI-GRUB-Reparatur mit `/sys/firmware/efi/efivars` Bind-Mount, Windows-Passwort-Reset mit automatischer `SAM.reszii.bak`-Sicherung und Fast-Startup-Schutz.
- **Befehls-Bibliothek (`reszii-help` / `hilfe` & GUI-Ansicht):** 35 kuratierte Rettungs-, Backup-, Restore-, Netzwerk- und KI-Befehle mit deutschen Erklärungen, Risiko-Badges und sicherer Terminal-Übernahme (ohne Auto-Ausführung).
- **Native KI-Rettungs-CLIs (ohne Node.js):**
  - **Claude Code CLI (`claude` / `cc`)** mit normalem Claude-Account-Login (`claude auth login`), vorverdrahtetem `reszii-mcp`, `~/CLAUDE.md` & Catppuccin-Statuszeile — auch direkt im ResZii Studio AI Commander nutzbar.
  - **Google Antigravity CLI (`agy` / `ag`)** mit Google-Account-Login, vorverdrahtetem `reszii-mcp` (`~/.gemini/config/mcp_config.json`) & `~/GEMINI.md`.
- **Dunkler Windows-ähnlicher Live-Desktop:** Eigenes 1920×1080 ResZii-Wallpaper, untere Taskleiste (`lxpanel`), `PCManFM` Datei-Explorer (USB, SMB, SFTP), `Chromium` (inkl. Claude & Gemini Web-App), `GParted`, `Clonezilla Native`, `Mousepad`, `LXRandR`, `Screenshot`, haZii-Dotfiles-Terminal (`Starship` Catppuccin Mocha + JetBrainsMono Nerd Font + `eza`/`bat`/`fzf`/`zoxide`).
- **Vollständige Netzwerk- & Hardware-Ausstattung:** Intel/Realtek/Atheros/Broadcom/MediaTek WLAN- & LAN-Firmware, `wireless-regdb`, `iw`, `rfkill` (automatisches Entsperren beim Boot), `ethtool`, `usbmuxd` (iPhone-/Android-USB-Tethering), `NetworkManager` mit Polkit-Freigaben und `nmtui`.
