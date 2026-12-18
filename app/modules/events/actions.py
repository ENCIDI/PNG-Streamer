"""What events can make happen. One registry for the event canvas, plugins and the API."""
import threading
from typing import Any, Callable, Dict, List, Optional

from app.modules import logging_manager as logm

_LOGGER = logm.get_logger(__name__)

Handler = Callable[[Dict[str, Any], Optional[Dict[str, Any]]], bool]


class ActionRegistry:
    def __init__(self) -> None:
        self._handlers: Dict[str, Handler] = {}
        self._lock = threading.Lock()

    def register(self, name: str, handler: Handler) -> None:
        with self._lock:
            self._handlers[name] = handler

    def unregister(self, name: str) -> None:
        with self._lock:
            self._handlers.pop(name, None)

    def names(self) -> List[str]:
        with self._lock:
            return sorted(self._handlers)

    def run(self, name: str, props: Optional[Dict[str, Any]] = None, event: Optional[Dict[str, Any]] = None) -> bool:
        with self._lock:
            handler = self._handlers.get(name)
        if handler is None:
            _LOGGER.warning("Unknown action: %s", name)
            return False
        try:
            return bool(handler(dict(props or {}), event))
        except Exception:
            _LOGGER.exception("Action %s failed", name)
            return False


actions = ActionRegistry()


def _avatar(props: Dict[str, Any]):
    from app.modules.studio_bridge import service_for

    return service_for(props.get("slot") or 1)


def _avatar_fire(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    return _avatar(props).fire(str(props.get("param", "")))


def _avatar_set(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    return _avatar(props).set_param(str(props.get("param", "")), props.get("value"))


def _avatar_sequence(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    return _avatar(props).play_sequence(str(props.get("sequence", "")))


def _profile_image(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    from app.modules import logic_manager as lm, slots

    profile = lm.find_image_profile(str(props.get("profile", "")))
    return profile is not None and slots.set_profiles(props.get("slot") or 1, image=profile["id"])


def _profile_sound(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    from app.modules import slots, storage_manager as sm

    key = str(props.get("profile", "")).strip()
    profiles = sm.list_sound_profiles()
    profile = next((p for p in profiles if str(p.get("id")) == key), None) or next(
        (p for p in profiles if str(p.get("name", "")).casefold() == key.casefold()), None)
    if profile is None:
        return False
    return slots.set_profiles(props.get("slot") or 1, sound=profile["id"])


def _publish(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    from app.modules.events.bus import bus
    from app.modules.events.event import make_event

    name = str(props.get("name", "")).strip()
    if not name:
        return False
    data = props.get("data") if isinstance(props.get("data"), dict) else {}
    return bus.publish(make_event("events", f"custom.{name}", data=data), parent=event)


for _name, _handler in (("avatar.fire", _avatar_fire), ("avatar.set", _avatar_set),
                        ("avatar.sequence", _avatar_sequence), ("profile.image", _profile_image),
                        ("profile.sound", _profile_sound), ("event.publish", _publish)):
    actions.register(_name, _handler)
