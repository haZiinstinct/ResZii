# AI-Cilla (V1) – Architektur & Referenzanalyse (Rescuezilla)

Dieses Dokument fasst die systematische Analyse der aktuellen **Rescuezilla**-Codebasis (`./reference/rescuezilla`) zusammen und leitet daraus die modulare System-, Engine-, KI- und ISO-Architektur für **AI-Cilla V1** ab.

---

## 1. Erkenntnisse aus der Rescuezilla-Analyse (`./reference/rescuezilla`)

### 1.1 Build-Pipeline & ISO-Struktur
* **Bootstrap & Chroot**: Rescuezilla nutzt eine zweistufige `debootstrap`-Pipeline (`src/scripts/build.sh`, `chroot-steps-part-1.sh`, `chroot-steps-part-2.sh`) auf Ubuntu-/Casper-Basis. Die Root-Partition wird via `mksquashfs -comp zstd -b 1M -Xcompression-level 19` (bzw. Level 1 für Debug-Builds) komprimiert.
* **Hybrider Bootloader (UEFI Secure Boot + Legacy BIOS + Ventoy)**:
  * UEFI Secure Boot wird über `shim-signed` (`BOOTx64.EFI`) + `grub-efi-amd64-signed` (`grubx64.efi`) in einem 6-MiB-FAT16-Image (`boot/esp.img`, gepackt per `mcopy`) realisiert.
  * `EFI/.../grub.cfg` lokalisiert das ISO per Volume-Label (`search --set root --label ...`) und lädt `/boot/grub/grub.cfg`.
  * `boot/grub/loopback.cfg` (`source /boot/grub/grub.cfg`) + `iso-scan/filename=${iso_path}` ermöglichen direktes ISO-Booting (Ventoy, GRUB-Loopback).
  * Legacy BIOS + El Torito werden über `grub-mkimage --format i386-pc-eltorito` und einen zweistufigen `xorrisofs`-Lauf (`--grub2-mbr`, `-eltorito-boot`, `--efi-boot`, `-efi-boot-part --efi-boot-image`) erzeugt.
* **Live-System-Härtung (unbedingt übernehmen)**:
  * **Kein Festplatten-Swap**: `src/livecd/chroot/etc/rc.local` führt `swapoff --all` aus, damit defekte/forensische Datenträger niemals beschrieben werden. *(AI-Cilla ergänzt dies gezielt um `zram` im RAM, ohne jemals Disk-Swap zu aktivieren.)*
  * **Sicheres Aushängen bei `toram`**: Im `toram`-Modus bleibt häufig `/isodevice` bzw. `/run/live/medium` gemountet. Rescuezilla hängt dies nach dem Boot aus (`umount -lrf /isodevice`). AI-Cilla implementiert dafür einen sauberen `systemd`-Oneshot-Dienst (`aicilla-toram-unmount.service`), der `/proc/cmdline` auf `toram` prüft und das USB-Medium sicher aushängt.
  * **Laptop-Deckel & Systemd-Timeouts**: `HandleLidSwitch=ignore` in `/etc/systemd/logind.conf` verhindert Abbrüche bei geschlossenen Laptops; `DefaultTimeoutStartSec=10s`/`DefaultTimeoutStopSec=10s` verkürzen Boot-/Shutdown-Zeiten; `systemd-timesyncd` wird maskiert, damit die Hardware-Uhr bei forensischen/Windows-Rettungen nicht unbemerkt verändert wird.
  * **Netzwerk & Polkit**: Eine leere `/etc/NetworkManager/conf.d/10-globally-managed-devices.conf` stellt sicher, dass NetworkManager alle Schnittstellen verwaltet; Polkit-JS-Regeln (`/usr/share/polkit-1/rules.d/60-*.rules`) erlauben lokalen Live-Benutzern das Starten privilegierter Rettungstools.
* **Abgrenzung zu AI-Cilla**:
  * Rescuezilla erzwingt Autologin in Openbox (`lightdm.conf`: `autologin-user=ubuntu`). AI-Cilla nutzt **Debian `live-build`** mit **LightDM Multi-Session-Auswahl** (`AI-Cilla Desktop`, `Clonezilla Native`, `AI-Cilla Rescue Shell`) sowie expliziten Boot-Modi (**Standard**, **To RAM (`toram`)**, **Persistence (`LUKS` + `persistence.conf`)**, **Safe Graphics (`nomodeset`)**).
  * Rescuezilla enthält Firefox + dutzende Sprachpakete (~1,5+ GB). AI-Cilla verzichtet auf unnötige Browser-Locale-Pakete und lokale LLM-Gewichte, um trotz PySide6 + vollständiger Recovery-Suite kompakt bei ~1,2–1,6 GB zu bleiben.

