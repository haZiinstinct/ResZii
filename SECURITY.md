# Sicherheitskonzept & Datenschutz (ResZii)

ResZii ist ein Rettungs- und Sicherungssystem mit direktem Zugriff auf Blockgeräte und Partitionen. Deshalb gelten strikte Sicherheitsregeln in jedem Modul:

## 1. Schutz vor Datenverlust (Defense-in-Depth)

- **Pflicht-Pre-Flight vor jedem Schreibvorgang** (`reszii_core/preflight.py`):
  - Blockiert identische Quell-/Zielgeräte sowie Parent-/Child-Kollisionen (`/dev/sda` vs. `/dev/sda1`, NVMe/MMC, Btrfs-Subvolumes).
  - Blockiert das Speichern eines Disk-Images auf ein Verzeichnis derselben physischen Quelldisk (`IMAGE_TARGET_ON_SOURCE_DISK`) oder auf ein schreibgeschütztes Ziel (`IMAGE_TARGET_READ_ONLY`).
  - Schützt den aktiven Live-USB-Stick vor versehentlichem Überschreiben/Löschen (`TARGET_IS_LIVE_BOOT_MEDIUM`), solange nicht im `toram`-Modus gebootet wurde.
  - Blockiert Rekursion bei `rsync` (Ziel innerhalb der Quelle) und prüft freien Speicherplatz inkl. Sicherheitsmarge.
- **Kryptografisches Einmal-Safety-Gate** (`reszii_core/safety.py`):
  - Jeder schreibende oder destruktive Job (GUI, CLI oder KI/MCP) erzeugt zuerst einen prüfbaren `ActionPlan`.
  - Ohne gültiges Einmal-Freigabetoken wird kein Schreibbefehl ausgeführt. Destruktive Aktionen (Restore, Klonen, Partitionieren, Wipe) verlangen eine doppelte Bestätigung (`LOESCHEN` / `WIEDERHERSTELLEN`).
- **Restore- & Backup-Integrität:**
  - Clonezilla-Restores überspringen niemals die Integritätsprüfung (`-scr` ist bewusst deaktiviert).
  - Vor Windows-Passwort-Resets (`chntpw`) wird automatisch eine Sicherungskopie `SAM.reszii.bak` angelegt; schreibgeschützte Windows-Mounts (Schnellstart/Ruhezustand) werden abgewiesen.
  - Nach jedem erfolgreichen Backup, Restore oder Boot-Eingriff erzwingt `os.sync()` das vollständige Leeren der USB-/Datenträger-Puffer.
- **Host-Datenträger-Schutz beim Boot:**
  - `noswap` + `reszii-disable-disk-swap.service` verhindern, dass das Live-System fremde Swap-Partitionen auf zu rettenden Festplatten anfasst.
  - `systemd-timesyncd` ist maskiert, um die Hardware-Uhr bei Windows-/Forensik-Rettungen nicht unbemerkt umzustellen.

## 2. Offline-First & Zugangsdaten

- **100 % offline nutzbar:** Alle Backup-, Restore-, Clonezilla-, SMART-, Boot-Reparatur-, Explorer- und Befehls-Bibliothek-Funktionen arbeiten ohne Internet und ohne Konto.
- **Keine Telemetrie durch ResZii:** ResZii sendet von sich aus keinerlei Diagnosedaten oder Nutzungsstatistiken. Netzwerkverbindungen entstehen nur, wenn du aktiv `claude`, `agy`, Chromium, SSH, SMB/NFS oder VPN startest.
- **Speicherung von Zugangsdaten:**
  - Im Standard-Live- und `toram`-Modus bleiben Anmeldungen ausschließlich im flüchtigen Arbeitsspeicher (RAM) und sind nach dem Ausschalten spurlos weg.
  - Nur bei aktivierter **LUKS-verschlüsselter Persistenz** bleiben Konfigurationen über Neustarts erhalten. Gespeicherte ResZii-Profile liegen als `0600`-Datei vor und sind mit `Fernet` verschleiert — der Schlüssel liegt daneben, das schützt also nur vor versehentlichem Mitlesen. Der eigentliche Schutz des API-Keys ist die LUKS-Verschlüsselung der Persistenz-Partition.
  - Der API-Key wird ausschließlich per HTTPS übertragen (Base-URLs ohne TLS werden abgelehnt, Ausnahme `localhost`) und nie als Kommandozeilen-Argument angenommen.
  - **SSH ist standardmäßig aus.** Es gibt kein festes Passwort: `reszii-ssh-enable.sh` (Rescue-Shell-Session, Boot-Parameter `reszii.ssh` oder manuell) setzt pro Boot ein Zufallspasswort.
  - Der Dateimanager hängt Datenträger nicht automatisch ein; ein Mount geschieht nur auf ausdrücklichen Klick.
  - SMB-Passwörter werden niemals über die Prozessliste (`ps`) übergeben, sondern nur über eine temporäre `0600`-Datei, die unmittelbar nach dem Mount gelöscht wird.

## 3. Sicherheitslücken melden

Bitte melde Sicherheitsprobleme verantwortungsvoll über GitHub Issues oder per E-Mail an **kontakt@hazii.org**.
