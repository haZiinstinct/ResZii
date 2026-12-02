"""Crisp 2x HiDPI monochrome vector icons drawn purely via QtGui.QPainter.

Requires zero QtSvg dependency — works identically on Debian Bookworm Live ISO
(PySide6-Essentials) and Windows/macOS, matching WinZii & DoZii stroke aesthetics.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def make_pixmap(name: str, color: str = "#94A3B8", size: int = 16) -> QPixmap:
    """Render a crisp 2x retina monochrome line icon to a QPixmap."""
    scale = 2
    px = QPixmap(size * scale, size * scale)
    px.setDevicePixelRatio(scale)
    px.fill(Qt.GlobalColor.transparent)

    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color))
    pen.setWidthF(1.45)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Normalize drawing canvas to 0..16 coordinate space
    s = size / 16.0
    p.scale(s, s)

    if name == "dashboard":
        # Clean house outline (WinZii Dashboard icon)
        path = QPainterPath()
        path.moveTo(2.2, 7.6)
        path.lineTo(8.0, 2.4)
        path.lineTo(13.8, 7.6)
        p.drawPath(path)
        body = QPainterPath()
        body.moveTo(3.8, 6.8)
        body.lineTo(3.8, 13.4)
        body.lineTo(12.2, 13.4)
        body.lineTo(12.2, 6.8)
        p.drawPath(body)
        p.drawLine(QPointF(6.8, 13.4), QPointF(6.8, 9.8))
        p.drawLine(QPointF(6.8, 9.8), QPointF(9.2, 9.8))
        p.drawLine(QPointF(9.2, 9.8), QPointF(9.2, 13.4))

    elif name == "health":
        # Activity / ECG pulse inside subtle frame (WinZii Diagnose icon)
        p.drawRoundedRect(QRectF(2.0, 2.6, 12.0, 10.8), 2.2, 2.2)
        wave = QPainterPath()
        wave.moveTo(3.4, 8.2)
        wave.lineTo(5.6, 8.2)
        wave.lineTo(6.9, 5.2)
        wave.lineTo(8.8, 10.8)
        wave.lineTo(10.3, 8.2)
        wave.lineTo(12.6, 8.2)
        p.drawPath(wave)

    elif name == "rsync":
        # Twin circular sync arrows
        p.drawArc(QRectF(2.6, 2.6, 10.8, 10.8), 30 * 16, 135 * 16)
        p.drawArc(QRectF(2.6, 2.6, 10.8, 10.8), 210 * 16, 135 * 16)
        # Top-right arrowhead
        p.drawLine(QPointF(12.7, 5.3), QPointF(12.8, 2.7))
        p.drawLine(QPointF(12.7, 5.3), QPointF(10.2, 5.2))
        # Bottom-left arrowhead
        p.drawLine(QPointF(3.3, 10.7), QPointF(3.2, 13.3))
        p.drawLine(QPointF(3.3, 10.7), QPointF(5.8, 10.8))

    elif name == "clonezilla":
        # Stacked drive / block image symbol
        p.drawRoundedRect(QRectF(2.2, 2.6, 11.6, 4.6), 1.6, 1.6)
        p.drawRoundedRect(QRectF(2.2, 8.8, 11.6, 4.6), 1.6, 1.6)
        p.drawPoint(QPointF(11.3, 4.9))
        p.drawPoint(QPointF(11.3, 11.1))
        p.drawLine(QPointF(4.4, 4.9), QPointF(7.6, 4.9))
        p.drawLine(QPointF(4.4, 11.1), QPointF(7.6, 11.1))

    elif name == "ai":
        # Four-point sparkle + mini star (AI Rescue Commander)
        star = QPainterPath()
        star.moveTo(8.0, 1.8)
        star.quadTo(8.4, 7.6, 14.2, 8.0)
        star.quadTo(8.4, 8.4, 8.0, 14.2)
        star.quadTo(7.6, 8.4, 1.8, 8.0)
        star.quadTo(7.6, 7.6, 8.0, 1.8)
        p.drawPath(star)

    elif name == "rescue":
        # Shield with subtle cross/check (Systemrettung)
        shield = QPainterPath()
        shield.moveTo(8.0, 2.0)
        shield.lineTo(13.2, 4.1)
        shield.lineTo(13.2, 8.2)
        shield.quadTo(13.2, 12.1, 8.0, 14.2)
        shield.quadTo(2.8, 12.1, 2.8, 8.2)
        shield.lineTo(2.8, 4.1)
        shield.closeSubpath()
        p.drawPath(shield)
        p.drawLine(QPointF(5.8, 8.1), QPointF(7.4, 9.7))
        p.drawLine(QPointF(7.4, 9.7), QPointF(10.5, 6.4))

    elif name == "terminal":
        # Rounded terminal box with >_
        p.drawRoundedRect(QRectF(2.0, 2.6, 12.0, 10.8), 2.2, 2.2)
        p.drawLine(QPointF(4.6, 6.2), QPointF(6.8, 8.0))
        p.drawLine(QPointF(6.8, 8.0), QPointF(4.6, 9.8))
        p.drawLine(QPointF(8.3, 9.8), QPointF(11.4, 9.8))

    elif name == "book":
        # Open command library / handbook icon
        p.drawRoundedRect(QRectF(2.4, 2.6, 5.4, 10.8), 1.0, 1.0)
        p.drawRoundedRect(QRectF(8.2, 2.6, 5.4, 10.8), 1.0, 1.0)
        p.drawLine(QPointF(3.8, 5.4), QPointF(6.4, 5.4))
        p.drawLine(QPointF(3.8, 8.0), QPointF(6.4, 8.0))
        p.drawLine(QPointF(9.6, 5.4), QPointF(12.2, 5.4))
        p.drawLine(QPointF(9.6, 8.0), QPointF(12.2, 8.0))

    elif name == "search":
        # Magnifying glass (Ctrl+K)
        p.drawEllipse(QRectF(2.5, 2.5, 8.2, 8.2))
        p.drawLine(QPointF(9.6, 9.6), QPointF(13.5, 13.5))

    elif name == "host":
        # Minimal monitor/computer glyph
        p.drawRoundedRect(QRectF(2.2, 2.6, 11.6, 7.8), 1.5, 1.5)
        p.drawLine(QPointF(5.5, 13.0), QPointF(10.5, 13.0))
        p.drawLine(QPointF(8.0, 10.4), QPointF(8.0, 13.0))

    elif name == "key":
        # Key / API provider symbol
        p.drawEllipse(QRectF(2.2, 5.2, 5.2, 5.2))
        p.drawLine(QPointF(7.4, 7.8), QPointF(13.6, 7.8))
        p.drawLine(QPointF(11.2, 7.8), QPointF(11.2, 10.2))
        p.drawLine(QPointF(13.2, 7.8), QPointF(13.2, 9.8))

    elif name == "disk":
        # Storage platter
        p.drawRoundedRect(QRectF(2.4, 4.4, 11.2, 7.2), 2.0, 2.0)
        p.drawLine(QPointF(4.8, 8.0), QPointF(8.5, 8.0))
        p.drawPoint(QPointF(11.2, 8.0))

    elif name == "chevron_down":
        p.drawLine(QPointF(4.0, 6.0), QPointF(8.0, 10.0))
        p.drawLine(QPointF(8.0, 10.0), QPointF(12.0, 6.0))

    elif name == "chevron_up":
        p.drawLine(QPointF(4.0, 10.0), QPointF(8.0, 6.0))
        p.drawLine(QPointF(8.0, 6.0), QPointF(12.0, 10.0))

    else:
        p.drawEllipse(QRectF(4.0, 4.0, 8.0, 8.0))

    p.end()
    return px


def make_icon(name: str, color: str = "#94A3B8", size: int = 16) -> QIcon:
    """Create a QIcon from a vector-drawn monochrome pixmap."""
    return QIcon(make_pixmap(name, color=color, size=size))
