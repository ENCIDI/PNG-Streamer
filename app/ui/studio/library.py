"""The scene library (Media page): every scene as a card with a preview, and
creating, duplicating, renaming and deleting scenes."""
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QMenu, QPushButton, QVBoxLayout, QWidget,
)

from app.modules import logging_manager as logm, logic_manager as lm, storage_manager as sm
from app.studio import convert, ora, project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio.render import scene_pixmap
from app.ui.widgets import dialogs
from app.ui.widgets.common import muted

_LOGGER = logm.get_logger(__name__)
_ROLE = Qt.UserRole
THUMB = QSize(150, 150)


def profiles_using(scene_id: str) -> List[Dict[str, Any]]:
    return [p for p in sm.list_profiles() if p.get("avatar") == scene_id and p.get("mode") == "advanced"]


def _thumbnail(scene_id: str) -> QIcon:
    canvas = QPixmap(THUMB)
    canvas.fill(theme.color("#15171C"))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    pm = scene_pixmap(scene_id, 300)
    if pm is not None and not pm.isNull():
        scaled = pm.scaled(THUMB - QSize(16, 16), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        painter.drawPixmap((THUMB.width() - scaled.width()) // 2, (THUMB.height() - scaled.height()) // 2, scaled)
    painter.end()
    icon = QIcon()
    for mode in (QIcon.Normal, QIcon.Selected, QIcon.Active):
        icon.addPixmap(canvas, mode)  # no selection tint over the preview
    return icon


class SceneLibrary(QWidget):
    open_requested = Signal(str)     # load the scene
    edit_requested = Signal(str)     # load it and go to the Rig page
    library_changed = Signal()

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.new_button = QPushButton(" " + i18n.t("library.new"))
        self.new_button.setObjectName("primary")
        self.new_button.setIcon(icons.icon("plus", theme.ACCENT_INK))
        self.new_button.clicked.connect(self._new_menu)
        bar.addWidget(self.new_button)
        bar.addStretch()
        for icon, tip, handler in (("upload", "library.import", self._import),
                                   ("download", "library.export", self._export),
                                   ("duplicate", "library.duplicate", self._duplicate),
                                   ("edit", "library.rename", self._rename),
                                   ("trash", "library.delete", self._delete)):
            button = QPushButton()
            button.setObjectName("flat")
            button.setIcon(icons.icon(icon, theme.MUTED))
            button.setToolTip(i18n.t(tip))
            button.clicked.connect(handler)
            bar.addWidget(button)
        layout.addLayout(bar)
        self.list = QListWidget()
        self.list.setObjectName("library")
        self.list.setViewMode(QListView.IconMode)
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(THUMB.width() + 24, THUMB.height() + 46))
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setWordWrap(True)
        self.list.setSpacing(4)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.list.currentItemChanged.connect(lambda item, _: item is not None and self.open_requested.emit(item.data(_ROLE)))
        self.list.itemDoubleClicked.connect(lambda item: self.edit_requested.emit(item.data(_ROLE)))
        layout.addWidget(self.list, 1)
        self.empty = muted(i18n.t("library.empty"), "faint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty)

    # --- contents ------------------------------------------------------------------
    def refresh(self, current: Optional[str] = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for scene in pj.list_scenes():
            used = len(profiles_using(scene["id"]))
            item = QListWidgetItem(_thumbnail(scene["id"]), scene["name"])
            item.setData(_ROLE, scene["id"])
            item.setToolTip(i18n.t("library.used_by", count=used) if used else i18n.t("library.unused"))
            self.list.addItem(item)
            if scene["id"] == current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.empty.setVisible(self.list.count() == 0)

    def update_scene(self, scene_id: str) -> None:
        """Refresh one card (after edits) without rebuilding the list."""
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.data(_ROLE) == scene_id:
                doc = pj.load(scene_id)
                item.setText((doc or {}).get("name") or scene_id)
                item.setIcon(_thumbnail(scene_id))

    def current(self) -> Optional[str]:
        item = self.list.currentItem()
        return item.data(_ROLE) if item else None

    # --- actions ---------------------------------------------------------------------
    def _created(self, scene_id: str) -> None:
        self.refresh(scene_id)
        self.library_changed.emit()
        self.edit_requested.emit(scene_id)

    def _new_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction(i18n.t("library.new_empty"), self._new_empty)
        menu.addAction(i18n.t("library.new_ora"), self.new_ora)
        frames = menu.addMenu(i18n.t("library.new_from_profile"))
        simple = [p for p in sm.list_profiles() if p.get("images")]
        for profile in simple:
            sub = frames.addMenu(profile.get("name") or str(profile["id"]))
            sub.addAction(i18n.t("create.classic"), lambda p=profile: self._new_from_profile(p, "classic"))
            sub.addAction(i18n.t("create.bouncy"), lambda p=profile: self._new_from_profile(p, "bouncy"))
        frames.setEnabled(bool(simple))
        menus.popup(menu, self.new_button.mapToGlobal(self.new_button.rect().bottomLeft()))

    def _new_empty(self) -> None:
        name = dialogs.prompt_text(self.window(), i18n.t("library.name"), i18n.t("library.default_name"))
        if name:
            self._created(pj.create(pj.normalize({"name": name})))

    def new_ora(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.window(), i18n.t("create.ora"), "", i18n.t("create.ora_filter"))
        if not path:
            return
        try:
            self._created(ora.import_ora(Path(path), Path(path).stem))
        except ora.OraError as error:
            _LOGGER.warning("ORA import failed: %s", error)
            dialogs.confirm(self.window(), i18n.t("create.ora"), i18n.t("create.ora_failed", error=error), "OK")

    def _new_from_profile(self, profile: Dict[str, Any], template: str) -> None:
        self._created(convert.create_from_simple(lm.find_image_profile(profile["id"]) or profile, template,
                                                 profile.get("name")))

    def _export(self) -> None:
        from app.modules import avatar_pack
        from app.studio import packs

        scene = self.current()
        doc = pj.load(scene) if scene else None
        if doc is None:
            return
        target, _ = QFileDialog.getSaveFileName(self.window(), i18n.t("library.export"),
                                                str(Path.home() / f"{doc.get('name') or 'scene'}{packs.SCENE_EXTENSION}"),
                                                i18n.t("scenes.filter"))
        if not target:
            return
        try:
            packs.export_scene(scene, Path(target))
        except (avatar_pack.PackError, OSError) as error:
            dialogs.confirm(self.window(), i18n.t("library.export"), i18n.t("packs.export_failed", error=error), "OK")

    def _import(self) -> None:
        from app.modules import avatar_pack
        from app.studio import packs

        path, _ = QFileDialog.getOpenFileName(self.window(), i18n.t("library.import"), "", i18n.t("scenes.open_filter"))
        if not path:
            return
        try:
            scene = packs.import_scene(Path(path))
        except avatar_pack.PackError as error:
            dialogs.confirm(self.window(), i18n.t("library.import"), i18n.t("packs.import_failed", error=error), "OK")
            return
        self.refresh(scene)
        self.library_changed.emit()
        self.open_requested.emit(scene)

    def _duplicate(self) -> None:
        scene = self.current()
        if not scene:
            return
        copy_id = pj.duplicate(scene)
        doc = pj.load(copy_id)
        if doc is not None:
            doc["name"] = i18n.t("library.copy_name", name=doc.get("name") or scene)
            pj.save(copy_id, doc)
        self.refresh(copy_id)
        self.library_changed.emit()
        self.open_requested.emit(copy_id)

    def _rename(self) -> None:
        scene = self.current()
        doc = pj.load(scene) if scene else None
        if doc is None:
            return
        name = dialogs.prompt_text(self.window(), i18n.t("library.rename"), doc.get("name") or "")
        if name:
            doc["name"] = name
            pj.save(scene, doc)
            self.update_scene(scene)
            self.library_changed.emit()

    def _delete(self) -> None:
        scene = self.current()
        if not scene:
            return
        users = profiles_using(scene)
        if users:
            names = ", ".join(p.get("name") or str(p["id"]) for p in users)
            dialogs.confirm(self.window(), i18n.t("library.in_use_title"), i18n.t("library.in_use_text", names=names), "OK")
            return
        if not dialogs.confirm(self.window(), i18n.t("library.delete_title"), i18n.t("library.delete_text"),
                               i18n.t("library.delete"), danger=True):
            return
        pj.delete(scene)
        self.refresh()
        self.library_changed.emit()

    def _context_menu(self, position) -> None:
        item = self.list.itemAt(position)
        menu = QMenu(self)
        if item is not None:
            self.list.setCurrentItem(item)
            menus.title(menu, item.text().splitlines()[0] if item.text() else "")
            menus.item(menu, i18n.t("library.edit"), lambda: self.edit_requested.emit(item.data(_ROLE)), "edit")
            menus.item(menu, i18n.t("library.duplicate"), self._duplicate, "duplicate")
            menus.item(menu, i18n.t("library.rename") + "…", self._rename)
            menus.item(menu, i18n.t("library.export"), self._export, "upload")
            menu.addSeparator()
            menus.item(menu, i18n.t("library.delete"), self._delete, "trash", danger=True)
            menu.addSeparator()
        menus.item(menu, i18n.t("library.new_empty"), self._new_empty, "plus")
        menus.item(menu, i18n.t("library.new_ora"), self.new_ora, "folder")
        menus.popup(menu, self.list.viewport().mapToGlobal(position))


class SceneInfo(QWidget):
    """Right side of the Media page: a preview of the open scene and what it is made of,
    as a tidy label / value form (like the info panels of other editors)."""

    def __init__(self):
        super().__init__()
        from PySide6.QtWidgets import QGridLayout

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(10)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setObjectName("scenePreview")
        self.preview.setFixedHeight(180)
        layout.addWidget(self.preview)
        self.title = QLabel()
        self.title.setObjectName("sceneInfoTitle")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)
        self.empty = muted("", "faint", wrap=True)
        layout.addWidget(self.empty)
        layout.addStretch()

    def show_scene(self, scene_id: Optional[str], doc: Optional[Dict[str, Any]]) -> None:
        from app.ui.widgets.common import clear_layout

        clear_layout(self.grid)
        has = bool(scene_id) and doc is not None
        for widget in (self.preview, self.title):
            widget.setVisible(has)
        self.empty.setVisible(not has)
        if not has:
            self.empty.setText(i18n.t("library.nothing_open"))
            return
        self.title.setText(doc.get("name") or scene_id)
        pixmap = scene_pixmap(scene_id, 360)
        if pixmap is not None and not pixmap.isNull():
            self.preview.setPixmap(pixmap.scaled(self.preview.width() or 260, 176, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        users = profiles_using(scene_id)
        rows = [
            (i18n.t("library.info_canvas"), f"{doc['canvas']['w']} × {doc['canvas']['h']} px"),
            (i18n.t("library.info_layers"), str(len(doc["nodes"]))),
            (i18n.t("library.info_images"), str(len(doc["assets"]))),
            (i18n.t("library.info_clips"), str(len(doc["clips"]))),
            (i18n.t("library.info_states"), str(sum(len(m["states"]) for m in doc["machines"]))),
            (i18n.t("library.info_inputs"), ", ".join(p.get("name") or p["id"] for p in doc["params"]) or "—"),
            (i18n.t("library.info_profiles"), ", ".join(p.get("name") or str(p["id"]) for p in users) or "—"),
        ]
        for row, (label, value) in enumerate(rows):
            name = muted(label, "muted")
            name.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            text = QLabel(value)
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.grid.addWidget(name, row, 0, Qt.AlignTop)
            self.grid.addWidget(text, row, 1)
