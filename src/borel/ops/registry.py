"""Registry of adjustments.

Every adjustment declares its parameters, which lets Borel build the dialog,
the adjustment-layer properties panel and the scripting interface from one
description instead of three.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np


@dataclass
class Param:
    """One control in an adjustment dialog."""

    name: str
    label: str
    kind: str = "float"          # float | int | bool | choice | color | curve | points
    default: Any = 0.0
    minimum: float = -100.0
    maximum: float = 100.0
    step: float = 1.0
    decimals: int = 0
    suffix: str = ""
    choices: tuple[str, ...] = ()
    #: Optional group heading, so dialogs can box related controls.
    group: str = ""
    #: Shown as a tooltip and in the Learning Center.
    hint: str = ""


@dataclass
class AdjustmentSpec:
    name: str
    label: str
    func: Callable[..., np.ndarray]
    params: list[Param] = field(default_factory=list)
    #: Menu path, e.g. ("Adjust", "Brightness and Contrast").
    menu: tuple[str, ...] = ()
    #: False for things that make no sense as a non-destructive layer.
    layerable: bool = True
    #: A custom dialog class name in borel.ui.dialogs, when the generic
    #: slider dialog will not do (Curves, Levels, ...).
    dialog: str = ""
    hint: str = ""
    #: Settings that show what this adjustment does, for the Effect Browser.
    #: Many adjustments sit at "change nothing" by default - that is right for
    #: the dialog, where you start from the picture as it is, but it would
    #: make the browser a wall of identical thumbnails.  Only the adjustments
    #: that need it declare one.
    sample: dict = field(default_factory=dict)

    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.params}

    def sample_params(self) -> dict[str, Any]:
        """What to show this adjustment doing in the Effect Browser."""
        values = self.defaults()
        values.update(self.sample)
        return values


REGISTRY: dict[str, AdjustmentSpec] = {}


def register(spec: AdjustmentSpec) -> AdjustmentSpec:
    REGISTRY[spec.name] = spec
    return spec


def adjustment(name: str, label: str, params: list[Param] | None = None,
               menu: tuple[str, ...] = (), layerable: bool = True,
               dialog: str = "", hint: str = "", sample: dict | None = None):
    """Decorator registering a function as an adjustment."""

    def wrap(func):
        register(AdjustmentSpec(name=name, label=label, func=func,
                                params=params or [], menu=menu,
                                layerable=layerable, dialog=dialog, hint=hint,
                                sample=dict(sample or {})))
        return func

    return wrap


def get(name: str) -> AdjustmentSpec | None:
    return REGISTRY.get(name)


def apply(name: str, buf: np.ndarray, **params) -> np.ndarray:
    """Run a registered adjustment, filling in any missing parameters."""
    spec = REGISTRY.get(name)
    if spec is None:
        return buf
    kwargs = spec.defaults()
    kwargs.update({k: v for k, v in params.items() if k in kwargs})
    try:
        out = spec.func(buf, **kwargs)
    except Exception:
        return buf
    if out is None:
        return buf
    return out.astype(np.float32, copy=False)


def by_menu(section: str) -> list[AdjustmentSpec]:
    return [s for s in REGISTRY.values() if s.menu and s.menu[0] == section]
