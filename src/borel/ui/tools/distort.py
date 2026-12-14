"""Distortion tools: the warp brush and the mesh warp."""
from __future__ import annotations

import math

import numpy as np

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPen

from ...core.history import PixelPatch
from ...ops import warp
from ...ops.registry import Param
from .base import Tool, register_tool

try:
    import cv2
except ImportError:                                   # pragma: no cover
    cv2 = None

#: Longest edge of the preview while a mesh is being dragged.  Warping the
#: whole of a large photo for every mouse move would not keep up, so the drag
#: shows a smaller copy and the full-size warp happens once, on Apply.
PREVIEW_EDGE = 1100


@register_tool
class WarpBrushTool(Tool):
    name = "warp_brush"
    label = "Warp Brush"
    icon = "warp"
    shortcut = "W"
    group = "distort"
    hint = ("Push the picture around as if it were wet paint. "
            "Iron out brings an area back towards how it started.")
    needs_raster = True
    params = [
        Param("mode", "Mode", "choice", "Push", choices=warp.WARP_MODES),
        Param("size", "Size", "int", 120, 5, 2000, suffix=" px"),
        Param("strength", "Strength", "int", 50, 1, 100, suffix="%"),
        Param("hardness", "Hardness", "int", 40, 0, 100, suffix="%"),
    ]

    def __init__(self, app):
        super().__init__(app)
        # A warp session spans as many strokes as you like.  It has to: Iron
        # out works by easing the accumulated displacement back towards
        # nothing, so if every stroke started afresh it could only undo
        # warping done without lifting the mouse, which is not what anyone
        # means by it.  The session holds the pixels as they were when it
        # started and the displacement built up since.
        self._layer = None
        self._original: np.ndarray | None = None
        self._field: np.ndarray | None = None
        self._mark = None
        self._stroke_before: np.ndarray | None = None
        self._coverage: np.ndarray | None = None
        self._last: QPointF | None = None
        self._dirty: list | None = None
        self._cursor_pos: QPointF | None = None
        self._rng = np.random.default_rng()

    def _session_valid(self, layer) -> bool:
        """Is the layer still exactly as this tool last left it?

        The session only makes sense while the pixels still match the
        displacement built up against them, so what matters is whether this
        tool's own last stroke is still the most recent thing in the history.
        Undo takes it off the top and the session ends; redo puts it back and
        the session is good again.  Checking the history rather than the
        pixels keeps this instant on a large photo.
        """
        if (self._layer is not layer or self._field is None
                or self._original is None
                or self._original.shape != layer.pixels.shape):
            return False
        return self._mark is not None and self.app.history.last() is self._mark

    def end_session(self) -> None:
        self._layer = None
        self._original = None
        self._field = None
        self._mark = None

    def deactivate(self, canvas):
        self.end_session()

    def cursor(self):
        return QCursor(Qt.CrossCursor)

    # --- the stroke -------------------------------------------------------

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        layer = self.active_raster()
        if layer is None:
            return
        if not self._session_valid(layer):
            # Anything else that touched the layer ends the old session.
            self._layer = layer
            self._original = layer.pixels.copy()
            height, width = layer.pixels.shape[:2]
            self._field = warp.empty_field(width, height)
        self._stroke_before = layer.pixels.copy()
        self._coverage = self.selection_coverage()
        self._last = pos
        self._dirty = None
        self._stamp(pos, (0.0, 0.0))

    def mouse_move(self, canvas, pos, event):
        self._cursor_pos = pos
        if self._field is None or self._last is None:
            canvas.viewport().update()
            return
        dx, dy = pos.x() - self._last.x(), pos.y() - self._last.y()
        distance = math.hypot(dx, dy)
        radius = max(float(self.option("size", 120)) / 2.0, 1.0)
        # Push lays its dabs along the stroke; the others build up where you
        # brush, so they register much smaller movements.
        step = 0.12 if str(self.option("mode", "Push")) == "Push" else 0.03
        spacing = max(radius * step, 1.0)
        if distance < spacing:
            return
        steps = int(distance / spacing)
        step_x, step_y = dx / distance * spacing, dy / distance * spacing
        at = QPointF(self._last)
        for _ in range(steps):
            at = QPointF(at.x() + step_x, at.y() + step_y)
            self._stamp(at, (step_x, step_y))
        self._last = at

    def mouse_release(self, canvas, pos, event):
        layer, before_pixels, dirty = self._layer, self._stroke_before, self._dirty
        self._stroke_before = None
        self._coverage = None
        self._last = None
        self._dirty = None
        if layer is None or before_pixels is None or dirty is None:
            return
        x0, y0, x1, y1 = dirty
        before = before_pixels[y0:y1, x0:x1].copy()
        after = layer.pixels[y0:y1, x0:x1].copy()
        if np.array_equal(before, after):
            return
        # One stroke, one undo step, while the session carries on.
        patch = PixelPatch(layer.pixels, x0, y0, before, after,
                           label=f"Warp Brush ({self.option('mode', 'Push')})",
                           on_change=self.app.refresh_canvas)
        self.app.history.push(patch, run=False)
        self._mark = patch
        self.app.document.touch()
        self.app.refresh_canvas()

    def _stamp(self, pos: QPointF, motion: tuple) -> None:
        field = self._field
        if field is None or self._layer is None:
            return
        radius = max(float(self.option("size", 120)) / 2.0, 1.0)
        mode = str(self.option("mode", "Push"))
        # Push follows the hand, so it needs the stroke to be moving; the
        # others work on a held brush and build up where it rests.
        strength = float(self.option("strength", 50))
        if mode != "Push":
            strength *= 0.35
        warp.dab(field, pos.x(), pos.y(), radius, strength, mode, motion,
                 hardness=float(self.option("hardness", 40)) / 100.0, rng=self._rng)
        warp.clamp_field(field, radius * 2.0)

        margin = int(radius * 2.5) + 4
        height, width = self._layer.pixels.shape[:2]
        x0 = max(0, int(pos.x() - margin))
        y0 = max(0, int(pos.y() - margin))
        x1 = min(width, int(pos.x() + margin))
        y1 = min(height, int(pos.y() + margin))
        if x0 >= x1 or y0 >= y1:
            return

        patch = warp.apply_field_region(self._original, field, x0, y0, x1, y1)
        if self._coverage is not None:
            weight = self._coverage[y0:y1, x0:x1][..., None]
            patch = self._original[y0:y1, x0:x1] * (1.0 - weight) + patch * weight
        self._layer.pixels[y0:y1, x0:x1] = patch

        if self._dirty is None:
            self._dirty = [x0, y0, x1, y1]
        else:
            self._dirty = [min(self._dirty[0], x0), min(self._dirty[1], y0),
                           max(self._dirty[2], x1), max(self._dirty[3], y1)]
        self.app.document.touch()
        if self.app.canvas is not None:
            self.app.canvas.invalidate()

    def paint_overlay(self, painter, canvas):
        """Show the brush footprint, which matters more here than with paint."""
        if self._cursor_pos is None:
            return
        radius = max(float(self.option("size", 120)) / 2.0, 1.0) * canvas.zoom
        centre = canvas.to_view(self._cursor_pos)
        for color, width in ((QColor(0, 0, 0, 160), 2.0),
                             (QColor(255, 255, 255, 220), 1.0)):
            pen = QPen(color, width)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(centre, radius, radius)


