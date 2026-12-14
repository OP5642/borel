"""Tonal and colour adjustments (the Adjust menu).

Each function takes float32 RGBA in the gamma-encoded working space and
returns a new buffer.  Operations whose maths only holds in linear light say
so and convert explicitly.
"""
from __future__ import annotations

import numpy as np
from scipy.interpolate import PchipInterpolator

from ..core import pixels as px
from . import color_math as cm
from . import filters as flt
from .registry import Param, adjustment, apply, get  # noqa: F401  (re-exported)

LUT_SIZE = 1024
_LUT_X = np.linspace(0.0, 1.0, LUT_SIZE, dtype=np.float32)


def _apply_lut(channel: np.ndarray, lut: np.ndarray) -> np.ndarray:
    """Map 0..1 data through a 1-D lookup table, extrapolating flat."""
    idx = np.clip(channel, 0.0, 1.0) * (LUT_SIZE - 1)
    lo = np.floor(idx).astype(np.int32)
    hi = np.minimum(lo + 1, LUT_SIZE - 1)
    frac = (idx - lo).astype(np.float32)
    return (lut[lo] * (1.0 - frac) + lut[hi] * frac).astype(np.float32)


# ---------------------------------------------------------------- basics

@adjustment(
    "brightness_contrast", "Brightness/Contrast",
    menu=("Adjust", "Brightness and Contrast", "Brightness/Contrast"),
    params=[
        Param("brightness", "Brightness", "int", 0, -100, 100),
        Param("contrast", "Contrast", "int", 0, -100, 100),
    ],
    hint="Shifts overall exposure and pivots contrast around middle grey.",
    sample={"brightness": 25, "contrast": 30}
)
def brightness_contrast(buf, brightness=0, contrast=0):
    rgb = buf[..., :3]
    if brightness:
        # Treated as an exposure shift in linear light, so highlights roll off
        # instead of clipping flat the way an additive offset would.
        lin = px.to_linear(rgb)
        lin = lin * float(2.0 ** (brightness / 100.0))
        rgb = px.from_linear(lin)
    if contrast:
        c = float(contrast) / 100.0
        slope = (1.0 + c) if c >= 0 else (1.0 / (1.0 - c))
        rgb = (rgb - 0.5) * slope + 0.5
    return cm.with_alpha(np.clip(rgb, 0.0, 1.0), buf)


@adjustment(
    "gamma", "Gamma Correction",
    menu=("Adjust", "Brightness and Contrast", "Gamma Correction"),
    params=[
        Param("red", "Red", "float", 1.0, 0.1, 5.0, 0.01, 2),
        Param("green", "Green", "float", 1.0, 0.1, 5.0, 0.01, 2),
        Param("blue", "Blue", "float", 1.0, 0.1, 5.0, 0.01, 2),
        Param("link", "Link channels", "bool", True),
    ],
    sample={"red": 0.7, "green": 0.7, "blue": 0.7}
)
def gamma(buf, red=1.0, green=1.0, blue=1.0, link=True):
    if link:
        green = blue = red
    out = buf.copy()
    for i, g in enumerate((red, green, blue)):
        if abs(g - 1.0) > 1e-4:
            out[..., i] = np.power(np.clip(out[..., i], 0.0, 1.0), 1.0 / max(g, 1e-3))
    return out


