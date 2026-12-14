"""Text and vector shape tools, and the Pick tool that edits their objects."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontDatabase, QPen
from PySide6.QtWidgets import QApplication

from ...core import vector as vec
from ...core.history import CallbackCommand
from ...core.layer import VectorLayer
from ...ops.registry import Param
from .base import Tool, register_tool

HANDLE = 7.0
ROTATE_OFFSET = 22.0


def _font_families() -> tuple[str, ...]:
    """Installed families, with the generic aliases first so the default is
    always something that exists."""
    try:
        families = [str(f) for f in QFontDatabase.families()]
    except Exception:
        families = []
    generic = [f for f in ("Sans Serif", "Serif", "Monospace") if f in families]
    rest = sorted(f for f in families if f not in generic)
    return tuple(generic + rest) or ("Sans Serif",)


class _VectorTool(Tool):
    """Shared helpers: finding or creating a vector layer, and undo wrapping."""

    needs_raster = False

    def target_layer(self, create: bool = True) -> VectorLayer | None:
        doc = self.doc
        if doc is None:
            return None
        layer = doc.active_layer
        if isinstance(layer, VectorLayer):
            if layer.locked:
                self.status(f"Layer “{layer.name}” is locked.")
                return None
            return layer
        if not create:
            return None
        return self.app.add_vector_layer()

    # --- undoable object edits -------------------------------------------

    def add_object(self, layer: VectorLayer, obj, label: str) -> None:
        doc = self.doc

        def do():
            layer.objects.append(obj)
            layer.invalidate()
            doc.touch()

        def undo():
            if obj in layer.objects:
                layer.objects.remove(obj)
            layer.invalidate()
            doc.touch()

        self.app.history.push(CallbackCommand(do, undo, label=label))
        self.app.refresh_canvas()
        self.app.layers_palette.refresh()

    def remove_object(self, layer: VectorLayer, obj, label: str = "Delete Object") -> None:
        doc = self.doc
        index = layer.objects.index(obj) if obj in layer.objects else len(layer.objects)

        def do():
            if obj in layer.objects:
                layer.objects.remove(obj)
            layer.invalidate()
            doc.touch()

        def undo():
            layer.objects.insert(min(index, len(layer.objects)), obj)
            layer.invalidate()
            doc.touch()

        self.app.history.push(CallbackCommand(do, undo, label=label))
        self.app.refresh_canvas()

    def commit_change(self, layer: VectorLayer, obj, before: dict, label: str,
                      merge_key: str | None = None) -> None:
        """Record an edit to one object, given the state it started from."""
        after = vec.snapshot_object(obj)
        if after == before:
            return
        doc = self.doc

        def do():
            vec.restore_object(obj, after)
            layer.invalidate()
            doc.touch()

        def undo():
            vec.restore_object(obj, before)
            layer.invalidate()
            doc.touch()

        self.app.history.push(CallbackCommand(do, undo, label=label,
                                              merge_key=merge_key), run=False)
        layer.invalidate()
        doc.touch()
        self.app.refresh_canvas()

    def touch(self, layer: VectorLayer) -> None:
        layer.invalidate()
        self.doc.touch()
        if self.app.canvas is not None:
            self.app.canvas.invalidate()

    # --- style from the current options ----------------------------------

    def stroke_style(self) -> vec.StrokeStyle:
        return vec.StrokeStyle(
            enabled=bool(self.option("stroke", True)),
            color=vec.normalise_color(self.app.background_color()),
            width=float(self.option("stroke_width", 2)),
            style=str(self.option("line_style", "Solid")),
            join=str(self.option("join", "Miter")),
            cap=str(self.option("cap", "Flat")),
        )

    def fill_style(self) -> vec.FillStyle:
        return vec.FillStyle(
            enabled=bool(self.option("fill", True)),
            color=vec.normalise_color(self.app.foreground_color()),
        )


# ---------------------------------------------------------------- selection

def _handle_points(rect: QRectF):
    cx, cy = rect.center().x(), rect.center().y()
    return {
        "tl": (rect.left(), rect.top()), "t": (cx, rect.top()),
        "tr": (rect.right(), rect.top()), "r": (rect.right(), cy),
        "br": (rect.right(), rect.bottom()), "b": (cx, rect.bottom()),
        "bl": (rect.left(), rect.bottom()), "l": (rect.left(), cy),
    }


def _resize_rect(rect: QRectF, handle: str, dx: float, dy: float,
                 keep_ratio: bool) -> QRectF:
    out = QRectF(rect)
    if "l" in handle:
        out.setLeft(out.left() + dx)
    if "r" in handle:
        out.setRight(out.right() + dx)
    if "t" in handle:
        out.setTop(out.top() + dy)
    if "b" in handle:
        out.setBottom(out.bottom() + dy)
    out = out.normalized()
    if keep_ratio and rect.width() > 1e-6 and rect.height() > 1e-6:
        ratio = rect.width() / rect.height()
        if out.width() / max(out.height(), 1e-6) > ratio:
            height = out.width() / ratio
            if "t" in handle:
                out.setTop(out.bottom() - height)
            else:
                out.setBottom(out.top() + height)
        else:
            width = out.height() * ratio
            if "l" in handle:
                out.setLeft(out.right() - width)
            else:
                out.setRight(out.left() + width)
    return QRectF(out.x(), out.y(), max(out.width(), 1.0), max(out.height(), 1.0))


@register_tool
class PickTool(_VectorTool):
    name = "pick"
    label = "Pick"
    icon = "pen"
    shortcut = "K"
    group = "vector"
    hint = ("Select, move, resize and rotate text and shapes. "
            "Shift keeps the proportions; Delete removes the object.")
    params = [
        Param("keep_ratio", "Keep proportions", "bool", False),
        Param("rotation", "Rotation", "float", 0.0, -180.0, 180.0, 1.0, 1,
              suffix="°"),
    ]

    def __init__(self, app):
        super().__init__(app)
        self.selected = None
        self._layer = None
        self._mode = None
        self._handle = ""
        self._start = QPointF()
        self._start_rect = QRectF()
        self._start_rotation = 0.0
        self._before: dict | None = None

    # --- selection -------------------------------------------------------

    def activate(self, canvas):
        self.status(self.hint)

    def deactivate(self, canvas):
        self.select(None, None)

    def select(self, layer, obj) -> None:
        self._layer = layer
        self.selected = obj
        if obj is not None:
            self.options["rotation"] = float(obj.rotation)
            self.app.refresh_tool_options()
        # The Objects menu depends on there being a selection.
        self.app.refresh_actions()
        if self.app.canvas is not None:
            self.app.canvas.viewport().update()

    def _pick_at(self, pos: QPointF):
        """Topmost object under the cursor, searching the active layer first."""
        doc = self.doc
        if doc is None:
            return None, None
        layers = [l for l in doc.layers if isinstance(l, VectorLayer) and l.visible]
        active = doc.active_layer
        if isinstance(active, VectorLayer) and active in layers:
            layers.remove(active)
            layers.insert(0, active)
        tolerance = 4.0 / max(self.app.canvas.zoom if self.app.canvas else 1.0, 1e-6)
        for layer in layers:
            for obj in reversed(layer.objects):
                if obj.visible and obj.contains(pos, tolerance):
                    return layer, obj
        return None, None

    def _handle_at(self, pos: QPointF) -> str:
        if self.selected is None or self.app.canvas is None:
            return ""
        tolerance = HANDLE / max(self.app.canvas.zoom, 1e-6)
        rect = self.selected.bounds()
        rotate_at = QPointF(rect.center().x(),
                            rect.top() - ROTATE_OFFSET / max(self.app.canvas.zoom, 1e-6))
        if (pos - rotate_at).manhattanLength() < tolerance * 1.4:
            return "rotate"
        for name, (hx, hy) in _handle_points(rect).items():
            if abs(pos.x() - hx) <= tolerance and abs(pos.y() - hy) <= tolerance:
                return name
        return ""

    # --- input -----------------------------------------------------------

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        handle = self._handle_at(pos)
        if handle and self.selected is not None:
            self._mode = "rotate" if handle == "rotate" else "resize"
            self._handle = handle
            self._start = pos
            self._start_rect = self.selected.bounds()
            self._start_rotation = float(self.selected.rotation)
            self._before = vec.snapshot_object(self.selected)
            return

        layer, obj = self._pick_at(pos)
        if obj is None:
            self.select(None, None)
            return
        if layer is not self.doc.active_layer:
            # Picking an object on another layer makes that layer active.
            for i, l in enumerate(self.doc.layers):
                if l is layer:
                    self.doc.active_index = i
                    self.app.layers_palette.refresh()
                    break
        self.select(layer, obj)
        self._mode = "move"
        self._start = pos
        self._before = vec.snapshot_object(obj)

    def mouse_move(self, canvas, pos, event):
        if self._mode is None:
            cursor = Qt.SizeAllCursor if self._handle_at(pos) else Qt.ArrowCursor
            canvas.viewport().setCursor(cursor)
            return
        if self.selected is None:
            return
        dx = pos.x() - self._start.x()
        dy = pos.y() - self._start.y()

        if self._mode == "move":
            if event.modifiers() & Qt.ShiftModifier:
                if abs(dx) > abs(dy):
                    dy = 0.0
                else:
                    dx = 0.0
            vec.restore_object(self.selected, self._before)
            self.selected.move_by(dx, dy)
        elif self._mode == "resize":
            keep = bool(self.option("keep_ratio", False)) or bool(
                event.modifiers() & Qt.ShiftModifier)
            rect = _resize_rect(self._start_rect, self._handle, dx, dy, keep)
            vec.restore_object(self.selected, self._before)
            self.selected.scale_to(rect)
        elif self._mode == "rotate":
            centre = self._start_rect.center()
            angle = math.degrees(math.atan2(pos.y() - centre.y(), pos.x() - centre.x()))
            start = math.degrees(math.atan2(self._start.y() - centre.y(),
                                            self._start.x() - centre.x()))
            delta = angle - start
            if event.modifiers() & Qt.ShiftModifier:
                delta = round(delta / 15.0) * 15.0
            self.selected.rotation = self._start_rotation + delta
            self.options["rotation"] = round(self.selected.rotation, 1)
        self.touch(self._layer)

    def mouse_release(self, canvas, pos, event):
        if self._mode is None or self.selected is None:
            return
        label = {"move": "Move Object", "resize": "Resize Object",
                 "rotate": "Rotate Object"}[self._mode]
        self._mode = None
        self._handle = ""
        if self._before is not None:
            self.commit_change(self._layer, self.selected, self._before, label)
            self._before = None
        self.app.refresh_tool_options()

    def double_click(self, canvas, pos, event):
        """Double-clicking text hands it to the Text tool for editing."""
        layer, obj = self._pick_at(pos)
        if obj is not None and obj.kind == "text":
            self.app.select_tool("text")
            text_tool = canvas.tool
            if hasattr(text_tool, "begin_editing"):
                text_tool.begin_editing(layer, obj, obj.index_at(pos))

    def key_press(self, canvas, event) -> bool:
        if self.selected is None:
            return False
        key = event.key()
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove_object(self._layer, self.selected)
            self.select(None, None)
            return True
        step = 10.0 if event.modifiers() & Qt.ShiftModifier else 1.0
        moves = {Qt.Key_Left: (-step, 0.0), Qt.Key_Right: (step, 0.0),
                 Qt.Key_Up: (0.0, -step), Qt.Key_Down: (0.0, step)}
        if key in moves:
            before = vec.snapshot_object(self.selected)
            self.selected.move_by(*moves[key])
            self.commit_change(self._layer, self.selected, before, "Move Object",
                               merge_key=f"nudge:{self.selected.id}")
            return True
        if key == Qt.Key_Escape:
            self.select(None, None)
            return True
        return False

    def options_changed(self) -> None:
        if self.selected is None:
            return
        wanted = float(self.option("rotation", 0.0))
        if abs(wanted - float(self.selected.rotation)) > 1e-6:
            before = vec.snapshot_object(self.selected)
            self.selected.rotation = wanted
            self.commit_change(self._layer, self.selected, before, "Rotate Object",
                               merge_key=f"rotate:{self.selected.id}")

    # --- overlay ---------------------------------------------------------

    def paint_overlay(self, painter, canvas):
        if self.selected is None:
            return
        rect = self.selected.bounds()
        view = QRectF(canvas.to_view(rect.topLeft()), canvas.to_view(rect.bottomRight()))
        pen = QPen(QColor(47, 127, 209, 230), 1.2)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(view)

        painter.setPen(QPen(QColor(0, 0, 0, 190), 1))
        painter.setBrush(QColor(255, 255, 255, 240))
        for hx, hy in _handle_points(view).values():
            painter.drawRect(QRectF(hx - HANDLE / 2, hy - HANDLE / 2, HANDLE, HANDLE))

        rotate_at = QPointF(view.center().x(), view.top() - ROTATE_OFFSET)
        painter.setPen(QPen(QColor(47, 127, 209, 220), 1.2))
        painter.drawLine(QPointF(view.center().x(), view.top()), rotate_at)
        painter.setPen(QPen(QColor(0, 0, 0, 190), 1))
        painter.setBrush(QColor(120, 200, 120, 240))
        painter.drawEllipse(rotate_at, HANDLE / 2 + 1, HANDLE / 2 + 1)


# -------------------------------------------------------------------- text

@register_tool
class TextTool(_VectorTool):
    name = "text"
    label = "Text"
    icon = "text"
    shortcut = "T"
    group = "vector"
    hint = ("Click to place text and start typing. Click existing text to edit it. "
            "Esc or picking another tool finishes.")

    def __init__(self, app):
        super().__init__(app)
        self.params = [
            Param("family", "Font", "choice", "Sans Serif", choices=_font_families()),
            Param("size", "Size", "int", 48, 4, 1000, suffix=" px"),
            Param("bold", "Bold", "bool", False),
            Param("italic", "Italic", "bool", False),
            Param("underline", "Underline", "bool", False),
            Param("alignment", "Align", "choice", "Left", choices=vec.ALIGNMENTS),
            Param("line_spacing", "Line spacing", "float", 1.0, 0.5, 3.0, 0.05, 2),
            Param("letter_spacing", "Letter spacing", "int", 0, -20, 100, suffix="%"),
            Param("fill", "Fill", "bool", True,
                  hint="Filled with the foreground colour."),
            Param("stroke", "Stroke", "bool", False,
                  hint="Outlined with the background colour."),
            Param("stroke_width", "Stroke width", "float", 2.0, 0.1, 50.0, 0.5, 1,
                  suffix=" px"),
            Param("antialias", "Anti-alias", "bool", True),
        ]
        self.options = {p.name: p.default for p in self.params}
        self.editing = None
        self._layer = None
        self._caret = 0
        self._before: dict | None = None
        self._blink = True
        self._timer = QTimer(app)
        self._timer.setInterval(530)
        self._timer.timeout.connect(self._tick)

    def cursor(self):
        return QCursor(Qt.IBeamCursor)

    # --- editing session --------------------------------------------------

    def begin_editing(self, layer, obj, caret: int) -> None:
        self.editing = obj
        self._layer = layer
        self._caret = max(0, min(caret, len(obj.text)))
        self._before = vec.snapshot_object(obj)
        self._blink = True
        self._timer.start()
        self.app.set_text_editing(True)
        self.options.update({
            "family": obj.family, "size": int(round(obj.size)), "bold": obj.bold,
            "italic": obj.italic, "underline": obj.underline,
            "alignment": obj.alignment, "line_spacing": round(obj.line_spacing, 2),
            "letter_spacing": int(round(obj.letter_spacing)),
            "fill": obj.fill.enabled, "stroke": obj.stroke.enabled,
            "stroke_width": obj.stroke.width, "antialias": obj.antialias,
        })
        self.app.refresh_tool_options()
        self.status("Typing text — press Esc when you are done.")
        if self.app.canvas is not None:
            self.app.canvas.viewport().update()

    def finish_editing(self) -> None:
        obj, layer, before = self.editing, self._layer, self._before
        self.editing = None
        self._layer = None
        self._before = None
        self._timer.stop()
        self.app.set_text_editing(False)
        if obj is None or layer is None:
            return
        if not obj.text.strip():
            # An empty text object is not worth keeping.
            if obj in layer.objects:
                self.remove_object(layer, obj, "Delete Empty Text")
            return
        if before is not None:
            self.commit_change(layer, obj, before, "Edit Text")
        if self.app.canvas is not None:
            self.app.canvas.viewport().update()

    def deactivate(self, canvas):
        self.finish_editing()

    def _tick(self) -> None:
        self._blink = not self._blink
        if self.app.canvas is not None:
            self.app.canvas.viewport().update()

    # --- input -------------------------------------------------------------

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        if self.editing is not None:
            if self.editing.contains(pos, 6.0 / max(canvas.zoom, 1e-6)):
                self._caret = self.editing.index_at(pos)
                self._blink = True
                canvas.viewport().update()
                return
            self.finish_editing()

        existing_layer, existing = self._text_at(pos)
        if existing is not None:
            self.begin_editing(existing_layer, existing, existing.index_at(pos))
            return

        layer = self.target_layer()
        if layer is None:
            return
        obj = vec.TextObject(
            name="Text",
            text="",
            x=pos.x(),
            y=pos.y(),
            family=str(self.option("family", "Sans Serif")),
            size=float(self.option("size", 48)),
            bold=bool(self.option("bold", False)),
            italic=bool(self.option("italic", False)),
            underline=bool(self.option("underline", False)),
            alignment=str(self.option("alignment", "Left")),
            line_spacing=float(self.option("line_spacing", 1.0)),
            letter_spacing=float(self.option("letter_spacing", 0.0)),
            antialias=bool(self.option("antialias", True)),
            fill=self.fill_style(),
            stroke=self.stroke_style(),
        )
        self.add_object(layer, obj, "Add Text")
        self.begin_editing(layer, obj, 0)

    def _text_at(self, pos: QPointF):
        doc = self.doc
        if doc is None:
            return None, None
        tolerance = 6.0 / max(self.app.canvas.zoom if self.app.canvas else 1.0, 1e-6)
        layers = [l for l in doc.layers if isinstance(l, VectorLayer) and l.visible]
        for layer in reversed(layers):
            for obj in reversed(layer.objects):
                if obj.kind == "text" and obj.visible and obj.contains(pos, tolerance):
                    return layer, obj
        return None, None

    def key_press(self, canvas, event) -> bool:
        obj = self.editing
        if obj is None:
            return False
        key = event.key()
        modifiers = event.modifiers()

        if key == Qt.Key_Escape:
            self.finish_editing()
            return True
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if modifiers & (Qt.ControlModifier | Qt.KeypadModifier):
                self.finish_editing()
                return True
            self._insert("\n")
            return True
        if key == Qt.Key_Backspace:
            if self._caret > 0:
                obj.text = obj.text[: self._caret - 1] + obj.text[self._caret:]
                self._caret -= 1
                self._changed()
            return True
        if key == Qt.Key_Delete:
            if self._caret < len(obj.text):
                obj.text = obj.text[: self._caret] + obj.text[self._caret + 1:]
                self._changed()
            return True
        if key == Qt.Key_Left:
            self._caret = max(0, self._caret - 1)
            self._blink = True
            canvas.viewport().update()
            return True
        if key == Qt.Key_Right:
            self._caret = min(len(obj.text), self._caret + 1)
            self._blink = True
            canvas.viewport().update()
            return True
        if key in (Qt.Key_Up, Qt.Key_Down):
            self._move_line(-1 if key == Qt.Key_Up else 1)
            canvas.viewport().update()
            return True
        if key == Qt.Key_Home:
            self._caret = obj.text.rfind("\n", 0, self._caret) + 1
            canvas.viewport().update()
            return True
        if key == Qt.Key_End:
            nxt = obj.text.find("\n", self._caret)
            self._caret = len(obj.text) if nxt < 0 else nxt
            canvas.viewport().update()
            return True
        if modifiers & Qt.ControlModifier and key == Qt.Key_V:
            text = QApplication.clipboard().text()
            if text:
                self._insert(text)
            return True
        if modifiers & Qt.ControlModifier:
            return False          # leave Ctrl shortcuts to the window

        text = event.text()
        if text and text.isprintable():
            self._insert(text)
            return True
        return False

    def _insert(self, text: str) -> None:
        obj = self.editing
        obj.text = obj.text[: self._caret] + text + obj.text[self._caret:]
        self._caret += len(text)
        self._changed()

    def _move_line(self, direction: int) -> None:
        obj = self.editing
        lines = obj.text.split("\n")
        row, column, consumed = 0, self._caret, 0
        for row, line in enumerate(lines):
            if consumed + len(line) >= self._caret:
                column = self._caret - consumed
                break
            consumed += len(line) + 1
        target = max(0, min(row + direction, len(lines) - 1))
        if target == row:
            return
        offset = sum(len(l) + 1 for l in lines[:target])
        self._caret = offset + min(column, len(lines[target]))
        self._blink = True

    def _changed(self) -> None:
        self._blink = True
        if self._layer is not None:
            self.touch(self._layer)

    def options_changed(self) -> None:
        obj = self.editing
        if obj is None:
            return
        obj.family = str(self.option("family", obj.family))
        obj.size = float(self.option("size", obj.size))
        obj.bold = bool(self.option("bold", obj.bold))
        obj.italic = bool(self.option("italic", obj.italic))
        obj.underline = bool(self.option("underline", obj.underline))
        obj.alignment = str(self.option("alignment", obj.alignment))
        obj.line_spacing = float(self.option("line_spacing", obj.line_spacing))
        obj.letter_spacing = float(self.option("letter_spacing", obj.letter_spacing))
        obj.antialias = bool(self.option("antialias", obj.antialias))
        obj.fill.enabled = bool(self.option("fill", True))
        obj.stroke.enabled = bool(self.option("stroke", False))
        obj.stroke.width = float(self.option("stroke_width", 2.0))
        self._changed()

    def paint_overlay(self, painter, canvas):
        obj = self.editing
        if obj is None:
            return
        rect = obj.bounds()
        view = QRectF(canvas.to_view(rect.topLeft()), canvas.to_view(rect.bottomRight()))
        pen = QPen(QColor(47, 127, 209, 200), 1.0)
        pen.setCosmetic(True)
        pen.setDashPattern([3, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(view)

        if self._blink:
            caret = obj.caret_rect(self._caret)
            top = canvas.to_view(caret.topLeft())
            bottom = canvas.to_view(QPointF(caret.left(), caret.bottom()))
            caret_pen = QPen(QColor(255, 255, 255, 240), 1.6)
            caret_pen.setCosmetic(True)
            painter.setPen(caret_pen)
            painter.drawLine(top, bottom)
            painter.setPen(QPen(QColor(0, 0, 0, 160), 0.8))
            painter.drawLine(top + QPointF(1, 0), bottom + QPointF(1, 0))


# ------------------------------------------------------------------ shapes

@register_tool
class ShapeTool(_VectorTool):
    name = "shape"
    label = "Shape"
    icon = "shape"
    shortcut = "G"
    group = "vector"
    hint = "Drag to draw a shape. Hold Shift to keep it regular."
    params = [
        Param("shape", "Shape", "choice", "Rectangle",
              choices=tuple(s for s in vec.SHAPE_KINDS if s not in ("Line", "Polyline"))),
        Param("sides", "Points", "int", 5, 3, 60,
              hint="Sides of a polygon, or points of a star."),
        Param("inner_ratio", "Star depth", "float", 0.45, 0.05, 0.95, 0.05, 2),
        Param("corner_radius", "Corner radius", "float", 12.0, 0.0, 400.0, 1.0, 1,
              suffix=" px"),
        Param("fill", "Fill", "bool", True),
        Param("stroke", "Stroke", "bool", True),
        Param("stroke_width", "Stroke width", "float", 2.0, 0.1, 100.0, 0.5, 1,
              suffix=" px"),
        Param("line_style", "Line style", "choice", "Solid", choices=vec.LINE_STYLES),
        Param("join", "Join", "choice", "Miter", choices=vec.JOIN_STYLES),
        Param("antialias", "Anti-alias", "bool", True),
    ]

    def __init__(self, app):
        super().__init__(app)
        self._start: QPointF | None = None
        self._current: QPointF | None = None
        self._from_centre = False

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        self._start = pos
        self._current = pos

    def mouse_move(self, canvas, pos, event):
        if self._start is None:
            return
        self._current = pos
        self._from_centre = bool(event.modifiers() & Qt.AltModifier)
        rect = self._rect(event.modifiers())
        self.status(f"{self.option('shape')}: {rect.width():.0f} × "
                    f"{rect.height():.0f} px")
        canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if self._start is None:
            return
        rect = self._rect(event.modifiers())
        self._start = None
        self._current = None
        canvas.viewport().update()
        if rect.width() < 2 or rect.height() < 2:
            return
        layer = self.target_layer()
        if layer is None:
            return
        shape = str(self.option("shape", "Rectangle"))
        obj = vec.ShapeObject(
            name=shape,
            shape=shape,
            x=rect.x(), y=rect.y(), width=rect.width(), height=rect.height(),
            sides=int(self.option("sides", 5)),
            inner_ratio=float(self.option("inner_ratio", 0.45)),
            corner_radius=float(self.option("corner_radius", 12.0)),
            antialias=bool(self.option("antialias", True)),
            fill=self.fill_style(),
            stroke=self.stroke_style(),
        )
        self.add_object(layer, obj, f"Add {shape}")
        self.app.select_tool("pick")
        pick = canvas.tool
        if isinstance(pick, PickTool):
            pick.select(layer, obj)

    def _rect(self, modifiers) -> QRectF:
        start, end = self._start, self._current or self._start
        x0, y0, x1, y1 = start.x(), start.y(), end.x(), end.y()
        if modifiers & Qt.ShiftModifier:
            side = max(abs(x1 - x0), abs(y1 - y0))
            x1 = x0 + side * (1 if x1 >= x0 else -1)
            y1 = y0 + side * (1 if y1 >= y0 else -1)
        if modifiers & Qt.AltModifier:
            return QRectF(x0 - abs(x1 - x0), y0 - abs(y1 - y0),
                          abs(x1 - x0) * 2, abs(y1 - y0) * 2)
        return QRectF(QPointF(min(x0, x1), min(y0, y1)),
                      QPointF(max(x0, x1), max(y0, y1)))

    def paint_overlay(self, painter, canvas):
        if self._start is None or self._current is None:
            return
        rect = self._rect(Qt.NoModifier)
        view = QRectF(canvas.to_view(rect.topLeft()), canvas.to_view(rect.bottomRight()))
        pen = QPen(QColor(255, 255, 255, 220), 1.0)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(view)


@register_tool
class LineTool(_VectorTool):
    name = "line"
    label = "Line"
    icon = "pen"
    shortcut = "G"
    group = "vector"
    hint = ("Drag for a straight line, or click to place corners of a polyline "
            "and double-click to finish.")
    params = [
        Param("mode", "Type", "choice", "Line", choices=("Line", "Polyline")),
        Param("stroke_width", "Width", "float", 2.0, 0.1, 100.0, 0.5, 1, suffix=" px"),
        Param("line_style", "Line style", "choice", "Solid", choices=vec.LINE_STYLES),
        Param("cap", "Cap", "choice", "Round", choices=vec.CAP_STYLES),
        Param("join", "Join", "choice", "Round", choices=vec.JOIN_STYLES),
        Param("close_shape", "Close the shape", "bool", False),
        Param("fill", "Fill", "bool", False),
        Param("antialias", "Anti-alias", "bool", True),
    ]

    def __init__(self, app):
        super().__init__(app)
        self._points: list[tuple[float, float]] = []
        self._hover: QPointF | None = None
        self._dragging = False

    def mouse_press(self, canvas, pos, event):
        if event.button() != Qt.LeftButton:
            return
        if self.option("mode", "Line") == "Line":
            self._points = [(pos.x(), pos.y())]
            self._dragging = True
        else:
            self._points.append((pos.x(), pos.y()))
            self.status("Click to add corners; double-click or press Enter to finish.")
        canvas.viewport().update()

    def mouse_move(self, canvas, pos, event):
        self._hover = pos
        if self._dragging and self._points:
            if event.modifiers() & Qt.ShiftModifier:
                pos = self._constrain(QPointF(*self._points[0]), pos)
            self._points = [self._points[0], (pos.x(), pos.y())]
        if self._points:
            canvas.viewport().update()

    def mouse_release(self, canvas, pos, event):
        if not self._dragging:
            return
        self._dragging = False
        self._finish(canvas)

    def double_click(self, canvas, pos, event):
        self._finish(canvas)

    def key_press(self, canvas, event) -> bool:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self._points:
            self._finish(canvas)
            return True
        if event.key() == Qt.Key_Escape and self._points:
            self._points = []
            canvas.viewport().update()
            return True
        return False

    @staticmethod
    def _constrain(start: QPointF, end: QPointF) -> QPointF:
        """Snap a line to the nearest 45 degrees."""
        dx, dy = end.x() - start.x(), end.y() - start.y()
        angle = math.radians(round(math.degrees(math.atan2(dy, dx)) / 45.0) * 45.0)
        length = math.hypot(dx, dy)
        return QPointF(start.x() + math.cos(angle) * length,
                       start.y() + math.sin(angle) * length)

    def _finish(self, canvas):
        points = list(self._points)
        self._points = []
        canvas.viewport().update()
        if len(points) < 2:
            return
        if self.option("close_shape", False) and points[0] != points[-1]:
            points.append(points[0])
        layer = self.target_layer()
        if layer is None:
            return
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        obj = vec.ShapeObject(
            name=str(self.option("mode", "Line")),
            shape="Polyline" if len(points) > 2 else "Line",
            points=tuple(points),
            x=min(xs), y=min(ys),
            width=max(max(xs) - min(xs), 1.0), height=max(max(ys) - min(ys), 1.0),
            antialias=bool(self.option("antialias", True)),
            fill=vec.FillStyle(enabled=bool(self.option("fill", False)),
                               color=vec.normalise_color(self.app.foreground_color())),
            stroke=vec.StrokeStyle(
                enabled=True,
                color=vec.normalise_color(self.app.background_color()),
                width=float(self.option("stroke_width", 2.0)),
                style=str(self.option("line_style", "Solid")),
                join=str(self.option("join", "Round")),
                cap=str(self.option("cap", "Round"))),
        )
        self.add_object(layer, obj, f"Add {obj.name}")

    def paint_overlay(self, painter, canvas):
        if not self._points:
            return
        pen = QPen(QColor(255, 255, 255, 220), 1.2)
        pen.setCosmetic(True)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        view = [canvas.to_view(QPointF(x, y)) for x, y in self._points]
        if self._hover is not None and not self._dragging:
            view.append(canvas.to_view(self._hover))
        painter.drawPolyline(view)
