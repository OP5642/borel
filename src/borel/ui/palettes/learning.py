"""Learning Centre: short, task-shaped guidance for the current tool."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QScrollArea, QVBoxLayout, QWidget

from .. import theme as theme_mod

#: Written for someone who knows photography but not this program.
TOPICS: dict[str, tuple[str, str]] = {
    "_default": (
        "Getting started",
        "Open a photo with <b>Ctrl+O</b>, then work down the Adjust menu: "
        "<b>White Balance</b> first, then <b>Levels</b> or <b>Curves</b> for tone, "
        "then <b>Fill Light/Clarity</b>, and sharpen last.<br><br>"
        "Hold the <b>space bar</b> to pan at any time. The mouse wheel zooms.",
    ),
    "crop": (
        "Crop",
        "Drag a box, then drag its edges or corners to adjust. Set a ratio under "
        "<b>Preset</b> to keep a standard print size, and use "
        "<b>Composition guide</b> to place your subject on the thirds.<br><br>"
        "<b>Enter</b> applies the crop, <b>Esc</b> cancels it.",
    ),
    "straighten": (
        "Straighten",
        "Drag the yellow line along something that should be level — a horizon, "
        "a windowsill, a door frame. Borel rotates the image so that line becomes "
        "level. <b>Crop image</b> trims the empty corners the rotation leaves.",
    ),
    "clone": (
        "Clone Brush",
        "Right-click (or Ctrl+click) the area you want to copy <i>from</i>, then "
        "paint where you want it. The orange crosshair shows the source, which "
        "moves with your brush while <b>Aligned mode</b> is on.<br><br>"
        "Use a soft brush: hardness around 50% hides the seam.",
    ),
    "magic_wand": (
        "Magic Wand",
        "Click an area of similar colour to select it. Raise <b>Tolerance</b> to "
        "take in more, lower it to be fussier. Turn off <b>Contiguous</b> to catch "
        "every matching pixel in the frame, such as all of a sky showing through "
        "branches.<br><br>Hold the mode on <b>Add</b> to build a selection up click "
        "by click.",
    ),
    "select_freehand": (
        "Freehand Selection",
        "Draw around your subject by hand. <b>Point to point</b> clicks straight "
        "edges instead, and <b>Smart edge</b> snaps your line onto the nearest "
        "contrast edge.<br><br>Double-click or press <b>Enter</b> to close the shape.",
    ),
    "brush": (
        "Paint Brush",
        "Paints with the foreground colour; right-click paints with the background "
        "colour. <b>Hardness</b> sets how soft the rim is, <b>Opacity</b> caps how "
        "far one stroke can build up, and <b>Flow</b> is how fast it gets there.",
    ),
    "makeover": (
        "Makeover",
        "<b>Blemish Fixer</b> fills a spot from the skin around it — dab, do not "
        "drag. <b>Skin Smoother</b> evens out texture while keeping pores, so faces "
        "do not turn to plastic. Keep strength below about 70%.",
    ),
    "lighten_darken": (
        "Lighten/Darken",
        "Dodging and burning by hand: left-click lightens, right-click darkens. Set "
        "<b>Tonal range</b> to limit the effect to shadows, midtones or highlights "
        "— burning only the highlights is how you bring back a bright sky.",
    ),
    "scratch_remover": (
        "Scratch Remover",
        "Drag a box along a scratch, hair or power line. Borel fills the box from "
        "the pixels on either side, so keep the box narrow and follow the line in "
        "short runs rather than one long sweep.",
    ),
}


class LearningPalette(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        self.inner_layout = QVBoxLayout(inner)
        self.inner_layout.setContentsMargins(8, 8, 8, 8)
        self.inner_layout.setSpacing(6)

        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 700; font-size: 13px;")
        self.title.setWordWrap(True)
        self.inner_layout.addWidget(self.title)

        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.RichText)
        self.body.setAlignment(Qt.AlignTop)
        self.body.setStyleSheet(f"color: {theme_mod.current.text};")
        self.inner_layout.addWidget(self.body)
        self.inner_layout.addStretch(1)

        scroll.setWidget(inner)
        lay.addWidget(scroll)
        self.show_topic("_default")

    def show_topic(self, key: str) -> None:
        title, body = TOPICS.get(key, TOPICS["_default"])
        self.title.setText(title)
        self.body.setText(body)
