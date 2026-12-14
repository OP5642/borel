"""Curves dialog, with a draggable curve over the channel's histogram."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ...core import pixels as px
from ...ops.adjust import curve_lut
from .. import theme as theme_mod
from .base import AdjustmentDialog

CHANNELS = ("RGB", "Red", "Green", "Blue")
CHANNEL_KEYS = {"RGB": "rgb", "Red": "red", "Green": "green", "Blue": "blue"}
CHANNEL_COLORS = {"RGB": "#d8d8dc", "Red": "#e44646", "Green": "#50c65a",
                  "Blue": "#508cf0"}


class CurveEditor(QWidget):
    """A monotone spline through draggable control points."""

    curve_changed = Signal()

    GRAB = 9.0

    def __init__(self):
        super().__init__()
        self.setMinimumSize(260, 260)
        self.points: list[list[float]] = [[0.0, 0.0], [1.0, 1.0]]
        self.histogram: np.ndarray | None = None
        self.channel_color = QColor(CHANNEL_COLORS["RGB"])
        self._dragging = -1

    # --- geometry -------------------------------------------------------

    def plot_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(8, 8, -8, -8)

    def _to_view(self, x: float, y: float) -> QPointF:
        r = self.plot_rect()
        return QPointF(r.left() + x * r.width(), r.bottom() - y * r.height())

    def _to_curve(self, pos: QPointF) -> tuple[float, float]:
        r = self.plot_rect()
        x = (pos.x() - r.left()) / max(r.width(), 1.0)
        y = (r.bottom() - pos.y()) / max(r.height(), 1.0)
        return float(np.clip(x, 0.0, 1.0)), float(np.clip(y, 0.0, 1.0))

    # --- painting -------------------------------------------------------

    def paintEvent(self, event):
        t = theme_mod.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.plot_rect()
        p.fillRect(r, QColor(t.input_bg))

        if self.histogram is not None and self.histogram.max() > 0:
            norm = self.histogram / self.histogram.max()
            path = QPainterPath(QPointF(r.left(), r.bottom()))
            n = len(norm)
            for i, v in enumerate(norm):
                path.lineTo(r.left() + r.width() * i / (n - 1),
                            r.bottom() - float(v) * r.height() * 0.92)
            path.lineTo(r.right(), r.bottom())
            path.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 34))
            p.drawPath(path)

        pen = QPen(QColor(t.border), 1)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for i in range(1, 4):
            x = r.left() + r.width() * i / 4.0
            y = r.top() + r.height() * i / 4.0
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        p.drawRect(r)

        # The identity line, so deviation from "no change" is obvious.
        p.setPen(QPen(QColor(255, 255, 255, 55), 1, Qt.DashLine))
        p.drawLine(self._to_view(0, 0), self._to_view(1, 1))

        lut = curve_lut([tuple(pt) for pt in self.points])
        path = QPainterPath(self._to_view(0.0, float(lut[0])))
        n = len(lut)
        for i in range(1, n):
            path.lineTo(self._to_view(i / (n - 1), float(lut[i])))
        p.setPen(QPen(self.channel_color, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        for i, (x, y) in enumerate(self.points):
            pt = self._to_view(x, y)
            p.setPen(QPen(QColor("#1a1a1c"), 1.2))
            p.setBrush(QColor("#ffffff") if i != self._dragging
                       else QColor(theme_mod.current.accent))
            p.drawEllipse(pt, 4.2, 4.2)

    # --- interaction ------------------------------------------------------

    def _nearest(self, pos: QPointF) -> int:
        for i, (x, y) in enumerate(self.points):
            if (self._to_view(x, y) - pos).manhattanLength() < self.GRAB:
                return i
        return -1

    def mousePressEvent(self, event):
        pos = event.position()
        idx = self._nearest(pos)
        if event.button() == Qt.RightButton:
            # Right-click removes a point, but the ends must stay.
            if 0 < idx < len(self.points) - 1:
                del self.points[idx]
                self.curve_changed.emit()
                self.update()
            return
        if idx < 0:
            x, y = self._to_curve(pos)
            self.points.append([x, y])
            self.points.sort(key=lambda pt: pt[0])
            idx = next(i for i, pt in enumerate(self.points)
                       if abs(pt[0] - x) < 1e-9)
            self.curve_changed.emit()
        self._dragging = idx
        self.update()

    def mouseMoveEvent(self, event):
        if self._dragging < 0:
            return
        x, y = self._to_curve(event.position())
        i = self._dragging
        # End points keep their x, so the curve always spans the full range.
        if i == 0:
            x = 0.0
        elif i == len(self.points) - 1:
            x = 1.0
        else:
            lo = self.points[i - 1][0] + 0.004
            hi = self.points[i + 1][0] - 0.004
            x = float(np.clip(x, lo, hi))
        self.points[i] = [x, y]
        self.curve_changed.emit()
        self.update()

    def mouseReleaseEvent(self, event):
        self._dragging = -1
        self.update()

    def mouseDoubleClickEvent(self, event):
        self.reset()

    def reset(self) -> None:
        self.points = [[0.0, 0.0], [1.0, 1.0]]
        self.curve_changed.emit()
        self.update()

    def set_points(self, points) -> None:
        pts = [[float(x), float(y)] for x, y in points]
        self.points = pts if len(pts) >= 2 else [[0.0, 0.0], [1.0, 1.0]]
        self.update()


class CurvesDialog(AdjustmentDialog):
    """Curves: per-channel tone mapping."""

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
        for text, slot in (("Reset channel", self._reset_channel),
                           ("Reset all", self._reset_all)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)

        self.editor = CurveEditor()
        self.editor.curve_changed.connect(self._curve_edited)
        lay.addWidget(self.editor, 1)

        self.readout = QLabel("Click the curve to add a point; right-click removes one.")
        self.readout.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        lay.addWidget(self.readout)

        self._load_channel("RGB")
        return holder

    # --- channel handling -------------------------------------------------

    def _channel_changed(self, name: str) -> None:
        self._load_channel(name)

    def _load_channel(self, name: str) -> None:
        key = CHANNEL_KEYS[name]
        self.editor.set_points(self.values.get(key, ((0.0, 0.0), (1.0, 1.0))))
        self.editor.channel_color = QColor(CHANNEL_COLORS[name])
        self.editor.histogram = self._histogram(name)
        self.editor.update()

    def _histogram(self, name: str) -> np.ndarray:
        buf = self._preview_source
        h, w = buf.shape[:2]
        step = max(1, int(np.sqrt(h * w / 200_000.0)))
        sample = buf[::step, ::step]
        if name == "RGB":
            values = px.luma(sample)
        else:
            values = sample[..., {"Red": 0, "Green": 1, "Blue": 2}[name]]
        hist, _ = np.histogram(values, bins=256, range=(0.0, 1.0))
        return hist.astype(np.float32)

    def _curve_edited(self) -> None:
        key = CHANNEL_KEYS[self.channel.currentText()]
        self.values[key] = tuple(tuple(pt) for pt in self.editor.points)
        self._queue_recompute()

    def _reset_channel(self) -> None:
        self.editor.reset()

    def _reset_all(self) -> None:
        for key in CHANNEL_KEYS.values():
            self.values[key] = ((0.0, 0.0), (1.0, 1.0))
        self._load_channel(self.channel.currentText())
        self._queue_recompute()

    def _reset(self) -> None:
        self._reset_all()

    def _auto(self) -> None:
        """Set black and white points from the image, as an auto-levels would,
        but expressed as curve end points so you can refine them."""
        buf = self._preview_source
        y = px.luma(buf)
        lo = float(np.percentile(y, 0.2))
        hi = float(np.percentile(y, 99.8))
        if hi - lo < 0.02:
            return
        self.values["rgb"] = ((lo, 0.0), (hi, 1.0))
        self._load_channel("RGB")
        self.channel.setCurrentText("RGB")
        self._queue_recompute()
