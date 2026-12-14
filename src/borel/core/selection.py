"""Selection state: an anti-aliased mask plus the usual set operations."""
from __future__ import annotations

from enum import Enum

import numpy as np
from scipy import ndimage


class SelectionMode(str, Enum):
    REPLACE = "Replace"
    ADD = "Add (union)"
    SUBTRACT = "Subtract"
    INTERSECT = "Intersect"
    XOR = "Exclusive Or"


class Selection:
    """A float32 (H, W) mask in 0..1.  Empty means 'everything is editable'."""

    def __init__(self, width: int, height: int, mask: np.ndarray | None = None):
        self.width = width
        self.height = height
        self._mask: np.ndarray | None = mask
        self._bounds: tuple[int, int, int, int] | None = None

    # --- state ----------------------------------------------------------

    @property
    def active(self) -> bool:
        return self._mask is not None

    @property
    def mask(self) -> np.ndarray | None:
        return self._mask

    def coverage(self) -> np.ndarray:
        """The mask, or an all-ones array when nothing is selected."""
        if self._mask is None:
            return np.ones((self.height, self.width), dtype=np.float32)
        return self._mask

    def copy(self) -> "Selection":
        return Selection(self.width, self.height, None if self._mask is None else self._mask.copy())

    def set_mask(self, mask: np.ndarray | None) -> None:
        if mask is None:
            self._mask = None
        else:
            m = np.clip(mask.astype(np.float32), 0.0, 1.0)
            self._mask = None if not m.any() else m
        self._bounds = None

    # --- set operations ---------------------------------------------------

    def combine(self, incoming: np.ndarray, mode: SelectionMode = SelectionMode.REPLACE) -> None:
        incoming = np.clip(incoming.astype(np.float32), 0.0, 1.0)
        mode = SelectionMode(mode)
        if mode is SelectionMode.REPLACE or self._mask is None:
            new = incoming if mode is not SelectionMode.SUBTRACT else np.zeros_like(incoming)
        elif mode is SelectionMode.ADD:
            new = np.maximum(self._mask, incoming)
        elif mode is SelectionMode.SUBTRACT:
            new = np.clip(self._mask - incoming, 0.0, 1.0)
        elif mode is SelectionMode.INTERSECT:
            new = np.minimum(self._mask, incoming)
        else:  # XOR
            new = np.abs(self._mask - incoming)
        self.set_mask(new)

    def select_all(self) -> None:
        self.set_mask(np.ones((self.height, self.width), dtype=np.float32))

    def select_none(self) -> None:
        self.set_mask(None)

    def invert(self) -> None:
        self.set_mask(1.0 - self.coverage())

    # --- modifiers --------------------------------------------------------

    def feather(self, radius: float) -> None:
        if self._mask is None or radius <= 0:
            return
        self.set_mask(ndimage.gaussian_filter(self._mask, sigma=float(radius) / 2.0))

    def expand(self, pixels: int) -> None:
        """Positive grows the selection, negative shrinks it."""
        if self._mask is None or pixels == 0:
            return
        size = 2 * abs(int(pixels)) + 1
        if pixels > 0:
            out = ndimage.grey_dilation(self._mask, size=(size, size))
        else:
            out = ndimage.grey_erosion(self._mask, size=(size, size))
        self.set_mask(out)

    def border(self, width: int) -> None:
        if self._mask is None or width <= 0:
            return
        size = 2 * int(width) + 1
        grown = ndimage.grey_dilation(self._mask, size=(size, size))
        shrunk = ndimage.grey_erosion(self._mask, size=(size, size))
        self.set_mask(np.clip(grown - shrunk, 0.0, 1.0))

    # --- geometry ---------------------------------------------------------

    def bounds(self) -> tuple[int, int, int, int] | None:
        """(x, y, w, h) of the selected area, or None when inactive."""
        if self._mask is None:
            return None
        if self._bounds is not None:
            return self._bounds
        rows = np.flatnonzero(self._mask.any(axis=1))
        cols = np.flatnonzero(self._mask.any(axis=0))
        if rows.size == 0 or cols.size == 0:
            self._bounds = None
            return None
        y0, y1 = int(rows[0]), int(rows[-1])
        x0, x1 = int(cols[0]), int(cols[-1])
        self._bounds = (x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        return self._bounds

    def resize(self, width: int, height: int) -> None:
        """Called when the document's own size changes."""
        if self._mask is not None:
            out = np.zeros((height, width), dtype=np.float32)
            h = min(height, self._mask.shape[0])
            w = min(width, self._mask.shape[1])
            out[:h, :w] = self._mask[:h, :w]
            self._mask = out if out.any() else None
        self.width, self.height = width, height
        self._bounds = None

    # --- helpers for drawing the marching ants ------------------------------

    def outline_mask(self) -> np.ndarray | None:
        """A 1px boolean edge of the selection, for the marquee overlay."""
        if self._mask is None:
            return None
        solid = self._mask > 0.5
        eroded = ndimage.binary_erosion(solid, border_value=0)
        return solid & ~eroded


def rect_mask(width: int, height: int, x: float, y: float, w: float, h: float,
              feather: float = 0.0, antialias: bool = True) -> np.ndarray:
    """A rectangle with sub-pixel coverage on its edges."""
    xs = np.arange(width, dtype=np.float32)
    ys = np.arange(height, dtype=np.float32)
    if antialias:
        cx = np.clip(np.minimum(xs + 1.0, x + w) - np.maximum(xs, x), 0.0, 1.0)
        cy = np.clip(np.minimum(ys + 1.0, y + h) - np.maximum(ys, y), 0.0, 1.0)
    else:
        cx = ((xs >= x) & (xs < x + w)).astype(np.float32)
        cy = ((ys >= y) & (ys < y + h)).astype(np.float32)
    mask = cy[:, None] * cx[None, :]
    if feather > 0:
        mask = ndimage.gaussian_filter(mask, sigma=feather / 2.0)
    return mask.astype(np.float32)


def ellipse_mask(width: int, height: int, cx: float, cy: float, rx: float, ry: float,
                 feather: float = 0.0, antialias: bool = True) -> np.ndarray:
    """An ellipse, anti-aliased by distance to the implicit boundary."""
    rx = max(float(rx), 1e-3)
    ry = max(float(ry), 1e-3)
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float32)
    dx = (xs + 0.5 - cx) / rx
    dy = (ys + 0.5 - cy) / ry
    d = np.sqrt(dx * dx + dy * dy)
    if antialias:
        # Scale the 1px transition band into the normalised distance field.
        px_per_unit = 1.0 / max(min(rx, ry), 1e-3)
        mask = np.clip((1.0 - d) / max(px_per_unit, 1e-6) + 0.5, 0.0, 1.0)
    else:
        mask = (d <= 1.0).astype(np.float32)
    if feather > 0:
        mask = ndimage.gaussian_filter(mask, sigma=feather / 2.0)
    return mask.astype(np.float32)


def polygon_mask(width: int, height: int, points, feather: float = 0.0,
                 supersample: int = 4) -> np.ndarray:
    """A filled polygon, anti-aliased by supersampling (even-odd rule)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter, QPolygonF, QBrush, Qt

    s = max(1, int(supersample))
    img = QImage(width * s, height * s, QImage.Format_Grayscale8)
    img.fill(0)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, False)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(Qt.white))
    poly = QPolygonF([QPointF(float(x) * s, float(y) * s) for x, y in points])
    p.drawPolygon(poly, Qt.OddEvenFill)
    p.end()

    ptr = img.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=img.sizeInBytes())
    arr = arr.reshape(img.height(), img.bytesPerLine())[:, : img.width()]
    mask = arr.astype(np.float32) / 255.0
    if s > 1:
        mask = mask.reshape(height, s, width, s).mean(axis=(1, 3))
    if feather > 0:
        mask = ndimage.gaussian_filter(mask, sigma=feather / 2.0)
    return np.ascontiguousarray(mask, dtype=np.float32)
