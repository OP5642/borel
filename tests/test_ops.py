"""Tests for adjustments, geometry, colour maths and the brush engine."""
import numpy as np
import pytest

from borel.core import pixels as px
from borel.ops import adjust, brush, color_math as cm, filters as flt, geometry as geom
from borel.ops.registry import REGISTRY


@pytest.fixture
def photo():
    """A deterministic test image with a gradient, texture and flat areas."""
    rng = np.random.default_rng(7)
    h, w = 60, 90
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    buf = np.zeros((h, w, 4), dtype=np.float32)
    buf[..., 0] = xs / w
    buf[..., 1] = ys / h
    buf[..., 2] = 0.5 + 0.3 * np.sin(xs / 7.0)
    buf[..., :3] += rng.normal(0, 0.02, (h, w, 3)).astype(np.float32)
    buf[..., :3] = np.clip(buf[..., :3], 0, 1)
    buf[..., 3] = 1.0
    return buf


# --- registry contract ---------------------------------------------------

@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_every_adjustment_honours_the_contract(name, photo):
    spec = REGISTRY[name]
    out = adjust.apply(name, photo, **spec.defaults())
    assert out.dtype == np.float32
    assert out.shape[2] == 4
    assert np.isfinite(out).all()
    assert out[..., :3].min() >= -1e-3
    assert out[..., :3].max() <= 1.0 + 1e-3


@pytest.mark.parametrize("name", sorted(REGISTRY))
def test_adjustments_never_mutate_their_input(name, photo):
    original = photo.copy()
    adjust.apply(name, photo, **REGISTRY[name].defaults())
    assert np.array_equal(photo, original), f"{name} modified its input in place"


def test_unknown_adjustment_returns_the_input(photo):
    assert adjust.apply("no_such_op", photo) is photo


def test_bad_parameters_do_not_raise(photo):
    out = adjust.apply("levels", photo, in_black=0.9, in_white=0.1)
    assert np.isfinite(out).all()


# --- specific behaviours --------------------------------------------------

def test_brightness_raises_and_lowers(photo):
    assert adjust.apply("brightness_contrast", photo, brightness=40)[..., :3].mean() \
        > photo[..., :3].mean()
    assert adjust.apply("brightness_contrast", photo, brightness=-40)[..., :3].mean() \
        < photo[..., :3].mean()


def test_zero_settings_change_nothing(photo):
    out = adjust.apply("brightness_contrast", photo, brightness=0, contrast=0)
    assert np.allclose(out, photo, atol=1e-6)


def test_negative_inverts_and_is_its_own_inverse(photo):
    once = adjust.apply("negative", photo)
    twice = adjust.apply("negative", once)
    assert np.allclose(twice[..., :3], photo[..., :3], atol=1e-6)


def test_levels_white_point_brightens(photo):
    out = adjust.apply("levels", photo, in_white=0.6)
    assert out[..., :3].mean() > photo[..., :3].mean()


def test_identity_curve_changes_nothing(photo):
    out = adjust.apply("curves", photo, rgb=((0, 0), (1, 1)))
    assert np.allclose(out, photo, atol=1e-5)


def test_curve_lut_is_monotonic():
    lut = adjust.curve_lut([(0, 0), (0.25, 0.1), (0.75, 0.9), (1, 1)])
    assert np.all(np.diff(lut) >= -1e-6)


def test_curve_lut_survives_duplicate_x():
    lut = adjust.curve_lut([(0, 0), (0.5, 0.4), (0.5, 0.6), (1, 1)])
    assert np.isfinite(lut).all()


def test_threshold_is_binary(photo):
    out = adjust.apply("threshold", photo, level=128)
    assert set(np.unique(out[..., :3]).tolist()) <= {0.0, 1.0}


def test_posterize_reduces_distinct_values(photo):
    out = adjust.apply("posterize", photo, levels=4)
    assert len(np.unique(out[..., 0])) <= 4


def test_greyscale_conversion_is_neutral(photo):
    out = adjust.apply("black_and_white", photo)
    assert np.allclose(out[..., 0], out[..., 1], atol=1e-5)
    assert np.allclose(out[..., 1], out[..., 2], atol=1e-5)


def test_saturation_down_approaches_grey(photo):
    out = adjust.apply("hsl", photo, saturation=-100)
    spread = np.abs(out[..., 0] - out[..., 2]).mean()
    assert spread < np.abs(photo[..., 0] - photo[..., 2]).mean()


