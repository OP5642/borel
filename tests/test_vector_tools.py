"""The text and shape tools driven the way a person drives them.

These go through the real mouse and key events, so they cover the wiring
between canvas, tool, document and history as well as the tools themselves.
"""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPointingDevice

from borel.core import pixels as px
from borel.core import vector as vec
from borel.core.document import Document
from borel.core.layer import RasterLayer, VectorLayer


@pytest.fixture
def window(qt_app):
    from borel.app import Preferences
    from borel.ui.mainwindow import MainWindow

    win = MainWindow(Preferences())
    doc = Document.from_image(px.new_image(200, 150, (1.0, 1.0, 1.0, 1.0)))
    win.add_document(doc)
    yield win
    for entry in win.documents:
        entry.document.dirty = False
    win.close()
    win.deleteLater()


def _mouse(kind, x, y, button, buttons, modifiers):
    point = QPointF(x, y)
    return QMouseEvent(kind, point, point, button, buttons, modifiers,
                       QPointingDevice.primaryPointingDevice())


def press(win, x, y, modifiers=Qt.NoModifier):
    event = _mouse(QEvent.MouseButtonPress, x, y, Qt.LeftButton, Qt.LeftButton,
                   modifiers)
    win.canvas.tool.mouse_press(win.canvas, QPointF(x, y), event)


def move(win, x, y, modifiers=Qt.NoModifier):
    event = _mouse(QEvent.MouseMove, x, y, Qt.NoButton, Qt.LeftButton, modifiers)
    win.canvas.tool.mouse_move(win.canvas, QPointF(x, y), event)


def release(win, x, y, modifiers=Qt.NoModifier):
    event = _mouse(QEvent.MouseButtonRelease, x, y, Qt.LeftButton, Qt.NoButton,
                   modifiers)
    win.canvas.tool.mouse_release(win.canvas, QPointF(x, y), event)


def drag(win, x0, y0, x1, y1, modifiers=Qt.NoModifier):
    press(win, x0, y0, modifiers)
    move(win, x1, y1, modifiers)
    release(win, x1, y1, modifiers)


def type_text(win, text):
    """Send real key events, one per character, through the canvas."""
    for char in text:
        key = Qt.Key_Return if char == "\n" else Qt.Key_unknown
        event = QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier,
                          "" if char == "\n" else char)
        win.canvas.keyPressEvent(event)


def key(win, qt_key, modifiers=Qt.NoModifier):
    win.canvas.keyPressEvent(QKeyEvent(QEvent.KeyPress, qt_key, modifiers, ""))


def vector_layers(win):
    return [l for l in win.document.layers if isinstance(l, VectorLayer)]


def only_object(win):
    layers = vector_layers(win)
    assert layers and layers[0].objects
    return layers[0].objects[0]


# --- the text tool --------------------------------------------------------

def test_clicking_with_the_text_tool_starts_a_vector_layer(window):
    window.select_tool("text")
    press(window, 20, 60)
    assert len(vector_layers(window)) == 1
    assert window.canvas.tool.editing is not None


def test_typing_puts_the_words_in_the_object(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "Borel")
    assert only_object(window).text == "Borel"


def test_a_space_types_a_space_rather_than_panning(window):
    """The canvas uses Space to pan, which must not steal it while typing."""
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "a b")
    assert only_object(window).text == "a b"
    assert window.canvas._space_held is False


def test_enter_starts_a_new_line(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "one\ntwo")
    assert only_object(window).text == "one\ntwo"


def test_backspace_deletes_the_character_before_the_caret(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "Borel")
    key(window, Qt.Key_Backspace)
    assert only_object(window).text == "Bore"


def test_arrow_keys_move_the_caret_so_typing_inserts(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "ac")
    key(window, Qt.Key_Left)
    type_text(window, "b")
    assert only_object(window).text == "abc"


def test_delete_removes_forwards_and_not_the_selection(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "ab")
    key(window, Qt.Key_Left)
    key(window, Qt.Key_Delete)
    assert only_object(window).text == "a"


def test_home_and_end_jump_along_the_line(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "end")
    key(window, Qt.Key_Home)
    type_text(window, "the ")
    key(window, Qt.Key_End)
    type_text(window, "!")
    assert only_object(window).text == "the end!"