@adjustment(
    "levels", "Levels",
    menu=("Adjust", "Brightness and Contrast", "Levels"),
    dialog="LevelsDialog",
    params=[
        Param("channel", "Channel", "choice", "RGB", choices=("RGB", "Red", "Green", "Blue")),
        Param("in_black", "Input black", "float", 0.0, 0.0, 1.0, 0.001, 3),
        Param("in_gamma", "Input gamma", "float", 1.0, 0.1, 9.99, 0.01, 2),
        Param("in_white", "Input white", "float", 1.0, 0.0, 1.0, 0.001, 3),
        Param("out_black", "Output black", "float", 0.0, 0.0, 1.0, 0.001, 3),
        Param("out_white", "Output white", "float", 1.0, 0.0, 1.0, 0.001, 3),
    ],
    hint="Remaps the black point, white point and midtone gamma.",
    sample={"in_black": 0.06, "in_gamma": 1.3, "in_white": 0.93}
)
def levels(buf, channel="RGB", in_black=0.0, in_gamma=1.0, in_white=1.0,
           out_black=0.0, out_white=1.0):
    span = max(float(in_white) - float(in_black), 1e-5)
    lut = np.clip((_LUT_X - float(in_black)) / span, 0.0, 1.0)
    if abs(in_gamma - 1.0) > 1e-4:
        lut = np.power(lut, 1.0 / max(float(in_gamma), 1e-3))
    lut = (lut * (float(out_white) - float(out_black)) + float(out_black)).astype(np.float32)

    out = buf.copy()
    channels = (0, 1, 2) if channel == "RGB" else ({"Red": 0, "Green": 1, "Blue": 2}[channel],)
    for c in channels:
        out[..., c] = _apply_lut(out[..., c], lut)
    return out


def curve_lut(points, strength: float = 1.0) -> np.ndarray:
    """Build a monotone LUT from control points [(x, y), ...] in 0..1.

    PCHIP interpolation keeps the curve from overshooting between points, so
    dragging one node never introduces a reversal elsewhere.
    """
    pts = sorted((float(x), float(y)) for x, y in points)
    if len(pts) < 2:
        return _LUT_X.copy()
    xs = np.array([p[0] for p in pts], dtype=np.float64)
    ys = np.array([p[1] for p in pts], dtype=np.float64)
    # Deduplicate x values, which a dragged node can briefly produce.
    keep = np.concatenate([[True], np.diff(xs) > 1e-6])
    xs, ys = xs[keep], ys[keep]
    if xs.size < 2:
        return _LUT_X.copy()
    if xs.size == 2:
        lut = np.interp(_LUT_X, xs, ys)
    else:
        lut = PchipInterpolator(xs, ys, extrapolate=True)(_LUT_X)
    lut = np.clip(lut, 0.0, 1.0).astype(np.float32)
    if strength < 1.0:
        lut = _LUT_X + (lut - _LUT_X) * float(strength)
    return lut.astype(np.float32)


@adjustment(
    "curves", "Curves",
    menu=("Adjust", "Brightness and Contrast", "Curves"),
    dialog="CurvesDialog",
    params=[
        Param("rgb", "RGB", "points", ((0.0, 0.0), (1.0, 1.0))),
        Param("red", "Red", "points", ((0.0, 0.0), (1.0, 1.0))),
        Param("green", "Green", "points", ((0.0, 0.0), (1.0, 1.0))),
        Param("blue", "Blue", "points", ((0.0, 0.0), (1.0, 1.0))),
        Param("strength", "Strength", "int", 100, 0, 100, suffix="%"),
    ],
    hint="Freeform tone mapping, per channel or on all three together.",
    sample={"rgb": ((0.0, 0.0), (0.25, 0.16), (0.75, 0.84), (1.0, 1.0))},
)
def curves(buf, rgb=((0, 0), (1, 1)), red=((0, 0), (1, 1)), green=((0, 0), (1, 1)),
           blue=((0, 0), (1, 1)), strength=100):
    s = float(strength) / 100.0
    out = buf.copy()
    composite = curve_lut(rgb, s)
    if not np.allclose(composite, _LUT_X, atol=1e-4):
        for c in range(3):
            out[..., c] = _apply_lut(out[..., c], composite)
    for c, pts in enumerate((red, green, blue)):
        lut = curve_lut(pts, s)
        if not np.allclose(lut, _LUT_X, atol=1e-4):
            out[..., c] = _apply_lut(out[..., c], lut)
    return out


