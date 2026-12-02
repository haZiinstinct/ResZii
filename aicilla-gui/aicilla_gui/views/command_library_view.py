"""Rescue Command Library View — searchable haZii-styled cheat-sheet with 1-click Copy & Send-to-Terminal."""

from __future__ import annotations

from aicilla_core.command_library import CATEGORIES, CommandEntry, search_commands
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..theme import COLORS
from ..widgets import BentoCard, PageHeader, StatusPill


class CommandLibraryView(QWidget):
    """Interactive searchable rescue command encyclopedia in authentic haZii BentoCard styling."""

    send_to_terminal = Signal(str)  # Prefills terminal input WITHOUT auto-executing for safety
    log_message = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._active_category = "Alle"
        self._cat_buttons: dict[str, QPushButton] = {}
        self._build_ui()
        self._render_entries()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top_wrap = QWidget()
        top_wrap.setObjectName("PageCanvas")
        top_l = QVBoxLayout(top_wrap)
        top_l.setContentsMargins(28, 22, 28, 12)
        top_l.setSpacing(10)

        header = PageHeader(
            "// WERKZEUG · NACHSCHLAGEWERK",
            "Befehls-Bibliothek",
            "Die wichtigsten Linux-Rettungs-, Backup-, Restore- und Claude-Befehle mit Erklärungen — kopieren oder sicher ins Terminal übernehmen.",
        )
        self.lbl_count = StatusPill("0 BEFEHLE", variant="cyan")
        header.add_action(self.lbl_count)
        top_l.addWidget(header)

        # Search input
        search_row = QHBoxLayout()
        search_row.setSpacing(10)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText(
            "Befehl, Aufgabe oder Parameter suchen (z. B. rsync, restore, exfat, smart, ddrescue, luks, claude)…"
        )
        self.search_edit.textChanged.connect(lambda _: self._render_entries())
        btn_clear = QPushButton("Zurücksetzen")
        btn_clear.setProperty("variant", "chip")
        btn_clear.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_clear.clicked.connect(self._reset_filters)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(btn_clear)
        top_l.addLayout(search_row)

        # Category filter chips (2 clean rows so zero horizontal overflow)
        cat_bar1 = QHBoxLayout()
        cat_bar1.setSpacing(6)
        cat_bar2 = QHBoxLayout()
        cat_bar2.setSpacing(6)

        short_labels = {
            "Alle": "Alle",
            "Datenträger & Diagnose": "Diagnose",
            "Backup & Restore (rsync)": "rsync Backup/Restore",
            "Images & Klonen (Clonezilla)": "Clonezilla / Partclone",
            "Datenrettung (ddrescue & TestDisk)": "ddrescue / TestDisk",
            "Mounten, LUKS & Netzwerk": "Mounts & LUKS",
            "Boot-Reparatur & Passwort": "Boot & Passwort",
            "Claude CLI & ResZii": "Claude & ResZii",
        }
        all_cats = ("Alle", *CATEGORIES)
        for idx, cat in enumerate(all_cats):
            btn = QPushButton(short_labels.get(cat, cat).replace("&", "&&"))
            btn.setProperty("segment", "true")
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _=False, c=cat: self._select_category(c))
            self._cat_buttons[cat] = btn
            if idx < 4:
                cat_bar1.addWidget(btn)
            else:
                cat_bar2.addWidget(btn)
        cat_bar1.addStretch()
        cat_bar2.addStretch()
        top_l.addLayout(cat_bar1)
        top_l.addLayout(cat_bar2)

        outer.addWidget(top_wrap)

        # Scrollable cards list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.cards_host = QWidget()
        self.cards_host.setObjectName("PageCanvas")
        self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.setContentsMargins(28, 4, 28, 20)
        self.cards_layout.setSpacing(12)
        self.cards_layout.addStretch()

        scroll.setWidget(self.cards_host)
        outer.addWidget(scroll, 1)

        self._sync_category_styles()

    def _select_category(self, category: str) -> None:
        self._active_category = category
        self._sync_category_styles()
        self._render_entries()

    def _reset_filters(self) -> None:
        self.search_edit.clear()
        self._select_category("Alle")

    def _sync_category_styles(self) -> None:
        for cat, btn in self._cat_buttons.items():
            btn.setProperty("active", "true" if cat == self._active_category else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _render_entries(self) -> None:
        while self.cards_layout.count() > 1:
            item = self.cards_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        entries = search_commands(query=self.search_edit.text(), category=self._active_category)
        self.lbl_count.set_text(f"{len(entries)} BEFEHLE")

        if not entries:
            empty = BentoCard("// KEINE TREFFER", "Kein passender Befehl gefunden")
            lbl = QLabel("Versuche einen anderen Suchbegriff wie 'rsync', 'restore', 'smart', 'ntfs' oder 'claude'.")
            lbl.setObjectName("PageLead")
            empty.body_layout.addWidget(lbl)
            self.cards_layout.insertWidget(0, empty)
            return

        for entry in entries:
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, self._build_entry_card(entry))

    def _build_entry_card(self, entry: CommandEntry) -> BentoCard:
        card = BentoCard(f"// {entry.category}", entry.title)

        risk_meta = {
            "readonly": ("READ-ONLY", "green"),
            "write": ("SCHREIBEND", "amber"),
            "destructive": ("DESTRUKTIV", "red"),
        }
        badge_txt, badge_var = risk_meta[entry.risk]
        pill = StatusPill(badge_txt, variant=badge_var)
        card.header_actions.addWidget(pill)

        # Command block
        cmd_lbl = QLabel(f"$ {entry.command}")
        cmd_lbl.setWordWrap(True)
        cmd_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        cmd_lbl.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {COLORS['cyan']}; "
            f"background-color: {COLORS['bg_darker']}; border: 1px solid {COLORS['border']}; "
            f"border-radius: 9px; padding: 9px 12px;"
        )
        card.body_layout.addWidget(cmd_lbl)

        # Plain-German explanation + flags
        desc = QLabel(entry.summary)
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color: {COLORS['text']}; font-size: 12.5px;")
        card.body_layout.addWidget(desc)

        flags_lbl = QLabel(f"Parameter: {entry.flags_explained}")
        flags_lbl.setWordWrap(True)
        flags_lbl.setObjectName("HintLabel")
        card.body_layout.addWidget(flags_lbl)

        # Action row: Copy + Send to Terminal (prefill only!)
        act_row = QHBoxLayout()
        act_row.setSpacing(8)
        btn_copy = QPushButton("Befehl kopieren")
        btn_copy.setProperty("variant", "chip")
        btn_copy.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_copy.clicked.connect(lambda _=False, c=entry.command, t=entry.title: self._copy_cmd(c, t))

        btn_term = QPushButton("Ins Terminal übernehmen")
        btn_term.setProperty("variant", "chip-primary")
        btn_term.setToolTip("Fügt den Befehl sicher ins Terminal-Eingabefeld ein (wird NICHT automatisch gestartet).")
        btn_term.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_term.clicked.connect(lambda _=False, c=entry.command, t=entry.title: self._send_cmd(c, t))

        act_row.addWidget(btn_copy)
        act_row.addWidget(btn_term)
        act_row.addStretch()
        card.body_layout.addLayout(act_row)

        return card

    def _copy_cmd(self, cmd: str, title: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(cmd)
        self.log_message.emit(f"Befehl kopiert ({title}): {cmd}", "ok")

    def _send_cmd(self, cmd: str, title: str) -> None:
        self.send_to_terminal.emit(cmd)
        self.log_message.emit(
            f"Befehl ins Terminal übernommen ({title}) — vor Enter bitte Gerätepfade prüfen!",
            "info",
        )
