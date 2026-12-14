"""Painting and retouching tools."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QCursor, QPen
from scipy import ndimage

from ...core import pixels as px
from ...core.history import PixelPatch
from ...ops import brush as brush_ops
from ...ops import filters as flt
from ...ops.registry import Param
from .base import Tool, register_tool

_SIZE = Param("size", "Size", "int", 40, 1, 1000, suffix=" px")
_HARDNESS = Param("hardness", "Hardness", "int", 60, 0, 100, suffix="%")
_OPACITY = Param("opacity", "Opacity", "int", 100, 1, 100, suffix="%")
_STEP = Param("step", "Step", "int", 12, 1, 100, suffix="%")


class _StrokeTool(Tool):
    """Shared press/drag/release handling for anything brush-shaped."""

    needs_raster = True
    params = [_SIZE, _HARDNESS, _OPACITY, _STEP]
    #: Shown in the status bar while the tool is active.
    action_label = "Paint"

    def __init__(self, app):
        super().__init__(app)
        self._stroke: brush_ops.Stroke | None = None
        self._layer = None
        self._cursor_pos: QPointF | None = None

    # --- settings -------------------------------------------------------

    def settings(self) -> brush_ops.BrushSettings:
        return brush_ops.BrushSettings(
            size=float(self.option("size", 40)),
            hardness=float(self.option("hardness", 60)) / 100.0,
            opacity=float(self.option("opacity", 100)) / 100.0,
            flow=float(self.option("flow", 100)) / 100.0,
            step=max(float(self.option("step", 12)) / 100.0, 0.01),
        )

    # --- input ----------------------------------------------------------

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            self.alternate_press(canvas, pos, event)
            return
        layer = self.active_raster()
        if layer is None:
            return
        self._layer = layer
        self._stroke = brush_ops.Stroke(layer.pixels, self.settings(),
                                        self.selection_coverage())
        self.begin_stroke(canvas, pos)
        self._stroke.move_to(pos.x(), pos.y(), _pressure(event))
        self.apply(canvas)

    def mouse_move(self, canvas, pos, event):
        self._cursor_pos = pos
        if self._stroke is None:
            canvas.viewport().update()
            return
        self._stroke.line_to(pos.x(), pos.y(), _pressure(event))
        self.apply(canvas)

    def mouse_release(self, canvas, pos, event):
        if self._stroke is None:
            return
        stroke, self._stroke = self._stroke, None
        region = stroke.region(pad=2)
        if region is None or self._layer is None:
            return
        x0, y0, x1, y1 = region
        before = stroke.original[y0:y1, x0:x1].copy()
        after = self._layer.pixels[y0:y1, x0:x1].copy()
        if np.array_equal(before, after):
            return
        doc = self.doc
        self.app.history.push(
            PixelPatch(self._layer.pixels, x0, y0, before, after,
                       label=self.action_label, on_change=doc.touch),
            run=False)
        doc.touch()
        self.app.refresh_canvas()

    def alternate_press(self, canvas, pos, event) -> None:
        pass

    def begin_stroke(self, canvas, pos) -> None:
        pass

    def apply(self, canvas) -> None:
        """Write the stroke into the layer, then refresh just that area."""
        raise NotImplementedError

    def _finish_apply(self, canvas) -> None:
        self.doc.touch()
        canvas.invalidate()

    # --- cursor ---------------------------------------------------------

    def cursor(self):
        return QCursor(Qt.BlankCursor)

    def paint_overlay(self, painter, canvas):
        """A circle showing the brush's true size on the image."""
        if self._cursor_pos is None:
            return
        radius = float(self.option("size", 40)) / 2.0 * canvas.zoom
        centre = canvas.to_view(self._cursor_pos)
        for color, width in ((QColor(0, 0, 0, 160), 2.0), (QColor(255, 255, 255, 220), 1.0)):
            pen = QPen(color, width)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(centre, radius, radius)


def _pressure(event) -> float:
    try:
        p = float(event.pressure())
        return p if p > 0.0 else 1.0
    except Exception:
        return 1.0


# ------------------------------------------------------------------ paint

