"""The warp brush and mesh warp: the maths, then the tools driven by events."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPointingDevice

from borel.core import pixels as px
from borel.core.document import Document
from borel.ops import warp


@pytest.fixture
def marked():
    """A dark image with one bright square, so movement is measurable."""
    buf = px.new_image(160, 120, (0.0, 0.0, 0.0, 1.0))
    buf[55:65, 75:85, :3] = 1.0
    return buf


def centroid(buf):
    mass = buf[..., 0].astype(np.float64)
    total = mass.sum()
    ys, xs = np.mgrid[0:buf.shape[0], 0:buf.shape[1]]
    return float((xs * mass).sum() / total), float((ys * mass).sum() / total)


# --- the field ------------------------------------------------------------

def test_an_empty_field_changes_nothing(marked):
    field = warp.empty_field(160, 120)
    assert warp.is_empty(field)
    assert np.array_equal(warp.apply_field(marked, field), marked)


def test_identity_map_is_the_pixel_grid():
    grid = warp.identity_map(5, 3)
    assert grid.shape == (3, 5, 2)
    assert grid[2, 4, 0] == 4 and grid[2, 4, 1] == 2


def test_a_push_stroke_drags_the_content_with_it(marked):
    field = warp.empty_field(160, 120)
    for i in range(20):
        warp.dab(field, 80 + i, 60, radius=40, strength=100, mode="Push",
                 motion=(1.0, 0.0), hardness=0.4)
    moved = warp.apply_field(marked, field)
    assert centroid(moved)[0] - centroid(marked)[0] == pytest.approx(20, abs=2.0)


def test_push_follows_the_direction_of_travel(marked):
    field = warp.empty_field(160, 120)
    for i in range(15):
        warp.dab(field, 80, 60 + i, radius=40, strength=100, mode="Push",
                 motion=(0.0, 1.0), hardness=0.4)
    before_x, before_y = centroid(marked)
    after_x, after_y = centroid(warp.apply_field(marked, field))
    assert after_y - before_y > 10
    assert abs(after_x - before_x) < 2


def test_expand_grows_and_contract_shrinks(marked):
    expand = warp.empty_field(160, 120)
    contract = warp.empty_field(160, 120)
    warp.dab(expand, 80, 60, 45, 100, "Expand", hardness=0.2)
    warp.dab(contract, 80, 60, 45, 100, "Contract", hardness=0.2)
    base = marked[..., 0].sum()
    assert warp.apply_field(marked, expand)[..., 0].sum() > base * 1.5
    assert warp.apply_field(marked, contract)[..., 0].sum() < base * 0.8


@pytest.mark.parametrize("mode", ["Twirl right", "Twirl left"])
def test_twirl_turns_the_picture_without_losing_it(marked, mode):
    field = warp.empty_field(160, 120)
    warp.dab(field, 80, 60, 50, 100, mode, hardness=0.0)
    out = warp.apply_field(marked, field)
    assert np.abs(out - marked).max() > 0.2
    assert out[..., 0].sum() == pytest.approx(marked[..., 0].sum(), rel=0.2)


def test_the_two_twirls_go_opposite_ways(marked):
    """They are mirror images, not exact negatives: each samples along its own
    arc, so compare which way round the centre the displacement points."""
    right = warp.empty_field(160, 120)
    left = warp.empty_field(160, 120)
    warp.dab(right, 80, 60, 50, 100, "Twirl right", hardness=0.0)
    warp.dab(left, 80, 60, 50, 100, "Twirl left", hardness=0.0)

    y, x = 60, 100                      # a point out to the right of centre
    offset = np.array([x - 80, y - 60], dtype=np.float32)
    def turn(field):
        disp = field[y, x]
        return float(offset[0] * disp[1] - offset[1] * disp[0])
    assert turn(right) * turn(left) < 0
    assert abs(turn(right)) > 1.0


def test_noise_disturbs_the_area(marked):
    field = warp.empty_field(160, 120)
    warp.dab(field, 80, 60, 40, 100, "Noise", hardness=0.0,
             rng=np.random.default_rng(0))
    assert not warp.is_empty(field)
    assert np.abs(warp.apply_field(marked, field) - marked).max() > 0.1


def test_iron_out_takes_the_field_back_towards_nothing():
    field = warp.empty_field(160, 120)
    for i in range(20):
        warp.dab(field, 80 + i, 60, 40, 100, "Push", motion=(1.0, 0.0))
    disturbed = np.abs(field).max()
    assert disturbed > 5
    for _ in range(40):
        warp.dab(field, 90, 60, 60, 100, "Iron out", hardness=0.0)
    assert np.abs(field).max() < disturbed * 0.05


def test_a_dab_only_touches_its_own_footprint():
    field = warp.empty_field(160, 120)
    warp.dab(field, 80, 60, 20, 100, "Push", motion=(5.0, 0.0))
    assert np.abs(field[0:30, 0:30]).max() == 0.0
    assert np.abs(field[50:70, 70:90]).max() > 0.0


def test_a_dab_outside_the_image_is_ignored():
    field = warp.empty_field(160, 120)
    warp.dab(field, -500, -500, 20, 100, "Push", motion=(5.0, 0.0))
    assert warp.is_empty(field)


def test_zero_strength_does_nothing():
    field = warp.empty_field(160, 120)
    warp.dab(field, 80, 60, 40, 0, "Push", motion=(5.0, 0.0))
    assert warp.is_empty(field)


def test_hardness_changes_how_far_the_dab_reaches():
    soft = warp.empty_field(160, 120)
    hard = warp.empty_field(160, 120)
    warp.dab(soft, 80, 60, 40, 100, "Push", motion=(10.0, 0.0), hardness=0.0)
    warp.dab(hard, 80, 60, 40, 100, "Push", motion=(10.0, 0.0), hardness=0.95)
    # A hard brush moves most of its footprint by the full amount.
    assert np.abs(hard).sum() > np.abs(soft).sum()


def test_clamping_limits_how_far_pixels_travel():
    field = warp.empty_field(160, 120)
    for i in range(60):
        warp.dab(field, 80, 60, 40, 100, "Push", motion=(5.0, 0.0))
    warp.clamp_field(field, 12.0)
    assert np.abs(field).max() <= 12.0 + 1e-6


def test_warping_part_of_an_image_matches_warping_all_of_it(marked):
    field = warp.empty_field(160, 120)
    for i in range(12):
        warp.dab(field, 70 + i, 60, 30, 100, "Push", motion=(1.0, 0.0))
    whole = warp.apply_field(marked, field)
    part = warp.apply_field_region(marked, field, 40, 30, 120, 90)
    assert np.allclose(part, whole[30:90, 40:120], atol=1e-5)


def test_warping_keeps_colour_out_of_transparent_edges():
    buf = px.new_image(60, 60, (1.0, 0.0, 0.0, 1.0))
    buf[:, 30:, 3] = 0.0
    field = warp.empty_field(60, 60)
    for i in range(10):
        warp.dab(field, 30, 30, 20, 100, "Push", motion=(1.0, 0.0))
    out = warp.apply_field(buf, field)
    assert np.isfinite(out).all()
    assert out[..., 3].max() <= 1.0


# --- the mesh -------------------------------------------------------------

def test_mesh_nodes_span_the_image():
    nodes = warp.mesh_nodes(200, 150, 5, 4)
    assert nodes.shape == (4, 5, 2)
    assert tuple(nodes[0, 0]) == (0.0, 0.0)
    assert tuple(nodes[-1, -1]) == (199.0, 149.0)


def test_an_untouched_mesh_is_exactly_the_original(marked):
    nodes = warp.mesh_nodes(160, 120, 5, 4)
    assert np.array_equal(warp.warp_mesh(marked, nodes), marked)


def test_the_picture_follows_a_dragged_handle():
    """A marker sitting on a handle should travel with it."""
    width, height = 200, 150
    rest = warp.mesh_nodes(width, height, 5, 4)
    node = (1, 2)
    nx, ny = int(round(rest[node][0])), int(round(rest[node][1]))
    buf = px.new_image(width, height, (0.0, 0.0, 0.0, 1.0))
    buf[ny - 4:ny + 4, nx - 4:nx + 4, :3] = 1.0

    nodes = rest.copy()
    nodes[node] += (20.0, -14.0)
    warp.clamp_nodes(nodes, width, height, node)
    allowed = nodes[node] - rest[node]

    moved_x, moved_y = centroid(warp.warp_mesh(buf, nodes))
    assert moved_x - nx == pytest.approx(allowed[0], abs=2.0)
    assert moved_y - ny == pytest.approx(allowed[1], abs=2.0)


def test_corners_stay_put_when_an_inner_handle_moves():
    nodes = warp.mesh_nodes(200, 150, 5, 4)
    nodes[1, 2] += (20.0, 15.0)
    field = warp.mesh_field(nodes, 200, 150)
    assert np.hypot(field[0, 0, 0], field[0, 0, 1]) < 0.5
    assert np.hypot(field[-1, -1, 0], field[-1, -1, 1]) < 0.5


def test_a_handle_is_held_back_from_its_neighbours():
    nodes = warp.mesh_nodes(200, 150, 5, 4)
    nodes[1, 2] += (500.0, 500.0)
    warp.clamp_nodes(nodes, 200, 150, (1, 2))
    rest = warp.mesh_nodes(200, 150, 5, 4)
    moved = nodes[1, 2] - rest[1, 2]
    cell = rest[0, 1, 0] - rest[0, 0, 0]
    assert 0 < moved[0] < cell          # held, but it did move


def test_handles_moved_together_are_not_held_back():
    """The limit is on the gap between neighbours, not on distance travelled,
    so a region can be dragged as far as you like."""
    nodes = warp.mesh_nodes(200, 150, 5, 4)
    rest = nodes.copy()
    shift = np.array([60.0, 40.0], dtype=np.float32)
    nodes += shift
    warp.clamp_nodes(nodes, 200, 150)
    assert np.allclose(nodes - rest, shift, atol=1e-3)


def test_a_mesh_warp_never_produces_rubbish():
    """Whatever is thrown at it, the result stays a valid image."""
    rng = np.random.default_rng(0)
    nodes = warp.mesh_nodes(200, 150, 5, 4)
    for r in range(nodes.shape[0]):
        for c in range(nodes.shape[1]):
            nodes[r, c] += rng.normal(0, 60, 2)
            warp.clamp_nodes(nodes, 200, 150, (r, c))
    field = warp.mesh_field(nodes, 200, 150)
    assert np.isfinite(field).all()
    buf = px.new_image(200, 150, (0.3, 0.5, 0.7, 1.0))
    out = warp.warp_mesh(buf, nodes)
    assert np.isfinite(out).all()
    assert 0.0 <= out.min() and out.max() <= 1.0


@pytest.mark.parametrize("columns,rows", [(2, 2), (3, 3), (4, 4), (8, 6)])
def test_meshes_of_any_size_work(columns, rows):
    nodes = warp.mesh_nodes(120, 90, columns, rows)
    nodes[rows // 2, columns // 2] += (8.0, 6.0)
    warp.clamp_nodes(nodes, 120, 90, (rows // 2, columns // 2))
    field = warp.mesh_field(nodes, 120, 90)
    assert field.shape == (90, 120, 2)
    assert np.isfinite(field).all()


def test_a_smaller_copy_of_the_mesh_lines_up():
    nodes = warp.mesh_nodes(200, 150, 5, 4)
    nodes[1, 2] += (20.0, 10.0)
    small = warp.downscale_nodes(nodes, 200, 150, 100, 75)
    assert small[0, 0, 0] == pytest.approx(0.0)
    assert small[-1, -1, 0] == pytest.approx(99.0, abs=0.01)
    assert small[1, 2, 0] == pytest.approx(nodes[1, 2, 0] * 99 / 199, abs=0.01)


# --- the tools ------------------------------------------------------------

@pytest.fixture
def window(qt_app):
    from borel.app import Preferences
    from borel.ui.mainwindow import MainWindow

    win = MainWindow(Preferences())
    buf = px.new_image(200, 150, (0.0, 0.0, 0.0, 1.0))
    buf[65:85, 90:110, :3] = 1.0
    win.add_document(Document.from_image(buf))
    yield win
    for entry in win.documents:
        entry.document.dirty = False
    win.close()
    win.deleteLater()


def _mouse(kind, x, y, button, buttons, modifiers=Qt.NoModifier):
    point = QPointF(x, y)
    return QMouseEvent(kind, point, point, button, buttons, modifiers,
                       QPointingDevice.primaryPointingDevice())


def press(win, x, y, modifiers=Qt.NoModifier):
    win.canvas.tool.mouse_press(win.canvas, QPointF(x, y),
                                _mouse(QEvent.MouseButtonPress, x, y, Qt.LeftButton,
                                       Qt.LeftButton, modifiers))


def move(win, x, y, modifiers=Qt.NoModifier):
    win.canvas.tool.mouse_move(win.canvas, QPointF(x, y),
                               _mouse(QEvent.MouseMove, x, y, Qt.NoButton,
                                      Qt.LeftButton, modifiers))


def release(win, x, y, modifiers=Qt.NoModifier):
    win.canvas.tool.mouse_release(win.canvas, QPointF(x, y),
                                  _mouse(QEvent.MouseButtonRelease, x, y,
                                         Qt.LeftButton, Qt.NoButton, modifiers))


def key(win, qt_key, modifiers=Qt.NoModifier):
    win.canvas.keyPressEvent(QKeyEvent(QEvent.KeyPress, qt_key, modifiers, ""))


def pixels(win):
    return win.document.layers[0].pixels


def test_a_warp_stroke_moves_the_picture(window):
    window.select_tool("warp_brush")
    window.canvas.tool.options.update({"size": 80, "strength": 100, "mode": "Push"})
    before = centroid(pixels(window))
    press(window, 100, 75)
    for x in range(100, 140, 4):
        move(window, x, 75)
    release(window, 140, 75)
    assert centroid(pixels(window))[0] > before[0] + 5


def test_a_warp_stroke_is_one_undo_step(window):
    window.select_tool("warp_brush")
    window.canvas.tool.options.update({"size": 80, "strength": 100})
    original = pixels(window).copy()
    press(window, 100, 75)
    for x in range(100, 140, 4):
        move(window, x, 75)
    release(window, 140, 75)
    assert not np.array_equal(pixels(window), original)
    window.history.undo()
    assert np.array_equal(pixels(window), original)


def test_undoing_a_warp_keeps_the_same_array(window):
    """Undo has to write back into the layer's own buffer, or later undos in
    the history would be left pointing at an orphaned one."""
    window.select_tool("warp_brush")
    window.canvas.tool.options.update({"size": 80, "strength": 100})
    buffer_id = id(pixels(window))
    press(window, 100, 75)
    move(window, 130, 75)
    release(window, 130, 75)
    window.history.undo()
    assert id(pixels(window)) == buffer_id


def test_a_click_that_does_not_move_leaves_the_picture_alone(window):
    window.select_tool("warp_brush")
    window.canvas.tool.options["mode"] = "Push"
    original = pixels(window).copy()
    press(window, 100, 75)
    release(window, 100, 75)
    assert np.array_equal(pixels(window), original)


def test_iron_out_puts_a_warped_area_back(window):
    window.select_tool("warp_brush")
    tool = window.canvas.tool
    original = pixels(window).copy()
    tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    press(window, 100, 75)
    for x in range(100, 136, 4):
        move(window, x, 75)
    release(window, 136, 75)
    warped = pixels(window).copy()
    assert np.abs(warped - original).max() > 0.2

    tool.options.update({"mode": "Iron out", "strength": 100, "size": 160})
    press(window, 60, 75)
    for _ in range(6):
        for x in range(60, 190, 10):
            move(window, x, 75)
        for x in range(190, 60, -10):
            move(window, x, 75)
    release(window, 60, 75)
    assert np.abs(pixels(window) - original).mean() < np.abs(warped - original).mean()


def test_the_warp_brush_needs_a_raster_layer(window):
    window.add_vector_layer()
    window.select_tool("warp_brush")
    original = pixels(window).copy()
    press(window, 100, 75)
    move(window, 130, 75)
    release(window, 130, 75)
    assert np.array_equal(pixels(window), original)


def test_the_mesh_tool_lays_out_a_grid(window):
    window.select_tool("mesh_warp")
    tool = window.canvas.tool
    assert tool.nodes is not None
    assert tool.nodes.shape == (int(tool.option("rows")), int(tool.option("columns")), 2)


def test_dragging_a_handle_previews_without_touching_the_pixels(window):
    window.select_tool("mesh_warp")
    tool = window.canvas.tool
    original = pixels(window).copy()
    node = tool.nodes[1, 2].copy()
    press(window, node[0], node[1])
    move(window, node[0] + 20, node[1] + 10)
    release(window, node[0] + 20, node[1] + 10)
    assert not np.allclose(tool.nodes[1, 2], node)
    assert np.array_equal(pixels(window), original)      # still only a preview
    assert window.canvas._preview is not None


def test_applying_a_mesh_warp_changes_the_picture_and_undoes(window):
    window.select_tool("mesh_warp")
    tool = window.canvas.tool
    original = pixels(window).copy()
    node = tool.nodes[1, 2].copy()
    press(window, node[0], node[1])
    move(window, node[0] + 25, node[1] + 15)
    release(window, node[0] + 25, node[1] + 15)
    key(window, Qt.Key_Return)
    assert not np.array_equal(pixels(window), original)
    assert window.canvas._preview is None
    window.history.undo()
    assert np.array_equal(pixels(window), original)


def test_escape_drops_a_mesh_without_applying_it(window):
    window.select_tool("mesh_warp")
    tool = window.canvas.tool
    original = pixels(window).copy()
    node = tool.nodes[1, 2].copy()
    press(window, node[0], node[1])
    move(window, node[0] + 25, node[1] + 15)
    release(window, node[0] + 25, node[1] + 15)
    key(window, Qt.Key_Escape)
    assert np.allclose(tool.nodes, warp.mesh_nodes(200, 150, 5, 4))
    assert np.array_equal(pixels(window), original)


def test_applying_an_untouched_mesh_does_nothing(window):
    window.select_tool("mesh_warp")
    original = pixels(window).copy()
    depth = len(window.history.undo_stack) if hasattr(window.history, "undo_stack") else None
    key(window, Qt.Key_Return)
    assert np.array_equal(pixels(window), original)


def test_changing_the_grid_size_starts_a_fresh_mesh(window):
    window.select_tool("mesh_warp")
    tool = window.canvas.tool
    tool.nodes[1, 2] += (20.0, 0.0)
    tool.options["columns"] = 7
    tool.options_changed()
    assert tool.nodes.shape[1] == 7
    assert np.allclose(tool.nodes, warp.mesh_nodes(200, 150, 7, 4))


def test_leaving_the_mesh_tool_clears_its_preview(window):
    window.select_tool("mesh_warp")
    tool = window.canvas.tool
    node = tool.nodes[1, 2].copy()
    press(window, node[0], node[1])
    move(window, node[0] + 20, node[1] + 10)
    release(window, node[0] + 20, node[1] + 10)
    assert window.canvas._preview is not None
    window.select_tool("pan")
    assert window.canvas._preview is None


def warp_stroke(window, x0, x1, y=75):
    press(window, x0, y)
    for x in range(x0, x1, 4):
        move(window, x, y)
    release(window, x1, y)


def test_iron_out_works_across_separate_strokes(window):
    """Iron out eases the built-up warping away, so it has to reach back past
    the stroke it is in; a session that reset each time would be useless."""
    window.select_tool("warp_brush")
    tool = window.canvas.tool
    original = pixels(window).copy()

    tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    warp_stroke(window, 100, 124)
    warp_stroke(window, 124, 144)              # a second, separate stroke
    warped = np.abs(pixels(window) - original).mean()
    assert warped > 0

    tool.options.update({"mode": "Iron out", "size": 200, "strength": 100})
    press(window, 60, 75)
    for _ in range(8):
        for x in range(60, 200, 10):
            move(window, x, 75)
        for x in range(200, 60, -10):
            move(window, x, 75)
    release(window, 60, 75)
    assert np.abs(pixels(window) - original).mean() < warped * 0.4


def test_an_undo_ends_the_warp_session(window):
    """After undoing, the layer no longer matches the session's starting
    pixels, so carrying on with the old displacement would reapply the warp
    that was just taken back."""
    window.select_tool("warp_brush")
    tool = window.canvas.tool
    tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    original = pixels(window).copy()
    warp_stroke(window, 100, 130)
    window.history.undo()
    assert np.array_equal(pixels(window), original)

    assert not tool._session_valid(window.document.layers[0])
    warp_stroke(window, 100, 112)
    window.history.undo()
    assert np.array_equal(pixels(window), original)


def test_each_stroke_of_a_session_undoes_on_its_own(window):
    window.select_tool("warp_brush")
    window.canvas.tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    original = pixels(window).copy()
    warp_stroke(window, 100, 120)
    after_first = pixels(window).copy()
    warp_stroke(window, 120, 140)
    assert not np.array_equal(pixels(window), after_first)
    window.history.undo()
    assert np.array_equal(pixels(window), after_first)
    window.history.undo()
    assert np.array_equal(pixels(window), original)


def test_switching_layers_starts_a_new_session(window):
    window.select_tool("warp_brush")
    tool = window.canvas.tool
    tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    warp_stroke(window, 100, 130)
    first = window.document.layers[0]
    assert tool._session_valid(first)

    window.add_raster_layer()
    assert not tool._session_valid(window.document.active_layer)


def test_leaving_the_tool_ends_the_session(window):
    window.select_tool("warp_brush")
    tool = window.canvas.tool
    tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    warp_stroke(window, 100, 130)
    window.select_tool("pan")
    assert tool._field is None
    assert not tool._session_valid(window.document.layers[0])


def test_a_warp_respects_an_active_selection(window):
    """Only the selected part should move."""
    from borel.core.selection import rect_mask

    doc = window.document
    doc.selection.set_mask(rect_mask(doc.width, doc.height, 0, 0, 60, doc.height))
    window.select_tool("warp_brush")
    window.canvas.tool.options.update({"size": 90, "strength": 100, "mode": "Push"})
    original = pixels(window).copy()
    warp_stroke(window, 100, 140)
    untouched = np.array_equal(pixels(window)[:, 80:], original[:, 80:])
    assert untouched
