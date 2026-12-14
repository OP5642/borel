"""Distortion: the warp brush and the mesh warp.

Both tools work the same way underneath.  They never resample the image
repeatedly, because each resample softens it a little and those losses pile up
over a long stroke.  Instead they accumulate a *displacement field* and sample
the original pixels once, through that field.

The field is an inverse map, which is what a resampler wants: ``disp[y, x]``
says where the output pixel at (x, y) should fetch its colour from, relative to
itself.  An empty field is an untouched image.
"""
from __future__ import annotations

import numpy as np

try:
    import cv2
except ImportError:                                   # pragma: no cover
    cv2 = None

from ..core import pixels as px

#: Everything the warp brush can do, in the order the tool offers them.
WARP_MODES = ("Push", "Expand", "Contract", "Twirl right", "Twirl left",
              "Noise", "Iron out")

_MAX_TWIRL = 0.9          # radians at the centre of a full-strength dab
_MAX_SCALE = 0.6          # how far one expand/contract dab can push


def empty_field(width: int, height: int) -> np.ndarray:
    """A displacement field that changes nothing."""
    return np.zeros((int(height), int(width), 2), dtype=np.float32)


def identity_map(width: int, height: int) -> np.ndarray:
    """The sampling grid of an untouched image, as (h, w, 2) of x then y."""
    xs = np.arange(int(width), dtype=np.float32)
    ys = np.arange(int(height), dtype=np.float32)
    grid = np.empty((int(height), int(width), 2), dtype=np.float32)
    grid[..., 0] = xs[None, :]
    grid[..., 1] = ys[:, None]
    return grid


def field_to_map(field: np.ndarray) -> np.ndarray:
    """Turn a displacement field into absolute sampling coordinates."""
    height, width = field.shape[:2]
    return identity_map(width, height) + field.astype(np.float32, copy=False)


def is_empty(field: np.ndarray) -> bool:
    return not bool(np.any(np.abs(field) > 1e-4))


def remap(buf: np.ndarray, sample_map: np.ndarray, smooth: bool = True) -> np.ndarray:
    """Resample an image through absolute sampling coordinates.

    Alpha is premultiplied first, or colour from fully transparent pixels would
    bleed into the edges of anything that is only partly transparent.
    """
    if cv2 is None:                                   # pragma: no cover
        return buf
    buf = np.ascontiguousarray(buf.astype(np.float32, copy=False))
    alpha = buf[..., 3:4]
    pre = np.concatenate([buf[..., :3] * alpha, alpha], axis=2)
    flags = cv2.INTER_CUBIC if smooth else cv2.INTER_NEAREST
    out = cv2.remap(pre, sample_map[..., 0], sample_map[..., 1], flags,
                    borderMode=cv2.BORDER_REPLICATE)
    out = np.clip(out, 0.0, None)
    out_alpha = np.clip(out[..., 3:4], 0.0, 1.0)
    rgb = np.where(out_alpha > px.EPS, out[..., :3] / np.maximum(out_alpha, px.EPS),
                   0.0)
    return np.clip(np.concatenate([rgb, out_alpha], axis=2), 0.0, 1.0).astype(np.float32)


def apply_field(buf: np.ndarray, field: np.ndarray) -> np.ndarray:
    """Warp an image by a displacement field."""
    if is_empty(field):
        return buf
    return remap(buf, field_to_map(field))


# --- the warp brush -------------------------------------------------------

def _falloff(distance: np.ndarray, hardness: float) -> np.ndarray:
    """1 in the middle of the dab, easing to 0 at its edge.

    ``hardness`` is where the easing starts, so a hard brush pushes almost its
    whole footprint by the same amount and a soft one tapers from the centre.
    """
    inner = float(np.clip(hardness, 0.0, 0.99))
    t = (distance - inner) / max(1.0 - inner, 1e-6)
    t = np.clip(t, 0.0, 1.0)
    return (1.0 - t * t * (3.0 - 2.0 * t)).astype(np.float32)


