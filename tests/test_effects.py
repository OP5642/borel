"""The Effect Browser: it has to show every effect actually doing something."""
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt

from borel.core import pixels as px
from borel.core.document import Document
from borel.ops import registry


@pytest.fixture
def photo():
    """Something with tone, colour and detail, so effects have work to do."""
    rng = np.random.default_rng(7)
    buf = px.new_image(240, 180, (0.5, 0.5, 0.5, 1.0))
    ys, xs = np.mgrid[0:180, 0:240]
    buf[..., 0] = xs / 240.0
    buf[..., 1] = ys / 180.0
    buf[..., 2] = 0.45
    buf[..., :3] = np.clip(buf[..., :3] + rng.normal(0, 0.05, (180, 240, 3)), 0, 1)
    return buf.astype(np.float32)


@pytest.fixture
def window(qt_app, photo):
    from borel.app import Preferences
    from borel.ui.mainwindow import MainWindow

    win = MainWindow(Preferences())
    win.add_document(Document.from_image(photo.copy()))
    yield win
    for entry in win.documents:
        entry.document.dirty = False
    win.close()
    win.deleteLater()


@pytest.fixture
def browser(window):
    from borel.ui.dialogs import EffectBrowser

    dialog = EffectBrowser(window, window.document.layers[0].pixels, parent=window)
    yield dialog
    dialog._timer.stop()
    dialog.deleteLater()


def render_all(dialog):
    while dialog._pending:
        dialog._render_next()


# --- the samples ----------------------------------------------------------

@pytest.mark.parametrize("name", sorted(registry.REGISTRY))
def test_every_effect_shows_itself_doing_something(photo, name):
    """A browser full of thumbnails identical to the original would be no use,
    so each adjustment has to declare settings that demonstrate it whenever its
    defaults leave the picture alone."""
    spec = registry.REGISTRY[name]
    small = photo[::2, ::2]
    result = registry.apply(name, small, **spec.sample_params())
    assert result is not None
    assert float(np.abs(result - small).mean()) > 1e-4, (
        f"{spec.label} looks identical to the original in the browser")


def test_sample_settings_start_from_the_defaults():
    spec = registry.get("brightness_contrast")
    values = spec.sample_params()
    assert set(values) == set(spec.defaults())


def test_an_adjustment_without_a_sample_just_uses_its_defaults():
    spec = registry.get("negative")
    assert spec.sample == {}
    assert spec.sample_params() == spec.defaults()


# --- the browser ----------------------------------------------------------

def test_there_is_a_tile_for_every_effect_plus_the_original(browser):
    assert len(browser._tiles) == len(registry.REGISTRY) + 1
    assert browser._tiles[0].label == "Original"


def test_every_thumbnail_renders(browser):
    render_all(browser)
    failed = [t.label for t in browser._tiles if not t.isEnabled()]
    assert failed == []
    for tile in browser._tiles:
        assert tile.view.pixmap() is not None
        assert not tile.view.pixmap().isNull()


def test_the_thumbnails_differ_from_the_original(browser):
    """What is on screen, not just what the maths says."""
    render_all(browser)
    original = browser._tiles[0].view.pixmap().toImage()
    same = []
    for tile in browser._tiles[1:]:
        if tile.view.pixmap().toImage() == original:
            same.append(tile.label)
    assert same == []


def test_categories_cover_the_effects(browser):
    names = [browser.categories.item(i).text()
             for i in range(browser.categories.count())]
    assert names[0] == "All"
    assert "Brightness and Contrast" in names
    assert len(names) > 5


def test_choosing_a_category_narrows_the_grid(browser):
    everything = browser.grid.count()
    browser.categories.setCurrentRow(1)
    narrowed = browser.grid.count()
    assert 0 < narrowed < everything


def test_searching_narrows_the_grid(browser):
    everything = browser.grid.count()
    browser.search.setText("noise")
    assert 0 < browser.grid.count() < everything
    browser.search.setText("")
    assert browser.grid.count() == everything


def test_a_search_that_matches_nothing_shows_nothing(browser):
    browser.search.setText("zzzznotathing")
    assert browser.grid.count() == 0


def test_apply_is_off_until_an_effect_is_picked(browser):
    assert not browser.ok_button.isEnabled()
    browser._select(browser._tiles[1])
    assert browser.ok_button.isEnabled()


def test_the_original_tile_cannot_be_applied(browser):
    browser._select(browser._tiles[0])
    assert not browser.ok_button.isEnabled()
    assert not browser.modify.isEnabled()


def test_picking_an_effect_returns_it_with_its_settings(browser):
    tile = next(t for t in browser._tiles if t.op == "brightness_contrast")
    browser._select(tile)
    browser.accept()
    op, values, modify = browser.result
    assert op == "brightness_contrast"
    assert values == registry.get("brightness_contrast").sample_params()
    assert modify is False