@register_tool
class BrushTool(_StrokeTool):
    name = "brush"
    label = "Paint Brush"
    icon = "brush"
    shortcut = "P"
    group = "paint"
    action_label = "Paint Brush"
    hint = "Paint with the foreground colour. Right-click paints with the background colour."
    params = [_SIZE, _HARDNESS, _OPACITY,
              Param("flow", "Flow", "int", 100, 1, 100, suffix="%"), _STEP]

    def __init__(self, app):
        super().__init__(app)
        self._color = (0.0, 0.0, 0.0, 1.0)

    def begin_stroke(self, canvas, pos):
        self._color = self.app.foreground_color()

    def mouse_press(self, canvas, pos, event):
        if event.button() == Qt.RightButton:
            layer = self.active_raster()
            if layer is None:
                return
            self._layer = layer
            self._stroke = brush_ops.Stroke(layer.pixels, self.settings(),
                                            self.selection_coverage())
            self._color = self.app.background_color()
            self._stroke.move_to(pos.x(), pos.y(), _pressure(event))
            self.apply(canvas)
            return
        super().mouse_press(canvas, pos, event)

    def apply(self, canvas):
        brush_ops.paint_color(self._stroke, self._color)
        self._finish_apply(canvas)


@register_tool
class AirbrushTool(BrushTool):
    name = "airbrush"
    label = "Airbrush"
    icon = "airbrush"
    shortcut = "P"
    group = "paint"
    action_label = "Airbrush"
    hint = "Builds up colour gradually, like a spray can."
    params = [_SIZE,
              Param("hardness", "Hardness", "int", 15, 0, 100, suffix="%"),
              Param("opacity", "Opacity", "int", 60, 1, 100, suffix="%"),
              Param("flow", "Flow", "int", 20, 1, 100, suffix="%"),
              Param("step", "Step", "int", 5, 1, 100, suffix="%")]


@register_tool
class EraserTool(_StrokeTool):
    name = "eraser"
    label = "Eraser"
    icon = "eraser"
    shortcut = "E"
    group = "paint"
    action_label = "Erase"
    hint = "Erases to transparency. On a background layer it fills with the "\
           "background colour instead."

    def apply(self, canvas):
        brush_ops.erase(self._stroke)
        self._finish_apply(canvas)


@register_tool
class FloodFillTool(Tool):
    name = "flood_fill"
    label = "Flood Fill"
    icon = "flood_fill"
    shortcut = "F"
    group = "paint"
    hint = "Fills an area of similar colour with the foreground colour."
    needs_raster = True
    params = [
        Param("match", "Match mode", "choice", "RGB value",
              choices=("RGB value", "Color", "Hue", "Brightness", "None")),
        Param("tolerance", "Tolerance", "int", 20, 0, 200),
        Param("opacity", "Opacity", "int", 100, 1, 100, suffix="%"),
        Param("contiguous", "Contiguous", "bool", True),
        Param("sample_merged", "Sample merged", "bool", False),
    ]

    def mouse_press(self, canvas, pos, event):
        if event.button() not in (Qt.LeftButton, Qt.RightButton):
            return
        layer = self.active_raster()
        if layer is None:
            return
        x, y = int(pos.x()), int(pos.y())
        if not (0 <= x < self.doc.width and 0 <= y < self.doc.height):
            return
        color = (self.app.foreground_color() if event.button() == Qt.LeftButton
                 else self.app.background_color())
        mask = self._region_mask(layer, x, y)
        if mask is None:
            return
        sel = self.selection_coverage()
        if sel is not None:
            mask = mask * sel
        alpha = mask * (float(self.option("opacity", 100)) / 100.0)

        ys, xs = np.nonzero(mask > 0.002)
        if ys.size == 0:
            return
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        before = layer.pixels[y0:y1, x0:x1].copy()
        a = alpha[y0:y1, x0:x1][..., None]
        col = np.asarray(color, dtype=np.float32)
        base = before
        base_a = base[..., 3:4]
        src_a = a * (col[3] if col.size > 3 else 1.0)
        out_a = src_a + base_a * (1.0 - src_a)
        safe = np.maximum(out_a, px.EPS)
        out_rgb = (col[:3] * src_a + base[..., :3] * base_a * (1.0 - src_a)) / safe
        after = np.concatenate([out_rgb, out_a], axis=2).astype(np.float32)

        doc = self.doc
        self.app.history.push(
            PixelPatch(layer.pixels, x0, y0, before, after,
                       label="Flood Fill", on_change=doc.touch))
        doc.touch()
        self.app.refresh_canvas()

    def _region_mask(self, layer, x: int, y: int) -> np.ndarray | None:
        source = (self.doc.composite() if self.option("sample_merged", False)
                  else layer.pixels)
        match = self.option("match", "RGB value")
        if match == "None":
            return np.ones(source.shape[:2], dtype=np.float32)
        wand = MagicWandLike(self.app, self.options)
        return wand.grow(source, x, y, match)


