import math
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from app import features
from app.modules import audio_manager as am, logic_manager as lm, slots
from app.modules.studio_bridge import bound_params
from app.ui import i18n, icons, pixmaps, theme
from app.ui.screens.base import Screen
from app.ui.state import AppState
from app.ui.widgets.common import Card, Combo, StatusPill, chip, clear_layout, muted, number_field, url_row
from app.ui.widgets.dialogs import confirm, prompt_text
from app.ui.widgets.meter import LevelMeter
from app.ui.widgets.stage import AvatarStage


def _live_view() -> QWidget:
    """The running Studio avatar; an empty widget when the Studio is not here
    (advanced profiles then play as simple ones and this is never shown)."""
    if not features.STUDIO:
        widget = QWidget()
        widget.tick = lambda: None
        return widget
    from app.ui.studio.render import LiveAvatarView

    return LiveAvatarView()


def sound_chips(profile: Optional[Dict[str, Any]]) -> list:
    if not profile:
        return []
    kind, _, target = am.source_spec(profile)
    source = []
    if kind == "system":
        source = [i18n.t("source.chip_system")]
    elif kind == "app":
        source = [i18n.t("source.chip_app", app=target.rsplit(".", 1)[0] if target.lower().endswith(".exe") else target)]
    if not profile.get("unnoised"):
        noise = i18n.t("chip.noise_off")
    elif profile.get("noise-algorithm") == "fixed":
        noise = i18n.t("chip.noise_fixed", value=int(float(profile.get("noise-threshold", 0))))
    else:
        noise = i18n.t("chip.noise_adaptive")
    chips = source + [noise]
    if profile.get("compressor-enabled"):
        chips.append(i18n.t("chip.compressor", ratio=f"{float(profile.get('compressor-ratio', 4)):.0f}"))
    return chips


def image_chips(profile: Optional[Dict[str, Any]]) -> list:
    if not profile:
        return []
    if lm.is_advanced(profile):
        from app.ui.studio.profile_page import scene_chips

        return scene_chips(profile)
    chips = [i18n.t("chip.frames", count=len(lm.sorted_frames(profile)))]
    min_ms, max_ms, duration_ms = lm.blink_settings(profile)
    if min_ms and max_ms and duration_ms and profile.get("blink-images"):
        chips.append(i18n.t("chip.blink", min=f"{min_ms / 1000:g}", max=f"{max_ms / 1000:g}"))
    else:
        chips.append(i18n.t("chip.no_blink"))
    return chips


def frame_thumbnails(profile: Optional[Dict[str, Any]]) -> list:
    if not profile or lm.is_advanced(profile):
        return []
    return [
        (int(frame.get("volume-level", 0)), pixmaps.load(lm.resolve_image_path(frame.get("path-to-image", "")), 96))
        for frame in lm.sorted_frames(profile)
    ]


def frame_caption(state: Dict[str, Any]) -> str:
    if state.get("frame") is None:
        return ""
    return i18n.t("preview.frame", index=state["frame"] + 1, level=state.get("level", 0))


def mic_error_text(error: Optional[str]) -> str:
    return {
        "failed": i18n.t("mic.error_failed"),
        "fallback": i18n.t("mic.error_fallback"),
        "unavailable": i18n.t("mic.error_unavailable"),
        "waiting": i18n.t("mic.error_waiting"),
    }.get(error or "", "")


def slot_title(slot: Dict[str, Any]) -> str:
    return slot.get("name") or i18n.t("slots.name", number=slot["id"])


