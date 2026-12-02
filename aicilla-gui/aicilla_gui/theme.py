"""Authentic haZii Design System tokens, bundled OFL font loader, and Qt6 stylesheet for AI-Cilla Studio.

Derived 1:1 from the unified haZii visual language (WinZii / DoZii / VoZii / hazii.org):
- Obsidian/ink surfaces (#0A0A0F page, #06060A chrome/inputs, #12121A static cards)
- Electric cyan brand accent (#00D4FF) with subtle translucent active states
- WCAG 3:1 interactive borders (#59636F) and >= 4.5:1 text hierarchy
- Bundled Inter + JetBrains Mono OFL typography
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

# ---------------------------------------------------------------------------
# Color Tokens (exact match to WinZii Theme.xaml & hazii.org global.css)
# ---------------------------------------------------------------------------
COLORS: dict[str, str] = {
    # Surfaces
    "bg_page": "#0A0A0F",
    "bg_darker": "#06060A",
    "bg_card": "#12121A",
    "bg_card_hover": "#1A1A25",
    # Brand Accent (Electric Cyan)
    "cyan": "#00D4FF",
    "cyan_dim": "#00A8CC",
    "cyan_subtle": "rgba(0, 212, 255, 0.10)",
    "cyan_border": "rgba(0, 212, 255, 0.22)",
    "cyan_hover_border": "rgba(0, 212, 255, 0.45)",
    # Lines & Borders
    "border": "rgba(255, 255, 255, 0.08)",
    "border_strong": "rgba(255, 255, 255, 0.14)",
    "border_hover": "rgba(0, 212, 255, 0.35)",
    "border_control": "#59636F",
    # Interactive Button Faces
    "btn_face": "#1B1B26",
    "btn_face_hover": "#262634",
    "btn_face_press": "#101018",
    # Typography (WCAG AA >= 4.5:1 on all surfaces)
    "text_bright": "#F8FAFC",
    "text": "#E2E8F0",
    "text_dim": "#94A3B8",
    "text_faint": "#7E8CA0",
    # Disabled states (explicit contrast instead of dimmed opacity)
    "disabled_text": "#7E8CA0",
    "disabled_fill": "#171722",
    "disabled_fill_cyan": "#16323C",
    "disabled_text_cyan": "#8FBACB",
    # Semantic Status
    "green": "#22C55E",
    "green_subtle": "rgba(34, 197, 94, 0.10)",
    "green_border": "rgba(34, 197, 94, 0.30)",
    "amber": "#F59E0B",
    "amber_subtle": "rgba(245, 158, 11, 0.10)",
    "amber_border": "rgba(245, 158, 11, 0.35)",
    "red": "#EF4444",
    "red_text": "#FCA5A5",
    "red_subtle": "rgba(239, 68, 68, 0.12)",
    "red_border": "rgba(239, 68, 68, 0.42)",
}

FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"


def load_bundled_fonts(app: QApplication | None = None) -> tuple[str, str]:
    """Load bundled OFL Inter & JetBrains Mono fonts into Qt's font database.

    Returns resolved ``(sans_family, mono_family)`` names.
    """
    sans_family = "Inter"
    mono_family = "JetBrains Mono"

    if FONTS_DIR.is_dir():
        for font_file in sorted(FONTS_DIR.glob("*.ttf")):
            font_id = QFontDatabase.addApplicationFont(str(font_file))
            if font_id >= 0:
                families = QFontDatabase.applicationFontFamilies(font_id)
                for fam in families:
                    if "Inter" in fam:
                        sans_family = fam
                    elif "JetBrains" in fam:
                        mono_family = fam

    if app is not None:
        base_font = QFont(sans_family, 10)
        base_font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        app.setFont(base_font)
        # Apply deep obsidian dark QPalette globally so Qt never flashes a white
        # default background in QScrollArea viewports, dialogs, or popups.
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor(COLORS["bg_page"]))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(COLORS["text"]))
        pal.setColor(QPalette.ColorRole.Base, QColor(COLORS["bg_darker"]))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor(COLORS["bg_card"]))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(COLORS["bg_card"]))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor(COLORS["text"]))
        pal.setColor(QPalette.ColorRole.Text, QColor(COLORS["text"]))
        pal.setColor(QPalette.ColorRole.Button, QColor(COLORS["btn_face"]))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(COLORS["text"]))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["cyan"]))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor(COLORS["bg_page"]))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(COLORS["text_faint"]))
        app.setPalette(pal)

    return sans_family, mono_family


def build_stylesheet(
    sans_family: str = "Inter",
    mono_family: str = "JetBrains Mono",
) -> str:
    """Build the complete haZii Qt6 stylesheet with resolved font families."""
    c = COLORS
    sans = f'"{sans_family}", "DejaVu Sans", "Segoe UI", sans-serif'
    mono = f'"{mono_family}", "DejaVu Sans Mono", "Consolas", monospace'

    return f"""