def test_modify_asks_for_the_effects_own_dialog(browser):
    tile = next(t for t in browser._tiles if t.op == "brightness_contrast")
    browser._select(tile)
    browser._modify()
    assert browser.result[0] == "brightness_contrast"
    assert browser.result[2] is True


def test_a_saved_preset_gets_its_own_tile(window):
    from borel.ui.dialogs import EffectBrowser

    window.save_preset("brightness_contrast", "Punchy",
                       {"brightness": 40, "contrast": 55})
    dialog = EffectBrowser(window, window.document.layers[0].pixels, parent=window)
    try:
        presets = [t for t in dialog._tiles if t.preset == "Punchy"]
        assert len(presets) == 1
        assert presets[0].params["brightness"] == 40
        assert presets[0].category == "My presets"
        assert "My presets" in [dialog.categories.item(i).text()
                                for i in range(dialog.categories.count())]
    finally:
        dialog._timer.stop()
        dialog.deleteLater()
        # Leave no trace: later tests count the tiles.
        window.presets.remove("brightness_contrast", "Punchy")
        window.presets.save()


def test_a_broken_effect_does_not_sink_the_browser(window, monkeypatch):
    from borel.ui.dialogs import EffectBrowser

    def explode(*args, **kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr("borel.ops.registry.apply", explode)
    dialog = EffectBrowser(window, window.document.layers[0].pixels, parent=window)
    try:
        render_all(dialog)
        assert all(not t.isEnabled() for t in dialog._tiles[1:])
        assert dialog._tiles[0].isEnabled()        # the original still shows
    finally:
        dialog._timer.stop()
        dialog.deleteLater()


# --- applying -------------------------------------------------------------

def test_applying_from_the_browser_changes_the_picture_and_undoes(window, monkeypatch):
    from borel.ui.dialogs import EffectBrowser

    original = window.document.layers[0].pixels.copy()

    def fake_exec(self):
        tile = next(t for t in self._tiles if t.op == "negative")
        self._select(tile)
        self.result = (tile.op, dict(tile.params), False)
        return EffectBrowser.Accepted

    monkeypatch.setattr(EffectBrowser, "exec", fake_exec)
    window.open_effect_browser()
    assert not np.array_equal(window.document.layers[0].pixels, original)
    window.history.undo()
    assert np.array_equal(window.document.layers[0].pixels, original)


def test_cancelling_the_browser_leaves_the_picture_alone(window, monkeypatch):
    from borel.ui.dialogs import EffectBrowser

    original = window.document.layers[0].pixels.copy()
    monkeypatch.setattr(EffectBrowser, "exec", lambda self: EffectBrowser.Rejected)
    window.open_effect_browser()
    assert np.array_equal(window.document.layers[0].pixels, original)


def test_the_browser_needs_a_raster_layer(window, monkeypatch):
    from borel.ui.dialogs import EffectBrowser

    opened = []
    monkeypatch.setattr(EffectBrowser, "exec",
                        lambda self: opened.append(1) or EffectBrowser.Rejected)
    window.add_vector_layer()
    window.open_effect_browser()
    assert opened == []


def test_the_browser_is_offered_only_for_raster_layers(window):
    window.refresh_actions()
    assert window.act_effects.isEnabled()
    window.add_vector_layer()
    window.refresh_actions()
    assert not window.act_effects.isEnabled()


def test_opening_an_adjustment_from_the_menu_applies_it(window, monkeypatch):
    """Covers the whole dialog path, which asked a dialog *instance* for
    QDialog.Accepted. PySide6 only offers that on the class, so every
    adjustment with settings raised AttributeError the moment it was opened."""
    from PySide6.QtWidgets import QDialog

    from borel.ui.dialogs import AdjustmentDialog

    monkeypatch.setattr(AdjustmentDialog, "exec",
                        lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(AdjustmentDialog, "result_params",
                        lambda self: {"brightness": 45, "contrast": 0})

    before = float(window.document.layers[0].pixels[..., :3].mean())
    window.run_adjustment("brightness_contrast")
    assert float(window.document.layers[0].pixels[..., :3].mean()) > before


def test_cancelling_an_adjustment_dialog_leaves_the_picture_alone(window, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from borel.ui.dialogs import AdjustmentDialog

    monkeypatch.setattr(AdjustmentDialog, "exec",
                        lambda self: QDialog.DialogCode.Rejected)
    original = window.document.layers[0].pixels.copy()
    window.run_adjustment("brightness_contrast")
    assert np.array_equal(window.document.layers[0].pixels, original)
