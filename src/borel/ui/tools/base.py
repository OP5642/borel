"""Tool framework.

A tool declares its options the same way an adjustment declares parameters, so
the Tool Options bar is built from the declaration rather than hand-assembled
for each tool.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor

from ...ops.registry import Param

TOOLS: dict[str, type["Tool"]] = {}
#: Tool groups share a slot in the tool palette, with a flyout for the rest.
GROUPS: list[tuple[str, list[str]]] = []


def register_tool(cls: type["Tool"]) -> type["Tool"]:
    TOOLS[cls.name] = cls
    return cls


class Tool:
    """Base class.  Coordinates arrive in image space as floats."""

    name = "tool"
    label = "Tool"
    icon = "brush"
    shortcut = ""
    group = ""
    hint = ""
    #: Options shown in the Tool Options bar.
    params: list[Param] = []
    #: Painting tools want the layer's pixels; selection tools do not.
    needs_raster = False

    def __init__(self, app):
        self.app = app
        self.options: dict[str, Any] = {p.name: p.default for p in self.params}

    # --- lifecycle ------------------------------------------------------

    def activate(self, canvas) -> None:
        pass

    def deactivate(self, canvas) -> None:
        pass

    def cursor(self) -> QCursor:
        return QCursor(Qt.CrossCursor)

    # --- input ----------------------------------------------------------

    def mouse_press(self, canvas, pos, event) -> None:
        pass

    def mouse_move(self, canvas, pos, event) -> None:
        pass

    def mouse_release(self, canvas, pos, event) -> None:
        pass

    def double_click(self, canvas, pos, event) -> None:
        pass

    def key_press(self, canvas, event) -> bool:
        """Return True when the tool has consumed the key."""
        return False

    def paint_overlay(self, painter, canvas) -> None:
        pass

    # --- helpers for subclasses -------------------------------------------

    @property
    def doc(self):
        return self.app.document

    def status(self, text: str) -> None:
        self.app.show_status(text)

    def option(self, name, default=None):
        return self.options.get(name, default)

    def active_raster(self):
        """The active layer if it holds pixels, otherwise None plus a message."""
        from ...core.layer import RasterLayer

        layer = self.doc.active_layer if self.doc else None
        if not isinstance(layer, RasterLayer):
            self.status("This tool needs a raster layer. Select one in the Layers palette.")
            return None
        if layer.locked:
            self.status(f"Layer “{layer.name}” is locked.")
            return None
        return layer

    def selection_coverage(self) -> np.ndarray | None:
        sel = self.doc.selection
        return sel.mask if sel.active else None
