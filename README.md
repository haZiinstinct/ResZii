# ResZii (V1.0.0)

> `// code: haZii.org` · Teil der haZii-Toolfamilie (`WinZii` · `DoZii` · `VoZii` · **`ResZii`**)

Schlankes, bombensicheres Debian-Bookworm-Live-Rettungs-, Backup- und Klon-System (x86_64) mit UEFI (inkl. Secure Boot) & Legacy-BIOS Boot, Ventoy-Support, `toram`-Betrieb, **nativer Claude Code CLI**, Windows-ähnlichem dunklen Desktop mit Chromium + Claude Web-App, haZii-Dotfiles-Terminal (Catppuccin Mocha + Starship + Nerd Font), integrierter **Befehls-Bibliothek** sowie **ResZii Studio** (Qt6).

Siehe [ARCHITECTURE.md](ARCHITECTURE.md) für die vollständige Systemarchitektur.

---

## Highlights & Sicherheitsarchitektur

- **Nativer Claude Code CLI (`claude` / `cc`)**: Direkt ohne Node.js-Overhead installiert — Login über deinen normalen **Claude-Account** (Pro/Max Abo, ohne API-Guthaben), inkl. vorverdrahtetem `reszii-mcp` Server, Rescue-`CLAUDE.md` und Catppuccin-Statusline.
- **Native Google Antigravity CLI (`agy` / `ag`)**: Ebenfalls ohne Node.js-Overhead installiert — Login über Google-Account, vorverdrahtet mit `reszii-mcp` (`~/.gemini/config/mcp_config.json`) & Rescue-`GEMINI.md`.
- **Dunkler Windows-Desktop**: `pcmanfm` Desktop & Datei-Explorer, untere Taskleiste (`lxpanel`), Chromium Browser, **Claude Web-App** (`claude.ai`), **Gemini Web-App** (`gemini.google.com`), GParted, Catppuccin-Terminal & eigenes ResZii-Wallpaper.
- **Gehärtete Backup- & Restore-Engine**:
  - **rsync**: Automatischer Schutz für FAT32/exFAT (`--modify-window=2 --no-perms --no-links`, kein defektes `--link-dest`) und NTFS/SMB (`--modify-window=1`), Pflicht-Dry-Run, Resume abgebrochener `.inprogress`-Snapshots, `os.sync()` nach Abschluss.
  - **Clonezilla / Partclone**: 100 % `ocs-sr`-kompatibel, automatische Verifikation nach Backup (`verify_after_save=True`), **keine ungeprüften Restores** (`-scr` deaktiviert, Pre-Flight prüft Image-Vollständigkeit vor dem Überschreiben), schreibgeschützter **Image-Explorer** (inkl. NTFS-Hibernation-Fallback) und `os.sync()`.
  - **Pre-Flight & SafetyGate**: Blockiert Parent/Child-Kollisionen (`/dev/sda` vs. `/dev/sda1`), das Schreiben eines Images auf die Quelldisk selbst sowie destruktive Zugriffe auf das aktive Live-USB-Medium (außer im `toram`-Modus).
  - **Systemrettung**: UEFI-GRUB-Reparatur mit `/sys/firmware/efi/efivars` Bind-Mount, automatisches `SAM.reszii.bak`-Backup vor Windows-Passwort-Reset und Schutz vor Read-Only-Fast-Startup-Mounts.
- **Integrierte Befehls-Bibliothek**:
  - In **ResZii Studio** (`Befehls-Bibliothek` oder `Strg+K`) mit Volltextsuche, Kategoriefiltern, Risiko-Badges, Parameter-Erklärungen sowie *Kopieren* und *Sicher ins Terminal übernehmen* (ohne Auto-Ausführung).
  - Im Terminal jederzeit über `reszii-help [suchwort]` (oder kurz `hilfe`, `befehle`, `cheatsheet`).

---

## Modulübersicht

- `aicilla-core/`: UI-unabhängige Python-Engine (`RsyncEngine`, `ClonezillaEngine` inkl. `ocs-sr`/`partclone`/Image-Explorer, `StorageInspector`, `HealthInspector`, `BootInspector`, `PreFlightChecker`, `SafetyGate`, `MountManager`, `RescueToolkit`, `command_library` / `reszii-help`).
- `aicilla-auth/`: Optionale Claude-Anmeldung (Claude-Account via CLI oder optional Anthropic API-Key), verschlüsselter Store (`Fernet`), LUKS-Persistenz-Erkennung (`reszii-login`).
- `aicilla-llm/`: Schlankes, reines Claude-`LLMProvider`-Interface (`ClaudeCLIProvider` für normalen Claude-Account & optional `AnthropicProvider` für API-Key — kein OpenAI-/Ollama-Ballast).
- `aicilla-agent/`: MCP-Tool-Registry (Read-Only automatisch, Write/Action strikt über `SafetyGate`), `RescueAgent`, stdio MCP-Server (`reszii-mcp`) und Terminal-CLI (`reszii-cli`).
- `aicilla-gui/`: **ResZii Studio** in Python 3 + PySide6 (Qt6) im einheitlichen haZii-Designsystem (`reszii-studio`).
- `iso-build/`: Reproduzierbare Debian-`live-build`-Konfiguration (GRUB2/ISOLINUX, Ventoy `loopback.cfg`, LightDM Multi-Session, `zram-tools`, `aicilla-toram-unmount.service`, LUKS-Persistenz, QEMU-E2E-Testsuite).

---

## Entwicklung & Tests (Lokal)

```bash
pip install -e ./aicilla-core -e ./aicilla-auth -e ./aicilla-llm -e ./aicilla-agent
# Optional für GUI:
pip install -e ./aicilla-gui

pytest -v
ruff check .
```

## ISO bauen & in QEMU testen

```bash
# 1. Hybride, Ventoy-kompatible ISO erzeugen (Linux nativ oder via Docker):
sudo ./build.sh
# oder plattformübergreifend mit Docker:
./build.sh --docker

# 2. ISO mit UEFI (OVMF) + 2 virtuellen Test-Disks (8 GB + 12 GB) in QEMU starten:
./run-qemu.sh --ram 4G
# Legacy BIOS testen:
./run-qemu.sh --bios --ram 2G
```

## Boot-Modi & LightDM-Sessions

- **Boot-Menü**: `Standard`, `To RAM (toram – Stick abziehbar)`, `Persistence (LUKS)`, `Safe Graphics (nomodeset)`.
- **LightDM-Sessions**: `ResZii Desktop (Standard)`, `Clonezilla Native (sudo clonezilla)`, `ResZii Rescue Shell (Claude CLI + tmux + SSH)`.
- **100 % Offline-fähig**: Login und KI-Provider sind vollständig optional und jederzeit überspringbar.