/* ==========================================================================
   AI-Cilla Studio — haZii Design System (WinZii / DoZii / hazii.org)
   ========================================================================== */

QWidget {{
    background-color: transparent;
    color: {c["text"]};
    font-family: {sans};
    font-size: 13px;
}}

QMainWindow, QDialog, QDialog#HaziiDialog {{
    background-color: {c["bg_page"]};
    color: {c["text"]};
    font-family: {sans};
    font-size: 13px;
}}

QStackedWidget, QWidget#RightColumn, QWidget#PageCanvas {{
    background-color: {c["bg_page"]};
}}

QScrollArea {{
    border: none;
    background-color: {c["bg_page"]};
}}

QScrollArea > QWidget > QWidget {{
    background-color: {c["bg_page"]};
}}

QScrollArea#NavScroll, QScrollArea#NavScroll > QWidget > QWidget {{
    background-color: {c["bg_darker"]};
}}

QScrollArea#CardsScroll, QScrollArea#CardsScroll > QWidget > QWidget {{
    background-color: transparent;
}}

/* ---- Sidebar & Top/Bottom Chrome ---------------------------------------- */
QFrame#Sidebar {{
    background-color: {c["bg_darker"]};
    border-right: 1px solid {c["border"]};
}}

QFrame#HeaderBar {{
    background-color: {c["bg_page"]};
    border-bottom: 1px solid {c["border"]};
}}

QFrame#StatusFooter {{
    background-color: {c["bg_darker"]};
    border-top: 1px solid {c["border"]};
}}

QFrame#ConsoleHeader {{
    background-color: {c["bg_darker"]};
    border-top: 1px solid {c["border"]};
}}

QFrame#ConsoleHeader:hover {{
    background-color: #0B0B11;
}}

QFrame#HairlineDivider {{
    background-color: {c["border"]};
    max-height: 1px;
    min-height: 1px;
}}

/* ---- Typography Roles --------------------------------------------------- */
QLabel#BrandWordmark {{
    font-family: {mono};
    font-size: 23px;
    font-weight: 700;
    color: {c["text_bright"]};
}}

QLabel#BrandSubtitle {{
    font-family: {mono};
    font-size: 10px;
    color: {c["cyan"]};
}}

QLabel#Eyebrow {{
    font-family: {mono};
    font-size: 10px;
    font-weight: 700;
    color: {c["cyan"]};
    letter-spacing: 0.4px;
}}

QLabel#NavCategory {{
    font-family: {mono};
    font-size: 10px;
    font-weight: 700;
    color: {c["cyan"]};
    padding-left: 12px;
    padding-top: 10px;
    padding-bottom: 4px;
}}

QLabel#PageTitle {{
    font-family: {sans};
    font-size: 24px;
    font-weight: 700;
    color: {c["text_bright"]};
}}

QLabel#PageLead {{
    font-family: {sans};
    font-size: 13px;
    color: {c["text_dim"]};
}}

QLabel#CardTitle {{
    font-family: {sans};
    font-size: 15px;
    font-weight: 700;
    color: {c["text_bright"]};
}}

QLabel#KvLabel {{
    font-family: {sans};
    font-size: 11.5px;
    color: {c["text_dim"]};
}}

QLabel#KvValue {{
    font-family: {mono};
    font-size: 12px;
    color: {c["text"]};
}}

