"""Materials palette: foreground and background colour."""
from __future__ import annotations

import colorsys

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QConicalGradient, QLinearGradient, QPainter,
                           QPen, QRadialGradient)
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QToolButton, QVBoxLayout,
                               QWidget)

from .. import icons
from .. import theme as theme_mod

#: A starting set of swatches spanning the hues plus a neutral ramp.
DEFAULT_SWATCHES = [
    "#000000", "#404040", "#808080", "#bfbfbf", "#ffffff",
    "#d13b3b", "#d97b2a", "#d9c02a", "#5fb63a", "#2ab59a",
    "#2a7fd9", "#4b3ad1", "#8f3ad1", "#d13a9c", "#8a5a3a",
]


class ColorWheel(QWidget):
    """Hue ring with a saturation/lightness square inside it."""

    color_picked = Signal(QColor)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(132, 132)
        self._hue = 0.0
        self._sat = 1.0
        self._light = 0.5
        self._drag = None

    def set_color(self, c: QColor) -> None:
        h, s, l, _ = c.getHslF()
        self._hue = max(h, 0.0)
        self._sat = s
        self._light = l
        self.update()

    def current(self) -> QColor:
        return QColor.fromHslF(self._hue, self._sat, self._light)

    # --- geometry -------------------------------------------------------

    def _ring_rect(self) -> QRectF:
        side = min(self.width(), self.height()) - 4
        return QRectF((self.width() - side) / 2.0, (self.height() - side) / 2.0, side, side)

    def _ring_width(self) -> float:
        return max(10.0, self._ring_rect().width() * 0.11)

    def _square_rect(self) -> QRectF:
        r = self._ring_rect()
        inner = r.adjusted(self._ring_width() + 3, self._ring_width() + 3,
                           -(self._ring_width() + 3), -(self._ring_width() + 3))
        side = inner.width() / 1.42
        return QRectF(inner.center().x() - side / 2, inner.center().y() - side / 2,
                      side, side)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        ring = self._ring_rect()
        width = self._ring_width()

        gradient = QConicalGradient(ring.center(), 90.0)
        for i in range(13):
            t = i / 12.0
            gradient.setColorAt(t, QColor.fromHsvF((1.0 - t) % 1.0, 1.0, 1.0))
        p.setPen(QPen(gradient, width))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(ring.adjusted(width / 2, width / 2, -width / 2, -width / 2))

        # Hue marker
        angle = (90.0 - self._hue * 360.0) * 3.14159265 / 180.0
        import math
        radius = ring.width() / 2.0 - width / 2.0
        mx = ring.center().x() + math.cos(angle) * radius
        my = ring.center().y() - math.sin(angle) * radius
        p.setPen(QPen(QColor(255, 255, 255), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(mx, my), width / 2.0 - 1, width / 2.0 - 1)

        # Saturation / lightness square
        sq = self._square_rect()
        base = QColor.fromHsvF(self._hue, 1.0, 1.0)
        horizontal = QLinearGradient(sq.topLeft(), sq.topRight())
        horizontal.setColorAt(0.0, QColor(128, 128, 128))
        horizontal.setColorAt(1.0, base)
        p.setPen(Qt.NoPen)
        p.setBrush(horizontal)
        p.drawRect(sq)
        vertical = QLinearGradient(sq.topLeft(), sq.bottomLeft())
        vertical.setColorAt(0.0, QColor(255, 255, 255, 255))
        vertical.setColorAt(0.5, QColor(255, 255, 255, 0))
        vertical.setColorAt(0.5, QColor(0, 0, 0, 0))
        vertical.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.setBrush(vertical)
        p.drawRect(sq)
        p.setPen(QPen(QColor(theme_mod.current.border), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(sq)

        marker = QPointF(sq.left() + self._sat * sq.width(),
                         sq.top() + (1.0 - self._light) * sq.height())
        p.setPen(QPen(QColor(0, 0, 0), 2))
        p.drawEllipse(marker, 4, 4)
        p.setPen(QPen(QColor(255, 255, 255), 1))
        p.drawEllipse(marker, 4, 4)

    # --- input ----------------------------------------------------------

    def mousePressEvent(self, event):
        pos = event.position()
        if self._square_rect().contains(pos):
            self._drag = "square"
        else:
            self._drag = "ring"
        self._apply(pos)

    def mouseMoveEvent(self, event):
        if self._drag:
            self._apply(event.position())

    def mouseReleaseEvent(self, event):
        self._drag = None

    def _apply(self, pos: QPointF) -> None:
        import math

        if self._drag == "square":
            sq = self._square_rect()
            self._sat = min(max((pos.x() - sq.left()) / sq.width(), 0.0), 1.0)
            self._light = 1.0 - min(max((pos.y() - sq.top()) / sq.height(), 0.0), 1.0)
        else:
            c = self._ring_rect().center()
            angle = math.degrees(math.atan2(-(pos.y() - c.y()), pos.x() - c.x()))
            self._hue = ((90.0 - angle) % 360.0) / 360.0
        self.update()
        self.color_picked.emit(self.current())


class SwatchStrip(QWidget):
    swatch_clicked = Signal(QColor, bool)      # colour, is_right_button

    def __init__(self, colors=None):
        super().__init__()
        self.colors = [QColor(c) for c in (colors or DEFAULT_SWATCHES)]
        self.setFixedHeight(38)

    def paintEvent(self, event):
        p = QPainter(self)
        cols = 5
        rows = max(1, (len(self.colors) + cols - 1) // cols)
        w = self.width() / cols
        h = self.height() / rows
        for i, c in enumerate(self.colors):
            x = (i % cols) * w
            y = (i // cols) * h
            p.fillRect(QRectF(x, y, w, h), c)
            p.setPen(QPen(QColor(0, 0, 0, 90), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(x, y, w, h))

    def mousePressEvent(self, event):
        cols = 5
        rows = max(1, (len(self.colors) + cols - 1) // cols)
        col = int(event.position().x() / (self.width() / cols))
        row = int(event.position().y() / (self.height() / rows))
        idx = row * cols + col
        if 0 <= idx < len(self.colors):
            self.swatch_clicked.emit(self.colors[idx],
                                     event.button() == Qt.RightButton)


class ColorChips(QWidget):
    """Overlapping foreground and background chips with a swap control."""

    clicked = Signal(bool)        # True when the background chip was clicked
    swap_requested = Signal()
    reset_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(52)
        self.foreground = QColor("#000000")
        self.background = QColor("#ffffff")

    def _fg_rect(self) -> QRect:
        return QRect(4, 4, 30, 30)

    def _bg_rect(self) -> QRect:
        return QRect(20, 18, 30, 30)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        for rect, colour in ((self._bg_rect(), self.background),
                             (self._fg_rect(), self.foreground)):
            p.fillRect(rect, colour)
            p.setPen(QPen(QColor(theme_mod.current.border), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect)
        p.drawPixmap(self.width() - 22, 4,
                     icons.pixmap("rotate_right", 16, theme_mod.current.text_dim))

    def mousePressEvent(self, event):
        pos = event.position().toPoint()
        if QRect(self.width() - 24, 2, 20, 20).contains(pos):
            self.swap_requested.emit()
            return
        if self._fg_rect().contains(pos):
            self.clicked.emit(False)
        elif self._bg_rect().contains(pos):
            self.clicked.emit(True)

    def mouseDoubleClickEvent(self, event):
        self.reset_requested.emit()


class MaterialsPalette(QWidget):
    """Colour selection: wheel, swatches and the two active colours."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(5)

        self.wheel = ColorWheel()
        self.wheel.color_picked.connect(self._wheel_picked)
        lay.addWidget(self.wheel, 1)

        self.swatches = SwatchStrip()
        self.swatches.swatch_clicked.connect(self._swatch_clicked)
        lay.addWidget(self.swatches)

        row = QHBoxLayout()
        self.chips = ColorChips()
        self.chips.clicked.connect(self._chip_clicked)
        self.chips.swap_requested.connect(self.app.swap_colors)
        self.chips.reset_requested.connect(self.app.reset_colors)
        row.addWidget(self.chips)
        self.hexlabel = QLabel("#000000")
        self.hexlabel.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        self.hexlabel.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        row.addWidget(self.hexlabel, 1)
        lay.addLayout(row)

    def refresh(self) -> None:
        fg = self.app.foreground_qcolor()
        bg = self.app.background_qcolor()
        self.chips.foreground = fg
        self.chips.background = bg
        self.chips.update()
        self.hexlabel.setText(fg.name().upper())
        self.wheel.set_color(fg)

    def _wheel_picked(self, color: QColor) -> None:
        self.app.set_foreground_qcolor(color)

    def _swatch_clicked(self, color: QColor, right: bool) -> None:
        if right:
            self.app.set_background_qcolor(color)
        else:
            self.app.set_foreground_qcolor(color)

    def _chip_clicked(self, is_background: bool) -> None:
        self.app.choose_color_dialog(is_background)
