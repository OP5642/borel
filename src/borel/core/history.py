"""Undo/redo, modelled as a stack of reversible commands.

Pixel edits are stored as region snapshots rather than whole-image copies, so
a brush stroke on a 40-megapixel file costs only the bytes it touched.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np


class Command:
    """Base class: `undo` must exactly reverse whatever `redo` does."""

    label = "Action"
    #: Commands with a matching merge key, applied back to back within the
    #: coalesce window, collapse into one history entry (slider drags).
    merge_key: str | None = None

    def redo(self) -> None:
        raise NotImplementedError

    def undo(self) -> None:
        raise NotImplementedError

    def merge(self, other: "Command") -> bool:
        return False


@dataclass
class PixelPatch(Command):
    """Restores a rectangular region of a layer's pixels."""

    layer_pixels: np.ndarray
    x: int
    y: int
    before: np.ndarray
    after: np.ndarray
    label: str = "Paint"
    on_change: Callable[[], None] | None = None

    def _blit(self, data: np.ndarray) -> None:
        h, w = data.shape[:2]
        self.layer_pixels[self.y : self.y + h, self.x : self.x + w] = data
        if self.on_change:
            self.on_change()

    def redo(self) -> None:
        self._blit(self.after)

    def undo(self) -> None:
        self._blit(self.before)


@dataclass
class CallbackCommand(Command):
    """Generic command built from two closures."""

    do_fn: Callable[[], None]
    undo_fn: Callable[[], None]
    label: str = "Action"
    merge_key: str | None = None

    def redo(self) -> None:
        self.do_fn()

    def undo(self) -> None:
        self.undo_fn()

    def merge(self, other: "Command") -> bool:
        if (
            self.merge_key is not None
            and isinstance(other, CallbackCommand)
            and other.merge_key == self.merge_key
        ):
            # Keep our original undo (the older state), take their redo.
            self.do_fn = other.do_fn
            return True
        return False


@dataclass
class CompoundCommand(Command):
    """Several commands that undo and redo as a single history entry."""

    commands: list[Command] = field(default_factory=list)
    label: str = "Action"

    def redo(self) -> None:
        for c in self.commands:
            c.redo()

    def undo(self) -> None:
        for c in reversed(self.commands):
            c.undo()


class History:
    """A bounded undo stack with a redo branch."""

    def __init__(self, limit: int = 100, on_change: Callable[[], None] | None = None):
        self.limit = limit
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self.on_change = on_change

    # --- queries ---------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def last(self) -> "Command | None":
        """The most recent command, or None. Lets a tool tell whether its own
        last edit is still the newest thing that happened."""
        return self._undo[-1] if self._undo else None

    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1].label if self._redo else ""

    def entries(self) -> list[str]:
        """Newest first, for the History palette."""
        return [c.label for c in reversed(self._undo)]

    # --- mutation ----------------------------------------------------------

    def push(self, command: Command, run: bool = True) -> None:
        """Add a command, optionally performing it first."""
        if run:
            command.redo()
        if self._undo and self._undo[-1].merge(command):
            self._redo.clear()
            self._notify()
            return
        self._undo.append(command)
        if len(self._undo) > self.limit:
            del self._undo[: len(self._undo) - self.limit]
        self._redo.clear()
        self._notify()

    def undo(self) -> str:
        if not self._undo:
            return ""
        cmd = self._undo.pop()
        cmd.undo()
        self._redo.append(cmd)
        self._notify()
        return cmd.label

    def redo(self) -> str:
        if not self._redo:
            return ""
        cmd = self._redo.pop()
        cmd.redo()
        self._undo.append(cmd)
        self._notify()
        return cmd.label

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._notify()

    def _notify(self) -> None:
        if self.on_change:
            self.on_change()
