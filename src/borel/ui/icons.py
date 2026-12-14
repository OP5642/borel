"""Borel's icon set, drawn in code.

Every glyph is an original line drawing built from Qt painter primitives, so
the application carries no image assets, scales to any display density and
recolours itself with the theme.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QIcon, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF)

from . import theme as theme_mod

_GLYPHS: dict[str, callable] = {}


def glyph(name: str):
    def wrap(fn):
        _GLYPHS[name] = fn
        return fn
    return wrap


# ---------------------------------------------------------------- helpers

def _pen(p: QPainter, color: QColor, width: float = 1.4,
         cap=Qt.RoundCap, join=Qt.RoundJoin) -> QPen:
    pen = QPen(color, width)
    pen.setCapStyle(cap)
    pen.setJoinStyle(join)
    pen.setCosmetic(False)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    return pen


def _dashed(p: QPainter, color: QColor, width: float = 1.2) -> None:
    pen = QPen(color, width)
    pen.setDashPattern([2.4, 2.0])
    pen.setCapStyle(Qt.FlatCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _fill(p: QPainter, color: QColor) -> None:
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(color))


def _poly(points) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in points])


# ------------------------------------------------------------- file & edit

@glyph("new")
def _new(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(5, 2.5), (11, 2.5), (15, 6.5), (15, 21.5), (5, 21.5), (5, 2.5)]))
    p.drawPolyline(_poly([(11, 2.5), (11, 6.5), (15, 6.5)]))


@glyph("open")
def _open(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(2.5, 19), (2.5, 5.5), (9, 5.5), (11, 8), (17, 8)]))
    p.drawPolyline(_poly([(2.5, 19), (6, 11), (21, 11), (17.5, 19), (2.5, 19)]))


@glyph("save")
def _save(p, c):
    _pen(p, c)
    p.drawRoundedRect(QRectF(3.5, 3.5, 17, 17), 1.5, 1.5)
    p.drawRect(QRectF(7, 3.5, 10, 6))
    p.drawRect(QRectF(7, 13, 10, 7.5))


@glyph("print")
def _print(p, c):
    _pen(p, c)
    p.drawRect(QRectF(6.5, 2.5, 11, 5))
    p.drawRoundedRect(QRectF(3.5, 7.5, 17, 9), 1.5, 1.5)
    p.drawRect(QRectF(6.5, 14, 11, 7))


@glyph("undo")
def _undo(p, c):
    _pen(p, c, 1.6)
    path = QPainterPath(QPointF(4, 11))
    path.arcTo(QRectF(4, 6, 16, 12), 170, -200)
    p.drawPath(path)
    _fill(p, c)
    p.drawPolygon(_poly([(4, 6), (4, 13), (9.5, 10)]))


@glyph("redo")
def _redo(p, c):
    p.save()
    p.translate(24, 0)
    p.scale(-1, 1)
    _undo(p, c)
    p.restore()


@glyph("copy")
def _copy(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 3.5, 12, 14))
    p.drawRect(QRectF(8.5, 7.5, 12, 14))


@glyph("paste")
def _paste(p, c):
    _pen(p, c)
    p.drawRoundedRect(QRectF(4.5, 4.5, 15, 17), 1.5, 1.5)
    p.drawRect(QRectF(8.5, 2.5, 7, 4))


@glyph("delete")
def _delete(p, c):
    _pen(p, c)
    p.drawLine(QPointF(4, 6.5), QPointF(20, 6.5))
    p.drawPolyline(_poly([(6.5, 6.5), (7.5, 21), (16.5, 21), (17.5, 6.5)]))
    p.drawPolyline(_poly([(9.5, 6.5), (9.5, 3.5), (14.5, 3.5), (14.5, 6.5)]))
    p.drawLine(QPointF(10.5, 10), QPointF(10.5, 17.5))
    p.drawLine(QPointF(13.5, 10), QPointF(13.5, 17.5))


# ------------------------------------------------------------------ tools

@glyph("pan")
def _pan(p, c):
    _pen(p, c)
    path = QPainterPath(QPointF(8, 14))
    path.lineTo(8, 6.5)
    path.quadTo(8, 4.5, 10, 4.5)
    path.quadTo(12, 4.5, 12, 6.5)
    path.lineTo(12, 11)
    path.lineTo(16.5, 12)
    path.quadTo(19, 12.5, 19, 15)
    path.lineTo(19, 17)
    path.quadTo(19, 21.5, 14.5, 21.5)
    path.lineTo(11, 21.5)
    path.quadTo(8, 21.5, 6.5, 18.5)
    path.lineTo(4.5, 14.5)
    path.quadTo(4, 13, 5.5, 12.4)
    path.quadTo(7, 11.8, 8, 14)
    p.drawPath(path)


@glyph("zoom")
def _zoom(p, c):
    _pen(p, c, 1.6)
    p.drawEllipse(QPointF(10, 10), 6.2, 6.2)
    p.drawLine(QPointF(14.6, 14.6), QPointF(20.5, 20.5))


@glyph("zoom_in")
def _zoom_in(p, c):
    _zoom(p, c)
    _pen(p, c, 1.4)
    p.drawLine(QPointF(7, 10), QPointF(13, 10))
    p.drawLine(QPointF(10, 7), QPointF(10, 13))


@glyph("zoom_out")
def _zoom_out(p, c):
    _zoom(p, c)
    _pen(p, c, 1.4)
    p.drawLine(QPointF(7, 10), QPointF(13, 10))


@glyph("zoom_fit")
def _zoom_fit(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 5.5, 17, 13))
    for dx, dy, ex, ey in ((7, 9, 11, 9), (7, 9, 7, 13), (17, 15, 13, 15), (17, 15, 17, 11)):
        p.drawLine(QPointF(dx, dy), QPointF(ex, ey))


@glyph("move")
def _move(p, c):
    _pen(p, c)
    p.drawLine(QPointF(12, 3), QPointF(12, 21))
    p.drawLine(QPointF(3, 12), QPointF(21, 12))
    _fill(p, c)
    for pts in (((12, 2), (9.5, 6), (14.5, 6)), ((12, 22), (9.5, 18), (14.5, 18)),
                ((2, 12), (6, 9.5), (6, 14.5)), ((22, 12), (18, 9.5), (18, 14.5))):
        p.drawPolygon(_poly(pts))


@glyph("select_rect")
def _select_rect(p, c):
    _dashed(p, c, 1.4)
    p.drawRect(QRectF(3.5, 5.5, 17, 13))


@glyph("select_ellipse")
def _select_ellipse(p, c):
    _dashed(p, c, 1.4)
    p.drawEllipse(QRectF(3.5, 5.5, 17, 13))


@glyph("select_freehand")
def _select_freehand(p, c):
    _dashed(p, c, 1.4)
    path = QPainterPath(QPointF(5, 16))
    path.cubicTo(3, 8, 10, 3, 14, 6)
    path.cubicTo(20, 10, 18, 19, 11, 19)
    path.cubicTo(8, 19, 6, 18, 5, 16)
    p.drawPath(path)


@glyph("magic_wand")
def _magic_wand(p, c):
    _pen(p, c, 1.6)
    p.drawLine(QPointF(4, 20), QPointF(14, 10))
    _pen(p, c, 1.2)
    p.drawLine(QPointF(16.5, 7.5), QPointF(19.5, 4.5))
    for cx, cy, r in ((17, 11, 1.8), (13, 5, 2.2), (20, 15, 1.4)):
        p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))


@glyph("crop")
def _crop(p, c):
    _pen(p, c, 1.5)
    p.drawPolyline(_poly([(6.5, 2), (6.5, 17.5), (22, 17.5)]))
    p.drawPolyline(_poly([(2, 6.5), (17.5, 6.5), (17.5, 22)]))


@glyph("straighten")
def _straighten(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 7.5, 17, 9))
    _pen(p, c, 1.6)
    p.drawLine(QPointF(2.5, 18), QPointF(21.5, 6))


@glyph("perspective")
def _perspective(p, c):
    _pen(p, c)
    p.drawPolygon(_poly([(5, 4.5), (19, 7.5), (19, 16.5), (5, 19.5)]))
    _dashed(p, c, 1.0)
    p.drawLine(QPointF(12, 5.8), QPointF(12, 18.2))


@glyph("dropper")
def _dropper(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(3.5, 20.5), (4, 17), (14, 7), (17, 10), (7, 20), (3.5, 20.5)]))
    _pen(p, c, 1.6)
    p.drawLine(QPointF(15, 6), QPointF(18, 9))
    p.drawLine(QPointF(17.5, 3.5), QPointF(20.5, 6.5))


@glyph("brush")
def _brush(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(7, 21), (4, 18), (12.5, 9.5), (15.5, 12.5), (7, 21)]))
    p.drawPolyline(_poly([(13.5, 8.5), (18.5, 3.5), (21.5, 6.5), (16.5, 11.5)]))


@glyph("airbrush")
def _airbrush(p, c):
    _pen(p, c)
    p.drawRect(QRectF(9.5, 9.5, 6, 12))
    p.drawPolyline(_poly([(10.5, 9.5), (10.5, 5.5), (14.5, 5.5), (14.5, 9.5)]))
    _fill(p, c)
    for x, y in ((18, 5), (20, 8), (17.5, 10.5), (20.5, 12)):
        p.drawEllipse(QPointF(x, y), 0.9, 0.9)


@glyph("eraser")
def _eraser(p, c):
    _pen(p, c)
    p.save()
    p.translate(12, 12)
    p.rotate(-35)
    p.drawRoundedRect(QRectF(-8, -5, 16, 10), 1.2, 1.2)
    p.drawLine(QPointF(0, -5), QPointF(0, 5))
    p.restore()


@glyph("clone")
def _clone(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 9.5, 8, 11))
    p.drawRect(QRectF(12.5, 4.5, 8, 11))
    _dashed(p, c, 1.0)
    p.drawLine(QPointF(11.5, 11), QPointF(14.5, 9))


@glyph("scratch_remover")
def _scratch(p, c):
    _pen(p, c)
    p.drawPolygon(_poly([(4, 15), (9, 7), (20, 12), (15, 20)]))
    _dashed(p, c, 1.0)
    p.drawLine(QPointF(6.5, 11), QPointF(17.5, 16))


@glyph("red_eye")
def _red_eye(p, c):
    _pen(p, c)
    path = QPainterPath(QPointF(3, 12))
    path.quadTo(12, 3.5, 21, 12)
    path.quadTo(12, 20.5, 3, 12)
    p.drawPath(path)
    _fill(p, c)
    p.drawEllipse(QPointF(12, 12), 2.6, 2.6)


@glyph("makeover")
def _makeover(p, c):
    _pen(p, c)
    p.drawEllipse(QPointF(12, 12), 8.2, 8.2)
    p.drawArc(QRectF(7.5, 9, 9, 8), 200 * 16, 140 * 16)
    _fill(p, c)
    p.drawEllipse(QPointF(9.3, 9.6), 1.0, 1.0)
    p.drawEllipse(QPointF(14.7, 9.6), 1.0, 1.0)


@glyph("lighten_darken")
def _lighten(p, c):
    _pen(p, c)
    p.drawEllipse(QPointF(12, 12), 5.2, 5.2)
    for i in range(8):
        a = math.radians(i * 45)
        p.drawLine(QPointF(12 + 7.2 * math.cos(a), 12 + 7.2 * math.sin(a)),
                   QPointF(12 + 9.4 * math.cos(a), 12 + 9.4 * math.sin(a)))


@glyph("smooth")
def _smooth(p, c):
    _pen(p, c, 1.3)
    for i, y in enumerate((8, 12, 16)):
        path = QPainterPath(QPointF(3.5, y))
        path.cubicTo(8, y - 3.2 + i, 16, y + 3.2 - i, 20.5, y)
        p.drawPath(path)


@glyph("flood_fill")
def _flood(p, c):
    _pen(p, c)
    p.save()
    p.translate(11, 12)
    p.rotate(-35)
    p.drawRoundedRect(QRectF(-7, -6, 14, 12), 1.2, 1.2)
    p.drawLine(QPointF(-7, -2.5), QPointF(7, -2.5))
    p.restore()
    _fill(p, c)
    p.drawEllipse(QPointF(19, 17.5), 2.0, 2.6)


@glyph("gradient")
def _gradient(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 5.5, 17, 13))
    _fill(p, c)
    for i in range(6):
        p.setOpacity(1.0 - i * 0.16)
        p.drawRect(QRectF(4.5 + i * 2.6, 6.5, 2.6, 11))
    p.setOpacity(1.0)


@glyph("text")
def _text(p, c):
    _pen(p, c, 1.6)
    p.drawLine(QPointF(4.5, 5), QPointF(19.5, 5))
    p.drawLine(QPointF(12, 5), QPointF(12, 20))
    p.drawLine(QPointF(8.5, 20), QPointF(15.5, 20))


@glyph("shape")
def _shape(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 11.5, 9, 9))
    p.drawEllipse(QPointF(16, 8), 5.2, 5.2)


@glyph("pen")
def _pen_tool(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(12, 3), (19, 13), (12, 21), (5, 13), (12, 3)]))
    p.drawLine(QPointF(12, 12), QPointF(12, 21))
    _fill(p, c)
    p.drawEllipse(QPointF(12, 12), 1.6, 1.6)


@glyph("warp")
def _warp(p, c):
    _pen(p, c, 1.2)
    for i in range(4):
        t = i / 3.0
        p.drawLine(QPointF(4 + t * 16, 4), QPointF(4 + t * 16 * 0.6 + 4, 20))
        p.drawLine(QPointF(4, 4 + t * 16), QPointF(20, 4 + t * 16 * 0.75 + 2))


@glyph("mesh")
def _mesh(p, c):
    _pen(p, c, 1.1)
    for i in range(4):
        v = 4 + i * 5.33
        p.drawLine(QPointF(v, 4), QPointF(v, 20))
        p.drawLine(QPointF(4, v), QPointF(20, v))
    _fill(p, c)
    for x in (4, 9.33, 14.67, 20):
        for y in (4, 9.33, 14.67, 20):
            p.drawEllipse(QPointF(x, y), 1.1, 1.1)


# -------------------------------------------------------------- palettes

@glyph("layers")
def _layers(p, c):
    _pen(p, c)
    p.drawPolygon(_poly([(12, 3), (21, 8), (12, 13), (3, 8)]))
    p.drawPolyline(_poly([(3, 12), (12, 17), (21, 12)]))
    p.drawPolyline(_poly([(3, 16), (12, 21), (21, 16)]))


@glyph("histogram")
def _histogram(p, c):
    _fill(p, c)
    for x, h in ((4, 5), (7, 9), (10, 15), (13, 11), (16, 7), (19, 4)):
        p.drawRect(QRectF(x, 20 - h, 2.2, h))


@glyph("materials")
def _materials(p, c):
    _pen(p, c)
    p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
    _fill(p, c)
    for i in range(6):
        a0 = i * 60
        p.setOpacity(0.35 + 0.65 * (i % 2))
        path = QPainterPath(QPointF(12, 12))
        path.arcTo(QRectF(3.5, 3.5, 17, 17), a0, 60)
        path.closeSubpath()
        p.drawPath(path)
    p.setOpacity(1.0)


@glyph("navigator")
def _navigator(p, c):
    _pen(p, c)
    p.drawRect(QRectF(2.5, 4.5, 19, 15))
    _dashed(p, c, 1.2)
    p.drawRect(QRectF(6, 7.5, 9, 7))


@glyph("learning")
def _learning(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(3, 6), (11.5, 8), (11.5, 20), (3, 18), (3, 6)]))
    p.drawPolyline(_poly([(21, 6), (12.5, 8), (12.5, 20), (21, 18), (21, 6)]))


@glyph("history")
def _history(p, c):
    _pen(p, c)
    p.drawEllipse(QPointF(12, 12), 8.2, 8.2)
    p.drawPolyline(_poly([(12, 7), (12, 12), (16, 14)]))


@glyph("overview")
def _overview(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 5.5, 17, 13))
    p.drawPolyline(_poly([(3.5, 15), (9, 10), (13, 14), (16, 11.5), (20.5, 16)]))
    _fill(p, c)
    p.drawEllipse(QPointF(8, 9), 1.4, 1.4)


# ---------------------------------------------------------------- widgets

@glyph("eye")
def _eye(p, c):
    _pen(p, c, 1.3)
    path = QPainterPath(QPointF(2.5, 12))
    path.quadTo(12, 4, 21.5, 12)
    path.quadTo(12, 20, 2.5, 12)
    p.drawPath(path)
    p.drawEllipse(QPointF(12, 12), 2.8, 2.8)


@glyph("eye_closed")
def _eye_closed(p, c):
    _pen(p, c, 1.3)
    path = QPainterPath(QPointF(2.5, 10))
    path.quadTo(12, 18, 21.5, 10)
    p.drawPath(path)
    p.drawLine(QPointF(12, 15.5), QPointF(12, 18.5))
    p.drawLine(QPointF(6, 14), QPointF(4.5, 16.5))
    p.drawLine(QPointF(18, 14), QPointF(19.5, 16.5))


@glyph("mask")
def _mask(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 5.5, 17, 13))
    _fill(p, c)
    p.drawEllipse(QPointF(12, 12), 4.2, 4.2)


@glyph("link")
def _link(p, c):
    _pen(p, c, 1.4)
    p.drawLine(QPointF(9.5, 14.5), QPointF(14.5, 9.5))
    path = QPainterPath(QPointF(13, 16))
    path.arcTo(QRectF(10, 10, 11, 11), 225, 180)
    p.drawPath(path)
    path2 = QPainterPath(QPointF(11, 8))
    path2.arcTo(QRectF(3, 3, 11, 11), 45, 180)
    p.drawPath(path2)


@glyph("folder")
def _folder(p, c):
    _pen(p, c)
    p.drawPolyline(_poly([(3.5, 19.5), (3.5, 5.5), (9.5, 5.5), (11.5, 8), (20.5, 8),
                          (20.5, 19.5), (3.5, 19.5)]))


@glyph("plus")
def _plus(p, c):
    _pen(p, c, 1.8)
    p.drawLine(QPointF(12, 5), QPointF(12, 19))
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


@glyph("minus")
def _minus(p, c):
    _pen(p, c, 1.8)
    p.drawLine(QPointF(5, 12), QPointF(19, 12))


@glyph("chevron_down")
def _chev_down(p, c):
    _pen(p, c, 1.6)
    p.drawPolyline(_poly([(6, 9.5), (12, 15.5), (18, 9.5)]))


@glyph("chevron_right")
def _chev_right(p, c):
    _pen(p, c, 1.6)
    p.drawPolyline(_poly([(9.5, 6), (15.5, 12), (9.5, 18)]))


@glyph("rotate_left")
def _rot_left(p, c):
    _pen(p, c, 1.5)
    p.drawArc(QRectF(4, 5, 16, 16), 60 * 16, 250 * 16)
    _fill(p, c)
    p.drawPolygon(_poly([(5.5, 3.5), (12.5, 6), (6.5, 10)]))


@glyph("rotate_right")
def _rot_right(p, c):
    p.save()
    p.translate(24, 0)
    p.scale(-1, 1)
    _rot_left(p, c)
    p.restore()


@glyph("flip_h")
def _flip_h(p, c):
    _pen(p, c)
    p.drawLine(QPointF(12, 3), QPointF(12, 21))
    p.drawPolygon(_poly([(3, 12), (9.5, 7), (9.5, 17)]))
    _dashed(p, c, 1.2)
    p.drawPolygon(_poly([(21, 12), (14.5, 7), (14.5, 17)]))


@glyph("flip_v")
def _flip_v(p, c):
    p.save()
    p.translate(12, 12)
    p.rotate(90)
    p.translate(-12, -12)
    _flip_h(p, c)
    p.restore()


@glyph("settings")
def _settings(p, c):
    _pen(p, c)
    p.drawEllipse(QPointF(12, 12), 3.4, 3.4)
    for i in range(8):
        a = math.radians(i * 45)
        p.drawLine(QPointF(12 + 5.6 * math.cos(a), 12 + 5.6 * math.sin(a)),
                   QPointF(12 + 8.6 * math.cos(a), 12 + 8.6 * math.sin(a)))


@glyph("script")
def _script(p, c):
    _pen(p, c)
    p.drawRect(QRectF(4.5, 3.5, 15, 17))
    for y in (8, 11.5, 15):
        p.drawLine(QPointF(7.5, y), QPointF(16.5, y))
    _fill(p, c)
    p.drawPolygon(_poly([(9, 17), (9, 21), (12.5, 19)]))


@glyph("batch")
def _batch(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 7.5, 11, 9))
    p.drawRect(QRectF(6.5, 4.5, 11, 9))
    _fill(p, c)
    p.drawPolygon(_poly([(16, 17), (22, 20), (16, 23)]))


@glyph("image")
def _image(p, c):
    _pen(p, c)
    p.drawRect(QRectF(3.5, 5.5, 17, 13))
    p.drawPolyline(_poly([(3.5, 16), (9, 10.5), (14, 15), (16.5, 12.5), (20.5, 16.5)]))
    _fill(p, c)
    p.drawEllipse(QPointF(8.2, 9.4), 1.5, 1.5)


@glyph("borel")
def _borel(p, c):
    """The application mark: an aperture-like hexagon of overlapping blades."""
    _pen(p, c, 1.5)
    pts = [(12 + 9 * math.cos(math.radians(a)), 12 + 9 * math.sin(math.radians(a)))
           for a in range(0, 360, 60)]
    p.drawPolygon(_poly(pts))
    _pen(p, c, 1.1)
    for i in range(6):
        a = math.radians(i * 60 + 30)
        p.drawLine(QPointF(12, 12),
                   QPointF(12 + 7.5 * math.cos(a), 12 + 7.5 * math.sin(a)))


# ------------------------------------------------------------------- API

def names() -> list[str]:
    return sorted(_GLYPHS)


@lru_cache(maxsize=1024)
def pixmap(name: str, size: int = 20, color: str = "", ratio: float = 1.0) -> QPixmap:
    col = QColor(color or theme_mod.current.text)
    pm = QPixmap(int(size * ratio), int(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    fn = _GLYPHS.get(name)
    if fn is None:
        return pm
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)
    try:
        fn(p, col)
    finally:
        p.end()
    return pm


@lru_cache(maxsize=1024)
def icon(name: str, size: int = 20, color: str = "") -> QIcon:
    """A QIcon with normal and dimmed-disabled renderings."""
    ic = QIcon()
    base = color or theme_mod.current.text
    for ratio in (1.0, 2.0):
        ic.addPixmap(pixmap(name, size, base, ratio), QIcon.Normal, QIcon.Off)
        ic.addPixmap(pixmap(name, size, theme_mod.current.text_dim, ratio),
                     QIcon.Disabled, QIcon.Off)
    return ic


def clear_cache() -> None:
    pixmap.cache_clear()
    icon.cache_clear()