QLabel#HintLabel {{
    font-family: {sans};
    font-size: 11px;
    color: {c["text_faint"]};
}}

QLabel#MonoMuted {{
    font-family: {mono};
    font-size: 10.5px;
    color: {c["text_faint"]};
}}

QLabel#HaziiCredit {{
    font-family: {mono};
    font-size: 11px;
    color: {c["text_dim"]};
}}

QLabel#StatusText {{
    font-family: {mono};
    font-size: 10.5px;
    color: {c["text_dim"]};
}}

/* ---- Static Bento Cards & Notice Banners -------------------------------- */
QFrame#BentoCard {{
    background-color: {c["bg_card"]};
    border: 1px solid {c["border"]};
    border-radius: 14px;
}}

QFrame#TelemetryCard {{
    background-color: {c["bg_card"]};
    border: 1px solid {c["border"]};
    border-radius: 12px;
}}

QFrame#NoticeBanner {{
    background-color: {c["amber_subtle"]};
    border: 1px solid {c["amber_border"]};
    border-radius: 12px;
}}

QFrame#SafetyCard {{
    background-color: {c["bg_card"]};
    border: 1px solid {c["amber_border"]};
    border-left: 3px solid {c["amber"]};
    border-radius: 12px;
}}

QFrame#SafetyCard[destructive="true"] {{
    border: 1px solid {c["red_border"]};
    border-left: 3px solid {c["red"]};
}}

/* ---- Status Pills (non-clickable badges: "Eine Form, eine Bedeutung") --- */
QFrame[pill="host"] {{
    background-color: {c["bg_card"]};
    border: 1px solid {c["border"]};
    border-radius: 12px;
}}

QFrame[pill="cyan"] {{
    background-color: {c["cyan_subtle"]};
    border: 1px solid {c["cyan_border"]};
    border-radius: 12px;
}}

QFrame[pill="amber"] {{
    background-color: {c["amber_subtle"]};
    border: 1px solid {c["amber_border"]};
    border-radius: 12px;
}}

QFrame[pill="green"] {{
    background-color: {c["green_subtle"]};
    border: 1px solid {c["green_border"]};
    border-radius: 12px;
}}

QFrame[pill="red"] {{
    background-color: {c["red_subtle"]};
    border: 1px solid {c["red_border"]};
    border-radius: 12px;
}}

/* ---- Sidebar Navigation Buttons ----------------------------------------- */
QPushButton[nav="true"] {{
    text-align: left;
    padding: 9px 12px;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    color: {c["text_dim"]};
    font-family: {sans};
    font-size: 13px;
    font-weight: 500;
}}

QPushButton[nav="true"]:hover {{
    background-color: {c["bg_card_hover"]};
    color: {c["text"]};
}}

QPushButton[nav="true"]:pressed {{
    background-color: {c["btn_face_press"]};
}}

QPushButton[nav="true"][active="true"] {{
    background-color: {c["cyan_subtle"]};
    border: 1px solid {c["cyan_border"]};
    color: {c["cyan"]};
    font-weight: 700;
}}

/* ---- Buttons (4-tier haZii hierarchy: Primary / Secondary / Danger / Chip) */
QPushButton {{
    background-color: {c["btn_face"]};
    color: {c["text"]};
    border: 1px solid {c["border_control"]};
    border-radius: 10px;
    padding: 8px 16px;
    font-family: {sans};
    font-size: 13px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {c["btn_face_hover"]};
    border-color: {c["border_hover"]};
    color: {c["cyan"]};
}}

QPushButton:pressed {{
    background-color: {c["btn_face_press"]};
}}

QPushButton:focus {{
    border-color: {c["cyan"]};
}}

QPushButton:disabled {{
    background-color: {c["disabled_fill"]};
    border-color: {c["border"]};
    color: {c["disabled_text"]};
}}

/* Primary CTA: Solid Electric Cyan with Dark Ink */
QPushButton[variant="primary"], QPushButton[variant="success"] {{
    background-color: {c["cyan"]};
    border: 1px solid {c["cyan"]};
    color: {c["bg_page"]};
    font-weight: 700;
}}

