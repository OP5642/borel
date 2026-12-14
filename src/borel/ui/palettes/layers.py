"""The Layers palette."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QSlider, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from ...core import pixels as px
from ...core.blend import BLEND_ORDER, BlendMode
from ...core.layer import (AdjustmentLayer, GroupLayer, RasterLayer,
                           VectorLayer)
from .. import icons
from .. import theme as theme_mod

THUMB = 30


def layer_thumbnail(layer, doc, size: int = THUMB) -> QPixmap:
    """A small preview of the layer's own content."""
    pm = QPixmap(size, size)
    pm.fill(QColor(0, 0, 0, 0))
    buf: np.ndarray | None = None
    if isinstance(layer, RasterLayer):
        buf = layer.pixels
    elif isinstance(layer, VectorLayer):
        buf = layer.render(doc.width, doc.height) if layer.objects else None
    elif isinstance(layer, GroupLayer) and layer.children:
        buf = doc._composite_list(layer.children)

    p = QPainter(pm)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if buf is None:
        # Adjustment layers show their glyph rather than a picture.
        p.drawPixmap(3, 3, icons.pixmap("settings", size - 6,
                                        theme_mod.current.text_dim))
    else:
        h, w = buf.shape[:2]
        scale = min(size / max(w, 1), size / max(h, 1))
        tw, th = max(1, int(w * scale)), max(1, int(h * scale))
        small = buf[:: max(1, h // max(th, 1)), :: max(1, w // max(tw, 1))]
        rgba = np.ascontiguousarray(px.to_u8(small))
        img = QImage(rgba.data, rgba.shape[1], rgba.shape[0],
                     rgba.shape[1] * 4, QImage.Format_RGBA8888).copy()
        x = (size - tw) // 2
        y = (size - th) // 2
        p.fillRect(x, y, tw, th, QColor("#6e6e72"))
        p.drawImage(x, y, img.scaled(tw, th, Qt.IgnoreAspectRatio,
                                     Qt.SmoothTransformation))
    p.setPen(QColor(0, 0, 0, 120))
    p.setBrush(Qt.NoBrush)
    p.drawRect(0, 0, size - 1, size - 1)
    p.end()
    return pm


class LayerRow(QWidget):
    """One row: visibility, thumbnail, name, and mask indicator."""

    def __init__(self, palette: "LayersPalette", layer, doc):
        super().__init__()
        self.palette = palette
        self.layer = layer
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 1, 4, 1)
        lay.setSpacing(5)

        self.eye = QToolButton()
        self.eye.setAutoRaise(True)
        self.eye.setCheckable(True)
        self.eye.setChecked(layer.visible)
        self.eye.setIconSize(QSize(16, 16))
        self.eye.setToolTip("Toggle visibility")
        self._update_eye()
        self.eye.clicked.connect(self._toggle_visible)
        lay.addWidget(self.eye)

        self.thumb = QLabel()
        self.thumb.setPixmap(layer_thumbnail(layer, doc))
        self.thumb.setFixedSize(THUMB, THUMB)
        lay.addWidget(self.thumb)

        if layer.mask is not None:
            mask_label = QLabel()
            mask_label.setPixmap(self._mask_pixmap(layer))
            mask_label.setFixedSize(THUMB, THUMB)
            mask_label.setToolTip("Layer mask")
            lay.addWidget(mask_label)

        self.name = QLabel(layer.name)
        self.name.setToolTip(_describe(layer))
        lay.addWidget(self.name, 1)

        if layer.locked:
            lock = QLabel()
            lock.setPixmap(icons.pixmap("link", 14, theme_mod.current.text_dim))
            lay.addWidget(lock)

    def _mask_pixmap(self, layer) -> QPixmap:
        data = layer.mask.data
        h, w = data.shape
        step_y, step_x = max(1, h // THUMB), max(1, w // THUMB)
        small = np.ascontiguousarray(
            (np.clip(data[::step_y, ::step_x], 0, 1) * 255).astype(np.uint8))
        img = QImage(small.data, small.shape[1], small.shape[0],
                     small.shape[1], QImage.Format_Grayscale8).copy()
        pm = QPixmap(THUMB, THUMB)
        pm.fill(QColor("#555"))
        p = QPainter(pm)
        p.drawImage(pm.rect(), img)
        p.setPen(QColor(0, 0, 0, 120))
        p.setBrush(Qt.NoBrush)
        p.drawRect(0, 0, THUMB - 1, THUMB - 1)
        p.end()
        return pm

    def _update_eye(self) -> None:
        name = "eye" if self.layer.visible else "eye_closed"
        color = theme_mod.current.text if self.layer.visible else theme_mod.current.text_dim
        self.eye.setIcon(icons.icon(name, 16, color))

    def _toggle_visible(self) -> None:
        self.palette.toggle_visibility(self.layer)
        self._update_eye()


def _describe(layer) -> str:
    if isinstance(layer, AdjustmentLayer):
        from ...ops.registry import get
        spec = get(layer.op)
        return f"Adjustment layer: {spec.label if spec else layer.op}"
    if isinstance(layer, GroupLayer):
        return f"Group of {len(layer.children)} layer(s)"
    if isinstance(layer, VectorLayer):
        return f"Vector layer: {len(layer.objects)} object(s)"
    return "Raster layer"


class LayersPalette(QWidget):
    """Layer stack with blend mode, opacity and the usual row of buttons."""

    changed = Signal()

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._updating = False

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # --- blend mode and opacity
        top = QHBoxLayout()
        top.setSpacing(4)
        self.blend = QComboBox()
        for mode in BLEND_ORDER:
            self.blend.addItem(mode.label, mode)
        self.blend.setToolTip("Blend mode")
        self.blend.currentIndexChanged.connect(self._blend_changed)
        top.addWidget(self.blend, 1)
        root.addLayout(top)

        opacity_row = QHBoxLayout()
        opacity_row.setSpacing(4)
        opacity_row.addWidget(QLabel("Opacity"))
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(100)
        self.opacity.valueChanged.connect(self._opacity_changed)
        opacity_row.addWidget(self.opacity, 1)
        self.opacity_label = QLabel("100%")
        self.opacity_label.setFixedWidth(34)
        self.opacity_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        opacity_row.addWidget(self.opacity_label)
        root.addLayout(opacity_row)

        # --- the stack
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(12)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setUniformRowHeights(False)
        self.tree.currentItemChanged.connect(self._selection_changed)
        self.tree.itemDoubleClicked.connect(self._rename)
        self.tree.model().rowsMoved.connect(self._rows_moved)
        root.addWidget(self.tree, 1)

        # --- buttons
        buttons = QHBoxLayout()
        buttons.setSpacing(2)
        for glyph, tip, slot in (
            ("plus", "New raster layer", lambda: self.app.add_raster_layer()),
            ("shape", "New vector layer", lambda: self.app.add_vector_layer()),
            ("settings", "New adjustment layer", lambda: self.app.new_adjustment_layer_menu()),
            ("folder", "New layer group", lambda: self.app.add_layer_group()),
            ("copy", "Duplicate layer", lambda: self.app.duplicate_layer()),
            ("mask", "Add mask to layer", lambda: self.app.add_layer_mask()),
            ("layers", "Merge down", lambda: self.app.merge_down()),
            ("delete", "Delete layer", lambda: self.app.delete_layer()),
        ):
            b = QToolButton()
            b.setIcon(icons.icon(glyph, 16))
            b.setIconSize(QSize(16, 16))
            b.setAutoRaise(True)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch(1)
        root.addLayout(buttons)

    # --- population -------------------------------------------------------

    def refresh(self) -> None:
        doc = self.app.document
        self._updating = True
        self.tree.clear()
        if doc is None:
            self._updating = False
            self.setEnabled(False)
            return
        self.setEnabled(True)

        # The palette lists the topmost layer first, as the stack is seen.
        for index in range(len(doc.layers) - 1, -1, -1):
            layer = doc.layers[index]
            item = self._make_item(layer, doc, index)
            self.tree.addTopLevelItem(item)
            self.tree.setItemWidget(item, 0, LayerRow(self, layer, doc))
            self._add_children(item, layer, doc)
            if index == doc.active_index:
                self.tree.setCurrentItem(item)

        active = doc.active_layer
        if active is not None:
            idx = self.blend.findData(BlendMode(active.blend_mode))
            self.blend.setCurrentIndex(max(0, idx))
            self.opacity.setValue(int(round(active.opacity * 100)))
            self.opacity_label.setText(f"{int(round(active.opacity * 100))}%")
        self._updating = False

    def _make_item(self, layer, doc, index: int) -> QTreeWidgetItem:
        item = QTreeWidgetItem()
        item.setData(0, Qt.UserRole, layer.id)
        item.setSizeHint(0, QSize(0, THUMB + 6))
        return item

    def _add_children(self, parent_item, layer, doc) -> None:
        if not isinstance(layer, GroupLayer):
            return
        for child in reversed(layer.children):
            item = self._make_item(child, doc, -1)
            parent_item.addChild(item)
            self.tree.setItemWidget(item, 0, LayerRow(self, child, doc))
            self._add_children(item, child, doc)
        parent_item.setExpanded(layer.expanded)

    # --- interaction -------------------------------------------------------

    def _selection_changed(self, current, previous) -> None:
        if self._updating or current is None or self.app.document is None:
            return
        layer_id = current.data(0, Qt.UserRole)
        for i, layer in enumerate(self.app.document.layers):
            if layer.id == layer_id:
                self.app.document.active_index = i
                self.app.layer_selection_changed()
                break
        self.refresh_controls()

    def refresh_controls(self) -> None:
        doc = self.app.document
        active = doc.active_layer if doc else None
        if active is None:
            return
        self._updating = True
        idx = self.blend.findData(BlendMode(active.blend_mode))
        self.blend.setCurrentIndex(max(0, idx))
        self.opacity.setValue(int(round(active.opacity * 100)))
        self.opacity_label.setText(f"{int(round(active.opacity * 100))}%")
        self._updating = False

    def _blend_changed(self, _index) -> None:
        if self._updating:
            return
        mode = self.blend.currentData()
        self.app.set_layer_blend_mode(mode)

    def _opacity_changed(self, value) -> None:
        self.opacity_label.setText(f"{value}%")
        if self._updating:
            return
        self.app.set_layer_opacity(value / 100.0)

    def toggle_visibility(self, layer) -> None:
        self.app.toggle_layer_visibility(layer)

    def _rename(self, item, column) -> None:
        doc = self.app.document
        if doc is None:
            return
        layer = doc.layer_by_id(item.data(0, Qt.UserRole))
        if layer is None:
            return
        editor = QLineEdit(layer.name, self)
        editor.setWindowFlags(Qt.Popup)
        rect = self.tree.visualItemRect(item)
        editor.setGeometry(self.tree.mapToGlobal(rect.topLeft()).x() + 70,
                           self.tree.mapToGlobal(rect.topLeft()).y(),
                           max(140, rect.width() - 80), rect.height())
        editor.selectAll()

        def commit():
            text = editor.text().strip()
            editor.close()
            if text and text != layer.name:
                self.app.rename_layer(layer, text)

        editor.editingFinished.connect(commit)
        editor.show()
        editor.setFocus()

    def _rows_moved(self, parent, start, end, dest, row) -> None:
        """Translate a drag in the palette into a move in the document."""
        if self._updating or self.app.document is None:
            return
        doc = self.app.document
        count = len(doc.layers)
        # The palette is top-first, so invert both indices.
        src = count - 1 - start
        dst = count - 1 - (row if row < start else row - 1)
        self.app.move_layer(src, dst)
