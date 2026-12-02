"""High-contrast dark Qt6 stylesheet for AI-Cilla Studio."""

DARK_STYLESHEET = """
QMainWindow, QDialog, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Inter", "DejaVu Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}

QFrame#Sidebar {
    background-color: #0b1120;
    border-right: 1px solid #1e293b;
}

QLabel#BrandTitle {
    font-size: 20px;
    font-weight: 700;
    color: #38bdf8;
    letter-spacing: 0.5px;
}

QLabel#BrandSubtitle {
    font-size: 11px;
    color: #94a3b8;
}

QLabel#SectionTitle {
    font-size: 18px;
    font-weight: 700;
    color: #f8fafc;
}

QPushButton {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}

QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #1e293b;
}

QPushButton[nav="true"] {
    text-align: left;
    padding: 11px 14px;
    background-color: transparent;
    border: none;
    border-radius: 6px;
    font-size: 13px;
}

QPushButton[nav="true"]:hover {
    background-color: #1e293b;
}

QPushButton[nav="true"][active="true"] {
    background-color: #0ea5e9;
    color: #0b1120;
    font-weight: 700;
}

QPushButton[variant="primary"] {
    background-color: #0284c7;
    border-color: #0ea5e9;
    color: #ffffff;
}

QPushButton[variant="primary"]:hover {
    background-color: #0ea5e9;
}

QPushButton[variant="success"] {
    background-color: #15803d;
    border-color: #22c55e;
    color: #ffffff;
}

QPushButton[variant="success"]:hover {
    background-color: #16a34a;
}

QPushButton[variant="danger"] {
    background-color: #b91c1c;
    border-color: #ef4444;
    color: #ffffff;
}

QPushButton[variant="danger"]:hover {
    background-color: #dc2626;
}

QLineEdit, QComboBox, QSpinBox, QTextEdit, QPlainTextEdit {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 8px;
}

QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QPlainTextEdit:focus {
    border-color: #38bdf8;
}

QGroupBox {
    border: 1px solid #1e293b;
    border-radius: 8px;
    margin-top: 12px;
    padding: 12px;
    font-weight: 600;
    color: #93c5fd;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}

QTableWidget {
    background-color: #111827;
    alternate-background-color: #1e293b;
    gridline-color: #1f2937;
    border: 1px solid #334155;
    border-radius: 6px;
    selection-background-color: #0369a1;
}

QHeaderView::section {
    background-color: #1e293b;
    color: #cbd5e1;
    padding: 6px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}

QProgressBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    text-align: center;
    height: 22px;
    font-weight: 700;
}

QProgressBar::chunk {
    background-color: #0ea5e9;
    border-radius: 5px;
}

QTabWidget::pane {
    border: 1px solid #1e293b;
    border-radius: 6px;
    background-color: #0f172a;
}

QTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    padding: 8px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
}

QTabBar::tab:selected {
    background-color: #0284c7;
    color: #ffffff;
    font-weight: 700;
}

QFrame#SafetyCard {
    background-color: #1e1b2e;
    border: 2px solid #f59e0b;
    border-radius: 8px;
    padding: 10px;
}

QStatusBar {
    background-color: #0b1120;
    color: #94a3b8;
    border-top: 1px solid #1e293b;
}
"""
