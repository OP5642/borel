"""Layer blend modes.

Each function takes gamma-encoded base ("below") and blend ("above") RGB in
0..1 and returns the blended RGB.  Alpha is handled separately by the
compositor in `document.py`, so these deal with colour only.

The set and naming follow the conventions of mainstream photo editors so that
layered work behaves predictably for anyone arriving from one of them.
"""
from __future__ import annotations

from enum import Enum

import numpy as np

from . import pixels as px


class BlendMode(str, Enum):
    NORMAL = "Normal"
    DARKEN = "Darken"
    LIGHTEN = "Lighten"
    MULTIPLY = "Multiply"
    SCREEN = "Screen"
    OVERLAY = "Overlay"
    HARD_LIGHT = "Hard Light"
    SOFT_LIGHT = "Soft Light"
    DODGE = "Dodge"
    BURN = "Burn"
    DIFFERENCE = "Difference"
    EXCLUSION = "Exclusion"
    HUE = "Hue"
    SATURATION = "Saturation"
    COLOR = "Color"
    LUMINANCE = "Luminance"

    @property
    def label(self) -> str:
        return self.value


#: Order shown in the Layers palette drop-down.
BLEND_ORDER = [
    BlendMode.NORMAL,
    BlendMode.DARKEN,
    BlendMode.MULTIPLY,
    BlendMode.BURN,
    BlendMode.LIGHTEN,
    BlendMode.SCREEN,
    BlendMode.DODGE,
    BlendMode.OVERLAY,
    BlendMode.SOFT_LIGHT,
    BlendMode.HARD_LIGHT,
    BlendMode.DIFFERENCE,
    BlendMode.EXCLUSION,
    BlendMode.HUE,
    BlendMode.SATURATION,
    BlendMode.COLOR,
    BlendMode.LUMINANCE,
]


# --- separable modes ----------------------------------------------------

def _normal(b, s):
    return s


def _darken(b, s):
    return np.minimum(b, s)


def _lighten(b, s):
    return np.maximum(b, s)


def _multiply(b, s):
    return b * s


def _screen(b, s):
    return b + s - b * s


def _hard_light(b, s):
    return np.where(s <= 0.5, _multiply(b, 2.0 * s), _screen(b, 2.0 * s - 1.0))


def _overlay(b, s):
    return _hard_light(s, b)


def _soft_light(b, s):
    # W3C compositing definition: continuous, no clipping artefacts at 0.5.
    d = np.where(b <= 0.25, ((16.0 * b - 12.0) * b + 4.0) * b, np.sqrt(np.maximum(b, 0.0)))
    return np.where(
        s <= 0.5,
        b - (1.0 - 2.0 * s) * b * (1.0 - b),
        b + (2.0 * s - 1.0) * (d - b),
    )


def _dodge(b, s):
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(b <= 0.0, 0.0, np.where(s >= 1.0, 1.0, np.minimum(1.0, b / (1.0 - s))))
    return out


def _burn(b, s):
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(b >= 1.0, 1.0, np.where(s <= 0.0, 0.0, 1.0 - np.minimum(1.0, (1.0 - b) / s)))
    return out


def _difference(b, s):
    return np.abs(b - s)


def _exclusion(b, s):
    return b + s - 2.0 * b * s


# --- non-separable (HSL-ish) modes --------------------------------------
# These use the standard luminosity/saturation-preserving construction.

def _lum(c):
    return (c * px.LUMA).sum(axis=-1, keepdims=True, dtype=np.float32)


def _clip_color(c):
    l = _lum(c)
    n = c.min(axis=-1, keepdims=True)
    x = c.max(axis=-1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        lo = l + (c - l) * l / np.maximum(l - n, px.EPS)
        hi = l + (c - l) * (1.0 - l) / np.maximum(x - l, px.EPS)
    c = np.where(n < 0.0, lo, c)
    c = np.where(x > 1.0, hi, c)
    return c


def _set_lum(c, l):
    return _clip_color(c + (l - _lum(c)))


def _sat(c):
    return c.max(axis=-1, keepdims=True) - c.min(axis=-1, keepdims=True)


def _set_sat(c, s):
    cmin = c.min(axis=-1, keepdims=True)
    cmax = c.max(axis=-1, keepdims=True)
    rng = np.maximum(cmax - cmin, px.EPS)
    scaled = (c - cmin) / rng * s
    return np.where(cmax > cmin, scaled, 0.0).astype(np.float32)


def _hue(b, s):
    return _set_lum(_set_sat(s, _sat(b)), _lum(b))


def _saturation(b, s):
    return _set_lum(_set_sat(b, _sat(s)), _lum(b))


def _color(b, s):
    return _set_lum(s, _lum(b))


def _luminance(b, s):
    return _set_lum(b, _lum(s))


_FUNCS = {
    BlendMode.NORMAL: _normal,
    BlendMode.DARKEN: _darken,
    BlendMode.LIGHTEN: _lighten,
    BlendMode.MULTIPLY: _multiply,
    BlendMode.SCREEN: _screen,
    BlendMode.OVERLAY: _overlay,
    BlendMode.HARD_LIGHT: _hard_light,
    BlendMode.SOFT_LIGHT: _soft_light,
    BlendMode.DODGE: _dodge,
    BlendMode.BURN: _burn,
    BlendMode.DIFFERENCE: _difference,
    BlendMode.EXCLUSION: _exclusion,
    BlendMode.HUE: _hue,
    BlendMode.SATURATION: _saturation,
    BlendMode.COLOR: _color,
    BlendMode.LUMINANCE: _luminance,
}


def blend_rgb(mode: BlendMode, base_rgb: np.ndarray, src_rgb: np.ndarray) -> np.ndarray:
    """Blend two gamma-encoded RGB arrays, returning float32 RGB."""
    fn = _FUNCS.get(BlendMode(mode), _normal)
    if fn is _normal:
        return src_rgb
    out = fn(base_rgb, src_rgb)
    return np.asarray(out, dtype=np.float32)
