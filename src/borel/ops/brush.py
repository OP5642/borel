"""The painting engine.

A stroke accumulates coverage into its own mask and then recomputes the
affected pixels from the layer as it was when the stroke began.  That is what
makes opacity behave the way painters expect: going back and forth over the
same spot within one stroke does not darken it past the set opacity, while
releasing and painting again does.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from ..core import pixels as px
from . import color_math as cm
from . import filters as flt


@lru_cache(maxsize=256)
def dab_kernel(radius: float, hardness: float) -> np.ndarray:
    """A round dab with a soft edge.  `hardness` 0..1, 1 being a hard edge
    that is still anti-aliased."""
    r = max(float(radius), 0.5)
    size = int(math.ceil(r * 2.0)) + 2
    if size % 2 == 0:
        size += 1
    c = (size - 1) / 2.0
    ys, xs = np.mgrid[0:size, 0:size].astype(np.float32)
    d = np.sqrt((xs - c) ** 2 + (ys - c) ** 2) / r
    h = float(np.clip(hardness, 0.0, 1.0))
    # Feather width shrinks as hardness rises, but never below one pixel, so
    # even a "hard" brush has an anti-aliased rim.
    edge = max(1.0 - h, 1.0 / max(r, 1.0))
    k = np.clip((1.0 - d) / edge, 0.0, 1.0)
    return (k * k * (3.0 - 2.0 * k)).astype(np.float32)


@dataclass
class BrushSettings:
    size: float = 40.0
    hardness: float = 0.6
    opacity: float = 1.0
    flow: float = 1.0
    step: float = 0.12               # spacing as a fraction of the diameter
    #: 0 keeps the dab round; higher values flatten it along `angle`.
    thickness: float = 1.0
    angle: float = 0.0
    #: Multiplies size and opacity by pen pressure when a tablet reports it.
    pressure_size: bool = True
    pressure_opacity: bool = False


class Stroke:
    """One continuous drag of a painting tool over one layer."""

    def __init__(self, pixels: np.ndarray, settings: BrushSettings,
                 selection: np.ndarray | None = None):
        self.pixels = pixels
        self.settings = settings
        self.selection = selection
        self.original = pixels.copy()
        self.coverage = np.zeros(pixels.shape[:2], dtype=np.float32)
        self.dirty: tuple[int, int, int, int] | None = None      # x0,y0,x1,y1
        self._last: tuple[float, float] | None = None
        self._residue = 0.0

    # --- geometry -------------------------------------------------------

    def _stamp(self, x: float, y: float, pressure: float) -> None:
        s = self.settings
        radius = max(s.size * (pressure if s.pressure_size else 1.0), 0.5) / 2.0
        k = dab_kernel(round(radius, 2), round(s.hardness, 2))
        kh, kw = k.shape
        x0 = int(round(x - (kw - 1) / 2.0))
        y0 = int(round(y - (kh - 1) / 2.0))
        H, W = self.coverage.shape

        sx0, sy0 = max(0, x0), max(0, y0)
        sx1, sy1 = min(W, x0 + kw), min(H, y0 + kh)
        if sx1 <= sx0 or sy1 <= sy0:
            return
        sub = k[sy0 - y0 : sy1 - y0, sx0 - x0 : sx1 - x0]
        flow = s.flow * (pressure if s.pressure_opacity else 1.0)
        region = self.coverage[sy0:sy1, sx0:sx1]
        # Dabs within a stroke build towards full coverage but never past it.
        if flow >= 1.0:
            np.maximum(region, sub, out=region)
        else:
            region += (1.0 - region) * sub * flow
        self._mark_dirty(sx0, sy0, sx1, sy1)

    def _mark_dirty(self, x0, y0, x1, y1) -> None:
        if self.dirty is None:
            self.dirty = (x0, y0, x1, y1)
        else:
            a, b, c, d = self.dirty
            self.dirty = (min(a, x0), min(b, y0), max(c, x1), max(d, y1))

    def move_to(self, x: float, y: float, pressure: float = 1.0) -> None:
        self._last = (x, y)
        self._residue = 0.0
        self._stamp(x, y, pressure)

    def line_to(self, x: float, y: float, pressure: float = 1.0) -> None:
        """Stamp dabs along the segment at the configured spacing."""
        if self._last is None:
            self.move_to(x, y, pressure)
            return
        x0, y0 = self._last
        dist = math.hypot(x - x0, y - y0)
        spacing = max(self.settings.size * self.settings.step, 0.75)
        if dist < 1e-6:
            return
        # `_residue` is how far along this segment the next dab belongs, so
        # spacing stays even across segment boundaries.
        travelled = spacing - self._residue
        while travelled <= dist:
            t = travelled / dist
            self._stamp(x0 + (x - x0) * t, y0 + (y - y0) * t, pressure)
            travelled += spacing
        self._residue = dist - (travelled - spacing)
        self._last = (x, y)

    # --- applying -------------------------------------------------------

    def effective_coverage(self, region) -> np.ndarray:
        x0, y0, x1, y1 = region
        cov = self.coverage[y0:y1, x0:x1] * self.settings.opacity
        if self.selection is not None:
            cov = cov * self.selection[y0:y1, x0:x1]
        return cov

    def region(self, pad: int = 0) -> tuple[int, int, int, int] | None:
        if self.dirty is None:
            return None
        H, W = self.coverage.shape
        x0, y0, x1, y1 = self.dirty
        return (max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad))


# --- stroke behaviours ---------------------------------------------------

def paint_color(stroke: Stroke, color, region=None) -> tuple[int, int, int, int] | None:
    """Composite a solid colour wherever the stroke has coverage."""
    region = region or stroke.region()
    if region is None:
        return None
    x0, y0, x1, y1 = region
    cov = stroke.effective_coverage(region)[..., None]
    base = stroke.original[y0:y1, x0:x1]
    col = np.asarray(color, dtype=np.float32)
    src_rgb = col[:3]
    src_a = cov * (col[3] if col.size > 3 else 1.0)

    base_a = base[..., 3:4]
    out_a = src_a + base_a * (1.0 - src_a)
    safe = np.maximum(out_a, px.EPS)
    out_rgb = (src_rgb * src_a + base[..., :3] * base_a * (1.0 - src_a)) / safe
    stroke.pixels[y0:y1, x0:x1] = np.concatenate(
        [out_rgb, out_a], axis=2).astype(np.float32)
    return region


def erase(stroke: Stroke, region=None) -> tuple[int, int, int, int] | None:
    region = region or stroke.region()
    if region is None:
        return None
    x0, y0, x1, y1 = region
    cov = stroke.effective_coverage(region)[..., None]
    base = stroke.original[y0:y1, x0:x1].copy()
    base[..., 3:4] = np.clip(base[..., 3:4] * (1.0 - cov), 0.0, 1.0)
    stroke.pixels[y0:y1, x0:x1] = base
    return region


def apply_filtered(stroke: Stroke, filtered: np.ndarray,
                   region=None) -> tuple[int, int, int, int] | None:
    """Blend a pre-filtered version of the layer in under the stroke.

    Used by every tool that modifies what is already there - soften, sharpen,
    dodge, burn, clone, blemish removal - so they all share one code path.
    """
    region = region or stroke.region()
    if region is None:
        return None
    x0, y0, x1, y1 = region
    cov = stroke.effective_coverage(region)[..., None]
    base = stroke.original[y0:y1, x0:x1]
    sub = filtered[y0:y1, x0:x1] if filtered.shape == stroke.pixels.shape else filtered
    stroke.pixels[y0:y1, x0:x1] = (base + (sub - base) * cov).astype(np.float32)
    return region


# --- retouch helpers ------------------------------------------------------

def dodge_burn(buf: np.ndarray, amount: float, tonal_range: str = "Midtones") -> np.ndarray:
    """`amount` > 0 lightens, < 0 darkens, restricted to a tonal range."""
    y = px.luma(buf)
    if tonal_range == "Shadows":
        weight = cm.smoothstep(0.6, 0.0, y)
    elif tonal_range == "Highlights":
        weight = cm.smoothstep(0.4, 1.0, y)
    else:
        weight = np.clip(1.0 - np.abs(y - 0.5) * 2.0, 0.0, 1.0)
    lin = px.to_linear(buf[..., :3])
    gain = np.power(2.0, amount * weight)[..., None]
    return cm.with_alpha(px.from_linear(np.clip(lin * gain, 0.0, 1.0)), buf)


def saturate(buf: np.ndarray, amount: float) -> np.ndarray:
    h, s, l = cm.rgb_to_hsl(buf)
    s = np.clip(s * (1.0 + amount), 0.0, 1.0)
    return cm.with_alpha(cm.hsl_to_rgb(h, s, l), buf)


def smooth_skin(buf: np.ndarray, amount: float) -> np.ndarray:
    """Edge-aware smoothing tuned for skin: keeps pores and edges, removes
    blotches."""
    a = float(np.clip(amount, 0.0, 1.0))
    y = px.luma(buf)
    smoothed = flt.bilateral(buf, radius=2.0 + 6.0 * a, color_sigma=0.04 + 0.12 * a)
    # Put a little of the original fine detail back, so skin keeps its texture.
    detail = y - flt.gaussian_grey(y, 1.0)
    out = smoothed[..., :3] + detail[..., None] * 0.45
    return cm.with_alpha(np.clip(out, 0.0, 1.0), buf)


def remove_red_eye(buf: np.ndarray, strength: float = 1.0) -> np.ndarray:
    """Neutralises the red channel where it dominates, as a flash reflection
    in a pupil does, and darkens the result back to pupil tone."""
    r, g, b = buf[..., 0], buf[..., 1], buf[..., 2]
    redness = r - np.maximum(g, b)
    mask = np.clip((redness - 0.12) / 0.4, 0.0, 1.0) * float(strength)
    grey = np.minimum(g, b)
    out = buf.copy()
    for c in range(3):
        out[..., c] = buf[..., c] + (grey * 0.55 - buf[..., c]) * mask
    return np.clip(out, 0.0, 1.0)


def inpaint_region(buf: np.ndarray, mask: np.ndarray, radius: int = 4) -> np.ndarray:
    """Fill a masked area from its surroundings, for scratches and blemishes."""
    import cv2

    rgb = np.ascontiguousarray(px.to_u8(buf[..., :3]))
    m = np.ascontiguousarray((mask > 0.25).astype(np.uint8) * 255)
    filled = cv2.inpaint(rgb, m, float(max(1, radius)), cv2.INPAINT_TELEA)
    out = px.from_u8(filled)
    out[..., 3] = buf[..., 3]
    return out