class SlotBar(QWidget):
    """The avatars running at once, as tabs; "+" adds one, "⋯" holds the current one's settings."""

    chosen = Signal(int)

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self.current = slots.MAIN
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self.tab_frame = QFrame()
        self.tab_frame.setObjectName("segmented")
        self.tabs = QHBoxLayout(self.tab_frame)
        self.tabs.setContentsMargins(3, 3, 3, 3)
        self.tabs.setSpacing(2)
        self._layout.addWidget(self.tab_frame)
        self.add_button = QPushButton()
        self.add_button.setObjectName("icon")
        self.add_button.setIcon(icons.icon("plus", theme.MUTED, theme.TEXT))
        self.add_button.setCursor(Qt.PointingHandCursor)
        self.add_button.clicked.connect(self._add)
        self.menu_button = QPushButton()
        self.menu_button.setObjectName("icon")
        self.menu_button.setIcon(icons.icon("more", theme.MUTED, theme.TEXT))
        self.menu_button.setCursor(Qt.PointingHandCursor)
        self.menu_button.clicked.connect(self._menu)
        self._layout.addWidget(self.add_button)
        self._layout.addWidget(self.menu_button)
        self._layout.addStretch()
        self.buttons: Dict[int, QPushButton] = {}

    def refresh(self) -> None:
        current = self.state.slot_list()
        if all(s["id"] != self.current for s in current):
            self.current = slots.MAIN
        clear_layout(self.tabs)
        self.buttons = {}
        for slot in current:
            text = slot_title(slot)
            if not slot["enabled"]:
                text = f"{text} · {i18n.t('slots.off')}"
            button = QPushButton(text)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setChecked(slot["id"] == self.current)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, sid=slot["id"]: self.choose(sid))
            self.tabs.addWidget(button)
            self.buttons[slot["id"]] = button
        full = len(current) >= slots.MAX_SLOTS
        self.add_button.setEnabled(not full)
        self.add_button.setToolTip(i18n.t("slots.limit", count=slots.MAX_SLOTS) if full else i18n.t("slots.add"))
        self.menu_button.setToolTip(i18n.t("slots.menu"))

    def choose(self, slot_id: int) -> None:
        self.current = slot_id
        for sid, button in self.buttons.items():
            button.setChecked(sid == slot_id)
        self.chosen.emit(slot_id)

    def _add(self) -> None:
        slot = self.state.add_slot()
        if slot is not None:
            self.refresh()
            self.choose(slot["id"])

    def _menu(self) -> None:
        slot = slots.get(self.current)
        if slot is None:
            return
        menu = QMenu(self)
        menu.addAction(i18n.t("slots.rename"), lambda: self._rename(slot))
        if slot["id"] != slots.MAIN:
            menu.addAction(i18n.t("slots.disable" if slot["enabled"] else "slots.enable"),
                           lambda: self.state.update_slot(slot["id"], enabled=not slot["enabled"]))
            menu.addSeparator()
            menu.addAction(i18n.t("slots.remove"), lambda: self._remove(slot))
        menu.exec(self.menu_button.mapToGlobal(self.menu_button.rect().bottomLeft()))

    def _rename(self, slot: Dict[str, Any]) -> None:
        name = prompt_text(self.window(), i18n.t("slots.rename_title"), slot_title(slot))
        if name is not None:
            self.state.update_slot(slot["id"], name=name.strip())

    def _remove(self, slot: Dict[str, Any]) -> None:
        if confirm(self.window(), i18n.t("slots.remove_title", name=slot_title(slot)), i18n.t("slots.remove_text"),
                   i18n.t("slots.remove"), danger=True):
            self.state.remove_slot(slot["id"])
            self.choose(slots.MAIN)


