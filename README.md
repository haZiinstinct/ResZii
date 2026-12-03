<div align="center">

<img src="docs/banner.svg" alt="ResZii — Linux-Live-Rettung, Backup & Klonen vom USB-Stick" width="100%">

# ResZii

**Linux-Live-Rettungs-, Backup- und Klon-System vom USB-Stick.**
Vom Stick booten, Festplatten sichern, Systeme wiederherstellen, Bootloader reparieren — 100 % offline nutzbar oder optional mit **Claude Code CLI** & **Antigravity CLI** direkt im Terminal.

[![CI](https://github.com/haZiinstinct/ResZii/actions/workflows/ci-and-iso.yml/badge.svg)](https://github.com/haZiinstinct/ResZii/actions/workflows/ci-and-iso.yml)
![Version](https://img.shields.io/badge/Version-1.1.0-00d4ff?labelColor=0a0a0f&style=flat-square)
![Basis](https://img.shields.io/badge/Debian-Bookworm%20x64-00d4ff?labelColor=0a0a0f&style=flat-square)
![Boot](https://img.shields.io/badge/Boot-UEFI%20Secure%20Boot%20%7C%20BIOS%20%7C%20Ventoy-00d4ff?labelColor=0a0a0f&style=flat-square)
![Lizenz](https://img.shields.io/badge/Lizenz-MIT-00d4ff?labelColor=0a0a0f&style=flat-square)

[Loslegen](#-loslegen) · [Funktionen](#-funktionen) · [Oberfläche](#️-oberfläche) · [Desktop & KI](#-desktop--ki-werkzeuge) · [Sicherheit](#-sicherheit--datenintegrität) · [Grenzen](#-bekannte-grenzen) · [Aufbau](#-aufbau) · [Entwicklung](#-entwicklung--iso-build)

</div>

---

ResZii gehört zur haZii-Toolfamilie (**WinZii** · **DoZii** · **VoZii** · **ResZii**). Es kombiniert die Zuverlässigkeit von **Clonezilla / Partclone** und **rsync** mit einem vertrauten dunklen Windows-ähnlichen Rettungs-Desktop, einer integrierten **Befehls-Bibliothek** und nativer KI-Unterstützung über **Claude Code CLI (`claude`)** und **Google Antigravity CLI (`agy`)** — komplett ohne Node.js-Ballast in einer kompakten **~1,2 GB Live-ISO**.

Alles Essenzielle funktioniert **100 % offline ohne Login**. Wenn Internet über WLAN, LAN oder Smartphone-USB-Tethering anliegt, meldest du dich in 15 Sekunden direkt per Browser in deinem normalen **Claude-Account** (Pro/Max Abo, ohne API-Guthaben) oder **Google-Account** an.

---

## ✨ Funktionen

| Bereich | Was es tut |
| --- | --- |
| **Dashboard** | Boot-Modus (`toram`, LUKS-Persistenz, Safe Graphics), CPU, RAM, ZRAM-Status, erkannte Datenträger, lokale IP und tatsächlicher SSH-Zustand, Safety-Gate-Status und 1-Klick-Schnellstart — alles auf einen Blick. |
| **Datei-Sync (`rsync`)** | Fehlertolerante inkrementelle Snapshots (`--link-dest`), Pflicht-Dry-Run vor Schreibzugriff, Resume abgebrochener `.inprogress`-Sicherungen, Prüfsummenmodus und automatische Kompatibilität für **FAT32/exFAT** (`--modify-window=2 --no-perms --no-links`) sowie **NTFS/SMB**. |
| **System-Image (Clonezilla)** | 100 % `ocs-sr`-kompatible Disk- und Partitions-Images (`savedisk`, `saveparts`, `restoredisk`, `clone`) mit Zstd/Gzip/XZ, automatischer Image-Verifikation (`chkimg`), strengem Restore-Pre-Flight (kein ungeprüftes Überschreiben, vorhandene Images werden nie ersetzt, `restoreparts` lässt die Partitionstabelle unangetastet) und Block-Rescue-Modus für defekte Sektoren. |
| **Image-Explorer** | Bindet Partclone-Partitionen aus bestehenden Clonezilla-Images **read-only** ein, um einzelne Dateien ohne komplettes Zurückspielen herauszukopieren — inkl. Fallback für Windows-NTFS im Ruhezustand. |
| **Systemrettung** | Ein-Klick-**GRUB2-Boot-Reparatur** für UEFI (inkl. `/sys/firmware/efi/efivars` Bind-Mount) und Legacy BIOS — ein **separates `/boot`** wird automatisch aus der `fstab` des Zielsystems erkannt oder von Hand angegeben —, **Windows-/Linux-Passwort-Reset** (`chntpw` mit automatischer `SAM.reszii.bak`-Sicherung & Fast-Startup-Schutz), Datenrettung (`ddrescue` mit Mapfile, `TestDisk`/`PhotoRec`) und sicheres Löschen (`nwipe`). |
| **Hardware & SMART** | Auswertung von SATA-, USB- und NVMe-Gesundheitswerten (`smartctl`, `nvme-cli`), Temperatur, defekten Sektoren, Verschleiß und Kernel-I/O-Fehlern (`dmesg`). |
| **Befehls-Bibliothek** | **37 kuratierte Rettungs-, Backup-, Restore-, Netzwerk-, Bluetooth- und KI-Befehle** mit deutschen Erklärungen, Parameter-Aufschlüsselung und Risiko-Badges (`READ-ONLY` / `SCHREIBEND` / `DESTRUKTIV`) — in der GUI (*Kopieren* oder *Sicher ins Terminal übernehmen* ohne Auto-Ausführung) und im Terminal über `hilfe` / `reszii-help`. |
| **Rescue-Terminal** | Eingebettete Shell mit echtem TTY (Job-Kontrolle, Strg+C/Strg+D, Verlauf mit Pfeiltasten). Vollbild-Programme wie `claude`, `agy`, `clonezilla`, `htop` oder `nmtui` öffnen sich automatisch in einem eigenen Terminalfenster. |
| **Claude CLI & Antigravity CLI** | Offizielle native Linux-Binaries **`claude`** (`cc`) und **`agy`** (`ag`) vorinstalliert (0 MB Node.js). Beide sind ab Start mit dem **ResZii MCP-Server (`reszii-mcp`)** verbunden und laufen über deinen normalen Claude- bzw. Google-Account — inkl. `AI Commander` in ResZii Studio. |
| **Desktop, WLAN, LAN & Bluetooth** | Dunkler Windows-ähnlicher Desktop mit eigenem 1920×1080 Wallpaper, unterer Taskleiste, **PCManFM Datei-Explorer** (USB, SMB/Windows-Freigaben, SFTP), **Chromium** (+ **Claude & Gemini Web-App**), **GParted**, **Clonezilla Native**, **Mousepad**, **LXRandR**, **Screenshot**, haZii-Dotfiles-Terminal (**Starship** Catppuccin Mocha + Nerd Font) sowie umfassender **WLAN-, LAN- & Smartphone-USB-Tethering**-Unterstützung (`wireless-regdb`, `rfkill`, `usbmuxd`, `nm-applet`, `nmtui`) und **Bluetooth** für Mäuse und Tastaturen (`blueman`, `bluetoothctl`). |

---

## 🖼️ Oberfläche

Dunkles Design im einheitlichen haZii-Stil (`#0A0A0F` · `#06060A` · `#12121A` · `#00D4FF`) mit gebündelten `Inter`- & `JetBrains Mono`-Schriften, klappbarer `// KONSOLE`, Schnellsuche (**Strg+K**) und globalem **Testmodus (Dry-Run)** in der Fußzeile, der auch Rettungs- und KI-Aktionen nur simuliert. Pre-Flight-Prüfungen und Dry-Runs laufen im Hintergrund, das Fenster bleibt bedienbar.

<div align="center">
  <img src="docs/screenshot-dashboard.png" alt="ResZii Studio — Dashboard mit Live-Systemstatus, RAM/ZRAM-Telemetrie und Konsole" width="100%">
  <br>
  <sub><b>ResZii Studio Dashboard.</b> Live-Systemstatus, erkannte Datenträger, RAM/ZRAM-Telemetrie, Claude-Account-Status und mitlaufende Konsole.</sub>
</div>

<br>

<div align="center">
  <img src="docs/screenshot-clonezilla.png" alt="ResZii Studio — Clonezilla & Partclone System-Image" width="49%">
  &nbsp;
  <img src="docs/screenshot-library.png" alt="ResZii Studio — Durchsuchbare Befehls-Bibliothek mit Risiko-Badges" width="49%">
  <br>
  <sub><b>Links:</b> Clonezilla-/Partclone-Engine mit Laufwerkstabelle &amp; Image-Explorer. &nbsp;·&nbsp; <b>Rechts:</b> Integrierte Befehls-Bibliothek mit Suche, Erklärungen &amp; sicherer Terminal-Übernahme.</sub>
</div>

<br>

<div align="center">
  <img src="docs/screenshot-terminal.png" alt="ResZii Studio — Rescue-Terminal mit echtem TTY und Job-Kontrolle" width="100%">
  <br>
  <sub><b>Rescue-Terminal.</b> Eingebettete Shell mit echtem TTY und Job-Kontrolle; Vollbild-Programme starten über die Schnellknöpfe im eigenen Fenster.</sub>
</div>

<br>

Acht Arbeitsbereiche in fünf Gruppen, jederzeit erreichbar über die Seitenleiste oder **Strg+K**:

```text
// ÜBERSICHT     Dashboard · Hardware & SMART
// SICHERUNG     Datei-Sync (rsync) · System-Image (Clonezilla)
// INTELLIGENZ   AI Commander (Claude-Account oder optional API-Key)
// RETTUNG       Systemrettung (GRUB/EFI · Passwort-Reset · ddrescue · nwipe)
// WERKZEUG      Befehls-Bibliothek · Terminal
```

---

## 🖥️ Desktop & KI-Werkzeuge

Nach dem Booten in die Standard-Session (**ResZii Desktop**) stehen wie bei Rescuezilla alle wichtigen Werkzeuge direkt auf dem Desktop, im Startmenü und in der Taskleiste bereit:

- **Desktop-Icons:** `ResZii Studio` · `Claude Rescue CLI` · `Antigravity CLI (agy)` · `Clonezilla Native` · `GParted` · `Datei-Explorer` · `Chromium Browser` · `Claude Web-App` · `Gemini Web-App` · `Mousepad` · `Terminal` · `Bluetooth` *(eingesteckte USB-Laufwerke erscheinen auf dem Desktop, werden aber erst beim Anklicken eingehängt — nie automatisch)*.
- **Taskleiste & Startmenü:** Netzwerk-/WLAN-Tray (`nm-applet`), Bluetooth-Tray (`blueman-applet`), `Befehls-Hilfe`, `Bildschirm & Auflösung (LXRandR)`, `Screenshot`, `Netzwerk & WLAN`, Neustarten & Herunterfahren.
- **Terminal-Optik (`haZiinstinct/dotfiles`):** `xfce4-terminal` in Catppuccin Mocha, `JetBrainsMono Nerd Font`, `Starship` Powerline-Prompt, `eza`, `bat`, `fzf`, `zoxide`, `ripgrep`, plus die Kurz-Aliase `cc` (`claude`), `ag` (`agy`), `hilfe` (`reszii-help`) und `disks`.
- **Netzwerk & Internet out-of-the-box:** Intel-, Realtek-, Atheros-, Broadcom- & MediaTek-Firmware, `wireless-regdb` (5/6 GHz & Wi-Fi 6/6E), automatisches `rfkill unblock` für WLAN und Bluetooth, `NetworkManager` ohne `ifupdown`-Konflikt sowie **iPhone- & Android-USB-Tethering** (`usbmuxd`).

---

## 🚀 Loslegen

### 1. Bootbaren USB-Stick erstellen

- **Ventoy (empfohlen):** `reszii-1.1.0-amd64.iso` einfach direkt auf den Ventoy-Stick kopieren — fertig (`loopback.cfg` ist enthalten).
- **Rufus (Windows):** ISO auswählen und im **DD-Abbild-Modus** schreiben.
- **balenaEtcher / `dd` (Linux/macOS):** ISO direkt auf das USB-Blockgerät schreiben.

Prüfsumme vor dem Schreiben abgleichen:

```powershell
# Windows (PowerShell):
Get-FileHash .\reszii-1.1.0-amd64.iso -Algorithm SHA256
```

Der Wert muss mit der Datei `reszii-1.1.0-amd64.iso.sha256` aus dem Release übereinstimmen.

### 2. Boot-Modi im Startmenü (UEFI & Legacy BIOS)

| Boot-Eintrag | Einsatz |
| --- | --- |
| **ResZii Standard** | Normaler Live-Start ab ~2 GB RAM. |
| **ResZii To RAM (`toram`)** | Lädt das gesamte System in den Arbeitsspeicher (~4 GB RAM empfohlen) — **der USB-Stick wird automatisch ausgehängt und kann abgezogen werden** (z. B. um den Port für eine Backup-Platte freizugeben). |
| **ResZii Persistence (LUKS)** | Nutzt eine verschlüsselte LUKS-Persistenz-Partition auf dem Stick (WLAN-Profile, SSH-Keys, gekoppelte Bluetooth-Geräte & das ResZii-Profil bleiben über Neustarts gespeichert; Claude-/Google-CLI-Logins liegen im RAM und müssen nach einem Neustart erneuert werden). |
| **ResZii Safe Graphics (`nomodeset`)** | Fallback bei widerspenstigen Grafikkarten. |

### 3. LightDM-Sessions beim Anmelden

Benutzer: `reszii` (1-Klick-Login ohne Passwort in LightDM). **SSH ist standardmäßig aus** und es gibt kein festes Passwort: Die Rescue-Shell-Session, der Boot-Parameter `reszii.ssh` oder `sudo reszii-ssh-enable.sh` starten den Server mit einem Zufallspasswort, das nur bis zum Neustart gilt.

**Bluetooth** (Mäuse, Tastaturen) ist aktiv: im Desktop über das Bluetooth-Symbol in der Taskleiste koppeln, im Terminal mit `bluetoothctl`.

1. **ResZii Desktop (Standard)** — vollständiger dunkler Desktop + `ResZii Studio` Autostart.
2. **Clonezilla Native** — direkt ins originale Vollbild-Clonezilla (`sudo clonezilla`).
3. **ResZii Rescue Shell** — Vollbild-Terminal mit `tmux`, `claude`, `agy`, `reszii-cli`, `hilfe` & SSH-Server (startet in dieser Session automatisch; das Zufallspasswort zeigt `sudo cat /run/reszii/ssh-password`).

---

## 🛡️ Sicherheit & Datenintegrität

Ein Rettungssystem, das Partitionen schreibt oder zurückspielt, darf keine stillen Fehler machen:

- **Pre-Flight-Sperren:** Blockiert identische/überlappende Geräte (`/dev/sda` vs. `/dev/sda1`), Selbst-Imaging auf die Quelldisk, schreibgeschützte Ziele, `rsync`-Rekursion und destruktive Zugriffe auf den aktiven Live-USB-Stick (außer bei `toram`).
- **Kryptografisches Safety-Gate:** Jede schreibende Aktion erfordert eine explizite Freigabe mit Gerätemodell, Seriennummer, Größe und Befehls-Vorschau; destruktive Aktionen verlangen eine doppelte Bestätigung. Freigaben sind einmalig, verfallen nach 15 Minuten, und direkt vor der Ausführung werden Seriennummer, Größe und Mount-Zustand der Zielgeräte erneut geprüft (Schutz vor vertauschten `/dev/sdX` nach USB-Umstecken).
- **Sauberer Abbruch:** Abbrechen und Timeouts beenden den gesamten Prozessbaum, nicht nur das Startprogramm.
- **KI mit Leitplanken:** Tool-Argumente der KI werden strikt validiert; schreibende MCP-Tools liefern nur eine Vorschau, ausgeführt wird erst nach deiner Freigabe.
- **Netzwerk zurückhaltend:** SSH ist aus, es gibt kein festes Passwort, und der Dateimanager hängt nichts automatisch ein.
- **Nachvollziehbarer Build:** Zusatz-Downloads (Starship, Nerd Font) sind auf feste Versionen mit SHA-256 gepinnt, GitHub Actions auf Commit-SHAs.
- **Verifizierte Backups & Restores:** Clonezilla-Images werden standardmäßig nach dem Sichern geprüft (`chkimg`), und vor jedem Restore prüft Clonezilla die Image-Integrität (kein `-scr`).
- **USB- & Windows-Sicherheit:** `FAT_SAFE_FLAGS` für FAT32/exFAT, automatisches `SAM.reszii.bak` vor `chntpw`, Ablehnung von Windows-Fast-Startup-Read-Only-Mounts, `noswap` (fremder Disk-Swap wird niemals angerührt) und `os.sync()` nach jedem abgeschlossenen Job.
- **100 % offline & keine Telemetrie:** Einzelheiten in [SECURITY.md](SECURITY.md).

> **Ohne Gewähr.** Block-Operationen, Partitionierung und Bootloader-Reparaturen greifen tief in Datenträger ein. Vor jedem Restore oder Klonvorgang Gerät, Modell und Seriennummer prüfen — und wichtige Daten immer zuerst auf ein separates Medium sichern.

---

## ⚠️ Bekannte Grenzen

Ehrlich dokumentiert statt verschwiegen:

| Bereich | Stand |
| --- | --- |
| **Hardware-Abdeckung** | End-to-End verifiziert in **QEMU** mit 16 Prüfschritten (UEFI OVMF → Shim → GRUB2, `toram`, alle Rettungs-Binaries, Qt6 Studio, Live-`rsync`, Live-`partclone` und `ocs-sr` inkl. Zurückspielen, SSH-Opt-in, Terminal-TTY). Echte Laptop-Tests mit exotischen RAID-Controllern, Intel VMD/RST oder proprietären NVIDIA-GPUs stehen je nach Gerät an — bei Grafikproblemen hilft der Boot-Eintrag **Safe Graphics (`nomodeset`)**. |
| **Bluetooth** | Mit v1.1.0 auf echter Hardware bestätigt (Kopplung funktioniert). Der automatische QEMU-Test kann das mangels Adapter nicht abdecken; bei exotischen Bluetooth-Chips kann Firmware fehlen. |
| **Firmware-Auswahl** | Für eine schlanke ISO ist gezielt Firmware für gängige Laptops, Desktops und Server-Netzwerkkarten enthalten (Intel, Realtek, Atheros, Broadcom, MediaTek, AMD-Grafik, bnx2/bnx2x, QLogic). Exotische Geräte (z. B. Netronome-Karten, alte Intel-`ipw2x00`-WLAN-Chips) bringen keine Firmware mit. |
| **Bootloader-Reparatur** | Mit Fake-Befehlen und in der Planung getestet; die Reparatur eines real installierten Systems mit separatem `/boot` ist noch nicht auf echter Hardware bestätigt. |
| **Eingebettetes Terminal** | Zeilenbasiert (`TERM=dumb`, schlichter Prompt). Programme mit Cursor-Steuerung laufen deshalb im eigenen Terminalfenster. |
| **BitLocker (Windows)** | BitLocker-verschlüsselte Windows-Partitionen können nicht ohne Wiederherstellungsschlüssel gelesen oder mit `chntpw` bearbeitet werden (`dislocker` / BitLocker-Entsperrung ist für eine spätere Version geplant). |
| **Windows Schnellstart / Ruhezustand** | Wenn Windows nicht vollständig heruntergefahren wurde, lässt Linux NTFS bewusst nur schreibgeschützt (`ro`) zu — Lesen & Sichern funktioniert, Schreiben / `chntpw` wird sicher blockiert. |
| **KI-Nutzung & Account** | `claude` und `agy` benötigen Internet und eine Anmeldung im jeweiligen Claude- bzw. Google-Account. Im reinen RAM-Modus (`toram`) gilt der Login bis zum Neustart; dauerhaft bleibt er nur mit LUKS-Persistenz. |
| **Lokale Größe im RAM** | Für `toram` (USB-Stick abziehbar) werden mindestens **4 GB RAM** empfohlen (bei 4 GB stehen dank Zstd-19 und ZRAM ~1,9 GiB freier RAM + ~1,9 GiB ZRAM-Swap bereit). Ab 2 GB RAM startet der Standard-Modus problemlos. |

---

## 🛠️ Aufbau

```text
ResZii/
├─ reszii-core/       Zentrale Engine (rsync, Clonezilla/Partclone, ImageExplorer, PreFlight, SafetyGate, SMART, Boot, Befehls-Bibliothek)
├─ reszii-auth/       Claude-Account- & optionales API-Profil, 0600-Profilspeicher (Schutz durch LUKS-Persistenz), reszii-login
├─ reszii-llm/        Schlanke Claude-Provider-Schicht (ClaudeCLIProvider + optional AnthropicProvider — kein OpenAI-/Ollama-Ballast)
├─ reszii-agent/      MCP-Tool-Registry, RescueAgent, stdio MCP-Server (reszii-mcp) & Terminal-CLI (reszii-cli)
├─ reszii-gui/        ResZii Studio (Python 3 + PySide6 / Qt6) inkl. gebündelter Inter & JetBrains Mono OFL-Schriften
├─ iso-build/         Debian Bookworm live-build Konfiguration (GRUB2/ISOLINUX/Ventoy, LightDM, Desktop, Dotfiles, Hooks, QEMU-Testsuite)
├─ docs/              Banner-SVG und echte Screenshots für dieses README
├─ tests/             Unit-, Parser-, Pre-Flight-, SafetyGate-, Engine-, Befehls-Bibliothek- & ISO-Konfigurationstests
├─ build.sh           Reproduzierbarer ISO-Builder (nativ Linux oder --docker)
└─ run-qemu.sh        QEMU/KVM Test-Harness (UEFI OVMF & Legacy BIOS + virtuelle Testplatten)
```

Weitere Architekturdetails stehen in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## 🧪 Entwicklung & ISO-Build

```bash
# 1. Entwicklung & Tests lokal
pip install pytest ruff pydantic cryptography anthropic
pip install --no-deps -e ./reszii-core -e ./reszii-auth -e ./reszii-llm -e ./reszii-agent
pytest -v
ruff check .

# 2. Hybride, Ventoy-kompatible ISO bauen (nativ Linux oder plattformübergreifend via Docker)
sudo ./build.sh
# oder mit Docker (Windows / macOS / Linux):
./build.sh --docker

# 3. Gebaute ISO in QEMU testen (UEFI + 2 virtuelle Test-Disks)
./run-qemu.sh --ram 4G
# Legacy BIOS testen:
./run-qemu.sh --bios --ram 2G

# 4. Automatischer Live-Test (bootet die ISO in QEMU und prüft 16 Schritte im laufenden System)
docker run --rm --privileged -v "$PWD:/workspace:ro" debian:bookworm \
    bash /workspace/iso-build/test-qemu-live.sh
```

Die fertige ISO liegt unter `iso-build/out/` samt `.sha256`. Ist die vorige ISO noch in einer VM oder in Rufus geöffnet, speichert `build.sh` den neuen Build unter einem Namen mit Zeitstempel.

Hinweise für Beiträge stehen in [CONTRIBUTING.md](CONTRIBUTING.md), Änderungen in [CHANGELOG.md](CHANGELOG.md).

---

## 📄 Lizenz

**ResZii** steht unter der **MIT-Lizenz** — siehe [LICENSE](LICENSE).

**Gebündelte Schriften:** [Inter](https://github.com/rsms/inter) und [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) unter `reszii-gui/reszii_gui/assets/fonts/` stehen unter der **SIL Open Font License 1.1** (`OFL-Inter.txt` & `OFL-JetBrainsMono.txt`). Die Live-ISO bündelt reguläre Debian-Bookworm-Pakete sowie offizielle CLI-Binaries gemäß deren jeweiligen Lizenzen.

---

<div align="center">

Gebaut von haZii · `// code:` [**haZii.org**](https://hazii.org)

</div>
