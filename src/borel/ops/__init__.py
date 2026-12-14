"""Image operations.

Importing this package registers every adjustment, so any caller that reaches
for the registry sees the full set rather than whatever happens to have been
imported first.
"""
from . import adjust, detail, geometry  # noqa: F401  (registration side effect)
from .registry import REGISTRY, AdjustmentSpec, Param, apply, get, by_menu  # noqa: F401

__all__ = ["REGISTRY", "AdjustmentSpec", "Param", "apply", "get", "by_menu",
           "adjust", "detail", "geometry"]