class LaunchScreen(Screen):
    def __init__(self, state: AppState):
        super().__init__(state)
        self._build_header_actions()
        self._build_slot_bar()
        self._build_preview_card()
        self._build_mic_card()
        self._build_profiles_card()
        self._build_obs_card()
        self._build_grid()
        self._copied = False
        self._image_profile: Optional[Dict[str, Any]] = None
        self._connect_state()
        self.retranslate()

    def _build_header_actions(self) -> None:
        self.pill = StatusPill()
        self.server_button = QPushButton()
        self.server_button.setCursor(Qt.PointingHandCursor)
        self.server_button.clicked.connect(self._toggle_server)
        self.header.actions.addWidget(self.pill, 0, Qt.AlignVCenter)
        self.header.actions.addWidget(self.server_button, 0, Qt.AlignVCenter)

    def _build_slot_bar(self) -> None:
        self.slot_bar = SlotBar(self.state)
        self.slot_bar.chosen.connect(self._on_slot)
        self.root.addWidget(self.slot_bar)
        self.slot_off = muted("", "faint", wrap=True)
        self.root.addWidget(self.slot_off)

    def _build_preview_card(self) -> None:
        self.preview_card = Card()
        self.stage = AvatarStage()
        self.live_view = _live_view()
        self.previews = QStackedWidget()
        self.previews.addWidget(self.stage)
        self.previews.addWidget(self.live_view)
        self.preview_card.body.addWidget(self.previews, 1)
        self.params_row = QHBoxLayout()
        self.params_row.setSpacing(6)
        params_holder = QHBoxLayout()
        params_holder.addLayout(self.params_row)
        params_holder.addStretch()
        self.preview_card.body.addLayout(params_holder)
        self.param_buttons: list = []

    def _build_mic_card(self) -> None:
        self.mic_card = Card()
        value_row = QHBoxLayout()
        value_row.setSpacing(6)
        self.value = QLabel("0")
        self.value.setFont(theme.font(30, QFont.DemiBold))
        self.value.setMinimumWidth(64)
        self.unit = muted()
        self.unit.setContentsMargins(0, 0, 0, 9)
        value_row.addWidget(self.value)
        value_row.addWidget(self.unit, 0, Qt.AlignBottom)
        value_row.addStretch()
        self.sound_chips = QHBoxLayout()
        self.sound_chips.setSpacing(6)
        value_row.addLayout(self.sound_chips)
        self.mic_card.body.addLayout(value_row)
        self.meter = LevelMeter()
        self.mic_card.body.addWidget(self.meter)
        self.mic_error = muted("", "danger", wrap=True)
        self.mic_card.body.addWidget(self.mic_error)

    def _build_profiles_card(self) -> None:
        self.profiles_card = Card()
        row = QHBoxLayout()
        row.setSpacing(12)
        self.sound_label = muted()
        self.sound_combo = Combo()
        self.image_label = muted()
        self.image_combo = Combo()
        for label, combo in ((self.sound_label, self.sound_combo), (self.image_label, self.image_combo)):
            column = QVBoxLayout()
            column.setSpacing(6)
            column.addWidget(label)
            column.addWidget(combo)
            row.addLayout(column, 1)
        self.profiles_card.body.addLayout(row)
        self.image_chips = QHBoxLayout()
        self.image_chips.setSpacing(6)
        self.profiles_card.body.addLayout(self.image_chips)
        self.profiles_card.body.addStretch()
        self.sound_combo.currentIndexChanged.connect(self._on_sound_profile)
        self.image_combo.currentIndexChanged.connect(self._on_image_profile)

    def _build_obs_card(self) -> None:
        self.obs_card = Card()
        obs_row, self.url, self.copy_button = url_row(self._copy_url)
        obs_row.setSpacing(10)
        self.port_label = muted()
        self.port = number_field(1, 65535)
        self.port.setFixedWidth(90)
        self.port.editingFinished.connect(lambda: self.state.update_settings(server_port=self.port.value()))
        obs_row.addSpacing(8)
        obs_row.addWidget(self.port_label)
        obs_row.addWidget(self.port)
        self.obs_card.body.addLayout(obs_row)
        self.obs_hint = muted("", "faint", wrap=True)
        self.obs_card.body.addWidget(self.obs_hint)

    def _build_grid(self) -> None:
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(16)
        grid.addWidget(self.preview_card, 0, 0, 2, 1)
        grid.addWidget(self.mic_card, 0, 1)
        grid.addWidget(self.profiles_card, 1, 1)
        grid.addWidget(self.obs_card, 2, 0, 1, 2)
        grid.setColumnStretch(0, 5)
        grid.setColumnStretch(1, 6)
        grid.setRowStretch(1, 1)
        self.root.addLayout(grid, 1)

    def _connect_state(self) -> None:
        state = self.state
        state.volume_changed.connect(self._on_volume)
        state.server_changed.connect(self._refresh_server)
        state.profiles_changed.connect(self._refresh_profiles)
        state.images_changed.connect(self._refresh_profiles)
        state.microphone_changed.connect(self._refresh_mic)
        state.avatar_changed.connect(self._refresh_param_buttons)

    def retranslate(self) -> None:
        self.header.set_text(i18n.t("launch.title"), i18n.t("launch.subtitle"))
        self.preview_card.set_title(i18n.t("launch.preview"), i18n.t("launch.preview_hint"))
        self.profiles_card.set_title(i18n.t("launch.profiles"))
        self.obs_card.set_title(i18n.t("launch.obs_source"))
        self.unit.setText(i18n.t("launch.volume"))
        self.sound_label.setText(i18n.t("launch.sound_profile"))
        self.image_label.setText(i18n.t("launch.image_profile"))
        self.port_label.setText(i18n.t("launch.port"))
        self.obs_hint.setText(i18n.t("launch.obs_hint"))
        self.copy_button.setText(" " + i18n.t("launch.copied" if self._copied else "launch.copy"))
        self._refresh_server()
        self._refresh_profiles()
        self._refresh_mic()

    @property
    def slot_id(self) -> int:
        return self.slot_bar.current

    def _on_slot(self, slot_id: int) -> None:
        self.live_view.slot_id = slot_id
        self._refresh_server()
        self._refresh_profiles()

    def _refresh_server(self) -> None:
        running = self.state.server_running()
        self.pill.set_state(running, i18n.t("status.live" if running else "status.stopped"))
        self.server_button.setText(" " + i18n.t("launch.stop" if running else "launch.start"))
        self.server_button.setObjectName("" if running else "primary")
        self.server_button.setIcon(icons.icon("stop" if running else "play", theme.TEXT if running else theme.ACCENT_INK))
        self.server_button.style().polish(self.server_button)
        self.port.setValue(self.state.port())
        self.port.setEnabled(not running)
        self.url.setText(self.state.widget_url(self.slot_id) if running else "")
        self.url.setPlaceholderText(i18n.t("launch.url_stopped"))
        self.url.setFont(theme.mono_font() if running else theme.font())
        self.copy_button.setEnabled(running)

    def _refresh_profiles(self) -> None:
        self.slot_bar.refresh()
        slot = slots.get(self.slot_id) or slots.get(slots.MAIN)
        self.slot_off.setText(i18n.t("slots.off_hint") if not slot["enabled"] else i18n.t("slots.hint"))
        self.slot_off.setVisible(not slot["enabled"] or len(self.state.slot_list()) > 1)
        self.sound_combo.set_items(
            [(p.get("name", "profile"), p.get("id")) for p in self.state.sound_profiles()],
            slot["sound-profile"],
        )
        self.image_combo.set_items(
            [(p.get("name", "profile"), p.get("id")) for p in self.state.image_profiles()],
            slot["image-profile"],
        )
        sound = self.state.slot_sound_profile(self.slot_id)
        self._image_profile = self.state.slot_image_profile(self.slot_id)
        clear_layout(self.sound_chips)
        for text in sound_chips(sound):
            self.sound_chips.addWidget(chip(text))
        clear_layout(self.image_chips)
        for text in image_chips(self._image_profile):
            self.image_chips.addWidget(chip(text))
        self.image_chips.addStretch()
        advanced = lm.is_advanced(self._image_profile)
        self.previews.setCurrentWidget(self.live_view if advanced else self.stage)
        self.meter.set_frames(frame_thumbnails(self._image_profile))
        self._build_param_buttons()
        self._refresh_mic()

    def _build_param_buttons(self) -> None:
        clear_layout(self.params_row)
        self.param_buttons = []
        if not lm.is_advanced(self._image_profile):
            return
        for param in bound_params(self._image_profile):
            if not param.get("show_in_launch") or param["type"] == "number":
                continue
            button = QPushButton(param.get("name") or param["id"])
            button.setCursor(Qt.PointingHandCursor)
            button.setCheckable(param["type"] == "bool")
            if param.get("hotkey"):
                button.setToolTip(param["hotkey"])
            button.clicked.connect(lambda _=False, pid=param["id"]: self.state.fire_param(pid, self.slot_id))
            self.params_row.addWidget(button)
            self.param_buttons.append((param["id"], button))
        self._refresh_param_buttons()

    def _refresh_param_buttons(self) -> None:
        values = {p["id"]: p.get("value") for p in self.state.avatar_params(self.slot_id)}
        for pid, button in self.param_buttons:
            if button.isCheckable():
                button.blockSignals(True)
                button.setChecked(bool(values.get(pid)))
                button.blockSignals(False)

    def _refresh_mic(self) -> None:
        sound = self.state.slot_sound_profile(self.slot_id) or {}
        kind, _, target = am.source_spec(sound)
        if kind == "system":
            self.mic_card.set_title(i18n.t("launch.source_system"), target or i18n.t("source.output_default"))
        elif kind == "app":
            self.mic_card.set_title(i18n.t("launch.source_app"), target)
        else:
            apis = {api.index: api.name for api in am.list_host_apis()}
            mic_name = sound.get("microphone-name") or "Default"
            if mic_name == "Default":
                mic_name = i18n.t("mic.default")
            api_name = apis.get(sound.get("host-api"))
            self.mic_card.set_title(i18n.t("launch.microphone"), " · ".join(filter(None, [mic_name, api_name])))
        text = mic_error_text(self.state.slot_error(self.slot_id))
        self.mic_error.setText(text)
        self.mic_error.setVisible(bool(text))

    def _on_volume(self, volume: float) -> None:
        if not self.isVisible():
            return
        if self.slot_id != slots.MAIN:
            volume = self.state.slot_volume(self.slot_id)
        if not math.isfinite(volume):
            volume = 0.0
        self.value.setText(str(int(volume)))
        self.meter.set_level(volume)
        if lm.is_advanced(self._image_profile):
            return
        state = lm.compute_state(volume, self._image_profile, self.slot_id)
        self.stage.set_frame(
            lm.resolve_image_path(state["image"] or ""),
            state["shake"],
            frame_caption(state),
            i18n.t("preview.empty"),
        )

    def tick(self, dt: float) -> None:
        self.pill.tick(dt)
        self.stage.tick(dt)
        self.live_view.tick()

    def _toggle_server(self) -> None:
        if self.state.server_running():
            self.state.stop_server()
        else:
            self.state.start_server(self.port.value())

    def _copy_url(self) -> None:
        QGuiApplication.clipboard().setText(self.state.widget_url(self.slot_id))
        self._copied = True
        self.copy_button.setText(" " + i18n.t("launch.copied"))
        QTimer.singleShot(1200, self._reset_copy)

    def _reset_copy(self) -> None:
        self._copied = False
        self.copy_button.setText(" " + i18n.t("launch.copy"))

    def _on_sound_profile(self, index: int) -> None:
        profile_id = self.sound_combo.itemData(index)
        slot = slots.get(self.slot_id)
        if profile_id is not None and slot is not None and profile_id != slot["sound-profile"]:
            self.state.set_slot_profiles(self.slot_id, sound=profile_id)

    def _on_image_profile(self, index: int) -> None:
        profile_id = self.image_combo.itemData(index)
        slot = slots.get(self.slot_id)
        if profile_id is not None and slot is not None and profile_id != slot["image-profile"]:
            self.state.set_slot_profiles(self.slot_id, image=profile_id)
