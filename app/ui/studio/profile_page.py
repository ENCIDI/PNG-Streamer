"""The advanced half of the image profile editor: which scene the profile uses and
how its inputs are driven. Mixed into ImagesScreen (app/ui/screens/images.py)."""
from typing import Any, Dict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QPushButton, QVBoxLayout

from app.studio import convert, project as pj
from app.ui import i18n, icons, theme
from app.ui.studio.bindings_card import BindingsCard
from app.ui.studio.create_dialog import CreateAvatarDialog
from app.ui.studio.render import ProjectPreview, scene_pixmap
from app.ui.widgets.common import Card, Combo, chip, clear_layout, muted


def scene_chips(profile: Dict[str, Any]) -> list:
    """Chips on the Launch screen for a profile that uses a scene."""
    doc = pj.load(profile.get("avatar", "")) or {}
    return [
        i18n.t("chip.studio"),
        i18n.t("chip.layers", count=len(doc.get("nodes", []))),
        i18n.t("chip.states", count=sum(len(m.get("states", [])) for m in doc.get("machines", []))),
    ]


def no_scenes_note() -> str:
    return i18n.t("grid.no_avatars")


class AdvancedMixin:
    def _mode_hint(self) -> str:
        return i18n.t("mode.advanced_hint" if self._mode == "advanced" else "mode.simple_hint")

    # --- advanced mode UI ----------------------------------------------------------
    def _build_advanced(self) -> None:
        layout = QVBoxLayout(self.advanced_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        self.studio_card = Card()
        row = QHBoxLayout()
        row.setSpacing(18)
        self.project_preview = ProjectPreview(minimum=220)
        self.project_preview.setFixedSize(220, 220)
        row.addWidget(self.project_preview, 0, Qt.AlignTop)
        right = QVBoxLayout()
        right.setSpacing(10)
        pick_row = QHBoxLayout()
        pick_row.setSpacing(10)
        self.scene_label = muted()
        pick_row.addWidget(self.scene_label)
        self.scene_combo = Combo()
        self.scene_combo.currentIndexChanged.connect(self._on_scene_picked)
        pick_row.addWidget(self.scene_combo, 1)
        right.addLayout(pick_row)
        self.studio_text = muted("", "faint", wrap=True)
        right.addWidget(self.studio_text)
        self.studio_chips = QGridLayout()
        self.studio_chips.setHorizontalSpacing(6)
        self.studio_chips.setVerticalSpacing(6)
        chips_holder = QHBoxLayout()
        chips_holder.addLayout(self.studio_chips)
        chips_holder.addStretch()
        right.addLayout(chips_holder)
        right.addStretch()
        buttons = QHBoxLayout()
        self.open_studio_button = QPushButton()
        self.open_studio_button.setObjectName("primary")
        self.open_studio_button.setIcon(icons.icon("edit", theme.ACCENT_INK))
        self.open_studio_button.setCursor(Qt.PointingHandCursor)
        self.open_studio_button.clicked.connect(self._open_studio)
        self.new_scene_button = QPushButton()
        self.new_scene_button.setIcon(icons.icon("plus", theme.TEXT))
        self.new_scene_button.setCursor(Qt.PointingHandCursor)
        self.new_scene_button.clicked.connect(self._new_scene)
        buttons.addWidget(self.open_studio_button)
        buttons.addWidget(self.new_scene_button)
        buttons.addStretch()
        right.addLayout(buttons)
        row.addLayout(right, 1)
        self.studio_card.body.addLayout(row)
        layout.addWidget(self.studio_card)
        self.bindings_card = BindingsCard(self.state.port)
        self.bindings_card.changed.connect(self._on_bindings_changed)
        layout.addWidget(self.bindings_card)

    def _refresh_studio_card(self) -> None:
        was_loading, self._loading = self._loading, True
        scenes = pj.list_scenes()
        items = [(s["name"], s["id"]) for s in scenes]
        if self._avatar and self._avatar not in {s["id"] for s in scenes}:
            items.insert(0, (i18n.t("scene.missing"), self._avatar))
        self.scene_combo.set_items(items, self._avatar)
        doc = pj.load(self._avatar) if self._avatar else None
        clear_layout(self.studio_chips)
        self.studio_text.setText(i18n.t("scene.hint") if doc else i18n.t("scene.missing"))
        self.open_studio_button.setEnabled(doc is not None)
        if doc is not None:
            machines = doc.get("machines", [])
            for text in (
                i18n.t("chip.layers", count=len(doc.get("nodes", []))),
                i18n.t("chip.states", count=sum(len(m.get("states", [])) for m in machines)),
                i18n.t("chip.clips", count=len(doc.get("clips", []))),
                i18n.t("chip.params", count=len(doc.get("params", []))),
            ):
                index = self.studio_chips.count()
                self.studio_chips.addWidget(chip(text), index // 2, index % 2)
        self.bindings_card.set_scene(doc, self._bindings)
        self.project_preview.set_project(self._avatar, {"bindings": self._bindings})
        self._loading = was_loading

    def _on_scene_picked(self, _index: int) -> None:
        avatar = self.scene_combo.currentData()
        if self._loading or not avatar or avatar == self._avatar:
            return
        self._bindings = self.bindings_card.value()
        self._avatar = avatar
        self._refresh_studio_card()
        self._refresh_output_preview()
        self._changed()

    def _on_bindings_changed(self) -> None:
        self._bindings = self.bindings_card.value()
        self.project_preview.set_project(self._avatar, {"bindings": self._bindings})
        self._changed()

    def _new_scene(self) -> None:
        profile = self.selected_profile()
        if profile is None:
            return
        dialog = CreateAvatarDialog(self.window(), {**profile, **self.editor_data()})
        if dialog.exec() != CreateAvatarDialog.Accepted or not dialog.avatar_id:
            return
        self._bindings = {**convert.suggested_bindings(self.editor_data()), **self.bindings_card.value()}
        self._avatar = dialog.avatar_id
        self._refresh_studio_card()
        self._refresh_output_preview()
        self._changed()

    def _open_studio(self) -> None:
        if not self._avatar:
            return
        from app.ui.studio.window import open_studio

        open_studio(self._avatar, self.state, self.hotkey_manager, self.window())

    def _prepare_advanced(self, profile: Dict[str, Any]) -> bool:
        """Make sure the profile has a scene before it turns advanced."""
        if profile.get("avatar") and pj.load(profile["avatar"]):
            return True
        dialog = CreateAvatarDialog(self.window(), profile)
        if dialog.exec() != CreateAvatarDialog.Accepted or not dialog.avatar_id:
            return False
        profile["avatar"] = dialog.avatar_id
        if dialog.from_frames:
            profile["bindings"] = {**convert.suggested_bindings(profile), **(profile.get("bindings") or {})}
        return True

    def _advanced_bindings(self) -> Dict[str, Any]:
        return self.bindings_card.value() if self._mode == "advanced" and self.bindings_card.rows else self._bindings

    def _scene_preview(self):
        return scene_pixmap(self._avatar)

    def _tick_advanced(self) -> None:
        self.project_preview.tick()

    def _retranslate_advanced(self) -> None:
        self.mode_buttons["advanced"].setText(i18n.t("mode.advanced"))
        self.mode_buttons["advanced"].set_badge(i18n.t("beta.badge"), i18n.t("beta.tip"))
        self.studio_card.set_title(i18n.t("scene.title"))
        self.scene_label.setText(i18n.t("scene.pick"))
        self.open_studio_button.setText(" " + i18n.t("scene.open"))
        self.new_scene_button.setText(" " + i18n.t("scene.new"))
        self.bindings_card.retranslate()
        self.project_preview.empty_text = i18n.t("preview.empty")
        if self._mode == "advanced":
            self._refresh_studio_card()