QPushButton[variant="primary"]:hover, QPushButton[variant="success"]:hover {{
    background-color: #29DCFF;
    border-color: #29DCFF;
    color: {c["bg_page"]};
}}

QPushButton[variant="primary"]:pressed, QPushButton[variant="success"]:pressed {{
    background-color: {c["cyan_dim"]};
    border-color: {c["cyan_dim"]};
    color: {c["bg_page"]};
}}

QPushButton[variant="primary"]:disabled, QPushButton[variant="success"]:disabled {{
    background-color: {c["disabled_fill_cyan"]};
    border-color: {c["disabled_fill_cyan"]};
    color: {c["disabled_text_cyan"]};
}}

/* Danger CTA: Translucent Red Surface + Readable Light Red Text */
QPushButton[variant="danger"] {{
    background-color: {c["red_subtle"]};
    border: 1px solid {c["red_border"]};
    color: {c["red_text"]};
    font-weight: 600;
}}

QPushButton[variant="danger"]:hover {{
    background-color: rgba(239, 68, 68, 0.22);
    border-color: {c["red"]};
    color: #FEE2E2;
}}

QPushButton[variant="danger"]:pressed {{
    background-color: rgba(239, 68, 68, 0.08);
}}

QPushButton[variant="danger"]:disabled {{
    background-color: {c["disabled_fill"]};
    border-color: {c["border"]};
    color: {c["disabled_text"]};
}}

/* Chip Button: compact mono squircle (8px radius — never a pill) */
QPushButton[variant="chip"] {{
    font-family: {mono};
    font-size: 11px;
    color: {c["text_dim"]};
    background-color: {c["btn_face"]};
    border: 1px solid {c["border_control"]};
    border-radius: 8px;
    padding: 4px 10px;
}}

QPushButton[variant="chip"]:hover {{
    background-color: {c["btn_face_hover"]};
    border-color: {c["border_hover"]};
    color: {c["cyan"]};
}}

QPushButton[variant="chip"]:pressed {{
    background-color: {c["btn_face_press"]};
}}

QPushButton[variant="chip-danger"] {{
    font-family: {mono};
    font-size: 11px;
    color: {c["red_text"]};
    background-color: {c["red_subtle"]};
    border: 1px solid {c["red_border"]};
    border-radius: 8px;
    padding: 4px 10px;
}}

QPushButton[variant="chip-danger"]:hover {{
    background-color: rgba(239, 68, 68, 0.22);
    border-color: {c["red"]};
    color: #FEE2E2;
}}

QPushButton[variant="chip-primary"] {{
    font-family: {mono};
    font-size: 11px;
    font-weight: 700;
    color: {c["bg_page"]};
    background-color: {c["cyan"]};
    border: 1px solid {c["cyan"]};
    border-radius: 8px;
    padding: 4px 12px;
}}

QPushButton[variant="chip-primary"]:hover {{
    background-color: #29DCFF;
    border-color: #29DCFF;
    color: {c["bg_page"]};
}}

/* Segmented Mode Switch (VoZii / haZii style) */
QFrame#SegmentedSwitch {{
    background-color: {c["bg_darker"]};
    border: 1px solid {c["border"]};
    border-radius: 10px;
}}

QPushButton[segment="true"] {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: {c["text_dim"]};
    padding: 6px 14px;
    font-size: 12.5px;
    font-weight: 600;
}}

QPushButton[segment="true"]:hover {{
    color: {c["text"]};
    background-color: {c["bg_card_hover"]};
}}

QPushButton[segment="true"][active="true"] {{
    background-color: {c["cyan_subtle"]};
    border: 1px solid {c["cyan_border"]};
    color: {c["cyan"]};
    font-weight: 700;
}}

/* ---- Inputs, ComboBoxes, Text Views ------------------------------------- */
QLineEdit, QSpinBox {{
    background-color: {c["bg_darker"]};
    color: {c["text"]};
    border: 1px solid {c["border_control"]};
    border-radius: 9px;
    padding: 7px 10px;
    font-family: {mono};
    font-size: 12px;
    selection-background-color: {c["cyan"]};
    selection-color: {c["bg_page"]};
}}