### 1.2 Backend, Clonezilla-Anbindung & Progress-Parsing
* **Geräte-Erkennung (`drive_query.py`, `parser/lsblk.py`)**:
  * Rescuezilla kombiniert `lsblk -o KNAME,NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT,MODEL,SERIAL --paths --bytes --json [--merge]`, `blkid`, `parted -s <dev> unit B print`, `sfdisk --dump <dev>` und `os-prober` zu einem einheitlichen `CombinedDriveState`.
  * **Wichtig**: Alle Subprozess-Aufrufe laufen mit `LC_ALL=C`, damit Regex-Parser unabhängig von der Systemsprache deterministisch bleiben.
* **Clonezilla-Kompatibilität (`parser/clonezilla_image.py`, `backup_manager.py`)**:
  * Ein gültiges Clonezilla-Image-Verzeichnis (`ocs`-Format) enthält: `clonezilla-img`, `disk`, `parts`, `dev-fs.list`, `blkid.list`, `<dev>-pt.parted`, `<dev>-pt.parted.compact`, `<dev>-pt.sf`, `<dev>-mbr`, bei GPT `<dev>-gpt-1st`, `<dev>-gpt-2nd`, `<dev>-gpt.gdisk`, `<dev>-gpt.sgdisk`, bei MBR `<dev>-hidden-data-after-mbr`, bei UEFI `efi-nvram.dat`, sowie LVM-/RAID-/Swap-Metadaten (`lvm_vg_dev.list`, `lvm_logv.list`, `swappt-*.info`, `mdstat.txt`).
  * Partition-Images folgen dem Schema `<part>.<fs>-ptcl-img.<comp>.aa` (gesplittet in 4-GB-Segmente per `split --suffix-length=2 --bytes=4GB`, komprimiert mit `zstd`, `pigz`/`gzip` oder unkomprimiert).
* **Partclone-Progress-Parsing (`parser/partclone.py`)**:
  * Partclone schreibt Fortschritt ca. alle 3 Sekunden auf `stderr`:
    * `Elapsed: HH:MM:SS, Remaining: HH:MM:SS, Completed:  77.58%,   2.57MB/min,`
    * `current block: 121264, total block: 240127, Complete: 100.00%`
  * Gesamtfortschritt wird nach Partitionsgröße gewichtet (`cumulative_bytes + current_partition_bytes * fraction`).
* **Image-Explorer (`image_explorer_manager.py`)**:
  * Mountet gesplittete, komprimierte Partclone-Images read-only über `nbdkit` + `partclone-nbd` (mit Hinweis, dass `zstd`/unkomprimiert/xz deutlich performanter im Random-Access sind als `gzip`).
  * AI-Cilla unterstützt sowohl die NBD-Kette (`nbdkit` + `partclone-nbd`) als auch einen fehlertoleranten Fallback via `partclone.restore -C -s - -O <raw.img>` + `losetup`/`mount -o loop,ro`.
* **Erkannte Schwächen in Rescuezilla (die AI-Cilla behebt)**:
  * Starke Kopplung zwischen GTK-UI (`GLib.idle_add`, `Gtk.ListStore`) und Backend-Managern (`BackupManager`, `DriveQuery`, `ImageExplorerManager`) erschwert CLI-, Test- und KI-Integration.
  * Kein nativer `ocs-sr`-Wrapper (für Spezialfälle verweist Rescuezilla selbst auf manuelles `clonezilla` im Terminal).
  * Keine `rsync`-Datei-Sync-/Snapshot-Engine und kein zentrales Safety-Gate für programmatische/KI-gesteuerte Schreiboperationen.

