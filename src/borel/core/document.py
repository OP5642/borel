"""The Document: a layer stack, a selection, colour state, and a compositor."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import pixels as px
from .blend import BlendMode, blend_rgb
from .layer import AdjustmentLayer, GroupLayer, Layer, RasterLayer, VectorLayer
from .selection import Selection


def _over(base: np.ndarray, src: np.ndarray, mode: BlendMode, alpha: np.ndarray) -> np.ndarray:
    """Composite `src` over `base` (both straight-alpha RGBA) with `alpha`
    already folded in (opacity x layer alpha x mask x selection)."""
    base_rgb = base[..., :3]
    base_a = base[..., 3:4]
    src_rgb = src[..., :3]

    # Blend modes act on the backdrop only where the backdrop exists; where it
    # is transparent the source colour passes through unchanged.
    blended = blend_rgb(mode, np.clip(base_rgb, 0.0, 1.0), np.clip(src_rgb, 0.0, 1.0))
    src_rgb = src_rgb + base_a * (blended - src_rgb)

    out_a = alpha + base_a * (1.0 - alpha)
    safe = np.maximum(out_a, px.EPS)
    out_rgb = (src_rgb * alpha + base_rgb * base_a * (1.0 - alpha)) / safe
    out = np.concatenate([out_rgb, out_a], axis=2)
    return np.where(out_a > px.EPS, out, 0.0).astype(np.float32)


@dataclass
class Document:
    width: int
    height: int
    layers: list[Layer] = field(default_factory=list)
    active_index: int = 0
    selection: Selection = None  # type: ignore[assignment]
    path: Path | None = None
    #: ICC profile bytes for the working space, None meaning sRGB.
    profile: bytes | None = None
    profile_name: str = "sRGB IEC61966-2.1"
    dirty: bool = False
    #: Resolution in pixels per inch, carried through on save.
    dpi: float = 72.0

    def __post_init__(self) -> None:
        if self.selection is None:
            self.selection = Selection(self.width, self.height)
        self._cache: np.ndarray | None = None
        self._cache_key: object = None

    # --- construction ---------------------------------------------------

    @classmethod
    def blank(cls, width: int, height: int, color=(1.0, 1.0, 1.0, 1.0)) -> "Document":
        doc = cls(width, height)
        doc.layers = [RasterLayer.filled(width, height, color, name="Background")]
        return doc

    @classmethod
    def from_image(cls, buf: np.ndarray, name: str = "Background") -> "Document":
        h, w = buf.shape[:2]
        doc = cls(w, h)
        doc.layers = [RasterLayer.from_image(buf, name=name)]
        return doc

    # --- layer access -----------------------------------------------------

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    @property
    def active_layer(self) -> Layer | None:
        if not self.layers:
            return None
        i = max(0, min(self.active_index, len(self.layers) - 1))
        return self.layers[i]

    def layer_by_id(self, layer_id: str) -> Layer | None:
        def walk(items):
            for it in items:
                if it.id == layer_id:
                    return it
                if isinstance(it, GroupLayer):
                    found = walk(it.children)
                    if found:
                        return found
            return None

        return walk(self.layers)

    def add_layer(self, layer: Layer, index: int | None = None) -> int:
        if index is None:
            index = self.active_index + 1 if self.layers else 0
        index = max(0, min(index, len(self.layers)))
        self.layers.insert(index, layer)
        self.active_index = index
        self.touch()
        return index

    def remove_layer(self, index: int) -> Layer | None:
        if len(self.layers) <= 1 or not (0 <= index < len(self.layers)):
            return None
        layer = self.layers.pop(index)
        self.active_index = max(0, min(self.active_index, len(self.layers) - 1))
        self.touch()
        return layer

    def move_layer(self, src: int, dst: int) -> None:
        if not (0 <= src < len(self.layers)):
            return
        dst = max(0, min(dst, len(self.layers) - 1))
        layer = self.layers.pop(src)
        self.layers.insert(dst, layer)
        self.active_index = dst
        self.touch()

    # --- cache ------------------------------------------------------------

    def touch(self) -> None:
        """Invalidate the composite cache and mark the document modified."""
        self._cache = None
        self.dirty = True

    def _stack_key(self) -> object:
        """A cheap fingerprint of everything that affects the composite."""
        def key_for(layer: Layer):
            base = (
                layer.id,
                layer.visible,
                round(layer.opacity, 4),
                str(layer.blend_mode),
                layer.mask is not None and layer.mask.enabled,
                id(layer.mask.data) if layer.mask is not None else 0,
            )
            if isinstance(layer, AdjustmentLayer):
                return base + (layer.op, tuple(sorted((k, _hashable(v)) for k, v in layer.params.items())))
            if isinstance(layer, GroupLayer):
                return base + tuple(key_for(c) for c in layer.children)
            if isinstance(layer, VectorLayer):
                return base + (layer.fingerprint(),)
            return base + (id(layer.pixels), layer.pixels.ctypes.data)

        return tuple(key_for(l) for l in self.layers)

    # --- compositing --------------------------------------------------------

    def composite(self, force: bool = False) -> np.ndarray:
        """Flatten the visible stack to a float32 RGBA image."""
        key = self._stack_key()
        if not force and self._cache is not None and key == self._cache_key:
            return self._cache
        out = self._composite_list(self.layers)
        self._cache = out
        self._cache_key = key
        return out

    def _composite_list(self, layers: list[Layer]) -> np.ndarray:
        out = px.new_image(self.width, self.height, (0.0, 0.0, 0.0, 0.0))
        for layer in layers:
            if not layer.visible or layer.opacity <= 0.0:
                continue
            out = self._apply_layer(out, layer)
        return out

    def _apply_layer(self, base: np.ndarray, layer: Layer) -> np.ndarray:
        from ..ops import adjust as adjust_ops  # local import avoids a cycle

        if isinstance(layer, GroupLayer):
            if not layer.children:
                return base
            src = self._composite_list(layer.children)
        elif isinstance(layer, VectorLayer):
            src = layer.render(self.width, self.height)
        elif isinstance(layer, AdjustmentLayer):
            src = adjust_ops.apply(layer.op, base, **layer.params)
            # An adjustment covers exactly the pixels it was handed.
            src = np.concatenate([src[..., :3], base[..., 3:4]], axis=2)
        else:
            src = layer.pixels
            if src.shape[:2] != (self.height, self.width):
                src = _fit(src, self.width, self.height)

        alpha = src[..., 3:4] * float(layer.opacity)
        mask = layer.effective_mask()
        if mask is not None:
            if mask.shape != (self.height, self.width):
                mask = _fit_grey(mask, self.width, self.height)
            alpha = alpha * mask[..., None]
        return _over(base, src, layer.blend_mode, alpha.astype(np.float32))

    # --- flattened helpers ----------------------------------------------

    def flattened_rgb(self) -> np.ndarray:
        """Composite over white, for export to formats without alpha."""
        comp = self.composite()
        a = comp[..., 3:4]
        return (comp[..., :3] * a + (1.0 - a)).astype(np.float32)


def _hashable(v):
    if isinstance(v, np.ndarray):
        return (v.shape, v.tobytes()[:256])
    if isinstance(v, (list, tuple)):
        return tuple(_hashable(x) for x in v)
    if isinstance(v, dict):
        return tuple(sorted((k, _hashable(x)) for k, x in v.items()))
    return v


def _fit(buf: np.ndarray, width: int, height: int) -> np.ndarray:
    """Place a differently sized buffer into the document frame, top-left."""
    out = px.new_image(width, height, (0, 0, 0, 0))
    h = min(height, buf.shape[0])
    w = min(width, buf.shape[1])
    out[:h, :w] = buf[:h, :w]
    return out


def _fit_grey(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    out = np.zeros((height, width), dtype=np.float32)
    h = min(height, mask.shape[0])
    w = min(width, mask.shape[1])
    out[:h, :w] = mask[:h, :w]
    return out
