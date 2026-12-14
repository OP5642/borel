"""Navigation, picking, and the crop/straighten/perspective tools."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPen
from PySide6.QtWidgets import QApplication

from ...core import pixels as px
from ...core.history import PixelPatch
from ...ops.registry import Param
from .base import Tool, register_tool

#: Composition guides offered by the Crop tool.
CROP_GUIDES = ("None", "Rule of thirds", "Golden ratio", "Golden spiral",
               "Grid", "Diagonals", "Centre")

CROP_PRESETS = (
    "Free", "Original", "1:1 Square", "3:2", "4:3", "5:4", "16:9", "2:3", "3:4", "9:16",
)


@register_tool
class PanTool(Tool):
    name = "pan"
    label = "Pan"
    icon = "pan"
    shortcut = "H"
    group = "navigate"
    hint = "Drag to move around the image. Holding the space bar does this with any tool."

    def __init__(self, app):
        super().__init__(app)
        self._last = None

    def cursor(self):
        return QCursor(Qt.OpenHandCursor)

    def mouse_press(self, canvas, pos, event):
        self._last = canvas.to_view(pos)
        canvas.viewport().setCursor(Qt.ClosedHandCursor)

    def mouse_move(self, canvas, pos, event):
        if self._last is None:
            return
        now = canvas.to_view(pos)
        dx = now.x() - self._last.x()
        dy = now.y() - self._last.y()
        canvas.horizontalScrollBar().setValue(
            canvas.horizontalScrollBar().value() - int(dx))
        canvas.verticalScrollBar().setValue(
            canvas.verticalScrollBar().value() - int(dy))

    def mouse_release(self, canvas, pos, event):
        self._last = None
        canvas.viewport().setCursor(Qt.OpenHandCursor)


@register_tool
class ZoomTool(Tool):
    name = "zoom"
    label = "Zoom"
    icon = "zoom"
    shortcut = "Z"
    group = "navigate"
    hint = "Click to zoom in, right-click to zoom out, drag to zoom to an area."

    def __init__(self, app):
        super().__init__(app)
        self._start = None
        self._current = None

    def mouse_press(self, canvas, pos, event):
        if event.button() == Qt.RightButton:
            canvas.zoom_out()
            return
        self._start = pos
        self._current = pos

    def mouse_move(self, canvas, pos, event):
        if self._start is not None:
            self._current = pos
            canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if self._start is None:
            return
        start, self._start = self._start, None
        self._current = None
        canvas.viewport().update()
        w = abs(pos.x() - start.x())
        h = abs(pos.y() - start.y())
        if w < 4 or h < 4:
            canvas.zoom_in()
            return
        vp = canvas.viewport().size()
        factor = min(vp.width() / max(w, 1.0), vp.height() / max(h, 1.0))
        centre = QPointF((start.x() + pos.x()) / 2.0, (start.y() + pos.y()) / 2.0)
        canvas.set_zoom(factor)
        canvas._centre_on_point(centre, canvas._viewport_centre())

    def paint_overlay(self, painter, canvas):
        if self._start is None or self._current is None:
            return
        pen = QPen(QColor(255, 255, 255, 220), 1)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(QRectF(canvas.to_view(self._start),
                                canvas.to_view(self._current)).normalized())


@register_tool
class DropperTool(Tool):
    name = "dropper"
    label = "Dropper"
    icon = "dropper"
    shortcut = "D"
    group = "navigate"
    hint = "Click to pick the foreground colour, right-click for the background colour."
    params = [
        Param("sample_size", "Sample size", "choice", "1 × 1",
              choices=("1 × 1", "3 × 3", "5 × 5", "11 × 11")),
        Param("sample_merged", "Sample merged", "bool", True),
    ]

    def mouse_press(self, canvas, pos, event):
        self._pick(canvas, pos, event)

    def mouse_move(self, canvas, pos, event):
        if event.buttons():
            self._pick(canvas, pos, event)

    def _pick(self, canvas, pos, event):
        from ...core.layer import RasterLayer

        source = self.doc.composite()
        if not self.option("sample_merged", True):
            layer = self.doc.active_layer
            if isinstance(layer, RasterLayer):
                source = layer.pixels
        x, y = int(pos.x()), int(pos.y())
        H, W = source.shape[:2]
        if not (0 <= x < W and 0 <= y < H):
            return
        n = {"1 × 1": 0, "3 × 3": 1, "5 × 5": 2, "11 × 11": 5}[
            self.option("sample_size", "1 × 1")]
        x0, x1 = max(0, x - n), min(W, x + n + 1)
        y0, y1 = max(0, y - n), min(H, y + n + 1)
        patch = source[y0:y1, x0:x1]
        color = tuple(float(v) for v in patch.reshape(-1, 4).mean(axis=0))
        if event.button() == Qt.RightButton or (event.buttons() & Qt.RightButton):
            self.app.set_background_color(color)
        else:
            self.app.set_foreground_color(color)


@register_tool
class MoveTool(Tool):
    name = "move"
    label = "Move"
    icon = "move"
    shortcut = "M"
    group = "navigate"
    needs_raster = True
    hint = "Drag to move the active layer. Hold Shift to constrain to one axis."

    def __init__(self, app):
        super().__init__(app)
        self._layer = None
        self._origin = None
        self._before = None
        self._offset = (0, 0)

    def cursor(self):
        return QCursor(Qt.SizeAllCursor)

    def mouse_press(self, canvas, pos, event):
        layer = self.active_raster()
        if layer is None:
            return
        self._layer = layer
        self._origin = pos
        self._before = layer.pixels.copy()
        self._offset = (0, 0)

    def mouse_move(self, canvas, pos, event):
        if self._layer is None or self._origin is None:
            return
        dx = pos.x() - self._origin.x()
        dy = pos.y() - self._origin.y()
        if event.modifiers() & Qt.ShiftModifier:
            if abs(dx) > abs(dy):
                dy = 0.0
            else:
                dx = 0.0
        self._offset = (int(round(dx)), int(round(dy)))
        from .paint import _shift
        self._layer.pixels[:] = _shift(self._before, *self._offset)
        self.doc.touch()
        canvas.invalidate()
        self.status(f"Offset {self._offset[0]:+d}, {self._offset[1]:+d} px")

    def mouse_release(self, canvas, pos, event):
        if self._layer is None or self._before is None:
            return
        layer, before = self._layer, self._before
        self._layer = self._before = self._origin = None
        if self._offset == (0, 0):
            return
        after = layer.pixels.copy()
        doc = self.doc
        self.app.history.push(
            PixelPatch(layer.pixels, 0, 0, before, after,
                       label="Move Layer", on_change=doc.touch),
            run=False)
        doc.touch()
        self.app.refresh_canvas()


@register_tool
class CropTool(Tool):
    name = "crop"
    label = "Crop"
    icon = "crop"
    shortcut = "R"
    group = "transform"
    hint = "Drag a crop area, adjust the handles, then press Enter or click Apply."
    params = [
        Param("preset", "Preset", "choice", "Free", choices=CROP_PRESETS),
        Param("guide", "Composition guide", "choice", "Rule of thirds", choices=CROP_GUIDES),
        Param("darken", "Darken outside", "int", 65, 0, 100, suffix="%"),
        Param("delete_cropped", "Delete cropped area from all layers", "bool", True),
    ]

    HANDLE = 7.0

    def __init__(self, app):
        super().__init__(app)
        self.rect: QRectF | None = None
        self._drag_mode = None
        self._drag_start = None
        self._rect_start = None

    # --- geometry -------------------------------------------------------

    def activate(self, canvas):
        if self.rect is None and self.doc is not None:
            w, h = self.doc.width, self.doc.height
            inset_x, inset_y = w * 0.08, h * 0.08
            self.rect = QRectF(inset_x, inset_y, w - 2 * inset_x, h - 2 * inset_y)
        self.status("Drag to set the crop area. Enter applies it, Esc cancels.")
        self.app.set_tool_action_buttons([("Apply", self.apply_crop),
                                          ("Cancel", self.cancel)])

    def deactivate(self, canvas):
        self.app.set_tool_action_buttons([])

    def aspect(self) -> float | None:
        preset = self.option("preset", "Free")
        if preset == "Free":
            return None
        if preset == "Original":
            return self.doc.width / max(self.doc.height, 1)
        if preset.startswith("1:1"):
            return 1.0
        try:
            a, b = preset.split(":")
            return float(a) / float(b)
        except ValueError:
            return None

    def _handle_at(self, canvas, pos: QPointF) -> str | None:
        if self.rect is None:
            return None
        tol = self.HANDLE / max(canvas.zoom, 1e-6)
        r = self.rect
        near_l = abs(pos.x() - r.left()) <= tol
        near_r = abs(pos.x() - r.right()) <= tol
        near_t = abs(pos.y() - r.top()) <= tol
        near_b = abs(pos.y() - r.bottom()) <= tol
        inside_x = r.left() - tol <= pos.x() <= r.right() + tol
        inside_y = r.top() - tol <= pos.y() <= r.bottom() + tol
        if near_l and near_t:
            return "tl"
        if near_r and near_t:
            return "tr"
        if near_l and near_b:
            return "bl"
        if near_r and near_b:
            return "br"
        if near_l and inside_y:
            return "l"
        if near_r and inside_y:
            return "r"
        if near_t and inside_x:
            return "t"
        if near_b and inside_x:
            return "b"
        if r.contains(pos):
            return "move"
        return None

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        self._drag_mode = self._handle_at(canvas, pos) or "new"
        self._drag_start = pos
        self._rect_start = QRectF(self.rect) if self.rect else None
        if self._drag_mode == "new":
            self.rect = QRectF(pos, pos)

    def mouse_move(self, canvas, pos, event):
        if self._drag_mode is None:
            if self.rect is not None:
                canvas.viewport().setCursor(
                    _HANDLE_CURSORS.get(self._handle_at(canvas, pos), Qt.CrossCursor))
            return
        r = QRectF(self._rect_start) if self._rect_start else QRectF(self.rect)
        dx = pos.x() - self._drag_start.x()
        dy = pos.y() - self._drag_start.y()
        mode = self._drag_mode

        if mode == "new":
            r = QRectF(self._drag_start, pos).normalized()
        elif mode == "move":
            r.translate(dx, dy)
        else:
            if "l" in mode:
                r.setLeft(r.left() + dx)
            if "r" in mode:
                r.setRight(r.right() + dx)
            if "t" in mode:
                r.setTop(r.top() + dy)
            if "b" in mode:
                r.setBottom(r.bottom() + dy)
            r = r.normalized()

        aspect = self.aspect()
        if aspect and mode != "move":
            r = _constrain_aspect(r, aspect, mode)
        self.rect = _clamp_rect(r, self.doc.width, self.doc.height)
        self.status(f"Crop: {self.rect.width():.0f} × {self.rect.height():.0f} px")
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        self._drag_mode = None
        if self.rect is not None and (self.rect.width() < 2 or self.rect.height() < 2):
            self.rect = None
        canvas.viewport().update()

    def double_click(self, canvas, pos, event):
        self.apply_crop()

    def key_press(self, canvas, event) -> bool:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_crop()
            return True
        if event.key() == Qt.Key_Escape:
            self.cancel()
            return True
        return False

    # --- applying -------------------------------------------------------

    def apply_crop(self):
        if self.rect is None or self.doc is None:
            return
        r = self.rect
        self.app.crop_document(int(round(r.x())), int(round(r.y())),
                               int(round(r.width())), int(round(r.height())))
        self.rect = None

    def cancel(self):
        self.rect = None
        self.app.refresh_canvas()

    # --- overlay --------------------------------------------------------

    def paint_overlay(self, painter, canvas):
        if self.rect is None:
            return
        view = QRectF(canvas.to_view(self.rect.topLeft()),
                      canvas.to_view(self.rect.bottomRight()))
        darken = int(self.option("darken", 65))
        if darken > 0:
            shade = QColor(0, 0, 0, int(255 * darken / 100))
            full = canvas.viewport().rect()
            painter.setPen(Qt.NoPen)
            painter.setBrush(shade)
            painter.drawRect(QRectF(full.left(), full.top(), full.width(),
                                    view.top() - full.top()))
            painter.drawRect(QRectF(full.left(), view.bottom(), full.width(),
                                    full.bottom() - view.bottom()))
            painter.drawRect(QRectF(full.left(), view.top(),
                                    view.left() - full.left(), view.height()))
            painter.drawRect(QRectF(view.right(), view.top(),
                                    full.right() - view.right(), view.height()))

        pen = QPen(QColor(255, 255, 255, 230), 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(view)
        self._paint_guide(painter, view)

        painter.setBrush(QColor(255, 255, 255, 235))
        painter.setPen(QPen(QColor(0, 0, 0, 180), 1))
        s = self.HANDLE
        for x, y in _handle_points(view):
            painter.drawRect(QRectF(x - s / 2, y - s / 2, s, s))

    def _paint_guide(self, painter, r: QRectF) -> None:
        guide = self.option("guide", "Rule of thirds")
        if guide == "None":
            return
        pen = QPen(QColor(255, 255, 255, 120), 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        if guide == "Rule of thirds":
            for i in (1, 2):
                x = r.left() + r.width() * i / 3.0
                y = r.top() + r.height() * i / 3.0
                painter.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                painter.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        elif guide == "Golden ratio":
            phi = 0.6180339887
            for f in (phi, 1 - phi):
                x = r.left() + r.width() * f
                y = r.top() + r.height() * f
                painter.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                painter.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        elif guide == "Grid":
            step = max(r.width(), r.height()) / 8.0
            x = r.left()
            while x < r.right():
                painter.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                x += step
            y = r.top()
            while y < r.bottom():
                painter.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
                y += step
        elif guide == "Diagonals":
            painter.drawLine(r.topLeft(), r.bottomRight())
            painter.drawLine(r.topRight(), r.bottomLeft())
        elif guide == "Centre":
            painter.drawLine(QPointF(r.center().x(), r.top()),
                             QPointF(r.center().x(), r.bottom()))
            painter.drawLine(QPointF(r.left(), r.center().y()),
                             QPointF(r.right(), r.center().y()))
        elif guide == "Golden spiral":
            _draw_spiral(painter, r)


_HANDLE_CURSORS = {
    "tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor,
    "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
    "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
    "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
    "move": Qt.SizeAllCursor,
}


def _handle_points(r: QRectF):
    cx, cy = r.center().x(), r.center().y()
    return ((r.left(), r.top()), (cx, r.top()), (r.right(), r.top()),
            (r.right(), cy), (r.right(), r.bottom()), (cx, r.bottom()),
            (r.left(), r.bottom()), (r.left(), cy))


def _constrain_aspect(r: QRectF, aspect: float, mode: str) -> QRectF:
    """Resize a rectangle to an aspect ratio, holding the opposite edge."""
    w, h = r.width(), r.height()
    if mode in ("l", "r", "new"):
        h = w / aspect
    elif mode in ("t", "b"):
        w = h * aspect
    else:
        if w / max(h, 1e-6) > aspect:
            h = w / aspect
        else:
            w = h * aspect
    out = QRectF(r)
    if "t" in mode:
        out.setTop(out.bottom() - h)
    else:
        out.setBottom(out.top() + h)
    if "l" in mode:
        out.setLeft(out.right() - w)
    else:
        out.setRight(out.left() + w)
    return out.normalized()


def _clamp_rect(r: QRectF, width: int, height: int) -> QRectF:
    r = r.normalized()
    x = max(0.0, min(r.x(), width - 1.0))
    y = max(0.0, min(r.y(), height - 1.0))
    w = min(r.width(), width - x)
    h = min(r.height(), height - y)
    return QRectF(x, y, max(w, 1.0), max(h, 1.0))


def _draw_spiral(painter, r: QRectF) -> None:
    """A Fibonacci-style spiral built from nested quarter arcs."""
    rect = QRectF(r)
    phi = 0.6180339887
    for i in range(8):
        if rect.width() < 2 or rect.height() < 2:
            break
        if i % 2 == 0:
            cut = rect.width() * phi
            square = QRectF(rect.left(), rect.top(), cut, rect.height())
            rect = QRectF(rect.left() + cut, rect.top(), rect.width() - cut, rect.height())
        else:
            cut = rect.height() * phi
            square = QRectF(rect.left(), rect.top(), rect.width(), cut)
            rect = QRectF(rect.left(), rect.top() + cut, rect.width(), rect.height() - cut)
        painter.drawArc(square, (90 * (i % 4)) * 16, 90 * 16)


@register_tool
class StraightenTool(Tool):
    name = "straighten"
    label = "Straighten"
    icon = "straighten"
    group = "transform"
    hint = "Drag a line along something that should be level, then press Enter."
    params = [
        Param("mode", "Make level", "choice", "Auto",
              choices=("Auto", "Horizontal", "Vertical")),
        Param("crop", "Crop image", "bool", True,
              hint="Trims the transparent corners rotation leaves behind."),
    ]

    def __init__(self, app):
        super().__init__(app)
        self.p1: QPointF | None = None
        self.p2: QPointF | None = None
        self._dragging = False

    def activate(self, canvas):
        if self.p1 is None and self.doc is not None:
            w, h = self.doc.width, self.doc.height
            self.p1 = QPointF(w * 0.15, h * 0.5)
            self.p2 = QPointF(w * 0.85, h * 0.5)
        self.app.set_tool_action_buttons([("Apply", self.apply_straighten),
                                          ("Cancel", self.cancel)])

    def deactivate(self, canvas):
        self.app.set_tool_action_buttons([])

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        tol = 10.0 / max(canvas.zoom, 1e-6)
        if self.p1 and (pos - self.p1).manhattanLength() < tol:
            self._dragging = "p1"
        elif self.p2 and (pos - self.p2).manhattanLength() < tol:
            self._dragging = "p2"
        else:
            self.p1 = pos
            self.p2 = pos
            self._dragging = "p2"

    def mouse_move(self, canvas, pos, event):
        if not self._dragging:
            return
        setattr(self, self._dragging, pos)
        canvas.viewport().update()
        self.status(f"Rotation: {self.angle():+.2f}°")

    def mouse_release(self, canvas, pos, event):
        self._dragging = False

    def key_press(self, canvas, event) -> bool:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_straighten()
            return True
        if event.key() == Qt.Key_Escape:
            self.cancel()
            return True
        return False

    def angle(self) -> float:
        from ...ops.geometry import straighten_angle

        if self.p1 is None or self.p2 is None:
            return 0.0
        mode = {"Auto": "auto", "Horizontal": "horizontal",
                "Vertical": "vertical"}[self.option("mode", "Auto")]
        return straighten_angle(self.p1.x(), self.p1.y(), self.p2.x(), self.p2.y(), mode)

    def apply_straighten(self):
        angle = self.angle()
        if abs(angle) < 1e-3:
            return
        self.app.rotate_document(angle, crop=bool(self.option("crop", True)))
        self.p1 = self.p2 = None

    def cancel(self):
        self.p1 = self.p2 = None
        self.app.refresh_canvas()

    def paint_overlay(self, painter, canvas):
        if self.p1 is None or self.p2 is None:
            return
        a, b = canvas.to_view(self.p1), canvas.to_view(self.p2)
        for color, width in ((QColor(0, 0, 0, 170), 3.0), (QColor(255, 220, 60, 240), 1.6)):
            pen = QPen(color, width)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLine(a, b)
        painter.setBrush(QColor(255, 220, 60, 240))
        painter.setPen(QPen(QColor(0, 0, 0, 180), 1))
        for pt in (a, b):
            painter.drawEllipse(pt, 5, 5)


@register_tool
class PerspectiveTool(Tool):
    name = "perspective"
    label = "Perspective Correction"
    icon = "perspective"
    group = "transform"
    hint = "Drag the four corners onto something that should be rectangular, "\
           "then press Enter."
    params = [Param("keep_size", "Keep original size", "bool", True)]

    def __init__(self, app):
        super().__init__(app)
        self.corners: list[QPointF] = []
        self._drag = -1

    def activate(self, canvas):
        if not self.corners and self.doc is not None:
            w, h = self.doc.width, self.doc.height
            ix, iy = w * 0.15, h * 0.15
            self.corners = [QPointF(ix, iy), QPointF(w - ix, iy),
                            QPointF(w - ix, h - iy), QPointF(ix, h - iy)]
        self.app.set_tool_action_buttons([("Apply", self.apply_perspective),
                                          ("Cancel", self.cancel)])

    def deactivate(self, canvas):
        self.app.set_tool_action_buttons([])

    def mouse_press(self, canvas, pos, event):
        tol = 12.0 / max(canvas.zoom, 1e-6)
        self._drag = -1
        for i, c in enumerate(self.corners):
            if (pos - c).manhattanLength() < tol:
                self._drag = i
                break

    def mouse_move(self, canvas, pos, event):
        if self._drag < 0:
            return
        self.corners[self._drag] = pos
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        self._drag = -1

    def key_press(self, canvas, event) -> bool:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_perspective()
            return True
        if event.key() == Qt.Key_Escape:
            self.cancel()
            return True
        return False

    def apply_perspective(self):
        if len(self.corners) != 4:
            return
        pts = [(c.x(), c.y()) for c in self.corners]
        self.app.apply_perspective(pts, keep_size=bool(self.option("keep_size", True)))
        self.corners = []

    def cancel(self):
        self.corners = []
        self.app.refresh_canvas()

    def paint_overlay(self, painter, canvas):
        if len(self.corners) != 4:
            return
        view = [canvas.to_view(c) for c in self.corners]
        pen = QPen(QColor(255, 255, 255, 230), 1.2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPolygon(view)
        painter.setBrush(QColor(255, 255, 255, 235))
        painter.setPen(QPen(QColor(0, 0, 0, 180), 1))
        for pt in view:
            painter.drawRect(QRectF(pt.x() - 4, pt.y() - 4, 8, 8))
