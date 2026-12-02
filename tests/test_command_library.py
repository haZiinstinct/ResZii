"""Tests for the ResZii Rescue Command Library (`reszii-help` / GUI CommandLibraryView)."""

from __future__ import annotations

from aicilla_core.command_library import (
    CATEGORIES,
    COMMAND_LIBRARY,
    cli_main,
    format_cli_library,
    search_commands,
)


def test_command_library_catalog_integrity() -> None:
    assert len(COMMAND_LIBRARY) >= 25
    assert len(CATEGORIES) >= 6
    seen_titles = set()
    for entry in COMMAND_LIBRARY:
        assert entry.category in CATEGORIES
        assert entry.title and entry.title not in seen_titles
        seen_titles.add(entry.title)
        assert entry.command.strip()
        assert entry.summary.strip()
        assert entry.flags_explained.strip()
        assert entry.risk in {"readonly", "write", "destructive"}


def test_command_library_search_and_category_filter() -> None:
    rsync_hits = search_commands(query="rsync")
    assert len(rsync_hits) >= 4
    assert any("exfat" in " ".join(e.tags).lower() or "modify-window=2" in e.command for e in rsync_hits)

    restore_hits = search_commands(query="restore")
    assert len(restore_hits) >= 2

    smart_hits = search_commands(query="smart", category="Datenträger & Diagnose")
    assert len(smart_hits) >= 1
    assert all(e.category == "Datenträger & Diagnose" for e in smart_hits)

    assert search_commands(query="zzznonexistentcommand999") == []


def test_command_library_cli_formatter_and_entrypoint(capsys) -> None:
    plain = format_cli_library(query="ddrescue", color=False)
    assert "ddrescue" in plain
    assert "Parameter:" in plain

    rc = cli_main(["--no-color", "claude"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "claude" in out.lower()

    rc_empty = cli_main(["--no-color", "zzznonexistentcommand999"])
    assert rc_empty == 0
    out_empty = capsys.readouterr().out
    assert "Keine Befehle gefunden" in out_empty
