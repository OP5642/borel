"""The main window: workspace layout, menus, and every command they invoke."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence
from PySide6.QtWidgets import (QApplication, QColorDialog, QComboBox, QDialog,
                               QDockWidget, QFileDialog, QHBoxLayout, QLabel,
                               QMainWindow, QMenu, QMessageBox, QPushButton,
                               QSizePolicy, QStackedWidget, QTabBar, QToolBar,
                               QToolButton, QVBoxLayout, QWidget)

from ..app import APP_NAME, VERSION, PresetStore, Preferences
from ..color.profiles import ColorSettings, DisplayTransform
from ..core import pixels as px
from ..core.document import Document
from ..core.history import CallbackCommand, CompoundCommand, History, PixelPatch
from ..core.layer import (AdjustmentLayer, GroupLayer, LayerMask, RasterLayer,
                          VectorLayer)
from ..core.selection import SelectionMode
from ..fileio import images as fileio
from ..ops import adjust as adjust_ops
from ..ops import geometry as geom
from ..ops import registry
from . import icons
from . import theme as theme_mod
from . import tools as tool_registry
from .canvas import Canvas
from .dialogs import EffectBrowser, dialog_class
from .palettes.histogram import HistogramPalette
from .palettes.history import HistoryPalette
from .palettes.layers import LayersPalette
from .palettes.learning import LearningPalette
from .palettes.materials import MaterialsPalette
from .palettes.navigator import OverviewPalette


@dataclass
class OpenDocument:
    """One open image: its document, canvas and undo stack."""

    document: Document
    canvas: Canvas
    history: History

    @property
    def title(self) -> str:
        name = self.document.path.name if self.document.path else "Untitled"
        return f"{name}{'*' if self.document.dirty else ''}"


class MainWindow(QMainWindow):
    document_changed = Signal()

    def __init__(self, prefs: Preferences | None = None):
        super().__init__()
        self.prefs = prefs or Preferences.load()
        self.presets = PresetStore()
        self.color_settings = ColorSettings(
            working_space=self.prefs.working_space,
            monitor_profile=self.prefs.monitor_profile,
            intent=self.prefs.rendering_intent,
            black_point_compensation=self.prefs.black_point_compensation,
        )
        self.display_transform = DisplayTransform(self.color_settings)

        self.documents: list[OpenDocument] = []
        self._current = -1
        self._foreground = (0.0, 0.0, 0.0, 1.0)
        self._background = (1.0, 1.0, 1.0, 1.0)
        self._tool_name = "select_rect"
        self._tool_cache: dict[str, object] = {}
        self._group_choice: dict[int, str] = {}

        self.setWindowTitle(APP_NAME)
        self.resize(1480, 940)
        self.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks |
                            QMainWindow.AllowTabbedDocks)

        self._build_central()
        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_tool_palette()
        self._build_docks()
        self._build_statusbar()
        self._restore_state()
        self._update_actions()
        self.select_tool(self._tool_name)

    # ================================================================ build

    def _build_central(self) -> None:
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(False)
        self.tab_bar.setTabsClosable(True)
        self.tab_bar.setMovable(True)
        self.tab_bar.setDocumentMode(True)
        self.tab_bar.setUsesScrollButtons(True)
        self.tab_bar.currentChanged.connect(self._tab_changed)
        self.tab_bar.tabCloseRequested.connect(self.close_document)
        self.tab_bar.hide()
        layout.addWidget(self.tab_bar)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.start_page = self._build_start_page()
        self.stack.addWidget(self.start_page)

        self.setCentralWidget(central)

    def _build_start_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(14)

        mark = QLabel()
        mark.setPixmap(icons.pixmap("borel", 96, theme_mod.current.text_dim))
        mark.setAlignment(Qt.AlignCenter)
        layout.addWidget(mark)

        title = QLabel(APP_NAME)
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 26px; font-weight: 300; letter-spacing: 3px;")
        layout.addWidget(title)

        subtitle = QLabel("Photo editing for Linux")
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setStyleSheet(f"color: {theme_mod.current.text_dim};")
        layout.addWidget(subtitle)

        buttons = QHBoxLayout()
        buttons.setAlignment(Qt.AlignCenter)
        for text, glyph, slot in (("Open a photo", "open", self.open_file),
                                  ("New image", "new", self.new_file)):
            b = QPushButton(text)
            b.setIcon(icons.icon(glyph, 18))
            b.setMinimumWidth(150)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        layout.addLayout(buttons)

        self.recent_label = QLabel()
        self.recent_label.setAlignment(Qt.AlignCenter)
        self.recent_label.setTextFormat(Qt.RichText)
        self.recent_label.setStyleSheet(f"color: {theme_mod.current.text_dim};")
        self.recent_label.linkActivated.connect(
            lambda href: self.open_path(Path(href)))
        layout.addWidget(self.recent_label)
        self._refresh_recent_label()
        return page

    def _refresh_recent_label(self) -> None:
        files = [f for f in self.prefs.recent_files if Path(f).is_file()][:5]
        if not files:
            self.recent_label.setText("")
            return
        links = "<br>".join(
            f'<a style="color:{theme_mod.current.accent};" href="{f}">{Path(f).name}</a>'
            for f in files)
        self.recent_label.setText(f"<b>Recent</b><br>{links}")

    # --- actions ---------------------------------------------------------

    def _act(self, text: str, slot, shortcut: str = "", glyph: str = "",
             checkable: bool = False, tip: str = "") -> QAction:
        action = QAction(text, self)
        if glyph:
            action.setIcon(icons.icon(glyph, 20))
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.setCheckable(checkable)
        if tip:
            action.setToolTip(tip)
            action.setStatusTip(tip)
        action.triggered.connect(slot)
        self.addAction(action)
        return action

    def _build_actions(self) -> None:
        a = self._act
        self.act_new = a("&New...", self.new_file, "Ctrl+N", "new")
        self.act_open = a("&Open...", self.open_file, "Ctrl+O", "open")
        self.act_save = a("&Save", self.save_file, "Ctrl+S", "save")
        self.act_save_as = a("Save &As...", self.save_file_as, "Ctrl+Shift+S")
        self.act_close = a("&Close", lambda: self.close_document(self._current), "Ctrl+W")
        self.act_quit = a("&Quit", self.close, "Ctrl+Q")

        self.act_undo = a("&Undo", self.undo, "Ctrl+Z", "undo")
        self.act_redo = a("&Redo", self.redo, "Ctrl+Y", "redo")
        self.act_copy = a("&Copy", self.copy_selection, "Ctrl+C", "copy")
        self.act_paste = a("Paste as New &Layer", self.paste_as_layer, "Ctrl+V", "paste")
        self.act_paste_image = a("Paste as New &Image", self.paste_as_image, "Ctrl+Shift+V")
        self.act_clear = a("Clear", self.clear_selection_pixels, "Del", "delete")

        self.act_zoom_in = a("Zoom &In", lambda: self._with_canvas("zoom_in"),
                             "Ctrl++", "zoom_in")
        self.act_zoom_out = a("Zoom &Out", lambda: self._with_canvas("zoom_out"),
                              "Ctrl+-", "zoom_out")
        self.act_zoom_fit = a("&Fit to Window", lambda: self._with_canvas("zoom_to_fit"),
                              "Ctrl+Shift+A", "zoom_fit")
        self.act_zoom_100 = a("&Actual Size", lambda: self._with_canvas("zoom_actual"),
                              "Ctrl+Alt+N")
        self.act_grid = a("Pixel &Grid", self.toggle_grid, "", checkable=True,
                          tip="Shows pixel boundaries above 400% zoom")

        self.act_select_all = a("Select &All", self.select_all, "Ctrl+A")
        self.act_select_none = a("Select &None", self.select_none, "Ctrl+D")
        self.act_invert = a("&Invert", self.invert_selection, "Ctrl+Shift+I")
        self.act_feather = a("&Feather...", self.feather_selection)
        self.act_expand = a("&Expand...", lambda: self.grow_selection(+1))
        self.act_contract = a("&Contract...", lambda: self.grow_selection(-1))
        self.act_from_mask = a("From Mask", self.selection_from_mask)
        self.act_promote = a("&Promote Selection to Layer", self.promote_selection,
                             "Ctrl+Shift+P")

        self.act_resize = a("&Resize...", self.resize_image, "Ctrl+Shift+R", "image")
        self.act_canvas = a("&Canvas Size...", self.canvas_size)
        self.act_crop_sel = a("Crop to &Selection", self.crop_to_selection, "Ctrl+Shift+X",
                              "crop")
        self.act_rot_left = a("Rotate Left", lambda: self.rotate_90(-1), "", "rotate_left")
        self.act_rot_right = a("Rotate Right", lambda: self.rotate_90(1), "", "rotate_right")
        self.act_rot_free = a("Free Rotate...", self.free_rotate)
        self.act_flip_h = a("Mirror Horizontally", lambda: self.flip(True, False),
                            "", "flip_h")
        self.act_flip_v = a("Flip Vertically", lambda: self.flip(False, True), "", "flip_v")

        self.act_add_layer = a("New &Raster Layer", self.add_raster_layer, "Ctrl+Shift+N")
        self.act_effects = a("&Effect Browser\u2026", self.open_effect_browser,
                             "Shift+E", "image",
                             tip="Try every effect on your own picture, side by side")
        self.act_add_vector = a("New &Vector Layer",
                                lambda: self.add_vector_layer(), "Ctrl+Alt+V", "shape")
        self.act_to_raster = a("Convert to Raster Layer", self.convert_to_raster,
                               tip="Turns text and shapes into pixels, so brushes "
                                   "and adjustments can work on them")

        self.act_obj_front = a("Bring to &Front", lambda: self.reorder_object("front"),
                               "Ctrl+Shift+Up")
        self.act_obj_forward = a("Bring Forward", lambda: self.reorder_object("forward"),
                                 "Ctrl+Up")
        self.act_obj_backward = a("Send Backward", lambda: self.reorder_object("backward"),
                                  "Ctrl+Down")
        self.act_obj_back = a("Send to &Back", lambda: self.reorder_object("back"),
                              "Ctrl+Shift+Down")
        self.act_obj_duplicate = a("&Duplicate Object", self.duplicate_object)
        self.act_obj_delete = a("Delete Object", self.delete_object)
        self.act_add_group = a("New Layer &Group", self.add_layer_group)
        self.act_duplicate = a("&Duplicate Layer", self.duplicate_layer, "Ctrl+Shift+D")
        self.act_delete_layer = a("De&lete Layer", self.delete_layer)
        self.act_merge_down = a("&Merge Down", self.merge_down, "Ctrl+Shift+M")
        self.act_flatten = a("&Flatten Image", self.flatten_image, "Ctrl+Shift+F")
        self.act_add_mask = a("Add Mask", self.add_layer_mask)
        self.act_mask_from_sel = a("Add Mask from Selection", self.mask_from_selection)
        self.act_delete_mask = a("Delete Mask", self.delete_layer_mask)

        self.act_prefs = a("&Preferences...", self.show_preferences, "", "settings")
        self.act_about = a(f"&About {APP_NAME}", self.show_about)
        self.act_batch = a("&Batch Process...", self.show_batch, "", "batch")

    # --- menus -----------------------------------------------------------

    def _build_menus(self) -> None:
        bar = self.menuBar()

        file_menu = bar.addMenu("&File")
        file_menu.addAction(self.act_new)
        file_menu.addAction(self.act_open)
        self.recent_menu = file_menu.addMenu("Open &Recent")
        self._rebuild_recent_menu()
        file_menu.addSeparator()
        file_menu.addAction(self.act_save)
        file_menu.addAction(self.act_save_as)
        file_menu.addSeparator()
        file_menu.addAction(self.act_batch)
        file_menu.addSeparator()
        file_menu.addAction(self.act_close)
        file_menu.addAction(self.act_quit)

        edit_menu = bar.addMenu("&Edit")
        edit_menu.addAction(self.act_undo)
        edit_menu.addAction(self.act_redo)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_copy)
        edit_menu.addAction(self.act_paste)
        edit_menu.addAction(self.act_paste_image)
        edit_menu.addAction(self.act_clear)
        edit_menu.addSeparator()
        edit_menu.addAction(self.act_prefs)

        view_menu = bar.addMenu("&View")
        view_menu.addAction(self.act_zoom_in)
        view_menu.addAction(self.act_zoom_out)
        view_menu.addAction(self.act_zoom_fit)
        view_menu.addAction(self.act_zoom_100)
        view_menu.addSeparator()
        view_menu.addAction(self.act_grid)
        self.palettes_menu = view_menu.addMenu("&Palettes")
        theme_menu = view_menu.addMenu("&Theme")
        group = QActionGroup(self)
        for name in theme_mod.THEMES:
            action = QAction(name, self, checkable=True)
            action.setChecked(name == self.prefs.theme)
            action.triggered.connect(lambda _c, n=name: self.set_theme(n))
            group.addAction(action)
            theme_menu.addAction(action)

        image_menu = bar.addMenu("&Image")
        image_menu.addAction(self.act_resize)
        image_menu.addAction(self.act_canvas)
        image_menu.addSeparator()
        image_menu.addAction(self.act_crop_sel)
        image_menu.addSeparator()
        image_menu.addAction(self.act_rot_left)
        image_menu.addAction(self.act_rot_right)
        image_menu.addAction(self.act_rot_free)
        image_menu.addSeparator()
        image_menu.addAction(self.act_flip_h)
        image_menu.addAction(self.act_flip_v)

        self.adjust_menu = bar.addMenu("&Adjust")
        self.adjust_menu.addAction(self.act_effects)
        self.adjust_menu.addSeparator()
        self._build_adjust_menu(self.adjust_menu, "Adjust")

        layers_menu = bar.addMenu("&Layers")
        layers_menu.addAction(self.act_add_layer)
        layers_menu.addAction(self.act_add_vector)
        self.adjustment_layer_menu = layers_menu.addMenu("New &Adjustment Layer")
        self._build_adjustment_layer_menu()
        layers_menu.addAction(self.act_add_group)
        layers_menu.addAction(self.act_duplicate)
        layers_menu.addAction(self.act_delete_layer)
        layers_menu.addSeparator()
        mask_menu = layers_menu.addMenu("&Mask")
        mask_menu.addAction(self.act_add_mask)
        mask_menu.addAction(self.act_mask_from_sel)
        mask_menu.addAction(self.act_delete_mask)
        layers_menu.addSeparator()
        layers_menu.addAction(self.act_to_raster)
        layers_menu.addAction(self.act_merge_down)
        layers_menu.addAction(self.act_flatten)

        objects_menu = bar.addMenu("&Objects")
        objects_menu.addAction(self.act_obj_front)
        objects_menu.addAction(self.act_obj_forward)
        objects_menu.addAction(self.act_obj_backward)
        objects_menu.addAction(self.act_obj_back)
        objects_menu.addSeparator()
        align_menu = objects_menu.addMenu("&Align to Canvas")
        for label, how in (("Left", "left"), ("Centre", "centre"), ("Right", "right"),
                           ("Top", "top"), ("Middle", "middle"), ("Bottom", "bottom")):
            action = align_menu.addAction(label)
            action.triggered.connect(lambda _c, h=how: self.align_object(h))
        objects_menu.addSeparator()
        objects_menu.addAction(self.act_obj_duplicate)
        objects_menu.addAction(self.act_obj_delete)
        self.objects_menu = objects_menu

        sel_menu = bar.addMenu("&Selections")
        sel_menu.addAction(self.act_select_all)
        sel_menu.addAction(self.act_select_none)
        sel_menu.addAction(self.act_invert)
        sel_menu.addSeparator()
        sel_menu.addAction(self.act_feather)
        sel_menu.addAction(self.act_expand)
        sel_menu.addAction(self.act_contract)
        sel_menu.addSeparator()
        sel_menu.addAction(self.act_from_mask)
        sel_menu.addAction(self.act_promote)

        window_menu = bar.addMenu("&Window")
        window_menu.aboutToShow.connect(lambda: self._rebuild_window_menu(window_menu))

        help_menu = bar.addMenu("&Help")
        help_menu.addAction(self.act_about)

    def _build_adjust_menu(self, menu: QMenu, section: str) -> None:
        """Build the Adjust menu from the registry, so a new adjustment appears
        simply by being registered."""
        submenus: dict[tuple, QMenu] = {}
        specs = sorted(registry.by_menu(section), key=lambda s: s.menu)
        for spec in specs:
            path = spec.menu[1:-1]
            parent = menu
            for depth in range(len(path)):
                key = path[: depth + 1]
                if key not in submenus:
                    submenus[key] = parent.addMenu(path[depth])
                parent = submenus[key]
            action = QAction(spec.menu[-1] + ("..." if spec.params else ""), self)
            if spec.hint:
                action.setToolTip(spec.hint)
                action.setStatusTip(spec.hint)
            action.triggered.connect(lambda _c, n=spec.name: self.run_adjustment(n))
            parent.addAction(action)

    def _build_adjustment_layer_menu(self) -> None:
        menu = self.adjustment_layer_menu
        menu.clear()
        for spec in sorted(registry.REGISTRY.values(), key=lambda s: s.label):
            if not spec.layerable or not spec.params:
                continue
            action = QAction(spec.label, self)
            action.triggered.connect(
                lambda _c, n=spec.name: self.add_adjustment_layer(n))
            menu.addAction(action)

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        files = [f for f in self.prefs.recent_files if Path(f).is_file()]
        if not files:
            action = self.recent_menu.addAction("(nothing yet)")
            action.setEnabled(False)
            return
        for path in files:
            action = self.recent_menu.addAction(Path(path).name)
            action.setStatusTip(path)
            action.triggered.connect(lambda _c, p=path: self.open_path(Path(p)))
        self.recent_menu.addSeparator()
        clear = self.recent_menu.addAction("Clear list")
        clear.triggered.connect(self._clear_recent)

    def _clear_recent(self) -> None:
        self.prefs.recent_files.clear()
        self.prefs.save()
        self._rebuild_recent_menu()
        self._refresh_recent_label()

    def _rebuild_window_menu(self, menu: QMenu) -> None:
        menu.clear()
        for i, entry in enumerate(self.documents):
            action = menu.addAction(entry.title)
            action.setCheckable(True)
            action.setChecked(i == self._current)
            action.triggered.connect(lambda _c, idx=i: self.tab_bar.setCurrentIndex(idx))
        if not self.documents:
            menu.addAction("(no open images)").setEnabled(False)

    # --- toolbars ----------------------------------------------------------

    def _build_toolbars(self) -> None:
        bar = QToolBar("Standard")
        bar.setObjectName("standard_toolbar")
        bar.setIconSize(QSize(20, 20))
        bar.setMovable(False)
        for action in (self.act_new, self.act_open, self.act_save):
            bar.addAction(action)
        bar.addSeparator()
        for action in (self.act_undo, self.act_redo):
            bar.addAction(action)
        bar.addSeparator()
        for action in (self.act_copy, self.act_paste):
            bar.addAction(action)
        bar.addSeparator()
        for action in (self.act_crop_sel, self.act_rot_left, self.act_rot_right,
                       self.act_flip_h):
            bar.addAction(action)
        bar.addSeparator()
        for action in (self.act_zoom_out, self.act_zoom_in, self.act_zoom_fit):
            bar.addAction(action)

        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.addItems(["12%", "25%", "50%", "66%", "100%", "200%",
                                "400%", "800%"])
        self.zoom_box.setCurrentText("100%")
        self.zoom_box.setFixedWidth(84)
        self.zoom_box.activated.connect(self._zoom_box_changed)
        self.zoom_box.lineEdit().returnPressed.connect(
            lambda: self._zoom_box_changed(-1))
        bar.addWidget(self.zoom_box)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(spacer)
        bar.addAction(self.act_prefs)
        self.addToolBar(Qt.TopToolBarArea, bar)
        self.standard_toolbar = bar

        self.addToolBarBreak(Qt.TopToolBarArea)
        options = QToolBar("Tool Options")
        options.setObjectName("tool_options_toolbar")
        options.setMovable(False)
        options.setIconSize(QSize(18, 18))
        self.options_host = QWidget()
        self.options_layout = QHBoxLayout(self.options_host)
        self.options_layout.setContentsMargins(6, 2, 6, 2)
        self.options_layout.setSpacing(8)
        options.addWidget(self.options_host)
        self.addToolBar(Qt.TopToolBarArea, options)
        self.options_toolbar = options

    def _build_tool_palette(self) -> None:
        bar = QToolBar("Tools")
        bar.setObjectName("tools_toolbar")
        bar.setOrientation(Qt.Vertical)
        bar.setIconSize(QSize(22, 22))
        bar.setMovable(False)
        self.tool_buttons: dict[int, QToolButton] = {}

        for slot, group in enumerate(tool_registry.TOOL_LAYOUT):
            button = QToolButton()
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setIconSize(QSize(22, 22))
            self._group_choice[slot] = group[0]
            self._decorate_tool_button(button, group[0], len(group) > 1)
            button.clicked.connect(
                lambda _c=False, s=slot: self.select_tool(self._group_choice[s]))
            if len(group) > 1:
                button.setContextMenuPolicy(Qt.CustomContextMenu)
                button.customContextMenuRequested.connect(
                    lambda pos, s=slot, b=button: self._show_tool_flyout(s, b, pos))
                button.setToolButtonStyle(Qt.ToolButtonIconOnly)
            self.tool_buttons[slot] = button
            bar.addWidget(button)
            if slot in (3, 6, 8, 11):
                bar.addSeparator()
        self.addToolBar(Qt.LeftToolBarArea, bar)
        self.tools_toolbar = bar

    def _decorate_tool_button(self, button: QToolButton, tool_name: str,
                              has_flyout: bool) -> None:
        cls = tool_registry.TOOLS[tool_name]
        button.setIcon(icons.icon(cls.icon, 22))
        tip = f"{cls.label}"
        if cls.shortcut:
            tip += f"  ({cls.shortcut})"
        if cls.hint:
            tip += f"\n{cls.hint}"
        if has_flyout:
            tip += "\nRight-click for more tools"
        button.setToolTip(tip)
        button.setProperty("tool_name", tool_name)

    def _show_tool_flyout(self, slot: int, button: QToolButton, pos: QPoint) -> None:
        menu = QMenu(self)
        for name in tool_registry.TOOL_LAYOUT[slot]:
            cls = tool_registry.TOOLS[name]
            action = menu.addAction(icons.icon(cls.icon, 18), cls.label)
            action.triggered.connect(lambda _c, n=name, s=slot: self._choose_tool(s, n))
        menu.exec(button.mapToGlobal(pos))

    def _choose_tool(self, slot: int, name: str) -> None:
        self._group_choice[slot] = name
        self._decorate_tool_button(self.tool_buttons[slot], name,
                                   len(tool_registry.TOOL_LAYOUT[slot]) > 1)
        self.select_tool(name)

    # --- docks -------------------------------------------------------------

    def _dock(self, title: str, widget: QWidget, area, glyph: str = "") -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(f"dock_{title.lower().replace(' ', '_')}")
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetMovable |
                         QDockWidget.DockWidgetFloatable |
                         QDockWidget.DockWidgetClosable)
        self.addDockWidget(area, dock)
        action = dock.toggleViewAction()
        if glyph:
            action.setIcon(icons.icon(glyph, 16))
        self.palettes_menu.addAction(action)
        return dock

    def _build_docks(self) -> None:
        self.layers_palette = LayersPalette(self)
        self.histogram_palette = HistogramPalette(self)
        self.materials_palette = MaterialsPalette(self)
        self.overview_palette = OverviewPalette(self)
        self.history_palette = HistoryPalette(self)
        self.learning_palette = LearningPalette(self)

        right = Qt.RightDockWidgetArea
        self.dock_materials = self._dock("Materials", self.materials_palette, right,
                                         "materials")
        self.dock_overview = self._dock("Overview", self.overview_palette, right,
                                        "overview")
        self.dock_histogram = self._dock("Histogram", self.histogram_palette, right,
                                         "histogram")
        self.dock_layers = self._dock("Layers", self.layers_palette, right, "layers")
        self.dock_history = self._dock("History", self.history_palette, right, "history")
        self.dock_learning = self._dock("Learning Centre", self.learning_palette,
                                        Qt.LeftDockWidgetArea, "learning")

        self.tabifyDockWidget(self.dock_histogram, self.dock_history)
        self.dock_histogram.raise_()
        self.resizeDocks([self.dock_materials, self.dock_layers],
                         [230, 330], Qt.Vertical)
        self.dock_learning.setVisible(self.prefs.show_learning_centre)

    def _build_statusbar(self) -> None:
        bar = self.statusBar()
        self.status_message = QLabel("")
        bar.addWidget(self.status_message, 1)

        self.status_position = QLabel("")
        self.status_position.setMinimumWidth(130)
        bar.addPermanentWidget(self.status_position)

        self.status_color = QLabel("")
        self.status_color.setMinimumWidth(170)
        bar.addPermanentWidget(self.status_color)

        self.status_size = QLabel("")
        self.status_size.setMinimumWidth(170)
        bar.addPermanentWidget(self.status_size)

        self.status_zoom = QLabel("")
        self.status_zoom.setMinimumWidth(60)
        bar.addPermanentWidget(self.status_zoom)

    # ======================================================== document state

    @property
    def entry(self) -> OpenDocument | None:
        if 0 <= self._current < len(self.documents):
            return self.documents[self._current]
        return None

    @property
    def document(self) -> Document | None:
        entry = self.entry
        return entry.document if entry else None

    @property
    def canvas(self) -> Canvas | None:
        entry = self.entry
        return entry.canvas if entry else None

    @property
    def history(self) -> History | None:
        entry = self.entry
        return entry.history if entry else None

    def add_document(self, doc: Document) -> None:
        canvas = Canvas(doc, self)
        canvas.display_transform = self.display_transform
        canvas.cursor_moved.connect(self._cursor_moved)
        canvas.cursor_left.connect(lambda: self.status_position.setText(""))
        canvas.zoom_changed.connect(self._zoom_changed)

        history = History(limit=self.prefs.undo_steps,
                          on_change=self.after_history_change)
        entry = OpenDocument(doc, canvas, history)
        self.documents.append(entry)
        self.stack.addWidget(canvas)

        self.tab_bar.blockSignals(True)
        index = self.tab_bar.addTab(entry.title)
        self.tab_bar.blockSignals(False)
        self.tab_bar.setVisible(True)
        self.tab_bar.setCurrentIndex(index)
        if self._current != index:
            self._activate(index)
        canvas.zoom_to_fit()
        self.refresh_all()

    def _activate(self, index: int) -> None:
        self._current = index
        entry = self.entry
        if entry is None:
            self.stack.setCurrentWidget(self.start_page)
            return
        self.stack.setCurrentWidget(entry.canvas)
        entry.canvas.set_tool(self._tool_instance(self._tool_name))
        entry.canvas.setFocus()
        self.refresh_all()

    def _tab_changed(self, index: int) -> None:
        if 0 <= index < len(self.documents):
            self._activate(index)

    def close_document(self, index: int) -> None:
        if not (0 <= index < len(self.documents)):
            return
        entry = self.documents[index]
        if entry.document.dirty:
            name = entry.document.path.name if entry.document.path else "Untitled"
            answer = QMessageBox.question(
                self, "Save changes?",
                f"Save changes to “{name}” before closing?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Save:
                self._current = index
                if not self.save_file():
                    return

        self.stack.removeWidget(entry.canvas)
        entry.canvas.deleteLater()
        del self.documents[index]
        self.tab_bar.blockSignals(True)
        self.tab_bar.removeTab(index)
        self.tab_bar.blockSignals(False)

        if not self.documents:
            self._current = -1
            self.tab_bar.hide()
            self.show_start_page()
            self.refresh_all()
        else:
            self._activate(min(index, len(self.documents) - 1))
            self.tab_bar.setCurrentIndex(self._current)

    def show_start_page(self) -> None:
        self._refresh_recent_label()
        self.stack.setCurrentWidget(self.start_page)

    # ============================================================ file menu

    def new_file(self) -> None:
        from .dialogs.simple import NewImageDialog

        dialog = NewImageDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width, height, color, dpi = dialog.result_values()
        doc = Document.blank(width, height, color)
        doc.dpi = dpi
        self.add_document(doc)

    def open_file(self) -> None:
        patterns = " ".join(f"*{e}" for e in fileio.READ_EXTENSIONS)
        start = self.prefs.last_open_dir or str(Path.home())
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Open Image", start,
            f"Images ({patterns});;All files (*)")
        for path in paths:
            self.open_path(Path(path))

    def open_path(self, path: Path) -> None:
        try:
            doc = fileio.open_document(path)
        except Exception as exc:
            QMessageBox.warning(self, "Could not open file",
                                f"{path.name} could not be opened.\n\n{exc}")
            return
        from ..color.profiles import convert_to_working

        if doc.profile:
            base = doc.layers[0]
            if isinstance(base, RasterLayer):
                base.pixels = convert_to_working(base.pixels, doc.profile,
                                                 self.color_settings)
            doc.profile_name = self.color_settings.working_space
        doc.dirty = False
        self.prefs.last_open_dir = str(path.parent)
        self.prefs.remember_file(str(path))
        self.prefs.save()
        self._rebuild_recent_menu()
        self.add_document(doc)
        self.show_status(f"Opened {path.name} — {doc.width} × {doc.height} px")

    def save_file(self) -> bool:
        doc = self.document
        if doc is None:
            return False
        if doc.path is None:
            return self.save_file_as()
        return self._write(doc, doc.path)

    def save_file_as(self) -> bool:
        doc = self.document
        if doc is None:
            return False
        start = str(doc.path) if doc.path else str(
            Path(self.prefs.last_save_dir or Path.home()) / "untitled.borel")
        filters = ";;".join(f"{label} (*{ext})"
                            for ext, label in fileio.WRITE_FORMATS.items())
        path, _ = QFileDialog.getSaveFileName(self, "Save Image As", start, filters)
        if not path:
            return False
        return self._write(doc, Path(path))

    def _write(self, doc: Document, path: Path) -> bool:
        try:
            if path.suffix.lower() in (".jpg", ".jpeg", ".webp"):
                fileio.save_document(doc, path, quality=self.prefs.jpeg_quality)
            else:
                fileio.save_document(doc, path)
        except Exception as exc:
            QMessageBox.warning(self, "Could not save file",
                                f"{path.name} could not be written.\n\n{exc}")
            return False
        self.prefs.last_save_dir = str(path.parent)
        self.prefs.remember_file(str(path))
        self.prefs.save()
        self._rebuild_recent_menu()
        self._refresh_tab_title()
        self.show_status(f"Saved {path.name}")
        return True

    # ============================================================ edit menu

    def undo(self, refresh: bool = True) -> None:
        history = self.history
        if history is None or not history.can_undo:
            return
        label = history.undo()
        if refresh:
            self.after_history_change()
            self.show_status(f"Undo: {label}")

    def redo(self) -> None:
        history = self.history
        if history is None or not history.can_redo:
            return
        label = history.redo()
        self.after_history_change()
        self.show_status(f"Redo: {label}")

    def after_history_change(self) -> None:
        doc = self.document
        if doc is not None:
            doc.touch()
        self.refresh_canvas()
        self._update_actions()
        self.history_palette.refresh()
        self.layers_palette.refresh()

    def copy_selection(self) -> None:
        doc = self.document
        if doc is None:
            return
        buf = doc.composite()
        sel = doc.selection
        if sel.active:
            bounds = sel.bounds()
            if bounds is None:
                return
            x, y, w, h = bounds
            crop = buf[y:y + h, x:x + w].copy()
            crop[..., 3] *= sel.coverage()[y:y + h, x:x + w]
        else:
            crop = buf.copy()
        from .canvas import numpy_to_qimage
        QApplication.clipboard().setImage(numpy_to_qimage(crop))
        self.show_status("Copied to the clipboard")

    def _clipboard_buffer(self) -> np.ndarray | None:
        image = QApplication.clipboard().image()
        if image.isNull():
            return None
        image = image.convertToFormat(image.Format_RGBA8888)
        width, height = image.width(), image.height()
        ptr = image.constBits()
        arr = np.frombuffer(ptr, dtype=np.uint8, count=image.sizeInBytes())
        arr = arr.reshape(height, image.bytesPerLine() // 4, 4)[:, :width]
        return px.from_u8(np.ascontiguousarray(arr))

    def paste_as_layer(self) -> None:
        doc = self.document
        buf = self._clipboard_buffer()
        if buf is None:
            self.show_status("The clipboard holds no image")
            return
        if doc is None:
            self.add_document(Document.from_image(buf, name="Pasted"))
            return
        placed = px.new_image(doc.width, doc.height, (0, 0, 0, 0))
        h = min(doc.height, buf.shape[0])
        w = min(doc.width, buf.shape[1])
        placed[:h, :w] = buf[:h, :w]
        layer = RasterLayer.from_image(placed, name="Pasted Layer")
        self._push_layer_command(layer, "Paste as New Layer")

    def paste_as_image(self) -> None:
        buf = self._clipboard_buffer()
        if buf is None:
            self.show_status("The clipboard holds no image")
            return
        self.add_document(Document.from_image(buf, name="Pasted"))

    def clear_selection_pixels(self) -> None:
        doc = self.document
        if doc is None:
            return
        layer = doc.active_layer
        if not isinstance(layer, RasterLayer):
            self.show_status("Select a raster layer to clear.")
            return
        sel = doc.selection
        coverage = sel.coverage()
        bounds = sel.bounds() or (0, 0, doc.width, doc.height)
        x, y, w, h = bounds
        before = layer.pixels[y:y + h, x:x + w].copy()
        after = before.copy()
        after[..., 3] *= (1.0 - coverage[y:y + h, x:x + w])
        self.history.push(PixelPatch(layer.pixels, x, y, before, after,
                                     label="Clear", on_change=doc.touch))
        doc.touch()
        self.refresh_canvas()

    # ========================================================= adjustments

    def open_effect_browser(self) -> None:
        """Show every effect rendered on the current picture, and apply the pick."""
        doc = self.document
        if doc is None:
            return
        layer = doc.active_layer
        if not isinstance(layer, RasterLayer):
            self.show_status("The Effect Browser needs a raster layer. "
                             "Pick one in the Layers palette.")
            return

        browser = EffectBrowser(self, layer.pixels, parent=self)
        if browser.exec() != QDialog.DialogCode.Accepted or not browser.result:
            return
        op, values, modify = browser.result
        if modify:
            # "Modify" hands over to the effect's own dialog, starting from
            # the settings the thumbnail was showing.
            self.run_adjustment(op, params=values)
            return
        spec = registry.get(op)
        if spec is not None:
            self._apply_adjustment_to_layer(spec, layer, values)

    def run_adjustment(self, name: str, params: dict | None = None) -> None:
        """Open an adjustment's dialog and apply the result to the active layer."""
        doc = self.document
        spec = registry.get(name)
        if doc is None or spec is None:
            return
        layer = doc.active_layer
        if not isinstance(layer, RasterLayer):
            self.show_status(
                f"{spec.label} needs a raster layer. Pick one in the Layers palette, "
                "or add it as an adjustment layer instead.")
            return

        source = layer.pixels
        if not spec.params:
            self._apply_adjustment_to_layer(spec, layer, spec.defaults())
            return

        last = self.presets.get(name, "__last__")
        dialog = dialog_class(spec.dialog)(self, spec, source,
                                           params or last, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            values = dialog.result_params()
            self.presets.put(name, "__last__", values)
            self._apply_adjustment_to_layer(spec, layer, values)

    def _apply_adjustment_to_layer(self, spec, layer: RasterLayer, values: dict) -> None:
        doc = self.document
        self.show_status(f"Applying {spec.label}…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            result = registry.apply(spec.name, layer.pixels, **values)
        finally:
            QApplication.restoreOverrideCursor()

        sel = doc.selection
        if sel.active:
            coverage = sel.coverage()[..., None]
            result = layer.pixels + (result - layer.pixels) * coverage
        before = layer.pixels.copy()
        self.history.push(PixelPatch(layer.pixels, 0, 0, before,
                                     result.astype(np.float32),
                                     label=spec.label, on_change=doc.touch))
        doc.touch()
        self.refresh_canvas()
        self.show_status(f"{spec.label} applied")

    def add_adjustment_layer(self, name: str) -> None:
        doc = self.document
        spec = registry.get(name)
        if doc is None or spec is None:
            return
        dialog = dialog_class(spec.dialog)(self, spec, doc.composite(), parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.result_params()
        layer = AdjustmentLayer(name=spec.label, op=name, params=values)
        self._push_layer_command(layer, f"New {spec.label} Layer")

    def new_adjustment_layer_menu(self) -> None:
        self.adjustment_layer_menu.exec(self.cursor().pos())

    def edit_adjustment_layer(self, layer: AdjustmentLayer) -> None:
        doc = self.document
        spec = registry.get(layer.op)
        if doc is None or spec is None:
            return
        index = doc.layers.index(layer) if layer in doc.layers else -1
        below = doc._composite_list(doc.layers[:index]) if index > 0 else doc.composite()
        dialog = dialog_class(spec.dialog)(self, spec, below, dict(layer.params),
                                           parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        old = dict(layer.params)
        new = dialog.result_params()

        def do():
            layer.params = dict(new)
            doc.touch()

        def undo():
            layer.params = dict(old)
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label=f"Edit {spec.label}"))
        self.refresh_all()

    def suggest_params(self, op: str, buf: np.ndarray) -> dict | None:
        if op == "smart_photo_fix":
            return adjust_ops.suggest_photo_fix(buf)
        if op == "white_balance":
            return {"temperature": 6500, "tint": 0, "strength": 100}
        if op == "histogram_stretch":
            return {"clip": 0.2}
        return None

    # --------------------------------------------------- dialog previews

    def set_canvas_preview(self, buf: np.ndarray) -> None:
        canvas = self.canvas
        doc = self.document
        if canvas is None or doc is None:
            return
        layer = doc.active_layer
        if isinstance(layer, RasterLayer) and buf.shape == layer.pixels.shape:
            # Composite the previewed layer in place of the real one, so blend
            # modes and the layers above it still apply.
            saved = layer.pixels
            layer.pixels = buf
            try:
                composite = doc.composite(force=True)
            finally:
                layer.pixels = saved
                doc.touch()
            canvas.set_preview(composite)
        else:
            canvas.set_preview(buf)

    def clear_canvas_preview(self) -> None:
        if self.canvas is not None:
            self.canvas.clear_preview()

    # ============================================================= presets

    def presets_for(self, op: str) -> list[str]:
        return [n for n in self.presets.names(op) if not n.startswith("__")]

    def load_preset(self, op: str, name: str) -> dict | None:
        return self.presets.get(op, name)

    def save_preset(self, op: str, name: str, values: dict) -> None:
        self.presets.put(op, name, values)

    # ========================================================== layer menu

    def _push_layer_command(self, layer, label: str, index: int | None = None) -> None:
        doc = self.document
        if doc is None:
            return
        position = doc.active_index + 1 if index is None else index
        previous_active = doc.active_index

        def do():
            doc.layers.insert(min(position, len(doc.layers)), layer)
            doc.active_index = min(position, len(doc.layers) - 1)
            doc.touch()

        def undo():
            if layer in doc.layers:
                doc.layers.remove(layer)
            doc.active_index = min(previous_active, len(doc.layers) - 1)
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label=label))
        self.refresh_all()

    def add_raster_layer(self) -> None:
        doc = self.document
        if doc is None:
            return
        name = f"Raster {sum(1 for l in doc.layers if l.kind == 'raster') + 1}"
        layer = RasterLayer.transparent(doc.width, doc.height, name)
        self._push_layer_command(layer, "New Raster Layer")

    def add_vector_layer(self):
        """Add an empty vector layer, make it active and return it.

        The text and shape tools call this when they need somewhere to put a
        new object, so it has to hand the layer back.
        """
        doc = self.document
        if doc is None:
            return None
        count = sum(1 for l in doc.layers if isinstance(l, VectorLayer)) + 1
        layer = VectorLayer(name=f"Vector {count}", width=doc.width, height=doc.height)
        self._push_layer_command(layer, "New Vector Layer")
        return layer

    def convert_to_raster(self) -> None:
        """Replace a vector layer with its rendered pixels."""
        doc = self.document
        if doc is None:
            return
        index = doc.active_index
        layer = doc.active_layer
        if not isinstance(layer, VectorLayer):
            self.show_status("Select a vector layer to convert.")
            return
        rendered = RasterLayer.from_image(layer.render(doc.width, doc.height).copy(),
                                          name=layer.name)
        rendered.opacity = layer.opacity
        rendered.blend_mode = layer.blend_mode
        rendered.visible = layer.visible
        rendered.mask = layer.mask.copy() if layer.mask else None

        def do():
            doc.layers[index] = rendered
            doc.touch()

        def undo():
            doc.layers[index] = layer
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Convert to Raster Layer"))
        self.refresh_all()

    # --- vector objects, acted on through the Pick tool ------------------

    def _pick_tool(self):
        from .tools.vector import PickTool

        tool = self.canvas.tool if self.canvas is not None else None
        if isinstance(tool, PickTool):
            return tool
        return None

    def selected_object(self):
        """The object the Pick tool has selected, with its layer."""
        tool = self._pick_tool()
        if tool is None or tool.selected is None:
            return None, None
        return tool._layer, tool.selected

    def _require_object(self):
        layer, obj = self.selected_object()
        if obj is None:
            self.show_status("Select an object first with the Pick tool.")
            return None, None
        return layer, obj

    def reorder_object(self, where: str) -> None:
        layer, obj = self._require_object()
        if obj is None or layer is None:
            return
        objects = layer.objects
        old = objects.index(obj)
        if where == "front":
            new = len(objects) - 1
        elif where == "back":
            new = 0
        elif where == "forward":
            new = min(old + 1, len(objects) - 1)
        else:
            new = max(old - 1, 0)
        if new == old:
            return
        doc = self.document

        def move(src, dst):
            item = objects.pop(src)
            objects.insert(dst, item)
            layer.invalidate()
            doc.touch()

        self.history.push(CallbackCommand(lambda: move(old, new),
                                          lambda: move(new, old),
                                          label="Reorder Object"))
        self.refresh_canvas()

    def align_object(self, how: str) -> None:
        from ..core import vector as vec

        layer, obj = self._require_object()
        if obj is None or layer is None:
            return
        doc = self.document
        rect = obj.bounds()
        dx = dy = 0.0
        if how == "left":
            dx = -rect.left()
        elif how == "right":
            dx = doc.width - rect.right()
        elif how == "centre":
            dx = (doc.width - rect.width()) / 2.0 - rect.left()
        elif how == "top":
            dy = -rect.top()
        elif how == "bottom":
            dy = doc.height - rect.bottom()
        elif how == "middle":
            dy = (doc.height - rect.height()) / 2.0 - rect.top()
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return
        before = vec.snapshot_object(obj)
        obj.move_by(dx, dy)
        after = vec.snapshot_object(obj)

        def do():
            vec.restore_object(obj, after)
            layer.invalidate()
            doc.touch()

        def undo():
            vec.restore_object(obj, before)
            layer.invalidate()
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Align Object"), run=False)
        layer.invalidate()
        doc.touch()
        self.refresh_canvas()

    def duplicate_object(self) -> None:
        layer, obj = self._require_object()
        if obj is None or layer is None:
            return
        doc = self.document
        copy = obj.copy()
        copy.move_by(12.0, 12.0)

        def do():
            layer.objects.append(copy)
            layer.invalidate()
            doc.touch()

        def undo():
            if copy in layer.objects:
                layer.objects.remove(copy)
            layer.invalidate()
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Duplicate Object"))
        tool = self._pick_tool()
        if tool is not None:
            tool.select(layer, copy)
        self.refresh_canvas()

    def delete_object(self) -> None:
        layer, obj = self._require_object()
        if obj is None or layer is None:
            return
        tool = self._pick_tool()
        if tool is not None:
            tool.remove_object(layer, obj)
            tool.select(None, None)

    def add_layer_group(self) -> None:
        doc = self.document
        if doc is None:
            return
        group = GroupLayer(name=f"Group {sum(1 for l in doc.layers if l.kind == 'group') + 1}")
        self._push_layer_command(group, "New Layer Group")

    def duplicate_layer(self) -> None:
        doc = self.document
        if doc is None or doc.active_layer is None:
            return
        copy = doc.active_layer.copy()
        copy.name = f"{doc.active_layer.name} copy"
        self._push_layer_command(copy, "Duplicate Layer")

    def delete_layer(self) -> None:
        doc = self.document
        if doc is None or len(doc.layers) <= 1:
            self.show_status("An image must keep at least one layer.")
            return
        index = doc.active_index
        layer = doc.layers[index]

        def do():
            if layer in doc.layers:
                doc.layers.remove(layer)
            doc.active_index = max(0, min(index, len(doc.layers) - 1))
            doc.touch()

        def undo():
            doc.layers.insert(min(index, len(doc.layers)), layer)
            doc.active_index = index
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Delete Layer"))
        self.refresh_all()

    def merge_down(self) -> None:
        doc = self.document
        if doc is None or doc.active_index == 0:
            self.show_status("There is no layer below to merge into.")
            return
        index = doc.active_index
        upper = doc.layers[index]
        lower = doc.layers[index - 1]
        merged_pixels = doc._composite_list([lower, upper])
        merged = RasterLayer.from_image(merged_pixels, name=lower.name)
        originals = (lower, upper)

        def do():
            doc.layers[index - 1 : index + 1] = [merged]
            doc.active_index = index - 1
            doc.touch()

        def undo():
            doc.layers[index - 1 : index] = list(originals)
            doc.active_index = index
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Merge Down"))
        self.refresh_all()

    def flatten_image(self) -> None:
        doc = self.document
        if doc is None or len(doc.layers) == 1:
            return
        flat = RasterLayer.from_image(doc.composite().copy(), name="Background")
        originals = list(doc.layers)
        previous_active = doc.active_index

        def do():
            doc.layers = [flat]
            doc.active_index = 0
            doc.touch()

        def undo():
            doc.layers = list(originals)
            doc.active_index = previous_active
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Flatten Image"))
        self.refresh_all()

    def add_layer_mask(self, from_selection: bool = False) -> None:
        doc = self.document
        if doc is None or doc.active_layer is None:
            return
        layer = doc.active_layer
        if layer.mask is not None:
            self.show_status(f"“{layer.name}” already has a mask.")
            return
        if from_selection and doc.selection.active:
            mask = LayerMask(doc.selection.coverage().copy())
        else:
            mask = LayerMask.opaque(doc.width, doc.height)

        def do():
            layer.mask = mask
            doc.touch()

        def undo():
            layer.mask = None
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Add Layer Mask"))
        self.refresh_all()

    def mask_from_selection(self) -> None:
        if self.document is not None and not self.document.selection.active:
            self.show_status("Make a selection first.")
            return
        self.add_layer_mask(from_selection=True)

    def delete_layer_mask(self) -> None:
        doc = self.document
        if doc is None or doc.active_layer is None or doc.active_layer.mask is None:
            return
        layer = doc.active_layer
        mask = layer.mask

        def do():
            layer.mask = None
            doc.touch()

        def undo():
            layer.mask = mask
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Delete Layer Mask"))
        self.refresh_all()

    # --- layer properties, driven from the palette -----------------------

    def set_layer_opacity(self, value: float) -> None:
        doc = self.document
        layer = doc.active_layer if doc else None
        if layer is None:
            return
        old = layer.opacity
        if abs(old - value) < 1e-6:
            return

        def do():
            layer.opacity = value
            doc.touch()

        def undo():
            layer.opacity = old
            doc.touch()

        # Dragging the slider merges into one history entry.
        self.history.push(CallbackCommand(do, undo, label="Layer Opacity",
                                          merge_key=f"opacity:{layer.id}"))
        self.refresh_canvas()
        self.histogram_palette.refresh()

    def set_layer_blend_mode(self, mode) -> None:
        doc = self.document
        layer = doc.active_layer if doc else None
        if layer is None or mode is None or layer.blend_mode == mode:
            return
        old = layer.blend_mode

        def do():
            layer.blend_mode = mode
            doc.touch()

        def undo():
            layer.blend_mode = old
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Blend Mode"))
        self.refresh_canvas()
        self.histogram_palette.refresh()

    def toggle_layer_visibility(self, layer) -> None:
        doc = self.document
        if doc is None:
            return
        state = not layer.visible

        def do():
            layer.visible = state
            doc.touch()

        def undo():
            layer.visible = not state
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Toggle Visibility"))
        self.refresh_canvas()
        self.histogram_palette.refresh()

    def rename_layer(self, layer, name: str) -> None:
        doc = self.document
        if doc is None:
            return
        old = layer.name

        def do():
            layer.name = name
            doc.touch()

        def undo():
            layer.name = old
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label="Rename Layer"))
        self.layers_palette.refresh()
        self._refresh_tab_title()

    def move_layer(self, src: int, dst: int) -> None:
        doc = self.document
        if doc is None or src == dst:
            return

        def do():
            doc.move_layer(src, dst)

        def undo():
            doc.move_layer(dst, src)

        self.history.push(CallbackCommand(do, undo, label="Rearrange Layers"))
        self.refresh_all()

    def layer_selection_changed(self) -> None:
        self.histogram_palette.refresh()
        self._update_actions()

    # ======================================================= selection menu

    def run_selection_change(self, mutate, label: str) -> None:
        """Wrap a selection edit in an undoable command."""
        doc = self.document
        if doc is None:
            return
        before = doc.selection.mask
        before = None if before is None else before.copy()

        def do():
            mutate(doc.selection)
            doc.touch()

        def undo():
            doc.selection.set_mask(None if before is None else before.copy())
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label=label))
        self.refresh_canvas()
        self._update_actions()

    def select_all(self) -> None:
        self.run_selection_change(lambda s: s.select_all(), "Select All")

    def select_none(self) -> None:
        self.run_selection_change(lambda s: s.select_none(), "Select None")

    def invert_selection(self) -> None:
        self.run_selection_change(lambda s: s.invert(), "Invert Selection")

    def feather_selection(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        value, ok = QInputDialog.getInt(self, "Feather Selection",
                                        "Feather radius (pixels):", 5, 0, 500)
        if ok:
            self.run_selection_change(lambda s: s.feather(value), "Feather Selection")

    def grow_selection(self, direction: int) -> None:
        from PySide6.QtWidgets import QInputDialog

        word = "Expand" if direction > 0 else "Contract"
        value, ok = QInputDialog.getInt(self, f"{word} Selection",
                                        "Number of pixels:", 3, 1, 500)
        if ok:
            self.run_selection_change(lambda s: s.expand(direction * value),
                                      f"{word} Selection")

    def selection_from_mask(self) -> None:
        doc = self.document
        layer = doc.active_layer if doc else None
        if layer is None or layer.mask is None:
            self.show_status("The active layer has no mask.")
            return
        data = layer.mask.data.copy()
        self.run_selection_change(lambda s: s.set_mask(data), "Selection from Mask")

    def promote_selection(self) -> None:
        doc = self.document
        if doc is None or not doc.selection.active:
            self.show_status("Make a selection first.")
            return
        buf = doc.composite().copy()
        buf[..., 3] *= doc.selection.coverage()
        layer = RasterLayer.from_image(buf, name="Promoted Selection")
        self._push_layer_command(layer, "Promote Selection to Layer")

    # ========================================================== image menu

    def _replace_all_layers(self, transform, label: str, new_size=None) -> None:
        """Apply a geometric change to every layer, mask and the selection.

        Undo puts back the *same* array objects this started with, and redo
        reuses the ones it produced the first time.  That matters because every
        earlier pixel edit in the history holds a direct reference to a layer's
        array: hand back a fresh array and those entries would be left writing
        into an orphaned buffer, and would appear to undo nothing at all.
        """
        doc = self.document
        if doc is None:
            return

        def walk(items):
            for item in items:
                yield item
                if isinstance(item, GroupLayer):
                    yield from walk(item.children)

        layers = list(walk(doc.layers))
        old_pixels = {id(l): l.pixels for l in layers if isinstance(l, RasterLayer)}
        old_masks = {id(l): l.mask.data for l in layers if l.mask is not None}
        old_size = (doc.width, doc.height)
        old_selection = doc.selection.mask

        # Filled in on the first run and reused by every later redo.
        new_pixels: dict[int, np.ndarray] = {}
        new_masks: dict[int, np.ndarray] = {}
        new_selection: list = []

        def transform_grey(data: np.ndarray) -> np.ndarray:
            out = transform(np.repeat(data[..., None], 4, axis=2))
            return np.ascontiguousarray(out[..., 0], dtype=np.float32)

        def do():
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                for layer in layers:
                    key = id(layer)
                    if isinstance(layer, RasterLayer):
                        if key not in new_pixels:
                            new_pixels[key] = transform(old_pixels[key])
                        layer.pixels = new_pixels[key]
                    if layer.mask is not None and key in old_masks:
                        if key not in new_masks:
                            new_masks[key] = transform_grey(old_masks[key])
                        layer.mask.data = new_masks[key]

                if new_size is not None:
                    doc.width, doc.height = new_size
                else:
                    first = next((l for l in layers if isinstance(l, RasterLayer)), None)
                    if first is not None:
                        doc.height, doc.width = first.pixels.shape[:2]

                doc.selection.resize(doc.width, doc.height)
                if old_selection is not None:
                    if not new_selection:
                        new_selection.append(transform_grey(old_selection))
                    doc.selection.set_mask(new_selection[0])
                doc.touch()
            finally:
                QApplication.restoreOverrideCursor()

        def undo():
            for layer in layers:
                key = id(layer)
                if isinstance(layer, RasterLayer) and key in old_pixels:
                    layer.pixels = old_pixels[key]
                if layer.mask is not None and key in old_masks:
                    layer.mask.data = old_masks[key]
            doc.width, doc.height = old_size
            doc.selection.resize(*old_size)
            doc.selection.set_mask(old_selection)
            doc.touch()

        self.history.push(CallbackCommand(do, undo, label=label))
        self.refresh_all()
        canvas = self.canvas
        if canvas is not None:
            canvas.zoom_to_fit()

    def resize_image(self) -> None:
        from .dialogs.simple import ResizeDialog

        doc = self.document
        if doc is None:
            return
        dialog = ResizeDialog(self, doc)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width, height, method = dialog.result_values()
        self._replace_all_layers(
            lambda buf: geom.resize(buf, width, height, method),
            f"Resize to {width} × {height}", new_size=(width, height))

    def canvas_size(self) -> None:
        from .dialogs.simple import CanvasSizeDialog

        doc = self.document
        if doc is None:
            return
        dialog = CanvasSizeDialog(self, doc)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width, height, anchor = dialog.result_values()
        self._replace_all_layers(
            lambda buf: geom.canvas_resize(buf, width, height, anchor),
            "Canvas Size", new_size=(width, height))

    def crop_document(self, x: int, y: int, w: int, h: int) -> None:
        self._replace_all_layers(lambda buf: geom.crop(buf, x, y, w, h),
                                 "Crop", new_size=(w, h))
        self.show_status(f"Cropped to {w} × {h} px")

    def crop_to_selection(self) -> None:
        doc = self.document
        if doc is None or not doc.selection.active:
            self.show_status("Make a selection first, then crop to it.")
            return
        bounds = doc.selection.bounds()
        if bounds is None:
            return
        self.crop_document(*bounds)

    def rotate_90(self, turns: int) -> None:
        doc = self.document
        if doc is None:
            return
        new_size = (doc.height, doc.width)
        self._replace_all_layers(lambda buf: geom.rotate90(buf, turns),
                                 "Rotate Right" if turns > 0 else "Rotate Left",
                                 new_size=new_size)

    def free_rotate(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        value, ok = QInputDialog.getDouble(self, "Free Rotate",
                                           "Rotation (degrees, clockwise):",
                                           0.0, -360.0, 360.0, 2)
        if ok and abs(value) > 1e-6:
            self.rotate_document(value, crop=False)

    def rotate_document(self, angle: float, crop: bool = True) -> None:
        doc = self.document
        if doc is None:
            return
        probe = geom.rotate(px.new_image(doc.width, doc.height, (0, 0, 0, 1)),
                            angle, expand=not crop)
        new_size = (probe.shape[1], probe.shape[0])
        if crop:
            new_size = (doc.width, doc.height)
        self._replace_all_layers(
            lambda buf: geom.rotate(buf, angle, expand=not crop),
            f"Rotate {angle:+.2f}°", new_size=new_size)

    def flip(self, horizontal: bool, vertical: bool) -> None:
        label = "Mirror" if horizontal else "Flip"
        self._replace_all_layers(
            lambda buf: geom.flip(buf, horizontal, vertical), label)

    def apply_perspective(self, corners, keep_size: bool = True) -> None:
        doc = self.document
        if doc is None:
            return
        width = doc.width if keep_size else None
        height = doc.height if keep_size else None
        self._replace_all_layers(
            lambda buf: geom.perspective(buf, corners, width, height),
            "Perspective Correction",
            new_size=(doc.width, doc.height) if keep_size else None)

    # =============================================================== tools

    def _tool_instance(self, name: str):
        tool = self._tool_cache.get(name)
        if tool is None:
            tool = tool_registry.create(name, self)
            self._tool_cache[name] = tool
        return tool

    def select_tool(self, name: str) -> None:
        if name not in tool_registry.TOOLS:
            return
        self._tool_name = name
        tool = self._tool_instance(name)
        canvas = self.canvas
        if canvas is not None:
            canvas.set_tool(tool)
        for slot, group in enumerate(tool_registry.TOOL_LAYOUT):
            button = self.tool_buttons.get(slot)
            if button is not None:
                button.setChecked(name in group and self._group_choice[slot] == name)
        self._build_tool_options(tool)
        self.learning_palette.show_topic(name)
        cls = tool_registry.TOOLS[name]
        self.show_status(cls.hint or cls.label)

    def _build_tool_options(self, tool) -> None:
        """Rebuild the Tool Options bar for the active tool."""
        while self.options_layout.count():
            item = self.options_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        label = QLabel(f"  {tool.label}:")
        label.setStyleSheet("font-weight: 600;")
        self.options_layout.addWidget(label)

        from .dialogs.base import ParamControls

        if tool.params:
            controls = ParamControls(
                [p for p in tool.params
                 if p.kind in ("int", "float", "bool", "choice")], tool.options)
            controls.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
            if hasattr(tool, "options_changed"):
                controls.changed.connect(tool.options_changed)
            self.tool_options_controls = controls
            self.options_layout.addWidget(controls)
        self.options_layout.addStretch(1)
        self._tool_action_host = QWidget()
        action_layout = QHBoxLayout(self._tool_action_host)
        action_layout.setContentsMargins(0, 0, 0, 0)
        self.options_layout.addWidget(self._tool_action_host)

    def refresh_actions(self) -> None:
        """Re-evaluate which menu entries apply, after something changed that
        the document itself does not know about, such as which object is
        selected."""
        self._update_actions()

    def refresh_tool_options(self) -> None:
        """Push a tool's option values back into the Tool Options bar, for when
        selecting an object should show that object's settings."""
        controls = getattr(self, "tool_options_controls", None)
        tool = self.canvas.tool if self.canvas is not None else None
        if controls is not None and tool is not None:
            controls.set_values(dict(tool.options))

    def set_text_editing(self, editing: bool) -> None:
        """While text is being typed, Delete belongs to the text, not the image."""
        self.act_clear.setEnabled(not editing and bool(
            self.document and self.document.selection.active))

    def set_tool_action_buttons(self, buttons) -> None:
        """Apply/Cancel buttons for tools that stage a change, such as Crop."""
        host = getattr(self, "_tool_action_host", None)
        if host is None:
            return
        layout = host.layout()
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for text, slot in buttons:
            button = QPushButton(text)
            button.clicked.connect(slot)
            if text == "Apply":
                button.setDefault(True)
            layout.addWidget(button)

    # ============================================================== colour

    def foreground_color(self) -> tuple:
        return self._foreground

    def background_color(self) -> tuple:
        return self._background

    def set_foreground_color(self, color) -> None:
        self._foreground = tuple(float(c) for c in color)
        self.materials_palette.refresh()

    def set_background_color(self, color) -> None:
        self._background = tuple(float(c) for c in color)
        self.materials_palette.refresh()

    def foreground_qcolor(self) -> QColor:
        return _to_qcolor(self._foreground)

    def background_qcolor(self) -> QColor:
        return _to_qcolor(self._background)

    def set_foreground_qcolor(self, color: QColor) -> None:
        self.set_foreground_color(_from_qcolor(color))

    def set_background_qcolor(self, color: QColor) -> None:
        self.set_background_color(_from_qcolor(color))

    def swap_colors(self) -> None:
        self._foreground, self._background = self._background, self._foreground
        self.materials_palette.refresh()

    def reset_colors(self) -> None:
        self._foreground = (0.0, 0.0, 0.0, 1.0)
        self._background = (1.0, 1.0, 1.0, 1.0)
        self.materials_palette.refresh()

    def choose_color_dialog(self, is_background: bool) -> None:
        start = self.background_qcolor() if is_background else self.foreground_qcolor()
        color = QColorDialog.getColor(start, self, "Select Colour",
                                      QColorDialog.ShowAlphaChannel)
        if color.isValid():
            if is_background:
                self.set_background_qcolor(color)
            else:
                self.set_foreground_qcolor(color)

    # ============================================================ refresh

    def refresh_canvas(self) -> None:
        canvas = self.canvas
        if canvas is not None:
            canvas.invalidate()
        self._refresh_tab_title()
        self.histogram_palette.refresh()
        self.overview_palette.refresh()

    def refresh_all(self) -> None:
        self.layers_palette.refresh()
        self.histogram_palette.refresh()
        self.materials_palette.refresh()
        self.overview_palette.refresh()
        self.history_palette.refresh()
        if self.canvas is not None:
            self.canvas.invalidate()
        self._refresh_tab_title()
        self._update_status_info()
        self._update_actions()

    def _refresh_tab_title(self) -> None:
        for i, entry in enumerate(self.documents):
            if i < self.tab_bar.count():
                self.tab_bar.setTabText(i, entry.title)
        doc = self.document
        if doc is None:
            self.setWindowTitle(APP_NAME)
        else:
            name = doc.path.name if doc.path else "Untitled"
            self.setWindowTitle(f"{name}{'*' if doc.dirty else ''} — {APP_NAME}")

    def _update_actions(self) -> None:
        has_doc = self.document is not None
        history = self.history
        for action in (self.act_save, self.act_save_as, self.act_close, self.act_copy,
                       self.act_zoom_in, self.act_zoom_out, self.act_zoom_fit,
                       self.act_zoom_100, self.act_resize, self.act_canvas,
                       self.act_rot_left, self.act_rot_right, self.act_rot_free,
                       self.act_flip_h, self.act_flip_v, self.act_add_layer,
                       self.act_add_group, self.act_duplicate, self.act_merge_down,
                       self.act_flatten, self.act_select_all, self.act_select_none,
                       self.act_invert, self.act_promote, self.act_add_mask):
            action.setEnabled(has_doc)
        self.act_undo.setEnabled(bool(history and history.can_undo))
        self.act_redo.setEnabled(bool(history and history.can_redo))
        self.act_undo.setText(f"&Undo {history.undo_label()}" if history and history.can_undo
                              else "&Undo")
        self.act_redo.setText(f"&Redo {history.redo_label()}" if history and history.can_redo
                              else "&Redo")
        doc = self.document
        has_selection = bool(doc and doc.selection.active)
        for action in (self.act_crop_sel, self.act_mask_from_sel, self.act_clear):
            action.setEnabled(has_selection)
        for action in (self.act_feather, self.act_expand, self.act_contract):
            action.setEnabled(has_selection)
        self.act_delete_layer.setEnabled(bool(doc and len(doc.layers) > 1))
        self.act_add_vector.setEnabled(has_doc)
        is_vector = bool(doc and isinstance(doc.active_layer, VectorLayer))
        self.act_to_raster.setEnabled(is_vector)
        self.act_effects.setEnabled(
            bool(doc and isinstance(doc.active_layer, RasterLayer)))
        has_object = self.selected_object()[1] is not None
        for action in (self.act_obj_front, self.act_obj_forward, self.act_obj_backward,
                       self.act_obj_back, self.act_obj_duplicate, self.act_obj_delete):
            action.setEnabled(has_object)
        self.act_delete_mask.setEnabled(
            bool(doc and doc.active_layer is not None and doc.active_layer.mask))

    # ---------------------------------------------------------- status bar

    def show_status(self, text: str) -> None:
        self.status_message.setText(text)

    def _cursor_moved(self, x: float, y: float) -> None:
        doc = self.document
        if doc is None:
            return
        ix, iy = int(x), int(y)
        if 0 <= ix < doc.width and 0 <= iy < doc.height:
            self.status_position.setText(f"{ix}, {iy} px")
            comp = doc.composite()
            r, g, b, a = (float(v) for v in comp[iy, ix])
            self.status_color.setText(
                f"R {int(r * 255)}  G {int(g * 255)}  B {int(b * 255)}"
                + (f"  A {int(a * 255)}" if a < 0.999 else ""))
        else:
            self.status_position.setText("")
            self.status_color.setText("")

    def _update_status_info(self) -> None:
        doc = self.document
        if doc is None:
            self.status_size.setText("")
            self.status_zoom.setText("")
            return
        megapixels = doc.width * doc.height / 1_000_000.0
        self.status_size.setText(
            f"{doc.width} × {doc.height} px  ·  {megapixels:.1f} MP  "
            f"·  {len(doc.layers)} layer{'s' if len(doc.layers) != 1 else ''}")
        canvas = self.canvas
        if canvas is not None:
            self.status_zoom.setText(f"{canvas.zoom * 100:.0f}%")

    def _zoom_changed(self, zoom: float) -> None:
        self.status_zoom.setText(f"{zoom * 100:.0f}%")
        self.zoom_box.blockSignals(True)
        self.zoom_box.setCurrentText(f"{zoom * 100:.0f}%")
        self.zoom_box.blockSignals(False)
        self.overview_palette.refresh()

    def _zoom_box_changed(self, _index: int) -> None:
        canvas = self.canvas
        if canvas is None:
            return
        text = self.zoom_box.currentText().strip().rstrip("%")
        try:
            value = float(text) / 100.0
        except ValueError:
            return
        canvas.set_zoom(value, canvas._viewport_centre())

    def _with_canvas(self, method: str) -> None:
        canvas = self.canvas
        if canvas is not None:
            getattr(canvas, method)()
            self._update_status_info()

    def toggle_grid(self, checked: bool) -> None:
        for entry in self.documents:
            entry.canvas.show_grid = checked
            entry.canvas.viewport().update()

    # ========================================================== preferences

    def set_theme(self, name: str) -> None:
        app = QApplication.instance()
        active = theme_mod.apply_theme(app, name)
        theme_mod.set_current(active)
        icons.clear_cache()
        self.prefs.theme = name
        self.prefs.save()
        # Icons and self-painted widgets cache the old colours, so rebuild them.
        self._rebuild_icons()
        self.refresh_all()

    def _rebuild_icons(self) -> None:
        pairs = ((self.act_new, "new"), (self.act_open, "open"), (self.act_save, "save"),
                 (self.act_undo, "undo"), (self.act_redo, "redo"),
                 (self.act_copy, "copy"), (self.act_paste, "paste"),
                 (self.act_clear, "delete"), (self.act_zoom_in, "zoom_in"),
                 (self.act_zoom_out, "zoom_out"), (self.act_zoom_fit, "zoom_fit"),
                 (self.act_crop_sel, "crop"), (self.act_rot_left, "rotate_left"),
                 (self.act_rot_right, "rotate_right"), (self.act_flip_h, "flip_h"),
                 (self.act_flip_v, "flip_v"), (self.act_resize, "image"),
                 (self.act_prefs, "settings"), (self.act_batch, "batch"),
                 (self.act_add_vector, "shape"))
        for action, glyph in pairs:
            action.setIcon(icons.icon(glyph, 20))
        for slot, group in enumerate(tool_registry.TOOL_LAYOUT):
            button = self.tool_buttons.get(slot)
            if button is not None:
                self._decorate_tool_button(button, self._group_choice[slot],
                                           len(group) > 1)
        self.select_tool(self._tool_name)

    def show_preferences(self) -> None:
        from .dialogs.simple import PreferencesDialog

        dialog = PreferencesDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        dialog.apply_to(self)
        self.prefs.save()
        self.color_settings.working_space = self.prefs.working_space
        self.color_settings.monitor_profile = self.prefs.monitor_profile
        self.color_settings.intent = self.prefs.rendering_intent
        self.color_settings.black_point_compensation = self.prefs.black_point_compensation
        self.display_transform.refresh()
        for entry in self.documents:
            entry.history.limit = self.prefs.undo_steps
            entry.canvas.invalidate()
        self.dock_learning.setVisible(self.prefs.show_learning_centre)

    def show_about(self) -> None:
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<h3>{APP_NAME} {VERSION}</h3>"
            "<p>A free and open source photo editor for Linux.</p>"
            "<p>Images are held as 32-bit floating point RGBA and colour managed "
            "end to end, so repeated adjustments do not band or drift.</p>"
            "<p>Built with Python, Qt 6, NumPy, SciPy and OpenCV.</p>")

    def show_batch(self) -> None:
        from .dialogs.batch import BatchDialog

        BatchDialog(self).exec()

    # =============================================================== state

    def _restore_state(self) -> None:
        from PySide6.QtCore import QSettings

        settings = QSettings(APP_NAME, APP_NAME)
        geometry = settings.value("geometry")
        state = settings.value("windowState")
        if geometry is not None:
            self.restoreGeometry(geometry)
        if state is not None:
            self.restoreState(state)

    def _save_state(self) -> None:
        from PySide6.QtCore import QSettings

        settings = QSettings(APP_NAME, APP_NAME)
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("windowState", self.saveState())

    def closeEvent(self, event):
        while self.documents:
            count = len(self.documents)
            self.close_document(len(self.documents) - 1)
            if len(self.documents) == count:      # the user cancelled
                event.ignore()
                return
        self._save_state()
        self.prefs.show_learning_centre = self.dock_learning.isVisible()
        self.prefs.save()
        event.accept()


def _to_qcolor(color) -> QColor:
    return QColor.fromRgbF(*(float(min(max(c, 0.0), 1.0)) for c in color[:4]))


def _from_qcolor(color: QColor) -> tuple:
    return (color.redF(), color.greenF(), color.blueF(), color.alphaF())
