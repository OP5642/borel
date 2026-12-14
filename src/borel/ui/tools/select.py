"""Selection tools."""
from __future__ import annotations

import cv2
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPen
from scipy import ndimage

from ...core import pixels as px
from ...core.selection import (SelectionMode, ellipse_mask, polygon_mask,
                               rect_mask)
from ...ops.registry import Param
from .base import Tool, register_tool

_MODE_PARAM = Param("mode", "Mode", "choice", "Replace",
                    choices=tuple(m.value for m in SelectionMode))
_FEATHER_PARAM = Param("feather", "Feather", "int", 0, 0, 200, suffix=" px")
_ANTIALIAS_PARAM = Param("antialias", "Anti-alias", "bool", True)


class _MarqueeTool(Tool):
    """Shared drag-a-shape behaviour."""

    params = [_MODE_PARAM, _FEATHER_PARAM, _ANTIALIAS_PARAM]

    def __init__(self, app):
        super().__init__(app)
        self._start: QPointF | None = None
        self._current: QPointF | None = None

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        self._start = pos
        self._current = pos

    def mouse_move(self, canvas, pos, event):
        if self._start is None:
            return
        self._current = pos
        w = abs(pos.x() - self._start.x())
        h = abs(pos.y() - self._start.y())
        self.status(f"Selection: {w:.0f} × {h:.0f} px")
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if self._start is None:
            return
        start, self._start = self._start, None
        self._current = None
        rect = self._rect(start, pos, event)
        canvas.viewport().update()
        if rect.width() < 0.5 or rect.height() < 0.5:
            # A click with no drag clears the selection, as it does elsewhere.
            if self.option("mode") == SelectionMode.REPLACE.value:
                self.app.run_selection_change(lambda s: s.select_none(), "Select None")
            return
        mask = self._mask(rect)
        mode = SelectionMode(self.option("mode"))
        self.app.run_selection_change(
            lambda s: s.combine(mask, mode), f"{self.label}")

    def _rect(self, start: QPointF, end: QPointF, event) -> QRectF:
        x0, y0 = start.x(), start.y()
        x1, y1 = end.x(), end.y()
        if event is not None and (event.modifiers() & Qt.ShiftModifier):
            # Shift constrains to a square or circle.
            side = max(abs(x1 - x0), abs(y1 - y0))
            x1 = x0 + side * (1 if x1 >= x0 else -1)
            y1 = y0 + side * (1 if y1 >= y0 else -1)
        return QRectF(QPointF(min(x0, x1), min(y0, y1)),
                      QPointF(max(x0, x1), max(y0, y1)))

    def _mask(self, rect: QRectF) -> np.ndarray:
        raise NotImplementedError

    def paint_overlay(self, painter, canvas):
        if self._start is None or self._current is None:
            return
        rect = self._rect(self._start, self._current, None)
        tl = canvas.to_view(rect.topLeft())
        br = canvas.to_view(rect.bottomRight())
        view_rect = QRectF(tl, br)
        pen = QPen(QColor(255, 255, 255, 220), 1)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        self._paint_shape(painter, view_rect)

    def _paint_shape(self, painter, rect: QRectF) -> None:
        painter.drawRect(rect)


@register_tool
class RectSelectTool(_MarqueeTool):
    name = "select_rect"
    label = "Selection"
    icon = "select_rect"
    shortcut = "S"
    group = "selection"
    hint = "Drag a rectangular selection. Hold Shift for a square."

    def _mask(self, rect):
        return rect_mask(self.doc.width, self.doc.height, rect.x(), rect.y(),
                         rect.width(), rect.height(),
                         feather=float(self.option("feather", 0)),
                         antialias=bool(self.option("antialias", True)))


@register_tool
class EllipseSelectTool(_MarqueeTool):
    name = "select_ellipse"
    label = "Ellipse Selection"
    icon = "select_ellipse"
    shortcut = "S"
    group = "selection"
    hint = "Drag an elliptical selection. Hold Shift for a circle."

    def _mask(self, rect):
        return ellipse_mask(self.doc.width, self.doc.height,
                            rect.center().x(), rect.center().y(),
                            rect.width() / 2.0, rect.height() / 2.0,
                            feather=float(self.option("feather", 0)),
                            antialias=bool(self.option("antialias", True)))

    def _paint_shape(self, painter, rect):
        painter.drawEllipse(rect)