QLineEdit:hover, QSpinBox:hover {{
    border-color: {c["border_hover"]};
}}

QLineEdit:focus, QSpinBox:focus {{
    border-color: {c["cyan"]};
}}

QLineEdit:disabled {{
    background-color: {c["disabled_fill"]};
    border-color: {c["border"]};
    color: {c["disabled_text"]};
}}

QComboBox {{
    background-color: {c["bg_darker"]};
    color: {c["text_bright"]};
    border: 1px solid {c["border_control"]};
    border-radius: 9px;
    padding: 7px 28px 7px 10px;
    font-family: {sans};
    font-size: 12.5px;
}}

QComboBox:hover {{
    border-color: {c["border_hover"]};
}}

QComboBox:focus {{
    border-color: {c["cyan"]};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {c["bg_card"]};
    color: {c["text"]};
    border: 1px solid {c["cyan_border"]};
    border-radius: 8px;
    padding: 4px;
    selection-background-color: {c["cyan_subtle"]};
    selection-color: {c["cyan"]};
    outline: none;
}}

QPlainTextEdit, QTextEdit, QTextBrowser {{
    background-color: {c["bg_darker"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    border-radius: 10px;
    padding: 8px 10px;
    selection-background-color: {c["cyan"]};
    selection-color: {c["bg_page"]};
}}

QPlainTextEdit#LogConsoleView {{
    background-color: {c["bg_darker"]};
    color: {c["text_dim"]};
    border: none;
    border-radius: 0px;
    font-family: {mono};
    font-size: 11px;
    padding: 6px 18px;
}}

QTextEdit#LogConsoleRich {{
    background-color: {c["bg_darker"]};
    color: {c["text_dim"]};
    border: none;
    border-radius: 0px;
    font-family: {mono};
    font-size: 11px;
    padding: 4px 18px;
}}

/* ---- CheckBoxes --------------------------------------------------------- */
QCheckBox {{
    spacing: 8px;
    color: {c["text"]};
    font-size: 12.5px;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 5px;
    background-color: {c["bg_darker"]};
    border: 1.5px solid {c["border_control"]};
}}

QCheckBox::indicator:hover {{
    border-color: {c["border_hover"]};
}}

QCheckBox::indicator:checked {{
    background-color: {c["cyan"]};
    border-color: {c["cyan"]};
}}

QCheckBox:disabled {{
    color: {c["disabled_text"]};
}}

/* ---- Tables (exact WinZii WzDataGrid) ----------------------------------- */
QTableWidget {{
    background-color: {c["bg_darker"]};
    alternate-background-color: rgba(255, 255, 255, 0.02);
    gridline-color: rgba(255, 255, 255, 0.05);
    border: 1px solid {c["border"]};
    border-radius: 10px;
    selection-background-color: {c["cyan_subtle"]};
    selection-color: {c["text_bright"]};
    font-size: 12px;
    outline: none;
}}

QTableWidget::item {{
    padding: 5px 10px;
    border: none;
}}

QTableWidget::item:hover {{
    background-color: {c["bg_card_hover"]};
}}

QTableWidget::item:selected {{
    background-color: {c["cyan_subtle"]};
    color: {c["text_bright"]};
}}

QHeaderView::section {{
    background-color: {c["bg_darker"]};
    color: {c["cyan"]};
    font-family: {mono};
    font-size: 10px;
    font-weight: 700;
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid {c["border"]};
    text-align: left;
}}

QTableCornerButton::section {{
    background-color: {c["bg_darker"]};
    border: none;
}}

/* ---- Progress Bars (slim electric cyan) --------------------------------- */
QProgressBar {{
    background-color: rgba(255, 255, 255, 0.07);
    border: none;
    border-radius: 3px;
    text-align: center;
    color: {c["text_bright"]};
    font-family: {mono};
    font-size: 10px;
    min-height: 6px;
    max-height: 6px;
}}

QProgressBar::chunk {{
    background-color: {c["cyan"]};
    border-radius: 3px;
}}

