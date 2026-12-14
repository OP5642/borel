"""Application-level state: settings, presets and start-up."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Borel"
APP_ID = "borel"
VERSION = "0.1.0"


def config_dir() -> Path:
    """XDG config location, so Borel behaves like a native Linux application."""
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    path = Path(base) / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    path = Path(base) / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    path = Path(base) / APP_ID
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Preferences:
    theme: str = "Dark"
    working_space: str = "sRGB"
    monitor_profile: str = ""
    rendering_intent: str = "Relative Colorimetric"
    black_point_compensation: bool = True
    undo_steps: int = 100
    #: Longest edge, in pixels, at which dialogs compute their live preview.
    preview_limit: int = 1600
    recent_files: list[str] = field(default_factory=list)
    last_open_dir: str = ""
    last_save_dir: str = ""
    jpeg_quality: int = 92
    show_learning_centre: bool = True
    wheel_zooms: bool = True

    @classmethod
    def load(cls) -> "Preferences":
        path = config_dir() / "preferences.json"
        if path.is_file():
            try:
                data = json.loads(path.read_text())
                known = {k: v for k, v in data.items() if k in cls.__annotations__}
                return cls(**known)
            except Exception:
                pass
        return cls()

    def save(self) -> None:
        path = config_dir() / "preferences.json"
        try:
            path.write_text(json.dumps(asdict(self), indent=1))
        except OSError:
            pass

    def remember_file(self, filename: str) -> None:
        name = str(filename)
        if name in self.recent_files:
            self.recent_files.remove(name)
        self.recent_files.insert(0, name)
        del self.recent_files[12:]


class PresetStore:
    """Named parameter sets per adjustment, saved as one JSON file."""

    def __init__(self):
        self.path = config_dir() / "presets.json"
        self.data: dict[str, dict] = {}
        self.load()

    def load(self) -> None:
        if self.path.is_file():
            try:
                self.data = json.loads(self.path.read_text())
            except Exception:
                self.data = {}

    def save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.data, indent=1))
        except OSError:
            pass

    def names(self, op: str) -> list[str]:
        return sorted(self.data.get(op, {}).keys())

    def get(self, op: str, name: str) -> dict | None:
        return self.data.get(op, {}).get(name)

    def put(self, op: str, name: str, values: dict) -> None:
        self.data.setdefault(op, {})[name] = _jsonable(values)
        self.save()

    def remove(self, op: str, name: str) -> None:
        self.data.get(op, {}).pop(name, None)
        self.save()


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value


def main(argv: list[str] | None = None) -> int:
    """Entry point: start Qt, build the window, open any files given."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    argv = list(sys.argv if argv is None else argv)

    QApplication.setAttribute(Qt.AA_DontUseNativeMenuBar, False)
    qt_app = QApplication(argv)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationDisplayName(APP_NAME)
    qt_app.setApplicationVersion(VERSION)
    qt_app.setDesktopFileName(f"org.{APP_ID}.{APP_NAME}")
    qt_app.setOrganizationName(APP_NAME)

    prefs = Preferences.load()

    from .ui import icons
    from .ui import theme as theme_mod
    from .ui.mainwindow import MainWindow

    active = theme_mod.apply_theme(qt_app, prefs.theme)
    theme_mod.set_current(active)
    icons.clear_cache()
    qt_app.setWindowIcon(icons.icon("borel", 64))

    window = MainWindow(prefs)
    window.show()

    files = [a for a in argv[1:] if not a.startswith("-")]
    for path in files:
        if Path(path).is_file():
            window.open_path(Path(path))
    if not window.documents:
        window.show_start_page()

    return qt_app.exec()
