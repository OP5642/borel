"""The Effect Browser: every adjustment shown on your own picture.

Reading a list of names tells you very little about what an effect will do to
the photo in front of you, so this renders each one onto a thumbnail of it and
lays them out to compare.  Thumbnails arrive a few at a time rather than all at
once, so the window opens immediately and stays usable while it fills.
"""
from __future__ import annotations

import numpy as np

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from ...core import pixels as px
from ...ops import registry
from .. import theme as theme_mod

#: Longest edge of a thumbnail, in pixels.
THUMB = 132
#: How many thumbnails to render between returns to the event loop.
BATCH = 2


def _fit(buf: np.ndarray, edge: int) -> np.ndarray:
    """A small copy of the image, for rendering previews onto."""
    height, width = buf.shape[:2]
    scale = min(edge / max(width, 1), edge / max(height, 1), 1.0)
    new_w, new_h = max(int(width * scale), 1), max(int(height * scale), 1)
    try:
        import cv2

        return cv2.resize(buf, (new_w, new_h), interpolation=cv2.INTER_AREA)
    except ImportError:                                # pragma: no cover
        ys = (np.linspace(0, height - 1, new_h)).astype(int)
        xs = (np.linspace(0, width - 1, new_w)).astype(int)
        return buf[ys][:, xs]


def _pixmap(buf: np.ndarray) -> QPixmap:
    rgba = np.ascontiguousarray(px.to_u8(buf))
    image = QImage(rgba.data, rgba.shape[1], rgba.shape[0],
                   rgba.shape[1] * 4, QImage.Format_RGBA8888).copy()
    return QPixmap.fromImage(image)


class EffectTile(QFrame):
    """One effect, shown on the picture, with its name underneath."""

    chosen = Signal(object)
    activated = Signal(object)

    def __init__(self, op: str, label: str, params: dict, preset: str = ""):
        super().__init__()
        self.op = op
        self.label = label
        self.params = params
        self.preset = preset
        self.selected = False

        self.setFrameShape(QFrame.NoFrame)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedWidth(THUMB + 16)

        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setFixedHeight(THUMB)
        self.view.setText("…")

        self.caption = QLabel(label)
        self.caption.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.caption.setWordWrap(True)
        self.caption.setFixedHeight(32)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 4)
        layout.setSpacing(4)
        layout.addWidget(self.view)
        layout.addWidget(self.caption)
        self._restyle()

    def set_image(self, buf: np.ndarray) -> None:
        self.view.setPixmap(_pixmap(buf))

    def set_failed(self) -> None:
        self.view.setText("—")
        self.setEnabled(False)

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self._restyle()

    def _restyle(self) -> None:
        theme = theme_mod.current
        if self.selected:
            self.setStyleSheet(
                f"EffectTile {{ background: {theme.accent}; border-radius: 4px; }}"
                f"QLabel {{ color: {theme.accent_text}; background: transparent; }}")
        else:
            self.setStyleSheet(
                "EffectTile { background: transparent; }"
                f"QLabel {{ color: {theme.text}; background: transparent; }}")

    def mousePressEvent(self, event):
        self.chosen.emit(self)

    def mouseDoubleClickEvent(self, event):
        self.chosen.emit(self)
        self.activated.emit(self)


