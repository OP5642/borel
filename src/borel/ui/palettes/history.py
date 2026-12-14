"""History palette: every step, with click-to-revert."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QHBoxLayout, QListWidget, QListWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from .. import icons


class HistoryPalette(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self._updating = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)

        self.list = QListWidget()
        self.list.setAlternatingRowColors(True)
        self.list.itemClicked.connect(self._item_clicked)
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        row.setSpacing(2)
        for glyph, tip, slot in (("undo", "Undo", lambda: self.app.undo()),
                                 ("redo", "Redo", lambda: self.app.redo())):
            b = QToolButton()
            b.setIcon(icons.icon(glyph, 16))
            b.setIconSize(QSize(16, 16))
            b.setAutoRaise(True)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

    def refresh(self) -> None:
        history = self.app.history
        self._updating = True
        self.list.clear()
        if history is None:
            self._updating = False
            return
        # Newest first, with the redo branch shown dimmed below the cursor.
        for label in history.entries():
            self.list.addItem(QListWidgetItem(label))
        base = QListWidgetItem("Open")
        base.setForeground(Qt.gray)
        self.list.addItem(base)
        self._updating = False

    def _item_clicked(self, item) -> None:
        if self._updating:
            return
        steps = self.list.row(item)
        for _ in range(steps):
            self.app.undo(refresh=False)
        self.app.after_history_change()
