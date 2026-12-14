"""Histogram palette, with clipping warnings."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget)

from ...core import pixels as px
from .. import theme as theme_mod

BINS = 256

CHANNEL_COLORS = {
    "Red": QColor(228, 70, 70),
    "Green": QColor(80, 198, 90),
    "Blue": QColor(80, 140, 240),
    "Grey": QColor(205, 205, 210),
}


class HistogramView(QWidget):
    """Draws up to four overlaid channel curves."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(110)
        self.data: dict[str, np.ndarray] = {}
        self.log_scale = False
        self.clipped_shadows = 0.0
        self.clipped_highlights = 0.0

    def set_image(self, buf: np.ndarray | None, channels: tuple[str, ...]) -> None:
        self.data = {}
        if buf is None:
            self.update()
            return
        # Sub-sample large images: a histogram of every tenth pixel is
        # indistinguishable and far quicker on a 50-megapixel file.
        h, w = buf.shape[:2]
        step = max(1, int(np.sqrt(h * w / 400_000.0)))
        sample = buf[::step, ::step]
        alpha = sample[..., 3] > 0.01
        for name in channels:
            if name == "Grey":
                values = px.luma(sample)
            else:
                values = sample[..., {"Red": 0, "Green": 1, "Blue": 2}[name]]
            values = values[alpha]
            if values.size == 0:
                continue
            hist, _ = np.histogram(values, bins=BINS, range=(0.0, 1.0))
            self.data[name] = hist.astype(np.float32)
        grey = px.luma(sample)[alpha]
        if grey.size:
            self.clipped_shadows = float((grey <= 0.002).mean() * 100.0)
            self.clipped_highlights = float((grey >= 0.998).mean() * 100.0)
        self.update()

    def paintEvent(self, event):
        t = theme_mod.current
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(1, 1, -1, -1)
        p.fillRect(rect, QColor(t.input_bg))

        pen = QPen(QColor(t.border), 1)
        p.setPen(pen)
        for i in range(1, 4):
            x = rect.left() + rect.width() * i / 4.0
            p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))

        if not self.data:
            p.setPen(QColor(t.text_dim))
            p.drawText(rect, Qt.AlignCenter, "No image")
            return

        peak = max((h.max() for h in self.data.values() if h.size), default=1.0)
        peak = max(float(peak), 1.0)
        for name, hist in self.data.items():
            values = np.log1p(hist) / np.log1p(peak) if self.log_scale else hist / peak
            path = QPainterPath()
            path.moveTo(rect.left(), rect.bottom())
            for i, v in enumerate(values):
                x = rect.left() + rect.width() * i / (BINS - 1)
                y = rect.bottom() - float(v) * rect.height()
                path.lineTo(x, y)
            path.lineTo(rect.right(), rect.bottom())
            path.closeSubpath()
            colour = CHANNEL_COLORS.get(name, QColor(t.text))
            fill = QColor(colour)
            fill.setAlpha(90 if len(self.data) > 1 else 150)
            p.setPen(QPen(colour, 1.0))
            p.setBrush(fill)
            p.drawPath(path)

        # Clipping flags, the practical reason to keep a histogram open.
        if self.clipped_shadows > 0.1:
            p.fillRect(rect.left(), rect.top(), 4, 10, QColor(90, 140, 255))
        if self.clipped_highlights > 0.1:
            p.fillRect(rect.right() - 4, rect.top(), 4, 10, QColor(255, 120, 90))


class HistogramPalette(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)

        row = QHBoxLayout()
        self.channel = QComboBox()
        self.channel.addItems(["RGB", "Grey", "Red", "Green", "Blue"])
        self.channel.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.channel, 1)
        self.log = QCheckBox("Log")
        self.log.setToolTip("Logarithmic vertical scale, which shows sparse tones")
        self.log.toggled.connect(self._toggle_log)
        row.addWidget(self.log)
        lay.addLayout(row)

        self.view = HistogramView()
        lay.addWidget(self.view, 1)

        self.readout = QLabel("")
        self.readout.setStyleSheet(f"color: {theme_mod.current.text_dim};")
        lay.addWidget(self.readout)

    def _toggle_log(self, on: bool) -> None:
        self.view.log_scale = on
        self.view.update()

    def refresh(self) -> None:
        doc = self.app.document
        buf = doc.composite() if doc is not None else None
        choice = self.channel.currentText()
        channels = ("Red", "Green", "Blue") if choice == "RGB" else (choice,)
        self.view.set_image(buf, channels)
        if buf is None:
            self.readout.setText("")
            return
        shadows = self.view.clipped_shadows
        highlights = self.view.clipped_highlights
        parts = []
        if shadows > 0.05:
            parts.append(f"{shadows:.1f}% black")
        if highlights > 0.05:
            parts.append(f"{highlights:.1f}% blown")
        self.readout.setText("Clipped: " + ", ".join(parts) if parts else "No clipping")