def dab(field: np.ndarray, x: float, y: float, radius: float, strength: float,
        mode: str = "Push", motion: tuple = (0.0, 0.0), hardness: float = 0.5,
        rng: np.random.Generator | None = None) -> None:
    """Stamp one step of a warp stroke into the field, in place."""
    height, width = field.shape[:2]
    radius = max(float(radius), 1.0)
    amount = float(strength) / 100.0
    if amount <= 0.0:
        return

    x0 = max(0, int(np.floor(x - radius)))
    x1 = min(width, int(np.ceil(x + radius)) + 1)
    y0 = max(0, int(np.floor(y - radius)))
    y1 = min(height, int(np.ceil(y + radius)) + 1)
    if x0 >= x1 or y0 >= y1:
        return

    ys, xs = np.mgrid[y0:y1, x0:x1]
    dx = (xs - x).astype(np.float32)
    dy = (ys - y).astype(np.float32)
    distance = np.sqrt(dx * dx + dy * dy) / radius
    weight = _falloff(distance, hardness) * amount
    weight[distance > 1.0] = 0.0
    if not weight.any():
        return

    window = field[y0:y1, x0:x1]

    if mode == "Push":
        # Content follows the cursor, so the sample point trails behind it.
        window[..., 0] -= motion[0] * weight
        window[..., 1] -= motion[1] * weight
    elif mode in ("Expand", "Contract"):
        # Sampling closer to the centre magnifies; further away shrinks.
        scale = weight * _MAX_SCALE
        factor = (1.0 - scale) if mode == "Expand" else (1.0 + scale)
        window[..., 0] += dx * (factor - 1.0)
        window[..., 1] += dy * (factor - 1.0)
    elif mode in ("Twirl right", "Twirl left"):
        angle = weight * _MAX_TWIRL * (1.0 if mode == "Twirl right" else -1.0)
        cos, sin = np.cos(angle), np.sin(angle)
        window[..., 0] += (dx * cos - dy * sin) - dx
        window[..., 1] += (dx * sin + dy * cos) - dy
    elif mode == "Noise":
        generator = rng if rng is not None else np.random.default_rng()
        jitter = generator.normal(0.0, 1.0, size=(2,) + weight.shape).astype(np.float32)
        if cv2 is not None:
            blur = max(3, int(radius / 3) * 2 + 1)
            jitter[0] = cv2.GaussianBlur(jitter[0], (blur, blur), 0)
            jitter[1] = cv2.GaussianBlur(jitter[1], (blur, blur), 0)
            peak = float(np.abs(jitter).max())
            if peak > 1e-6:
                jitter /= peak
        window[..., 0] += jitter[0] * weight * radius * 0.35
        window[..., 1] += jitter[1] * weight * radius * 0.35
    elif mode == "Iron out":
        # Ease the field back towards doing nothing.
        window *= (1.0 - weight)[..., None]


def clamp_field(field: np.ndarray, limit: float) -> None:
    """Keep a field from dragging pixels in from absurdly far away."""
    np.clip(field, -float(limit), float(limit), out=field)


# --- the mesh warp --------------------------------------------------------

def mesh_nodes(width: int, height: int, columns: int, rows: int) -> np.ndarray:
    """The resting positions of a mesh, as (rows, columns, 2) of x then y."""
    columns, rows = max(int(columns), 2), max(int(rows), 2)
    xs = np.linspace(0.0, float(width) - 1.0, columns, dtype=np.float32)
    ys = np.linspace(0.0, float(height) - 1.0, rows, dtype=np.float32)
    nodes = np.empty((rows, columns, 2), dtype=np.float32)
    nodes[..., 0] = xs[None, :]
    nodes[..., 1] = ys[:, None]
    return nodes


def _spread(moved: np.ndarray, width: int, height: int) -> np.ndarray:
    """Interpolate node movements up to every pixel.

    This is done as two one-dimensional passes rather than an image resize,
    because a resize spreads values from pixel *centres* of a tiny image and
    those do not land on the node positions: the mesh would then pull the
    picture to the wrong places.  Interpolating on the node coordinates
    themselves is exact at every handle.  Splitting it by axis also keeps the
    memory down on a large photo.
    """
    from scipy.interpolate import make_interp_spline

    rows, columns = moved.shape[:2]
    xs = np.linspace(0.0, float(width) - 1.0, columns)
    ys = np.linspace(0.0, float(height) - 1.0, rows)
    out_x = np.arange(width, dtype=np.float64)
    out_y = np.arange(height, dtype=np.float64)

    # Cubic where there are enough nodes for it, otherwise the best fit that
    # the mesh supports.
    along_x = make_interp_spline(xs, moved.astype(np.float64), k=min(3, columns - 1),
                                 axis=1)(out_x)
    dense = make_interp_spline(ys, along_x, k=min(3, rows - 1), axis=0)(out_y)
    return np.ascontiguousarray(dense.astype(np.float32))


