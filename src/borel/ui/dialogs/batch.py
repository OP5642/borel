"""Batch Process: apply a recipe of adjustments to a folder of images."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QMessageBox,
                               QProgressBar, QPushButton, QSpinBox, QSplitter,
                               QVBoxLayout, QWidget)

from ...fileio.images import READ_EXTENSIONS
from ...ops import registry
from ...scripting import batch as batch_ops
from .. import icons
from .. import theme as theme_mod
from .base import ParamControls


class BatchDialog(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("Batch Process")
        self.resize(880, 620)
        self.recipe = batch_ops.Recipe(name="Untitled")
        self._cancelled = False

        layout = QVBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_files())
        splitter.addWidget(self._build_recipe())
        splitter.setSizes([420, 460])
        layout.addWidget(splitter, 1)

        layout.addWidget(self._build_output())

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.status = QLabel("")
        self.status.setStyleSheet(f"color:{theme_mod.current.text_dim};")
        layout.addWidget(self.status)

        buttons = QDialogButtonBox()
        self.run_button = buttons.addButton("Run", QDialogButtonBox.AcceptRole)
        self.run_button.clicked.connect(self.run)
        close = buttons.addButton("Close", QDialogButtonBox.RejectRole)
        close.clicked.connect(self.reject)
        layout.addWidget(buttons)

    # --- panels ---------------------------------------------------------

    def _build_files(self) -> QWidget:
        box = QGroupBox("Images")
        layout = QVBoxLayout(box)
        self.files = QListWidget()
        self.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
        layout.addWidget(self.files, 1)

        row = QHBoxLayout()
        for text, slot in (("Add files…", self._add_files),
                           ("Add folder…", self._add_folder),
                           ("Remove", self._remove_files),
                           ("Clear", self.files.clear)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)
        return box

    def _build_recipe(self) -> QWidget:
        box = QGroupBox("Steps")
        layout = QVBoxLayout(box)

        row = QHBoxLayout()
        self.recipe_choice = QComboBox()
        self._refresh_recipes()
        self.recipe_choice.activated.connect(self._load_recipe)
        row.addWidget(self.recipe_choice, 1)
        save = QPushButton("Save as…")
        save.clicked.connect(self._save_recipe)
        row.addWidget(save)
        layout.addLayout(row)

        self.steps = QListWidget()
        self.steps.currentRowChanged.connect(self._step_selected)
        layout.addWidget(self.steps, 1)

        add_row = QHBoxLayout()
        self.step_choice = QComboBox()
        self.step_choice.addItem("Resize (long edge)", "resize_long_edge")
        self.step_choice.addItem("Resize (exact)", "resize_exact")
        self.step_choice.addItem("Rotate", "rotate")
        for spec in sorted(registry.REGISTRY.values(), key=lambda s: s.label):
            self.step_choice.addItem(spec.label, spec.name)
        add_row.addWidget(self.step_choice, 1)
        add = QPushButton("Add")
        add.clicked.connect(self._add_step)
        add_row.addWidget(add)
        remove = QPushButton("Remove")
        remove.clicked.connect(self._remove_step)
        add_row.addWidget(remove)
        layout.addLayout(add_row)

        self.params_host = QWidget()
        self.params_layout = QVBoxLayout(self.params_host)
        self.params_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.params_host)
        return box

    def _build_output(self) -> QWidget:
        box = QGroupBox("Output")
        form = QFormLayout(box)

        row = QHBoxLayout()
        self.output_dir = QLineEdit()
        self.output_dir.setPlaceholderText("(alongside each original)")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._pick_output_dir)
        row.addWidget(self.output_dir, 1)
        row.addWidget(browse)
        holder = QWidget()
        holder.setLayout(row)
        form.addRow("Folder", holder)

        self.format = QComboBox()
        self.format.addItem("Keep original format", "keep")
        for ext in (".jpg", ".png", ".tif", ".webp"):
            self.format.addItem(ext.upper().lstrip("."), ext)
        form.addRow("Format", self.format)

        naming = QHBoxLayout()
        self.prefix = QLineEdit()
        self.prefix.setPlaceholderText("prefix")
        self.suffix = QLineEdit("_edited")
        self.suffix.setPlaceholderText("suffix")
        naming.addWidget(self.prefix)
        naming.addWidget(QLabel("name"))
        naming.addWidget(self.suffix)
        naming_holder = QWidget()
        naming_holder.setLayout(naming)
        form.addRow("File name", naming_holder)

        self.quality = QSpinBox()
        self.quality.setRange(50, 100)
        self.quality.setValue(self.app.prefs.jpeg_quality)
        form.addRow("JPEG quality", self.quality)

        self.overwrite = QCheckBox("Overwrite existing files")
        form.addRow("", self.overwrite)
        return box

    # --- files ----------------------------------------------------------

    def _add_files(self) -> None:
        patterns = " ".join(f"*{e}" for e in READ_EXTENSIONS)
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add Images", str(Path.home()), f"Images ({patterns})")
        self._append(paths)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add Folder", str(Path.home()))
        if not folder:
            return
        found = [str(p) for p in sorted(Path(folder).iterdir())
                 if p.suffix.lower() in READ_EXTENSIONS]
        self._append(found)

    def _append(self, paths) -> None:
        existing = {self.files.item(i).text() for i in range(self.files.count())}
        for path in paths:
            if path not in existing:
                self.files.addItem(path)
        self.status.setText(f"{self.files.count()} file(s) queued")

    def _remove_files(self) -> None:
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))

    # --- recipe ---------------------------------------------------------

    def _refresh_recipes(self) -> None:
        self.recipe_choice.clear()
        self.recipe_choice.addItem("(new recipe)")
        for name in batch_ops.saved_recipes():
            self.recipe_choice.addItem(name)

    def _load_recipe(self, index: int) -> None:
        name = self.recipe_choice.itemText(index)
        if index == 0:
            self.recipe = batch_ops.Recipe(name="Untitled")
        else:
            loaded = batch_ops.load_recipe(name)
            if loaded is None:
                return
            self.recipe = loaded
        self._refresh_steps()

    def _save_recipe(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Recipe", "Name:",
                                        text=self.recipe.name)
        if not (ok and name.strip()):
            return
        self.recipe.name = name.strip()
        batch_ops.save_recipe(self.recipe)
        self._refresh_recipes()
        self.recipe_choice.setCurrentText(self.recipe.name)
        self.status.setText(f"Saved recipe “{self.recipe.name}”")

    def _refresh_steps(self) -> None:
        self.steps.clear()
        for step in self.recipe.steps:
            self.steps.addItem(step.label)

    def _add_step(self) -> None:
        op = self.step_choice.currentData()
        spec = registry.get(op)
        params = dict(spec.defaults()) if spec else _builtin_defaults(op)
        self.recipe.steps.append(batch_ops.Step(op, params))
        self._refresh_steps()
        self.steps.setCurrentRow(len(self.recipe.steps) - 1)

    def _remove_step(self) -> None:
        row = self.steps.currentRow()
        if 0 <= row < len(self.recipe.steps):
            del self.recipe.steps[row]
            self._refresh_steps()

    def _step_selected(self, row: int) -> None:
        while self.params_layout.count():
            item = self.params_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        if not (0 <= row < len(self.recipe.steps)):
            return
        step = self.recipe.steps[row]
        spec = registry.get(step.op)
        params = spec.params if spec else _builtin_params(step.op)
        controls = ParamControls(
            [p for p in params if p.kind in ("int", "float", "bool", "choice")],
            step.params)
        self.params_layout.addWidget(controls)

    def _pick_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Output Folder",
                                                  str(Path.home()))
        if folder:
            self.output_dir.setText(folder)

    # --- running --------------------------------------------------------

    def run(self) -> None:
        files = [Path(self.files.item(i).text()) for i in range(self.files.count())]
        if not files:
            QMessageBox.information(self, "Nothing to do", "Add some images first.")
            return
        if not self.recipe.steps:
            QMessageBox.information(self, "Nothing to do",
                                    "Add at least one step to the recipe.")
            return

        options = batch_ops.BatchOptions(
            output_dir=Path(self.output_dir.text()) if self.output_dir.text() else None,
            output_format=self.format.currentData(),
            quality=self.quality.value(),
            name_prefix=self.prefix.text(),
            name_suffix=self.suffix.text(),
            overwrite=self.overwrite.isChecked(),
        )
        if (options.output_dir is None and not options.name_prefix
                and not options.name_suffix and not options.overwrite):
            QMessageBox.warning(
                self, "This would overwrite your originals",
                "Choose an output folder, or add a prefix or suffix to the file "
                "names, so the originals are left untouched.")
            return

        self._cancelled = False
        self.progress.setVisible(True)
        self.progress.setRange(0, len(files))
        self.run_button.setEnabled(False)

        from PySide6.QtWidgets import QApplication

        def report(index, total, path):
            self.progress.setValue(index)
            self.status.setText(f"Processing {path.name} ({index + 1} of {total})…")
            QApplication.processEvents()
            return not self._cancelled

        results = batch_ops.run_batch(files, self.recipe, options, report)
        self.progress.setValue(len(files))
        self.run_button.setEnabled(True)
        done = sum(1 for r in results if r.ok)
        failed = [r for r in results if not r.ok]
        self.status.setText(f"Finished: {done} written, {len(failed)} skipped")
        if failed:
            detail = "\n".join(f"{r.path.name}: {r.message}" for r in failed[:12])
            QMessageBox.warning(self, "Some files were skipped", detail)


def _builtin_params(op: str):
    from ...ops.registry import Param

    if op == "resize_long_edge":
        return [Param("size", "Long edge", "int", 2048, 64, 20000, suffix=" px"),
                Param("only_shrink", "Only shrink", "bool", True)]
    if op == "resize_exact":
        return [Param("width", "Width", "int", 1920, 1, 60000, suffix=" px"),
                Param("height", "Height", "int", 1080, 1, 60000, suffix=" px")]
    if op == "rotate":
        return [Param("angle", "Angle", "float", 0.0, -360.0, 360.0, 0.1, 2,
                      suffix="°")]
    return []


def _builtin_defaults(op: str) -> dict:
    return {p.name: p.default for p in _builtin_params(op)}