class MagicWandLike:
    """Shared region growing, so Flood Fill and Magic Wand agree."""

    def __init__(self, app, options):
        self.app = app
        self.options = options

    def grow(self, source, x, y, match) -> np.ndarray | None:
        from ...ops import color_math as cm

        tol = float(self.options.get("tolerance", 20)) / 100.0
        if match == "Brightness":
            grey = px.luma(source)
            similar = np.abs(grey - grey[y, x]) <= tol
        elif match == "Hue":
            h, s, _ = cm.rgb_to_hsl(source)
            d = np.abs(((h - h[y, x] + 180.0) % 360.0) - 180.0) / 180.0
            similar = (d <= tol) & (s > 0.05)
        elif match == "Color":
            h, s, _ = cm.rgb_to_hsl(source)
            dh = np.abs(((h - h[y, x] + 180.0) % 360.0) - 180.0) / 180.0
            similar = (dh <= tol) & (np.abs(s - s[y, x]) <= tol * 1.5)
        else:
            ref = source[y, x, :3]
            dist = np.sqrt(((source[..., :3] - ref) ** 2).sum(axis=-1) / 3.0)
            similar = dist <= tol
        similar = similar.astype(np.uint8)
        if self.options.get("contiguous", True):
            labelled, _ = ndimage.label(similar)
            target = labelled[y, x]
            if target == 0:
                return None
            similar = (labelled == target).astype(np.uint8)
        return similar.astype(np.float32)


# --------------------------------------------------------------- retouch

@register_tool
class CloneTool(_StrokeTool):
    name = "clone"
    label = "Clone Brush"
    icon = "clone"
    shortcut = "C"
    group = "retouch"
    action_label = "Clone"
    hint = "Right-click or Ctrl+click to set the source, then paint to copy from it."
    params = [_SIZE, _HARDNESS, _OPACITY, _STEP,
              Param("aligned", "Aligned mode", "bool", True,
                    hint="Keeps the source offset fixed between strokes."),
              Param("sample_merged", "Sample merged", "bool", False)]

    def __init__(self, app):
        super().__init__(app)
        self._source: tuple[float, float] | None = None
        self._offset: tuple[float, float] | None = None

    def alternate_press(self, canvas, pos, event):
        if event.button() == Qt.RightButton:
            self._set_source(pos, canvas)

    def _set_source(self, pos, canvas):
        self._source = (pos.x(), pos.y())
        self._offset = None
        self.status(f"Clone source set at {pos.x():.0f}, {pos.y():.0f}")
        canvas.viewport().update()

    def mouse_press(self, canvas, pos, event):
        if event.button() == Qt.LeftButton and (event.modifiers() & Qt.ControlModifier):
            self._set_source(pos, canvas)
            return
        if event.button() == Qt.LeftButton and self._source is None:
            self.status("Set a clone source first: right-click or Ctrl+click the area to copy.")
            return
        if event.button() == Qt.LeftButton:
            if self._offset is None or not self.option("aligned", True):
                self._offset = (pos.x() - self._source[0], pos.y() - self._source[1])
        super().mouse_press(canvas, pos, event)

    def apply(self, canvas):
        if self._stroke is None or self._offset is None:
            return
        region = self._stroke.region(pad=1)
        if region is None:
            return
        source = (self.doc.composite() if self.option("sample_merged", False)
                  else self._stroke.original)
        dx, dy = int(round(self._offset[0])), int(round(self._offset[1]))
        shifted = _shift(source, -dx, -dy)
        brush_ops.apply_filtered(self._stroke, shifted, region)
        self._finish_apply(canvas)

    def paint_overlay(self, painter, canvas):
        super().paint_overlay(painter, canvas)
        if self._source is None:
            return
        centre = canvas.to_view(QPointF(*self._source))
        pen = QPen(QColor(255, 180, 60, 230), 1.4)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(centre, 6, 6)
        painter.drawLine(centre.x() - 9, centre.y(), centre.x() + 9, centre.y())
        painter.drawLine(centre.x(), centre.y() - 9, centre.x(), centre.y() + 9)


