"""Geometric operations: resize, rotate, crop, perspective and lens fixes.

Resampling happens in linear light.  Scaling gamma-encoded pixels darkens
edges and fine detail, which is visible on any image with high contrast
texture, so the conversion is worth its cost.
"""
from __future__ import annotations

from enum import Enum

import cv2
import numpy as np

from ..core import pixels as px
from . import color_math as cm
from .registry import Param, adjustment


class Resample(str, Enum):
    NEAREST = "Nearest neighbour"
    BILINEAR = "Bilinear"
    BICUBIC = "Bicubic"
    LANCZOS = "Lanczos"
    AREA = "Weighted average"
    SMART = "Smart size"


_CV_INTERP = {
    Resample.NEAREST: cv2.INTER_NEAREST,
    Resample.BILINEAR: cv2.INTER_LINEAR,
    Resample.BICUBIC: cv2.INTER_CUBIC,
    Resample.LANCZOS: cv2.INTER_LANCZOS4,
    Resample.AREA: cv2.INTER_AREA,
}


def _interp_for(method: Resample, scale: float) -> int:
    """Smart size picks the method that suits the direction of the change."""
    method = Resample(method)
    if method is Resample.SMART:
        return cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LANCZOS4
    return _CV_INTERP[method]


def resize(buf: np.ndarray, width: int, height: int,
           method: Resample | str = Resample.SMART) -> np.ndarray:
    """Resample to an exact pixel size, premultiplying so edges stay clean."""
    h, w = buf.shape[:2]
    width, height = max(1, int(width)), max(1, int(height))
    if (w, h) == (width, height):
        return buf.copy()
    scale = (width * height) / float(max(w * h, 1))
    interp = _interp_for(Resample(method), np.sqrt(scale))

    lin = px.to_linear(buf[..., :3])
    alpha = buf[..., 3:4]
    # Premultiply, or transparent pixels bleed their colour into the edge.
    pre = np.concatenate([lin * alpha, alpha], axis=2)
    out = cv2.resize(np.ascontiguousarray(pre), (width, height), interpolation=interp)
    out_a = np.clip(out[..., 3:4], 0.0, 1.0)
    out_rgb = np.where(out_a > px.EPS, out[..., :3] / np.maximum(out_a, px.EPS), 0.0)
    return np.concatenate(
        [px.from_linear(np.clip(out_rgb, 0.0, 1.0)), out_a], axis=2
    ).astype(np.float32)


def scale_by(buf: np.ndarray, factor: float, method=Resample.SMART) -> np.ndarray:
    h, w = buf.shape[:2]
    return resize(buf, int(round(w * factor)), int(round(h * factor)), method)


def crop(buf: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    """Crop to a rectangle, padding with transparency where it runs off-image."""
    H, W = buf.shape[:2]
    x, y, w, h = int(x), int(y), max(1, int(w)), max(1, int(h))
    out = px.new_image(w, h, (0.0, 0.0, 0.0, 0.0))
    sx0, sy0 = max(0, x), max(0, y)
    sx1, sy1 = min(W, x + w), min(H, y + h)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - y : sy1 - y, sx0 - x : sx1 - x] = buf[sy0:sy1, sx0:sx1]
    return out


def flip(buf: np.ndarray, horizontal: bool = False, vertical: bool = False) -> np.ndarray:
    out = buf
    if horizontal:
        out = out[:, ::-1]
    if vertical:
        out = out[::-1, :]
    return np.ascontiguousarray(out)


def rotate90(buf: np.ndarray, turns: int) -> np.ndarray:
    """Lossless rotation in 90-degree steps; positive turns go clockwise."""
    k = (-int(turns)) % 4
    return np.ascontiguousarray(np.rot90(buf, k=k))


