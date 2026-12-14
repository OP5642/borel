"""Undo must restore pixels exactly, even across a change of image size.

A geometric operation replaces each layer's pixel array.  If it hands back a
different array object on undo, every earlier pixel edit in the history is left
pointing at an orphaned buffer and silently stops working, so these tests pin
down object identity as well as values.
"""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from borel.core import pixels as px
from borel.core.document import Document
from borel.core.layer import LayerMask, RasterLayer


@pytest.fixture
def window(qt_app):
    from borel.app import Preferences
    from borel.ui.mainwindow import MainWindow

    win = MainWindow(Preferences())
    doc = Document.from_image(px.new_image(40, 30, (0.25, 0.25, 0.25, 1.0)))
    win.add_document(doc)
    yield win
    # Mark everything saved, or closing would ask whether to save and block.
    for entry in win.documents:
        entry.document.dirty = False
    win.close()
    win.deleteLater()


def mean_red(win):
    return float(win.document.layers[0].pixels[..., 0].mean())


def test_undo_after_crop_restores_an_earlier_adjustment(window):
    from borel.ops import registry

    original = mean_red(window)
    window._apply_adjustment_to_layer(registry.get("brightness_contrast"),
                                      window.document.layers[0], {"brightness": 60})
    brightened = mean_red(window)
    assert brightened > original

    window.crop_document(5, 5, 20, 15)
    assert window.document.size == (20, 15)

    window.undo()
    assert window.document.size == (40, 30)
    assert mean_red(window) == pytest.approx(brightened, abs=1e-5)

    window.undo()
    assert mean_red(window) == pytest.approx(original, abs=1e-5), \
        "undoing past a crop must restore the pre-adjustment pixels"


def test_geometry_undo_keeps_the_same_array_object(window):
    """Earlier history entries hold a reference to this exact array."""
    before = window.document.layers[0].pixels
    window.rotate_90(1)
    window.undo()
    assert window.document.layers[0].pixels is before


def test_redo_is_stable_across_repeated_cycles(window):
    from borel.ops import registry

    window._apply_adjustment_to_layer(registry.get("brightness_contrast"),
                                      window.document.layers[0], {"brightness": 40})
    expected = mean_red(window)
    window.crop_document(2, 2, 30, 20)
    cropped_mean = mean_red(window)

    for _ in range(3):
        window.undo()
        assert window.document.size == (40, 30)
        assert mean_red(window) == pytest.approx(expected, abs=1e-5)
        window.redo()
        assert window.document.size == (30, 20)
        assert mean_red(window) == pytest.approx(cropped_mean, abs=1e-5)


def test_undo_restores_size_and_selection_together(window):
    from borel.core.selection import SelectionMode, rect_mask

    mask = rect_mask(40, 30, 4, 4, 10, 10, antialias=False)
    window.run_selection_change(
        lambda s: s.combine(mask, SelectionMode.REPLACE), "Select")
    assert window.document.selection.bounds() == (4, 4, 10, 10)

    window.rotate_90(1)
    assert window.document.size == (30, 40)

    window.undo()
    assert window.document.size == (40, 30)
    assert window.document.selection.bounds() == (4, 4, 10, 10)


def test_masks_survive_a_resize_and_its_undo(window):
    doc = window.document
    layer = doc.layers[0]
    layer.mask = LayerMask.opaque(40, 30)
    layer.mask.data[:, :20] = 0.0
    mask_before = layer.mask.data

    window._replace_all_layers(
        lambda buf: __import__("borel.ops.geometry", fromlist=["geometry"]).resize(buf, 80, 60),
        "Resize", new_size=(80, 60))
    assert doc.layers[0].mask.data.shape == (60, 80)

    window.undo()
    assert doc.layers[0].mask.data is mask_before
    assert doc.layers[0].mask.data.shape == (30, 40)


def test_a_brush_stroke_still_undoes_after_a_crop(window):
    from borel.ops import brush

    doc = window.document
    window.add_raster_layer()
    layer = doc.active_layer
    stroke = brush.Stroke(layer.pixels, brush.BrushSettings(size=10, hardness=1.0))
    stroke.move_to(20, 15)
    region = brush.paint_color(stroke, (1.0, 0.0, 0.0, 1.0))
    x0, y0, x1, y1 = region
    from borel.core.history import PixelPatch
    window.history.push(
        PixelPatch(layer.pixels, x0, y0, stroke.original[y0:y1, x0:x1].copy(),
                   layer.pixels[y0:y1, x0:x1].copy(), label="Paint"),
        run=False)
    assert layer.pixels[15, 20, 3] > 0.5

    window.crop_document(0, 0, 30, 20)
    window.undo()        # the crop
    window.undo()        # the stroke
    assert doc.active_layer.pixels[15, 20, 3] == pytest.approx(0.0, abs=1e-6), \
        "the stroke must undo even though a crop replaced the array in between"
