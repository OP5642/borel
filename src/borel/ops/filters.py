"""Shared spatial-filter helpers used by adjustments and effects."""
from __future__ import annotations

import cv2
import numpy as np
from scipy import ndimage

from ..core import pixels as px


def gaussian(buf: np.ndarray, sigma: float, linear: bool = True) -> np.ndarray:
    """Blur RGB(A) with a Gaussian.  Blurring is only physically correct in
    linear light, so by default the data is linearised first."""
    if sigma <= 0:
        return buf.copy()
    work = buf[..., :3]
    if linear:
        work = px.to_linear(work)
    k = _ksize(sigma)
    out = cv2.GaussianBlur(np.ascontiguousarray(work), (k, k), sigmaX=float(sigma),
                           borderType=cv2.BORDER_REFLECT)
    if linear:
        out = px.from_linear(out)
    if buf.shape[2] == 4:
        return np.concatenate([out, buf[..., 3:4]], axis=2).astype(np.float32)
    return out.astype(np.float32)


def gaussian_grey(a: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0:
        return a.copy()
    k = _ksize(sigma)
    return cv2.GaussianBlur(np.ascontiguousarray(a, dtype=np.float32), (k, k),
                            sigmaX=float(sigma), borderType=cv2.BORDER_REFLECT)


def _ksize(sigma: float) -> int:
    k = int(max(3, round(sigma * 6.0)))
    return k + 1 if k % 2 == 0 else k


def box(buf: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return buf.copy()
    k = int(radius) * 2 + 1
    out = cv2.blur(np.ascontiguousarray(buf[..., :3]), (k, k), borderType=cv2.BORDER_REFLECT)
    if buf.shape[2] == 4:
        return np.concatenate([out, buf[..., 3:4]], axis=2).astype(np.float32)
    return out.astype(np.float32)


def bilateral(buf: np.ndarray, radius: float, color_sigma: float) -> np.ndarray:
    """Edge-preserving smoothing; the basis of clarity and noise work."""
    src = np.ascontiguousarray(buf[..., :3], dtype=np.float32)
    out = cv2.bilateralFilter(src, d=-1, sigmaColor=float(color_sigma),
                              sigmaSpace=float(radius), borderType=cv2.BORDER_REFLECT)
    if buf.shape[2] == 4:
        return np.concatenate([out, buf[..., 3:4]], axis=2).astype(np.float32)
    return out.astype(np.float32)


def guided_grey(guide: np.ndarray, src: np.ndarray, radius: int, eps: float) -> np.ndarray:
    """Guided filter on single-channel data: edge-aware smoothing without the
    gradient reversal that bilateral filtering can show on strong edges."""
    r = max(1, int(radius))
    k = r * 2 + 1
    ones = np.ones((k, k), dtype=np.float32) / float(k * k)

    def mean(a):
        return cv2.filter2D(np.ascontiguousarray(a, dtype=np.float32), -1, ones,
                            borderType=cv2.BORDER_REFLECT)

    mean_g = mean(guide)
    mean_s = mean(src)
    corr_gg = mean(guide * guide)
    corr_gs = mean(guide * src)
    var_g = corr_gg - mean_g * mean_g
    cov_gs = corr_gs - mean_g * mean_s
    a = cov_gs / (var_g + float(eps))
    b = mean_s - a * mean_g
    return (mean(a) * guide + mean(b)).astype(np.float32)


def unsharp(buf: np.ndarray, radius: float, amount: float, threshold: float = 0.0,
            linear: bool = False) -> np.ndarray:
    """Classic unsharp mask.  `amount` 0..5, `threshold` 0..1 in signal units."""
    if amount <= 0 or radius <= 0:
        return buf.copy()
    rgb = buf[..., :3]
    blurred = gaussian(buf, radius, linear=linear)[..., :3]
    detail = rgb - blurred
    if threshold > 0:
        keep = np.abs(detail) >= threshold
        detail = np.where(keep, detail, 0.0)
    out = rgb + detail * float(amount)
    if buf.shape[2] == 4:
        return np.concatenate([out, buf[..., 3:4]], axis=2).astype(np.float32)
    return out.astype(np.float32)


def high_pass(buf: np.ndarray, radius: float) -> np.ndarray:
    """Centred high-pass, 0.5 being neutral grey, for high-pass sharpening."""
    blurred = gaussian(buf, radius, linear=False)[..., :3]
    return (buf[..., :3] - blurred + 0.5).astype(np.float32)


def median(buf: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return buf.copy()
    k = int(radius) * 2 + 1
    out = np.empty_like(buf[..., :3])
    for c in range(3):
        out[..., c] = ndimage.median_filter(buf[..., c], size=k, mode="reflect")
    if buf.shape[2] == 4:
        return np.concatenate([out, buf[..., 3:4]], axis=2).astype(np.float32)
    return out


def local_std(grey: np.ndarray, radius: int) -> np.ndarray:
    """Local standard deviation, used to steer noise and clarity strength."""
    k = max(1, int(radius)) * 2 + 1
    ones = np.ones((k, k), dtype=np.float32) / float(k * k)
    m = cv2.filter2D(grey, -1, ones, borderType=cv2.BORDER_REFLECT)
    m2 = cv2.filter2D(grey * grey, -1, ones, borderType=cv2.BORDER_REFLECT)
    return np.sqrt(np.maximum(m2 - m * m, 0.0)).astype(np.float32)