@adjustment(
    "highlight_midtone_shadow", "Highlight/Midtone/Shadow",
    menu=("Adjust", "Brightness and Contrast", "Highlight/Midtone/Shadow"),
    params=[
        Param("shadow", "Shadow", "int", 0, -100, 100),
        Param("midtone", "Midtone", "int", 0, -100, 100),
        Param("highlight", "Highlight", "int", 0, -100, 100),
    ],
    hint="Three-zone tonal control with overlapping, feathered zones.",
    sample={"shadow": 30, "midtone": 10, "highlight": -25}
)
def highlight_midtone_shadow(buf, shadow=0, midtone=0, highlight=0):
    if not (shadow or midtone or highlight):
        return buf.copy()
    y = px.luma(buf)
    w_sh = cm.smoothstep(0.55, 0.0, y)
    w_hi = cm.smoothstep(0.45, 1.0, y)
    w_mid = np.clip(1.0 - w_sh - w_hi, 0.0, 1.0)

    gain = np.ones_like(y)
    for amount, weight in ((shadow, w_sh), (midtone, w_mid), (highlight, w_hi)):
        if amount:
            gain = gain * (1.0 + weight * (float(amount) / 100.0))
    target = np.clip(y * gain, 0.0, 1.0)
    return np.clip(cm.rescale_luminance(buf, target, y), 0.0, 1.0)


@adjustment(
    "threshold", "Threshold",
    menu=("Adjust", "Brightness and Contrast", "Threshold"),
    params=[Param("level", "Threshold", "int", 128, 0, 255)],
)
def threshold(buf, level=128):
    y = px.luma(buf)
    on = (y >= float(level) / 255.0).astype(np.float32)
    return cm.with_alpha(np.repeat(on[..., None], 3, axis=2), buf)


# ----------------------------------------------------- histogram helpers

