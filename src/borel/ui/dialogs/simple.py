"""New Image, Resize, Canvas Size and Preferences."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
                               QLabel, QPushButton, QRadioButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ...color import profiles
from ...ops.geometry import Resample
from .. import theme as theme_mod

#: Common starting sizes, in pixels.
PRESET_SIZES = {
    "Custom": None,
    "Full HD — 1920 × 1080": (1920, 1080),
    "4K UHD — 3840 × 2160": (3840, 2160),
    "A4 at 300 ppi — 2480 × 3508": (2480, 3508),
    "A3 at 300 ppi — 3508 × 4961": (3508, 4961),
    "10 × 8 inch at 300 ppi": (3000, 2400),
    "Square — 2048 × 2048": (2048, 2048),
}


class NewImageDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("New Image")
        self._color = QColor("#ffffff")

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.preset = QComboBox()
        self.preset.addItems(list(PRESET_SIZES))
        self.preset.currentTextChanged.connect(self._preset_changed)
        form.addRow("Preset", self.preset)

        self.width = QSpinBox()
        self.width.setRange(1, 60000)
        self.width.setValue(1920)
        self.width.setSuffix(" px")
        form.addRow("Width", self.width)

        self.height = QSpinBox()
        self.height.setRange(1, 60000)
        self.height.setValue(1080)
        self.height.setSuffix(" px")
        form.addRow("Height", self.height)

        self.dpi = QSpinBox()
        self.dpi.setRange(1, 2400)
        self.dpi.setValue(300)
        self.dpi.setSuffix(" ppi")
        form.addRow("Resolution", self.dpi)

        self.fill = QComboBox()
        self.fill.addItems(["White", "Background colour", "Transparent", "Custom…"])
        self.fill.currentTextChanged.connect(self._fill_changed)
        form.addRow("Background", self.fill)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _preset_changed(self, name: str) -> None:
        size = PRESET_SIZES.get(name)
        if size:
            self.width.setValue(size[0])
            self.height.setValue(size[1])

    def _fill_changed(self, name: str) -> None:
        if name == "Custom…":
            colour = QColorDialog.getColor(self._color, self, "Background Colour")
            if colour.isValid():
                self._color = colour

    def result_values(self):
        choice = self.fill.currentText()
        if choice == "White":
            color = (1.0, 1.0, 1.0, 1.0)
        elif choice == "Transparent":
            color = (0.0, 0.0, 0.0, 0.0)
        elif choice == "Background colour":
            color = self.parent().background_color()
        else:
            color = (self._color.redF(), self._color.greenF(),
                     self._color.blueF(), 1.0)
        return self.width.value(), self.height.value(), color, float(self.dpi.value())


class ResizeDialog(QDialog):
    """Resize with linked dimensions and a choice of resampling."""

    def __init__(self, parent, doc):
        super().__init__(parent)
        self.setWindowTitle("Resize")
        self.doc = doc
        self._ratio = doc.width / max(doc.height, 1)
        self._guard = False

        layout = QVBoxLayout(self)
        original = QLabel(f"Current size: {doc.width} × {doc.height} px")
        original.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        layout.addWidget(original)

        box = QGroupBox("Pixel dimensions")
        form = QFormLayout(box)
        self.width = QSpinBox()
        self.width.setRange(1, 60000)
        self.width.setValue(doc.width)
        self.width.setSuffix(" px")
        self.width.valueChanged.connect(self._width_changed)
        form.addRow("Width", self.width)

        self.height = QSpinBox()
        self.height.setRange(1, 60000)
        self.height.setValue(doc.height)
        self.height.setSuffix(" px")
        self.height.valueChanged.connect(self._height_changed)
        form.addRow("Height", self.height)

        self.percent = QDoubleSpinBox()
        self.percent.setRange(1.0, 2000.0)
        self.percent.setValue(100.0)
        self.percent.setSuffix(" %")
        self.percent.setDecimals(1)
        self.percent.valueChanged.connect(self._percent_changed)
        form.addRow("Scale", self.percent)
        layout.addWidget(box)

        self.lock = QCheckBox("Maintain aspect ratio")
        self.lock.setChecked(True)
        layout.addWidget(self.lock)

        self.method = QComboBox()
        self.method.addItems([m.value for m in Resample])
        self.method.setCurrentText(Resample.SMART.value)
        self.method.setToolTip(
            "Smart size picks weighted average when shrinking and Lanczos when "
            "enlarging, which suits photographs.")
        method_row = QFormLayout()
        method_row.addRow("Resample using", self.method)
        layout.addLayout(method_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _width_changed(self, value: int) -> None:
        if self._guard:
            return
        self._guard = True
        if self.lock.isChecked():
            self.height.setValue(max(1, int(round(value / self._ratio))))
        self.percent.setValue(value / max(self.doc.width, 1) * 100.0)
        self._guard = False

    def _height_changed(self, value: int) -> None:
        if self._guard:
            return
        self._guard = True
        if self.lock.isChecked():
            self.width.setValue(max(1, int(round(value * self._ratio))))
        self.percent.setValue(self.width.value() / max(self.doc.width, 1) * 100.0)
        self._guard = False

    def _percent_changed(self, value: float) -> None:
        if self._guard:
            return
        self._guard = True
        self.width.setValue(max(1, int(round(self.doc.width * value / 100.0))))
        self.height.setValue(max(1, int(round(self.doc.height * value / 100.0))))
        self._guard = False

    def result_values(self):
        return (self.width.value(), self.height.value(),
                Resample(self.method.currentText()))


class CanvasSizeDialog(QDialog):
    """Change the canvas without scaling, choosing where the image sits."""

    ANCHORS = (("top-left", "top", "top-right"),
               ("left", "center", "right"),
               ("bottom-left", "bottom", "bottom-right"))

    def __init__(self, parent, doc):
        super().__init__(parent)
        self.setWindowTitle("Canvas Size")
        self.doc = doc
        self._anchor = "center"

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.width = QSpinBox()
        self.width.setRange(1, 60000)
        self.width.setValue(doc.width)
        self.width.setSuffix(" px")
        form.addRow("Width", self.width)
        self.height = QSpinBox()
        self.height.setRange(1, 60000)
        self.height.setValue(doc.height)
        self.height.setSuffix(" px")
        form.addRow("Height", self.height)
        layout.addLayout(form)

        box = QGroupBox("Placement")
        grid = QGridLayout(box)
        self._buttons = []
        for row, names in enumerate(self.ANCHORS):
            for col, name in enumerate(names):
                button = QRadioButton()
                button.setToolTip(name.replace("-", " "))
                button.setChecked(name == "center")
                button.toggled.connect(
                    lambda checked, n=name: self._set_anchor(n) if checked else None)
                grid.addWidget(button, row, col, Qt.AlignCenter)
                self._buttons.append(button)
        layout.addWidget(box)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _set_anchor(self, name: str) -> None:
        self._anchor = name

    def result_values(self):
        return self.width.value(), self.height.value(), self._anchor


class PreferencesDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        prefs = parent.prefs
        layout = QVBoxLayout(self)

        appearance = QGroupBox("Appearance")
        form = QFormLayout(appearance)
        self.theme = QComboBox()
        self.theme.addItems(list(theme_mod.THEMES))
        self.theme.setCurrentText(prefs.theme)
        form.addRow("Workspace theme", self.theme)
        self.learning = QCheckBox("Show the Learning Centre")
        self.learning.setChecked(prefs.show_learning_centre)
        form.addRow("", self.learning)
        layout.addWidget(appearance)

        colour = QGroupBox("Colour management")
        cform = QFormLayout(colour)
        self.working = QComboBox()
        self.working.addItems(profiles.available_working_spaces())
        if prefs.working_space in profiles.available_working_spaces():
            self.working.setCurrentText(prefs.working_space)
        self.working.setToolTip(
            "Spaces other than sRGB need their ICC profile installed on the system.")
        cform.addRow("Working space", self.working)

        monitor_row = QHBoxLayout()
        self.monitor = QLabel(prefs.monitor_profile or "(assume the display is sRGB)")
        self.monitor.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._pick_monitor_profile)
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self._set_monitor(""))
        monitor_row.addWidget(self.monitor, 1)
        monitor_row.addWidget(browse)
        monitor_row.addWidget(clear)
        holder = QWidget()
        holder.setLayout(monitor_row)
        cform.addRow("Monitor profile", holder)

        self.intent = QComboBox()
        self.intent.addItems(list(profiles.RENDERING_INTENTS))
        self.intent.setCurrentText(prefs.rendering_intent)
        cform.addRow("Rendering intent", self.intent)

        self.bpc = QCheckBox("Black point compensation")
        self.bpc.setChecked(prefs.black_point_compensation)
        cform.addRow("", self.bpc)
        layout.addWidget(colour)

        performance = QGroupBox("Performance")
        pform = QFormLayout(performance)
        self.undo_steps = QSpinBox()
        self.undo_steps.setRange(5, 500)
        self.undo_steps.setValue(prefs.undo_steps)
        pform.addRow("Undo steps", self.undo_steps)
        self.preview_limit = QSpinBox()
        self.preview_limit.setRange(400, 6000)
        self.preview_limit.setSingleStep(100)
        self.preview_limit.setValue(prefs.preview_limit)
        self.preview_limit.setSuffix(" px")
        self.preview_limit.setToolTip(
            "Longest edge used when a dialog computes its live preview. Lower is "
            "faster on very large files.")
        pform.addRow("Preview resolution", self.preview_limit)
        self.jpeg_quality = QSpinBox()
        self.jpeg_quality.setRange(50, 100)
        self.jpeg_quality.setValue(prefs.jpeg_quality)
        pform.addRow("JPEG quality", self.jpeg_quality)
        layout.addWidget(performance)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._monitor_path = prefs.monitor_profile

    def _pick_monitor_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Monitor Profile", "/usr/share/color/icc",
            "ICC profiles (*.icc *.icm);;All files (*)")
        if path:
            self._set_monitor(path)

    def _set_monitor(self, path: str) -> None:
        self._monitor_path = path
        self.monitor.setText(path or "(assume the display is sRGB)")

    def apply_to(self, window) -> None:
        prefs = window.prefs
        theme_changed = prefs.theme != self.theme.currentText()
        prefs.theme = self.theme.currentText()
        prefs.show_learning_centre = self.learning.isChecked()
        prefs.working_space = self.working.currentText()
        prefs.monitor_profile = self._monitor_path
        prefs.rendering_intent = self.intent.currentText()
        prefs.black_point_compensation = self.bpc.isChecked()
        prefs.undo_steps = self.undo_steps.value()
        prefs.preview_limit = self.preview_limit.value()
        prefs.jpeg_quality = self.jpeg_quality.value()
        if theme_changed:
            window.set_theme(prefs.theme)
