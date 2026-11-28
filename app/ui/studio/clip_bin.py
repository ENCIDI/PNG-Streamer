"""The clip bin (Animation page): every clip of the scene with its length, how
it repeats and where it is used, like the Media Pool on Resolve's Edit page."""
from typing import Any, Dict, List

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QMenu, QVBoxLayout, QWidget

from app.ui import i18n
from app.ui.studio import menus
from app.ui.studio import cliptime, edit_ops as ops
from app.ui.studio.document import StudioDocument
from app.ui.studio.hierarchy import tool_button
from app.ui.widgets import dialogs
from app.ui.widgets.common import muted

_ROLE = Qt.UserRole


def clip_usage(doc: Dict[str, Any], clip_id: str) -> List[str]:
    """States (and sequences) that play the clip, as "layer › state" names."""
    used = []
    for machine in doc["machines"]:
        for state in machine["states"]:
            points = (state.get("blend") or {}).get("points") or []
            if state.get("clip") == clip_id or any(p.get("clip") == clip_id for p in points if isinstance(p, dict)):
                used.append(f"{machine['name'] or machine['id']} › {state['name'] or state['id']}")
    for sequence in doc["sequences"]:
        if any(item.get("clip") == clip_id for track in sequence["tracks"] for item in track["items"]):
            used.append(sequence["name"] or sequence["id"])
    return used


class ClipBin(QWidget):
    def __init__(self, document: StudioDocument):
        super().__init__()
        self.document = document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        bar.addWidget(tool_button("plus", i18n.t("studio.add_clip"), self._add))
        bar.addWidget(tool_button("duplicate", i18n.t("studio.duplicate"), self._duplicate))
        bar.addStretch()
        bar.addWidget(tool_button("trash", i18n.t("studio.delete"), self._delete))
        layout.addLayout(bar)
        self.list = QListWidget()
        self.list.setObjectName("clipBin")
        self.list.currentItemChanged.connect(self._picked)
        self.list.itemDoubleClicked.connect(lambda item: self._rename())
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.list, 1)
        self.empty = muted(i18n.t("bin.empty"), "faint", wrap=True)
        layout.addWidget(self.empty)
        document.changed.connect(lambda paths: self.refresh() if any(p and p[0] in ("clips", "machines", "sequences") for p in paths) else None)
        document.selection_changed.connect(self._sync_selection)
        self.refresh()

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for clip in self.document.doc["clips"]:
            used = clip_usage(self.document.doc, clip["id"])
            source = cliptime.driver(self.document.doc, clip)
            if source is not None:
                # Not played in time: the input sets the position, so its name says more than a length.
                details = i18n.t("bin.driven_by", name=source.get("name") or source["id"])
            else:
                loop = i18n.t(f"studio.loop_{clip['loop']}")
                details = f"{clip['duration']} {i18n.t('studio.unit_ms')} · {loop}"
            item = QListWidgetItem(f"{clip['name'] or clip['id']}\n{details}")
            item.setData(_ROLE, clip["id"])
            item.setToolTip(i18n.t("bin.used_in", where=", ".join(used)) if used else i18n.t("bin.unused"))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.empty.setVisible(not self.document.doc["clips"])
        self._sync_selection()

    def _sync_selection(self) -> None:
        selected = self.document.selected("clip")
        for row in range(self.list.count()):
            if self.list.item(row).data(_ROLE) == selected:
                if self.list.currentRow() != row:
                    self.list.blockSignals(True)
                    self.list.setCurrentRow(row)
                    self.list.blockSignals(False)
                return

    def _picked(self, item, _previous) -> None:
        if item is not None:
            self.document.select("clip", item.data(_ROLE))

    def _current(self):
        item = self.list.currentItem()
        return item.data(_ROLE) if item else None

    def _add(self) -> None:
        name = dialogs.prompt_text(self.window(), i18n.t("studio.clip_name"), i18n.t("studio.new_clip"))
        if name:
            clip_id = ops.add_clip(self.document, name)
            self.document.select("clip", clip_id)

    def _duplicate(self) -> None:
        if self._current():
            clip_id = ops.duplicate_clip(self.document, self._current())
            if clip_id:
                self.document.select("clip", clip_id)

    def _rename(self) -> None:
        clip_id = self._current()
        clip = self.document.get(("clips", clip_id)) if clip_id else None
        if clip is None:
            return
        name = dialogs.prompt_text(self.window(), i18n.t("studio.clip_name"), clip["name"])
        if name:
            self.document.set(("clips", clip_id, "name"), name, text="rename clip")

    def _delete(self) -> None:
        clip_id = self._current()
        clip = self.document.get(("clips", clip_id)) if clip_id else None
        if clip and dialogs.confirm(self.window(), i18n.t("studio.delete_clip_title"),
                                    i18n.t("studio.delete_clip_text", name=clip["name"]), i18n.t("common.delete"), danger=True):
            ops.delete_clip(self.document, clip_id)

    def _menu(self, position) -> None:
        item = self.list.itemAt(position)
        menu = QMenu(self)
        if item is not None:
            self.list.setCurrentItem(item)
            clip_id = self._current()
            clip = self.document.get(("clips", clip_id), {})
            menus.title(menu, clip.get("name") or clip_id)
            menus.item(menu, i18n.t("library.rename") + "…", self._rename, "edit")
            menus.item(menu, i18n.t("studio.duplicate"), self._duplicate, "duplicate")
            usage = clip_usage(self.document.doc, clip_id)
            used = menu.addMenu(i18n.t("clips.used_in", count=len(usage)))
            for place in usage:
                used.addAction(place).setEnabled(False)
            used.setEnabled(bool(usage))
            menu.addSeparator()
            menus.item(menu, i18n.t("studio.delete"), self._delete, "trash", danger=True)
            menu.addSeparator()
        menus.item(menu, i18n.t("studio.add_clip"), self._add, "plus")
        menus.popup(menu, self.list.viewport().mapToGlobal(position))
