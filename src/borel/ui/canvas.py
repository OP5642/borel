"""The image canvas: zoom, pan, overlays and tool input routing."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal, QTimer
from PySide6.QtGui import (QBrush, QColor, QCursor, QImage, QPainter, QPen,
                           QPixmap, QTransform)
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

from ..core import pixels as px
from . import theme as theme_mod

#: Zoom steps offered by the zoom controls and Ctrl+/Ctrl-.
ZOOM_STEPS = (0.01, 0.02, 0.03, 0.05, 0.08, 0.12, 0.17, 0.25, 0.33, 0.5, 0.66,
              1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0, 24.0, 32.0, 50.0)


def numpy_to_qimage(buf: np.ndarray, display_transform=None) -> QImage:
    """Convert float32 RGBA to a QImage, applying any display profile."""
    rgb = px.to_u8(buf[..., :3])
    if display_transform is not None and display_transform.active:
        rgb = display_transform.apply_u8(rgb)
    alpha = px.to_u8(buf[..., 3:4])
    rgba = np.concatenate([rgb, alpha], axis=2)
    rgba = np.ascontiguousarray(rgba)
    h, w = rgba.shape[:2]
    img = QImage(rgba.data, w, h, w * 4, QImage.Format_RGBA8888)
    img = img.copy()                 # detach from the numpy buffer
    return img


class Canvas(QAbstractScrollArea):
    """Displays one document.  Tools receive image-space coordinates."""

    zoom_changed = Signal(float)
    cursor_moved = Signal(float, float)      # image coordinates
    cursor_left = Signal()
    modified = Signal()

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.tool = None
        self.display_transform = None

        self._zoom = 1.0
        self._fit_on_resize = True
        self._image: QImage | None = None
        self._image_dirty = True
        self._preview: np.ndarray | None = None
        self._panning = False
        self._pan_origin = QPoint()
        self._space_held = False
        self._ants_offset = 0.0
        self._overlay_paint = None       # callback(painter, canvas) from a tool

        self.show_grid = False
        self.show_guides = True
        self.guides: list[tuple[str, float]] = []    # ("h"|"v", position)

        self.setViewport(QWidget())
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.horizontalScrollBar().valueChanged.connect(self.viewport().update)
        self.verticalScrollBar().valueChanged.connect(self.viewport().update)

        self._checker = self._make_checker()
        self._ants_timer = QTimer(self)
        self._ants_timer.setInterval(90)
        self._ants_timer.timeout.connect(self._tick_ants)

    # --- document -------------------------------------------------------

    def set_document(self, doc) -> None:
        self.doc = doc
        self.invalidate()
        self.zoom_to_fit()

    def invalidate(self) -> None:
        """The composite changed; rebuild the cached QImage on next paint."""
        self._image_dirty = True
        self._update_ants()
        self.viewport().update()

    def set_preview(self, buf) -> None:
        """Show `buf` in place of the composite while a dialog is open."""
        self._preview = buf
        self._image_dirty = True
        self.viewport().update()

    def clear_preview(self) -> None:
        if self._preview is not None:
            self._preview = None
            self._image_dirty = True
            self.viewport().update()

    def _ensure_image(self) -> QImage:
        if self._image_dirty or self._image is None:
            source = self._preview if self._preview is not None else self.doc.composite()
            self._image = numpy_to_qimage(source, self.display_transform)
            self._image_dirty = False
        return self._image

    # --- zoom and scroll --------------------------------------------------

    @property
    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, value: float, anchor: QPointF | None = None) -> None:
        value = float(np.clip(value, ZOOM_STEPS[0], ZOOM_STEPS[-1]))
        if abs(value - self._zoom) < 1e-9:
            return
        # Keep the point under the cursor fixed while zooming.
        img_anchor = self.to_image(anchor) if anchor is not None else None
        self._zoom = value
        self._fit_on_resize = False
        self._update_scrollbars()
        if img_anchor is not None and anchor is not None:
            self._centre_on_point(img_anchor, anchor)
        self.zoom_changed.emit(value)
        self.viewport().update()

    def zoom_in(self) -> None:
        for s in ZOOM_STEPS:
            if s > self._zoom * 1.001:
                self.set_zoom(s, self._viewport_centre())
                return

    def zoom_out(self) -> None:
        for s in reversed(ZOOM_STEPS):
            if s < self._zoom * 0.999:
                self.set_zoom(s, self._viewport_centre())
                return

    def zoom_to_fit(self) -> None:
        vp = self.viewport().size()
        if self.doc.width <= 0 or self.doc.height <= 0:
            return
        margin = 16
        fit = min((vp.width() - margin) / self.doc.width,
                  (vp.height() - margin) / self.doc.height)
        self._zoom = float(np.clip(fit, ZOOM_STEPS[0], 1.0 if fit > 1.0 else ZOOM_STEPS[-1]))
        self._fit_on_resize = True
        self._update_scrollbars()
        self.zoom_changed.emit(self._zoom)
        self.viewport().update()

    def zoom_actual(self) -> None:
        self.set_zoom(1.0, self._viewport_centre())

    def _viewport_centre(self) -> QPointF:
        s = self.viewport().size()
        return QPointF(s.width() / 2.0, s.height() / 2.0)

    def _scaled_size(self) -> tuple[int, int]:
        return (int(round(self.doc.width * self._zoom)),
                int(round(self.doc.height * self._zoom)))

    def _update_scrollbars(self) -> None:
        w, h = self._scaled_size()
        vp = self.viewport().size()
        for bar, total, visible in ((self.horizontalScrollBar(), w, vp.width()),
                                    (self.verticalScrollBar(), h, vp.height())):
            bar.blockSignals(True)
            bar.setPageStep(visible)
            bar.setSingleStep(max(1, visible // 20))
            bar.setRange(0, max(0, total - visible))
            bar.blockSignals(False)

    def _centre_on_point(self, img_point: QPointF, view_point: QPointF) -> None:
        target_x = img_point.x() * self._zoom - view_point.x()
        target_y = img_point.y() * self._zoom - view_point.y()
        self.horizontalScrollBar().setValue(int(round(target_x)))
        self.verticalScrollBar().setValue(int(round(target_y)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit_on_resize:
            self.zoom_to_fit()
        else:
            self._update_scrollbars()

    # --- coordinate mapping -------------------------------------------------

    def image_origin(self) -> QPointF:
        """Top-left of the image in viewport coordinates."""
        w, h = self._scaled_size()
        vp = self.viewport().size()
        x = (vp.width() - w) / 2.0 if w <= vp.width() else -self.horizontalScrollBar().value()
        y = (vp.height() - h) / 2.0 if h <= vp.height() else -self.verticalScrollBar().value()
        return QPointF(x, y)

    def to_image(self, pos: QPointF) -> QPointF:
        o = self.image_origin()
        return QPointF((pos.x() - o.x()) / self._zoom, (pos.y() - o.y()) / self._zoom)

    def to_view(self, pos: QPointF) -> QPointF:
        o = self.image_origin()
        return QPointF(pos.x() * self._zoom + o.x(), pos.y() * self._zoom + o.y())

    def view_transform(self) -> QTransform:
        o = self.image_origin()
        t = QTransform()
        t.translate(o.x(), o.y())
        t.scale(self._zoom, self._zoom)
        return t

    # --- tools ----------------------------------------------------------

    def set_tool(self, tool) -> None:
        if self.tool is not None:
            self.tool.deactivate(self)
        self.tool = tool
        self._overlay_paint = None
        if tool is not None:
            tool.activate(self)
            self.viewport().setCursor(tool.cursor())
        else:
            self.viewport().setCursor(Qt.ArrowCursor)
        self.viewport().update()

    def set_overlay_painter(self, fn) -> None:
        self._overlay_paint = fn
        self.viewport().update()

    # --- painting -----------------------------------------------------------

    def _make_checker(self) -> QPixmap:
        """The transparency chequerboard, drawn once and tiled."""
        size = 16
        pm = QPixmap(size * 2, size * 2)
        light, dark = QColor("#8a8a8e"), QColor("#6e6e72")
        p = QPainter(pm)
        p.fillRect(pm.rect(), light)
        p.fillRect(QRect(0, 0, size, size), dark)
        p.fillRect(QRect(size, size, size, size), dark)
        p.end()
        return pm

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        t = theme_mod.current
        p.fillRect(event.rect(), QColor(t.surround))

        img = self._ensure_image()
        o = self.image_origin()
        w, h = self._scaled_size()
        target = QRectF(o.x(), o.y(), w, h)

        # Chequerboard only where the image is actually transparent.
        p.save()
        p.setClipRect(target)
        p.setBrushOrigin(QPoint(int(o.x()), int(o.y())))
        p.fillRect(target, QBrush(self._checker))
        p.restore()

        # Below 100% a smooth filter avoids aliasing; above it, show the
        # real pixels rather than a blurred guess.
        p.setRenderHint(QPainter.SmoothPixmapTransform, self._zoom < 1.0)
        p.drawImage(target, img, QRectF(0, 0, img.width(), img.height()))

        p.setRenderHint(QPainter.Antialiasing, True)
        self._paint_edge(p, target)
        if self.show_grid and self._zoom >= 4.0:
            self._paint_pixel_grid(p, target)
        if self.show_guides:
            self._paint_guides(p, o)
        self._paint_selection(p)
        if self._overlay_paint is not None:
            p.save()
            self._overlay_paint(p, self)
            p.restore()
        if self.tool is not None:
            p.save()
            self.tool.paint_overlay(p, self)
            p.restore()

    def _paint_edge(self, p: QPainter, target: QRectF) -> None:
        pen = QPen(QColor(0, 0, 0, 150), 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(target.adjusted(-0.5, -0.5, 0.5, 0.5))

    def _paint_pixel_grid(self, p: QPainter, target: QRectF) -> None:
        pen = QPen(QColor(255, 255, 255, 40), 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        step = self._zoom
        x = target.left()
        while x < target.right():
            p.drawLine(QPointF(x, target.top()), QPointF(x, target.bottom()))
            x += step
        y = target.top()
        while y < target.bottom():
            p.drawLine(QPointF(target.left(), y), QPointF(target.right(), y))
            y += step

    def _paint_guides(self, p: QPainter, o: QPointF) -> None:
        if not self.guides:
            return
        pen = QPen(QColor("#2f9fd1"), 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        vp = self.viewport().rect()
        for axis, pos in self.guides:
            if axis == "h":
                y = o.y() + pos * self._zoom
                p.drawLine(QPointF(vp.left(), y), QPointF(vp.right(), y))
            else:
                x = o.x() + pos * self._zoom
                p.drawLine(QPointF(x, vp.top()), QPointF(x, vp.bottom()))

    def _paint_selection(self, p: QPainter) -> None:
        """Marching ants: the selection outline, alternating light and dark so
        the marquee stays visible over any image."""
        sel = self.doc.selection
        if not sel.active:
            return
        key = (id(sel.mask), self.doc.width, self.doc.height)
        if self._ants_key != key:
            outline = sel.outline_mask()
            if outline is None or not outline.any():
                return
            self._build_ants(outline, key)
        if not self._ants_pixmaps:
            return
        o = self.image_origin()
        w, h = self._scaled_size()
        phase = int(self._ants_offset) // 4 % 2
        pm = self._ants_pixmaps[phase]
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawPixmap(QRectF(o.x(), o.y(), w, h), pm,
                     QRectF(0, 0, pm.width(), pm.height()))
        p.restore()

    _ants_pixmaps: tuple = ()
    _ants_key = None

    def _build_ants(self, outline: np.ndarray, key) -> None:
        h, w = outline.shape
        alpha = (outline.astype(np.uint8) * 255)
        pixmaps = []
        for value in (255, 0):
            rgba = np.zeros((h, w, 4), dtype=np.uint8)
            rgba[..., :3] = value
            rgba[..., 3] = alpha
            rgba = np.ascontiguousarray(rgba)
            img = QImage(rgba.data, w, h, w * 4, QImage.Format_RGBA8888).copy()
            pixmaps.append(QPixmap.fromImage(img))
        self._ants_pixmaps = tuple(pixmaps)
        self._ants_key = key

    def _update_ants(self) -> None:
        if self.doc.selection.active:
            if not self._ants_timer.isActive():
                self._ants_timer.start()
        else:
            self._ants_timer.stop()
            self._ants_pixmaps = ()
            self._ants_key = None

    def _tick_ants(self) -> None:
        self._ants_offset = (self._ants_offset + 1.0) % 8.0
        self.viewport().update()

    # --- input ------------------------------------------------------------

    def _is_pan_event(self, event) -> bool:
        return (event.buttons() & Qt.MiddleButton) or self._space_held

    def mousePressEvent(self, event):
        pos = event.position()
        if event.button() == Qt.MiddleButton or self._space_held:
            self._panning = True
            self._pan_origin = event.position().toPoint()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        if self.tool is not None:
            self.tool.mouse_press(self, self.to_image(pos), event)
        self.setFocus()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._panning:
            delta = event.position().toPoint() - self._pan_origin
            self._pan_origin = event.position().toPoint()
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y())
            return
        img = self.to_image(pos)
        self.cursor_moved.emit(img.x(), img.y())
        if self.tool is not None:
            self.tool.mouse_move(self, img, event)

    def mouseReleaseEvent(self, event):
        if self._panning:
            self._panning = False
            self.viewport().setCursor(
                self.tool.cursor() if self.tool else Qt.ArrowCursor)
            return
        if self.tool is not None:
            self.tool.mouse_release(self, self.to_image(event.position()), event)

    def mouseDoubleClickEvent(self, event):
        if self.tool is not None:
            self.tool.double_click(self, self.to_image(event.position()), event)

    def leaveEvent(self, event):
        self.cursor_left.emit()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        mods = event.modifiers()
        delta = event.angleDelta().y()
        if mods & Qt.ControlModifier or not (mods & (Qt.ShiftModifier | Qt.AltModifier)):
            # Wheel zooms by default, which is what a photo editor is for.
            if delta > 0:
                self.set_zoom(_next_zoom(self._zoom, 1), event.position())
            elif delta < 0:
                self.set_zoom(_next_zoom(self._zoom, -1), event.position())
            event.accept()
            return
        bar = self.horizontalScrollBar() if mods & Qt.ShiftModifier else self.verticalScrollBar()
        bar.setValue(bar.value() - delta)
        event.accept()

    def keyPressEvent(self, event):
        # The tool gets first refusal: while text is being typed, a space is a
        # space rather than a request to pan.
        if self.tool is not None and self.tool.key_press(self, event):
            event.accept()
            return
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            self.viewport().setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            self.viewport().setCursor(
                self.tool.cursor() if self.tool else Qt.ArrowCursor)
            event.accept()
            return
        super().keyReleaseEvent(event)


def _next_zoom(current: float, direction: int) -> float:
    if direction > 0:
        for s in ZOOM_STEPS:
            if s > current * 1.001:
                return s
        return ZOOM_STEPS[-1]
    for s in reversed(ZOOM_STEPS):
        if s < current * 0.999:
            return s
    return ZOOM_STEPS[0]