@register_tool
class MeshWarpTool(Tool):
    name = "mesh_warp"
    label = "Mesh Warp"
    icon = "mesh"
    shortcut = "W"
    group = "distort"
    hint = ("Drag the grid handles to reshape the picture, then press Enter. "
            "Shift keeps a handle on one axis.")
    needs_raster = True
    params = [
        Param("columns", "Columns", "int", 5, 2, 30),
        Param("rows", "Rows", "int", 4, 2, 30),
        Param("show_grid", "Show the grid", "bool", True),
    ]

    def __init__(self, app):
        super().__init__(app)
        self.nodes: np.ndarray | None = None
        self._drag: tuple | None = None
        self._grab = QPointF()
        self._start_node = None
        self._small: np.ndarray | None = None
        self._small_size: tuple | None = None

    # --- setting up -------------------------------------------------------

    def activate(self, canvas):
        self.reset_mesh()
        self.app.set_tool_action_buttons([("Apply", self.apply_warp),
                                          ("Reset", self.reset_mesh),
                                          ("Cancel", self.cancel)])
        self.status(self.hint)

    def deactivate(self, canvas):
        self.app.set_tool_action_buttons([])
        self.nodes = None
        self._small = None
        if self.app.canvas is not None:
            self.app.canvas.clear_preview()

    def reset_mesh(self) -> None:
        doc = self.doc
        if doc is None:
            return
        self.nodes = warp.mesh_nodes(doc.width, doc.height,
                                     int(self.option("columns", 5)),
                                     int(self.option("rows", 4)))
        self._small = None
        if self.app.canvas is not None:
            self.app.canvas.clear_preview()
            self.app.canvas.viewport().update()

    def options_changed(self) -> None:
        """A different grid means a fresh mesh; the old handles no longer fit."""
        if self.nodes is None:
            return
        rows, columns = self.nodes.shape[:2]
        if (columns != int(self.option("columns", 5))
                or rows != int(self.option("rows", 4))):
            self.reset_mesh()
        elif self.app.canvas is not None:
            self.app.canvas.viewport().update()

    # --- dragging ---------------------------------------------------------

    def _node_at(self, pos: QPointF):
        if self.nodes is None or self.app.canvas is None:
            return None
        tolerance = 11.0 / max(self.app.canvas.zoom, 1e-6)
        rows, columns = self.nodes.shape[:2]
        best, best_distance = None, tolerance
        for r in range(rows):
            for c in range(columns):
                node = self.nodes[r, c]
                distance = math.hypot(node[0] - pos.x(), node[1] - pos.y())
                if distance <= best_distance:
                    best, best_distance = (r, c), distance
        return best

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton or self.nodes is None:
            return
        self._drag = self._node_at(pos)
        if self._drag is not None:
            self._grab = pos
            self._start_node = self.nodes[self._drag].copy()

    def mouse_move(self, canvas, pos, event):
        if self._drag is None or self.nodes is None:
            return
        dx = pos.x() - self._grab.x()
        dy = pos.y() - self._grab.y()
        if event.modifiers() & Qt.ShiftModifier:
            if abs(dx) > abs(dy):
                dy = 0.0
            else:
                dx = 0.0
        wanted = self._start_node + np.array([dx, dy], dtype=np.float32)
        self.nodes[self._drag] = wanted
        doc = self.doc
        warp.clamp_nodes(self.nodes, doc.width, doc.height, self._drag)
        if not np.allclose(self.nodes[self._drag], wanted, atol=0.5):
            self.status("The handle is as far from its neighbours as the mesh "
                        "allows — move the ones beside it too, or use a "
                        "finer grid.")
        self._update_preview()
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        self._drag = None

    def key_press(self, canvas, event) -> bool:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.apply_warp()
            return True
        if event.key() == Qt.Key_Escape:
            self.cancel()
            return True
        return False

    # --- preview and apply -------------------------------------------------

    def _update_preview(self) -> None:
        doc = self.doc
        canvas = self.app.canvas
        if doc is None or canvas is None or self.nodes is None or cv2 is None:
            return
        base = doc.composite()
        height, width = base.shape[:2]
        scale = min(1.0, PREVIEW_EDGE / max(width, height))
        if scale >= 1.0:
            canvas.set_preview(warp.warp_mesh(base, self.nodes))
            return
        small_w, small_h = max(int(width * scale), 2), max(int(height * scale), 2)
        if self._small is None or self._small_size != (small_w, small_h):
            self._small = cv2.resize(base, (small_w, small_h),
                                     interpolation=cv2.INTER_AREA)
            self._small_size = (small_w, small_h)
        nodes = warp.downscale_nodes(self.nodes, width, height, small_w, small_h)
        warped = warp.warp_mesh(self._small, nodes)
        canvas.set_preview(cv2.resize(warped, (width, height),
                                      interpolation=cv2.INTER_LINEAR))

    def apply_warp(self) -> None:
        layer = self.active_raster()
        if layer is None or self.nodes is None:
            return
        doc = self.doc
        rest = warp.mesh_nodes(doc.width, doc.height, *self.nodes.shape[:2][::-1])
        if np.allclose(self.nodes, rest, atol=1e-3):
            self.status("The mesh has not been moved.")
            return

        before = layer.pixels.copy()
        after = warp.warp_mesh(before, self.nodes)
        coverage = self.selection_coverage()
        if coverage is not None:
            weight = coverage[..., None]
            after = before * (1.0 - weight) + after * weight

        if self.app.canvas is not None:
            self.app.canvas.clear_preview()
        self.app.history.push(
            PixelPatch(layer.pixels, 0, 0, before, after, label="Mesh Warp",
                       on_change=self.app.refresh_canvas))
        self.reset_mesh()
        self.app.refresh_canvas()

    def cancel(self) -> None:
        self.reset_mesh()
        self.app.refresh_canvas()

    # --- overlay ----------------------------------------------------------

    def paint_overlay(self, painter, canvas):
        if self.nodes is None or not self.option("show_grid", True):
            return
        rows, columns = self.nodes.shape[:2]
        view = [[canvas.to_view(QPointF(float(self.nodes[r, c, 0]),
                                        float(self.nodes[r, c, 1])))
                 for c in range(columns)] for r in range(rows)]

        pen = QPen(QColor(255, 255, 255, 170), 1.0)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for r in range(rows):
            painter.drawPolyline(view[r])
        for c in range(columns):
            painter.drawPolyline([view[r][c] for r in range(rows)])

        painter.setPen(QPen(QColor(0, 0, 0, 170), 1))
        for r in range(rows):
            for c in range(columns):
                moved = not np.allclose(
                    self.nodes[r, c],
                    warp.mesh_nodes(self.doc.width, self.doc.height,
                                    columns, rows)[r, c], atol=0.5)
                painter.setBrush(QColor(120, 200, 120, 240) if moved
                                 else QColor(255, 255, 255, 235))
                pt = view[r][c]
                painter.drawRect(QRectF(pt.x() - 3.5, pt.y() - 3.5, 7, 7))