### 1.3 UI/UX-Workflow & Sicherheitsmechanismen
* **Bewährte Muster (übernommen)**:
  * Klare Aufgabentrennung (`Backup`, `Restore`, `Verify`, `Clone`, `Image Explorer`) mit geführter Schrittfolge (`wizard_state.py`).
  * Anzeige eindeutiger Geräte-Identifikatoren (`Device`, `Model`, `Serial`, `Capacity`, `UUID`, Partitionen) und Ausblendung von Loop-/NBD-Geräten im Standardmodus.
  * Automatische Prüfung „Quelle größer als Ziel“ vor Restore/Clone (`last_image_partition_final_byte > destination_capacity_bytes`).
  * Verbindlicher Bestätigungsdialog (`AreYouSureModalPopup`) vor jedem destruktiven Schreibvorgang mit expliziter Nennung des Ziels.
* **Gezielte Erweiterungen in AI-Cilla**:
  * **Dual-Mode Backup & Sync**: Direkter Umschalter zwischen **System-Image (Clonezilla/Partclone)** und **Datei-Sync (`rsync` inkrementell mit `--link-dest`)** inkl. verpflichtender **Dry-Run-Vorschau**.
  * **AI Rescue Commander**: Natürlichsprachliche Steuerung aller Diagnose-, `rsync`-, Clonezilla- und Rettungs-Tools mit sichtbarer **Safety-Gate-Freigabekarte** (1-Klick-Freigabe in der GUI, `[J/n]` im Terminal).
  * **Systemrettungs-Suite**: 1-Klick GRUB/EFI-Reparatur, Windows/Linux-Passwort-Reset (`chntpw`/`passwd`), SMART/NVMe-Health-Dashboard, GParted-Starter, Sicheres Löschen (`nwipe`).
  * **Integriertes Terminal**: Direktes Ausführen von `clonezilla`, `rsync`, `aicilla-cli` und Shell-Befehlen innerhalb von AI-Cilla Studio.

---

## 2. Zielarchitektur von AI-Cilla (V1)

```mermaid
flowchart TB
    subgraph Presentation["Benutzeroberflächen & Sessions"]
        GUI["aicilla-gui (PySide6 / Qt6)\nBackup&Sync | AI Commander | Rescue | Terminal"]
        CLI["aicilla-cli / aicilla-login\n(Rescue Shell & SSH)"]
        CZTUI["Clonezilla Native Session\n(sudo clonezilla TUI)"]
    end

    subgraph Intelligence["KI & Auth Layer"]
        AGENT["aicilla-agent\nMCP-kompatible Tool-Registry & Safety Gate"]
        LLM["aicilla-llm\nLLMProvider: Anthropic / OpenAI-Compat / (Ollama)"]
        AUTH["aicilla-auth\nKey-Speicher, OAuth-Flow, LUKS-Persistenz"]
    end

    subgraph Engine["Zentrale Core-Engine (UI-unabhängig)"]
        CORE["aicilla-core"]
        RSYNC["RsyncEngine\nDry-Run, --link-dest, --partial, --checksum"]
        CLONE["ClonezillaEngine\nocs-sr, partclone, Image-Explorer, Verify"]
        STORAGE["StorageInspector & Health\nlsblk -J, blkid, smartctl, nvme, efibootmgr"]
        PREFLIGHT["PreFlight & SafetyGate\nPlatzprüfung, RO-Mount, Geräte-Fingerprint"]
        RESCUE["RescueTools\nGRUB/EFI, chntpw/passwd, ddrescue, nwipe, Mounts"]
    end

    subgraph OS["AI-Cilla Live OS (Debian live-build x86_64)"]
        BOOT["GRUB2 / ISOLINUX\nStandard | toram | LUKS-Persistence | nomodeset"]
        DM["LightDM Multi-Session\nDesktop | Clonezilla | Rescue Shell"]
        SYS["zram-tools | toram-unmount | swapoff(disk) | SSH"]
    end

    GUI --> CORE
    GUI --> AGENT
    GUI --> AUTH
    CLI --> CORE
    CLI --> AGENT
    CLI --> AUTH
    AGENT --> LLM
    AGENT --> CORE
    CORE --> RSYNC
    CORE --> CLONE
    CORE --> STORAGE
    CORE --> PREFLIGHT
    CORE --> RESCUE
    OS -.-> Presentation
```

---

## 3. Modulstruktur des Repositories