def test_escape_finishes_editing(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "done")
    key(window, Qt.Key_Escape)
    assert window.canvas.tool.editing is None
    assert only_object(window).text == "done"


def test_text_reaches_the_composited_image(window):
    window.select_tool("text")
    window.canvas.tool.options.update({"size": 90, "fill": True, "stroke": False})
    window.set_foreground_color((0.0, 0.0, 0.0, 1.0))
    press(window, 10, 110)
    type_text(window, "HH")
    key(window, Qt.Key_Escape)
    composite = window.document.composite()
    assert composite[..., 0].min() < 0.3        # dark ink on a white page


def test_empty_text_is_discarded(window):
    window.select_tool("text")
    press(window, 20, 60)
    key(window, Qt.Key_Escape)
    layers = vector_layers(window)
    assert not layers or not layers[0].objects


def test_clicking_existing_text_reopens_it_for_editing(window):
    window.select_tool("text")
    press(window, 20, 90)
    window.canvas.tool.options["size"] = 60
    window.canvas.tool.options_changed()
    type_text(window, "edit me")
    key(window, Qt.Key_Escape)
    obj = only_object(window)

    centre = obj.bounds().center()
    press(window, centre.x(), centre.y())
    assert window.canvas.tool.editing is obj
    type_text(window, "!")
    assert "!" in only_object(window).text


def test_option_changes_apply_to_the_text_being_typed(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "Borel")
    obj = only_object(window)
    before = obj.bounds().height()
    window.canvas.tool.options["size"] = 96
    window.canvas.tool.options_changed()
    assert obj.size == 96
    assert obj.bounds().height() > before


def test_editing_text_is_one_undo_step(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "hello")
    key(window, Qt.Key_Escape)
    assert only_object(window).text == "hello"
    window.history.undo()                     # the text
    assert only_object(window).text == ""
    window.history.undo()                     # the object itself
    assert not vector_layers(window)[0].objects


def test_undo_then_redo_brings_the_text_back(window):
    window.select_tool("text")
    press(window, 20, 60)
    type_text(window, "redo me")
    key(window, Qt.Key_Escape)
    window.history.undo()
    window.history.redo()
    assert only_object(window).text == "redo me"


def test_delete_action_is_disabled_while_typing(window):
    window.select_tool("text")
    press(window, 20, 60)
    assert not window.act_clear.isEnabled()
    key(window, Qt.Key_Escape)


# --- the shape tool -------------------------------------------------------

def test_dragging_draws_a_shape(window):
    window.select_tool("shape")
    drag(window, 20, 20, 90, 70)
    obj = only_object(window)
    assert obj.kind == "shape"
    assert obj.width == pytest.approx(70, abs=1)
    assert obj.height == pytest.approx(50, abs=1)


def test_shift_keeps_a_shape_square(window):
    window.select_tool("shape")
    drag(window, 20, 20, 120, 60, Qt.ShiftModifier)
    obj = only_object(window)
    assert obj.width == pytest.approx(obj.height, abs=1)


def test_a_tiny_drag_makes_nothing(window):
    window.select_tool("shape")
    drag(window, 20, 20, 21, 20)
    assert not vector_layers(window)


@pytest.mark.parametrize("shape", ["Rectangle", "Ellipse", "Star", "Arrow",
                                   "Triangle", "Polygon", "Rounded rectangle"])
def test_each_shape_can_be_drawn_and_shows_up(window, shape):
    window.select_tool("shape")
    window.canvas.tool.options["shape"] = shape
    window.set_foreground_color((1.0, 0.0, 0.0, 1.0))
    drag(window, 20, 20, 120, 110)
    assert only_object(window).shape == shape
    composite = window.document.composite()
    assert composite[..., 1].min() < 0.5       # red ink has landed


def test_drawing_a_shape_hands_over_to_the_pick_tool(window):
    window.select_tool("shape")
    drag(window, 20, 20, 90, 70)
    assert window.canvas.tool.name == "pick"
    assert window.canvas.tool.selected is only_object(window)


def test_undo_removes_a_drawn_shape(window):
    window.select_tool("shape")
    drag(window, 20, 20, 90, 70)
    assert vector_layers(window)[0].objects
    window.history.undo()
    assert not vector_layers(window)[0].objects


