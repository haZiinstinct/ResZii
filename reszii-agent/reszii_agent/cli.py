"""`reszii-cli`: Rescue Shell & SSH command-line interface for ResZii."""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from reszii_auth import AuthStore
from reszii_core import (
    ClonezillaJobConfig,
    ProgressEvent,
    ResZiiEngine,
    RsyncJobConfig,
)
from reszii_llm import create_provider_from_profile

from .agent import RescueAgent
from .mcp_server import MCPToolServer


def _print_progress(ev: ProgressEvent) -> None:
    speed = f" | {ev.speed_mb_s:.2f} MB/s" if ev.speed_mb_s is not None else ""
    eta = f" | ETA {ev.eta_seconds}s" if ev.eta_seconds is not None else ""
    sys.stdout.write(f"\r[{ev.engine.value}] {ev.percent:5.1f}%{speed}{eta}  {ev.current_item[:40]:40s}")
    sys.stdout.flush()
    if ev.phase == "completed":
        sys.stdout.write("\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reszii-cli",
        description="ResZii Rescue Shell CLI – Backup (rsync), Clonezilla/Partclone, Diagnose & AI Rescue Commander",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # inspect
    p_insp = sub.add_parser("inspect", help="Read-Only Systemdiagnose (storage, health, boot)")
    p_insp.add_argument("target", choices=["storage", "health", "boot"])
    p_insp.add_argument("--device", help="Blockgerät für `inspect health`, z. B. /dev/sda")
    p_insp.add_argument("--root", help="Mountpoint für `inspect boot`")

    # rsync
    p_rs = sub.add_parser("rsync", help="Fehlertolerantes rsync-Backup inkl. Dry-Run & Safety Gate")
    p_rs.add_argument("source", help="Quellpfad")
    p_rs.add_argument("destination", help="Zielpfad")
    p_rs.add_argument("--no-snapshot", action="store_true", help="Kein --link-dest Zeitstempel-Snapshot")
    p_rs.add_argument("--resume", action="store_true", help="Abgebrochenen Transfer fortsetzen (--append-verify)")
    p_rs.add_argument("--checksum", action="store_true", help="Prüfsummen-Verifikation (--checksum)")
    p_rs.add_argument("--delete", action="store_true", help="Überzählige Zieldateien löschen")
    p_rs.add_argument("--dry-run-only", action="store_true", help="Nur Dry-Run-Simulation ausführen")

    # clonezilla
    p_cz = sub.add_parser("clonezilla", help="Block-Level Clonezilla/Partclone Job mit Safety Gate")
    p_cz.add_argument("mode", choices=["savedisk", "saveparts", "restoredisk", "restoreparts", "clone"])
    p_cz.add_argument("source", help="Quellgerät oder Image-Name")
    p_cz.add_argument("target", help="Image-Name oder Zielgerät")
    p_cz.add_argument("--repo", default="/home/partimag", help="Clonezilla Image-Verzeichnis")
    p_cz.add_argument("--compression", choices=["zstd", "gzip", "xz", "uncompressed"], default="zstd")
    p_cz.add_argument("--direct-partclone", action="store_true", help="Direkte partclone-Pipeline statt ocs-sr")
    p_cz.add_argument("--rescue", action="store_true", help="Rescue-Modus bei defekten Sektoren")

    # verify
    p_ver = sub.add_parser("verify", help="Clonezilla-Image via partclone.chkimg prüfen")
    p_ver.add_argument("image_dir", help="Pfad zum Clonezilla-Image")

    # chat
    p_chat = sub.add_parser("chat", help="Interaktiver AI Rescue Commander im Terminal")
    p_chat.add_argument("prompt", nargs="*", help="Optionale Einmal-Anfrage")

    # mcp
    sub.add_parser("mcp", help="MCP JSON-RPC 2.0 Server auf stdio starten")

    args = parser.parse_args(argv)
    engine = ResZiiEngine()

    if args.command == "inspect":
        if args.target == "storage":
            print(engine.storage.inspect().model_dump_json(indent=2))
            return 0
        if args.target == "health":
            if not args.device:
                print("Fehler: --device erforderlich, z. B. --device /dev/sda", file=sys.stderr)
                return 2
            print(engine.health.check_device(args.device).model_dump_json(indent=2))
            return 0
        if args.target == "boot":
            print(engine.boot.inspect(target_root=args.root).model_dump_json(indent=2))
            return 0

    if args.command == "rsync":
        cfg = RsyncJobConfig(
            source=args.source,
            destination=args.destination,
            incremental_snapshot=not args.no_snapshot,
            resume_partial=args.resume,
            verify_checksum=args.checksum,
            delete_extraneous=args.delete,
        )
        if args.dry_run_only:
            stats, cmd = engine.rsync.dry_run(cfg)
            print(f"Dry-Run Befehl: {cmd}")
            print(stats.model_dump_json(indent=2))
            return 0
        plan = engine.rsync.plan_backup(cfg, run_dry_run=True)
        token = engine.safety_gate.prompt_cli_confirmation(plan)
        if not token:
            print("Aktion abgebrochen.")
            return 1
        res = engine.rsync.execute_plan(plan.plan_id, token, on_progress=_print_progress)
        print("\n" + res.model_dump_json(indent=2))
        return 0 if res.success else 1

    if args.command == "clonezilla":
        cfg = ClonezillaJobConfig(
            mode=args.mode,
            source=args.source,
            target=args.target,
            image_repo_dir=args.repo,
            compression=args.compression,
            use_ocs_sr=not args.direct_partclone,
            rescue_mode=args.rescue,
        )
        plan = engine.clonezilla.plan_job(cfg)
        token = engine.safety_gate.prompt_cli_confirmation(plan)
        if not token:
            print("Aktion abgebrochen.")
            return 1
        res = engine.clonezilla.execute_plan(plan.plan_id, token, on_progress=_print_progress)
        print("\n" + res.model_dump_json(indent=2))
        return 0 if res.success else 1

    if args.command == "verify":
        res = engine.clonezilla.verify_image(args.image_dir, on_progress=_print_progress)
        print("\n" + res.model_dump_json(indent=2))
        return 0 if res.success else 1

    if args.command == "chat":
        store = AuthStore()
        profile = store.load()
        if store.last_load_error:
            print(f"Warnung: {store.last_load_error}", file=sys.stderr)
        provider = create_provider_from_profile(profile)
        agent = RescueAgent(
            engine,
            provider,
            secret_callback=lambda plan: getpass.getpass(f"Passwort/Passphrase für '{plan.title}': "),
        )

        def _ask_approval(plan):
            return engine.safety_gate.prompt_cli_confirmation(plan)

        def _run_turn(text: str, **kwargs):
            try:
                return agent.chat(text, approval_callback=_ask_approval, on_progress=_print_progress, **kwargs).reply
            except Exception as exc:  # provider/network errors must not kill the REPL
                return f"Fehler: {exc}"

        if args.prompt:
            print(_run_turn(" ".join(args.prompt)))
            return 0

        print(f"=== ResZii Rescue Commander ({profile.provider} / {profile.model}) ===")
        print("Befehl eingeben oder 'exit' zum Beenden.")
        while True:
            try:
                user_in = input("\nreszii> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not user_in:
                continue
            if user_in.lower() in {"exit", "quit", ":q"}:
                break
            reply = _run_turn(
                user_in,
                on_tool_event=lambda r: print(f"  [Tool:{r.category}] {r.tool_name}({json.dumps(r.arguments)})"),
            )
            print("\n" + reply)
        return 0

    if args.command == "mcp":
        return MCPToolServer(engine).serve_stdio()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
