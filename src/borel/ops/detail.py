"""Sharpness, softness and noise adjustments."""
from __future__ import annotations

import cv2
import numpy as np
from scipy import ndimage

from ..core import pixels as px
from . import color_math as cm
from . import filters as flt
from .registry import Param, adjustment


# --------------------------------------------------------------- sharpen

@adjustment(
    "unsharp_mask", "Unsharp Mask",
    menu=("Adjust", "Sharpness", "Unsharp Mask"),
    params=[
        Param("radius", "Radius", "float", 2.0, 0.1, 100.0, 0.1, 2, suffix=" px"),
        Param("strength", "Strength", "int", 50, 1, 500, suffix="%"),
        Param("clipping", "Clipping", "int", 5, 0, 100,
              hint="Ignores differences smaller than this, so noise is not sharpened."),
        Param("luminance_only", "Luminance only", "bool", True,
              hint="Sharpens detail without exaggerating colour fringes."),
    ],
    hint="The standard sharpening control: radius, strength and a noise threshold.",
)
def unsharp_mask(buf, radius=2.0, strength=50, clipping=5, luminance_only=True):
    amount = float(strength) / 100.0
    thr = float(clipping) / 255.0
    if amount <= 0:
        return buf.copy()
    if luminance_only:
        y = px.luma(buf)
        blurred = flt.gaussian_grey(y, float(radius))
        detail = y - blurred
        if thr > 0:
            detail = np.where(np.abs(detail) >= thr, detail, 0.0)
        new_y = np.clip(y + detail * amount, 0.0, 1.0)
        return np.clip(cm.rescale_luminance(buf, new_y, y), 0.0, 1.0)
    return np.clip(flt.unsharp(buf, float(radius), amount, thr), 0.0, 1.0)


@adjustment(
    "high_pass_sharpen", "High Pass Sharpen",
    menu=("Adjust", "Sharpness", "High Pass Sharpen"),
    params=[
        Param("radius", "Radius", "float", 10.0, 0.5, 200.0, 0.5, 1, suffix=" px"),
        Param("strength", "Strength", "int", 50, 1, 100, suffix="%"),
        Param("blend_mode", "Blend mode", "choice", "Hard Light",
              choices=("Overlay", "Hard Light", "Soft Light")),
    ],
    hint="Sharpens broad edges without the halos of a small-radius unsharp mask.",
)
def high_pass_sharpen(buf, radius=10.0, strength=50, blend_mode="Hard Light"):
    from ..core.blend import BlendMode, blend_rgb

    hp = flt.high_pass(buf, float(radius))
    grey = px.luma(hp)
    hp_grey = np.repeat(grey[..., None], 3, axis=2)
    mode = {"Overlay": BlendMode.OVERLAY, "Hard Light": BlendMode.HARD_LIGHT,
            "Soft Light": BlendMode.SOFT_LIGHT}[blend_mode]
    blended = blend_rgb(mode, np.clip(buf[..., :3], 0.0, 1.0), np.clip(hp_grey, 0.0, 1.0))
    s = float(strength) / 100.0
    out = buf[..., :3] + (blended - buf[..., :3]) * s
    return cm.with_alpha(np.clip(out, 0.0, 1.0), buf)


@adjustment(
    "sharpen", "Sharpen", menu=("Adjust", "Sharpness", "Sharpen"), params=[],
)
def sharpen(buf):
    return unsharp_mask(buf, radius=1.0, strength=60, clipping=3)


@adjustment(
    "sharpen_more", "Sharpen More", menu=("Adjust", "Sharpness", "Sharpen More"), params=[],
)
def sharpen_more(buf):
    return unsharp_mask(buf, radius=1.4, strength=140, clipping=2)


# ---------------------------------------------------------------- soften

@adjustment(
    "soften", "Soften", menu=("Adjust", "Softness", "Soften"), params=[],
)
def soften(buf):
    return flt.gaussian(buf, 0.8)


@adjustment(
    "soften_more", "Soften More", menu=("Adjust", "Softness", "Soften More"), params=[],
)
def soften_more(buf):
    return flt.gaussian(buf, 1.8)


