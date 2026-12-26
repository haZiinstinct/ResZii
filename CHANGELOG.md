# Changelog

Alle nennenswerten Änderungen an **ResZii** werden in dieser Datei dokumentiert.

## [1.1.1] – 2026-12-26

### Geändert
- ResZii Studio und das Live-System verweisen auf die neue Adresse **hazii.de**.
- Neu gebautes ISO mit den aktuellen Paketständen und Sicherheitsupdates von Debian Bookworm.

## [1.1.0] – 2026-12-03 – Audit & Härtung

### Neu
- **Bluetooth** für Mäuse und Tastaturen: `bluez`, `blueman` (Tray-Symbol im Desktop), `bluez-firmware`, Dienst aktiv, Adapter wird beim Boot entsperrt, Kopplungen bleiben mit LUKS-Persistenz erhalten.
- Boot-Parameter `reszii.ssh` und Skript `reszii-ssh-enable.sh`.
- Bootloader-Reparatur hängt ein **separates `/boot`** ein (Feld in der Oberfläche oder automatisch aus der `fstab` des Zielsystems, nur vom freigegebenen Datenträger).
- Rescue-Terminal mit steuerndem TTY (Job-Kontrolle, Strg+C/Strg+D, Verlauf mit Pfeiltasten, passende Fensterbreite); Vollbild-Programme wie `claude`, `agy` oder `clonezilla` öffnen sich in einem eigenen Terminalfenster.

### Sicherheit
- **SSH ist standardmäßig aus**, das feste Passwort `reszii` entfällt (Zufallspasswort pro Boot).
- Safety Gate: Pläne verfallen nach 15 Minuten; direkt vor der Ausführung werden Seriennummer, Größe und Mount-Zustand der Zielgeräte erneut geprüft.
- Abbruch und Timeout beenden den gesamten Prozessbaum (vorher lief z. B. `partclone` hinter `ocs-sr` weiter).
- Tool-Argumente der KI werden strikt validiert; schreibende MCP-Tools liefern nur eine Vorschau.
- API-Modus nutzt das offizielle `anthropic` SDK; der Key geht nur über HTTPS und nie über die Kommandozeile.
- Dateimanager hängt Datenträger nicht mehr automatisch ein.
- Build: Starship und JetBrainsMono Nerd Font sind auf feste Versionen mit SHA-256 gepinnt, kein `curl | bash` mehr, GitHub Actions auf Commit-SHAs gepinnt.

### Schlanker
- Nur noch gezielt ausgewählte Firmware statt aller Firmware-Pakete (u. a. ohne NVIDIA-GSP, Netronome, Qualcomm-SoC, Sound-DSP); Doku, Manpages und fremde Sprachdateien werden aus dem Image entfernt.

### Behoben
- **GParted und Bluetooth-Einstellungen fragten nach einem Root-Passwort, das es nicht gibt:** `polkitd` konnte sein Regelverzeichnis nicht lesen und lud deshalb gar keine Regeln. Die Rechte werden beim Build korrigiert, der Live-Test meldet sich dafür in die Desktop-Sitzung an und prüft es.
- Clonezilla Disk-zu-Disk-Klon nutzte `-t` (bedeutet `--no-restore-mbr`) statt `-d` für das Ziel.
- `restoreparts` schreibt die Partitionstabelle nicht mehr neu (`-k`); bestehende Images werden nicht überschrieben.
- Eingehängte Datenträger ohne Partitionstabelle sowie LUKS/LVM auf einer Zielpartition wurden vom Pre-Flight nicht erkannt.
- `fsck`/`mkfs` wurden nach 5 Minuten abgebrochen.
- ResZii Studio: Pre-Flight und Dry-Run für rsync/Clonezilla blockieren das Fenster nicht mehr.
- ResZii Studio: Beenden während eines laufenden Jobs fragt nach; Testmodus gilt jetzt auch für Rettungs- und KI-Aktionen.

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
