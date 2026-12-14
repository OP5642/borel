"""Vector objects: text and shapes that stay editable.

A vector layer holds a list of these and rasterises them on demand, so the
text stays re-editable and the shapes stay crisp at any zoom until you choose
to convert the layer to pixels.

Outlines are built as painter paths rather than drawn directly, which is what
lets a single object carry both a fill and a stroke, and lets text be rotated
or stroked like any other shape.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field, replace

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter,
                           QPainterPath, QPen, QPolygonF, QTransform)

from . import pixels as px

#: Shapes offered by the shape tools.  Each is drawn from its own geometry
#: rather than a stored outline, so it stays editable after it is placed.
SHAPE_KINDS = ("Rectangle", "Rounded rectangle", "Ellipse", "Triangle",
               "Polygon", "Star", "Arrow", "Line", "Polyline")

LINE_STYLES = ("Solid", "Dash", "Dot", "Dash dot", "Dash dot dot")
JOIN_STYLES = ("Miter", "Round", "Bevel")
CAP_STYLES = ("Flat", "Round", "Square")
ALIGNMENTS = ("Left", "Centre", "Right")

_QT_LINE = {"Solid": Qt.SolidLine, "Dash": Qt.DashLine, "Dot": Qt.DotLine,
            "Dash dot": Qt.DashDotLine, "Dash dot dot": Qt.DashDotDotLine}
_QT_JOIN = {"Miter": Qt.MiterJoin, "Round": Qt.RoundJoin, "Bevel": Qt.BevelJoin}
_QT_CAP = {"Flat": Qt.FlatCap, "Round": Qt.RoundCap, "Square": Qt.SquareCap}


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _qcolor(color) -> QColor:
    values = [float(min(max(c, 0.0), 1.0)) for c in tuple(color)[:4]]
    while len(values) < 4:
        values.append(1.0)
    return QColor.fromRgbF(*values)


@dataclass
class StrokeStyle:
    enabled: bool = True
    color: tuple = (0.0, 0.0, 0.0, 1.0)
    width: float = 1.0
    style: str = "Solid"
    join: str = "Miter"
    cap: str = "Flat"

    def pen(self) -> QPen:
        pen = QPen(_qcolor(self.color), float(max(self.width, 0.0)))
        pen.setStyle(_QT_LINE.get(self.style, Qt.SolidLine))
        pen.setJoinStyle(_QT_JOIN.get(self.join, Qt.MiterJoin))
        pen.setCapStyle(_QT_CAP.get(self.cap, Qt.FlatCap))
        return pen


@dataclass
class FillStyle:
    enabled: bool = True
    color: tuple = (1.0, 1.0, 1.0, 1.0)

    def brush(self) -> QBrush:
        return QBrush(_qcolor(self.color))


@dataclass
class VectorObject:
    """Common state.  Subclasses supply the outline."""

    name: str = "Object"
    visible: bool = True
    rotation: float = 0.0          # degrees, clockwise, about the centre
    antialias: bool = True
    stroke: StrokeStyle = field(default_factory=StrokeStyle)
    fill: FillStyle = field(default_factory=FillStyle)
    id: str = field(default_factory=_new_id)
    kind: str = "object"

    # --- geometry, supplied by subclasses -------------------------------

    def local_path(self) -> QPainterPath:
        raise NotImplementedError

    def centre(self) -> QPointF:
        return self.local_path().boundingRect().center()

    def transform(self) -> QTransform:
        t = QTransform()
        if self.rotation:
            c = self.centre()
            t.translate(c.x(), c.y())
            t.rotate(float(self.rotation))
            t.translate(-c.x(), -c.y())
        return t

    def path(self) -> QPainterPath:
        """The outline in image coordinates, rotation included."""
        path = self.local_path()
        return self.transform().map(path) if self.rotation else path

    def bounds(self) -> QRectF:
        """Bounding box including the stroke, which straddles the outline."""
        rect = self.path().boundingRect()
        if self.stroke.enabled and self.stroke.width > 0:
            half = self.stroke.width / 2.0 + 1.0
            rect = rect.adjusted(-half, -half, half, half)
        return rect

    def contains(self, point: QPointF, tolerance: float = 3.0) -> bool:
        """Hit test: inside a filled shape, or near an unfilled outline."""
        path = self.path()
        if self.fill.enabled and path.contains(point):
            return True
        stroke_width = max(self.stroke.width, 1.0) if self.stroke.enabled else 1.0
        margin = stroke_width / 2.0 + tolerance
        probe = QRectF(point.x() - margin, point.y() - margin, margin * 2, margin * 2)
        return path.intersects(probe) and not path.contains(probe)

    def move_by(self, dx: float, dy: float) -> None:
        raise NotImplementedError

    def scale_to(self, rect: QRectF) -> None:
        """Fit the object into a new bounding rectangle."""
        raise NotImplementedError

    def copy(self) -> "VectorObject":
        return replace(self, id=_new_id(),
                       stroke=replace(self.stroke), fill=replace(self.fill))


@dataclass
class ShapeObject(VectorObject):
    shape: str = "Rectangle"
    x: float = 0.0
    y: float = 0.0
    width: float = 100.0
    height: float = 100.0
    #: Corner radius for a rounded rectangle, in pixels.
    corner_radius: float = 12.0
    #: Number of points for a polygon or star.
    sides: int = 5
    #: How far the inner points of a star reach, as a fraction of the outer.
    inner_ratio: float = 0.45
    #: Explicit points for Line and Polyline, in image coordinates.
    points: tuple = ()
    kind: str = "shape"

    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.width, self.height).normalized()

    def local_path(self) -> QPainterPath:
        path = QPainterPath()
        rect = self.rect()
        shape = self.shape

        if shape == "Rectangle":
            path.addRect(rect)
        elif shape == "Rounded rectangle":
            radius = max(0.0, min(self.corner_radius,
                                  min(rect.width(), rect.height()) / 2.0))
            path.addRoundedRect(rect, radius, radius)
        elif shape == "Ellipse":
            path.addEllipse(rect)
        elif shape == "Triangle":
            path.addPolygon(QPolygonF([
                QPointF(rect.center().x(), rect.top()),
                QPointF(rect.right(), rect.bottom()),
                QPointF(rect.left(), rect.bottom())]))
            path.closeSubpath()
        elif shape in ("Polygon", "Star"):
            path.addPolygon(QPolygonF(self._star_points(rect)))
            path.closeSubpath()
        elif shape == "Arrow":
            path.addPolygon(QPolygonF(self._arrow_points(rect)))
            path.closeSubpath()
        elif shape in ("Line", "Polyline"):
            pts = [QPointF(float(a), float(b)) for a, b in self.points]
            if len(pts) >= 2:
                path.moveTo(pts[0])
                for pt in pts[1:]:
                    path.lineTo(pt)
        else:
            path.addRect(rect)
        return path

    def _star_points(self, rect: QRectF) -> list[QPointF]:
        n = max(3, int(self.sides))
        cx, cy = rect.center().x(), rect.center().y()
        rx, ry = rect.width() / 2.0, rect.height() / 2.0
        star = self.shape == "Star"
        count = n * 2 if star else n
        points = []
        for i in range(count):
            # Start at the top and go clockwise, which is how these read.
            angle = -math.pi / 2.0 + (2.0 * math.pi * i) / count
            scale = 1.0 if (not star or i % 2 == 0) else float(self.inner_ratio)
            points.append(QPointF(cx + math.cos(angle) * rx * scale,
                                  cy + math.sin(angle) * ry * scale))
        return points

    def _arrow_points(self, rect: QRectF) -> list[QPointF]:
        """A plain block arrow pointing right; rotate it to aim it elsewhere."""
        left, top = rect.left(), rect.top()
        w, h = rect.width(), rect.height()
        shaft = h * 0.34              # half-height of the shaft
        head = w * 0.42               # length of the head
        mid = top + h / 2.0
        return [QPointF(left, mid - shaft),
                QPointF(left + w - head, mid - shaft),
                QPointF(left + w - head, top),
                QPointF(left + w, mid),
                QPointF(left + w - head, top + h),
                QPointF(left + w - head, mid + shaft),
                QPointF(left, mid + shaft)]

    def move_by(self, dx: float, dy: float) -> None:
        self.x += dx
        self.y += dy
        if self.points:
            self.points = tuple((a + dx, b + dy) for a, b in self.points)

    def scale_to(self, rect: QRectF) -> None:
        rect = rect.normalized()
        if self.points:
            old = self.local_path().boundingRect()
            if old.width() > 1e-6 and old.height() > 1e-6:
                sx = rect.width() / old.width()
                sy = rect.height() / old.height()
                self.points = tuple(
                    (rect.left() + (a - old.left()) * sx,
                     rect.top() + (b - old.top()) * sy) for a, b in self.points)
        self.x, self.y = rect.x(), rect.y()
        self.width, self.height = max(rect.width(), 1.0), max(rect.height(), 1.0)


@dataclass
class TextObject(VectorObject):
    text: str = ""
    x: float = 0.0
    y: float = 0.0                 # baseline of the first line
    family: str = "Sans Serif"
    size: float = 48.0             # in pixels, so it matches the image
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strikeout: bool = False
    alignment: str = "Left"
    #: Multiplier on the font's natural line height.
    line_spacing: float = 1.0
    #: Extra space between characters, as a percentage of the font size.
    letter_spacing: float = 0.0
    kind: str = "text"

    def font(self) -> QFont:
        font = QFont(self.family)
        font.setPixelSize(max(1, int(round(self.size))))
        font.setBold(self.bold)
        font.setItalic(self.italic)
        font.setUnderline(self.underline)
        font.setStrikeOut(self.strikeout)
        if self.letter_spacing:
            font.setLetterSpacing(QFont.PercentageSpacing,
                                  100.0 + float(self.letter_spacing))
        return font

    def lines(self) -> list[str]:
        return self.text.split("\n") if self.text else [""]

    def line_height(self) -> float:
        metrics = QFontMetricsF(self.font())
        return metrics.height() * max(float(self.line_spacing), 0.1)

    def line_widths(self) -> list[float]:
        metrics = QFontMetricsF(self.font())
        return [metrics.horizontalAdvance(line) for line in self.lines()]

    def line_origins(self) -> list[QPointF]:
        """Baseline start of each line, honouring the alignment."""
        widths = self.line_widths()
        widest = max(widths) if widths else 0.0
        height = self.line_height()
        origins = []
        for index, width in enumerate(widths):
            if self.alignment == "Centre":
                offset = (widest - width) / 2.0
            elif self.alignment == "Right":
                offset = widest - width
            else:
                offset = 0.0
            origins.append(QPointF(self.x + offset, self.y + index * height))
        return origins

    def local_path(self) -> QPainterPath:
        path = QPainterPath()
        font = self.font()
        for line, origin in zip(self.lines(), self.line_origins()):
            if line:
                path.addText(origin, font, line)
        if path.isEmpty():
            # An empty text object still needs somewhere to put the caret.
            metrics = QFontMetricsF(font)
            path.addRect(QRectF(self.x, self.y - metrics.ascent(),
                                1.0, metrics.height()))
        return path

    def caret_rect(self, index: int) -> QRectF:
        """Where the insertion caret sits for a character offset."""
        font = self.font()
        metrics = QFontMetricsF(font)
        lines = self.lines()
        remaining = max(0, min(index, len(self.text)))
        row = 0
        for row, line in enumerate(lines):
            if remaining <= len(line):
                break
            remaining -= len(line) + 1
        else:
            row = len(lines) - 1
        origins = self.line_origins()
        origin = origins[row] if row < len(origins) else QPointF(self.x, self.y)
        advance = metrics.horizontalAdvance(lines[row][:remaining]) if lines else 0.0
        return QRectF(origin.x() + advance, origin.y() - metrics.ascent(),
                      1.6, metrics.height())

    def index_at(self, point: QPointF) -> int:
        """The character offset nearest a clicked point."""
        font = self.font()
        metrics = QFontMetricsF(font)
        lines = self.lines()
        height = self.line_height()
        row = int((point.y() - (self.y - metrics.ascent())) // max(height, 1e-6))
        row = max(0, min(row, len(lines) - 1))
        origins = self.line_origins()
        origin = origins[row] if row < len(origins) else QPointF(self.x, self.y)
        line = lines[row]
        best, best_distance = 0, float("inf")
        for i in range(len(line) + 1):
            advance = metrics.horizontalAdvance(line[:i])
            distance = abs(origin.x() + advance - point.x())
            if distance < best_distance:
                best, best_distance = i, distance
        return sum(len(l) + 1 for l in lines[:row]) + best

    def move_by(self, dx: float, dy: float) -> None:
        self.x += dx
        self.y += dy

    def scale_to(self, rect: QRectF) -> None:
        """Resizing text changes its point size rather than stretching it."""
        old = self.local_path().boundingRect()
        if old.height() > 1e-6:
            self.size = max(1.0, self.size * (rect.height() / old.height()))
        new = self.local_path().boundingRect()
        self.move_by(rect.left() - new.left(), rect.top() - new.top())


# --- rendering ------------------------------------------------------------

def render_objects(objects, width: int, height: int) -> np.ndarray:
    """Rasterise objects to float32 RGBA, straight alpha.

    Painting happens in a premultiplied buffer because that is the only format
    Qt composites correctly; the result is unpremultiplied on the way out.
    """
    image = QImage(int(width), int(height), QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    try:
        for obj in objects:
            if not obj.visible:
                continue
            painter.setRenderHint(QPainter.Antialiasing, bool(obj.antialias))
            painter.setRenderHint(QPainter.TextAntialiasing, bool(obj.antialias))
            path = obj.path()
            painter.setBrush(obj.fill.brush() if obj.fill.enabled else Qt.NoBrush)
            if obj.stroke.enabled and obj.stroke.width > 0:
                painter.setPen(obj.stroke.pen())
            else:
                painter.setPen(Qt.NoPen)
            painter.drawPath(path)
    finally:
        painter.end()

    rgba = image.convertToFormat(QImage.Format_RGBA8888)
    buffer = np.frombuffer(rgba.constBits(), dtype=np.uint8,
                           count=rgba.sizeInBytes())
    buffer = buffer.reshape(rgba.height(), rgba.bytesPerLine() // 4, 4)
    return px.from_u8(np.ascontiguousarray(buffer[:, : int(width)]))


def objects_bounds(objects) -> QRectF:
    rect = QRectF()
    for obj in objects:
        rect = obj.bounds() if rect.isNull() else rect.united(obj.bounds())
    return rect


# --- serialisation --------------------------------------------------------

def object_to_dict(obj: VectorObject) -> dict:
    """A JSON-ready description, for the layered save format."""
    from dataclasses import asdict

    data = asdict(obj)
    data["kind"] = obj.kind
    if isinstance(obj, ShapeObject):
        data["points"] = [list(p) for p in obj.points]
    return data


def object_from_dict(data: dict) -> VectorObject | None:
    kind = data.get("kind", "shape")
    common = dict(
        name=data.get("name", "Object"),
        visible=bool(data.get("visible", True)),
        rotation=float(data.get("rotation", 0.0)),
        antialias=bool(data.get("antialias", True)),
        stroke=StrokeStyle(**{**StrokeStyle().__dict__, **(data.get("stroke") or {})}),
        fill=FillStyle(**{**FillStyle().__dict__, **(data.get("fill") or {})}),
        id=data.get("id") or _new_id(),
    )
    fields = {k: v for k, v in data.items()
              if k not in ("kind", "name", "visible", "rotation", "antialias",
                           "stroke", "fill", "id")}
    try:
        if kind == "text":
            return TextObject(**common, **fields)
        if kind == "shape":
            fields["points"] = tuple(tuple(p) for p in fields.get("points", ()))
            return ShapeObject(**common, **fields)
    except TypeError:
        # A file written by a newer version may carry fields we do not know;
        # keep whatever we understand rather than dropping the object.
        known = TextObject if kind == "text" else ShapeObject
        allowed = set(known.__dataclass_fields__)
        trimmed = {k: v for k, v in fields.items() if k in allowed}
        if kind == "shape":
            trimmed["points"] = tuple(tuple(p) for p in trimmed.get("points", ()))
        return known(**common, **trimmed)
    return None


#: Colours are stored as plain tuples, so they survive a JSON round trip.
def normalise_color(color) -> tuple:
    values = [float(c) for c in tuple(color)[:4]]
    while len(values) < 4:
        values.append(1.0)
    return tuple(values)


def snapshot_object(obj: VectorObject) -> dict:
    """Capture an object's state for undo, copying the nested styles too."""
    state = dict(obj.__dict__)
    state.pop("_cache", None)
    state["stroke"] = replace(obj.stroke)
    state["fill"] = replace(obj.fill)
    return state


def restore_object(obj: VectorObject, state: dict) -> None:
    """Put a snapshot back onto the same object, so references stay valid."""
    obj.__dict__.update(state)
    obj.stroke = replace(state["stroke"])
    obj.fill = replace(state["fill"])
