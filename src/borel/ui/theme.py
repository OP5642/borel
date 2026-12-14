"""Dark workspace theme.

Borel ships three brightness settings, as photo editors generally do: a dark
grey neutral surround is the standard choice for judging images, because a
bright or coloured interface biases your perception of tone and colour.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    name: str
    window: str          # palette and toolbar background
    panel: str           # docked palette interior
    header: str          # palette title bars
    surround: str        # the area around the image
    text: str
    text_dim: str
    border: str
    accent: str
    accent_text: str
    hover: str
    pressed: str
    input_bg: str

    @property
    def is_dark(self) -> bool:
        return QColor(self.window).lightnessF() < 0.5


DARK = Theme(
    name="Dark",
    window="#3a3a3c", panel="#333335", header="#2d2d2f", surround="#262628",
    text="#e4e4e6", text_dim="#9a9a9e", border="#242426",
    accent="#2f7fd1", accent_text="#ffffff",
    hover="#48484b", pressed="#2a2a2c", input_bg="#2a2a2c",
)

DARKER = Theme(
    name="Darker",
    window="#2a2a2c", panel="#242426", header="#1e1e20", surround="#161618",
    text="#dcdcdf", text_dim="#8c8c90", border="#19191b",
    accent="#2f7fd1", accent_text="#ffffff",
    hover="#38383b", pressed="#1c1c1e", input_bg="#1d1d1f",
)

LIGHT = Theme(
    name="Light",
    window="#ebebed", panel="#f3f3f5", header="#dedee1", surround="#b8b8bc",
    text="#1e1e20", text_dim="#636368", border="#c4c4c8",
    accent="#2f7fd1", accent_text="#ffffff",
    hover="#dcdce0", pressed="#cfcfd4", input_bg="#ffffff",
)

THEMES = {t.name: t for t in (DARK, DARKER, LIGHT)}


def stylesheet(t: Theme) -> str:
    """One stylesheet for the whole application."""
    return f"""
    QWidget {{
        background: {t.window};
        color: {t.text};
        font-size: 12px;
    }}
    QMainWindow::separator {{
        background: {t.border};
        width: 4px; height: 4px;
    }}
    QMainWindow::separator:hover {{ background: {t.accent}; }}

    /* --- menus --- */
    QMenuBar {{ background: {t.header}; border-bottom: 1px solid {t.border}; padding: 1px; }}
    QMenuBar::item {{ padding: 4px 9px; background: transparent; }}
    QMenuBar::item:selected {{ background: {t.accent}; color: {t.accent_text}; }}
    QMenu {{ background: {t.panel}; border: 1px solid {t.border}; padding: 3px; }}
    QMenu::item {{ padding: 5px 28px 5px 24px; }}
    QMenu::item:selected {{ background: {t.accent}; color: {t.accent_text}; }}
    QMenu::item:disabled {{ color: {t.text_dim}; }}
    QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 6px; }}
    QMenu::indicator {{ width: 14px; height: 14px; left: 6px; }}

    /* --- toolbars --- */
    QToolBar {{ background: {t.header}; border: none; border-bottom: 1px solid {t.border};
                spacing: 1px; padding: 2px; }}
    QToolBar::separator {{ background: {t.border}; width: 1px; margin: 3px 4px; }}
    QToolButton {{ background: transparent; border: 1px solid transparent;
                   border-radius: 3px; padding: 3px; }}
    QToolButton:hover {{ background: {t.hover}; border-color: {t.border}; }}
    QToolButton:pressed, QToolButton:checked {{ background: {t.accent}; border-color: {t.accent}; }}
    QToolButton::menu-indicator {{ width: 0px; image: none; }}

    /* --- docks and palettes --- */
    QDockWidget {{ titlebar-close-icon: none; titlebar-normal-icon: none;
                   color: {t.text}; font-weight: 600; }}
    QDockWidget::title {{ background: {t.header}; padding: 5px 8px;
                          border-bottom: 1px solid {t.border}; text-align: left; }}
    QDockWidget > QWidget {{ background: {t.panel}; }}

    /* --- inputs --- */
    QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
        background: {t.input_bg}; border: 1px solid {t.border};
        border-radius: 3px; padding: 3px 5px; selection-background-color: {t.accent};
    }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
        border-color: {t.accent};
    }}
    QComboBox::drop-down {{ border: none; width: 16px; }}
    QComboBox QAbstractItemView {{ background: {t.panel}; border: 1px solid {t.border};
                                   selection-background-color: {t.accent}; outline: none; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button,
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        background: {t.hover}; border: none; width: 14px;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {t.accent}; }}

    /* --- buttons --- */
    QPushButton {{
        background: {t.window}; border: 1px solid {t.border};
        border-radius: 3px; padding: 5px 14px; min-width: 60px;
    }}
    QPushButton:hover {{ background: {t.hover}; }}
    QPushButton:pressed {{ background: {t.pressed}; }}
    QPushButton:default {{ border-color: {t.accent}; }}
    QPushButton:disabled {{ color: {t.text_dim}; }}

    /* --- sliders --- */
    QSlider::groove:horizontal {{ height: 4px; background: {t.input_bg};
                                  border: 1px solid {t.border}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
    QSlider::handle:horizontal {{
        background: #d8d8da; border: 1px solid {t.border}; width: 11px;
        margin: -5px 0; border-radius: 3px;
    }}
    QSlider::handle:horizontal:hover {{ background: #ffffff; }}

    /* --- scrollbars --- */
    QScrollBar:vertical {{ background: {t.panel}; width: 12px; margin: 0; }}
    QScrollBar:horizontal {{ background: {t.panel}; height: 12px; margin: 0; }}
    QScrollBar::handle {{ background: {t.hover}; border-radius: 5px; min-height: 24px;
                          min-width: 24px; margin: 2px; }}
    QScrollBar::handle:hover {{ background: {t.text_dim}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    /* --- tabs --- */
    QTabBar::tab {{
        background: {t.header}; color: {t.text_dim}; border: 1px solid {t.border};
        border-bottom: none; padding: 5px 12px; margin-right: 1px;
    }}
    QTabBar::tab:selected {{ background: {t.panel}; color: {t.text}; }}
    QTabBar::tab:hover {{ color: {t.text}; }}
    QTabWidget::pane {{ border: 1px solid {t.border}; background: {t.panel}; }}

    /* --- lists and trees --- */
    QListWidget, QTreeWidget, QTreeView, QListView, QTableWidget {{
        background: {t.input_bg}; border: 1px solid {t.border};
        alternate-background-color: {t.panel}; outline: none;
    }}
    QListWidget::item, QTreeWidget::item {{ padding: 3px; }}
    QListWidget::item:selected, QTreeWidget::item:selected {{
        background: {t.accent}; color: {t.accent_text};
    }}
    QHeaderView::section {{ background: {t.header}; border: none;
                            border-right: 1px solid {t.border}; padding: 4px; }}

    /* --- misc --- */
    QGroupBox {{ border: 1px solid {t.border}; border-radius: 3px;
                 margin-top: 9px; padding-top: 8px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px;
                        color: {t.text_dim}; }}
    QStatusBar {{ background: {t.header}; border-top: 1px solid {t.border}; }}
    QStatusBar::item {{ border: none; }}
    QToolTip {{ background: {t.header}; color: {t.text};
                border: 1px solid {t.border}; padding: 4px; }}
    QCheckBox::indicator, QRadioButton::indicator {{
        width: 13px; height: 13px; border: 1px solid {t.border};
        background: {t.input_bg}; border-radius: 2px;
    }}
    QRadioButton::indicator {{ border-radius: 7px; }}
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
        background: {t.accent}; border-color: {t.accent};
    }}
    QSplitter::handle {{ background: {t.border}; }}
    QProgressBar {{ background: {t.input_bg}; border: 1px solid {t.border};
                    border-radius: 3px; text-align: center; height: 14px; }}
    QProgressBar::chunk {{ background: {t.accent}; border-radius: 2px; }}
    """


def apply_theme(app: QApplication, theme: Theme | str = DARK) -> Theme:
    t = THEMES.get(theme, DARK) if isinstance(theme, str) else theme
    app.setStyle("Fusion")

    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(t.window))
    pal.setColor(QPalette.WindowText, QColor(t.text))
    pal.setColor(QPalette.Base, QColor(t.input_bg))
    pal.setColor(QPalette.AlternateBase, QColor(t.panel))
    pal.setColor(QPalette.Text, QColor(t.text))
    pal.setColor(QPalette.Button, QColor(t.window))
    pal.setColor(QPalette.ButtonText, QColor(t.text))
    pal.setColor(QPalette.Highlight, QColor(t.accent))
    pal.setColor(QPalette.HighlightedText, QColor(t.accent_text))
    pal.setColor(QPalette.ToolTipBase, QColor(t.header))
    pal.setColor(QPalette.ToolTipText, QColor(t.text))
    pal.setColor(QPalette.PlaceholderText, QColor(t.text_dim))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(t.text_dim))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(t.text_dim))
    pal.setColor(QPalette.Link, QColor(t.accent))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet(t))
    return t


#: The theme currently in force, for widgets that paint themselves.
current: Theme = DARK


def set_current(t: Theme) -> None:
    global current
    current = t