@adjustment(
    "soft_focus", "Soft Focus",
    menu=("Adjust", "Softness", "Soft Focus"),
    params=[
        Param("softness", "Softness", "int", 50, 0, 100),
        Param("halo_amount", "Halo amount", "int", 30, 0, 100),
        Param("halo_size", "Halo size", "float", 20.0, 1.0, 100.0, 0.5, 1, suffix=" px"),
        Param("include_scattered", "Include scattered light", "bool", True),
    ],
    hint="A diffusion-filter look: soft overall, with light blooming from the "
         "highlights.",
)
def soft_focus(buf, softness=50, halo_amount=30, halo_size=20.0,
               include_scattered=True):
    s = float(softness) / 100.0
    base = buf[..., :3]
    blurred = flt.gaussian(buf, 1.0 + 6.0 * s, linear=True)[..., :3]
    out = base + (blurred - base) * (0.35 + 0.5 * s)
    if halo_amount > 0 and include_scattered:
        y = px.luma(buf)
        highlights = np.clip((y - 0.6) / 0.4, 0.0, 1.0)
        bloom_src = base * highlights[..., None]
        bloom = flt.gaussian(cm.with_alpha(bloom_src, buf), float(halo_size),
                            linear=True)[..., :3]
        out = out + bloom * (float(halo_amount) / 100.0) * 0.9
    return cm.with_alpha(np.clip(out, 0.0, 1.0), buf)


# ----------------------------------------------------------------- noise

@adjustment(
    "digital_noise_removal", "Digital Noise Removal",
    menu=("Adjust", "Add/Remove Noise", "Digital Noise Removal"),
    dialog="NoiseRemovalDialog",
    params=[
        Param("luminance", "Luminance noise", "int", 30, 0, 100,
              hint="Smooths brightness grain while protecting edges."),
        Param("color", "Color noise", "int", 50, 0, 100,
              hint="Removes the coloured blotches typical of high ISO."),
        Param("detail", "Preserve detail", "int", 50, 0, 100),
        Param("sharpen_after", "Sharpening", "int", 0, 0, 100),
    ],
    hint="Separates luminance from chroma noise, as high-ISO work needs.",
)
def digital_noise_removal(buf, luminance=30, color=50, detail=50, sharpen_after=0):
    if luminance <= 0 and color <= 0 and sharpen_after <= 0:
        return buf.copy()
    lum_amount = float(luminance) / 100.0
    col_amount = float(color) / 100.0
    keep = float(detail) / 100.0

    h, s, l = cm.rgb_to_hsl(buf)
    y = px.luma(buf)

    if lum_amount > 0:
        # Edge-aware smoothing of luminance only; eps sets how much structure
        # counts as signal rather than grain.
        eps = (0.0006 + 0.012 * lum_amount) * (1.2 - keep)
        radius = int(1 + round(3 * lum_amount))
        smooth_y = flt.guided_grey(y, y, radius=radius, eps=max(eps, 1e-5))
        new_y = y + (smooth_y - y) * lum_amount
    else:
        new_y = y

    out = cm.rescale_luminance(buf, np.clip(new_y, 0.0, 1.0), y)

    if col_amount > 0:
        # Chroma carries almost no real detail, so it tolerates heavy blurring.
        hh, ss, ll = cm.rgb_to_hsl(out)
        sigma = 1.0 + 6.0 * col_amount
        # Blur hue as a vector to avoid wrap-around artefacts at red.
        rad = np.deg2rad(hh)
        hx = flt.gaussian_grey(np.cos(rad) * ss, sigma)
        hy = flt.gaussian_grey(np.sin(rad) * ss, sigma)
        new_s = np.sqrt(hx * hx + hy * hy)
        new_h = np.rad2deg(np.arctan2(hy, hx)) % 360.0
        ss = ss + (np.clip(new_s, 0.0, 1.0) - ss) * col_amount
        out = cm.with_alpha(cm.hsl_to_rgb(new_h, ss, ll), out)

    if sharpen_after > 0:
        out = unsharp_mask(out, radius=1.0, strength=int(sharpen_after), clipping=6)
    return np.clip(out, 0.0, 1.0)


@adjustment(
    "one_step_noise_removal", "One Step Noise Removal",
    menu=("Adjust", "One Step Noise Removal"), params=[],
)
def one_step_noise_removal(buf):
    return digital_noise_removal(buf, luminance=35, color=55, detail=55)


@adjustment(
    "despeckle", "Despeckle",
    menu=("Adjust", "Add/Remove Noise", "Despeckle"), params=[],
    hint="Removes isolated speckles while leaving edges intact.",
)
def despeckle(buf):
    med = flt.median(buf, 1)
    diff = np.abs(buf[..., :3] - med[..., :3]).max(axis=-1)
    speck = (diff > 0.08)[..., None]
    out = np.where(speck, med[..., :3], buf[..., :3])
    return cm.with_alpha(out, buf)


