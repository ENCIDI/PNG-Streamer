"""Layers tree and project images."""
from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import QItemSelectionModel, QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.modules import storage_manager as sm
from app.studio import project as pj
from app.ui import i18n, icons, theme
from app.ui.widgets.common import ElidedButton
from app.ui.studio import menus
from app.ui.studio import edit_ops as ops
from app.ui.studio.document import StudioDocument

NODE_ROLE = Qt.UserRole + 1
THUMB = 24  # layer thumbnails in the tree


def tool_button(icon: str, tip: str, on_click) -> QPushButton:
    button = QPushButton()
    button.setObjectName("flat")
    button.setIcon(icons.icon(icon, theme.TEXT))
    button.setToolTip(tip)
    button.setCursor(Qt.PointingHandCursor)
    button.setFixedSize(30, 30)
    button.clicked.connect(on_click)
    return button


class _Tree(QTreeWidget):
    def __init__(self, panel: "HierarchyPanel"):
        super().__init__()
        self.panel = panel
        self.setHeaderHidden(True)
        # name | visibility | lock, the last two as clickable icons
        self.setColumnCount(3)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, self.header().ResizeMode.Stretch)
        for column in (1, 2):
            self.header().setSectionResizeMode(column, self.header().ResizeMode.Fixed)
            self.header().resizeSection(column, 26)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setIndentation(14)
        self.setIconSize(QSize(THUMB, THUMB))
        # Eye and lock first, like Photoshop and Krita; the name column keeps the tree's
        # indentation (logical columns stay 0 = name, 1 = eye, 2 = lock).
        self.header().moveSection(1, 0)
        self.header().moveSection(2, 1)
        self.setTreePosition(0)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(ASSET_MIME) or event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(ASSET_MIME) or event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        if mime.hasFormat(ASSET_MIME) or mime.hasUrls():
            self.panel.drop_images(mime, self.itemAt(event.position().toPoint()))
            event.acceptProposedAction()
            return
        dragged = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        if dragged is None:
            return
        node_id = dragged.data(0, NODE_ROLE)
        position = self.dropIndicatorPosition()
        event.setDropAction(Qt.IgnoreAction)
        event.accept()
        self.panel.drop(node_id, target.data(0, NODE_ROLE) if target else None, position)


def frames_only(doc) -> bool:
    """A scene made from a simple profile's frames: one image layer that swaps
    its picture. There is nothing to rig in it — parts need their own layers."""
    images = [n for n in doc["nodes"] if n.get("sprite")]
    return len(images) == 1 and len(doc["assets"]) > 1


class _FramesNotice(QFrame):
    """Says why the Rig page has so little to do and how to get real layers."""

    def __init__(self, panel: "HierarchyPanel"):
        super().__init__()
        self.setObjectName("notice")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 8, 10)
        layout.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel(i18n.t("frames.title"))
        title.setObjectName("noticeTitle")
        head.addWidget(title, 1)
        close = QPushButton()
        close.setObjectName("flat")
        close.setIcon(icons.icon("close", theme.MUTED))
        close.setFixedSize(QSize(22, 22))
        close.setToolTip(i18n.t("frames.hide"))
        close.clicked.connect(panel.hide_frames_notice)
        head.addWidget(close, 0, Qt.AlignTop)
        layout.addLayout(head)
        text = QLabel(i18n.t("frames.text"))
        text.setObjectName("muted")
        text.setWordWrap(True)
        layout.addWidget(text)
        ora = ElidedButton()
        ora.setIcon(icons.icon("upload", theme.TEXT))
        ora.set_full_text(i18n.t("frames.ora"))
        ora.clicked.connect(panel.ora_requested)
        layout.addWidget(ora)
        images = ElidedButton()
        images.setIcon(icons.icon("image", theme.TEXT))
        images.set_full_text(i18n.t("studio.import_as_layers"))
        images.clicked.connect(panel._import_layers)
        layout.addWidget(images)