def _histogram_lut_stretch(y: np.ndarray, clip_percent: float) -> np.ndarray:
    lo = np.percentile(y, clip_percent)
    hi = np.percentile(y, 100.0 - clip_percent)
    if hi - lo < 1e-4:
        return _LUT_X.copy()
    return np.clip((_LUT_X - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


@adjustment(
    "histogram_stretch", "Histogram Stretch",
    menu=("Adjust", "Brightness and Contrast", "Histogram Stretch"),
    params=[Param("clip", "Clip", "float", 0.1, 0.0, 5.0, 0.1, 2, suffix="%")],
    hint="Pulls the darkest and brightest pixels out to full black and white.",
)
def histogram_stretch(buf, clip=0.1):
    lut = _histogram_lut_stretch(px.luma(buf), float(clip))
    out = buf.copy()
    for c in range(3):
        out[..., c] = _apply_lut(out[..., c], lut)
    return out


@adjustment(
    "histogram_equalize", "Histogram Equalize",
    menu=("Adjust", "Brightness and Contrast", "Histogram Equalize"),
    params=[Param("strength", "Strength", "int", 100, 0, 100, suffix="%")],
    hint="Flattens the tonal distribution so every brightness is equally common.",
)
def histogram_equalize(buf, strength=100):
    y = px.luma(buf)
    hist, edges = np.histogram(y, bins=LUT_SIZE, range=(0.0, 1.0))
    cdf = np.cumsum(hist).astype(np.float32)
    if cdf[-1] <= 0:
        return buf.copy()
    cdf /= cdf[-1]
    s = float(strength) / 100.0
    lut = (_LUT_X + (cdf - _LUT_X) * s).astype(np.float32)
    new_y = _apply_lut(y, lut)
    return np.clip(cm.rescale_luminance(buf, new_y, y), 0.0, 1.0)


# ------------------------------------------------------------ photo fix

@adjustment(
    "fill_light_clarity", "Fill Light/Clarity",
    menu=("Adjust", "Brightness and Contrast", "Fill Light/Clarity"),
    params=[
        Param("fill_light", "Fill light", "int", 0, 0, 100,
              hint="Opens up shadows without touching the highlights."),
        Param("clarity", "Clarity", "int", 0, -100, 100,
              hint="Local contrast in the midtones; negative softens."),
    ],
    hint="Shadow recovery and local contrast, the two staples of raw-style editing.",
    sample={"fill_light": 40, "clarity": 35}
)
def fill_light_clarity(buf, fill_light=0, clarity=0):
    out = buf
    if fill_light:
        amount = float(fill_light) / 100.0
        lin = px.to_linear(out[..., :3])
        y = px.luminance_linear(out)
        # Shadow weighting from a blurred luminance, so the lift follows
        # regions rather than individual pixels and avoids halos.
        guide = flt.gaussian_grey(y, max(out.shape[1], out.shape[0]) / 400.0)
        weight = np.power(1.0 - cm.smoothstep(0.0, 0.5, guide), 1.5)
        lifted = np.power(np.maximum(lin, 0.0), 1.0 / (1.0 + 1.8 * amount))
        lin = lin + (lifted - lin) * weight[..., None]
        out = cm.with_alpha(px.from_linear(lin), buf)
    if clarity:
        amount = float(clarity) / 100.0
        y = px.luma(out)
        radius = max(3.0, min(out.shape[0], out.shape[1]) / 100.0)
        base = flt.guided_grey(y, y, radius=int(radius), eps=0.01)
        detail = y - base
        # Protect the ends of the range, where local contrast just clips.
        midtone = 1.0 - np.abs(y - 0.5) * 2.0
        new_y = np.clip(y + detail * amount * 1.6 * np.clip(midtone, 0.0, 1.0), 0.0, 1.0)
        out = np.clip(cm.rescale_luminance(out, new_y, y), 0.0, 1.0)
    return out if out is not buf else buf.copy()


@adjustment(
    "local_tone_mapping", "Local Tone Mapping",
    menu=("Adjust", "Brightness and Contrast", "Local Tone Mapping"),
    params=[
        Param("strength", "Strength", "int", 25, 0, 100),
        Param("detail", "Detail", "int", 20, 0, 100),
    ],
    hint="Compresses global contrast while keeping local detail, for high "
         "dynamic range scenes.",
)
def local_tone_mapping(buf, strength=25, detail=20):
    if strength <= 0 and detail <= 0:
        return buf.copy()
    s = float(strength) / 100.0
    d = float(detail) / 100.0
    y = np.maximum(px.luminance_linear(buf), 1e-5)
    log_y = np.log(y)
    radius = max(4, int(min(buf.shape[0], buf.shape[1]) / 50))
    base = flt.guided_grey(log_y, log_y, radius=radius, eps=0.04)
    detail_layer = log_y - base
    anchor = float(np.mean(base))
    compressed = anchor + (base - anchor) * (1.0 - 0.6 * s)
    new_log = compressed + detail_layer * (1.0 + 1.2 * d)
    new_y = np.exp(new_log)

    lin = px.to_linear(buf[..., :3])
    gain = (new_y / y)[..., None]
    out = px.from_linear(np.clip(lin * gain, 0.0, 1.0))
    return cm.with_alpha(out, buf)


@adjustment(
    "fill_flash", "Fill Flash",
    menu=("Adjust", "Photo Fix", "Fill Flash"),
    params=[Param("strength", "Strength", "int", 30, 0, 100)],
    hint="Brightens an underexposed subject, as a flash would have.",
)
def fill_flash(buf, strength=30):
    return fill_light_clarity(buf, fill_light=strength, clarity=0)


@adjustment(
    "backlighting", "Backlighting",
    menu=("Adjust", "Photo Fix", "Backlighting"),
    params=[Param("strength", "Strength", "int", 30, 0, 100)],
    hint="Recovers blown-out highlights in a backlit scene.",
)
def backlighting(buf, strength=30):
    if strength <= 0:
        return buf.copy()
    amount = float(strength) / 100.0
    lin = px.to_linear(buf[..., :3])
    y = px.luminance_linear(buf)
    guide = flt.gaussian_grey(y, max(buf.shape[1], buf.shape[0]) / 400.0)
    weight = np.power(cm.smoothstep(0.35, 1.0, guide), 1.3)
    pulled = np.power(np.maximum(lin, 0.0), 1.0 + 1.4 * amount)
    lin = lin + (pulled - lin) * weight[..., None]
    return cm.with_alpha(px.from_linear(lin), buf)


# --------------------------------------------------------------- colour

@adjustment(
    "white_balance", "White Balance",
    menu=("Adjust", "Color", "White Balance"),
    params=[
        Param("temperature", "Temperature", "int", 6500, 2000, 12000, 50, suffix=" K",
              hint="Higher is warmer. 6500 K leaves the image unchanged."),
        Param("tint", "Tint", "int", 0, -100, 100,
              hint="Green at the low end, magenta at the high end."),
        Param("strength", "Strength", "int", 100, 0, 100, suffix="%"),
    ],
    hint="Neutralises a colour cast by adapting the image's white point.",
    sample={"temperature": 4600, "tint": 5}
)
def white_balance(buf, temperature=6500, tint=0, strength=100):
    if (temperature == 6500 and tint == 0) or strength <= 0:
        return buf.copy()
    x, y = cm.kelvin_to_xy(temperature)
    y = y - float(tint) / 100.0 * 0.05       # green/magenta across the locus
    m = cm.normalise_white(cm.adaptation_matrix(cm.D65_XY, (x, y)))
    lin = px.to_linear(buf[..., :3])
    adapted = cm.apply_matrix_linear(lin, m)
    s = float(strength) / 100.0
    out = px.from_linear(np.clip(lin + (adapted - lin) * s, 0.0, 1.0))
    return cm.with_alpha(out, buf)


@adjustment(
    "auto_color_balance", "Automatic Color Balance",
    menu=("Adjust", "Color", "Automatic Color Balance"),
    params=[Param("strength", "Strength", "int", 100, 0, 100, suffix="%")],
    hint="Estimates the cast from the image itself and removes it.",
)
def auto_color_balance(buf, strength=100):
    if strength <= 0:
        return buf.copy()
    lin = px.to_linear(buf[..., :3])
    # Grey-edge estimation: averaging gradients is far more robust than
    # averaging pixels, which a large block of colour would skew.
    gy, gx = np.gradient(lin, axis=(0, 1))
    grad = np.sqrt(gx * gx + gy * gy).reshape(-1, 3)
    est = np.power(np.mean(np.power(grad + 1e-6, 6.0), axis=0), 1.0 / 6.0)
    if not np.all(np.isfinite(est)) or est.min() <= 1e-8:
        est = lin.reshape(-1, 3).mean(axis=0)
    if est.min() <= 1e-8:
        return buf.copy()
    gain = float(est.mean()) / est
    gain = gain / float(np.array([0.2126, 0.7152, 0.0722]) @ gain)
    s = float(strength) / 100.0
    gain = 1.0 + (gain - 1.0) * s
    out = px.from_linear(np.clip(lin * gain.astype(np.float32), 0.0, 1.0))
    return cm.with_alpha(out, buf)


@adjustment(
    "color_balance", "Color Balance",
    menu=("Adjust", "Color", "Color Balance"),
    params=[
        Param("zone", "Tonal range", "choice", "Midtones",
              choices=("Shadows", "Midtones", "Highlights")),
        Param("cyan_red", "Cyan / Red", "int", 0, -100, 100),
        Param("magenta_green", "Magenta / Green", "int", 0, -100, 100),
        Param("yellow_blue", "Yellow / Blue", "int", 0, -100, 100),
        Param("preserve_luminance", "Preserve luminance", "bool", True),
    ],
    sample={"yellow_blue": -35, "cyan_red": 20}
)
def color_balance(buf, zone="Midtones", cyan_red=0, magenta_green=0, yellow_blue=0,
                  preserve_luminance=True):
    if not (cyan_red or magenta_green or yellow_blue):
        return buf.copy()
    y = px.luma(buf)
    if zone == "Shadows":
        weight = cm.smoothstep(0.6, 0.0, y)
    elif zone == "Highlights":
        weight = cm.smoothstep(0.4, 1.0, y)
    else:
        weight = 1.0 - np.abs(y - 0.5) * 2.0
        weight = np.clip(weight, 0.0, 1.0)

    shift = np.array([cyan_red, magenta_green, yellow_blue], dtype=np.float32) / 100.0 * 0.3
    rgb = buf[..., :3] + weight[..., None] * shift
    rgb = np.clip(rgb, 0.0, 1.0)
    if preserve_luminance:
        rgb = np.clip(cm.rescale_luminance(rgb, y), 0.0, 1.0)
    return cm.with_alpha(rgb, buf)


@adjustment(
    "red_green_blue", "Red/Green/Blue",
    menu=("Adjust", "Color", "Red/Green/Blue"),
    params=[
        Param("red", "Red", "int", 0, -100, 100, suffix="%"),
        Param("green", "Green", "int", 0, -100, 100, suffix="%"),
        Param("blue", "Blue", "int", 0, -100, 100, suffix="%"),
    ],
    sample={"red": 25, "green": 0, "blue": -20}
)
def red_green_blue(buf, red=0, green=0, blue=0):
    out = buf.copy()
    for i, v in enumerate((red, green, blue)):
        if v:
            out[..., i] = np.clip(out[..., i] * (1.0 + float(v) / 100.0), 0.0, 1.0)
    return out


@adjustment(
    "channel_mixer", "Channel Mixer",
    menu=("Adjust", "Color", "Channel Mixer"),
    dialog="ChannelMixerDialog",
    params=[
        Param("output", "Output channel", "choice", "Red",
              choices=("Red", "Green", "Blue", "Grey")),
        Param("red", "Red", "int", 100, -200, 200, suffix="%"),
        Param("green", "Green", "int", 0, -200, 200, suffix="%"),
        Param("blue", "Blue", "int", 0, -200, 200, suffix="%"),
        Param("constant", "Constant", "int", 0, -100, 100, suffix="%"),
        Param("monochrome", "Monochrome", "bool", False),
    ],
    sample={"monochrome": True, "red": 60, "green": 50, "blue": -10}
)
def channel_mixer(buf, output="Red", red=100, green=0, blue=0, constant=0,
                  monochrome=False):
    w = np.array([red, green, blue], dtype=np.float32) / 100.0
    mixed = (buf[..., :3] * w).sum(axis=-1) + float(constant) / 100.0
    mixed = np.clip(mixed, 0.0, 1.0)
    if monochrome or output == "Grey":
        return cm.with_alpha(np.repeat(mixed[..., None], 3, axis=2), buf)
    out = buf.copy()
    out[..., {"Red": 0, "Green": 1, "Blue": 2}[output]] = mixed
    return out


@adjustment(
    "hsl", "Hue/Saturation/Lightness",
    menu=("Adjust", "Hue and Saturation", "Hue/Saturation/Lightness"),
    dialog="HslDialog",
    params=[
        Param("band", "Edit", "choice", "Master",
              choices=("Master", "Reds", "Yellows", "Greens", "Cyans", "Blues", "Magentas")),
        Param("hue", "Hue", "int", 0, -180, 180, suffix="°"),
        Param("saturation", "Saturation", "int", 0, -100, 100),
        Param("lightness", "Lightness", "int", 0, -100, 100),
        Param("colorize", "Colorize", "bool", False),
    ],
    hint="Shifts hue, saturation and lightness, optionally only within one "
         "band of colours.",
    sample={"saturation": 45, "hue": 10}
)
def hsl(buf, band="Master", hue=0, saturation=0, lightness=0, colorize=False):
    if not (hue or saturation or lightness or colorize):
        return buf.copy()
    h, s, l = cm.rgb_to_hsl(buf)

    if colorize:
        h = np.full_like(h, float(hue) % 360.0)
        s = np.full_like(s, np.clip((float(saturation) + 100.0) / 200.0, 0.0, 1.0))
        if lightness:
            l = np.clip(l * (1.0 + float(lightness) / 100.0), 0.0, 1.0)
        return cm.with_alpha(cm.hsl_to_rgb(h, s, l), buf)

    weight = _band_weight(h, s, band)
    if hue:
        h = h + float(hue) * weight
    if saturation:
        factor = 1.0 + float(saturation) / 100.0
        s = np.clip(s * (1.0 + (factor - 1.0) * weight), 0.0, 1.0)
    if lightness:
        v = float(lightness) / 100.0
        if v > 0:
            l = l + (1.0 - l) * v * weight
        else:
            l = l * (1.0 + v * weight)
        l = np.clip(l, 0.0, 1.0)
    return cm.with_alpha(cm.hsl_to_rgb(h, s, l), buf)


#: Band centres in degrees, matching the six-way colour wheel split.
_BANDS = {"Reds": 0.0, "Yellows": 60.0, "Greens": 120.0,
          "Cyans": 180.0, "Blues": 240.0, "Magentas": 300.0}


def _band_weight(h: np.ndarray, s: np.ndarray, band: str) -> np.ndarray:
    """1.0 everywhere for Master; otherwise a feathered band around a hue."""
    if band == "Master" or band not in _BANDS:
        return np.ones_like(h)
    centre = _BANDS[band]
    d = np.abs(((h - centre + 180.0) % 360.0) - 180.0)
    # Full strength within 30 degrees, fading to nothing by 60.
    w = 1.0 - cm.smoothstep(30.0, 60.0, d)
    # Near-neutral pixels have no meaningful hue, so leave them alone.
    return (w * cm.smoothstep(0.0, 0.1, s)).astype(np.float32)


@adjustment(
    "vibrancy", "Vibrancy",
    menu=("Adjust", "Hue and Saturation", "Vibrancy"),
    params=[Param("amount", "Vibrancy", "int", 0, -100, 100)],
    hint="Saturates muted colours more than vivid ones, and protects skin tones.",
    sample={"amount": 60}
)
def vibrancy(buf, amount=0):
    if not amount:
        return buf.copy()
    a = float(amount) / 100.0
    h, s, l = cm.rgb_to_hsl(buf)
    # Weight by how unsaturated a pixel already is.
    weight = np.power(1.0 - s, 1.5)
    # Hold back oranges, where skin lives.
    skin = 1.0 - 0.7 * (1.0 - cm.smoothstep(18.0, 50.0, np.abs(((h - 28.0 + 180.0) % 360.0) - 180.0)))
    s = np.clip(s + a * weight * skin * 0.8, 0.0, 1.0)
    return cm.with_alpha(cm.hsl_to_rgb(h, s, l), buf)


@adjustment(
    "black_and_white", "Black and White Film",
    menu=("Adjust", "Color", "Black and White Film"),
    dialog="BlackWhiteDialog",
    params=[
        Param("red", "Reds", "int", 30, -100, 200, suffix="%"),
        Param("yellow", "Yellows", "int", 60, -100, 200, suffix="%"),
        Param("green", "Greens", "int", 40, -100, 200, suffix="%"),
        Param("cyan", "Cyans", "int", 30, -100, 200, suffix="%"),
        Param("blue", "Blues", "int", 20, -100, 200, suffix="%"),
        Param("magenta", "Magentas", "int", 40, -100, 200, suffix="%"),
    ],
    hint="Greyscale conversion with per-colour control, like a lens filter.",
)
def black_and_white(buf, red=30, yellow=60, green=40, cyan=30, blue=20, magenta=40):
    h, s, _ = cm.rgb_to_hsl(buf)
    weights = {"Reds": red, "Yellows": yellow, "Greens": green,
               "Cyans": cyan, "Blues": blue, "Magentas": magenta}
    # Start from a neutral mix, then let each band pull the grey up or down.
    grey = px.luma(buf)
    total = np.zeros_like(grey)
    coverage = np.zeros_like(grey)
    for band, value in weights.items():
        w = _band_weight(h, s, band)
        total += w * (float(value) / 100.0)
        coverage += w
    factor = np.where(coverage > 1e-4, total / np.maximum(coverage, 1e-4), 1.0)
    out = np.clip(grey * (0.5 + factor), 0.0, 1.0)
    return cm.with_alpha(np.repeat(out[..., None], 3, axis=2), buf)


@adjustment(
    "fade_correction", "Fade Correction",
    menu=("Adjust", "Color", "Fade Correction"),
    params=[Param("amount", "Amount", "int", 45, 0, 100)],
    hint="Restores contrast and colour to a faded photograph.",
)
def fade_correction(buf, amount=45):
    if amount <= 0:
        return buf.copy()
    a = float(amount) / 100.0
    stretched = histogram_stretch(buf, clip=0.5)
    out = buf[..., :3] + (stretched[..., :3] - buf[..., :3]) * a
    out = vibrancy(cm.with_alpha(out, buf), amount=int(30 * a))
    return out


@adjustment(
    "negative", "Negative Image",
    menu=("Adjust", "Negative Image"),
    params=[],
)
def negative(buf):
    out = buf.copy()
    out[..., :3] = 1.0 - out[..., :3]
    return out


@adjustment(
    "posterize", "Posterize",
    menu=("Adjust", "Posterize"),
    params=[Param("levels", "Levels", "int", 8, 2, 64)],
)
def posterize(buf, levels=8):
    n = max(2, int(levels))
    out = buf.copy()
    out[..., :3] = np.round(np.clip(out[..., :3], 0.0, 1.0) * (n - 1)) / (n - 1)
    return out


# ------------------------------------------------------------ one-step fixes

@adjustment(
    "smart_photo_fix", "Smart Photo Fix",
    menu=("Adjust", "Smart Photo Fix"),
    dialog="SmartPhotoFixDialog",
    params=[
        Param("brightness", "Overall brightness", "int", 0, -100, 100),
        Param("shadows", "Shadows", "int", 0, 0, 100),
        Param("highlights", "Highlights", "int", 0, 0, 100),
        Param("saturation", "Saturation", "int", 0, -100, 100),
        Param("focus", "Focus", "int", 0, 0, 100),
        Param("white_balance_strength", "White balance", "int", 0, 0, 100),
    ],
    hint="The suggested settings come from analysing the image; adjust and apply.",
    sample={"brightness": 15, "shadows": 25, "highlights": 15, "saturation": 20, "focus": 25, "white_balance_strength": 50}
)
def smart_photo_fix(buf, brightness=0, shadows=0, highlights=0, saturation=0,
                    focus=0, white_balance_strength=0):
    out = buf
    if white_balance_strength:
        out = auto_color_balance(out, strength=white_balance_strength)
    if brightness:
        out = brightness_contrast(out, brightness=brightness, contrast=0)
    if shadows or highlights:
        out = fill_light_clarity(out, fill_light=shadows, clarity=0)
        if highlights:
            out = backlighting(out, strength=highlights)
    if saturation:
        out = vibrancy(out, amount=saturation)
    if focus:
        out = flt.unsharp(out, radius=1.2, amount=float(focus) / 100.0 * 1.2, threshold=0.02)
    return out if out is not buf else buf.copy()


def suggest_photo_fix(buf: np.ndarray) -> dict:
    """Analyse an image and propose Smart Photo Fix settings."""
    y = px.luma(buf)
    mean = float(y.mean())
    p01 = float(np.percentile(y, 1.0))
    p99 = float(np.percentile(y, 99.0))
    h, s, _ = cm.rgb_to_hsl(buf)
    sat_mean = float(s.mean())
    detail = float(flt.local_std(y, 2).mean())

    brightness = int(np.clip((0.45 - mean) * 180.0, -60, 60))
    shadows = int(np.clip((0.12 - p01) * 320.0, 0, 70))
    highlights = int(np.clip((p99 - 0.92) * 260.0, 0, 60))
    saturation = int(np.clip((0.35 - sat_mean) * 110.0, -30, 45))
    focus = int(np.clip((0.045 - detail) * 900.0, 0, 50))

    lin = px.to_linear(buf[..., :3]).reshape(-1, 3).mean(axis=0)
    cast = float(lin.max() / max(lin.mean(), 1e-6) - 1.0)
    wb = int(np.clip(cast * 240.0, 0, 85))
    return {
        "brightness": brightness, "shadows": shadows, "highlights": highlights,
        "saturation": saturation, "focus": focus, "white_balance_strength": wb,
    }


from . import detail as _detail  # noqa: E402,F401  (registers the detail ops)