def mesh_field(nodes: np.ndarray, width: int, height: int,
               iterations: int = 12) -> np.ndarray:
    """Turn dragged mesh nodes into the sampling field a resampler needs.

    Dragging a handle says "the picture here should end up there", which is a
    forward map, while resampling asks the opposite question: for each output
    pixel, where does its colour come from.  Spreading the handle movements
    over the image and then solving ``s = q - d(s)`` by repeated substitution
    answers it.

    The substitution only settles while neighbouring handles stay reasonably
    close together; :func:`clamp_nodes` is what keeps them there, so the two
    belong together.  Reading the mesh backwards instead would always be
    stable but the picture then lags behind the handle - about half the
    distance on a firm pull - which feels broken to drag.
    """
    rows, columns = nodes.shape[:2]
    rest = mesh_nodes(width, height, columns, rows)
    moved = (nodes - rest).astype(np.float32)
    if not np.any(np.abs(moved) > 1e-4):
        return empty_field(width, height)

    forward = _spread(moved, width, height)
    field = -forward.copy()
    grid = identity_map(width, height)
    relaxation = 0.6
    for _ in range(max(int(iterations), 1)):
        probe = grid + field
        sampled = cv2.remap(forward, probe[..., 0], probe[..., 1], cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_REPLICATE)
        field += relaxation * (-sampled.astype(np.float32) - field)
    return field


def clamp_nodes(nodes: np.ndarray, width: int, height: int,
                index: tuple | None = None, spread: float = 0.55) -> None:
    """Keep neighbouring handles from pulling too far apart, in place.

    The limit is on the *difference* between what neighbouring handles have
    been moved by, not on how far any one of them has travelled.  Drag a whole
    region and every difference stays zero, so the picture can be pushed as
    far as you like; it is only a single handle yanked away from the ones
    beside it that is held back, and that is exactly the case where the mesh
    folds over itself and the picture tears.
    """
    rows, columns = nodes.shape[:2]
    if rows < 2 or columns < 2:
        return
    rest = mesh_nodes(width, height, columns, rows)
    moved = nodes - rest
    limit_x = abs(float(rest[0, 1, 0] - rest[0, 0, 0])) * spread
    limit_y = abs(float(rest[1, 0, 1] - rest[0, 0, 1])) * spread

    targets = [index] if index is not None else [(r, c) for r in range(rows)
                                                 for c in range(columns)]
    for row, col in targets:
        here = moved[row, col].copy()
        for dr, dc in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            r, c = row + dr, col + dc
            if 0 <= r < rows and 0 <= c < columns:
                other = moved[r, c]
                here[0] = np.clip(here[0], other[0] - limit_x, other[0] + limit_x)
                here[1] = np.clip(here[1], other[1] - limit_y, other[1] + limit_y)
        moved[row, col] = here
        nodes[row, col] = rest[row, col] + here


def warp_mesh(buf: np.ndarray, nodes: np.ndarray) -> np.ndarray:
    """Warp an image by a dragged mesh."""
    height, width = buf.shape[:2]
    return apply_field(buf, mesh_field(nodes, width, height))


def apply_field_region(buf: np.ndarray, field: np.ndarray, x0: int, y0: int,
                       x1: int, y1: int) -> np.ndarray:
    """Warp only part of an image, still sampling from all of it.

    A warp brush dab only disturbs its own footprint, so redoing the whole
    picture after every dab would be wasted work; the stroke stays responsive
    on a large photo by resampling just the part that moved.  The source is
    the full image, so content can still be dragged in from outside the patch.
    """
    if cv2 is None:                                   # pragma: no cover
        return buf[y0:y1, x0:x1]
    height, width = buf.shape[:2]
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(width, int(x1)), min(height, int(y1))
    if x0 >= x1 or y0 >= y1:
        return np.empty((0, 0, 4), dtype=np.float32)
    patch = field[y0:y1, x0:x1]
    xs = np.arange(x0, x1, dtype=np.float32)[None, :] + patch[..., 0]
    ys = np.arange(y0, y1, dtype=np.float32)[:, None] + patch[..., 1]
    return remap(buf, np.stack([xs, ys], axis=2))


def downscale_nodes(nodes: np.ndarray, width: int, height: int,
                    small_width: int, small_height: int) -> np.ndarray:
    """The same mesh, expressed for a smaller copy of the image."""
    scale_x = (small_width - 1) / max(width - 1, 1)
    scale_y = (small_height - 1) / max(height - 1, 1)
    out = nodes.astype(np.float32).copy()
    out[..., 0] *= scale_x
    out[..., 1] *= scale_y
    return out
