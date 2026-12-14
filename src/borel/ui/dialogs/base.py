"""The adjustment dialog.

Every adjustment dialog shares one layout: a before/after pair of preview
panes above the controls, with the controls generated from the adjustment's
own parameter declaration.  A single implementation therefore covers the whole
Adjust menu, and each dialog behaves identically.
"""
from __future__ import annotations

from typing import Any, Callable

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QFrame, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QSlider, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from ...core import pixels as px
from ...ops import registry
from ...ops.geometry import Resample, resize
from .. import icons
from .. import theme as theme_mod

PANE = 190
PREVIEW_LIMIT = 1600        # longest edge used when computing a live preview


class PreviewPane(QWidget):
    """One zoomable, pannable view of a buffer."""

    panned = Signal(QPointF)

    def __init__(self, title: str):
        super().__init__()
        self.title = title
        self.setMinimumSize(PANE, PANE)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._pixmap: QPixmap | None = None
        self.centre = QPointF(0.5, 0.5)       # as a fraction of the image
        self.zoom = 1.0
        self._drag_from: QPoint | None = None
        self.setCursor(Qt.OpenHandCursor)

    def set_buffer(self, buf: np.ndarray | None) -> None:
        if buf is None:
            self._pixmap = None
        else:
            rgba = np.ascontiguousarray(px.to_u8(buf))
            img = QImage(rgba.data, rgba.shape[1], rgba.shape[0],
                         rgba.shape[1] * 4, QImage.Format_RGBA8888).copy()
            self._pixmap = QPixmap.fromImage(img)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        t = theme_mod.current
        p.fillRect(self.rect(), QColor(t.surround))
        if self._pixmap is None:
            p.setPen(QColor(t.text_dim))
            p.drawText(self.rect(), Qt.AlignCenter, "—")
        else:
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawPixmap(self.rect(), self._pixmap)
        p.setPen(QPen(QColor(t.border), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))

    # --- panning --------------------------------------------------------

    def mousePressEvent(self, event):
        self._drag_from = event.position().toPoint()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._drag_from is None:
            return
        now = event.position().toPoint()
        delta = now - self._drag_from
        self._drag_from = now
        self.panned.emit(QPointF(delta.x(), delta.y()))

    def mouseReleaseEvent(self, event):
        self._drag_from = None
        self.setCursor(Qt.OpenHandCursor)


