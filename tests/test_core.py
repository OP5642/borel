"""Tests for the image engine: compositing, selections, undo, file I/O."""
import numpy as np
import pytest

from borel.core import pixels as px
from borel.core.blend import BLEND_ORDER, BlendMode, blend_rgb
from borel.core.document import Document
from borel.core.history import CallbackCommand, History, PixelPatch
from borel.core.layer import AdjustmentLayer, LayerMask, RasterLayer
from borel.core.selection import Selection, ellipse_mask, rect_mask


def solid(w, h, color):
    return px.new_image(w, h, color)


# --- pixels -------------------------------------------------------------

def test_transfer_functions_round_trip():
    x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    back = px.from_linear(px.to_linear(x))
    assert np.allclose(x, back, atol=1e-5)


def test_u8_round_trip_is_exact():
    arr = np.arange(256, dtype=np.uint8).reshape(16, 16)
    rgb = np.repeat(arr[..., None], 3, axis=2)
    assert np.array_equal(px.to_u8(px.from_u8(rgb))[..., :3], rgb)


def test_grey_and_grey_alpha_gain_rgb_channels():
    grey = np.full((4, 4), 128, dtype=np.uint8)
    assert px.from_u8(grey).shape == (4, 4, 4)
    grey_alpha = np.stack([grey, grey], axis=-1)
    out = px.from_u8(grey_alpha)
    assert out.shape == (4, 4, 4)
    assert np.allclose(out[..., 0], out[..., 2])


# --- blending -----------------------------------------------------------

@pytest.mark.parametrize("mode", BLEND_ORDER)
def test_blend_modes_stay_in_range(mode):
    rng = np.random.default_rng(3)
    base = rng.random((8, 8, 3)).astype(np.float32)
    src = rng.random((8, 8, 3)).astype(np.float32)
    out = blend_rgb(mode, base, src)
    assert out.shape == base.shape
    assert np.isfinite(out).all()
    assert out.min() >= -1e-4 and out.max() <= 1.0 + 1e-4


def test_multiply_with_white_is_identity():
    base = np.full((4, 4, 3), 0.4, dtype=np.float32)
    white = np.ones_like(base)
    assert np.allclose(blend_rgb(BlendMode.MULTIPLY, base, white), base)


def test_luminance_mode_keeps_base_hue():
    base = np.zeros((1, 1, 3), dtype=np.float32)
    base[..., 0] = 0.8          # red
    src = np.full((1, 1, 3), 0.2, dtype=np.float32)
    out = blend_rgb(BlendMode.LUMINANCE, base, src)
    assert out[0, 0, 0] > out[0, 0, 1]


# --- compositing --------------------------------------------------------

def test_opaque_layer_hides_the_one_below():
    doc = Document(4, 4)
    doc.layers = [RasterLayer.from_image(solid(4, 4, (1, 0, 0, 1))),
                  RasterLayer.from_image(solid(4, 4, (0, 1, 0, 1)))]
    out = doc.composite()
    assert np.allclose(out[0, 0], [0, 1, 0, 1], atol=1e-5)


def test_half_opacity_blends_evenly():
    doc = Document(4, 4)
    top = RasterLayer.from_image(solid(4, 4, (1, 1, 1, 1)))
    top.opacity = 0.5
    doc.layers = [RasterLayer.from_image(solid(4, 4, (0, 0, 0, 1))), top]
    assert np.allclose(doc.composite()[0, 0, :3], 0.5, atol=1e-5)


def test_mask_hides_the_layer_where_black():
    doc = Document(4, 4)
    top = RasterLayer.from_image(solid(4, 4, (1, 1, 1, 1)))
    mask = LayerMask.opaque(4, 4)
    mask.data[:, :2] = 0.0
    top.mask = mask
    doc.layers = [RasterLayer.from_image(solid(4, 4, (0, 0, 0, 1))), top]
    out = doc.composite()
    assert np.allclose(out[0, 0, :3], 0.0, atol=1e-5)
    assert np.allclose(out[0, 3, :3], 1.0, atol=1e-5)