@adjustment(
    "salt_and_pepper", "Salt and Pepper Filter",
    menu=("Adjust", "Add/Remove Noise", "Salt and Pepper Filter"),
    params=[
        Param("speck_size", "Speck size", "int", 3, 1, 15, suffix=" px"),
        Param("sensitivity", "Sensitivity to specks", "int", 10, 1, 100),
        Param("include_all_lower", "Include all lower speck sizes", "bool", True),
        Param("aggressive", "Aggressive action", "bool", False),
    ],
)
def salt_and_pepper(buf, speck_size=3, sensitivity=10, include_all_lower=True,
                    aggressive=False):
    radius = max(1, int(speck_size) // 2)
    sizes = range(1, radius + 1) if include_all_lower else (radius,)
    thr = float(sensitivity) / 100.0 * (0.5 if aggressive else 1.0)
    out = buf.copy()
    for r in sizes:
        med = flt.median(out, r)
        diff = np.abs(out[..., :3] - med[..., :3]).max(axis=-1)
        hit = (diff > thr * 0.5)[..., None]
        out[..., :3] = np.where(hit, med[..., :3], out[..., :3])
    return out


@adjustment(
    "median_filter", "Median Filter",
    menu=("Adjust", "Add/Remove Noise", "Median Filter"),
    params=[Param("filter_aperture", "Filter aperture", "int", 3, 3, 31, 2)],
)
def median_filter(buf, filter_aperture=3):
    return flt.median(buf, max(1, int(filter_aperture) // 2))


@adjustment(
    "edge_preserving_smooth", "Edge Preserving Smooth",
    menu=("Adjust", "Add/Remove Noise", "Edge Preserving Smooth"),
    params=[Param("amount", "Amount of smoothing", "int", 7, 1, 100)],
)
def edge_preserving_smooth(buf, amount=7):
    a = float(amount) / 100.0
    return np.clip(flt.bilateral(buf, radius=1.0 + 8.0 * a, color_sigma=0.02 + 0.18 * a), 0.0, 1.0)


@adjustment(
    "texture_preserving_smooth", "Texture Preserving Smooth",
    menu=("Adjust", "Add/Remove Noise", "Texture Preserving Smooth"),
    params=[Param("amount", "Amount of smoothing", "int", 50, 1, 100)],
    hint="Smooths flat areas but leaves textured ones alone.",
)
def texture_preserving_smooth(buf, amount=50):
    a = float(amount) / 100.0
    y = px.luma(buf)
    texture = flt.local_std(y, 2)
    # Smooth where there is little local variation; keep where there is texture.
    weight = (1.0 - cm.smoothstep(0.01, 0.06, texture)) * a
    smooth = flt.gaussian(buf, 1.0 + 2.5 * a, linear=False)[..., :3]
    out = buf[..., :3] + (smooth - buf[..., :3]) * weight[..., None]
    return cm.with_alpha(np.clip(out, 0.0, 1.0), buf)


@adjustment(
    "jpeg_artifact_removal", "JPEG Artifact Removal",
    menu=("Adjust", "Add/Remove Noise", "JPEG Artifact Removal"),
    params=[
        Param("strength", "Strength of correction", "choice", "Normal",
              choices=("Low", "Normal", "High", "Maximum")),
        Param("crispness", "Crispness", "int", 50, 0, 100),
    ],
    hint="Softens 8x8 block edges and mosquito noise around contours.",
)
def jpeg_artifact_removal(buf, strength="Normal", crispness=50):
    level = {"Low": 0.25, "Normal": 0.5, "High": 0.75, "Maximum": 1.0}[strength]
    smoothed = flt.bilateral(buf, radius=2.0 + 4.0 * level, color_sigma=0.03 + 0.1 * level)
    y = px.luma(buf)
    # Blocking shows up as low local variance bounded by hard steps; target
    # the flat interiors and leave genuine detail.
    flatness = 1.0 - cm.smoothstep(0.004, 0.03, flt.local_std(y, 3))
    out = buf[..., :3] + (smoothed[..., :3] - buf[..., :3]) * flatness[..., None]
    out = cm.with_alpha(np.clip(out, 0.0, 1.0), buf)
    if crispness:
        out = unsharp_mask(out, radius=1.0, strength=int(crispness), clipping=8)
    return out


@adjustment(
    "add_noise", "Add Noise",
    menu=("Adjust", "Add/Remove Noise", "Add Noise"),
    params=[
        Param("noise", "Noise", "int", 10, 1, 100, suffix="%"),
        Param("pattern", "Noise pattern", "choice", "Gaussian",
              choices=("Random", "Uniform", "Gaussian")),
        Param("monochrome", "Monochrome", "bool", True),
    ],
)
def add_noise(buf, noise=10, pattern="Gaussian", monochrome=True):
    amount = float(noise) / 100.0 * 0.5
    shape = buf.shape[:2] + ((1,) if monochrome else (3,))
    rng = np.random.default_rng()
    if pattern == "Gaussian":
        n = rng.normal(0.0, amount * 0.4, size=shape).astype(np.float32)
    elif pattern == "Uniform":
        n = rng.uniform(-amount, amount, size=shape).astype(np.float32)
    else:
        n = (rng.random(shape).astype(np.float32) - 0.5) * 2.0 * amount
    out = np.clip(buf[..., :3] + n, 0.0, 1.0)
    return cm.with_alpha(out, buf)


# ----------------------------------------------------------- depth of field

@adjustment(
    "depth_of_field", "Depth of Field",
    menu=("Adjust", "Depth of Field"),
    dialog="DepthOfFieldDialog",
    params=[
        Param("blur", "Blur", "int", 30, 0, 100),
        Param("aperture", "Aperture", "int", 50, 0, 100),
        Param("shape", "Focus area", "choice", "Circular",
              choices=("Circular", "Rectangular")),
        Param("feather", "Feather edge", "int", 40, 0, 100, suffix="%"),
        Param("center_x", "Centre X", "float", 0.5, 0.0, 1.0, 0.01, 2),
        Param("center_y", "Centre Y", "float", 0.5, 0.0, 1.0, 0.01, 2),
        Param("size", "Area size", "float", 0.45, 0.05, 1.0, 0.01, 2),
    ],
    hint="Keeps a chosen area sharp and blurs the rest, imitating a wide aperture.",
)
def depth_of_field(buf, blur=30, aperture=50, shape="Circular", feather=40,
                   center_x=0.5, center_y=0.5, size=0.45):
    if blur <= 0:
        return buf.copy()
    h, w = buf.shape[:2]
    radius = (float(blur) / 100.0) * (min(h, w) / 40.0)
    blurred = _lens_blur(buf, radius, float(aperture) / 100.0)

    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = float(center_x) * w, float(center_y) * h
    half = float(size) * min(h, w) * 0.5
    soft = max(half * (float(feather) / 100.0), 1.0)
    if shape == "Circular":
        d = np.sqrt(((xs - cx) / max(half, 1.0)) ** 2 + ((ys - cy) / max(half, 1.0)) ** 2)
        mask = 1.0 - cm.smoothstep(1.0, 1.0 + soft / max(half, 1.0), d)
    else:
        dx = np.abs(xs - cx) - half
        dy = np.abs(ys - cy) - half
        d = np.maximum(dx, dy)
        mask = 1.0 - cm.smoothstep(0.0, soft, d)
    out = blurred[..., :3] + (buf[..., :3] - blurred[..., :3]) * mask[..., None]
    return cm.with_alpha(np.clip(out, 0.0, 1.0), buf)


def _lens_blur(buf: np.ndarray, radius: float, aperture: float) -> np.ndarray:
    """Disc-kernel blur in linear light, so highlights bloom into bokeh discs
    the way a real lens renders them rather than smearing like a Gaussian."""
    if radius < 0.5:
        return buf.copy()
    r = int(round(radius))
    size = r * 2 + 1
    ys, xs = np.mgrid[-r : r + 1, -r : r + 1].astype(np.float32)
    d = np.sqrt(xs * xs + ys * ys)
    kernel = np.clip(r + 0.5 - d, 0.0, 1.0)
    if aperture < 0.5:
        # A narrower aperture gives a softer, more Gaussian falloff.
        kernel *= np.exp(-(d ** 2) / (2.0 * max(r * (0.4 + aperture), 0.5) ** 2))
    total = kernel.sum()
    if total <= 0:
        return buf.copy()
    kernel = (kernel / total).astype(np.float32)
    lin = px.to_linear(buf[..., :3])
    out = cv2.filter2D(np.ascontiguousarray(lin), -1, kernel,
                       borderType=cv2.BORDER_REFLECT)
    return cm.with_alpha(px.from_linear(np.clip(out, 0.0, 4.0)), buf)