def test_hue_band_leaves_other_hues_alone():
    buf = px.new_image(4, 4, (0.1, 0.1, 0.9, 1.0))       # blue
    out = adjust.apply("hsl", buf, band="Reds", hue=120)
    assert np.allclose(out, buf, atol=1e-3)


def test_white_balance_warms_and_cools():
    grey = px.new_image(4, 4, (0.5, 0.5, 0.5, 1.0))
    warm = adjust.apply("white_balance", grey, temperature=3000)
    cool = adjust.apply("white_balance", grey, temperature=10000)
    assert warm[0, 0, 0] > warm[0, 0, 2]
    assert cool[0, 0, 2] > cool[0, 0, 0]


def test_white_balance_at_d65_is_a_no_op():
    grey = px.new_image(4, 4, (0.5, 0.5, 0.5, 1.0))
    assert np.allclose(adjust.apply("white_balance", grey, temperature=6500), grey)


def test_auto_colour_balance_reduces_a_cast():
    rng = np.random.default_rng(1)
    buf = rng.random((40, 40, 4)).astype(np.float32)
    buf[..., 3] = 1.0
    buf[..., 0] = np.clip(buf[..., 0] * 1.5, 0, 1)        # red cast
    out = adjust.apply("auto_color_balance", buf)
    def imbalance(x):
        m = px.to_linear(x[..., :3]).reshape(-1, 3).mean(axis=0)
        return float(m.max() / max(m.min(), 1e-6))
    assert imbalance(out) < imbalance(buf)


def test_fill_light_lifts_shadows_more_than_highlights():
    buf = px.new_image(20, 20, (0.5, 0.5, 0.5, 1.0))
    buf[:, :10, :3] = 0.08
    buf[:, 10:, :3] = 0.92
    out = adjust.apply("fill_light_clarity", buf, fill_light=80)
    shadow_lift = out[:, :10, 0].mean() - 0.08
    highlight_lift = out[:, 10:, 0].mean() - 0.92
    assert shadow_lift > highlight_lift


def test_sharpening_increases_local_contrast(photo):
    out = adjust.apply("unsharp_mask", photo, radius=2.0, strength=200, clipping=0)
    assert flt.local_std(px.luma(out), 2).mean() > flt.local_std(px.luma(photo), 2).mean()


def test_noise_removal_reduces_variation():
    rng = np.random.default_rng(5)
    clean = px.new_image(50, 50, (0.5, 0.5, 0.5, 1.0))
    noisy = clean.copy()
    noisy[..., :3] = np.clip(
        clean[..., :3] + rng.normal(0, 0.08, (50, 50, 3)).astype(np.float32), 0, 1)
    out = adjust.apply("digital_noise_removal", noisy, luminance=90, color=90, detail=10)
    assert px.luma(out).std() < px.luma(noisy).std()


# --- colour maths ---------------------------------------------------------

def test_hsl_round_trip(photo):
    h, s, l = cm.rgb_to_hsl(photo)
    assert np.allclose(cm.hsl_to_rgb(h, s, l), photo[..., :3], atol=1e-4)


@pytest.mark.parametrize("kelvin,expected_x", [(2800, 0.45), (6500, 0.313), (9000, 0.287)])
def test_kelvin_matches_published_chromaticities(kelvin, expected_x):
    x, _ = cm.kelvin_to_xy(kelvin)
    assert abs(x - expected_x) < 0.01


def test_adaptation_to_the_same_white_is_identity():
    m = cm.adaptation_matrix(cm.D65_XY, cm.D65_XY)
    assert np.allclose(m, np.eye(3), atol=1e-4)


# --- geometry -------------------------------------------------------------

def test_resize_reports_the_requested_size(photo):
    assert geom.resize(photo, 45, 30).shape == (30, 45, 4)


def test_resize_round_trip_keeps_flat_colour():
    flat = px.new_image(40, 40, (0.3, 0.6, 0.9, 1.0))
    out = geom.resize(geom.resize(flat, 80, 80), 40, 40)
    assert np.allclose(out[5:-5, 5:-5], flat[5:-5, 5:-5], atol=2e-3)


