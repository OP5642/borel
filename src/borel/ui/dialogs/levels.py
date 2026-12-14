"""Levels dialog: draggable input and output markers over the histogram."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

from ...core import pixels as px
from .. import theme as theme_mod
from .base import AdjustmentDialog

CHANNELS = ("RGB", "Red", "Green", "Blue")


class LevelsBar(QWidget):
    """Histogram with black / gamma / white markers, plus an output ramp."""

    values_changed = Signal()

    HIST_H = 110
    RAMP_H = 14
    MARKER = 7

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(self.HIST_H + self.RAMP_H * 2 + 34)
        self.histogram: np.ndarray | None = None
        self.in_black = 0.0
        self.in_gamma = 1.0
        self.in_white = 1.0
        self.out_black = 0.0
        self.out_white = 1.0
        self._drag: str | None = None

    # --- layout ---------------------------------------------------------

    def _hist_rect(self) -> QRectF:
        return QRectF(8, 4, max(self.width() - 16, 10), self.HIST_H)

    def _in_marker_y(self) -> float:
        return self._hist_rect().bottom() + 3

    def _out_rect(self) -> QRectF:
        r = self._hist_rect()
        return QRectF(r.left(), r.bottom() + self.MARKER * 2 + 8, r.width(), self.RAMP_H)

    def _x_for(self, value: float) -> float:
        r = self._hist_rect()
        return r.left() + float(np.clip(value, 0.0, 1.0)) * r.width()

    def _value_for(self, x: float) -> float:
        r = self._hist_rect()
        return float(np.clip((x - r.left()) / max(r.width(), 1.0), 0.0, 1.0))

    # --- painting -------------------------------------------------------

    def paintEvent(self, event):
        t = theme_mod.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        r = self._hist_rect()
        p.fillRect(r, QColor(t.input_bg))
        if self.histogram is not None and self.histogram.max() > 0:
            norm = self.histogram / self.histogram.max()
            path = QPainterPath(QPointF(r.left(), r.bottom()))
            n = len(norm)
            for i, v in enumerate(norm):
                path.lineTo(r.left() + r.width() * i / (n - 1),
                            r.bottom() - float(v) * r.height() * 0.94)
            path.lineTo(r.right(), r.bottom())
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(210, 210, 215, 150))
            p.drawPath(path)
        p.setPen(QPen(QColor(t.border), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(r)

        # Input markers: black, the gamma midpoint, and white.
        gamma_pos = self.in_black + (self.in_white - self.in_black) * _gamma_fraction(
            self.in_gamma)
        y = self._in_marker_y()
        for value, colour, key in ((self.in_black, QColor("#000000"), "in_black"),
                                   (gamma_pos, QColor("#9a9a9e"), "in_gamma"),
                                   (self.in_white, QColor("#ffffff"), "in_white")):
            self._draw_marker(p, self._x_for(value), y, colour)

        out = self._out_rect()
        grad = QLinearGradient(out.topLeft(), out.topRight())
        lo = QColor.fromRgbF(self.out_black, self.out_black, self.out_black)
        hi = QColor.fromRgbF(self.out_white, self.out_white, self.out_white)
        grad.setColorAt(0.0, lo)
        grad.setColorAt(1.0, hi)
        p.setPen(QPen(QColor(t.border), 1))
        p.setBrush(grad)
        p.drawRect(out)
        for value, colour in ((self.out_black, QColor("#000000")),
                              (self.out_white, QColor("#ffffff"))):
            self._draw_marker(p, self._x_for(value), out.bottom() + 3, colour)

    def _draw_marker(self, p: QPainter, x: float, y: float, colour: QColor) -> None:
        s = self.MARKER
        tri = QPolygonF([QPointF(x, y), QPointF(x - s * 0.62, y + s),
                         QPointF(x + s * 0.62, y + s)])
        p.setPen(QPen(QColor("#1a1a1c"), 1))
        p.setBrush(colour)
        p.drawPolygon(tri)

    # --- interaction ------------------------------------------------------

    def _hit(self, pos: QPointF) -> str | None:
        y = pos.y()
        in_y = self._in_marker_y()
        out_y = self._out_rect().bottom() + 3
        tol = 10.0
        gamma_pos = self.in_black + (self.in_white - self.in_black) * _gamma_fraction(
            self.in_gamma)
        if in_y - 4 <= y <= in_y + self.MARKER + 6:
            candidates = (("in_black", self.in_black), ("in_gamma", gamma_pos),
                          ("in_white", self.in_white))
        elif out_y - 4 <= y <= out_y + self.MARKER + 6:
            candidates = (("out_black", self.out_black), ("out_white", self.out_white))
        else:
            return None
        best, best_d = None, tol
        for key, value in candidates:
            d = abs(pos.x() - self._x_for(value))
            if d < best_d:
                best, best_d = key, d
        return best

    def mousePressEvent(self, event):
        self._drag = self._hit(event.position())

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return
        value = self._value_for(event.position().x())
        if self._drag == "in_black":
            self.in_black = min(value, self.in_white - 0.004)
        elif self._drag == "in_white":
            self.in_white = max(value, self.in_black + 0.004)
        elif self._drag == "in_gamma":
            span = max(self.in_white - self.in_black, 1e-4)
            frac = float(np.clip((value - self.in_black) / span, 0.02, 0.98))
            self.in_gamma = _fraction_gamma(frac)
        elif self._drag == "out_black":
            self.out_black = min(value, self.out_white - 0.004)
        elif self._drag == "out_white":
            self.out_white = max(value, self.out_black + 0.004)
        self.values_changed.emit()
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag = None


def _gamma_fraction(gamma: float) -> float:
    """Where the midtone marker sits for a given gamma."""
    return float(np.clip(0.5 ** gamma, 0.02, 0.98))


def _fraction_gamma(fraction: float) -> float:
    import math
    return float(np.clip(math.log(fraction) / math.log(0.5), 0.1, 9.99))


class LevelsDialog(AdjustmentDialog):
    def _build_controls(self) -> QWidget:
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        row = QHBoxLayout()
        row.addWidget(QLabel("Channel:"))
        self.channel = QComboBox()
        self.channel.addItems(CHANNELS)
        self.channel.currentTextChanged.connect(self._channel_changed)
        row.addWidget(self.channel)
        row.addStretch(1)
        reset = QPushButton("Reset")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        lay.addLayout(row)

        self.bar = LevelsBar()
        self.bar.values_changed.connect(self._bar_changed)
        lay.addWidget(self.bar)

        # Numeric entry under the markers, as a mirror of the handles.
        numbers = QHBoxLayout()
        numbers.setSpacing(8)
        self.spins: dict[str, QDoubleSpinBox] = {}
        for key, label, lo, hi, dec in (
            ("in_black", "Input black", 0.0, 1.0, 3),
            ("in_gamma", "Gamma", 0.1, 9.99, 2),
            ("in_white", "Input white", 0.0, 1.0, 3),
            ("out_black", "Output black", 0.0, 1.0, 3),
            ("out_white", "Output white", 0.0, 1.0, 3),
        ):
            column = QVBoxLayout()
            caption = QLabel(label)
            caption.setStyleSheet(f"color:{theme_mod.current.text_dim};")
            spin = QDoubleSpinBox()
            spin.setRange(lo, hi)
            spin.setDecimals(dec)
            spin.setSingleStep(0.01 if dec > 2 else 0.05)
            spin.setValue(float(self.values.get(key, 0.0)))
            spin.valueChanged.connect(lambda v, k=key: self._spin_changed(k, v))
            self.spins[key] = spin
            column.addWidget(caption)
            column.addWidget(spin)
            numbers.addLayout(column)
        lay.addLayout(numbers)

        self._sync_bar()
        return holder

    # --- syncing ---------------------------------------------------------

    def _channel_changed(self, name: str) -> None:
        self.values["channel"] = name
        self.bar.histogram = self._histogram(name)
        self.bar.update()
        self._queue_recompute()

    def _histogram(self, name: str) -> np.ndarray:
        buf = self._preview_source
        h, w = buf.shape[:2]
        step = max(1, int(np.sqrt(h * w / 200_000.0)))
        sample = buf[::step, ::step]
        values = (px.luma(sample) if name == "RGB"
                  else sample[..., {"Red": 0, "Green": 1, "Blue": 2}[name]])
        hist, _ = np.histogram(values, bins=256, range=(0.0, 1.0))
        return hist.astype(np.float32)

    def _sync_bar(self) -> None:
        self.bar.in_black = float(self.values.get("in_black", 0.0))
        self.bar.in_gamma = float(self.values.get("in_gamma", 1.0))
        self.bar.in_white = float(self.values.get("in_white", 1.0))
        self.bar.out_black = float(self.values.get("out_black", 0.0))
        self.bar.out_white = float(self.values.get("out_white", 1.0))
        self.bar.histogram = self._histogram(self.values.get("channel", "RGB"))
        self.bar.update()

    def _bar_changed(self) -> None:
        for key in ("in_black", "in_gamma", "in_white", "out_black", "out_white"):
            value = getattr(self.bar, key)
            self.values[key] = value
            spin = self.spins.get(key)
            if spin is not None:
                spin.blockSignals(True)
                spin.setValue(value)
                spin.blockSignals(False)
        self._queue_recompute()

    def _spin_changed(self, key: str, value: float) -> None:
        self.values[key] = float(value)
        self._sync_bar()
        self._queue_recompute()

    def _reset(self) -> None:
        self.values.update(self.spec.defaults())
        self.values["channel"] = self.channel.currentText()
        for key, spin in self.spins.items():
            spin.blockSignals(True)
            spin.setValue(float(self.values.get(key, 0.0)))
            spin.blockSignals(False)
        self._sync_bar()
        self._queue_recompute()

    def _auto(self) -> None:
        """Pick input black and white from the histogram's extremes."""
        name = self.channel.currentText()
        buf = self._preview_source
        values = (px.luma(buf) if name == "RGB"
                  else buf[..., {"Red": 0, "Green": 1, "Blue": 2}[name]])
        lo = float(np.percentile(values, 0.2))
        hi = float(np.percentile(values, 99.8))
        if hi - lo < 0.02:
            return
        self.values["in_black"] = lo
        self.values["in_white"] = hi
        self.values["in_gamma"] = 1.0
        for key in ("in_black", "in_white", "in_gamma"):
            self.spins[key].blockSignals(True)
            self.spins[key].setValue(self.values[key])
            self.spins[key].blockSignals(False)
        self._sync_bar()
        self._queue_recompute()
