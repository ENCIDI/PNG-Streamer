from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication

from app.modules import (
    audio_manager as am,
    logging_manager as logm,
    logic_manager as lm,
    storage_manager as sm,
    web_manager as wm,
)
from app.modules import lan, slots
from app.modules.twitch_chat import chat as twitch_chat
from app.modules.studio_bridge import service as avatar_service, service_for
from app.ui import i18n

_LOGGER = logm.get_logger(__name__)

_VOLUME_FPS = 30
DEFAULT_PORT = 8642
HOST = "127.0.0.1"


def parse_port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT


class AppState(QObject):
    """Single source of truth shared by the window, the screens and the tray."""

    volume_changed = Signal(float)
    server_changed = Signal()
    profiles_changed = Signal()
    microphone_changed = Signal()
    language_changed = Signal()
    images_changed = Signal()
    chat_changed = Signal()
    avatar_changed = Signal()
    update_available = Signal(object)
    notify = Signal(str, str)
    page_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._volume = 0.0
        self._mic_error: Optional[str] = am.get_monitor_error()
        self.pending_update: Optional[Any] = None
        self._revision = lm.revision()
        self._active_ids = self._read_active_ids()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(1000 // _VOLUME_FPS)
        self._chat_status = twitch_chat.status
        twitch_chat.on_change(self._on_chat)

    def _poll(self) -> None:
        self._volume = am.get_current_volume()
        self.volume_changed.emit(self._volume)
        error = am.get_monitor_error()
        if error != self._mic_error:
            self._mic_error = error
            self.microphone_changed.emit()
        revision = lm.revision()
        if revision != self._revision:
            self._revision = revision
            ids = self._read_active_ids()
            if ids != self._active_ids:
                self._active_ids = ids
                self.profiles_changed.emit()
            self.avatar_changed.emit()
        cursor = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        if screen is not None:
            geometry = screen.geometry()
            avatar_service.set_mouse(
                (cursor.x() - geometry.center().x()) / max(geometry.width() / 2, 1),
                (cursor.y() - geometry.center().y()) / max(geometry.height() / 2, 1),
            )

    def _on_chat(self) -> None:
        if twitch_chat.status != self._chat_status:
            self._chat_status = twitch_chat.status
            self.chat_changed.emit()

    def _read_active_ids(self) -> tuple:
        settings = self.settings()
        return settings.get("active-image-profile-id"), settings.get("active-sound-profile-id"), repr(settings.get("slots"))

    @property
    def volume(self) -> float:
        return self._volume

    @property
    def mic_error(self) -> Optional[str]:
        return self._mic_error

    def settings(self) -> Dict[str, Any]:
        return sm.load_settings().get("settings", {})

    def update_settings(self, **updates: Any) -> None:
        sm.update_settings({key.replace("_", "-"): value for key, value in updates.items()})

    def port(self) -> int:
        if wm.is_running() and wm.current_port():
            return int(wm.current_port())
        return parse_port(self.settings().get("server-port", DEFAULT_PORT))

    def server_running(self) -> bool:
        return wm.is_running()

    def widget_url(self, slot_id: int = slots.MAIN) -> str:
        suffix = "" if slot_id == slots.MAIN else f"/{slot_id}"
        return f"http://{HOST}:{self.port()}/widget{suffix}"

    def slot_list(self) -> List[Dict[str, Any]]:
        return slots.list_slots()

    def add_slot(self) -> Optional[Dict[str, Any]]:
        slot = slots.add()
        self._slots_changed()
        return slot

    def remove_slot(self, slot_id: int) -> None:
        slots.remove(slot_id)
        self._slots_changed()

    def update_slot(self, slot_id: int, name: Optional[str] = None, enabled: Optional[bool] = None) -> None:
        slots.update(slot_id, name=name, enabled=enabled)
        self._slots_changed()

    def set_slot_profiles(self, slot_id: int, image: Optional[int] = None, sound: Optional[int] = None) -> None:
        if slot_id == slots.MAIN:
            if image is not None:
                self.set_active_image_profile(image)
            if sound is not None:
                self.set_active_sound_profile(sound)
            return
        slots.set_profiles(slot_id, image=image, sound=sound)
        self._slots_changed()
        self.avatar_changed.emit()

    def slot_image_profile(self, slot_id: int) -> Optional[Dict[str, Any]]:
        return self.active_image_profile() if slot_id == slots.MAIN else slots.image_profile(slot_id)

    def slot_sound_profile(self, slot_id: int) -> Optional[Dict[str, Any]]:
        return self.active_sound_profile() if slot_id == slots.MAIN else slots.sound_profile(slot_id)

    def slot_volume(self, slot_id: int) -> float:
        return self._volume if slot_id == slots.MAIN else slots.volume(slot_id)

    def slot_error(self, slot_id: int) -> Optional[str]:
        return self._mic_error if slot_id == slots.MAIN else slots.audio.source(slot_id).status()

    def _slots_changed(self) -> None:
        self._active_ids = self._read_active_ids()
        self.profiles_changed.emit()

    def start_server(self, port: Optional[int] = None) -> bool:
        port = parse_port(port if port is not None else self.port())
        self.update_settings(server_port=port)
        started, status = wm.start_server("0.0.0.0" if lan.enabled() else HOST, port)
        self.server_changed.emit()
        if not started and status != "already_running":
            self.notify.emit(i18n.t("launch.server_start_failed", port=port), "error")
            return False
        return True

    def stop_server(self) -> None:
        wm.stop_server()
        self.server_changed.emit()

    def set_lan_access(self, enabled: bool) -> None:
        self.update_settings(lan_access=enabled)
        if enabled:
            lan.token()
        if self.server_running():
            self.stop_server()
            self.start_server()
        self.server_changed.emit()

    def panel_urls(self) -> List[str]:
        return [lan.panel_url(address, self.port()) for address in lan.addresses()]

    def apply_chat(self) -> None:
        settings = self.settings()
        if settings.get("chat-enabled") and settings.get("twitch-channel"):
            twitch_chat.start(settings["twitch-channel"])
        else:
            twitch_chat.stop()
        self.chat_changed.emit()

    def sound_profiles(self) -> List[Dict[str, Any]]:
        return sm.list_sound_profiles()

    def image_profiles(self) -> List[Dict[str, Any]]:
        return sm.list_profiles()

    def _active_id(self, key: str) -> Optional[int]:
        try:
            return int(self.settings().get(key, 1))
        except (TypeError, ValueError):
            return None

    def active_sound_profile_id(self) -> Optional[int]:
        return self._active_id("active-sound-profile-id")

    def active_image_profile_id(self) -> Optional[int]:
        return self._active_id("active-image-profile-id")

    def active_sound_profile(self) -> Optional[Dict[str, Any]]:
        return lm.get_active_sound_profile()

    def active_image_profile(self) -> Optional[Dict[str, Any]]:
        return lm.get_active_image_profile()

    def set_active_sound_profile(self, profile_id: int) -> None:
        lm.activate_sound_profile(profile_id)
        self._active_ids = self._read_active_ids()
        self.profiles_changed.emit()

    def set_active_image_profile(self, profile_id: int) -> None:
        lm.activate_image_profile(profile_id)
        self._active_ids = self._read_active_ids()
        self.profiles_changed.emit()
        self.avatar_changed.emit()

    def avatar_params(self, slot_id: int = slots.MAIN) -> List[Dict[str, Any]]:
        """Params of a slot's Studio avatar with their current values."""
        return service_for(slot_id).params()

    def fire_param(self, key: str, slot_id: int = slots.MAIN) -> None:
        if service_for(slot_id).fire(key):
            self._poll()

    def set_param(self, key: str, value: Any) -> None:
        if avatar_service.set_param(key, value):
            self._poll()

    def play_sequence(self, key: str) -> None:
        if avatar_service.play_sequence(key):
            self._poll()

    def restart_microphone(self) -> None:
        profile = self.active_sound_profile()
        if profile:
            lm.apply_sound_profile(profile)
        self._poll()

    def set_language(self, lang: str) -> None:
        if lang == i18n.get_language():
            return
        i18n.set_language(lang)
        self.language_changed.emit()
