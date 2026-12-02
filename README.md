# AI-Cilla (V1)

Schlankes, extrem zuverlässiges Linux-Live-Rettungs-, Backup- und Klon-System mit UEFI (inkl. Secure Boot) & Legacy-BIOS Boot, wählbarem `toram`-Betrieb, LightDM Multi-Session-Login, `rsync`-Snapshot-Engine, 100 % Clonezilla-Kompatibilität und optionaler modularer KI-Steuerung (primär Anthropic Claude).

Siehe [ARCHITECTURE.md](ARCHITECTURE.md) für die vollständige Referenzanalyse (Rescuezilla) und Systemarchitektur.

---

## Modulübersicht

- `aicilla-core/`: Zentrale, UI-unabhängige Python-Engine (`RsyncEngine`, `ClonezillaEngine` inkl. `ocs-sr`/`partclone`/Image-Explorer, `StorageInspector`, `HealthInspector`, `BootInspector`, `PreFlightChecker`, `SafetyGate`, `MountManager`, `RescueToolkit`).
- `aicilla-auth/`: Optionale Anmeldung & verschlüsselter Credential-Store (`Fernet`), LUKS-Persistenz-Erkennung, Anthropic API-Key & Claude PKCE OAuth-Flow, `aicilla-login`.
- `aicilla-llm/`: Abstraktes `LLMProvider`-Interface mit `AnthropicProvider`, `OpenAICompatibleProvider` (OpenAI, OpenRouter, Custom) und lokalem `OllamaProvider`.
- `aicilla-agent/`: MCP-kompatible Tool-Registry (Read-Only automatisch, Write/Action strikt über `SafetyGate`), `RescueAgent`, stdio MCP-Server (`aicilla-mcp`) und Terminal-CLI (`aicilla-cli`).
- `aicilla-gui/`: **AI-Cilla Studio** in Python 3 + PySide6 (Qt6) mit Backup-&-Sync-Assistent, AI Rescue Commander, Systemrettung & Health-Dashboard sowie eingebettetem Terminal (`aicilla-studio`).
- `iso-build/`: Reproduzierbare Debian `live-build`-Konfiguration (GRUB2/ISOLINUX, Ventoy `loopback.cfg`, LightDM Multi-Session, `zram-tools`, `aicilla-toram-unmount.service`, LUKS-Persistenz).

---

## Entwicklung & Tests (Lokal)

```bash
pip install -e ./aicilla-core -e ./aicilla-auth -e ./aicilla-llm -e ./aicilla-agent
# Optional für GUI:
pip install -e ./aicilla-gui

pytest -v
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
- **LightDM-Sessions**: `AI-Cilla Desktop (Standard)`, `Clonezilla Native (sudo clonezilla)`, `AI-Cilla Rescue Shell (root + tmux + aicilla-cli + SSH)`.
- **100 % Offline-fähig**: Login und KI-Provider sind vollständig optional und jederzeit überspringbar.
