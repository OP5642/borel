"""Colour-space conversions and chromatic adaptation."""
from __future__ import annotations

import numpy as np

from ..core import pixels as px

# --- HSL ----------------------------------------------------------------

def rgb_to_hsl(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    delta = cmax - cmin
    l = (cmax + cmin) * 0.5

    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(delta < px.EPS, 0.0,
                     delta / np.maximum(1.0 - np.abs(2.0 * l - 1.0), px.EPS))
        h = np.zeros_like(r)
        safe = np.maximum(delta, px.EPS)
        h = np.where(cmax == r, ((g - b) / safe) % 6.0, h)
        h = np.where(cmax == g, ((b - r) / safe) + 2.0, h)
        h = np.where(cmax == b, ((r - g) / safe) + 4.0, h)
        h = np.where(delta < px.EPS, 0.0, h * 60.0)
    return (h.astype(np.float32), np.clip(s, 0.0, 1.0).astype(np.float32),
            np.clip(l, 0.0, 1.0).astype(np.float32))


def hsl_to_rgb(h: np.ndarray, s: np.ndarray, l: np.ndarray) -> np.ndarray:
    h = np.mod(h, 360.0).astype(np.float32)
    c = (1.0 - np.abs(2.0 * l - 1.0)) * s
    hp = h / 60.0
    x = c * (1.0 - np.abs(np.mod(hp, 2.0) - 1.0))
    z = np.zeros_like(c)

    seg = np.floor(hp).astype(np.int8) % 6
    r = np.select([seg == 0, seg == 1, seg == 2, seg == 3, seg == 4, seg == 5],
                  [c, x, z, z, x, c], default=z)
    g = np.select([seg == 0, seg == 1, seg == 2, seg == 3, seg == 4, seg == 5],
                  [x, c, c, x, z, z], default=z)
    b = np.select([seg == 0, seg == 1, seg == 2, seg == 3, seg == 4, seg == 5],
                  [z, z, x, c, c, x], default=z)
    m = l - c * 0.5
    out = np.stack([r + m, g + m, b + m], axis=-1)
    return np.clip(out, 0.0, 1.0).astype(np.float32)


# --- linear sRGB <-> XYZ -------------------------------------------------

RGB_TO_XYZ = np.array([
    [0.4124564, 0.3575761, 0.1804375],
    [0.2126729, 0.7151522, 0.0721750],
    [0.0193339, 0.1191920, 0.9503041],
], dtype=np.float64)
XYZ_TO_RGB = np.linalg.inv(RGB_TO_XYZ)

#: Bradford cone response, the usual basis for chromatic adaptation.
BRADFORD = np.array([
    [0.8951, 0.2664, -0.1614],
    [-0.7502, 1.7135, 0.0367],
    [0.0389, -0.0685, 1.0296],
], dtype=np.float64)
BRADFORD_INV = np.linalg.inv(BRADFORD)

D65_XY = (0.31272, 0.32903)


def xy_to_XYZ(x: float, y: float, Y: float = 1.0) -> np.ndarray:
    y = max(float(y), 1e-6)
    return np.array([x * Y / y, Y, (1.0 - x - y) * Y / y], dtype=np.float64)


def kelvin_to_xy(kelvin: float) -> tuple[float, float]:
    """Chromaticity of a black body / daylight illuminant.

    Uses the Planckian-locus cubic approximations below 4000 K and the CIE
    daylight locus above, which is how colour temperature is normally
    specified for photographic light sources.
    """
    t = float(np.clip(kelvin, 1667.0, 25000.0))
    if t <= 4000.0:
        x = (-0.2661239e9 / t**3 - 0.2343589e6 / t**2
             + 0.8776956e3 / t + 0.179910)
    else:
        x = (-3.0258469e9 / t**3 + 2.1070379e6 / t**2
             + 0.2226347e3 / t + 0.240390)
    if t <= 2222.0:
        y = (-1.1063814 * x**3 - 1.34811020 * x**2
             + 2.18555832 * x - 0.20219683)
    elif t <= 4000.0:
        y = (-0.9549476 * x**3 - 1.37418593 * x**2
             + 2.09137015 * x - 0.16748867)
    else:
        y = (3.0817580 * x**3 - 5.87338670 * x**2
             + 3.75112997 * x - 0.37001483)
    return float(x), float(y)


def adaptation_matrix(src_xy: tuple[float, float],
                      dst_xy: tuple[float, float]) -> np.ndarray:
    """Bradford von-Kries matrix operating on linear RGB."""
    src = BRADFORD @ xy_to_XYZ(*src_xy)
    dst = BRADFORD @ xy_to_XYZ(*dst_xy)
    scale = np.diag(dst / np.maximum(src, 1e-9))
    m_xyz = BRADFORD_INV @ scale @ BRADFORD
    return (XYZ_TO_RGB @ m_xyz @ RGB_TO_XYZ).astype(np.float32)


def apply_matrix_linear(rgb_linear: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Multiply linear RGB by a 3x3 matrix."""
    flat = rgb_linear.reshape(-1, 3)
    out = flat @ np.asarray(m, dtype=np.float32).T
    return out.reshape(rgb_linear.shape).astype(np.float32)


def normalise_white(m: np.ndarray) -> np.ndarray:
    """Rescale a matrix so that neutral grey keeps its brightness."""
    gain = (np.asarray(m, dtype=np.float64) @ np.ones(3))
    lum = float(np.array([0.2126, 0.7152, 0.0722]) @ gain)
    if lum <= 1e-9:
        return m
    return (np.asarray(m, dtype=np.float64) / lum).astype(np.float32)


# --- helpers used by the tonal adjustments -------------------------------

def rescale_luminance(buf: np.ndarray, new_luma: np.ndarray,
                      old_luma: np.ndarray | None = None) -> np.ndarray:
    """Scale RGB so luminance becomes `new_luma`, keeping hue and saturation.

    Operates on whatever encoding it is given; callers decide linear or not.
    """
    rgb = buf[..., :3]
    old = px.luma(rgb) if old_luma is None else old_luma
    gain = np.where(old > px.EPS, new_luma / np.maximum(old, px.EPS), 1.0)
    out = rgb * gain[..., None]
    if buf.shape[2] == 4:
        return np.concatenate([out, buf[..., 3:4]], axis=2).astype(np.float32)
    return out.astype(np.float32)


def with_alpha(rgb: np.ndarray, src: np.ndarray) -> np.ndarray:
    """Attach the alpha channel of `src` to a bare RGB result."""
    if src.shape[2] == 4:
        return np.concatenate([rgb[..., :3], src[..., 3:4]], axis=2).astype(np.float32)
    return rgb.astype(np.float32)


def smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / max(edge1 - edge0, 1e-6), 0.0, 1.0)
    return (t * t * (3.0 - 2.0 * t)).astype(np.float32)
