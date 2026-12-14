"""Layers: raster, adjustment, group, and their masks."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import pixels as px
from .blend import BlendMode


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class LayerMask:
    """A greyscale mask, 0..1, same size as the document."""

    data: np.ndarray
    enabled: bool = True
    linked: bool = True

    @classmethod
    def opaque(cls, width: int, height: int) -> "LayerMask":
        return cls(np.ones((height, width), dtype=np.float32))

    @classmethod
    def hidden(cls, width: int, height: int) -> "LayerMask":
        return cls(np.zeros((height, width), dtype=np.float32))

    def copy(self) -> "LayerMask":
        return LayerMask(self.data.copy(), self.enabled, self.linked)


@dataclass
class Layer:
    """Common layer state.  Subclasses supply pixels or an adjustment."""

    name: str = "Layer"
    opacity: float = 1.0
    blend_mode: BlendMode = BlendMode.NORMAL
    visible: bool = True
    locked: bool = False
    mask: LayerMask | None = None
    id: str = field(default_factory=_new_id)

    #: Which palette icon to draw for this layer.
    kind: str = "raster"

    def copy(self) -> "Layer":
        raise NotImplementedError

    def effective_mask(self) -> np.ndarray | None:
        if self.mask is not None and self.mask.enabled:
            return self.mask.data
        return None


@dataclass
class RasterLayer(Layer):
    """A layer holding its own pixels, document-sized."""

    pixels: np.ndarray = None  # type: ignore[assignment]
    kind: str = "raster"

    @classmethod
    def from_image(cls, buf: np.ndarray, name: str = "Raster") -> "RasterLayer":
        assert px.is_image(buf), "layer pixels must be float32 RGBA"
        return cls(name=name, pixels=buf)

    @classmethod
    def transparent(cls, width: int, height: int, name: str = "Raster") -> "RasterLayer":
        return cls(name=name, pixels=px.new_image(width, height, (0, 0, 0, 0)))

    @classmethod
    def filled(cls, width: int, height: int, color, name: str = "Background") -> "RasterLayer":
        return cls(name=name, pixels=px.new_image(width, height, color))

    def copy(self) -> "RasterLayer":
        return RasterLayer(
            name=self.name,
            opacity=self.opacity,
            blend_mode=self.blend_mode,
            visible=self.visible,
            locked=self.locked,
            mask=self.mask.copy() if self.mask else None,
            pixels=self.pixels.copy(),
        )

    @property
    def size(self) -> tuple[int, int]:
        h, w = self.pixels.shape[:2]
        return w, h


@dataclass
class AdjustmentLayer(Layer):
    """A non-destructive adjustment applied to everything composited below.

    `op` is the registry name of an adjustment (see `borel.ops.adjust`) and
    `params` the keyword arguments handed to it.
    """

    op: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    kind: str = "adjustment"

    def copy(self) -> "AdjustmentLayer":
        return AdjustmentLayer(
            name=self.name,
            opacity=self.opacity,
            blend_mode=self.blend_mode,
            visible=self.visible,
            locked=self.locked,
            mask=self.mask.copy() if self.mask else None,
            op=self.op,
            params=dict(self.params),
        )


@dataclass
class VectorLayer(Layer):
    """A layer of editable text and shapes, rasterised on demand.

    The rendered pixels are cached against a fingerprint of the objects, so
    repainting the canvas costs nothing until something actually changes.
    """

    objects: list = field(default_factory=list)
    width: int = 0
    height: int = 0
    kind: str = "vector"

    def __post_init__(self) -> None:
        self._cache: np.ndarray | None = None
        self._cache_key: object = None

    def invalidate(self) -> None:
        self._cache = None

    def fingerprint(self) -> object:
        from dataclasses import astuple

        try:
            return tuple(astuple(obj) for obj in self.objects)
        except Exception:                      # pragma: no cover - defensive
            return tuple(id(obj) for obj in self.objects)

    def render(self, width: int, height: int) -> np.ndarray:
        from .vector import render_objects

        key = (width, height, self.fingerprint())
        cache = getattr(self, "_cache", None)
        if cache is not None and getattr(self, "_cache_key", None) == key:
            return cache
        out = render_objects(self.objects, width, height)
        self._cache = out
        self._cache_key = key
        return out

    def object_by_id(self, object_id: str):
        for obj in self.objects:
            if obj.id == object_id:
                return obj
        return None

    def copy(self) -> "VectorLayer":
        return VectorLayer(
            name=self.name,
            opacity=self.opacity,
            blend_mode=self.blend_mode,
            visible=self.visible,
            locked=self.locked,
            mask=self.mask.copy() if self.mask else None,
            objects=[o.copy() for o in self.objects],
            width=self.width,
            height=self.height,
        )


@dataclass
class GroupLayer(Layer):
    """A nested stack of layers, composited then blended as one."""

    children: list[Layer] = field(default_factory=list)
    expanded: bool = True
    kind: str = "group"

    def copy(self) -> "GroupLayer":
        return GroupLayer(
            name=self.name,
            opacity=self.opacity,
            blend_mode=self.blend_mode,
            visible=self.visible,
            locked=self.locked,
            mask=self.mask.copy() if self.mask else None,
            children=[c.copy() for c in self.children],
            expanded=self.expanded,
        )