class ParamControls(QWidget):
    """Builds widgets from a list of Param declarations."""

    changed = Signal()
    #: Emitted while a slider is being dragged, for cheap live feedback.
    sliding = Signal(bool)

    def __init__(self, params: list[registry.Param], values: dict[str, Any]):
        super().__init__()
        self.params = params
        self.values = values
        self.widgets: dict[str, QWidget] = {}
        self._building = True

        groups: dict[str, QFormLayout] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        plain = QFormLayout()
        plain.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        plain.setHorizontalSpacing(10)
        plain.setVerticalSpacing(5)
        root.addLayout(plain)

        for param in params:
            target = plain
            if param.group:
                if param.group not in groups:
                    box = QGroupBox(param.group)
                    form = QFormLayout(box)
                    form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    groups[param.group] = form
                    root.addWidget(box)
                target = groups[param.group]
            widget = self._build(param)
            if widget is None:
                continue
            self.widgets[param.name] = widget
            if param.kind == "bool":
                target.addRow("", widget)
            else:
                label = QLabel(param.label)
                if param.hint:
                    label.setToolTip(param.hint)
                target.addRow(label, widget)
        self._building = False

    # --- widget construction ------------------------------------------

    def _build(self, param: registry.Param) -> QWidget | None:
        value = self.values.get(param.name, param.default)
        if param.kind == "bool":
            w = QCheckBox(param.label)
            w.setChecked(bool(value))
            w.toggled.connect(lambda v, n=param.name: self._set(n, bool(v)))
            if param.hint:
                w.setToolTip(param.hint)
            return w
        if param.kind == "choice":
            w = QComboBox()
            w.addItems(list(param.choices))
            if value in param.choices:
                w.setCurrentIndex(param.choices.index(value))
            w.currentTextChanged.connect(lambda v, n=param.name: self._set(n, v))
            if param.hint:
                w.setToolTip(param.hint)
            return w
        if param.kind in ("int", "float"):
            return self._build_slider(param, value)
        return None

    def _build_slider(self, param: registry.Param, value) -> QWidget:
        """A slider paired with a spin box, which is how a photo editor's
        numeric controls are expected to behave."""
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        is_float = param.kind == "float"
        scale = 10 ** param.decimals if is_float else 1
        slider = QSlider(Qt.Horizontal)
        slider.setRange(int(param.minimum * scale), int(param.maximum * scale))
        slider.setValue(int(float(value) * scale))
        slider.setMinimumWidth(130)

        if is_float:
            spin: QWidget = QDoubleSpinBox()
            spin.setDecimals(param.decimals)
            spin.setSingleStep(param.step)
        else:
            spin = QSpinBox()
            spin.setSingleStep(max(1, int(param.step)))
        spin.setRange(param.minimum, param.maximum)
        spin.setValue(float(value) if is_float else int(value))
        spin.setSuffix(param.suffix)
        spin.setFixedWidth(78 if param.suffix else 62)
        spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def from_slider(v):
            real = v / scale if is_float else v
            spin.blockSignals(True)
            spin.setValue(real)
            spin.blockSignals(False)
            self._set(param.name, real)

        def from_spin(v):
            slider.blockSignals(True)
            slider.setValue(int(float(v) * scale))
            slider.blockSignals(False)
            self._set(param.name, float(v) if is_float else int(v))

        slider.valueChanged.connect(from_slider)
        slider.sliderPressed.connect(lambda: self.sliding.emit(True))
        slider.sliderReleased.connect(lambda: self.sliding.emit(False))
        spin.valueChanged.connect(from_spin)

        if param.hint:
            slider.setToolTip(param.hint)
            spin.setToolTip(param.hint)

        lay.addWidget(slider, 1)
        lay.addWidget(spin)
        holder.slider = slider        # type: ignore[attr-defined]
        holder.spin = spin            # type: ignore[attr-defined]
        return holder

    # --- values ---------------------------------------------------------

    def _set(self, name: str, value) -> None:
        self.values[name] = value
        if not self._building:
            self.changed.emit()

    def set_values(self, values: dict[str, Any]) -> None:
        """Push values back into the widgets, as a preset or Reset does."""
        self._building = True
        for param in self.params:
            if param.name not in values:
                continue
            value = values[param.name]
            self.values[param.name] = value
            w = self.widgets.get(param.name)
            if w is None:
                continue
            if isinstance(w, QCheckBox):
                w.setChecked(bool(value))
            elif isinstance(w, QComboBox):
                idx = w.findText(str(value))
                if idx >= 0:
                    w.setCurrentIndex(idx)
            elif hasattr(w, "spin"):
                scale = 10 ** param.decimals if param.kind == "float" else 1
                w.spin.blockSignals(True)
                w.slider.blockSignals(True)
                w.spin.setValue(value)
                w.slider.setValue(int(float(value) * scale))
                w.spin.blockSignals(False)
                w.slider.blockSignals(False)
        self._building = False
        self.changed.emit()


