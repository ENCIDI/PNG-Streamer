"""Runs each slot's advanced avatar in a background thread at 60 fps.

The OBS widget, the control API, hotkeys and the in-app previews read frames
from here; the Studio editor runs its own AvatarRuntime on the unsaved doc.
`service` is slot 1 (the app's active profiles); service_for() gives the others."""
import copy
import json
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from app.modules import audio_manager as am, logging_manager as logm, logic_manager as lm
from app.studio import project as pj
from app.studio.bindings import bind
from app.studio.evaluator import AvatarRuntime
from app.studio.params import Inputs

_LOGGER = logm.get_logger(__name__)

FPS = 60
_KEYBOARD_SOURCES = ("keyboard", "keyboard.press")


class AvatarService:
    def __init__(self, slot_id: int = 1) -> None:
        self.slot_id = slot_id
        self._lock = threading.RLock()
        self._runtime: Optional[AvatarRuntime] = None
        self._avatar_id: Optional[str] = None
        self._revision: Any = None
        self._frame: Optional[Dict[str, Any]] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._mouse = (0.0, 0.0)
        self._held_keys: Dict[str, int] = {}
        self._keys_down: set = set()
        self.frame_revision = 0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f"avatar-{self.slot_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(1.0)
            self._thread = None

    def _loop(self) -> None:
        last = time.perf_counter()
        period = 1.0 / FPS
        while not self._stop.is_set():
            started = time.perf_counter()
            try:
                self._tick((started - last) * 1000.0)
            except Exception:
                _LOGGER.exception("Avatar frame failed")
            last = started
            self._stop.wait(max(0.0, period - (time.perf_counter() - started)))

    def _profile(self) -> Optional[Dict[str, Any]]:
        if self.slot_id == 1:
            return lm.get_active_image_profile()
        from app.modules import slots

        return slots.image_profile(self.slot_id)

    def _volume(self) -> float:
        if self.slot_id == 1:
            return am.get_current_volume()
        from app.modules import slots

        return slots.volume(self.slot_id)

    def _shared_mouse(self):
        """The app reports the mouse to the first avatar; the others follow the same mouse."""
        return self._mouse if self.slot_id == 1 else service._mouse

    def _active_avatar(self) -> Optional[str]:
        profile = self._profile()
        return profile.get("avatar") if lm.is_advanced(profile) else None

    def _tick(self, dt: float) -> None:
        profile = self._profile()
        avatar_id = profile.get("avatar") if lm.is_advanced(profile) else None
        with self._lock:
            if avatar_id is None:
                self._runtime = None
                self._avatar_id = None
                self._frame = None
                return
            revision = (pj.revision(avatar_id), json.dumps(profile.get("bindings") or {}, sort_keys=True))
            if avatar_id != self._avatar_id or revision != self._revision:
                doc = pj.load(avatar_id)
                doc = bind(doc, profile) if doc is not None else None
                if doc is None:
                    self._runtime = None
                    self._avatar_id = avatar_id
                    self._revision = revision
                    self._frame = None
                    return
                if avatar_id == self._avatar_id and self._runtime is not None:
                    self._runtime.load(doc)
                else:
                    self._runtime = AvatarRuntime(doc)
                self._avatar_id = avatar_id
                self._revision = revision
                self.frame_revision += 1
            runtime = self._runtime
            keyboard, presses = self._poll_keyboard(runtime)
            self._poll_held(runtime)
            frame = runtime.step(
                dt,
                Inputs(
                    volume=self._volume(),
                    keyboard=keyboard,
                    key_presses=presses,
                    mouse_x=self._shared_mouse()[0],
                    mouse_y=self._shared_mouse()[1],
                ),
            )
            frame.pop("world", None)
            frame.pop("frames", None)
            self._frame = frame

    def _poll_keyboard(self, runtime: AvatarRuntime):
        """Typing activity (Windows): any key down / new key presses. Only key
        states are read — which keys were pressed is never stored."""
        if sys.platform != "win32" or not any(p["source"] in _KEYBOARD_SOURCES for p in runtime.doc["params"]):
            return False, 0
        import ctypes

        state = ctypes.windll.user32.GetAsyncKeyState
        down = {vk for vk in range(0x08, 0xFF) if vk not in (0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5) and state(vk) & 0x8000}
        presses = len(down - self._keys_down)
        self._keys_down = down
        return bool(down), presses

    def _poll_held(self, runtime: AvatarRuntime) -> None:
        if sys.platform != "win32" or not self._held_keys:
            return
        import ctypes

        state = ctypes.windll.user32.GetAsyncKeyState
        for pid, vk in self._held_keys.items():
            runtime.params.set_held(pid, bool(state(vk) & 0x8000))

    def frame(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._frame) if self._frame is not None else None

    def avatar_id(self) -> Optional[str]:
        with self._lock:
            return self._avatar_id

    def doc(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._runtime.doc) if self._runtime else None

    def debug(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._runtime.debug() if self._runtime else None

    def _with_runtime(self, action) -> bool:
        with self._lock:
            if self._runtime is None:
                avatar_id = self._active_avatar()
                if avatar_id is None:
                    return False
                self._tick(0.0)
            if self._runtime is None:
                return False
            result = bool(action(self._runtime))
        if result:
            lm.notify_changed()
        return result

    def fire(self, key: str) -> bool:
        return self._with_runtime(lambda r: r.fire(key))

    def set_param(self, key: str, value: Any) -> bool:
        return self._with_runtime(lambda r: r.set_param(key, value))

    def play_sequence(self, key: str) -> bool:
        return self._with_runtime(lambda r: r.play_sequence(key))

    def set_mouse(self, x: float, y: float) -> None:
        self._mouse = (max(-1.0, min(1.0, x)), max(-1.0, min(1.0, y)))

    def set_held_keys(self, keys: Dict[str, int]) -> None:
        self._held_keys = dict(keys)

    def params(self) -> List[Dict[str, Any]]:
        with self._lock:
            if self._runtime is None:
                return []
            values = self._runtime.params.snapshot()
            return [{**p, "value": values.get(p["id"])} for p in self._runtime.doc["params"]]


service = AvatarService(1)
_others: Dict[int, AvatarService] = {}
_others_lock = threading.Lock()


def service_for(slot_id: Any) -> AvatarService:
    """The running avatar of a slot (started on first use)."""
    try:
        slot_id = int(slot_id)
    except (TypeError, ValueError):
        slot_id = 1
    if slot_id == 1:
        return service
    with _others_lock:
        found = _others.get(slot_id)
        if found is None:
            found = _others[slot_id] = AvatarService(slot_id)
            if service._thread is not None:
                found.start()
        return found


def sync_slots(enabled: List[int]) -> None:
    """Run the avatars of these slots, stop the rest (slot 1 is always the main service)."""
    with _others_lock:
        for slot_id in list(_others):
            if slot_id not in enabled:
                _others.pop(slot_id).stop()
    if service._thread is not None:
        for slot_id in enabled:
            if slot_id != 1:
                service_for(slot_id).start()


def stop_all() -> None:
    service.stop()
    with _others_lock:
        for other in _others.values():
            other.stop()
        _others.clear()