@register_tool
class FreehandSelectTool(Tool):
    name = "select_freehand"
    label = "Freehand Selection"
    icon = "select_freehand"
    shortcut = "A"
    group = "selection"
    hint = "Draw a selection by hand, or click to place straight-edged points."
    params = [
        _MODE_PARAM,
        Param("style", "Selection type", "choice", "Freehand",
              choices=("Freehand", "Point to point", "Smart edge")),
        _FEATHER_PARAM,
        Param("smoothing", "Smoothing", "int", 5, 0, 40),
        _ANTIALIAS_PARAM,
    ]

    def __init__(self, app):
        super().__init__(app)
        self._points: list[tuple[float, float]] = []
        self._drawing = False

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        if self.option("style") == "Point to point":
            self._points.append((pos.x(), pos.y()))
            self._drawing = True
            self.status("Click to add points; double-click or press Enter to close.")
        else:
            self._points = [(pos.x(), pos.y())]
            self._drawing = True
        canvas.viewport().update()

    def mouse_move(self, canvas, pos, event):
        if not self._drawing:
            return
        if self.option("style") == "Point to point":
            self._hover = (pos.x(), pos.y())
        elif event.buttons() & Qt.LeftButton:
            last = self._points[-1] if self._points else None
            if last is None or (abs(pos.x() - last[0]) + abs(pos.y() - last[1])) > 1.0:
                self._points.append((pos.x(), pos.y()))
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if self.option("style") == "Point to point":
            return
        self._finish(canvas)

    def double_click(self, canvas, pos, event):
        self._finish(canvas)

    def key_press(self, canvas, event) -> bool:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self._drawing:
            self._finish(canvas)
            return True
        if event.key() == Qt.Key_Escape and self._drawing:
            self._points.clear()
            self._drawing = False
            canvas.viewport().update()
            return True
        return False

    def _finish(self, canvas):
        pts = self._points
        self._points = []
        self._drawing = False
        canvas.viewport().update()
        if len(pts) < 3:
            return
        if self.option("style") == "Smart edge":
            pts = self._snap_to_edges(pts)
        smoothing = int(self.option("smoothing", 0))
        if smoothing and self.option("style") == "Freehand":
            pts = _smooth_points(pts, smoothing)
        mask = polygon_mask(self.doc.width, self.doc.height, pts,
                            feather=float(self.option("feather", 0)))
        mode = SelectionMode(self.option("mode"))
        self.app.run_selection_change(lambda s: s.combine(mask, mode), self.label)

    def _snap_to_edges(self, pts):
        """Pull each point onto the strongest nearby edge."""
        comp = self.doc.composite()
        grey = px.luma(comp)
        gx = cv2.Sobel(grey, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(grey, cv2.CV_32F, 0, 1, ksize=3)
        mag = cv2.magnitude(gx, gy)
        H, W = mag.shape
        radius = 6
        out = []
        for x, y in pts:
            xi, yi = int(round(x)), int(round(y))
            x0, y0 = max(0, xi - radius), max(0, yi - radius)
            x1, y1 = min(W, xi + radius + 1), min(H, yi + radius + 1)
            if x1 <= x0 or y1 <= y0:
                out.append((x, y))
                continue
            window = mag[y0:y1, x0:x1]
            idx = int(np.argmax(window))
            out.append((x0 + idx % window.shape[1], y0 + idx // window.shape[1]))
        return out

    def paint_overlay(self, painter, canvas):
        if len(self._points) < 2:
            return
        pen = QPen(QColor(255, 255, 255, 220), 1)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        view = [canvas.to_view(QPointF(x, y)) for x, y in self._points]
        painter.drawPolyline(view)


def _smooth_points(pts, strength: int):
    """Moving-average smoothing of a freehand path."""
    if len(pts) < 5 or strength <= 0:
        return pts
    arr = np.asarray(pts, dtype=np.float32)
    k = max(3, int(strength) | 1)
    pad = k // 2
    padded = np.vstack([np.repeat(arr[:1], pad, axis=0), arr,
                        np.repeat(arr[-1:], pad, axis=0)])
    kernel = np.ones(k, dtype=np.float32) / k
    sx = np.convolve(padded[:, 0], kernel, mode="valid")
    sy = np.convolve(padded[:, 1], kernel, mode="valid")
    return list(zip(sx.tolist(), sy.tolist()))


@register_tool
class MagicWandTool(Tool):
    name = "magic_wand"
    label = "Magic Wand"
    icon = "magic_wand"
    shortcut = "W"
    group = "selection"
    hint = "Select areas of similar colour. Raise tolerance to catch more."
    params = [
        _MODE_PARAM,
        Param("match", "Match mode", "choice", "RGB value",
              choices=("RGB value", "Color", "Hue", "Brightness", "All opaque", "Opacity")),
        Param("tolerance", "Tolerance", "int", 20, 0, 200),
        Param("contiguous", "Contiguous", "bool", True,
              hint="Off selects matching pixels anywhere in the image."),
        Param("sample_merged", "Sample merged", "bool", True),
        _FEATHER_PARAM,
        Param("antialias", "Anti-alias", "bool", True),
    ]

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        x, y = int(pos.x()), int(pos.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        source = self._source()
        mask = self._grow(source, x, y)
        if mask is None:
            return
        feather = float(self.option("feather", 0))
        if feather > 0:
            mask = ndimage.gaussian_filter(mask, sigma=feather / 2.0)
        mode = SelectionMode(self.option("mode"))
        self.app.run_selection_change(lambda s: s.combine(mask, mode), self.label)

    def _source(self) -> np.ndarray:
        from ...core.layer import RasterLayer

        if self.option("sample_merged", True):
            return self.doc.composite()
        layer = self.doc.active_layer
        if isinstance(layer, RasterLayer):
            return layer.pixels
        return self.doc.composite()

    def _grow(self, source: np.ndarray, x: int, y: int) -> np.ndarray | None:
        from ...ops import color_math as cm

        match = self.option("match", "RGB value")
        tol = float(self.option("tolerance", 20)) / 100.0

        if match == "All opaque":
            similar = source[..., 3] > 0.01
        elif match == "Opacity":
            ref = source[y, x, 3]
            similar = np.abs(source[..., 3] - ref) <= tol
        elif match == "Brightness":
            grey = px.luma(source)
            similar = np.abs(grey - grey[y, x]) <= tol
        elif match == "Hue":
            h, s, _ = cm.rgb_to_hsl(source)
            d = np.abs(((h - h[y, x] + 180.0) % 360.0) - 180.0) / 180.0
            similar = (d <= tol) & (s > 0.05)
        elif match == "Color":
            h, s, l = cm.rgb_to_hsl(source)
            dh = np.abs(((h - h[y, x] + 180.0) % 360.0) - 180.0) / 180.0
            ds = np.abs(s - s[y, x])
            similar = (dh <= tol) & (ds <= tol * 1.5)
        else:   # RGB value: Euclidean distance, which matches perception best
            ref = source[y, x, :3]
            dist = np.sqrt(((source[..., :3] - ref) ** 2).sum(axis=-1) / 3.0)
            similar = dist <= tol

        similar = similar.astype(np.uint8)
        if self.option("contiguous", True):
            labelled, _ = ndimage.label(similar)
            target = labelled[y, x]
            if target == 0:
                return None
            similar = (labelled == target).astype(np.uint8)
        mask = similar.astype(np.float32)
        if self.option("antialias", True):
            # Soften the one-pixel rim so the edge is not stair-stepped.
            mask = cv2.GaussianBlur(mask, (3, 3), 0.6)
            mask = np.clip((mask - 0.25) / 0.5, 0.0, 1.0)
        return mask.astype(np.float32)

    def cursor(self):
        return QCursor(Qt.PointingHandCursor)