class AdjustmentDialog(QDialog):
    """Before/after previews, generated controls, live canvas preview."""

    def __init__(self, app, spec: registry.AdjustmentSpec,
                 source: np.ndarray, params: dict[str, Any] | None = None,
                 parent=None):
        super().__init__(parent or app)
        self.app = app
        self.spec = spec
        self.source = source
        self.values: dict[str, Any] = dict(spec.defaults())
        if params:
            self.values.update(params)

        self.setWindowTitle(spec.label)
        self.setModal(True)
        self._preview_source = self._downscale(source)
        self._result_cache: np.ndarray | None = None

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._recompute)

        self._build_ui()
        self._recompute()

    # --- construction ---------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        root.addLayout(self._build_preset_row())
        root.addWidget(self._build_previews())

        self.controls = self._build_controls()
        root.addWidget(self.controls)

        root.addStretch(1)
        root.addLayout(self._build_buttons())

    def _build_preset_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("Settings:"))
        self.presets = QComboBox()
        self.presets.addItem("Last used")
        self.presets.addItem("Default")
        for name in sorted(self.app.presets_for(self.spec.name)):
            self.presets.addItem(name)
        self.presets.setMinimumWidth(160)
        self.presets.activated.connect(self._preset_chosen)
        row.addWidget(self.presets)

        save = QToolButton()
        save.setIcon(icons.icon("save", 16))
        save.setAutoRaise(True)
        save.setToolTip("Save these settings as a preset")
        save.clicked.connect(self._save_preset)
        row.addWidget(save)

        reset = QToolButton()
        reset.setIcon(icons.icon("undo", 16))
        reset.setAutoRaise(True)
        reset.setToolTip("Reset to defaults")
        reset.clicked.connect(self._reset)
        row.addWidget(reset)
        row.addStretch(1)
        return row

    def _build_previews(self) -> QWidget:
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        panes = QHBoxLayout()
        panes.setSpacing(8)
        self.before = PreviewPane("Before")
        self.after = PreviewPane("After")
        for pane, caption in ((self.before, "Before"), (self.after, "After")):
            column = QVBoxLayout()
            column.setSpacing(2)
            label = QLabel(caption)
            label.setAlignment(Qt.AlignCenter)
            label.setStyleSheet(f"color:{theme_mod.current.text_dim};")
            column.addWidget(pane, 1)
            column.addWidget(label)
            panes.addLayout(column, 1)
        lay.addLayout(panes, 1)

        self.before.panned.connect(self._pan_panes)
        self.after.panned.connect(self._pan_panes)

        controls = QHBoxLayout()
        controls.setSpacing(4)
        for glyph, tip, slot in (
            ("zoom_out", "Zoom out", lambda: self._zoom_panes(1 / 1.5)),
            ("zoom_in", "Zoom in", lambda: self._zoom_panes(1.5)),
            ("zoom_fit", "Fit image in the panes", lambda: self._zoom_panes(0.0)),
        ):
            b = QToolButton()
            b.setIcon(icons.icon(glyph, 16))
            b.setIconSize(QSize(16, 16))
            b.setAutoRaise(True)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            controls.addWidget(b)
        self.zoom_label = QLabel("Fit")
        self.zoom_label.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        controls.addWidget(self.zoom_label)
        controls.addStretch(1)

        self.live = QCheckBox("Preview on image")
        self.live.setChecked(True)
        self.live.setToolTip("Show the result on the main canvas as well")
        self.live.toggled.connect(self._live_toggled)
        controls.addWidget(self.live)
        lay.addLayout(controls)
        return holder

    def _build_controls(self) -> QWidget:
        return self._make_param_controls(self.spec.params)

    def _make_param_controls(self, params) -> QWidget:
        controls = ParamControls([p for p in params
                                  if p.kind in ("int", "float", "bool", "choice")],
                                 self.values)
        controls.changed.connect(self._queue_recompute)
        return controls

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        if self._has_auto():
            auto = QPushButton("Auto")
            auto.setToolTip("Suggest settings from the image")
            auto.clicked.connect(self._auto)
            row.addWidget(auto)
        row.addStretch(1)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        row.addWidget(box)
        return row

    def _has_auto(self) -> bool:
        return self.spec.name in ("smart_photo_fix", "levels", "curves",
                                  "white_balance", "histogram_stretch")

    # --- preview --------------------------------------------------------

    def _downscale(self, buf: np.ndarray) -> np.ndarray:
        h, w = buf.shape[:2]
        longest = max(h, w)
        if longest <= PREVIEW_LIMIT:
            return buf
        scale = PREVIEW_LIMIT / longest
        return resize(buf, max(1, int(w * scale)), max(1, int(h * scale)),
                      Resample.AREA)

    def _queue_recompute(self) -> None:
        self._timer.start()

    def _recompute(self) -> None:
        values = dict(self.values)
        try:
            result = registry.apply(self.spec.name, self._preview_source, **values)
        except Exception:
            result = self._preview_source
        self._result_cache = result
        self.before.set_buffer(self._crop(self._preview_source, self.before))
        self.after.set_buffer(self._crop(result, self.after))
        if self.live.isChecked():
            self.app.set_canvas_preview(self._full_preview(values))

    def _full_preview(self, values) -> np.ndarray:
        """What the canvas shows: computed at preview resolution and scaled
        back, which is indistinguishable on screen and far quicker."""
        if self._result_cache is None:
            return self.source
        if self._result_cache.shape == self.source.shape:
            return self._result_cache
        h, w = self.source.shape[:2]
        return resize(self._result_cache, w, h, Resample.BILINEAR)

    def _crop(self, buf: np.ndarray, pane: PreviewPane) -> np.ndarray:
        """The part of `buf` the pane is looking at, sized to the pane."""
        h, w = buf.shape[:2]
        pw = max(pane.width(), 40)
        ph = max(pane.height(), 40)
        if pane.zoom <= 0.0:
            return resize(buf, pw, ph, Resample.AREA)
        view_w = min(w, pw / pane.zoom)
        view_h = min(h, ph / pane.zoom)
        cx = min(max(pane.centre.x() * w, view_w / 2), w - view_w / 2)
        cy = min(max(pane.centre.y() * h, view_h / 2), h - view_h / 2)
        x0 = int(max(0, cx - view_w / 2))
        y0 = int(max(0, cy - view_h / 2))
        x1 = int(min(w, x0 + view_w))
        y1 = int(min(h, y0 + view_h))
        crop = buf[y0:y1, x0:x1]
        if crop.size == 0:
            return buf
        return resize(crop, pw, ph, Resample.BILINEAR if pane.zoom > 1 else Resample.AREA)

    def _zoom_panes(self, factor: float) -> None:
        for pane in (self.before, self.after):
            pane.zoom = 0.0 if factor == 0.0 else max(0.05, min(pane.zoom * factor, 16.0))
        self.zoom_label.setText("Fit" if factor == 0.0
                                else f"{self.before.zoom * 100:.0f}%")
        self._recompute()

    def _pan_panes(self, delta: QPointF) -> None:
        if self.before.zoom <= 0.0:
            return
        h, w = self._preview_source.shape[:2]
        for pane in (self.before, self.after):
            pane.centre = QPointF(
                min(max(pane.centre.x() - delta.x() / (w * pane.zoom), 0.0), 1.0),
                min(max(pane.centre.y() - delta.y() / (h * pane.zoom), 0.0), 1.0))
        self._recompute()

    def _live_toggled(self, on: bool) -> None:
        if on:
            self._recompute()
        else:
            self.app.clear_canvas_preview()

    # --- presets --------------------------------------------------------

    def _preset_chosen(self, index: int) -> None:
        name = self.presets.itemText(index)
        if name == "Default":
            self._reset()
            return
        values = self.app.load_preset(self.spec.name, name)
        if values:
            self.controls.set_values(values)

    def _save_preset(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "Save Preset", "Preset name:")
        if ok and name.strip():
            self.app.save_preset(self.spec.name, name.strip(), dict(self.values))
            if self.presets.findText(name.strip()) < 0:
                self.presets.addItem(name.strip())

    def _reset(self) -> None:
        self.controls.set_values(self.spec.defaults())

    def _auto(self) -> None:
        values = self.app.suggest_params(self.spec.name, self.source)
        if values:
            self.controls.set_values(values)

    # --- result ---------------------------------------------------------

    def result_params(self) -> dict[str, Any]:
        return dict(self.values)

    def done(self, result):
        self.app.clear_canvas_preview()
        super().done(result)