def test_resize_leaves_no_dark_halo_at_a_transparent_edge():
    """Premultiplying before resampling is what prevents a dark fringe where a
    subject meets transparency; without it the edge pixels darken."""
    buf = px.new_image(20, 20, (0, 0, 0, 0))
    buf[5:15, 5:15] = [1.0, 0.0, 0.0, 1.0]
    out = geom.resize(buf, 40, 40)
    # Composited over white, every pixel must sit between red and white: a
    # halo would show up as something darker than the red itself.
    alpha = out[..., 3:4]
    over_white = out[..., :3] * alpha + (1.0 - alpha)
    red_luma = float(px.luma(np.array([[[1.0, 0.0, 0.0]]], dtype=np.float32))[0, 0])
    assert float(px.luma(over_white).min()) >= red_luma - 1e-3
    # Pixels that are entirely transparent carry no colour at all.
    fully_clear = out[out[..., 3] <= 0.0]
    assert fully_clear[..., :3].max(initial=0.0) == 0.0


def test_four_quarter_turns_return_to_the_start(photo):
    out = photo
    for _ in range(4):
        out = geom.rotate90(out, 1)
    assert np.array_equal(out, photo)


def test_rotation_expands_the_canvas(photo):
    out = geom.rotate(photo, 30, expand=True)
    assert out.shape[0] > photo.shape[0] and out.shape[1] > photo.shape[1]


def test_flip_twice_is_identity(photo):
    assert np.array_equal(geom.flip(geom.flip(photo, True, False), True, False), photo)


def test_crop_outside_the_image_pads_with_transparency(photo):
    out = geom.crop(photo, -10, -10, 20, 20)
    assert out.shape == (20, 20, 4)
    assert out[0, 0, 3] == 0.0


def test_canvas_resize_centres_the_image():
    buf = px.new_image(10, 10, (1, 1, 1, 1))
    out = geom.canvas_resize(buf, 20, 20, "center")
    assert out[10, 10, 3] == 1.0
    assert out[0, 0, 3] == 0.0


def test_straighten_angle_matches_the_drawn_line():
    assert abs(geom.straighten_angle(0, 0, 100, 10) - 5.71) < 0.1
    assert abs(geom.straighten_angle(0, 0, 100, -10) + 5.71) < 0.1


def test_barrel_correction_is_reversible_in_sign(photo):
    out = geom.barrel_distortion(photo, 0.0)
    assert np.allclose(out, photo)


# --- brush engine ---------------------------------------------------------

def test_stroke_opacity_caps_within_one_stroke():
    layer = px.new_image(60, 60, (0, 0, 0, 0))
    stroke = brush.Stroke(layer, brush.BrushSettings(size=20, opacity=0.4, hardness=1.0))
    stroke.move_to(30, 30)
    for _ in range(8):
        stroke.line_to(30, 30)
    brush.paint_color(stroke, (1, 1, 1, 1))
    assert abs(layer[30, 30, 3] - 0.4) < 0.01


def test_stroke_respects_the_selection():
    layer = px.new_image(40, 40, (0, 0, 0, 0))
    selection = np.zeros((40, 40), dtype=np.float32)
    selection[:, 20:] = 1.0
    stroke = brush.Stroke(layer, brush.BrushSettings(size=30, hardness=1.0), selection)
    stroke.move_to(20, 20)
    brush.paint_color(stroke, (1, 1, 1, 1))
    assert layer[20, 10, 3] == 0.0
    assert layer[20, 30, 3] > 0.5


def test_erase_removes_alpha():
    layer = px.new_image(40, 40, (1, 1, 1, 1))
    stroke = brush.Stroke(layer, brush.BrushSettings(size=20, hardness=1.0))
    stroke.move_to(20, 20)
    brush.erase(stroke)
    assert layer[20, 20, 3] < 0.01


def test_dab_spacing_is_even_along_a_line():
    layer = px.new_image(200, 40, (0, 0, 0, 0))
    stroke = brush.Stroke(layer, brush.BrushSettings(size=12, hardness=1.0, step=0.2))
    stroke.move_to(20, 20)
    for x in range(30, 181, 10):
        stroke.line_to(x, 20)
    middle = stroke.coverage[20, 25:175]
    assert middle.min() > 0.95


def test_red_eye_removal_neutralises_red():
    buf = px.new_image(10, 10, (0.85, 0.12, 0.12, 1.0))
    out = brush.remove_red_eye(buf)
    assert out[5, 5, 0] < 0.4
