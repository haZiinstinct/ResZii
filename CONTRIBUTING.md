# Mitwirken an ResZii

Beiträge, Fehlerberichte und Praxis-Rückmeldungen von echter Hardware sind herzlich willkommen!

## Lokale Entwicklungsumgebung

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate

pip install pytest ruff pydantic cryptography anthropic
pip install --no-deps -e ./reszii-core -e ./reszii-auth -e ./reszii-llm -e ./reszii-agent
# Optional für Qt6 Studio lokal:
pip install -e ./reszii-gui
```

## Prüfliste vor jedem Pull Request

1. **Unit-Tests:** `pytest -v` (alle Tests müssen grün sein).
2. **Linting:** `ruff check .` (0 Fehler).
3. **Unix-Zeilenenden (LF):** Alle Skripte, Hooks, `.service`-, `.desktop`- und Konfigurationsdateien unter `iso-build/` müssen Unix-LF (`\n`) ohne BOM haben (`.gitattributes` hilft dabei; bitte unter Windows vor dem Commit prüfen).
4. **Bash-Syntax:** Alle Shell-Skripte mit `bash -n` prüfen.
5. **ISO- & QEMU-Verifikation (bei ISO-/Desktop-/Hook-Änderungen):**
   ```bash
   ./build.sh --docker
   ./run-qemu.sh --ram 4G
   ```

## Grundsätze für neuen Code

- **Sicherheit vor Bequemlichkeit:** Keine Schreib- oder Block-Operation ohne Pre-Flight-Prüfung und `SafetyGate`.
- **Schlank bleiben:** Keine unnötigen Runtimes (z. B. kein Node.js) oder großen ML-Gewichte in die Live-ISO packen.
- **Konsistente Optik:** GUI-Änderungen folgen den Tokens in `reszii-gui/reszii_gui/theme.py` (`#0A0A0F`, `#06060A`, `#12121A`, `#00D4FF`, `#59636F`).
