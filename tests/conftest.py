"""Shared fixtures.  The GUI tests run against Qt's offscreen platform."""
import os
import tempfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Point the XDG directories at a throwaway folder before anything reads them,
# so a test that saves a preset or a preference cannot write into the config
# of whoever is running the suite.
_SANDBOX = tempfile.mkdtemp(prefix="borel-tests-")
for _var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
    os.environ[_var] = os.path.join(_SANDBOX, _var.lower())


@pytest.fixture(scope="session")
def qt_app():
    """One QApplication for the whole session; Qt allows only one."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from borel.ui import theme as theme_mod

    theme_mod.set_current(theme_mod.apply_theme(app, "Dark"))
    return app
