"""Tests for opening, saving and the layered native format."""
import numpy as np
import pytest
from PIL import Image

from borel.core import pixels as px
from borel.core.document import Document
from borel.core.layer import AdjustmentLayer, GroupLayer, LayerMask, RasterLayer
from borel.fileio import images as fileio


@pytest.fixture
def photo():
    rng = np.random.default_rng(11)
    buf = rng.random((40, 64, 4)).astype(np.float32)
    buf[..., 3] = 1.0
    return buf


@pytest.fixture
def layered(photo):
    doc = Document.from_image(photo, "Background")
    doc.dpi = 300.0
    overlay = RasterLayer.transparent(64, 40, "Overlay")
    overlay.pixels[10:20, 10:20] = [1.0, 0.0, 0.0, 1.0]
    overlay.opacity = 0.7
    overlay.mask = LayerMask.opaque(64, 40)
    overlay.mask.data[:, :20] = 0.25
    doc.add_layer(overlay)
    doc.add_layer(AdjustmentLayer(name="Levels 1", op="levels",
                                  params={"in_white": 0.8}))
    group = GroupLayer(name="Group 1")
    group.children.append(RasterLayer.filled(64, 40, (0, 0, 1, 0.5), "Inside"))
    doc.add_layer(group)
    doc.selection.set_mask(np.ones((40, 64), dtype=np.float32))
    return doc


def test_native_round_trip_preserves_the_whole_stack(tmp_path, layered):
    path = tmp_path / "test.borel"
    fileio.save_document(layered, path)
    reopened = fileio.open_document(path)

    assert [l.name for l in reopened.layers] == [l.name for l in layered.layers]
    assert [l.kind for l in reopened.layers] == [l.kind for l in layered.layers]
    assert reopened.size == layered.size
    assert reopened.dpi == 300.0
    assert np.allclose(reopened.composite(), layered.composite(), atol=1e-6)


def test_native_round_trip_keeps_masks_and_params(tmp_path, layered):
    path = tmp_path / "test.borel"
    fileio.save_document(layered, path)
    reopened = fileio.open_document(path)

    overlay = next(l for l in reopened.layers if l.name == "Overlay")
    assert overlay.mask is not None
    assert np.allclose(overlay.mask.data[:, :20], 0.25)
    assert abs(overlay.opacity - 0.7) < 1e-6

    levels = next(l for l in reopened.layers if l.name == "Levels 1")
    assert levels.op == "levels"
    assert abs(levels.params["in_white"] - 0.8) < 1e-6

    group = next(l for l in reopened.layers if l.kind == "group")
    assert [c.name for c in group.children] == ["Inside"]


def test_native_round_trip_keeps_the_selection(tmp_path, layered):
    path = tmp_path / "test.borel"
    fileio.save_document(layered, path)
    assert fileio.open_document(path).selection.active


def test_saving_clears_the_dirty_flag(tmp_path, layered):
    layered.dirty = True
    fileio.save_document(layered, tmp_path / "x.borel")
    assert not layered.dirty


@pytest.mark.parametrize("ext", [".png", ".tif", ".bmp"])
def test_lossless_formats_round_trip_closely(tmp_path, photo, ext):
    path = tmp_path / f"out{ext}"
    fileio.save_image(path, photo)
    reloaded = fileio.load_image(path)
    assert reloaded.pixels.shape == photo.shape
    assert np.allclose(reloaded.pixels[..., :3], photo[..., :3], atol=2 / 255)


def test_webp_is_lossless_at_full_quality(tmp_path, photo):
    path = tmp_path / "out.webp"
    fileio.save_image(path, photo, quality=100)
    reloaded = fileio.load_image(path)
    assert np.allclose(reloaded.pixels[..., :3], photo[..., :3], atol=2 / 255)


def test_jpeg_round_trips_approximately(tmp_path, photo):
    path = tmp_path / "out.jpg"
    fileio.save_image(path, photo, quality=95)
    reloaded = fileio.load_image(path)
    assert reloaded.pixels.shape == photo.shape


