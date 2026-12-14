"""Shared fixtures.  The GUI tests run against Qt's offscreen platform."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def qt_app():
    """One QApplication for the whole session; Qt allows only one."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from borel.ui import theme as theme_mod

    theme_mod.set_current(theme_mod.apply_theme(app, "Dark"))
    return app