QProgressBar#JobProgressBar {{
    min-height: 16px;
    max-height: 16px;
    border-radius: 6px;
    border: 1px solid {c["border"]};
    background-color: {c["bg_darker"]};
    font-size: 10.5px;
    font-weight: 700;
}}

QProgressBar#JobProgressBar::chunk {{
    background-color: {c["cyan"]};
    border-radius: 5px;
}}

QProgressBar#BusyStripe {{
    min-height: 3px;
    max-height: 3px;
    background-color: transparent;
    border-radius: 0px;
}}

QProgressBar#BusyStripe::chunk {{
    background-color: {c["cyan"]};
    border-radius: 0px;
}}

/* ---- Tabs & GroupBoxes (legacy fallback styled in haZii look) ----------- */
QTabWidget::pane {{
    border: none;
    background-color: transparent;
    margin-top: 8px;
}}

QTabBar {{
    background-color: {c["bg_darker"]};
    border-radius: 10px;
}}

QTabBar::tab {{
    background-color: transparent;
    color: {c["text_dim"]};
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 7px 14px;
    margin-right: 4px;
    font-size: 12.5px;
    font-weight: 600;
}}

QTabBar::tab:hover {{
    background-color: {c["bg_card_hover"]};
    color: {c["text"]};
}}

QTabBar::tab:selected {{
    background-color: {c["cyan_subtle"]};
    border: 1px solid {c["cyan_border"]};
    color: {c["cyan"]};
    font-weight: 700;
}}

QGroupBox {{
    background-color: {c["bg_card"]};
    border: 1px solid {c["border"]};
    border-radius: 14px;
    margin-top: 14px;
    padding: 16px 14px 14px 14px;
    font-family: {mono};
    font-size: 11px;
    font-weight: 700;
    color: {c["cyan"]};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 14px;
    padding: 0 6px;
}}

/* ---- ScrollAreas & Slim Dark Scrollbars --------------------------------- */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px 0 2px 0;
}}

QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 0.25);
    border-radius: 3px;
    min-height: 28px;
    margin: 0 2px 0 2px;
}}

QScrollBar::handle:vertical:hover {{
    background: rgba(0, 212, 255, 0.45);
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0 2px 0 2px;
}}

QScrollBar::handle:horizontal {{
    background: rgba(255, 255, 255, 0.25);
    border-radius: 3px;
    min-width: 28px;
    margin: 2px 0 2px 0;
}}

QScrollBar::handle:horizontal:hover {{
    background: rgba(0, 212, 255, 0.45);
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0px;
}}

/* ---- Splitter ----------------------------------------------------------- */
QSplitter::handle:vertical {{
    background-color: transparent;
    height: 4px;
}}

QSplitter::handle:vertical:hover {{
    background-color: {c["cyan_border"]};
}}

/* ---- Command Palette Modal (Ctrl+K) ------------------------------------- */
QFrame#PaletteShell {{
    background-color: {c["bg_card"]};
    border: 1px solid {c["cyan_hover_border"]};
    border-radius: 16px;
}}

QListWidget#PaletteList {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QListWidget#PaletteList::item {{
    padding: 8px 12px;
    border-radius: 8px;
    border: 1px solid transparent;
    color: {c["text"]};
}}

QListWidget#PaletteList::item:hover {{
    background-color: {c["bg_card_hover"]};
}}

QListWidget#PaletteList::item:selected {{
    background-color: {c["cyan_subtle"]};
    border: 1px solid {c["cyan_border"]};
    color: {c["cyan"]};
}}

/* ---- Tooltips & Message Boxes ------------------------------------------- */
QToolTip {{
    background-color: {c["bg_card"]};
    color: {c["text"]};
    border: 1px solid {c["cyan_border"]};
    border-radius: 8px;
    padding: 6px 10px;
    font-family: {sans};
    font-size: 11.5px;
}}

QMessageBox {{
    background-color: {c["bg_page"]};
}}

QStatusBar {{
    background-color: {c["bg_darker"]};
    color: {c["text_dim"]};
    border-top: 1px solid {c["border"]};
}}
"""


DARK_STYLESHEET = build_stylesheet()
