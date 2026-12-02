"""Interactive CLI `aicilla-login` for optional AI-Cilla provider login (always skippable)."""

from __future__ import annotations

import argparse
import getpass
import sys

from .store import AuthProfile, AuthStore, ClaudeOAuthFlow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aicilla-login",
        description="AI-Cilla Login & API-Konfiguration (optional – Offline-Betrieb jederzeit ohne Login möglich)",
    )
    parser.add_argument("--status", action="store_true", help="Aktuellen Anmelde- und Persistenzstatus anzeigen")
    parser.add_argument("--skip", "--offline", dest="offline", action="store_true", help="Offline-Modus setzen (ohne KI-Login)")
    parser.add_argument("--logout", action="store_true", help="Gespeicherte Zugangsdaten löschen")
    parser.add_argument(
        "--provider",
        choices=["anthropic", "anthropic-oauth", "openai", "openrouter", "custom", "ollama", "offline"],
        help="Provider direkt wählen",
    )
    parser.add_argument("--api-key", help="API-Key direkt übergeben (besser interaktiv oder per Umgebungsvariable)")
    parser.add_argument("--base-url", help="Benutzerdefinierte API Base-URL")
    parser.add_argument("--model", help="Modellname überschreiben")
    args = parser.parse_args(argv)

    store = AuthStore()

    if args.status:
        profile = store.load()
        print(f"Provider:    {profile.provider}")
        print(f"Auth-Modus:  {profile.auth_mode}")
        print(f"Modell:      {profile.model}")
        print(f"Base-URL:    {profile.base_url or '(Standard)'}")
        print(f"Key/Token:   {profile.masked_secret()}")
        print(f"Speicherort: {store.config_dir} ({'Persistenz aktiv' if store.is_persistent else 'Nur RAM / Live'})")
        return 0

    if args.logout:
        store.clear()
        print("Zugangsdaten gelöscht. AI-Cilla arbeitet im Offline-Modus.")
        return 0

    if args.offline or args.provider == "offline":
        store.save(AuthProfile(provider="offline", auth_mode="none"))
        print("Offline-Modus aktiviert. Alle manuellen Backup-, rsync- und Clonezilla-Funktionen sind bereit.")
        return 0

    provider = args.provider
    if not provider:
        print("=== AI-Cilla KI-Anmeldung (Optional) ===")
        print(f"Persistenz: {'LUKS/Config aktiv' if store.is_persistent else 'Live-RAM (nach Neustart gelöscht)'}")
        print("  1) Anthropic Claude (API-Key)  [Empfohlen]")
        print("  2) Anthropic Claude (CLI OAuth-Flow)")
        print("  3) OpenAI / OpenRouter / Custom OpenAI-kompatibel")
        print("  4) Lokales Ollama (spätere/lokale LLM-Instanz)")
        print("  0) Überspringen (100% Offline-Modus)")
        choice = input("Auswahl [1/2/3/4/0]: ").strip()
        mapping = {
            "1": "anthropic",
            "2": "anthropic-oauth",
            "3": "openrouter",
            "4": "ollama",
            "0": "offline",
            "": "offline",
        }
        provider = mapping.get(choice, "offline")

    if provider == "offline":
        store.save(AuthProfile(provider="offline", auth_mode="none"))
        print("Übersprungen – AI-Cilla läuft im reinen Offline-Modus.")
        return 0

    if provider == "anthropic":
        key = args.api_key or getpass.getpass("Anthropic API-Key (sk-ant-...): ").strip()
        if not key:
            print("Kein API-Key eingegeben – Abbruch.", file=sys.stderr)
            return 1
        model = args.model or "claude-sonnet-4-5"
        store.save(
            AuthProfile(
                provider="anthropic",
                auth_mode="api_key",
                api_key=key,
                base_url=args.base_url or "https://api.anthropic.com",
                model=model,
            )
        )
        print(f"Anthropic Claude konfiguriert (Modell: {model}).")
        return 0

    if provider == "anthropic-oauth":
        flow = ClaudeOAuthFlow()
        url = flow.build_authorize_url()
        print("\nÖffne folgende URL im Browser zur Claude-Anmeldung:")
        print(f"  {url}\n")
        code = input("Autorisierungscode (code#state) hier einfügen: ").strip()
        if not code:
            print("Kein Code eingegeben – Abbruch.", file=sys.stderr)
            return 1
        try:
            profile = flow.exchange_code(code)
            if args.model:
                profile.model = args.model
            store.save(profile)
            print(f"Claude OAuth-Anmeldung erfolgreich (Modell: {profile.model}).")
            return 0
        except Exception as exc:
            print(f"OAuth-Fehler: {exc}", file=sys.stderr)
            return 1

    if provider in {"openai", "openrouter", "custom"}:
        default_url = (
            "https://openrouter.ai/api/v1"
            if provider == "openrouter"
            else "https://api.openai.com/v1"
        )
        base_url = args.base_url or input(f"API Base-URL [{default_url}]: ").strip() or default_url
        default_model = "anthropic/claude-sonnet-4.5" if "openrouter" in base_url else "gpt-4.1"
        model = args.model or input(f"Modellname [{default_model}]: ").strip() or default_model
        key = args.api_key or getpass.getpass("API-Key: ").strip()
        if not key:
            print("Kein API-Key eingegeben – Abbruch.", file=sys.stderr)
            return 1
        headers = (
            {"HTTP-Referer": "https://ai-cilla.local", "X-Title": "AI-Cilla"}
            if "openrouter" in base_url
            else {}
        )
        store.save(
            AuthProfile(
                provider="openai_compatible",
                auth_mode="api_key",
                api_key=key,
                base_url=base_url,
                model=model,
                custom_headers=headers,
            )
        )
        print(f"OpenAI-kompatibler Provider gespeichert ({base_url}, Modell: {model}).")
        return 0

    if provider == "ollama":
        base_url = args.base_url or input("Ollama URL [http://127.0.0.1:11434]: ").strip() or "http://127.0.0.1:11434"
        model = args.model or input("Ollama Modell [qwen2.5:7b]: ").strip() or "qwen2.5:7b"
        store.save(
            AuthProfile(
                provider="ollama",
                auth_mode="none",
                base_url=base_url,
                model=model,
            )
        )
        print(f"Ollama konfiguriert ({base_url}, Modell: {model}).")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