class EffectBrowser(QDialog):
    """Pick an effect by looking at it rather than by name."""

    def __init__(self, app, source: np.ndarray, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Effect Browser")
        self.resize(940, 660)

        self.thumb_source = _fit(source, THUMB)
        self.result: tuple | None = None
        self._selected: EffectTile | None = None
        self._tiles: list[EffectTile] = []
        self._pending: list[EffectTile] = []

        self.categories = QListWidget()
        self.categories.setFixedWidth(190)
        self.categories.currentTextChanged.connect(lambda _t: self._refilter())

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search effects")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._refilter())

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(8)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        self.scroll = QScrollArea()
        self.scroll.setWidget(self.grid_host)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)

        self.caption = QLabel("Pick an effect to see what it is for.")
        self.caption.setWordWrap(True)
        self.caption.setMinimumHeight(34)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.ok_button = buttons.button(QDialogButtonBox.Ok)
        self.ok_button.setEnabled(False)

        self.modify = QPushButton("Modify…")
        self.modify.setToolTip("Open this effect's own dialog to adjust its settings")
        self.modify.setEnabled(False)
        self.modify.clicked.connect(self._modify)
        buttons.addButton(self.modify, QDialogButtonBox.ActionRole)

        right = QVBoxLayout()
        right.addWidget(self.search)
        right.addWidget(self.scroll, 1)
        right.addWidget(self.caption)

        middle = QHBoxLayout()
        middle.addWidget(self.categories)
        middle.addLayout(right, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(middle, 1)
        layout.addWidget(buttons)

        self._build_tiles()
        self._build_categories()
        self._refilter()

        # Render in the background so the window appears straight away.
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._render_next)
        self._timer.start()

    # --- contents ---------------------------------------------------------

    def _build_tiles(self) -> None:
        original = EffectTile("", "Original", {})
        original.set_image(self.thumb_source)
        original.category = "All"
        original.searchable = "original"
        self._tiles.append(original)

        for spec in sorted(registry.REGISTRY.values(), key=lambda s: s.label):
            tile = EffectTile(spec.name, spec.label, spec.sample_params())
            tile.category = spec.menu[1] if len(spec.menu) > 1 else spec.label
            tile.hint = spec.hint
            tile.searchable = f"{spec.label} {spec.hint} {tile.category}".lower()
            self._tiles.append(tile)
            self._pending.append(tile)

            # Anything you have saved settings for gets a tile of its own.
            for name in self.app.presets_for(spec.name):
                values = dict(spec.defaults())
                values.update(self.app.load_preset(spec.name, name) or {})
                preset = EffectTile(spec.name, f"{spec.label} — {name}",
                                    values, preset=name)
                preset.category = "My presets"
                preset.hint = spec.hint
                preset.searchable = f"{spec.label} {name}".lower()
                self._tiles.append(preset)
                self._pending.append(preset)

        for tile in self._tiles:
            tile.chosen.connect(self._select)
            tile.activated.connect(self._activate)

    def _build_categories(self) -> None:
        names = ["All"]
        for tile in self._tiles:
            if tile.category not in names and tile.category != "All":
                names.append(tile.category)
        ordinary = sorted(n for n in names[1:] if n != "My presets")
        if any(t.category == "My presets" for t in self._tiles):
            ordinary.append("My presets")
        for name in ["All"] + ordinary:
            self.categories.addItem(QListWidgetItem(name))
        self.categories.setCurrentRow(0)

    def _refilter(self) -> None:
        category = self.categories.currentItem()
        category = category.text() if category else "All"
        needle = self.search.text().strip().lower()

        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().setParent(None)

        columns = max(1, (self.scroll.viewport().width() - 10) // (THUMB + 24))
        row = column = 0
        for tile in self._tiles:
            if category != "All" and tile.category != category:
                continue
            if needle and needle not in tile.searchable:
                continue
            self.grid.addWidget(tile, row, column)
            tile.show()
            column += 1
            if column >= columns:
                column, row = 0, row + 1

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refilter()

    # --- rendering --------------------------------------------------------

    def _render_next(self) -> None:
        for _ in range(BATCH):
            if not self._pending:
                self._timer.stop()
                return
            tile = self._pending.pop(0)
            try:
                result = registry.apply(tile.op, self.thumb_source, **tile.params)
                if result is None or result.shape != self.thumb_source.shape:
                    tile.set_failed()
                else:
                    tile.set_image(result)
            except Exception:
                # A thumbnail that will not render is worth skipping, not
                # worth losing the whole browser over.
                tile.set_failed()

    # --- choosing ---------------------------------------------------------

    def _select(self, tile: EffectTile) -> None:
        if self._selected is not None:
            self._selected.set_selected(False)
        self._selected = tile
        tile.set_selected(True)
        usable = bool(tile.op)
        self.ok_button.setEnabled(usable)
        spec = registry.get(tile.op) if usable else None
        self.modify.setEnabled(bool(spec and spec.params))
        if not usable:
            self.caption.setText("The picture as it is now.")
        else:
            self.caption.setText(getattr(tile, "hint", "") or tile.label)

    def _activate(self, tile: EffectTile) -> None:
        if tile.op:
            self.accept()

    def _modify(self) -> None:
        """Hand over to the effect's own dialog, carrying the settings across."""
        if self._selected is None or not self._selected.op:
            return
        self.result = (self._selected.op, dict(self._selected.params), True)
        self.done(QDialog.Accepted)

    def accept(self) -> None:
        if self._selected is None or not self._selected.op:
            self.reject()
            return
        self.result = (self._selected.op, dict(self._selected.params), False)
        super().accept()

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)