def test_transparent_stack_stays_transparent():
    doc = Document(4, 4)
    doc.layers = [RasterLayer.transparent(4, 4)]
    assert doc.composite()[..., 3].max() == 0.0


def test_adjustment_layer_affects_layers_below():
    doc = Document(4, 4)
    doc.layers = [
        RasterLayer.from_image(solid(4, 4, (0.5, 0.5, 0.5, 1))),
        AdjustmentLayer(op="brightness_contrast", params={"brightness": 50}),
    ]
    assert doc.composite()[0, 0, 0] > 0.5


def test_composite_cache_invalidates_on_change():
    doc = Document(4, 4)
    layer = RasterLayer.from_image(solid(4, 4, (0, 0, 0, 1)))
    doc.layers = [layer]
    first = doc.composite()
    layer.pixels[:] = 1.0
    doc.touch()
    assert not np.allclose(first, doc.composite())


# --- selections ---------------------------------------------------------

def test_empty_selection_covers_everything():
    sel = Selection(5, 5)
    assert not sel.active
    assert sel.coverage().min() == 1.0


def test_rect_selection_bounds():
    sel = Selection(20, 20)
    sel.set_mask(rect_mask(20, 20, 4, 6, 8, 5, antialias=False))
    assert sel.bounds() == (4, 6, 8, 5)


def test_invert_twice_restores_the_selection():
    sel = Selection(10, 10)
    sel.set_mask(rect_mask(10, 10, 2, 2, 4, 4, antialias=False))
    original = sel.mask.copy()
    sel.invert()
    sel.invert()
    assert np.allclose(sel.mask, original)


def test_subtract_can_empty_a_selection():
    sel = Selection(10, 10)
    sel.set_mask(np.ones((10, 10), dtype=np.float32))
    sel.combine(np.ones((10, 10), dtype=np.float32), "Subtract")
    assert not sel.active


def test_ellipse_is_round():
    mask = ellipse_mask(21, 21, 10.5, 10.5, 10, 10)
    assert mask[10, 10] > 0.9
    assert mask[0, 0] < 0.1


def test_selection_resize_keeps_content():
    sel = Selection(10, 10)
    sel.set_mask(rect_mask(10, 10, 1, 1, 3, 3, antialias=False))
    sel.resize(20, 20)
    assert sel.mask.shape == (20, 20)
    assert sel.bounds() == (1, 1, 3, 3)


# --- history ------------------------------------------------------------

def test_pixel_patch_undo_restores_exact_bytes():
    layer = solid(10, 10, (0, 0, 0, 1))
    before = layer[2:5, 2:5].copy()
    after = np.ones_like(before)
    history = History()
    history.push(PixelPatch(layer, 2, 2, before, after))
    assert np.allclose(layer[2:5, 2:5], 1.0)
    history.undo()
    assert np.allclose(layer[2:5, 2:5], before)
    history.redo()
    assert np.allclose(layer[2:5, 2:5], 1.0)


def test_history_respects_its_limit():
    history = History(limit=3)
    for i in range(10):
        history.push(CallbackCommand(lambda: None, lambda: None, label=f"s{i}"))
    assert len(history.entries()) == 3


def test_new_command_clears_the_redo_branch():
    history = History()
    history.push(CallbackCommand(lambda: None, lambda: None, label="a"))
    history.undo()
    assert history.can_redo
    history.push(CallbackCommand(lambda: None, lambda: None, label="b"))
    assert not history.can_redo


def test_commands_with_a_merge_key_collapse():
    state = {"v": 0}
    history = History()
    for value in (1, 2, 3):
        history.push(CallbackCommand(
            lambda v=value: state.__setitem__("v", v),
            lambda: state.__setitem__("v", 0),
            label="Opacity", merge_key="opacity:1"))
    assert len(history.entries()) == 1
    assert state["v"] == 3
    history.undo()
    assert state["v"] == 0