def _shift(buf: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Translate an image by whole pixels, padding with transparency."""
    out = np.zeros_like(buf)
    H, W = buf.shape[:2]
    sx0, sy0 = max(0, dx), max(0, dy)
    dx0, dy0 = max(0, -dx), max(0, -dy)
    w = min(W - sx0, W - dx0)
    h = min(H - sy0, H - dy0)
    if w > 0 and h > 0:
        out[dy0:dy0 + h, dx0:dx0 + w] = buf[sy0:sy0 + h, sx0:sx0 + w]
    return out


@register_tool
class LightenDarkenTool(_StrokeTool):
    name = "lighten_darken"
    label = "Lighten/Darken"
    icon = "lighten_darken"
    shortcut = "L"
    group = "retouch"
    action_label = "Lighten/Darken"
    hint = "Left-click lightens, right-click darkens. Dodging and burning by hand."
    params = [_SIZE, _HARDNESS,
              Param("opacity", "Opacity", "int", 30, 1, 100, suffix="%"), _STEP,
              Param("range", "Tonal range", "choice", "Midtones",
                    choices=("Shadows", "Midtones", "Highlights"))]

    def __init__(self, app):
        super().__init__(app)
        self._direction = 1.0

    def mouse_press(self, canvas, pos, event):
        self._direction = -1.0 if event.button() == Qt.RightButton else 1.0
        if event.button() == Qt.RightButton:
            layer = self.active_raster()
            if layer is None:
                return
            self._layer = layer
            self._stroke = brush_ops.Stroke(layer.pixels, self.settings(),
                                            self.selection_coverage())
            self._stroke.move_to(pos.x(), pos.y(), _pressure(event))
            self.apply(canvas)
            return
        super().mouse_press(canvas, pos, event)

    def apply(self, canvas):
        region = self._stroke.region(pad=1)
        if region is None:
            return
        x0, y0, x1, y1 = region
        sub = self._stroke.original[y0:y1, x0:x1]
        filtered = brush_ops.dodge_burn(sub, 0.5 * self._direction,
                                        self.option("range", "Midtones"))
        brush_ops.apply_filtered(self._stroke, filtered, region)
        self._finish_apply(canvas)


@register_tool
class SmoothTool(_StrokeTool):
    name = "soften"
    label = "Soften / Sharpen"
    icon = "smooth"
    shortcut = "O"
    group = "retouch"
    action_label = "Soften"
    hint = "Left-click softens, right-click sharpens."
    params = [_SIZE, _HARDNESS,
              Param("opacity", "Opacity", "int", 50, 1, 100, suffix="%"), _STEP]

    def __init__(self, app):
        super().__init__(app)
        self._sharpen = False

    def mouse_press(self, canvas, pos, event):
        self._sharpen = event.button() == Qt.RightButton
        if self._sharpen:
            layer = self.active_raster()
            if layer is None:
                return
            self._layer = layer
            self._stroke = brush_ops.Stroke(layer.pixels, self.settings(),
                                            self.selection_coverage())
            self._stroke.move_to(pos.x(), pos.y(), _pressure(event))
            self.apply(canvas)
            return
        super().mouse_press(canvas, pos, event)

    def apply(self, canvas):
        region = self._stroke.region(pad=4)
        if region is None:
            return
        x0, y0, x1, y1 = region
        sub = self._stroke.original[y0:y1, x0:x1]
        if self._sharpen:
            filtered = flt.unsharp(sub, radius=1.2, amount=0.9, threshold=0.0)
            self.action_label = "Sharpen"
        else:
            filtered = flt.gaussian(sub, 1.8)
            self.action_label = "Soften"
        brush_ops.apply_filtered(self._stroke, np.clip(filtered, 0, 1), region)
        self._finish_apply(canvas)


@register_tool
class ScratchRemoverTool(Tool):
    name = "scratch_remover"
    label = "Scratch Remover"
    icon = "scratch_remover"
    shortcut = "X"
    group = "retouch"
    needs_raster = True
    hint = "Drag a box along a scratch or power line to fill it from its surroundings."
    params = [
        Param("width", "Width", "int", 12, 2, 200, suffix=" px"),
        Param("edge", "Edge", "choice", "Flat", choices=("Flat", "Pointed")),
    ]

    def __init__(self, app):
        super().__init__(app)
        self._start: QPointF | None = None
        self._end: QPointF | None = None

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        self._start = pos
        self._end = pos

    def mouse_move(self, canvas, pos, event):
        if self._start is None:
            return
        self._end = pos
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if self._start is None:
            return
        start, end = self._start, pos
        self._start = self._end = None
        canvas.viewport().update()
        layer = self.active_raster()
        if layer is None:
            return
        width = float(self.option("width", 12))
        mask = _line_mask(layer.pixels.shape[:2], start, end, width,
                          pointed=self.option("edge") == "Pointed")
        if mask is None:
            return
        ys, xs = np.nonzero(mask > 0.1)
        if ys.size == 0:
            return
        pad = int(width) + 6
        H, W = layer.pixels.shape[:2]
        y0, y1 = max(0, int(ys.min()) - pad), min(H, int(ys.max()) + 1 + pad)
        x0, x1 = max(0, int(xs.min()) - pad), min(W, int(xs.max()) + 1 + pad)
        before = layer.pixels[y0:y1, x0:x1].copy()
        filled = brush_ops.inpaint_region(before, mask[y0:y1, x0:x1],
                                          radius=max(3, int(width / 2)))
        m = mask[y0:y1, x0:x1][..., None]
        after = (before + (filled - before) * m).astype(np.float32)
        doc = self.doc
        self.app.history.push(
            PixelPatch(layer.pixels, x0, y0, before, after,
                       label="Scratch Remover", on_change=doc.touch))
        doc.touch()
        self.app.refresh_canvas()

    def paint_overlay(self, painter, canvas):
        if self._start is None or self._end is None:
            return
        pen = QPen(QColor(255, 255, 255, 220), 1)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        a = canvas.to_view(self._start)
        b = canvas.to_view(self._end)
        w = float(self.option("width", 12)) * canvas.zoom
        dx, dy = b.x() - a.x(), b.y() - a.y()
        length = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        nx, ny = -dy / length * w / 2.0, dx / length * w / 2.0
        painter.drawPolygon([QPointF(a.x() + nx, a.y() + ny), QPointF(b.x() + nx, b.y() + ny),
                             QPointF(b.x() - nx, b.y() - ny), QPointF(a.x() - nx, a.y() - ny)])


def _line_mask(shape, start: QPointF, end: QPointF, width: float,
               pointed: bool = False) -> np.ndarray | None:
    h, w = shape
    if abs(end.x() - start.x()) < 0.5 and abs(end.y() - start.y()) < 0.5:
        return None
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    x0, y0 = start.x(), start.y()
    x1, y1 = end.x(), end.y()
    dx, dy = x1 - x0, y1 - y0
    length2 = dx * dx + dy * dy
    t = np.clip(((xs - x0) * dx + (ys - y0) * dy) / max(length2, 1e-6), 0.0, 1.0)
    px_ = x0 + t * dx
    py_ = y0 + t * dy
    dist = np.sqrt((xs - px_) ** 2 + (ys - py_) ** 2)
    half = width / 2.0
    if pointed:
        half = half * (1.0 - np.abs(t - 0.5) * 1.2)
    return np.clip(half - dist + 0.5, 0.0, 1.0).astype(np.float32)


@register_tool
class RedEyeTool(Tool):
    name = "red_eye"
    label = "Red Eye Removal"
    icon = "red_eye"
    group = "retouch"
    needs_raster = True
    hint = "Drag over a red pupil to neutralise it."
    params = [Param("strength", "Strength", "int", 100, 10, 100, suffix="%")]

    def __init__(self, app):
        super().__init__(app)
        self._start: QPointF | None = None
        self._end: QPointF | None = None

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        self._start = self._end = pos

    def mouse_move(self, canvas, pos, event):
        if self._start is not None:
            self._end = pos
            canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if self._start is None:
            return
        start, end = self._start, pos
        self._start = self._end = None
        canvas.viewport().update()
        layer = self.active_raster()
        if layer is None:
            return
        cx, cy = (start.x() + end.x()) / 2.0, (start.y() + end.y()) / 2.0
        rx = max(abs(end.x() - start.x()) / 2.0, 6.0)
        ry = max(abs(end.y() - start.y()) / 2.0, 6.0)
        H, W = layer.pixels.shape[:2]
        x0, x1 = max(0, int(cx - rx - 2)), min(W, int(cx + rx + 3))
        y0, y1 = max(0, int(cy - ry - 2)), min(H, int(cy + ry + 3))
        if x1 <= x0 or y1 <= y0:
            return
        from ...core.selection import ellipse_mask

        area = ellipse_mask(x1 - x0, y1 - y0, cx - x0, cy - y0, rx, ry, feather=1.0)
        before = layer.pixels[y0:y1, x0:x1].copy()
        fixed = brush_ops.remove_red_eye(before, float(self.option("strength", 100)) / 100.0)
        after = (before + (fixed - before) * area[..., None]).astype(np.float32)
        doc = self.doc
        self.app.history.push(
            PixelPatch(layer.pixels, x0, y0, before, after,
                       label="Red Eye Removal", on_change=doc.touch))
        doc.touch()
        self.app.refresh_canvas()

    def paint_overlay(self, painter, canvas):
        if self._start is None or self._end is None:
            return
        pen = QPen(QColor(255, 255, 255, 220), 1)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        a, b = canvas.to_view(self._start), canvas.to_view(self._end)
        from PySide6.QtCore import QRectF
        painter.drawEllipse(QRectF(a, b).normalized())


@register_tool
class MakeoverTool(_StrokeTool):
    name = "makeover"
    label = "Makeover"
    icon = "makeover"
    group = "retouch"
    action_label = "Makeover"
    hint = "Blemish Fixer heals spots; Skin Smoother evens out skin texture."
    params = [
        Param("mode", "Mode", "choice", "Blemish Fixer",
              choices=("Blemish Fixer", "Skin Smoother", "Suntan", "Eye Drop")),
        _SIZE,
        Param("opacity", "Strength", "int", 70, 1, 100, suffix="%"),
        Param("hardness", "Hardness", "int", 70, 0, 100, suffix="%"),
        _STEP,
    ]

    def apply(self, canvas):
        region = self._stroke.region(pad=4)
        if region is None:
            return
        x0, y0, x1, y1 = region
        sub = self._stroke.original[y0:y1, x0:x1]
        mode = self.option("mode", "Blemish Fixer")
        if mode == "Blemish Fixer":
            cov = self._stroke.coverage[y0:y1, x0:x1]
            filtered = brush_ops.inpaint_region(sub, cov, radius=5)
        elif mode == "Skin Smoother":
            filtered = brush_ops.smooth_skin(sub, 0.7)
        elif mode == "Suntan":
            from ...ops import color_math as cm
            h, s, l = cm.rgb_to_hsl(sub)
            h = h + (28.0 - h) * 0.25
            s = np.clip(s * 1.18 + 0.05, 0.0, 1.0)
            l = np.clip(l * 0.93, 0.0, 1.0)
            filtered = cm.with_alpha(cm.hsl_to_rgb(h, s, l), sub)
        else:   # Eye Drop: brightens the whites of the eye
            y = px.luma(sub)
            from ...ops import color_math as cm
            lift = np.clip((y - 0.35) / 0.4, 0.0, 1.0)
            filtered = np.clip(sub + lift[..., None] * 0.18, 0.0, 1.0)
            filtered = cm.with_alpha(filtered, sub)
        brush_ops.apply_filtered(self._stroke, np.clip(filtered, 0, 1), region)
        self._finish_apply(canvas)
