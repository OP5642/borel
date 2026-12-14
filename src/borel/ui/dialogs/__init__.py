"""Dialog lookup: a spec names its dialog class, or gets the generic one."""
from .base import AdjustmentDialog, ParamControls, PreviewPane   # noqa: F401
from .effects import EffectBrowser                               # noqa: F401
from .curves import CurvesDialog                                 # noqa: F401
from .levels import LevelsDialog                                 # noqa: F401

_CUSTOM = {
    "CurvesDialog": CurvesDialog,
    "LevelsDialog": LevelsDialog,
}


def dialog_class(name: str):
    """The dialog class for a spec's `dialog` field, falling back to the
    generated one, which handles any set of declared parameters."""
    return _CUSTOM.get(name, AdjustmentDialog)