class HierarchyPanel(QWidget):
    ora_requested = Signal()  # a new scene from an .ora file (the window's library does it)

    def __init__(self, document: StudioDocument):
        super().__init__()
        self.document = document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        self.structure_editable = True  # Rig: add, remove, reorder; Animation: only pick layers
        self.tool_bar = QWidget()
        bar = QHBoxLayout(self.tool_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(2)
        self.add_button = tool_button("plus", i18n.t("studio.add_layer"), self._add_menu)
        bar.addWidget(self.add_button)
        bar.addWidget(tool_button("duplicate", i18n.t("studio.duplicate"), self._duplicate))
        bar.addWidget(tool_button("chevron_up", i18n.t("studio.move_up"), lambda: self._reorder(1)))
        bar.addWidget(tool_button("chevron_down", i18n.t("studio.move_down"), lambda: self._reorder(-1)))
        bar.addStretch()
        bar.addWidget(tool_button("trash", i18n.t("studio.delete"), self._delete))
        layout.addWidget(self.tool_bar)
        # As in Photoshop: blending and opacity of the selected layer above the list.
        self.props_bar = QWidget()
        props = QHBoxLayout(self.props_bar)
        props.setContentsMargins(0, 0, 0, 0)
        props.setSpacing(4)
        from app.ui.widgets.common import Combo

        self.blend = Combo()
        self.blend.setToolTip(i18n.t("studio.blend"))
        self.blend.setMinimumContentsLength(6)
        self.blend.set_items([(i18n.t(f"studio.blend_{m}"), m) for m in pj.BLEND_MODES], "normal")
        self.blend.currentIndexChanged.connect(lambda _: self._set_selected("blend", self.blend.currentData()))
        props.addWidget(self.blend, 1)
        from PySide6.QtWidgets import QSpinBox

        self.opacity = QSpinBox()
        self.opacity.setRange(0, 100)
        self.opacity.setSuffix(" %")
        self.opacity.setButtonSymbols(QSpinBox.NoButtons)
        self.opacity.setKeyboardTracking(False)
        self.opacity.setToolTip(i18n.t("studio.opacity"))
        self.opacity.setFixedWidth(68)
        self.opacity.valueChanged.connect(lambda v: self._set_selected("opacity", round(v / 100, 3)))
        props.addWidget(self.opacity)
        layout.addWidget(self.props_bar)
        self.frames_notice = _FramesNotice(self)
        layout.addWidget(self.frames_notice)
        self.tree = _Tree(self)
        self.tree.itemSelectionChanged.connect(self._on_select)
        self.tree.itemChanged.connect(self._on_rename)
        self.tree.itemDoubleClicked.connect(lambda item, column: column == 0 and self.tree.editItem(item, 0))
        self.tree.itemClicked.connect(self._clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.tree, 1)
        self._items: Dict[str, QTreeWidgetItem] = {}
        self._thumbs: Dict = {}
        self._building = False
        document.changed.connect(lambda paths: self.rebuild() if any(p and p[0] == "nodes" for p in paths) else None)
        document.selection_changed.connect(self._sync_selection)
        self.rebuild()

    def _set_selected(self, field: str, value) -> None:
        if self._building:
            return
        ids = self.document.selected_nodes()
        changed = [n for n in ids if self.document.get(("nodes", n, field)) != value]
        if not changed:
            return
        with self.document.edit("edit layer"):
            for node_id in changed:
                self.document.set(("nodes", node_id, field), value)

    def _sync_props(self) -> None:
        node_id = self.document.selected("node")
        node = self.document.get(("nodes", node_id)) if node_id else None
        self.props_bar.setEnabled(node is not None)
        building, self._building = self._building, True
        self.blend.setCurrentIndex(max(0, self.blend.findData((node or {}).get("blend", "normal"))))
        self.opacity.setValue(int(round(float((node or {}).get("opacity", 1.0)) * 100)))
        self._building = building

    def set_structure_editable(self, editable: bool) -> None:
        """Animation picks layers but never adds, removes or reorders them."""
        self.structure_editable = editable
        self.tool_bar.setVisible(editable)
        self.props_bar.setVisible(editable)
        self.tree.setDragDropMode(QAbstractItemView.InternalMove if editable else QAbstractItemView.NoDragDrop)
        self.tree.setAcceptDrops(editable)
        self.frames_notice.setVisible(editable and frames_only(self.document.doc) and not self._frames_notice_hidden())

    def _frames_notice_hidden(self) -> bool:
        return self.document.avatar_id in (sm.load_settings()["settings"].get("studio-frames-tip-hidden") or [])

    def hide_frames_notice(self) -> None:
        hidden = list(sm.load_settings()["settings"].get("studio-frames-tip-hidden") or [])
        sm.update_settings({"studio-frames-tip-hidden": hidden + [self.document.avatar_id]})
        self.frames_notice.hide()

    def _thumbnail(self, node) -> QIcon:
        """The layer's own picture, small — a folder for a group."""
        asset = pj.find(self.document.doc["assets"], node["sprite"]) if node.get("sprite") else None
        if asset is None:
            return icons.icon("folder", theme.MUTED)
        key = (asset["id"], asset.get("file"))
        cached = self._thumbs.get(key)
        if cached is None:
            from PySide6.QtGui import QPainter, QPixmap

            source = QPixmap(str(pj.assets_dir(self.document.avatar_id) / asset["file"]))
            if not source.isNull():
                # Crop to what is drawn: layers often sit in a big transparent canvas.
                from PySide6.QtGui import QRegion

                mask = source.toImage().createAlphaMask()
                box = QRegion(QPixmap.fromImage(mask).createMaskFromColor(Qt.color0, Qt.MaskInColor)).boundingRect() \
                    if not mask.isNull() else source.rect()
                if box.isValid() and not box.isEmpty():
                    source = source.copy(box)
            tile = QPixmap(THUMB * 2, THUMB * 2)
            tile.fill(Qt.transparent)
            if not source.isNull():
                scaled = source.scaled(THUMB * 2, THUMB * 2, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                painter = QPainter(tile)
                painter.drawPixmap((tile.width() - scaled.width()) // 2, (tile.height() - scaled.height()) // 2, scaled)
                painter.end()
            tile.setDevicePixelRatio(2.0)
            cached = QIcon(tile)
            cached.addPixmap(tile, QIcon.Selected)  # no selection tint over the picture
            self._thumbs[key] = cached
        return cached

    def rebuild(self) -> None:
        self.frames_notice.setVisible(self.structure_editable and frames_only(self.document.doc)
                                      and not self._frames_notice_hidden())
        self._building = True
        self.tree.clear()
        self._items = {}
        # Top of the list = drawn last (on top), like in drawing apps.
        children: Dict[Optional[str], list] = {}
        for node in self.document.doc["nodes"]:
            children.setdefault(node["parent"], []).append(node)

        def build(parent_item, parent_id):
            for node in reversed(children.get(parent_id, [])):
                item = QTreeWidgetItem([node["name"] or node["id"], "", ""])
                item.setIcon(1, icons.icon("eye" if node["visible"] else "eye_off", theme.MUTED if node["visible"] else theme.FAINT))
                item.setIcon(2, icons.icon("lock" if node.get("locked") else "unlock",
                                           theme.WARNING if node.get("locked") else theme.color(theme.FAINT, 0.5).name(QColor.HexArgb)))
                item.setToolTip(1, i18n.t("studio.hide" if node["visible"] else "studio.show"))
                item.setToolTip(2, i18n.t("studio.unlock" if node.get("locked") else "studio.lock"))
                item.setData(0, NODE_ROLE, node["id"])
                item.setData(0, Qt.UserRole + 2, node["name"] or node["id"])
                item.setFlags(item.flags() | Qt.ItemIsEditable | Qt.ItemIsDragEnabled | Qt.ItemIsDropEnabled)
                item.setIcon(0, self._thumbnail(node))
                if not node["visible"]:
                    item.setForeground(0, theme.color(theme.FAINT))
                if parent_item is None:
                    self.tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                self._items[node["id"]] = item
                build(item, node["id"])
                item.setExpanded(True)

        build(None, None)
        if not self.document.doc["nodes"]:
            hint = QTreeWidgetItem([i18n.t("studio.layers_empty")])
            hint.setFlags(Qt.NoItemFlags)
            hint.setForeground(0, theme.color(theme.FAINT))
            self.tree.addTopLevelItem(hint)
            hint.setFirstColumnSpanned(True)
        self._building = False
        self._sync_selection()

    def _sync_selection(self) -> None:
        self._sync_props()
        node_id = self.document.selected("node")
        self._building = True
        self.tree.clearSelection()
        for nid in self.document.selected_nodes():
            if nid in self._items:
                self._items[nid].setSelected(True)
        if node_id in self._items:
            self.tree.setCurrentItem(self._items[node_id], 0, QItemSelectionModel.SelectionFlag.NoUpdate)
        self._building = False

    def _current(self) -> Optional[str]:
        item = self.tree.currentItem()
        return item.data(0, NODE_ROLE) if item else None

    def _on_select(self) -> None:
        if not self._building:
            items = self.tree.selectedItems()
            current = self.tree.currentItem()
            primary = current.data(0, NODE_ROLE) if current is not None and current.isSelected() else None
            self.document.select_nodes([i.data(0, NODE_ROLE) for i in items], primary)

    def _toggle(self, node_id: str, field: str) -> None:
        self.document.set(("nodes", node_id, field), not self.document.get(("nodes", node_id, field)), text=field)

    def _on_rename(self, item: QTreeWidgetItem, column: int) -> None:
        if self._building or column != 0:
            return
        node_id = item.data(0, NODE_ROLE)
        name = item.text(0).strip()
        if name and name != self.document.get(("nodes", node_id, "name")):
            self.document.set(("nodes", node_id, "name"), name, text="rename")

    def drop(self, node_id: str, target_id: Optional[str], position) -> None:
        doc = self.document.doc
        if target_id is None or target_id == node_id:
            ops.reparent(self.document, node_id, None)
            return
        target = pj.find(doc["nodes"], target_id)
        if position == QAbstractItemView.OnItem:
            ops.reparent(self.document, node_id, target_id)
            return
        # The tree shows siblings in reverse (top = drawn last).
        parent = target["parent"]
        target_index = next(i for i, n in enumerate(doc["nodes"]) if n["id"] == target_id)
        current_index = next(i for i, n in enumerate(doc["nodes"]) if n["id"] == node_id)
        index = target_index + 1 if position == QAbstractItemView.AboveItem else target_index
        if current_index < index:
            index -= 1
        ops.reparent(self.document, node_id, parent, index)

    def drop_images(self, mime, target_item) -> None:
        target = target_item.data(0, NODE_ROLE) if target_item is not None else None
        node = self.document.get(("nodes", target)) if target else None
        parent = target if node is not None and not node["sprite"] else (node["parent"] if node else None)
        asset_ids = []
        with self.document.edit("add layers"):
            if mime.hasFormat(ASSET_MIME):
                asset_ids.append(bytes(mime.data(ASSET_MIME)).decode("utf-8"))
            files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []
            if files:
                temp = {"assets": list(self.document.doc["assets"]), "nodes": [], "params": [], "clips": [],
                        "machines": [], "sequences": [], "modifiers": []}
                for file in files:
                    try:
                        asset_ids.append(pj.add_asset(self.document.avatar_id, temp, Path(file))["id"])
                    except (OSError, ValueError):
                        continue
                self.document.set(("assets",), temp["assets"], text="import images")
            created = [ops.add_node(self.document, a, parent=parent) for a in asset_ids]
        if created:
            self.document.select_nodes(created)

    def _clicked(self, item: QTreeWidgetItem, column: int) -> None:
        if column in (1, 2):
            self._toggle(item.data(0, NODE_ROLE), "visible" if column == 1 else "locked")

    def _add_menu(self) -> None:
        menu = QMenu(self)
        images = menu.addMenu(i18n.t("studio.layer_from_image"))
        assets = self.document.doc["assets"]
        for asset in assets:
            images.addAction(icons.icon("image", theme.MUTED), asset["file"],
                             lambda a=asset["id"]: ops.add_node(self.document, a, parent=self._group_parent()))
        images.setEnabled(bool(assets))
        menu.addAction(icons.icon("upload", theme.MUTED), i18n.t("studio.import_as_layers"), self._import_layers)
        menu.addSeparator()
        menu.addAction(icons.icon("folder", theme.MUTED), i18n.t("studio.add_group"), self._add_group)
        menus.popup(menu, self.add_button.mapToGlobal(self.add_button.rect().bottomLeft()))

    def _group_parent(self) -> Optional[str]:
        """New layers go into the selected group (not into a picture layer)."""
        node_id = self.document.selected("node")
        node = self.document.get(("nodes", node_id)) if node_id else None
        return node_id if node and not node["sprite"] else None

    def _import_layers(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self.window(), i18n.t("studio.import_images"), "", i18n.t("images.import_filter"))
        if not files:
            return
        assets = list(self.document.doc["assets"])
        temp = {"assets": assets, "nodes": [], "params": [], "clips": [], "machines": [], "sequences": [], "modifiers": []}
        added = []
        for file in files:
            try:
                added.append(pj.add_asset(self.document.avatar_id, temp, Path(file)))
            except (OSError, ValueError):
                continue
        if not added:
            return
        with self.document.edit("import layers"):
            self.document.set(("assets",), temp["assets"], text="import images")
            for asset in added:
                ops.add_node(self.document, asset["id"], parent=self._group_parent())

    def _add_group(self) -> None:
        ops.add_node(self.document, None, parent=self.document.selected("node"), name=i18n.t("studio.group"))

    def _duplicate(self) -> None:
        if self._current():
            ops.duplicate_node(self.document, self._current())

    def _delete(self) -> None:
        ids = self.document.selected_nodes()
        if ids:
            ops.delete_nodes(self.document, ids)  # Ctrl+Z brings them back

    def _reorder(self, delta: int) -> None:
        if self._current():
            ops.move_node_order(self.document, self._current(), delta)

    def _menu(self, point) -> None:
        """Right click on a layer: the same layer menu as on the viewer (Layer menu
        actions, with their shortcuts), plus renaming and leaving a group; on the
        empty space: adding layers."""
        item = self.tree.itemAt(point)
        window = self.window()
        fill = getattr(window, "_fill_layer_menu", None)
        x = getattr(window, "actions_", {})
        menu = QMenu(self)
        if item is None:
            if self.structure_editable:
                if getattr(window, "add_layer_menu", None) is not None:
                    menu.addMenu(window.add_layer_menu)
                for name in ("import_layers", "add_group", "paste"):
                    if name in x:
                        menu.addAction(x[name])
                menu.addSeparator()
            menus.item(menu, i18n.t("menu.select_all"), lambda: self.document.select_nodes(
                [n["id"] for n in self.document.doc["nodes"] if not n.get("locked")]), shortcut="Ctrl+A",
                enabled=bool(self.document.doc["nodes"]))
            menus.item(menu, i18n.t("menu.deselect"), lambda: self.document.select("node", None),
                       enabled=bool(self.document.selected_nodes()))
            menus.popup(menu, self.tree.viewport().mapToGlobal(point))
            return
        node_id = item.data(0, NODE_ROLE)
        if node_id not in self.document.selected_nodes():
            self.document.select("node", node_id)
        node = self.document.get(("nodes", node_id), {})
        menus.title(menu, node.get("name") or node_id)
        if self.structure_editable:
            menus.item(menu, i18n.t("studio.rename"), lambda: self.tree.editItem(self._item_of(node_id) or item, 0),
                       "edit", "F2")
            if node.get("parent"):
                menus.item(menu, i18n.t("studio.unparent"), lambda: ops.reparent(self.document, node_id, None), "folder")
            menu.addSeparator()
        if fill is not None:
            fill(menu, node_id)
        else:
            visible, locked = node.get("visible"), node.get("locked")
            menus.item(menu, i18n.t("studio.hide" if visible else "studio.show"), lambda: self._toggle(node_id, "visible"))
            menus.item(menu, i18n.t("studio.unlock" if locked else "studio.lock"), lambda: self._toggle(node_id, "locked"))
        menus.popup(menu, self.tree.viewport().mapToGlobal(point))

    def _item_of(self, node_id: str) -> Optional[QTreeWidgetItem]:
        found = self.tree.findItems("*", Qt.MatchWildcard | Qt.MatchRecursive, 0)
        return next((i for i in found if i.data(0, NODE_ROLE) == node_id), None)


ASSET_MIME = "application/x-pngstreamer-asset"


class _AssetList(QListWidget):
    """Images can be dragged from here onto the canvas or the layers."""

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)

    def startDrag(self, actions) -> None:  # noqa: N802 - Qt API
        item = self.currentItem()
        if item is None:
            return
        mime = QMimeData()
        mime.setData(ASSET_MIME, str(item.data(Qt.UserRole)).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(56, 56))
        drag.exec(Qt.CopyAction)


class AssetsPanel(QWidget):
    def __init__(self, document: StudioDocument):
        super().__init__()
        self.document = document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        bar.addWidget(tool_button("upload", i18n.t("studio.import_images"), self._import))
        bar.addWidget(tool_button("plus", i18n.t("studio.add_layer_from_image"), self._add_layer))
        bar.addStretch()
        bar.addWidget(tool_button("trash", i18n.t("studio.delete_unused"), self._delete_unused))
        layout.addLayout(bar)
        self.list = _AssetList()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(64, 64))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setSpacing(6)
        self.list.setMovement(QListWidget.Static)
        self.list.itemDoubleClicked.connect(lambda item: self._add_layer())
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.list, 1)
        document.changed.connect(lambda paths: self.rebuild() if any(p and p[0] in ("assets", "nodes", "clips") for p in paths) else None)
        self.rebuild()

    def rebuild(self) -> None:
        self.list.clear()
        unused = set(pj.unused_assets(self.document.doc))
        # Used images first; unused ones are dimmed and say so (they can be cleaned up).
        for asset in sorted(self.document.doc["assets"], key=lambda a: a["id"] in unused):
            path = pj.assets_dir(self.document.avatar_id) / asset["file"]
            item = QListWidgetItem(QIcon(str(path)), asset["file"])
            item.setData(Qt.UserRole, asset["id"])
            if asset["id"] in unused:
                item.setForeground(theme.color(theme.FAINT))
                item.setText(f"{asset['file']}\n{i18n.t('studio.asset_unused')}")
            item.setToolTip(f"{asset['file']}  {asset['w']}×{asset['h']}")
            self.list.addItem(item)

    def _selected_asset(self) -> Optional[str]:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _import(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self.window(), i18n.t("studio.import_images"), "", i18n.t("images.import_filter"))
        if not files:
            return
        assets = list(self.document.doc["assets"])
        temp = {"assets": assets, "nodes": [], "params": [], "clips": [], "machines": [], "sequences": [], "modifiers": []}
        for file in files:
            try:
                pj.add_asset(self.document.avatar_id, temp, Path(file))
            except (OSError, ValueError):
                continue
        self.document.set(("assets",), temp["assets"], text="import images")

    def _add_layer(self) -> None:
        asset = self._selected_asset()
        if asset:
            ops.add_node(self.document, asset, parent=None)

    def _replace_sprite(self) -> None:
        asset = self._selected_asset()
        node = self.document.selected("node")
        if asset and node:
            self.document.set(("nodes", node, "sprite"), asset, text="replace image")

    def _delete_unused(self) -> None:
        unused = set(pj.unused_assets(self.document.doc))
        if not unused:
            return
        kept = [a for a in self.document.doc["assets"] if a["id"] not in unused]
        self.document.set(("assets",), kept, text="delete unused images")

    def _menu(self, point) -> None:
        item = self.list.itemAt(point)
        menu = QMenu(self)
        unused = set(pj.unused_assets(self.document.doc))
        if item is not None:
            self.list.setCurrentItem(item)
            asset_id = self._selected_asset()
            asset = pj.find(self.document.doc["assets"], asset_id) or {}
            menus.title(menu, asset.get("file") or asset_id)
            menus.item(menu, i18n.t("studio.add_layer_from_image"), self._add_layer, "plus")
            node_id = self.document.selected("node")
            node = self.document.get(("nodes", node_id)) if node_id else None
            menus.item(menu, i18n.t("studio.replace_image_of", name=(node or {}).get("name") or node_id or "")
                       if node else i18n.t("studio.replace_image"), self._replace_sprite, "image", enabled=bool(node))
            menu.addSeparator()
            delete = menus.item(menu, i18n.t("studio.delete_image"), lambda: self._delete_asset(asset_id), "trash",
                                enabled=asset_id in unused, danger=True)
            if asset_id not in unused:
                delete.setToolTip(i18n.t("studio.image_in_use"))
            menu.setToolTipsVisible(True)
            menu.addSeparator()
        menus.item(menu, i18n.t("studio.import_images"), self._import, "upload")
        menus.item(menu, i18n.t("studio.delete_unused"), self._delete_unused, "trash", enabled=bool(unused))
        menus.popup(menu, self.list.viewport().mapToGlobal(point))

    def _delete_asset(self, asset_id: Optional[str]) -> None:
        if asset_id and asset_id in set(pj.unused_assets(self.document.doc)):
            self.document.remove(("assets",), asset_id, text="delete image")