def rotate(buf: np.ndarray, angle: float, expand: bool = True,
           method: Resample | str = Resample.BICUBIC,
           background=(0.0, 0.0, 0.0, 0.0)) -> np.ndarray:
    """Rotate by an arbitrary angle (degrees, clockwise)."""
    if abs(angle % 360.0) < 1e-6:
        return buf.copy()
    h, w = buf.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), -float(angle), 1.0)
    if expand:
        cos, sin = abs(m[0, 0]), abs(m[0, 1])
        nw = int(round(h * sin + w * cos))
        nh = int(round(h * cos + w * sin))
        m[0, 2] += nw / 2.0 - w / 2.0
        m[1, 2] += nh / 2.0 - h / 2.0
    else:
        nw, nh = w, h

    lin = px.to_linear(buf[..., :3])
    alpha = buf[..., 3:4]
    pre = np.ascontiguousarray(np.concatenate([lin * alpha, alpha], axis=2))
    out = cv2.warpAffine(pre, m, (nw, nh), flags=_interp_for(Resample(method), 1.0),
                         borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    return _unpremultiply(out, background)


def perspective(buf: np.ndarray, corners, width: int | None = None,
                height: int | None = None,
                method: Resample | str = Resample.BICUBIC) -> np.ndarray:
    """Map four source corners (clockwise from top-left) onto a rectangle."""
    h, w = buf.shape[:2]
    width = int(width or w)
    height = int(height or h)
    src = np.array(corners, dtype=np.float32)
    dst = np.array([[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
                   dtype=np.float32)
    m = cv2.getPerspectiveTransform(src, dst)
    alpha = buf[..., 3:4]
    pre = np.ascontiguousarray(
        np.concatenate([px.to_linear(buf[..., :3]) * alpha, alpha], axis=2))
    out = cv2.warpPerspective(pre, m, (width, height),
                              flags=_interp_for(Resample(method), 1.0),
                              borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    return _unpremultiply(out)


def _unpremultiply(out: np.ndarray, background=(0.0, 0.0, 0.0, 0.0)) -> np.ndarray:
    a = np.clip(out[..., 3:4], 0.0, 1.0)
    rgb = np.where(a > px.EPS, out[..., :3] / np.maximum(a, px.EPS), 0.0)
    rgb = px.from_linear(np.clip(rgb, 0.0, 1.0))
    if background[3] > 0.0:
        bg = np.asarray(background[:3], dtype=np.float32)
        rgb = rgb * a + bg * (1.0 - a)
        a = np.ones_like(a)
    return np.concatenate([rgb, a], axis=2).astype(np.float32)


def canvas_resize(buf: np.ndarray, width: int, height: int,
                  anchor: str = "center", background=(0.0, 0.0, 0.0, 0.0)) -> np.ndarray:
    """Change the canvas without scaling the pixels."""
    h, w = buf.shape[:2]
    width, height = max(1, int(width)), max(1, int(height))
    out = px.new_image(width, height, background)
    ax = {"left": 0.0, "center": 0.5, "right": 1.0}
    ay = {"top": 0.0, "center": 0.5, "bottom": 1.0}
    parts = anchor.split("-") if "-" in anchor else [anchor, anchor]
    fy = ay.get(parts[0], 0.5)
    fx = ax.get(parts[-1], 0.5)
    x = int(round((width - w) * fx))
    y = int(round((height - h) * fy))
    sx0, sy0 = max(0, x), max(0, y)
    sx1, sy1 = min(width, x + w), min(height, y + h)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0:sy1, sx0:sx1] = buf[sy0 - y : sy1 - y, sx0 - x : sx1 - x]
    return out


# --------------------------------------------------------- lens correction

def _radial_remap(buf: np.ndarray, coeff_fn, method=Resample.BICUBIC) -> np.ndarray:
    """Remap pixels along the radius using `coeff_fn(r) -> scale`."""
    h, w = buf.shape[:2]
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    norm = np.hypot(cx, cy)
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = (xs - cx) / norm
    dy = (ys - cy) / norm
    r = np.sqrt(dx * dx + dy * dy)
    scale = coeff_fn(r).astype(np.float32)
    map_x = (cx + dx * scale * norm).astype(np.float32)
    map_y = (cy + dy * scale * norm).astype(np.float32)
    alpha = buf[..., 3:4]
    pre = np.ascontiguousarray(
        np.concatenate([px.to_linear(buf[..., :3]) * alpha, alpha], axis=2))
    out = cv2.remap(pre, map_x, map_y, interpolation=_interp_for(Resample(method), 1.0),
                    borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    return _unpremultiply(out)


@adjustment(
    "barrel_distortion", "Barrel Distortion Correction",
    menu=("Adjust", "Lens Correction", "Barrel Distortion Correction"),
    params=[Param("strength", "Strength", "float", 0.0, -1.0, 1.0, 0.01, 2,
                  hint="Positive pulls bulging edges straight.")],
    layerable=False,
    sample={"strength": 0.35}
)
def barrel_distortion(buf, strength=0.0):
    if abs(strength) < 1e-4:
        return buf.copy()
    k = float(strength) * 0.5
    return _radial_remap(buf, lambda r: 1.0 + k * r * r)


@adjustment(
    "pincushion_distortion", "Pincushion Distortion Correction",
    menu=("Adjust", "Lens Correction", "Pincushion Distortion Correction"),
    params=[Param("strength", "Strength", "float", 0.0, -1.0, 1.0, 0.01, 2)],
    layerable=False,
    sample={"strength": 0.35}
)
def pincushion_distortion(buf, strength=0.0):
    return barrel_distortion(buf, strength=-float(strength))


@adjustment(
    "fisheye_distortion", "Fisheye Distortion Correction",
    menu=("Adjust", "Lens Correction", "Fisheye Distortion Correction"),
    params=[Param("field_of_view", "Field of view", "float", 0.0, 0.0, 1.5, 0.01, 2)],
    layerable=False,
    sample={"field_of_view": 0.6}
)
def fisheye_distortion(buf, field_of_view=0.0):
    if field_of_view < 1e-4:
        return buf.copy()
    f = float(field_of_view)

    def coeff(r):
        rr = np.maximum(r, 1e-6)
        return np.where(r < 1e-6, 1.0, np.tan(rr * f) / (rr * np.tan(f)))

    return _radial_remap(buf, coeff)


@adjustment(
    "chromatic_aberration", "Chromatic Aberration Removal",
    menu=("Adjust", "Lens Correction", "Chromatic Aberration Removal"),
    params=[
        Param("red_cyan", "Red / Cyan", "float", 0.0, -5.0, 5.0, 0.05, 2,
              hint="Scales the red channel against green, in pixels at the corner."),
        Param("blue_yellow", "Blue / Yellow", "float", 0.0, -5.0, 5.0, 0.05, 2),
    ],
    layerable=False,
    sample={"red_cyan": 1.2, "blue_yellow": -0.8}
)
def chromatic_aberration(buf, red_cyan=0.0, blue_yellow=0.0):
    if abs(red_cyan) < 1e-4 and abs(blue_yellow) < 1e-4:
        return buf.copy()
    h, w = buf.shape[:2]
    corner = np.hypot((w - 1) / 2.0, (h - 1) / 2.0)
    out = buf.copy()
    for channel, shift in ((0, float(red_cyan)), (2, float(blue_yellow))):
        if abs(shift) < 1e-4:
            continue
        factor = 1.0 + shift / max(corner, 1.0)
        m = cv2.getRotationMatrix2D(((w - 1) / 2.0, (h - 1) / 2.0), 0.0, factor)
        plane = np.ascontiguousarray(px.to_linear(buf[..., channel]))
        warped = cv2.warpAffine(plane, m, (w, h), flags=cv2.INTER_CUBIC,
                                borderMode=cv2.BORDER_REFLECT)
        out[..., channel] = px.from_linear(np.clip(warped, 0.0, 1.0))
    return out


@adjustment(
    "vignette_correction", "Vignetting Correction",
    menu=("Adjust", "Lens Correction", "Vignetting Correction"),
    params=[
        Param("amount", "Amount", "int", 0, -100, 100,
              hint="Positive brightens the corners; negative adds a vignette."),
        Param("midpoint", "Midpoint", "int", 50, 0, 100),
    ],
    sample={"amount": 60, "midpoint": 50}
)
def vignette_correction(buf, amount=0, midpoint=50):
    if not amount:
        return buf.copy()
    h, w = buf.shape[:2]
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    r = np.sqrt(((xs - cx) / cx) ** 2 + ((ys - cy) / cy) ** 2) / np.sqrt(2.0)
    mid = float(midpoint) / 100.0
    falloff = cm.smoothstep(mid * 0.9, 1.0, r)
    gain = 1.0 + falloff * (float(amount) / 100.0)
    lin = px.to_linear(buf[..., :3]) * gain[..., None]
    return cm.with_alpha(px.from_linear(np.clip(lin, 0.0, 1.0)), buf)


def straighten_angle(x1: float, y1: float, x2: float, y2: float,
                     mode: str = "auto") -> float:
    """Angle needed to bring the line through two points to horizontal or
    vertical, whichever it is closer to."""
    import math

    dx, dy = x2 - x1, y2 - y1
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return 0.0
    angle = math.degrees(math.atan2(dy, dx))
    if mode == "horizontal":
        target = 0.0
    elif mode == "vertical":
        target = 90.0
    else:
        target = 0.0 if abs(((angle + 45) % 90) - 45) <= 45 and abs(dx) >= abs(dy) else 90.0
    delta = angle - target
    while delta > 45.0:
        delta -= 90.0
    while delta < -45.0:
        delta += 90.0
    return float(delta)