# --- the line tool --------------------------------------------------------

def test_dragging_draws_a_line(window):
    window.select_tool("line")
    drag(window, 10, 10, 80, 50)
    obj = only_object(window)
    assert obj.shape == "Line"
    assert len(obj.points) == 2


def test_a_polyline_collects_clicks_until_enter(window):
    window.select_tool("line")
    window.canvas.tool.options["mode"] = "Polyline"
    press(window, 10, 10)
    press(window, 50, 40)
    press(window, 90, 10)
    key(window, Qt.Key_Return)
    obj = only_object(window)
    assert obj.shape == "Polyline"
    assert len(obj.points) == 3


def test_closing_a_polyline_joins_it_up(window):
    window.select_tool("line")
    window.canvas.tool.options.update({"mode": "Polyline", "close_shape": True})
    press(window, 10, 10)
    press(window, 50, 40)
    press(window, 90, 10)
    key(window, Qt.Key_Return)
    obj = only_object(window)
    assert obj.points[0] == obj.points[-1]


# --- the pick tool --------------------------------------------------------

def make_shape(window, x=20, y=20, x1=100, y1=80, shape="Rectangle"):
    window.select_tool("shape")
    window.canvas.tool.options["shape"] = shape
    drag(window, x, y, x1, y1)
    return only_object(window)


def test_clicking_selects_an_object(window):
    obj = make_shape(window)
    window.select_tool("pick")
    centre = obj.bounds().center()
    press(window, centre.x(), centre.y())
    assert window.canvas.tool.selected is obj


def test_clicking_empty_space_deselects(window):
    make_shape(window)
    window.select_tool("pick")
    press(window, 190, 140)
    assert window.canvas.tool.selected is None


def test_dragging_moves_the_selected_object(window):
    obj = make_shape(window)
    window.select_tool("pick")
    start = obj.bounds().center()
    press(window, start.x(), start.y())
    move(window, start.x() + 30, start.y() + 10)
    release(window, start.x() + 30, start.y() + 10)
    assert obj.x == pytest.approx(50, abs=1)
    assert obj.y == pytest.approx(30, abs=1)


def test_moving_an_object_can_be_undone(window):
    obj = make_shape(window)
    window.select_tool("pick")
    start = obj.bounds().center()
    press(window, start.x(), start.y())
    move(window, start.x() + 40, start.y())
    release(window, start.x() + 40, start.y())
    assert obj.x == pytest.approx(60, abs=1)
    window.history.undo()
    assert obj.x == pytest.approx(20, abs=1)


def test_dragging_a_corner_handle_resizes(window):
    obj = make_shape(window)
    window.select_tool("pick")
    centre = obj.bounds().center()
    press(window, centre.x(), centre.y())          # select first
    release(window, centre.x(), centre.y())
    corner = obj.bounds().bottomRight()
    press(window, corner.x(), corner.y())
    move(window, corner.x() + 40, corner.y() + 20)
    release(window, corner.x() + 40, corner.y() + 20)
    assert obj.width > 80


def test_arrow_keys_nudge_the_selection(window):
    obj = make_shape(window)
    window.select_tool("pick")
    centre = obj.bounds().center()
    press(window, centre.x(), centre.y())
    release(window, centre.x(), centre.y())
    key(window, Qt.Key_Right)
    assert obj.x == pytest.approx(21, abs=0.01)
    key(window, Qt.Key_Down, Qt.ShiftModifier)
    assert obj.y == pytest.approx(30, abs=0.01)


def test_delete_removes_the_selected_object(window):
    obj = make_shape(window)
    window.select_tool("pick")
    centre = obj.bounds().center()
    press(window, centre.x(), centre.y())
    release(window, centre.x(), centre.y())
    key(window, Qt.Key_Delete)
    assert not vector_layers(window)[0].objects
    window.history.undo()
    assert vector_layers(window)[0].objects


