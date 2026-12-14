"""Tool registry.  Importing this module registers every tool."""
from .base import TOOLS, Tool, register_tool          # noqa: F401
from . import select, paint, transform, vector, distort  # noqa: F401,E402

#: The order of slots in the tool palette.  Tools sharing a slot appear in a
#: flyout, the first being the default.
TOOL_LAYOUT: list[list[str]] = [
    ["pan"],
    ["zoom"],
    ["dropper"],
    ["move"],
    ["select_rect", "select_ellipse"],
    ["select_freehand"],
    ["magic_wand"],
    ["crop"],
    ["straighten", "perspective"],
    ["brush", "airbrush"],
    ["eraser"],
    ["flood_fill"],
    ["clone", "scratch_remover"],
    ["lighten_darken", "soften"],
    ["makeover", "red_eye"],
    ["pick"],
    ["text"],
    ["shape", "line"],
    ["warp_brush", "mesh_warp"],
]


def create(name: str, app):
    cls = TOOLS.get(name)
    return cls(app) if cls else None
