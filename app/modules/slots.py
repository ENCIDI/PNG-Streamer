"""Avatars on stream at the same time. Each slot pairs an image profile with a sound
profile and has its own OBS address (/widget/<id>).

Slot 1 always exists; its profiles are the app's active profiles
("active-image-profile-id" / "active-sound-profile-id"). Other slots live in the
"slots" setting: [{"id", "name", "enabled", "image-profile", "sound-profile"}]."""
import threading
from typing import Any, Dict, List, Optional

from app.modules import audio_manager as am, logging_manager as logm, storage_manager as sm

_LOGGER = logm.get_logger(__name__)

MAX_SLOTS = 8
MAIN = 1


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _stored() -> List[Dict[str, Any]]:
    raw = sm.load_settings()["settings"].get("slots")
    found: List[Dict[str, Any]] = []
    seen = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        slot_id = _int(item.get("id"), 0)
        if slot_id < 1 or slot_id in seen or len(found) >= MAX_SLOTS:
            continue
        seen.add(slot_id)
        found.append({"id": slot_id, "name": str(item.get("name") or ""), "enabled": bool(item.get("enabled", True)),
                      "image-profile": _int(item.get("image-profile"), 1),
                      "sound-profile": _int(item.get("sound-profile"), 1)})
    return found


def list_slots() -> List[Dict[str, Any]]:
    settings = sm.load_settings()["settings"]
    stored = {slot["id"]: slot for slot in _stored()}
    main = stored.pop(MAIN, {"name": "", "enabled": True})
    first = {"id": MAIN, "name": main.get("name", ""), "enabled": True,
             "image-profile": _int(settings.get("active-image-profile-id"), 1),
             "sound-profile": _int(settings.get("active-sound-profile-id"), 1)}
    return [first] + sorted(stored.values(), key=lambda s: s["id"])


def get(slot_id: Any) -> Optional[Dict[str, Any]]:
    wanted = _int(slot_id, 0)
    return next((s for s in list_slots() if s["id"] == wanted), None)


def ids(enabled_only: bool = True) -> List[int]:
    return [s["id"] for s in list_slots() if s["enabled"] or not enabled_only]


def image_profile(slot_id: Any = MAIN) -> Optional[Dict[str, Any]]:
    slot = get(slot_id)
    return sm.get_profile_by_id(slot["image-profile"]) if slot else None


def sound_profile(slot_id: Any = MAIN) -> Optional[Dict[str, Any]]:
    slot = get(slot_id)
    return sm.get_sound_profile_by_id(slot["sound-profile"]) if slot else None


def _save(slots: List[Dict[str, Any]]) -> None:
    sm.update_settings({"slots": [s for s in slots if s["id"] != MAIN] + [
        {k: v for k, v in s.items() if k in ("id", "name")} for s in slots if s["id"] == MAIN]})


def _publish(kind: str, slot_id: int, profile_id: int) -> None:
    from app.modules.events.bus import bus
    from app.modules.events.event import make_event

    bus.publish(make_event("app", "profile.changed", data={"kind": kind, "profile": profile_id, "slot": slot_id}))


def set_profiles(slot_id: Any, image: Optional[int] = None, sound: Optional[int] = None) -> bool:
    from app.modules import logic_manager as lm

    slot_id = _int(slot_id, 0)
    if slot_id == MAIN:
        if image is not None and not lm.activate_image_profile(image):
            return False
        if sound is not None:
            if sm.get_sound_profile_by_id(sound) is None:
                return False
            lm.activate_sound_profile(sound)
        return True
    slots = _stored()
    slot = next((s for s in slots if s["id"] == slot_id), None)
    if slot is None:
        return False
    if image is not None:
        if sm.get_profile_by_id(image) is None:
            return False
        changed_image = slot["image-profile"] != image
        slot["image-profile"] = image
    else:
        changed_image = False
    if sound is not None:
        if sm.get_sound_profile_by_id(sound) is None:
            return False
        changed_sound = slot["sound-profile"] != sound
        slot["sound-profile"] = sound
    else:
        changed_sound = False
    _save(slots)
    lm.notify_changed()
    if changed_image:
        _publish("image", slot_id, image)
    if changed_sound:
        _publish("sound", slot_id, sound)
    return True


