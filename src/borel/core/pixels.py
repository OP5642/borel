"""Pixel buffer conventions for Borel.

Working data is float32 RGBA in the range 0..1, shape (H, W, 4), with
*straight* (non-premultiplied) alpha, held in a gamma-encoded working space
(sRGB transfer by default).

Gamma-encoded storage is a deliberate choice: it keeps Curves, Levels and the
histogram behaving the way a photographer expects, and matches the reference
application's results.  Operations that are only physically correct in linear
light (blurs, resampling, exposure, tone mapping) call `to_linear` /
`from_linear` around their own maths.
"""
from __future__ import annotations

import numpy as np

RGBA = 4
EPS = 1e-7


def new_image(width: int, height: int, color=(0.0, 0.0, 0.0, 0.0)) -> np.ndarray:
    buf = np.empty((height, width, RGBA), dtype=np.float32)
    buf[:] = np.asarray(color, dtype=np.float32)
    return buf


def empty_like(buf: np.ndarray) -> np.ndarray:
    return np.zeros_like(buf, dtype=np.float32)


def is_image(buf) -> bool:
    return (
        isinstance(buf, np.ndarray)
        and buf.ndim == 3
        and buf.shape[2] == RGBA
        and buf.dtype == np.float32
    )


# --- transfer functions -------------------------------------------------

def to_linear(x: np.ndarray) -> np.ndarray:
    """sRGB EOTF: gamma-encoded 0..1 -> linear light."""
    x = np.asarray(x, dtype=np.float32)
    return np.where(
        x <= 0.04045,
        x / 12.92,
        np.power(np.clip((x + 0.055) / 1.055, 0.0, None), 2.4),
    ).astype(np.float32)


def from_linear(x: np.ndarray) -> np.ndarray:
    """Inverse sRGB EOTF: linear light -> gamma-encoded 0..1."""
    x = np.asarray(x, dtype=np.float32)
    return np.where(
        x <= 0.0031308,
        x * 12.92,
        1.055 * np.power(np.clip(x, 0.0, None), 1.0 / 2.4) - 0.055,
    ).astype(np.float32)


# --- luminance ----------------------------------------------------------

#: Rec.709 / sRGB luma weights, applied to gamma-encoded data (what the
#: reference application's "Luminance" and greyscale previews use).
LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float32)
#: True relative luminance weights, for use on linear-light data.
LUMA_LINEAR = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def luma(rgb: np.ndarray) -> np.ndarray:
    """Perceptual grey of gamma-encoded RGB(A); returns (H, W) float32."""
    return (rgb[..., :3] * LUMA).sum(axis=-1, dtype=np.float32)


def luminance_linear(rgb: np.ndarray) -> np.ndarray:
    return (rgb[..., :3] * LUMA_LINEAR).sum(axis=-1, dtype=np.float32)


# --- conversions to and from 8/16-bit -----------------------------------

def from_u8(arr: np.ndarray) -> np.ndarray:
    """(H,W,3|4) uint8 -> float32 RGBA 0..1."""
    f = arr.astype(np.float32) / 255.0
    return _ensure_alpha(f)


def from_u16(arr: np.ndarray) -> np.ndarray:
    f = arr.astype(np.float32) / 65535.0
    return _ensure_alpha(f)


def _ensure_alpha(f: np.ndarray) -> np.ndarray:
    if f.ndim == 2:
        f = f[..., None]
    if f.shape[2] == 1:
        f = np.repeat(f, 3, axis=2)
    if f.shape[2] == 2:            # grey + alpha
        grey, alpha = f[..., 0:1], f[..., 1:2]
        f = np.concatenate([np.repeat(grey, 3, axis=2), alpha], axis=2)
    if f.shape[2] == 3:
        alpha = np.ones(f.shape[:2] + (1,), dtype=np.float32)
        f = np.concatenate([f, alpha], axis=2)
    return np.ascontiguousarray(f[..., :4], dtype=np.float32)


def to_u8(buf: np.ndarray) -> np.ndarray:
    return (np.clip(buf, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)


def to_u16(buf: np.ndarray) -> np.ndarray:
    return (np.clip(buf, 0.0, 1.0) * 65535.0 + 0.5).astype(np.uint16)


def clip(buf: np.ndarray) -> np.ndarray:
    return np.clip(buf, 0.0, 1.0, out=buf)