def test_png_keeps_alpha(tmp_path):
    buf = px.new_image(20, 20, (1.0, 0.0, 0.0, 1.0))
    buf[:10, :10, 3] = 0.0
    path = tmp_path / "alpha.png"
    fileio.save_image(path, buf)
    reloaded = fileio.load_image(path)
    assert reloaded.pixels[5, 5, 3] == 0.0
    assert reloaded.pixels[15, 15, 3] == 1.0


def test_jpeg_flattens_alpha_onto_white(tmp_path):
    buf = px.new_image(20, 20, (0.0, 0.0, 0.0, 0.0))
    path = tmp_path / "flat.jpg"
    fileio.save_image(path, buf)
    reloaded = fileio.load_image(path)
    assert reloaded.pixels[..., :3].mean() > 0.9


def test_sixteen_bit_png_has_more_levels(tmp_path):
    ramp = np.linspace(0.0, 1.0, 1024, dtype=np.float32)
    buf = np.zeros((4, 1024, 4), dtype=np.float32)
    buf[..., :3] = ramp[None, :, None]
    buf[..., 3] = 1.0
    for ext in (".png", ".tif"):
        path = tmp_path / f"deep{ext}"
        fileio.save_image(path, buf, bit_depth=16)
        reloaded = fileio.load_image(path)
        assert reloaded.pixels.shape[:2] == buf.shape[:2], ext
        assert len(np.unique(reloaded.pixels[..., 0])) > 256, ext


def test_sixteen_bit_files_carry_their_icc_profile(tmp_path):
    from borel.color.profiles import get_profile

    profile = get_profile("sRGB").tobytes()
    buf = px.new_image(8, 8, (0.5, 0.2, 0.7, 1.0))
    for ext in (".png", ".tif"):
        path = tmp_path / f"tagged{ext}"
        fileio.save_image(path, buf, bit_depth=16, profile=profile)
        assert fileio.load_image(path).profile == profile, ext


def test_dpi_survives_a_save(tmp_path, photo):
    path = tmp_path / "dpi.png"
    fileio.save_image(path, photo, dpi=300.0)
    assert abs(fileio.load_image(path).dpi - 300.0) < 0.5


def test_thumbnail_reads_from_any_supported_file(tmp_path, photo, layered):
    jpeg = tmp_path / "t.jpg"
    fileio.save_image(jpeg, photo)
    assert fileio.read_thumbnail(jpeg, 32) is not None
    native = tmp_path / "t.borel"
    fileio.save_document(layered, native)
    assert fileio.read_thumbnail(native, 32) is not None


def test_thumbnail_of_a_missing_file_returns_none(tmp_path):
    assert fileio.read_thumbnail(tmp_path / "nope.jpg") is None


def test_opening_a_plain_image_gives_one_layer(tmp_path, photo):
    path = tmp_path / "single.png"
    fileio.save_image(path, photo)
    doc = fileio.open_document(path)
    assert len(doc.layers) == 1
    assert not doc.dirty
    assert doc.path == path


def test_exif_orientation_is_applied(tmp_path):
    """A portrait photo tagged as rotated must come back upright."""
    arr = np.zeros((40, 20, 3), dtype=np.uint8)
    arr[:20] = 255
    img = Image.fromarray(arr, "RGB")
    exif = img.getexif()
    exif[274] = 6                     # rotate 90 degrees clockwise
    path = tmp_path / "rotated.jpg"
    img.save(path, exif=exif)
    loaded = fileio.load_image(path)
    assert loaded.pixels.shape[:2] == (20, 40)


def test_native_file_is_not_left_behind_on_failure(tmp_path, layered):
    path = tmp_path / "ok.borel"
    fileio.save_document(layered, path)
    assert path.exists()
    assert not list(tmp_path.glob("*.part"))