| Verzeichnis | Verantwortung |
| :--- | :--- |
| `/aicilla-core` | UI-unabhängige Python-Engine: `StorageInspector`, `HealthInspector`, `BootInspector`, `PreFlightChecker`, `SafetyGate`, `RsyncEngine`, `ClonezillaEngine` (`ocs-sr` + `partclone` + Image-Explorer), `MountManager`, `RescueToolkit`, einheitliche Progress-/Event-Modelle. |
| `/aicilla-auth` | Optionale Authentifizierung & Persistenz: Verschlüsselter Credential-Store (Fernet/Keyring + Persistenz-Pfad-Erkennung), Anthropic API-Key & Claude CLI OAuth-Flow, OpenAI-kompatible Provider-Konfiguration, CLI `aicilla-login` und Skip/Offline-Modus. |
| `/aicilla-llm` | Abstrakte `LLMProvider`-Schnittstelle (`complete`, `stream`, Tool-Calling-Protokoll), `AnthropicProvider`, `OpenAICompatibleProvider` (OpenAI, OpenRouter, Custom Base URL) und vorbereiteter `OllamaProvider`-Stub für lokale LLMs. |
| `/aicilla-agent` | MCP-kompatible Tool-Registry (`ToolSpec`, `MCPToolServer`, JSON-Schema-Definitionen), strikte Trennung in **Read-Only Diagnose** (automatisch) und **Write/Action** (erzwungener `SafetyGate`-Freigabe-Token), `RescueAgent` Orchestrator + `aicilla-cli`. |
| `/aicilla-gui` | **AI-Cilla Studio** in Python 3 + **PySide6 (Qt6)**: Optionaler Login-Dialog (überspringbar), 4 Hauptbereiche (Backup & Sync Assistent mit Clonezilla/rsync-Umschalter + Dry-Run, AI Rescue Commander mit Safety-Gate-Freigabekarten, Systemrettung & Health-Dashboard, Integriertes Terminal). |
| `/iso-build` | Reproduzierbare Debian `live-build`-Konfiguration: GRUB2/ISOLINUX Boot-Menü (`Standard`, `toram`, `persistence` mit LUKS, `nomodeset`), Ventoy-kompatible `loopback.cfg`, LightDM Multi-Session-Login, `zram-tools`, `aicilla-toram-unmount.service`, vollständige Paketliste, `build.sh` und `run-qemu.sh`. |
| `/tests` | Umfassende `pytest`-Testsuite für Parser (`lsblk`, `partclone`, `rsync --info=progress2`, `rsync --dry-run --stats`, Clonezilla-Metadaten), Pre-Flight-Checks, Safety-Gate-Erzwingung, Auth-Store, LLM-Provider-Mocking und MCP-Agent-Workflows. |

---

## 4. Sicherheits- & Zuverlässigkeitsprinzipien

1. **100 % Offline- und manuelle Bedienbarkeit**: Keine Funktion von `aicilla-core`, `aicilla-gui`, `aicilla-cli` oder Clonezilla Native setzt Login, API-Key oder Internetverbindung voraus.
2. **Deterministisches Parsing (`LC_ALL=C`)**: Alle Systemkommandos (`lsblk`, `blkid`, `partclone`, `ocs-sr`, `rsync`, `smartctl`, `efibootmgr`, `parted`, `sfdisk`) werden mit erzwungener `C`-Locale ausgeführt.
3. **Obligatorische Pre-Flight-Checks**:
   * **Speicherplatz**: Vergleich des freien Zielspeichers (mit Sicherheitsmarge) gegen Dry-Run-Transfervolumen (`rsync`) bzw. belegte Partitionsblöcke (`partclone`).
   * **Mount- & FS-Integrität**: Quellpartitionen werden bei Backups nach Möglichkeit `read-only` eingebunden; gemountete Zielpartitionen werden vor Block-Writes sicher erkannt und blockiert/ausgehängt.
   * **Eindeutige Geräte-Identifikation**: Jede Bestätigung zeigt `Device` (`/dev/...`), `Model`, `Serial`, `Capacity` und `UUID`.
4. **Zweistufiges Safety Gate (GUI, CLI & KI)**:
   * Read-Only-Tools (`inspect_storage`, `check_health`, `inspect_boot`) laufen ohne Rückfrage.
   * Alle schreibenden/destruktiven Tools (`run_rsync_backup`, `run_clonezilla_job`, `repair_bootloader`, `manage_partitions`, `recover_data`, `mount_targets`) erzeugen zunächst einen `ActionPlan` inkl. Pre-Flight-Ergebnis und erfordern eine explizite Freigabe (GUI-Button / CLI `[J/n]`), bevor der Befehl ausgeführt wird.
