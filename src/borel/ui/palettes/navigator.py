"""Overview palette: a thumbnail of the whole image with the visible area marked."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QWidget

from ...core import pixels as px
from .. import theme as theme_mod


class OverviewView(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setMinimumHeight(120)
        self._pixmap: QPixmap | None = None
        self._image_rect = QRectF()

    def refresh(self) -> None:
        doc = self.app.document
        if doc is None:
            self._pixmap = None
            self.update()
            return
        buf = doc.composite()
        h, w = buf.shape[:2]
        step = max(1, int(max(w, h) / 320))
        small = np.ascontiguousarray(px.to_u8(buf[::step, ::step]))
        img = QImage(small.data, small.shape[1], small.shape[0],
                     small.shape[1] * 4, QImage.Format_RGBA8888).copy()
        self._pixmap = QPixmap.fromImage(img)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        t = theme_mod.current
        p.fillRect(self.rect(), QColor(t.input_bg))
        if self._pixmap is None:
            p.setPen(QColor(t.text_dim))
            p.drawText(self.rect(), Qt.AlignCenter, "No image")
            return
        area = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        scaled = self._pixmap.size().scaled(area.size().toSize(), Qt.KeepAspectRatio)
        self._image_rect = QRectF(
            area.center().x() - scaled.width() / 2.0,
            area.center().y() - scaled.height() / 2.0,
            scaled.width(), scaled.height())
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(self._image_rect.toRect(), self._pixmap)
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(self._image_rect)

        canvas = self.app.canvas
        doc = self.app.document
        if canvas is None or doc is None:
            return
        # Outline the part of the image currently on screen.
        vp = canvas.viewport().size()
        origin = canvas.image_origin()
        zoom = canvas.zoom
        vx0 = max(0.0, -origin.x() / zoom)
        vy0 = max(0.0, -origin.y() / zoom)
        vx1 = min(float(doc.width), (-origin.x() + vp.width()) / zoom)
        vy1 = min(float(doc.height), (-origin.y() + vp.height()) / zoom)
        sx = self._image_rect.width() / doc.width
        sy = self._image_rect.height() / doc.height
        view_rect = QRectF(self._image_rect.left() + vx0 * sx,
                           self._image_rect.top() + vy0 * sy,
                           (vx1 - vx0) * sx, (vy1 - vy0) * sy)
        p.setPen(QPen(QColor("#ffffff"), 1.4))
        p.drawRect(view_rect)
        p.setPen(QPen(QColor(0, 0, 0, 160), 1.0))
        p.drawRect(view_rect.adjusted(1, 1, -1, -1))

    def _scroll_to(self, pos: QPointF) -> None:
        doc = self.app.document
        canvas = self.app.canvas
        if doc is None or canvas is None or self._image_rect.isEmpty():
            return
        fx = (pos.x() - self._image_rect.left()) / self._image_rect.width()
        fy = (pos.y() - self._image_rect.top()) / self._image_rect.height()
        target = QPointF(min(max(fx, 0.0), 1.0) * doc.width,
                         min(max(fy, 0.0), 1.0) * doc.height)
        canvas._centre_on_point(target, canvas._viewport_centre())
        self.update()

    def mousePressEvent(self, event):
        self._scroll_to(event.position())

    def mouseMoveEvent(self, event):
        if event.buttons():
            self._scroll_to(event.position())


class OverviewPalette(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self.view = OverviewView(app)
        lay.addWidget(self.view, 1)

        self.zoom_slider = QSlider(Qt.Horizontal)
        self.zoom_slider.setRange(0, 1000)
        self.zoom_slider.setToolTip("Zoom")
        self.zoom_slider.valueChanged.connect(self._slider_changed)
        lay.addWidget(self.zoom_slider)

        self.label = QLabel("—")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        lay.addWidget(self.label)
        self._updating = False

    def refresh(self) -> None:
        self.view.refresh()
        canvas = self.app.canvas
        doc = self.app.document
        if canvas is None or doc is None:
            self.label.setText("—")
            return
        self._updating = True
        import math
        # Map zoom logarithmically, so the slider is usable at both ends.
        frac = (math.log(canvas.zoom) - math.log(0.01)) / (math.log(50.0) - math.log(0.01))
        self.zoom_slider.setValue(int(min(max(frac, 0.0), 1.0) * 1000))
        self._updating = False
        self.label.setText(f"{doc.width} × {doc.height} px — "
                           f"{canvas.zoom * 100:.0f}%")

    def _slider_changed(self, value: int) -> None:
        if self._updating or self.app.canvas is None:
            return
        import math
        zoom = math.exp(math.log(0.01) + (value / 1000.0) *
                        (math.log(50.0) - math.log(0.01)))
        self.app.canvas.set_zoom(zoom, self.app.canvas._viewport_centre())
