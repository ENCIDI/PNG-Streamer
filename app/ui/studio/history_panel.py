"""History panel: every action of this session as a list you can click back to
(like Photoshop's History), and below it the saved versions of the scene."""
import json
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QMenu, QPushButton, QUndoView, QVBoxLayout, QWidget

from app.studio import project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio.document import StudioDocument
from app.ui.widgets import dialogs
from app.ui.widgets.common import eyebrow, muted

_ROLE = Qt.UserRole + 1


def version_label(path) -> str:
    stamp = path.stem  # YYYYMMDD-HHMMSS…
    return f"{stamp[6:8]}.{stamp[4:6]}.{stamp[0:4]}  {stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}"


class HistoryPanel(QWidget):
    restored = Signal()

    def __init__(self, document: StudioDocument):
        super().__init__()
        self.document = document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        self.view = QUndoView(document.undo_stack)
        self.view.setObjectName("historyView")
        self.view.setEmptyLabel(i18n.t("history.opened"))
        self.view.setStatusTip(i18n.t("history.tip"))
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._steps_menu)
        layout.addWidget(self.view, 3)
        layout.addWidget(eyebrow(i18n.t("history.versions")))
        self.versions = QListWidget()
        self.versions.setStatusTip(i18n.t("history.versions_tip"))
        self.versions.itemDoubleClicked.connect(lambda item: self._restore(item))
        self.versions.setContextMenuPolicy(Qt.CustomContextMenu)
        self.versions.customContextMenuRequested.connect(self._versions_menu)
        layout.addWidget(self.versions, 2)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.empty = muted(i18n.t("studio.history_empty"), "faint", wrap=True)
        row.addWidget(self.empty, 1)
        self.restore_button = QPushButton(" " + i18n.t("studio.restore"))
        self.restore_button.setIcon(icons.icon("history", theme.TEXT))
        self.restore_button.clicked.connect(lambda: self._restore(self.versions.currentItem()))
        row.addWidget(self.restore_button)
        layout.addLayout(row)
        document.saved.connect(self.refresh_versions)
        self.refresh_versions()

    def refresh_versions(self) -> None:
        self.versions.clear()
        for path in pj.history(self.document.avatar_id)[:50]:
            item = QListWidgetItem(icons.icon("history", theme.MUTED), version_label(path))
            item.setData(_ROLE, str(path))
            self.versions.addItem(item)
        has = self.versions.count() > 0
        self.empty.setVisible(not has)
        self.restore_button.setEnabled(has)

    def _steps_menu(self, point) -> None:
        stack = self.document.undo_stack
        index = self.view.indexAt(point)
        menu = QMenu(self)
        if index.isValid():
            row = index.row()  # 0 is "opened", row n is the state after n steps
            menus.title(menu, index.data() or "")
            menus.item(menu, i18n.t("history.go_here"), lambda: stack.setIndex(row), "history", enabled=row != stack.index())
            menu.addSeparator()
        menus.item(menu, i18n.t("studio.undo"), stack.undo, "undo", "Ctrl+Z", enabled=stack.canUndo())
        menus.item(menu, i18n.t("studio.redo"), stack.redo, "redo", "Ctrl+Shift+Z", enabled=stack.canRedo())
        menus.popup(menu, self.view.viewport().mapToGlobal(point))

    def _versions_menu(self, point) -> None:
        item = self.versions.itemAt(point)
        if item is None:
            return
        self.versions.setCurrentItem(item)
        menu = QMenu(self)
        menus.title(menu, item.text())
        menus.item(menu, i18n.t("studio.restore"), lambda: self._restore(item), "history")
        menus.popup(menu, self.versions.viewport().mapToGlobal(point))

    def _restore(self, item: Optional[QListWidgetItem]) -> None:
        from pathlib import Path

        if item is None:
            return
        if not dialogs.confirm(self.window(), i18n.t("studio.restore_title"), i18n.t("studio.restore_text"), i18n.t("studio.restore")):
            return
        try:
            snapshot = pj.normalize(json.loads(Path(item.data(_ROLE)).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return
        self.document.restore(snapshot)
        self.restored.emit()
