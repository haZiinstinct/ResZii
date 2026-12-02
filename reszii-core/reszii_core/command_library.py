"""Curated Rescue Command Library (Single Source of Truth for ResZii Studio GUI & `reszii-help` CLI)."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class CommandEntry:
    id: str
    category: str
    title: str
    command: str
    summary: str
    flags_explained: str
    risk: Literal["readonly", "write", "destructive"]
    tags: tuple[str, ...]


CATEGORIES: tuple[str, ...] = (
    "Datenträger & Diagnose",
    "Backup & Restore (rsync)",
    "Images & Klonen (Clonezilla)",
    "Datenrettung (ddrescue & TestDisk)",
    "Mounten, LUKS & Netzwerk",
    "Boot-Reparatur & Passwort",
    "Claude CLI & ResZii",
)

COMMAND_LIBRARY: tuple[CommandEntry, ...] = (
    # --- 1. Datenträger & Diagnose ---
    CommandEntry(
        id="lsblk-full",
        category="Datenträger & Diagnose",
        title="Alle Datenträger, Modelle, Seriennummern & Partitionen anzeigen",
        command="lsblk -o NAME,MODEL,SERIAL,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINT",
        summary="Zeigt alle angeschlossenen SSDs, HDDs und USB-Sticks eindeutig an — immer der erste Schritt vor jedem Backup oder Restore.",
        flags_explained="-o ... wählt die Spalten: Modell & Seriennummer verhindern Verwechslungen zwischen zwei gleich großen Platten.",
        risk="readonly",
        tags=("disk", "festplatte", "partition", "usb", "uuid", "uebersicht", "disks"),
    ),
    CommandEntry(
        id="smartctl-health",
        category="Datenträger & Diagnose",
        title="SMART-Gesundheitszustand & Fehlerwerte einer Festplatte/SSD prüfen",
        command="sudo smartctl -a /dev/sdX",
        summary="Liest Temperatur, defekte Sektoren (Reallocated Sectors), Betriebsstunden und Selbsttest-Status einer SATA-/USB-Platte aus.",
        flags_explained="-a zeigt alle SMART-Attribute und den Gesamtstatus (PASSED / FAILED). Ersetze /dev/sdX durch dein echtes Laufwerk.",
        risk="readonly",
        tags=("smart", "health", "ssd", "hdd", "defekt", "sektoren", "temperatur"),
    ),
    CommandEntry(
        id="nvme-smart",
        category="Datenträger & Diagnose",
        title="NVMe-SSD Verschleiß, Temperatur & Media-Fehler prüfen",
        command="sudo nvme smart-log /dev/nvme0n1",
        summary="Zeigt den offiziellen NVMe-SMART-Bericht inklusive Verschleiß (percentage_used), Medienfehler und kritischen Warnungen.",
        flags_explained="smart-log fragt das NVMe-Controller-Protokoll direkt ab — zuverlässiger als generische Tools.",
        risk="readonly",
        tags=("nvme", "ssd", "wear", "smart", "health"),
    ),
    CommandEntry(
        id="dmesg-io",
        category="Datenträger & Diagnose",
        title="Kernel-Protokoll nach Festplatten- & I/O-Fehlern durchsuchen",
        command="sudo dmesg -T | grep -iE 'i/o error|sector|ata|nvme|blk_update_request' | tail -n 40",
        summary="Deckt versteckte Hardware-Lesefehler, wackelige SATA-/USB-Kabel oder sterbende Sektoren sofort auf.",
        flags_explained="-T zeigt lesbare Uhrzeiten · grep -iE filtert nach typischen Speicher-Fehlermeldungen.",
        risk="readonly",
        tags=("dmesg", "fehler", "error", "io", "kabel", "hardware", "log"),
    ),
    CommandEntry(
        id="df-space",
        category="Datenträger & Diagnose",
        title="Freien Speicherplatz aller eingebundenen Laufwerke prüfen",
        command="df -hT",
        summary="Zeigt Dateisystemtyp (ext4, ntfs, exfat, vfat), Gesamtgröße, belegten und freien Platz aller gemounteten Partitionen.",
        flags_explained="-h lesbare Größen (GB/TB) · -T zeigt den Dateisystemtyp (wichtig für rsync-Kompatibilität).",
        risk="readonly",
        tags=("platz", "speicher", "frei", "df", "dateisystem"),
    ),
    # --- 2. Backup & Restore (rsync) ---
    CommandEntry(
        id="rsync-dryrun",
        category="Backup & Restore (rsync)",
        title="rsync Trockenlauf (Simulation vor dem echten Kopieren)",
        command="sudo rsync -aAXHv --dry-run --stats /mnt/quelle/ /mnt/ziel/",
        summary="Simuliert das Backup ohne ein einziges Byte zu schreiben und berechnet exakt, wie viele Dateien und GB übertragen werden.",
        flags_explained="--dry-run ändert nichts · --stats zeigt Dateianzahl & Transfervolumen · der abschließende '/' kopiert den Inhalt des Ordners.",
        risk="readonly",
        tags=("rsync", "dry-run", "test", "simulation", "backup", "vorschau"),
    ),
    CommandEntry(
        id="rsync-backup-posix",
        category="Backup & Restore (rsync)",
        title="Sicheres Linux-Backup (mit Rechten, ACLs, Symlinks & Fortschritt)",
        command="sudo rsync -aAXHv --info=progress2 --partial --human-readable /mnt/quelle/ /mnt/ziel/ && sync",
        summary="Kopiert Dateien verlustfrei inklusive Berechtigungen, Zeitstempeln, ACLs, Extended Attributes und Hardlinks; 'sync' leert den USB-Schreibcache.",
        flags_explained="-a Archiv · -A ACLs · -X xattrs · -H Hardlinks · --info=progress2 Gesamtfortschritt · --partial behält angefangene Dateien.",
        risk="write",
        tags=("rsync", "backup", "kopieren", "linux", "ext4", "acl"),
    ),
    CommandEntry(
        id="rsync-incremental",
        category="Backup & Restore (rsync)",
        title="Platzsparender inkrementeller Snapshot (--link-dest)",
        command="sudo rsync -aAXHv --info=progress2 --partial --link-dest=/mnt/ziel/latest /mnt/quelle/ /mnt/ziel/2026-12-02/ && sync",
        summary="Unveränderte Dateien werden per Hardlink mit dem letzten Snapshot verknüpft — voller Snapshot-Ordner bei minimalem Speicherbedarf.",
        flags_explained="--link-dest verweist auf den vorherigen fertigen Snapshot (funktioniert auf ext4/btrfs/xfs, nicht auf FAT32/exFAT).",
        risk="write",
        tags=("rsync", "snapshot", "inkrementell", "link-dest", "hardlink"),
    ),
    CommandEntry(
        id="rsync-exfat-windows",
        category="Backup & Restore (rsync)",
        title="Backup auf exFAT / FAT32 USB-Stick oder Windows-Platte",
        command="sudo rsync -rv --times --modify-window=2 --no-perms --no-owner --no-group --no-links --info=progress2 --partial /mnt/quelle/ /mnt/usb_exfat/ && sync",
        summary="Verhindert Exit-Code-23-Fehler beim Sichern auf FAT32/exFAT-Medien, die keine Linux-Rechte oder Symlinks unterstützen.",
        flags_explained="--modify-window=2 gleicht die 2-Sekunden-Zeitauflösung von FAT aus · --no-perms/owner/group/links unterdrückt inkompatible Metadaten.",
        risk="write",
        tags=("rsync", "exfat", "fat32", "usb", "windows", "ntfs", "backup"),
    ),
    CommandEntry(
        id="rsync-resume",
        category="Backup & Restore (rsync)",
        title="Abgebrochenen Transfer sicher fortsetzen & prüfen",
        command="sudo rsync -aAXHv --info=progress2 --partial --append-verify /mnt/quelle/ /mnt/ziel/ && sync",
        summary="Setzt große abgebrochene Dateien exakt an der Abbruchstelle fort und verifiziert die gesamte Datei per Prüfsumme.",
        flags_explained="--append-verify hängt fehlende Bytes an und prüft am Ende die vollständige Checksumme gegen die Quelle.",
        risk="write",
        tags=("rsync", "resume", "fortsetzen", "abgebrochen", "partial"),
    ),
    CommandEntry(
        id="rsync-restore-verify",
        category="Backup & Restore (rsync)",
        title="Rücksicherung (Restore) mit Inhalts-Prüfsumme",
        command="sudo rsync -aAXHv --checksum --info=progress2 /mnt/backup/latest/ /mnt/ziel_wiederherstellung/ && sync",
        summary="Spielt gesicherte Daten zurück und vergleicht jede Datei per Byte-Prüfsumme statt nur nach Größe und Datum.",
        flags_explained="--checksum garantiert 100 % identischen Dateiinhalt beim Zurückspielen (langsamer, aber maximal sicher).",
        risk="write",
        tags=("rsync", "restore", "wiederherstellen", "zurueckholen", "checksum", "verify"),
    ),
    # --- 3. Images & Klonen (Clonezilla / Partclone) ---
    CommandEntry(
        id="clonezilla-tui",
        category="Images & Klonen (Clonezilla)",
        title="Originale interaktive Clonezilla-Oberfläche (TUI) starten",
        command="sudo clonezilla",
        summary="Öffnet den bewährten geführten Clonezilla-Assistenten für Disk-to-Image, Image-to-Disk und Disk-to-Disk-Klonen.",
        flags_explained="Führt alle Schritte dialoggeführt mit doppelter Bestätigung aus — 100 % Original-Clonezilla.",
        risk="write",
        tags=("clonezilla", "tui", "image", "klonen", "backup", "restore"),
    ),
    CommandEntry(
        id="ocs-savedisk",
        category="Images & Klonen (Clonezilla)",
        title="Komplette Festplatte als Zstd-Image sichern & direkt prüfen",
        command="sudo ocs-sr -or /mnt/backup_disk -q2 -j2 -z9p -i 4096 -sfsck -senc -p command savedisk mein-backup-2026 sda",
        summary="Erstellt ein komprimiertes, 100 % Clonezilla-kompatibles Komplett-Image inkl. Partitionstabelle, MBR/GPT und automatischer Prüfbarkeit.",
        flags_explained="-or Ziel-Repo · -q2 Partclone · -j2 versteckte Daten · -z9p Multi-Core Zstd · ohne -scs wird das Image am Ende automatisch geprüft!",
        risk="write",
        tags=("ocs-sr", "clonezilla", "savedisk", "zstd", "image", "backup"),
    ),
    CommandEntry(
        id="ocs-restoredisk",
        category="Images & Klonen (Clonezilla)",
        title="Clonezilla-Image auf Ziel-Festplatte zurückspielen (mit Vorab-Prüfung)",
        command="sudo ocs-sr -or /mnt/backup_disk -g auto -e1 auto -e2 -r -j2 -p command restoredisk mein-backup-2026 sdb",
        summary="Prüft zuerst die Lesbarkeit des Images und stellt danach Partitionstabelle, Daten und Bootloader auf der Zielfestplatte wieder her.",
        flags_explained="ACHTUNG: Überschreibt alle Daten auf sdb! -g auto repariert GRUB · -r passt Dateisystemgrößen an · ohne -scr wird das Image vorher verifiziert.",
        risk="destructive",
        tags=("ocs-sr", "clonezilla", "restoredisk", "restore", "wiederherstellen"),
    ),
    CommandEntry(
        id="partclone-chkimg",
        category="Images & Klonen (Clonezilla)",
        title="Gesichertes Partclone-Image auf Integrität prüfen (Read-Only)",
        command="cat /mnt/backup/mein-img/sda2.ext4-ptcl-img.zst.* | zstd -dc | sudo partclone.chkimg -s -",
        summary="Entpackt den Image-Stream im Arbeitsspeicher und prüft jeden einzelnen Partclone-Block & CRC — ohne etwas zu schreiben.",
        flags_explained="cat fügt gesplittete Teile (.aa, .ab) zusammen · zstd -dc entpackt · partclone.chkimg prüft Metadaten & Checksummen.",
        risk="readonly",
        tags=("partclone", "chkimg", "verify", "pruefen", "integritaet", "image"),
    ),
    CommandEntry(
        id="sfdisk-pt-backup",
        category="Images & Klonen (Clonezilla)",
        title="Partitionstabelle (GPT/MBR) separat als kleine Datei sichern",
        command="sudo sfdisk --dump /dev/sdX > ~/partitionstabelle-sdX.sf && sudo sgdisk --backup=$HOME/gpt-sdX.bin /dev/sdX",
        summary="Sichert die komplette Partitionsstruktur in Sekunden vor riskanten Partitionsänderungen.",
        flags_explained="sfdisk --dump erstellt eine lesbare Textdatei · sgdisk --backup speichert den exakten binären GPT-Header.",
        risk="readonly",
        tags=("partition", "gpt", "mbr", "sfdisk", "sgdisk", "backup"),
    ),
    # --- 4. Datenrettung (ddrescue & TestDisk) ---
    CommandEntry(
        id="ddrescue-pass1",
        category="Datenrettung (ddrescue & TestDisk)",
        title="Sterbende Festplatte retten — Pass 1 (schnell, defekte Sektoren überspringen)",
        command="sudo ddrescue -f -n /dev/sdX /mnt/rettung/platte.img /mnt/rettung/platte.mapfile",
        summary="Rettet zuerst alle noch lesbaren Bereiche so schnell wie möglich, bevor die defekte Platte ganz ausfällt. Das Mapfile merkt sich jeden Sektor!",
        flags_explained="-n kein Aufhalten an defekten Sektoren · mapfile ist PFLICHT für Pass 2 und ermöglicht jederzeitiges Pausieren/Fortsetzen.",
        risk="write",
        tags=("ddrescue", "defekt", "sektoren", "rettung", "klonen", "mapfile"),
    ),
    CommandEntry(
        id="ddrescue-pass2",
        category="Datenrettung (ddrescue & TestDisk)",
        title="Sterbende Festplatte retten — Pass 2 (defekte Sektoren gezielt nachlesen)",
        command="sudo ddrescue -d -f -r3 /dev/sdX /mnt/rettung/platte.img /mnt/rettung/platte.mapfile",
        summary="Liest mithilfe desselben Mapfiles ausschließlich die im 1. Durchgang ausgelassenen Problemsektoren direkt und mit 3 Wiederholungen.",
        flags_explained="-d Direct-I/O (umgeht Kernel-Cache) · -r3 bis zu 3 Leseversuche pro defektem Sektor.",
        risk="write",
        tags=("ddrescue", "pass2", "sektoren", "rettung", "retry"),
    ),
    CommandEntry(
        id="testdisk-start",
        category="Datenrettung (ddrescue & TestDisk)",
        title="Verlorene Partitionen & Bootsektoren suchen (TestDisk)",
        command="sudo testdisk /dev/sdX",
        summary="Scannt einen Datenträger (oder ein ddrescue-Image!) nach versehentlich gelöschten oder beschädigten Partitionstabellen.",
        flags_explained="Tipp: Bei defekten Platten TestDisk immer auf dem ddrescue-Image (/mnt/rettung/platte.img) statt auf dem Original laufen lassen!",
        risk="write",
        tags=("testdisk", "partition", "geloescht", "rettung", "recovery"),
    ),
    CommandEntry(
        id="photorec-start",
        category="Datenrettung (ddrescue & TestDisk)",
        title="Gelöschte Fotos, Dokumente & Archive dateibasiert retten (PhotoRec)",
        command="sudo photorec /dev/sdX",
        summary="Findet gelöschte Dateien (JPG, PDF, DOCX, ZIP, MP4 u. v. m.) anhand ihrer Dateisignaturen — sogar nach Schnellformatierung.",
        flags_explained="Schreibt gefundene Dateien ausschließlich in einen separaten Zielordner (niemals auf die Quellplatte retten!).",
        risk="readonly",
        tags=("photorec", "fotos", "geloescht", "dateien", "retten", "recovery"),
    ),
    CommandEntry(
        id="ntfsfix-check",
        category="Datenrettung (ddrescue & TestDisk)",
        title="Windows-NTFS-Partition prüfen & Dirty-Bit reparieren (ntfsfix)",
        command="sudo ntfsfix -d /dev/sdX2",
        summary="Behebt leichte NTFS-Inkonsistenzen und löscht das Dirty-Flag, wenn Linux eine Windows-Partition nur lesbar einhängen will.",
        flags_explained="-d entfernt das NTFS-Dirty-Flag. Achtung: Bei aktivem Windows-Ruhezustand zuerst Read-Only sichern!",
        risk="write",
        tags=("ntfs", "ntfsfix", "windows", "dirty", "mount", "reparieren"),
    ),
    # --- 5. Mounten, LUKS & Netzwerk ---
    CommandEntry(
        id="mount-ro",
        category="Mounten, LUKS & Netzwerk",
        title="Partition absolut sicher schreibgeschützt (Read-Only) einhängen",
        command="sudo mkdir -p /mnt/quelle && sudo mount -o ro /dev/sdX1 /mnt/quelle",
        summary="Bindet eine zu rettende Partition strikt nur lesend ein — ausgeschlossen, dass dabei versehentlich etwas verändert wird.",
        flags_explained="-o ro aktiviert den Kernel-Schreibschutz. Bei beschädigtem ext4 zusätzlich '-o ro,noload' nutzen.",
        risk="readonly",
        tags=("mount", "ro", "readonly", "sicher", "einbinden"),
    ),
    CommandEntry(
        id="luks-open",
        category="Mounten, LUKS & Netzwerk",
        title="Verschlüsselte Linux-Partition (LUKS) schreibgeschützt entsperren",
        command="sudo cryptsetup open --readonly /dev/sdX2 rettung_crypt && sudo mount -o ro /dev/mapper/rettung_crypt /mnt/quelle",
        summary="Entsperrt eine LUKS-verschlüsselte Festplatte im Read-Only-Modus und bindet das entschlüsselte Volume zur Datensicherung ein.",
        flags_explained="--readonly schützt das verschlüsselte Volume · Schließen danach mit 'sudo umount /mnt/quelle && sudo cryptsetup close rettung_crypt'.",
        risk="readonly",
        tags=("luks", "cryptsetup", "verschluesselt", "mount", "passwort"),
    ),
    CommandEntry(
        id="mount-smb",
        category="Mounten, LUKS & Netzwerk",
        title="Windows-Freigabe oder NAS (SMB/CIFS) als Backup-Ziel einbinden",
        command="sudo mkdir -p /mnt/nas && sudo mount -t cifs //192.168.1.10/Backup /mnt/nas -o username=BENUTZER,vers=3.0",
        summary="Verbindet einen NAS- oder Windows-Netzwerkordner unter /mnt/nas für rsync- oder Clonezilla-Sicherungen.",
        flags_explained="-t cifs SMB-Protokoll · vers=3.0 modernes SMB3 · Passwort wird interaktiv abgefragt und landet nicht in der Shell-Historie.",
        risk="write",
        tags=("smb", "cifs", "nas", "netzwerk", "windows", "mount"),
    ),
    CommandEntry(
        id="wifi-nmtui",
        category="Mounten, LUKS & Netzwerk",
        title="WLAN / LAN im Terminal verbinden (interaktives Netzwerk-Menü)",
        command="nmtui",
        summary="Öffnet die übersichtliche Text-Oberfläche von NetworkManager zum Verbinden mit WLAN (WPA2/WPA3), LAN oder statischer IP.",
        flags_explained="Schnell per CLI: 'nmcli dev wifi list' zeigt alle WLANs · 'nmcli dev wifi connect \"SSID\" password \"PASSWORT\"' verbindet direkt.",
        risk="write",
        tags=("wlan", "wifi", "internet", "lan", "nmtui", "nmcli", "netzwerk"),
    ),
    CommandEntry(
        id="safe-unmount",
        category="Mounten, LUKS & Netzwerk",
        title="Schreibcache komplett leeren & Backup-Platte sicher aushängen",
        command="sync && sudo umount /mnt/ziel",
        summary="Erzwingt das vollständige Schreiben aller gepufferten Daten auf den USB-/Festplattenspeicher und hängt das Medium sicher aus.",
        flags_explained="WICHTIG: Immer ausführen, bevor du eine externe Backup-Festplatte oder einen USB-Stick abziehst!",
        risk="readonly",
        tags=("sync", "umount", "aushaengen", "usb", "abziehen", "sicher"),
    ),
    CommandEntry(
        id="bluetooth-pair",
        category="Mounten, LUKS & Netzwerk",
        title="Bluetooth-Maus oder -Tastatur koppeln (Terminal)",
        command="bluetoothctl",
        summary=(
            "Öffnet die Bluetooth-Konsole. Gerät in den Kopplungsmodus versetzen, dann nacheinander: "
            "'power on', 'scan on', 'pair <MAC>', 'trust <MAC>', 'connect <MAC>'. "
            "Im Desktop geht dasselbe per Klick über das Bluetooth-Symbol in der Taskleiste."
        ),
        flags_explained="trust <MAC> sorgt dafür, dass sich die Maus nach dem Aufwachen von selbst wieder verbindet.",
        risk="readonly",
        tags=("bluetooth", "maus", "tastatur", "koppeln", "pairing", "bluetoothctl", "funk"),
    ),
    CommandEntry(
        id="bluetooth-status",
        category="Mounten, LUKS & Netzwerk",
        title="Bluetooth-Adapter prüfen und entsperren",
        command="rfkill list bluetooth && sudo rfkill unblock bluetooth && bluetoothctl show",
        summary=(
            "Zeigt, ob ein Bluetooth-Adapter erkannt wurde und ob er per Schalter/Software gesperrt ist. "
            "Meldet 'bluetoothctl show' keinen Controller, fehlt meist die Firmware: 'sudo dmesg | grep -i -E \"bluetooth|firmware\"'."
        ),
        flags_explained="rfkill unblock hebt eine Software-Sperre (Flugmodus) auf; ein Hardware-Schalter muss am Gerät umgelegt werden.",
        risk="readonly",
        tags=("bluetooth", "rfkill", "adapter", "firmware", "flugmodus", "controller"),
    ),
    # --- 6. Boot-Reparatur & Passwort ---
    CommandEntry(
        id="efibootmgr-inspect",
        category="Boot-Reparatur & Passwort",
        title="UEFI-Boot-Einträge & Boot-Reihenfolge anzeigen",
        command="sudo efibootmgr -v",
        summary="Zeigt alle im Mainboard-UEFI gespeicherten Bootloader (Windows Boot Manager, GRUB, Linux) inklusive Partitions-UUIDs.",
        flags_explained="-v zeigt die vollständigen EFI-Dateipfade (z. B. \\EFI\\debian\\shimx64.efi).",
        risk="readonly",
        tags=("uefi", "efi", "efibootmgr", "boot", "grub", "windows"),
    ),
    CommandEntry(
        id="chntpw-list",
        category="Boot-Reparatur & Passwort",
        title="Lokale Windows-Benutzerkonten aus der SAM-Datenbank anzeigen",
        command="sudo chntpw -l /mnt/windows/Windows/System32/config/SAM",
        summary="Listet alle lokalen Windows-Konten, Admin-Rechte und Sperrstatus (gesperrt/deaktiviert) auf — rein lesend.",
        flags_explained="-l listet nur auf und ändert nichts an der SAM-Datei.",
        risk="readonly",
        tags=("windows", "passwort", "chntpw", "sam", "benutzer"),
    ),
    CommandEntry(
        id="nwipe-disk",
        category="Boot-Reparatur & Passwort",
        title="Festplatte vor Verkauf/Weitergabe sicher löschen (nwipe)",
        command="sudo nwipe",
        summary="Startet die interaktive nwipe-Oberfläche zum unwiderruflichen Überschreiben von Datenträgern (Zero, DoD, PRNG).",
        flags_explained="DESTRUKTIV: Alle Daten auf ausgewählten Laufwerken werden dauerhaft zerstört!",
        risk="destructive",
        tags=("nwipe", "loeschen", "wipe", "shred", "verkauf"),
    ),
    # --- 7. Claude CLI & ResZii ---
    CommandEntry(
        id="claude-start",
        category="Claude CLI & ResZii",
        title="Claude Code CLI als interaktiven Systemrettungs-Assistenten starten",
        command="claude",
        summary="Startet die native Claude Code CLI direkt im ResZii-Terminal — inkl. vorverdrahtetem ResZii MCP-Server & Catppuccin-Statuszeile.",
        flags_explained="Alias: 'cc'. Du kannst einfach auf Deutsch fragen, z. B.: 'Prüfe alle Platten auf Fehler und sichere /home auf /mnt/backup'.",
        risk="readonly",
        tags=("claude", "ki", "ai", "cc", "cli", "assistent", "mcp"),
    ),
    CommandEntry(
        id="claude-oneshot",
        category="Claude CLI & ResZii",
        title="Claude Code direkt mit einer konkreten Diagnose-Aufgabe starten",
        command='claude "Untersuche alle angeschlossenen Datenträger, SMART-Werte und Partitionen und gib mir eine Übersicht."',
        summary="Übergibt Claude direkt beim Start deinen Auftrag — ideal für schnelle Komplett-Diagnosen eines fremden PCs.",
        flags_explained="Claude führt Read-Only-Prüfungen aus und fragt dich vor jedem schreibenden Befehl ausdrücklich um Erlaubnis.",
        risk="readonly",
        tags=("claude", "prompt", "diagnose", "ki", "schnell"),
    ),
    CommandEntry(
        id="claude-auth-login",
        category="Claude CLI & ResZii",
        title="Im Claude-Account per Browser anmelden (ohne API-Guthaben)",
        command="claude auth login",
        summary="Öffnet Chromium direkt zur normalen claude.ai-Anmeldung und aktiviert dein Claude Pro/Max Abo für Terminal & ResZii Studio.",
        flags_explained="Status prüfen mit 'claude auth status' · Abmelden mit 'claude auth logout'.",
        risk="readonly",
        tags=("claude", "login", "account", "browser", "abo", "auth"),
    ),
    CommandEntry(
        id="agy-start",
        category="Claude CLI & ResZii",
        title="Google Antigravity CLI (agy) als zweiten KI-Rettungsassistenten starten",
        command="agy",
        summary="Startet die native Google Antigravity CLI (Gemini) im Terminal — ebenfalls mit vorverdrahtetem ResZii-MCP und Google-Account-Login.",
        flags_explained="Alias: 'ag'. Beim ersten Start einfach über den Browser im Google-Account anmelden.",
        risk="readonly",
        tags=("agy", "antigravity", "gemini", "google", "ki", "cli", "mcp"),
    ),
    CommandEntry(
        id="reszii-storage-json",
        category="Claude CLI & ResZii",
        title="ResZii Speicher-Topologie (lsblk + blkid + LVM/RAID/ZFS) anzeigen",
        command="sudo reszii-cli inspect storage",
        summary="Gibt die vollständige Hardware- und Partitionsanalyse der ResZii-Engine strukturiert aus.",
        flags_explained="Weitere Unterbefehle: 'reszii-cli inspect health /dev/sdX', 'reszii-cli inspect boot', 'reszii-login'.",
        risk="readonly",
        tags=("reszii", "cli", "storage", "lvm", "raid", "zfs"),
    ),
    CommandEntry(
        id="toram-check",
        category="Claude CLI & ResZii",
        title="Prüfen, ob ResZii komplett im RAM läuft (USB-Stick sicher abziehbar)",
        command="grep -qw toram /proc/cmdline && echo 'TORAM AKTIV (USB-Stick abziehbar)' || echo 'Standard-Live-Modus (USB-Stick stecken lassen)'",
        summary="Zeigt sofort an, ob der Live-USB-Stick im toram-Modus bereits freigegeben wurde oder noch benötigt wird.",
        flags_explained="Im toram-Modus liegt das ganze Betriebssystem im Arbeitsspeicher und der USB-Port ist frei für Backup-Platten.",
        risk="readonly",
        tags=("toram", "ram", "usb", "stick", "abziehen"),
    ),
)


def search_commands(query: str = "", category: str | None = None) -> list[CommandEntry]:
    """Filter command library entries by optional category and case-insensitive full-text query."""
    q = query.strip().lower()
    results: list[CommandEntry] = []
    for entry in COMMAND_LIBRARY:
        if category and category != "Alle" and entry.category != category:
            continue
        if q:
            haystack = " ".join(
                [
                    entry.title,
                    entry.command,
                    entry.summary,
                    entry.flags_explained,
                    entry.category,
                    *entry.tags,
                ]
            ).lower()
            # every word must match somewhere ("grub uefi" finds entries mentioning both)
            if not all(token in haystack for token in q.split()):
                continue
        results.append(entry)
    return results


def format_cli_library(query: str = "", category: str | None = None, *, color: bool = True) -> str:
    """Render the command library with Catppuccin Mocha / haZii Cyan ANSI colors for terminal usage."""
    cyan = "\x1b[38;2;0;212;255m" if color else ""
    white = "\x1b[38;2;248;250;252m" if color else ""
    text = "\x1b[38;2;226;232;240m" if color else ""
    dim = "\x1b[38;2;148;163;184m" if color else ""
    green = "\x1b[38;2;34;197;94m" if color else ""
    amber = "\x1b[38;2;245;158;11m" if color else ""
    red = "\x1b[38;2;252;165;165m" if color else ""
    bold = "\x1b[1m" if color else ""
    reset = "\x1b[0m" if color else ""

    risk_badge = {
        "readonly": f"{green}[READ-ONLY]{reset}",
        "write": f"{amber}[SCHREIBEND]{reset}",
        "destructive": f"{red}[DESTRUKTIV]{reset}",
    }

    entries = search_commands(query=query, category=category)
    lines: list[str] = [
        f"{cyan}{bold}Res{white}Z{cyan}ii  //  BEFEHLS-BIBLIOTHEK & RETTUNGS-CHEATSHEET{reset}",
        f"{dim}Suche: reszii-help <suchwort>  (z. B. 'hilfe rsync', 'hilfe restore', 'hilfe ntfs', 'hilfe claude'){reset}",
        "",
    ]
    if not entries:
        lines.append(f"{amber}Keine Befehle gefunden für '{query}'.{reset}")
        return "\n".join(lines)

    last_cat = ""
    for e in entries:
        if e.category != last_cat:
            lines.append(f"{cyan}{bold}// {e.category.upper()}{reset}")
            last_cat = e.category
        lines.append(f"  {white}{bold}{e.title}{reset}  {risk_badge[e.risk]}")
        lines.append(f"    {cyan}$ {e.command}{reset}")
        lines.append(f"    {text}{e.summary}{reset}")
        lines.append(f"    {dim}Parameter: {e.flags_explained}{reset}")
        lines.append("")
    return "\n".join(lines)


def cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reszii-help",
        description="ResZii Befehls-Bibliothek: Wichtigste Rettungs-, Backup- & Restore-Befehle mit Erklärungen.",
    )
    parser.add_argument("query", nargs="*", help="Suchbegriff (z. B. rsync, restore, smart, ddrescue, claude)")
    parser.add_argument("-c", "--category", default=None, help="Nach Kategorie filtern")
    parser.add_argument("--no-color", action="store_true", help="Ausgabe ohne ANSI-Farben")
    args = parser.parse_args(argv)
    query_str = " ".join(args.query).strip()
    sys.stdout.write(format_cli_library(query=query_str, category=args.category, color=not args.no_color) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli_main())
