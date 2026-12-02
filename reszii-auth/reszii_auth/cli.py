"""Interactive CLI `reszii-login` for Claude Account (CLI) or optional Anthropic API-Key."""

from __future__ import annotations

import argparse
import getpass
import os
import shutil
import subprocess
import sys

from .store import DEFAULT_API_MODEL, AuthProfile, AuthStore, normalize_base_url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reszii-login",
        description="ResZii Claude-Anmeldung (Claude-Account via CLI oder optional API-Key — 100 % offline überspringbar)",
    )
    parser.add_argument("--status", action="store_true", help="Aktuellen Anmelde- und Persistenzstatus anzeigen")
    parser.add_argument("--skip", "--offline", dest="offline", action="store_true", help="Offline-Modus setzen (ohne KI-Login)")
    parser.add_argument("--logout", action="store_true", help="Gespeicherte Zugangsdaten löschen")
    parser.add_argument(
        "--provider",
        choices=["claude-account", "anthropic", "offline"],
        help="Anmeldemodus direkt wählen",
    )
    parser.add_argument("--base-url", help="Optionale Anthropic API Base-URL (nur https://)")
    parser.add_argument(
        "--model",
        help=f"Claude-Modell überschreiben (Claude-Account: sonnet/opus/haiku · API-Key: z. B. {DEFAULT_API_MODEL})",
    )
    args = parser.parse_args(argv)

    store = AuthStore()

    if args.status:
        profile = store.load()
        print(f"Provider:    {profile.provider}")
        print(f"Auth-Modus:  {profile.auth_mode}")
        print(f"Modell:      {profile.model}")
        print(f"Zugang:      {profile.masked_secret()}")
        print(f"Claude CLI:  {shutil.which('claude') or 'nicht installiert'}")
        print(f"AGY CLI:     {shutil.which('agy') or 'nicht installiert'}")
        print(f"Speicherort: {store.config_dir} ({'Persistenz aktiv' if store.is_persistent else 'Nur RAM / Live'})")
        if store.last_load_error:
            print(f"Warnung:     {store.last_load_error}", file=sys.stderr)
        return 0

    if args.logout:
        store.clear()
        print("Zugangsdaten gelöscht. ResZii arbeitet im Offline-Modus.")
        return 0

    if args.offline or args.provider == "offline":
        store.save(AuthProfile(provider="offline", auth_mode="none"))
        print("Offline-Modus aktiviert. Alle manuellen Backup-, rsync- und Clonezilla-Funktionen sind bereit.")
        return 0

    provider = args.provider
    if not provider:
        print("=== ResZii Claude-Anmeldung (Optional) ===")
        print(f"Persistenz: {'LUKS/Config aktiv' if store.is_persistent else 'Live-RAM (nach Neustart gelöscht)'}")
        print("  1) Claude-Account (Browser-Login via Claude Code CLI — kein API-Guthaben nötig)  [Empfohlen]")
        print("  2) Anthropic Claude API-Key (sk-ant-..., optional)")
        print("  0) Überspringen (100 % Offline-Modus)")
        choice = input("Auswahl [1/2/0]: ").strip()
        mapping = {
            "1": "claude-account",
            "2": "anthropic",
            "0": "offline",
            "": "offline",
        }
        provider = mapping.get(choice, "offline")

    if provider == "offline":
        store.save(AuthProfile(provider="offline", auth_mode="none"))
        print("Übersprungen – ResZii läuft im reinen Offline-Modus.")
        return 0

    if provider == "claude-account":
        model = args.model or "sonnet"
        store.save(
            AuthProfile(
                provider="claude_cli",
                auth_mode="claude_account",
                model=model,
            )
        )
        claude_bin = shutil.which("claude")
        if claude_bin:
            print(f"Claude-Account-Modus aktiviert (Modell: {model}). Starte Browser-Login (`claude auth login`)...")
            cmd = [claude_bin, "auth", "login"]
            if getattr(os, "geteuid", lambda: -1)() == 0 and shutil.which("sudo"):
                try:
                    import pwd  # noqa: PLC0415

                    pwd.getpwnam("reszii")
                    cmd = ["sudo", "-u", "reszii", "-H", *cmd]
                except (ImportError, KeyError):
                    pass
            res = subprocess.run(cmd, check=False)
            return res.returncode
        print("Claude-Account-Modus gespeichert. Hinweis: `claude` Binary ist lokal noch nicht im PATH.")
        return 0

    if provider == "anthropic":
        # Never accept the key via argv (visible in `ps` and shell history): env var or hidden prompt only.
        key = os.environ.get("ANTHROPIC_API_KEY", "").strip() or getpass.getpass("Anthropic API-Key (sk-ant-...): ").strip()
        if not key:
            print("Kein API-Key eingegeben – Abbruch.", file=sys.stderr)
            return 1
        model = args.model or DEFAULT_API_MODEL
        if model in {"sonnet", "opus", "haiku"}:
            print(f"Hinweis: Alias '{model}' gilt nur im Claude-Account-Modus – verwende {DEFAULT_API_MODEL}.")
            model = DEFAULT_API_MODEL
        try:
            base_url = normalize_base_url(args.base_url)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        store.save(
            AuthProfile(
                provider="anthropic",
                auth_mode="api_key",
                api_key=key,
                base_url=base_url,
                model=model,
            )
        )
        print(f"Anthropic Claude API konfiguriert (Modell: {model}).")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
