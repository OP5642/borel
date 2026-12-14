"""Tests for text and vector shapes: geometry, rendering, editing and undo."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QKeyEvent

from borel.core import pixels as px
from borel.core import vector as vec
from borel.core.document import Document
from borel.core.layer import VectorLayer


@pytest.fixture
def star():
    return vec.ShapeObject(shape="Star", x=10, y=20, width=80, height=60, sides=5)


@pytest.fixture
def text():
    return vec.TextObject(text="Borel\nvector", x=20, y=80, size=32)


# --- shape geometry -------------------------------------------------------

@pytest.mark.parametrize("shape", vec.SHAPE_KINDS)
def test_every_shape_produces_an_outline(qt_app, shape):
    obj = vec.ShapeObject(shape=shape, x=5, y=5, width=50, height=40,
                          points=((5, 5), (30, 40), (55, 15)))
    path = obj.path()
    assert not path.isEmpty()
    assert not obj.bounds().isEmpty()


def test_rectangle_bounds_match_its_rectangle(qt_app):
    obj = vec.ShapeObject(shape="Rectangle", x=10, y=20, width=80, height=60,
                          stroke=vec.StrokeStyle(enabled=False))
    bounds = obj.bounds()
    assert bounds.left() == pytest.approx(10, abs=0.01)
    assert bounds.top() == pytest.approx(20, abs=0.01)
    assert bounds.width() == pytest.approx(80, abs=0.01)
    assert bounds.height() == pytest.approx(60, abs=0.01)


def test_a_star_is_inscribed_in_its_rectangle(qt_app, star):
    """A star touches its box at the points, not along every edge, so it only
    has to stay inside."""
    star.stroke.enabled = False
    bounds = star.bounds()
    box = QRectF(10, 20, 80, 60)
    assert box.contains(bounds.adjusted(0.01, 0.01, -0.01, -0.01))
    assert bounds.top() == pytest.approx(20, abs=0.01)     # topmost point


def test_stroke_widens_the_bounds(qt_app, star):
    star.stroke.enabled = False
    thin = star.bounds()
    star.stroke.enabled = True
    star.stroke.width = 20.0
    assert star.bounds().width() > thin.width()


def test_move_shifts_a_shape(qt_app, star):
    before = star.bounds()
    star.move_by(15, -5)
    after = star.bounds()
    assert after.left() == pytest.approx(before.left() + 15, abs=0.01)
    assert after.top() == pytest.approx(before.top() - 5, abs=0.01)


def test_scale_fits_the_given_rectangle(qt_app, star):
    star.scale_to(QRectF(100, 100, 40, 200))
    assert star.x == pytest.approx(100)
    assert star.width == pytest.approx(40)
    assert star.height == pytest.approx(200)


def test_polyline_points_move_with_the_shape(qt_app):
    line = vec.ShapeObject(shape="Polyline", points=((0, 0), (10, 10), (20, 0)))
    line.move_by(5, 5)
    assert line.points[0] == (5, 5)


def test_rotation_turns_the_outline(qt_app):
    obj = vec.ShapeObject(shape="Rectangle", x=0, y=0, width=100, height=20)
    flat = obj.bounds()
    obj.rotation = 90.0
    turned = obj.bounds()
    assert turned.height() > flat.height()
    assert turned.width() < flat.width()


def test_hit_test_inside_and_outside(qt_app):
    obj = vec.ShapeObject(shape="Rectangle", x=0, y=0, width=50, height=50)
    assert obj.contains(QPointF(25, 25))
    assert not obj.contains(QPointF(200, 200))


def test_unfilled_shape_is_only_hit_on_its_outline(qt_app):
    obj = vec.ShapeObject(shape="Rectangle", x=0, y=0, width=80, height=80)
    obj.fill.enabled = False
    obj.stroke.enabled = True
    obj.stroke.width = 2.0
    assert obj.contains(QPointF(0, 40), tolerance=3.0)
    assert not obj.contains(QPointF(40, 40), tolerance=3.0)


def test_star_depth_changes_the_outline(qt_app):
    shallow = vec.ShapeObject(shape="Star", width=100, height=100, inner_ratio=0.9)
    deep = vec.ShapeObject(shape="Star", width=100, height=100, inner_ratio=0.1)
    assert shallow.path().length() != deep.path().length()


# --- text -----------------------------------------------------------------

def test_text_lines_and_bounds(qt_app, text):
    assert text.lines() == ["Borel", "vector"]
    assert not text.bounds().isEmpty()


def test_more_text_is_wider(qt_app):
    short = vec.TextObject(text="a", size=40)
    long = vec.TextObject(text="aaaaaaaaaa", size=40)
    assert long.bounds().width() > short.bounds().width()


def test_bigger_size_is_taller(qt_app):
    small = vec.TextObject(text="Borel", size=20)
    large = vec.TextObject(text="Borel", size=60)
    assert large.bounds().height() > small.bounds().height()


def test_line_spacing_stretches_the_block(qt_app):
    tight = vec.TextObject(text="a\nb\nc", size=30, line_spacing=1.0)
    loose = vec.TextObject(text="a\nb\nc", size=30, line_spacing=2.0)
    assert loose.bounds().height() > tight.bounds().height()


@pytest.mark.parametrize("alignment", vec.ALIGNMENTS)
def test_alignment_places_the_shorter_line(qt_app, alignment):
    obj = vec.TextObject(text="wwwwwwww\ni", size=30, x=0, y=50, alignment=alignment)
    origins = obj.line_origins()
    if alignment == "Left":
        assert origins[1].x() == pytest.approx(origins[0].x())
    else:
        assert origins[1].x() > origins[0].x()


def test_caret_advances_along_the_line(qt_app, text):
    first = text.caret_rect(0)
    later = text.caret_rect(4)
    assert later.left() > first.left()


def test_caret_drops_to_the_next_line(qt_app, text):
    top = text.caret_rect(2)
    below = text.caret_rect(9)        # second line
    assert below.top() > top.top()


def test_index_at_round_trips_through_the_caret(qt_app, text):
    for index in (0, 3, 5, 7, 11):
        rect = text.caret_rect(index)
        probe = QPointF(rect.left() + 0.5, rect.center().y())
        assert text.index_at(probe) == pytest.approx(index, abs=1)


def test_empty_text_still_has_a_caret(qt_app):
    obj = vec.TextObject(text="", x=10, y=40, size=24)
    assert not obj.bounds().isEmpty()
    assert obj.caret_rect(0).height() > 0


def test_resizing_text_changes_its_size_not_its_aspect(qt_app, text):
    before = text.size
    bounds = text.bounds()
    text.scale_to(QRectF(bounds.left(), bounds.top(),
                         bounds.width() * 2, bounds.height() * 2))
    assert text.size > before


# --- rendering ------------------------------------------------------------

def test_rendering_puts_ink_on_the_canvas(qt_app, star, text):
    buf = vec.render_objects([star, text], 200, 150)
    assert buf.shape == (150, 200, 4)
    assert buf.dtype == np.float32
    assert (buf[..., 3] > 0.01).any()


def test_rendering_respects_visibility(qt_app, star):
    star.visible = False
    buf = vec.render_objects([star], 120, 100)
    assert buf[..., 3].max() == 0.0


def test_fill_colour_reaches_the_pixels(qt_app):
    obj = vec.ShapeObject(shape="Rectangle", x=10, y=10, width=60, height=60,
                          fill=vec.FillStyle(color=(1.0, 0.0, 0.0, 1.0)),
                          stroke=vec.StrokeStyle(enabled=False))
    buf = vec.render_objects([obj], 100, 100)
    centre = buf[40, 40]
    assert centre[0] > 0.9 and centre[1] < 0.1 and centre[3] > 0.9


def test_disabled_fill_leaves_the_middle_clear(qt_app):
    obj = vec.ShapeObject(shape="Rectangle", x=10, y=10, width=60, height=60,
                          fill=vec.FillStyle(enabled=False),
                          stroke=vec.StrokeStyle(width=2.0))
    buf = vec.render_objects([obj], 100, 100)
    assert buf[40, 40, 3] < 0.01


def test_later_objects_paint_over_earlier_ones(qt_app):
    under = vec.ShapeObject(shape="Rectangle", x=0, y=0, width=100, height=100,
                            fill=vec.FillStyle(color=(1, 0, 0, 1)),
                            stroke=vec.StrokeStyle(enabled=False))
    over = vec.ShapeObject(shape="Rectangle", x=0, y=0, width=100, height=100,
                           fill=vec.FillStyle(color=(0, 1, 0, 1)),
                           stroke=vec.StrokeStyle(enabled=False))
    buf = vec.render_objects([under, over], 100, 100)
    assert buf[50, 50, 1] > 0.9


# --- snapshots and serialisation -----------------------------------------

def test_snapshot_restores_nested_styles(qt_app, star):
    star.fill.color = (0.1, 0.2, 0.3, 1.0)
    state = vec.snapshot_object(star)
    star.fill.color = (1.0, 1.0, 1.0, 1.0)
    star.x = 999
    vec.restore_object(star, state)
    assert star.fill.color == (0.1, 0.2, 0.3, 1.0)
    assert star.x == 10


def test_snapshot_is_independent_of_later_edits(qt_app, star):
    state = vec.snapshot_object(star)
    star.fill.color = (0.5, 0.5, 0.5, 1.0)
    assert state["fill"].color != (0.5, 0.5, 0.5, 1.0)


@pytest.mark.parametrize("make", [
    lambda: vec.ShapeObject(shape="Star", x=1, y=2, width=30, height=40, sides=7,
                            inner_ratio=0.3, rotation=15.0),
    lambda: vec.ShapeObject(shape="Polyline", points=((0, 0), (5, 5))),
    lambda: vec.TextObject(text="hi\nthere", size=22, bold=True, alignment="Centre",
                           letter_spacing=5.0),
])
def test_objects_round_trip_through_json(qt_app, make):
    import json

    original = make()
    data = json.loads(json.dumps(vec.object_to_dict(original)))
    restored = vec.object_from_dict(data)
    assert restored is not None
    assert restored.kind == original.kind
    assert restored.bounds().toRect() == original.bounds().toRect()


def test_unknown_fields_do_not_break_loading(qt_app):
    data = vec.object_to_dict(vec.ShapeObject(shape="Ellipse"))
    data["something_new"] = 42
    assert vec.object_from_dict(data) is not None


# --- the layer ------------------------------------------------------------

def test_vector_layer_caches_until_it_changes(qt_app, star):
    layer = VectorLayer(objects=[star])
    first = layer.render(100, 100)
    assert layer.render(100, 100) is first
    star.x += 10
    assert layer.render(100, 100) is not first


def test_vector_layer_composites_into_the_document(qt_app):
    doc = Document.blank(80, 60, (1, 1, 1, 1))
    obj = vec.ShapeObject(shape="Ellipse", x=10, y=10, width=40, height=40,
                          fill=vec.FillStyle(color=(0, 0, 1, 1)),
                          stroke=vec.StrokeStyle(enabled=False))
    doc.add_layer(VectorLayer(name="Vector 1", objects=[obj]))
    assert doc.composite()[30, 30, 2] > 0.9


def test_layer_opacity_applies_to_vector_objects(qt_app):
    doc = Document.blank(60, 60, (0, 0, 0, 1))
    obj = vec.ShapeObject(shape="Rectangle", x=0, y=0, width=60, height=60,
                          fill=vec.FillStyle(color=(1, 1, 1, 1)),
                          stroke=vec.StrokeStyle(enabled=False))
    layer = VectorLayer(name="V", objects=[obj], opacity=0.5)
    doc.add_layer(layer)
    assert doc.composite()[30, 30, 0] == pytest.approx(0.5, abs=0.02)


def test_copying_a_layer_copies_its_objects(qt_app, star):
    layer = VectorLayer(objects=[star])
    clone = layer.copy()
    clone.objects[0].x = 500
    assert star.x == 10