def test_double_clicking_text_hands_it_to_the_text_tool(window):
    window.select_tool("text")
    press(window, 20, 90)
    type_text(window, "double")
    key(window, Qt.Key_Escape)
    obj = only_object(window)

    window.select_tool("pick")
    centre = obj.bounds().center()
    event = _mouse(QEvent.MouseButtonDblClick, centre.x(), centre.y(),
                   Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    window.canvas.tool.double_click(window.canvas, centre, event)
    assert window.canvas.tool.name == "text"
    assert window.canvas.tool.editing is obj


# --- the Objects menu -----------------------------------------------------

def two_shapes(window):
    first = make_shape(window, 10, 10, 60, 60)
    second = make_shape(window, 80, 10, 130, 60, shape="Ellipse")
    layer = vector_layers(window)[0]
    return layer, first, second


def test_send_to_back_reorders_the_objects(window):
    layer, first, second = two_shapes(window)
    window.select_tool("pick")
    window.canvas.tool.select(layer, second)
    window.reorder_object("back")
    assert layer.objects[0] is second
    window.history.undo()
    assert layer.objects[0] is first


def test_align_moves_the_object_to_the_canvas_edge(window):
    obj = make_shape(window, 40, 40, 90, 90)
    window.select_tool("pick")
    window.canvas.tool.select(vector_layers(window)[0], obj)
    window.align_object("left")
    assert obj.bounds().left() == pytest.approx(0, abs=0.5)
    window.history.undo()
    assert obj.bounds().left() > 10


def test_duplicate_adds_an_offset_copy(window):
    obj = make_shape(window)
    layer = vector_layers(window)[0]
    window.select_tool("pick")
    window.canvas.tool.select(layer, obj)
    window.duplicate_object()
    assert len(layer.objects) == 2
    assert layer.objects[1].x == pytest.approx(obj.x + 12, abs=0.01)
    assert layer.objects[1].id != obj.id


# --- converting to pixels -------------------------------------------------

def test_convert_to_raster_keeps_what_you_see(window):
    window.select_tool("shape")
    window.set_foreground_color((0.0, 0.4, 1.0, 1.0))
    drag(window, 20, 20, 120, 110)
    before = window.document.composite().copy()

    window.document.active_index = window.document.layers.index(vector_layers(window)[0])
    window.convert_to_raster()
    assert isinstance(window.document.active_layer, RasterLayer)
    assert np.allclose(before, window.document.composite(), atol=2e-3)


def test_convert_to_raster_can_be_undone(window):
    make_shape(window)
    window.document.active_index = window.document.layers.index(vector_layers(window)[0])
    window.convert_to_raster()
    assert isinstance(window.document.active_layer, RasterLayer)
    window.history.undo()
    assert isinstance(window.document.active_layer, VectorLayer)


def test_vector_layers_survive_a_save_and_reload(window, tmp_path):
    from borel.fileio import images as fio

    window.select_tool("text")
    press(window, 20, 90)
    type_text(window, "round trip")
    key(window, Qt.Key_Escape)
    make_shape(window, 10, 100, 60, 140, shape="Star")
    before = window.document.composite().copy()

    path = tmp_path / "doc.borel"
    fio.save_document(window.document, path)
    reloaded = fio.open_document(path)
    objects = [o for l in reloaded.layers if isinstance(l, VectorLayer) for o in l.objects]
    assert {o.kind for o in objects} == {"text", "shape"}
    assert any(getattr(o, "text", "") == "round trip" for o in objects)
    assert np.allclose(before, reloaded.composite(), atol=1e-6)


def test_the_objects_menu_follows_the_selection(window):
    """The menu entries only apply to a selected object, and they have to
    light up as soon as one is picked rather than at the next refresh."""
    obj = make_shape(window)
    window.select_tool("pick")
    assert not window.act_obj_front.isEnabled()

    centre = obj.bounds().center()
    press(window, centre.x(), centre.y())
    release(window, centre.x(), centre.y())
    assert window.act_obj_front.isEnabled()
    assert window.act_obj_delete.isEnabled()

    press(window, 195, 145)                # empty canvas
    release(window, 195, 145)
    assert not window.act_obj_front.isEnabled()


def test_convert_to_raster_is_offered_only_for_vector_layers(window):
    make_shape(window)
    doc = window.document
    doc.active_index = doc.layers.index(vector_layers(window)[0])
    window.refresh_actions()
    assert window.act_to_raster.isEnabled()
    doc.active_index = 0                   # the background raster layer
    window.refresh_actions()
    assert not window.act_to_raster.isEnabled()
