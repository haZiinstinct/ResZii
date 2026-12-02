"""Reusable haZii-style UI primitives for ResZii Studio (WinZii / DoZii / VoZii patterns)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from html import escape
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QKeyEvent, QPainter, QPainterPath, QPen, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .icons import make_pixmap
from .theme import COLORS


# ---------------------------------------------------------------------------
# System Memory / ZRAM Telemetry Helper (zero external dependencies)
# ---------------------------------------------------------------------------
def read_memory_telemetry() -> dict[str, float | int | str]:
    """Read live RAM and ZRAM/Swap telemetry cleanly on Linux (and fallback on Windows/macOS)."""
    total_gb = 0.0
    used_gb = 0.0
    avail_gb = 0.0
    ram_pct = 0
    zram_total_gb = 0.0
    zram_used_gb = 0.0
    zram_pct = 0
    zram_active = False

    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        vals: dict[str, int] = {}
        try:
            for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if ":" not in line:
                    continue
                k, rest = line.split(":", 1)
                parts = rest.strip().split()
                if parts and parts[0].isdigit():
                    vals[k.strip()] = int(parts[0])  # KiB
        except OSError:
            pass

        total_kib = vals.get("MemTotal", 0)
        avail_kib = vals.get("MemAvailable", vals.get("MemFree", 0))
        if total_kib > 0:
            used_kib = max(0, total_kib - avail_kib)
            total_gb = total_kib / (1024 * 1024)
            used_gb = used_kib / (1024 * 1024)
            avail_gb = avail_kib / (1024 * 1024)
            ram_pct = round((used_kib / total_kib) * 100)

        swap_total = vals.get("SwapTotal", 0)
        swap_free = vals.get("SwapFree", 0)
        if swap_total > 0:
            zram_total_gb = swap_total / (1024 * 1024)
            zram_used_gb = max(0, swap_total - swap_free) / (1024 * 1024)
            zram_pct = round(((swap_total - swap_free) / swap_total) * 100)

        swaps_file = Path("/proc/swaps")
        if swaps_file.is_file():
            try:
                zram_active = "zram" in swaps_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
    else:
        try:
            import psutil  # noqa: PLC0415

            vm = psutil.virtual_memory()
            total_gb = vm.total / (1024**3)
            used_gb = vm.used / (1024**3)
            avail_gb = vm.available / (1024**3)
            ram_pct = round(vm.percent)
            sw = psutil.swap_memory()
            if sw.total > 0:
                zram_total_gb = sw.total / (1024**3)
                zram_used_gb = sw.used / (1024**3)
                zram_pct = round(sw.percent)
        except Exception:
            pass

    return {
        "ram_total_gb": total_gb,
        "ram_used_gb": used_gb,
        "ram_avail_gb": avail_gb,
        "ram_pct": max(0, min(100, ram_pct)),
        "zram_total_gb": zram_total_gb,
        "zram_used_gb": zram_used_gb,
        "zram_pct": max(0, min(100, zram_pct)),
        "zram_active": zram_active,
    }


# ---------------------------------------------------------------------------
# PulseDot (haZii Signature Pulsing Indicator)
# ---------------------------------------------------------------------------
class PulseDot(QWidget):
    """Subtle glowing dot echoing WinZii's WzPulseDot signature."""

    def __init__(
        self,
        color: str = COLORS["cyan"],
        size: int = 7,
        animate: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self._size = size
        self._alpha = 1.0
        self._direction = -1
        self.setFixedSize(size + 2, size + 2)

        self._timer: QTimer | None = None
        if animate:
            self._timer = QTimer(self)
            self._timer.setInterval(75)
            self._timer.timeout.connect(self._step)
            self._timer.start()

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def _step(self) -> None:
        self._alpha += self._direction * 0.035
        if self._alpha <= 0.30:
            self._alpha = 0.30
            self._direction = 1
        elif self._alpha >= 1.0:
            self._alpha = 1.0
            self._direction = -1
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(self._color)
        col.setAlphaF(self._alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        offset = 1.0
        p.drawEllipse(QRectF(offset, offset, self._size, self._size))
        p.end()


# ---------------------------------------------------------------------------
# StatusPill (Non-Clickable Header Badge)
# ---------------------------------------------------------------------------
class StatusPill(QFrame):
    """Rounded 999px status pill for the top header bar."""

    def __init__(
        self,
        text: str,
        variant: str = "cyan",
        show_dot: bool = False,
        icon_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("pill", variant)
        self.setFixedHeight(24)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 10, 0)
        layout.setSpacing(6)

        self._dot: PulseDot | None = None
        if show_dot:
            dot_col = {
                "cyan": COLORS["cyan"],
                "green": COLORS["green"],
                "amber": COLORS["amber"],
            }.get(variant, COLORS["cyan"])
            self._dot = PulseDot(color=dot_col, size=6, animate=(variant == "cyan"), parent=self)
            layout.addWidget(self._dot)
        elif icon_name:
            ico = QLabel()
            ico.setPixmap(make_pixmap(icon_name, color=COLORS["text_faint"], size=11))
            layout.addWidget(ico)

        text_color = {
            "host": COLORS["text_dim"],
            "cyan": COLORS["cyan"],
            "amber": COLORS["amber"],
            "green": COLORS["green"],
            "red": COLORS["red_text"],
        }.get(variant, COLORS["text_dim"])

        self.label = QLabel(text)
        self.label.setStyleSheet(
            f"font-family: 'JetBrains Mono', monospace; font-size: 10px; "
            f"font-weight: 700; color: {text_color}; background: transparent;"
        )
        layout.addWidget(self.label)

    def set_text(self, text: str) -> None:
        self.label.setText(text)


# ---------------------------------------------------------------------------
# PageHeader (Exact WinZii Section Header: // EYEBROW + H1 + Lead)
# ---------------------------------------------------------------------------
class PageHeader(QWidget):
    """Consistent haZii page header with optional right-aligned action controls."""

    def __init__(
        self,
        eyebrow: str,
        title: str,
        lead: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 10)
        outer.setSpacing(16)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        self.eyebrow_lbl = QLabel(eyebrow.upper())
        self.eyebrow_lbl.setObjectName("Eyebrow")
        text_col.addWidget(self.eyebrow_lbl)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("PageTitle")
        self.title_lbl.setWordWrap(True)
        text_col.addWidget(self.title_lbl)

        self.lead_lbl = QLabel(lead)
        self.lead_lbl.setObjectName("PageLead")
        self.lead_lbl.setWordWrap(True)
        text_col.addWidget(self.lead_lbl)

        outer.addLayout(text_col, 1)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setContentsMargins(0, 0, 0, 0)
        self.actions_layout.setSpacing(8)
        self.actions_layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        outer.addLayout(self.actions_layout)

    def add_action(self, widget: QWidget) -> None:
        self.actions_layout.addWidget(widget)


# ---------------------------------------------------------------------------
# BentoCard (Exact WinZii WzCardStatic: #12121A + // EYEBROW + KV Rows)
# ---------------------------------------------------------------------------
class BentoCard(QFrame):
    """Static dark bento card matching WinZii's dashboard & panel cards."""

    def __init__(
        self,
        eyebrow: str,
        title: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("BentoCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(18, 16, 18, 16)
        self.root_layout.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(8)

        hdr_text = QVBoxLayout()
        hdr_text.setContentsMargins(0, 0, 0, 0)
        hdr_text.setSpacing(4)

        self.eyebrow_lbl = QLabel(eyebrow.upper())
        self.eyebrow_lbl.setObjectName("Eyebrow")
        hdr_text.addWidget(self.eyebrow_lbl)

        self.title_lbl: QLabel | None = None
        if title:
            self.title_lbl = QLabel(title)
            self.title_lbl.setObjectName("CardTitle")
            self.title_lbl.setWordWrap(True)
            hdr_text.addWidget(self.title_lbl)

        header_row.addLayout(hdr_text, 1)
        self.header_actions = QHBoxLayout()
        self.header_actions.setContentsMargins(0, 0, 0, 0)
        self.header_actions.setSpacing(6)
        self.header_actions.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
        header_row.addLayout(self.header_actions)
        self.root_layout.addLayout(header_row)

        # Structured key-value container
        self._kv_container = QWidget()
        self._kv_grid = QGridLayout(self._kv_container)
        self._kv_grid.setContentsMargins(0, 2, 0, 0)
        self._kv_grid.setHorizontalSpacing(14)
        self._kv_grid.setVerticalSpacing(5)
        self._kv_grid.setColumnStretch(0, 0)
        self._kv_grid.setColumnStretch(1, 1)
        self._kv_row_count = 0
        self._kv_container.setVisible(False)
        self.root_layout.addWidget(self._kv_container)

        # Freeform body container
        self.body_layout = QVBoxLayout()
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(8)
        # Extra height goes to the body, so eyebrow and title stay together in stretched cards
        self.root_layout.addLayout(self.body_layout, 1)

    def set_title(self, text: str) -> None:
        if self.title_lbl is None:
            self.title_lbl = QLabel(text)
            self.title_lbl.setObjectName("CardTitle")
            self.title_lbl.setWordWrap(True)
            self.root_layout.insertWidget(1, self.title_lbl)
        else:
            self.title_lbl.setText(text)

    def clear_kv_rows(self) -> None:
        while self._kv_grid.count():
            item = self._kv_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._kv_row_count = 0
        self._kv_container.setVisible(False)

    def add_kv_row(
        self,
        label: str,
        value: str,
        value_color: str | None = None,
    ) -> QLabel:
        self._kv_container.setVisible(True)
        lbl = QLabel(label)
        lbl.setObjectName("KvLabel")
        lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        val = QLabel(value)
        val.setObjectName("KvValue")
        val.setWordWrap(True)
        val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        val.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        if value_color:
            val.setStyleSheet(
                f"font-family: 'JetBrains Mono', monospace; font-size: 12px; color: {value_color};"
            )

        self._kv_grid.addWidget(lbl, self._kv_row_count, 0)
        self._kv_grid.addWidget(val, self._kv_row_count, 1)
        self._kv_row_count += 1
        return val

    def add_progress_meter(self, percent: int, caption: str, color: str = COLORS["cyan"]) -> None:
        """Add a WinZii-style thin glowing meter bar spanning both KV columns."""
        self._kv_container.setVisible(True)
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 2, 0, 4)
        v.setSpacing(3)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(max(0, min(100, percent)))
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        bar.setStyleSheet(
            f"QProgressBar {{ background-color: rgba(255,255,255,0.08); border: none; border-radius: 2px; }}"
            f"QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}"
        )
        v.addWidget(bar)

        cap = QLabel(caption)
        cap.setObjectName("MonoMuted")
        v.addWidget(cap)

        self._kv_grid.addWidget(box, self._kv_row_count, 0, 1, 2)
        self._kv_row_count += 1


# ---------------------------------------------------------------------------
# SegmentedSwitch (VoZii / haZii Segmented Mode Toggle)
# ---------------------------------------------------------------------------
class SegmentedSwitch(QFrame):
    """Sleek segmented mode switcher (e.g. rsync vs Clonezilla)."""

    changed = Signal(int)

    def __init__(self, options: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SegmentedSwitch")
        self._buttons: list[QPushButton] = []
        self._current = 0

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(3)

        for idx, text in enumerate(options):
            btn = QPushButton(text.replace("&", "&&"))
            btn.setProperty("segment", "true")
            btn.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn.clicked.connect(lambda _=False, i=idx: self.set_current(i, emit=True))
            layout.addWidget(btn)
            self._buttons.append(btn)

        self.set_current(0, emit=False)

    def current_index(self) -> int:
        return self._current

    def set_current(self, index: int, emit: bool = False) -> None:
        if index < 0 or index >= len(self._buttons):
            return
        self._current = index
        for i, btn in enumerate(self._buttons):
            btn.setProperty("active", "true" if i == index else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if emit:
            self.changed.emit(index)


# ---------------------------------------------------------------------------
# HaziiCheckBox (Exact WinZii WzCheckBox with crisp dark checkmark on cyan)
# ---------------------------------------------------------------------------
class HaziiCheckBox(QCheckBox):
    """Custom-painted checkbox matching WinZii's 17x17px rounded box + crisp dark tick."""

    def __init__(self, label: str = "", parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMinimumHeight(22)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(17 + 9 + fm.horizontalAdvance(self.text()) + 6, max(22, fm.height() + 4))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        checked = self.isChecked()
        enabled = self.isEnabled()
        h = self.height()
        box = 17.0
        by = (h - box) / 2.0

        if not enabled:
            bg = QColor(COLORS["disabled_fill"])
            border = QColor(255, 255, 255, 22)
            txt = QColor(COLORS["disabled_text"])
        elif checked:
            bg = QColor(COLORS["cyan"])
            border = QColor(COLORS["cyan"])
            txt = QColor(COLORS["text"])
        else:
            bg = QColor(COLORS["bg_darker"])
            border = QColor(COLORS["border_control"])
            txt = QColor(COLORS["text"])

        p.setPen(QPen(border, 1.4))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0.7, by, box - 1.4, box - 1.4), 4.5, 4.5)

        if checked:
            tick = QPainterPath()
            tick.moveTo(4.5, by + 8.6)
            tick.lineTo(7.4, by + 11.6)
            tick.lineTo(12.6, by + 5.2)
            tick_pen = QPen(QColor(COLORS["bg_page"]), 2.0)
            tick_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            tick_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(tick_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(tick)

        p.setPen(txt)
        p.setFont(self.font())
        p.drawText(
            QRectF(box + 9.0, 0, self.width() - box - 9.0, h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )
        p.end()


# ---------------------------------------------------------------------------
# HaziiToggleSwitch (Exact WinZii WzToggle for Status Bar Dry-Run Toggle)
# ---------------------------------------------------------------------------
class HaziiToggleSwitch(QCheckBox):
    """Custom-painted 32x17px sliding pill toggle matching WinZii's Testmodus switch."""

    def __init__(self, label: str = "Testmodus", parent: QWidget | None = None) -> None:
        super().__init__(label, parent)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMinimumHeight(20)
        self.setStyleSheet(
            "QCheckBox { font-family: 'JetBrains Mono', monospace; font-size: 10.5px; color: #94A3B8; }"
        )

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text())
        return QSize(32 + 8 + text_w + 4, 20)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        checked = self.isChecked()
        h = self.height()
        track_w, track_h = 32, 17
        track_y = (h - track_h) / 2.0

        # Track
        if checked:
            track_bg = QColor(0, 212, 255, 28)
            track_border = QColor(0, 212, 255, 100)
            knob_col = QColor(COLORS["cyan"])
            text_col = QColor(COLORS["cyan"])
        else:
            track_bg = QColor(COLORS["bg_card_hover"])
            track_border = QColor(COLORS["border_control"])
            knob_col = QColor(COLORS["text_dim"])
            text_col = QColor(COLORS["text_dim"])

        p.setPen(QPen(track_border, 1.3))
        p.setBrush(track_bg)
        p.drawRoundedRect(QRectF(0.7, track_y, track_w - 1.4, track_h), track_h / 2.0, track_h / 2.0)

        # Knob
        knob_d = 11.0
        knob_y = track_y + (track_h - knob_d) / 2.0
        knob_x = (track_w - knob_d - 3.0) if checked else 3.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(knob_col)
        p.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))

        # Label text
        p.setPen(text_col)
        p.setFont(self.font())
        p.drawText(
            QRectF(track_w + 8, 0, self.width() - track_w - 8, h),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )
        p.end()


# ---------------------------------------------------------------------------
# ResourceTelemetryCard (Exact DoZii Sidebar Bottom Mini-Card)
# ---------------------------------------------------------------------------
class ResourceTelemetryCard(QFrame):
    """Compact DoZii-inspired sidebar telemetry widget: RAM, ZRAM, and AI provider status."""

    provider_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TelemetryCard")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # RAM row
        ram_top = QHBoxLayout()
        ram_top.setContentsMargins(0, 0, 0, 0)
        lbl_ram = QLabel("RAM")
        lbl_ram.setObjectName("MonoMuted")
        self.lbl_ram_pct = QLabel("– %")
        self.lbl_ram_pct.setStyleSheet(
            "font-family: 'JetBrains Mono', monospace; font-size: 10.5px; color: #E2E8F0; font-weight: 700;"
        )
        ram_top.addWidget(lbl_ram)
        ram_top.addStretch()
        ram_top.addWidget(self.lbl_ram_pct)
        layout.addLayout(ram_top)

        self.bar_ram = QProgressBar()
        self.bar_ram.setRange(0, 100)
        self.bar_ram.setValue(0)
        self.bar_ram.setTextVisible(False)
        self.bar_ram.setFixedHeight(4)
        layout.addWidget(self.bar_ram)

        self.lbl_ram_detail = QLabel("– / – GB")
        self.lbl_ram_detail.setObjectName("MonoMuted")
        layout.addWidget(self.lbl_ram_detail)

        # ZRAM / Swap row
        zram_top = QHBoxLayout()
        zram_top.setContentsMargins(0, 2, 0, 0)
        self.lbl_zram_name = QLabel("ZRAM")
        self.lbl_zram_name.setObjectName("MonoMuted")
        self.lbl_zram_pct = QLabel("–")
        self.lbl_zram_pct.setStyleSheet(
            "font-family: 'JetBrains Mono', monospace; font-size: 10.5px; color: #94A3B8;"
        )
        zram_top.addWidget(self.lbl_zram_name)
        zram_top.addStretch()
        zram_top.addWidget(self.lbl_zram_pct)
        layout.addLayout(zram_top)

        self.bar_zram = QProgressBar()
        self.bar_zram.setRange(0, 100)
        self.bar_zram.setValue(0)
        self.bar_zram.setTextVisible(False)
        self.bar_zram.setFixedHeight(4)
        layout.addWidget(self.bar_zram)

        # Hairline + Provider status button (DoZii style)
        div = QFrame()
        div.setObjectName("HairlineDivider")
        layout.addWidget(div)

        self.provider_row = QFrame()
        self.provider_row.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.provider_row.installEventFilter(self)
        pr = QHBoxLayout(self.provider_row)
        pr.setContentsMargins(0, 2, 0, 0)
        pr.setSpacing(7)

        self.provider_dot = PulseDot(color=COLORS["text_faint"], size=7, animate=False, parent=self)
        pr.addWidget(self.provider_dot, 0, Qt.AlignmentFlag.AlignTop)

        p_txt = QVBoxLayout()
        p_txt.setContentsMargins(0, 0, 0, 0)
        p_txt.setSpacing(1)
        self.lbl_provider_state = QLabel("Offline-Modus")
        self.lbl_provider_state.setStyleSheet(
            "font-family: 'Inter', sans-serif; font-size: 11.5px; font-weight: 600; color: #E2E8F0;"
        )
        self.lbl_provider_model = QLabel("100 % manuell bereit")
        self.lbl_provider_model.setObjectName("MonoMuted")
        p_txt.addWidget(self.lbl_provider_state)
        p_txt.addWidget(self.lbl_provider_model)
        pr.addLayout(p_txt, 1)

        layout.addWidget(self.provider_row)
        self.refresh_memory()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.provider_row and event.type() == QEvent.Type.MouseButtonRelease:
            self.provider_clicked.emit()
            return True
        return super().eventFilter(obj, event)

    def refresh_memory(self) -> None:
        stats = read_memory_telemetry()
        pct = int(stats["ram_pct"])
        self.bar_ram.setValue(pct)
        self.lbl_ram_pct.setText(f"{pct} %")
        total = float(stats["ram_total_gb"])
        used = float(stats["ram_used_gb"])
        if total > 0:
            self.lbl_ram_detail.setText(f"{used:.1f} / {total:.1f} GB")
        else:
            self.lbl_ram_detail.setText("n/v")

        z_total = float(stats["zram_total_gb"])
        z_pct = int(stats["zram_pct"])
        self.lbl_zram_name.setText("ZRAM" if stats["zram_active"] else "SWAP")
        if z_total > 0:
            self.bar_zram.setValue(z_pct)
            self.lbl_zram_pct.setText(f"{z_total:.1f} GB ({z_pct} %)")
        else:
            self.bar_zram.setValue(0)
            self.lbl_zram_pct.setText("inaktiv")

    def set_provider_status(self, configured: bool, provider: str, model: str) -> None:
        if configured:
            self.provider_dot.set_color(COLORS["green"])
            name_map = {
                "claude_cli": "Claude-Account",
                "anthropic": "Claude API",
            }
            self.lbl_provider_state.setText(name_map.get(provider, "Claude aktiv"))
            self.lbl_provider_model.setText(model or provider)
        else:
            self.provider_dot.set_color(COLORS["text_faint"])
            self.lbl_provider_state.setText("Offline-Modus")
            self.lbl_provider_model.setText("Claude verbinden (optional)")


# ---------------------------------------------------------------------------
# CollapsibleConsole (Exact WinZii Bottom // KONSOLE Drawer)
# ---------------------------------------------------------------------------
class CollapsibleConsole(QFrame):
    """Timestamped, color-coded collapsible session log drawer matching WinZii."""

    toggled = Signal(bool)  # True = collapsed

    _LEVEL_META: ClassVar[dict[str, tuple[str, str]]] = {
        "ok": ("[ok]", COLORS["green"]),
        "info": ("[ i ]", COLORS["text_dim"]),
        "warn": ("[ ! ]", COLORS["amber"]),
        "err": ("[err]", COLORS["red_text"]),
        "test": ("[dry]", COLORS["cyan"]),
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._collapsed = False
        self._plain_lines: list[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Clickable Header Bar (34px)
        self.header = QFrame()
        self.header.setObjectName("ConsoleHeader")
        self.header.setFixedHeight(34)
        self.header.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.header.installEventFilter(self)

        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(24, 0, 18, 0)
        hl.setSpacing(10)

        eyebrow = QLabel("// KONSOLE")
        eyebrow.setObjectName("Eyebrow")
        hl.addWidget(eyebrow)

        self.lbl_hint = QLabel("Klicken zum Ein- oder Ausklappen")
        self.lbl_hint.setObjectName("MonoMuted")
        hl.addWidget(self.lbl_hint)
        hl.addStretch()

        self.btn_copy = QPushButton("kopieren")
        self.btn_copy.setProperty("variant", "chip")
        self.btn_copy.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_copy.clicked.connect(self.copy_all)
        hl.addWidget(self.btn_copy)

        self.btn_clear = QPushButton("leeren")
        self.btn_clear.setProperty("variant", "chip")
        self.btn_clear.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_clear.clicked.connect(self.clear)
        hl.addWidget(self.btn_clear)

        self.lbl_chevron = QLabel()
        self.lbl_chevron.setPixmap(make_pixmap("chevron_down", color=COLORS["text_faint"], size=13))
        hl.addWidget(self.lbl_chevron)

        root.addWidget(self.header)

        # Rich monospace output
        self.view = QTextEdit()
        self.view.setObjectName("LogConsoleRich")
        self.view.setReadOnly(True)
        self.view.setMinimumHeight(96)
        root.addWidget(self.view, 1)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.header and event.type() == QEvent.Type.MouseButtonRelease:
            self.set_collapsed(not self._collapsed)
            return True
        return super().eventFilter(obj, event)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.view.setVisible(not collapsed)
        self.lbl_chevron.setPixmap(
            make_pixmap(
                "chevron_up" if collapsed else "chevron_down",
                color=COLORS["text_faint"],
                size=13,
            )
        )
        self.lbl_hint.setText(
            "Eingeklappt — klicken zum Öffnen"
            if collapsed
            else "Klicken zum Ein- oder Ausklappen"
        )
        if collapsed:
            self.setFixedHeight(34)
        else:
            self.setMinimumHeight(130)
            self.setMaximumHeight(16777215)
        self.toggled.emit(collapsed)

    def log(self, message: str, level: str = "info") -> None:
        """Append a timestamped, color-coded entry to the console."""
        ts = datetime.now().strftime("%H:%M:%S")
        tag, color = self._LEVEL_META.get(level, self._LEVEL_META["info"])
        clean_msg = message.rstrip("\n")
        plain = f"{ts} {tag}  {clean_msg}"
        self._plain_lines.append(plain)

        ts_html = f"<span style='color:{COLORS['text_faint']};'>{ts}</span>"
        body_col = color if level in {"ok", "warn", "err", "test"} else COLORS["text_dim"]
        tag_html = f"<span style='color:{color}; font-weight:700;'>{escape(tag)}</span>"
        msg_html = f"<span style='color:{body_col};'>{escape(clean_msg)}</span>"
        self.view.append(f"{ts_html} {tag_html}&nbsp;&nbsp;{msg_html}")
        self.view.moveCursor(QTextCursor.MoveOperation.End)

    def copy_all(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText("\n".join(self._plain_lines))
        self.log("Konsolenprotokoll in die Zwischenablage kopiert.", level="ok")

    def clear(self) -> None:
        self._plain_lines.clear()
        self.view.clear()


# ---------------------------------------------------------------------------
# CommandPaletteDialog (Exact WinZii Ctrl+K Quick Search Overlay)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PaletteEntry:
    title: str
    category: str
    keywords: str
    action: Callable[[], None]


class CommandPaletteDialog(QDialog):
    """Floating Ctrl+K quick-command search dialog matching WinZii's Core.Palette."""

    def __init__(self, entries: list[PaletteEntry], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entries = entries
        self._filtered: list[PaletteEntry] = list(entries)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Dialog
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedSize(560, 410)
        self._build_ui()
        self._refresh_list("")

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        shell = QFrame()
        shell.setObjectName("PaletteShell")
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        eyebrow = QLabel("// SCHNELLSUCHE")
        eyebrow.setObjectName("Eyebrow")
        hint = QLabel("↑↓ wählen · Enter ausführen · Esc schließen")
        hint.setObjectName("MonoMuted")
        top.addWidget(eyebrow)
        top.addStretch()
        top.addWidget(hint)
        layout.addLayout(top)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Seite oder Rettungsaktion suchen (z. B. SMART, rsync, Boot, Clonezilla)…")
        self.search_edit.textChanged.connect(self._refresh_list)
        self.search_edit.installEventFilter(self)
        layout.addWidget(self.search_edit)

        self.list_widget = QListWidget()
        self.list_widget.setObjectName("PaletteList")
        self.list_widget.itemActivated.connect(self._trigger_selected)
        self.list_widget.itemClicked.connect(self._trigger_selected)
        layout.addWidget(self.list_widget, 1)

        outer.addWidget(shell)
        self.search_edit.setFocus()

    def _refresh_list(self, query: str) -> None:
        q = query.strip().lower()
        self._filtered = [
            e
            for e in self._entries
            if not q
            or q in e.title.lower()
            or q in e.category.lower()
            or q in e.keywords.lower()
        ]
        self.list_widget.clear()
        for entry in self._filtered:
            item = QListWidgetItem(f"{entry.category}   ·   {entry.title}")
            self.list_widget.addItem(item)
        if self._filtered:
            self.list_widget.setCurrentRow(0)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search_edit and isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                row = min(self.list_widget.count() - 1, self.list_widget.currentRow() + 1)
                self.list_widget.setCurrentRow(row)
                return True
            if key == Qt.Key.Key_Up:
                row = max(0, self.list_widget.currentRow() - 1)
                self.list_widget.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._trigger_selected()
                return True
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def _trigger_selected(self) -> None:
        row = self.list_widget.currentRow()
        if 0 <= row < len(self._filtered):
            action = self._filtered[row].action
            self.accept()
            action()