def sync() -> None:
    """Run exactly the avatars of the enabled slots."""
    from app.modules import logic_manager as lm
    from app.modules.studio_bridge import sync_slots

    sync_slots(ids())
    lm.notify_changed()


def add(name: str = "", image: Optional[int] = None, sound: Optional[int] = None) -> Optional[Dict[str, Any]]:
    current = list_slots()
    if len(current) >= MAX_SLOTS:
        return None
    first = current[0]
    taken = {s["id"] for s in current}
    slot = {"id": next(i for i in range(2, MAX_SLOTS + 2) if i not in taken), "name": name, "enabled": True,
            "image-profile": image if image is not None else first["image-profile"],
            "sound-profile": sound if sound is not None else first["sound-profile"]}
    _save(_stored() + [slot])
    sync()
    return slot


def remove(slot_id: Any) -> bool:
    slot_id = _int(slot_id, 0)
    if slot_id == MAIN:
        return False
    slots = _stored()
    kept = [s for s in slots if s["id"] != slot_id]
    if len(kept) == len(slots):
        return False
    _save(kept)
    sync()
    return True


def update(slot_id: Any, name: Optional[str] = None, enabled: Optional[bool] = None) -> bool:
    slot_id = _int(slot_id, 0)
    slots = _stored()
    slot = next((s for s in slots if s["id"] == slot_id), None)
    if slot is None:
        if slot_id != MAIN:
            return False
        slot = {"id": MAIN, "name": ""}
        slots.append(slot)
    if name is not None:
        slot["name"] = str(name)[:40]
    if enabled is not None and slot_id != MAIN:
        slot["enabled"] = bool(enabled)
    _save(slots)
    sync()
    return True


class SlotAudio:
    """One sound source per sound profile in use. The first slot's profile uses the
    app's main source; slots sharing a profile share its source."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sources: Dict[int, am.AudioSource] = {}
        self._specs: Dict[int, Any] = {}
        self._revision: Any = None

    def _reconcile(self) -> None:
        revision = (sm.data_revision(), sm.sound_revision())
        if revision == self._revision:
            return
        self._revision = revision
        slots = list_slots()
        main_profile = slots[0]["sound-profile"]
        wanted = {s["sound-profile"] for s in slots[1:] if s["enabled"]} - {main_profile}
        for profile_id in list(self._sources):
            if profile_id not in wanted:
                self._sources.pop(profile_id).stop()
                self._specs.pop(profile_id, None)
        for profile_id in wanted:
            profile = sm.get_sound_profile_by_id(profile_id)
            if profile is None:
                continue
            spec = (am.source_spec(profile), tuple(sorted((k, str(v)) for k, v in profile.items())))
            source = self._sources.get(profile_id)
            if source is None:
                source = self._sources[profile_id] = am.AudioSource(f"profile-{profile_id}")
            if self._specs.get(profile_id) != spec:
                source.configure(profile)
                source.start(*am.source_spec(profile))
                self._specs[profile_id] = spec

    def source(self, slot_id: Any) -> am.AudioSource:
        with self._lock:
            try:
                self._reconcile()
            except Exception:
                _LOGGER.exception("Updating slot sound sources failed")
            slot = get(slot_id)
            if slot is None or slot["id"] == MAIN:
                return am.main
            main_profile = list_slots()[0]["sound-profile"]
            if slot["sound-profile"] == main_profile:
                return am.main
            return self._sources.get(slot["sound-profile"], am.main)

    def stop(self) -> None:
        with self._lock:
            for source in self._sources.values():
                source.stop()
            self._sources.clear()
            self._specs.clear()
            self._revision = None


audio = SlotAudio()


def volume(slot_id: Any = MAIN) -> float:
    if _int(slot_id, MAIN) == MAIN:
        return am.get_current_volume()
    return audio.source(slot_id).volume()
