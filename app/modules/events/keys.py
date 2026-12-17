"""Keys for the event canvas: a low-level keyboard hook on Windows that publishes
key.down events while some key trigger needs it, and the random key that changes.

Only whether a wanted key went down is used; what is typed is never stored.
Linux has no portable global keyboard access (Wayland forbids it), so key triggers
there are fed only by /api/event and the web panel."""
import random
import string
import sys
import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.modules import logging_manager as logm

_LOGGER = logm.get_logger(__name__)

SUPPORTED = sys.platform == "win32"
POOLS = {
    "letters": list(string.ascii_uppercase),
    "digits": list(string.digits),
    "function": [f"F{i}" for i in range(1, 13)],
}

_hook: Optional["_Hook"] = None
_lock = threading.Lock()


_NAMED = {
    0x20: "Space", 0x0D: "Enter", 0x1B: "Esc", 0x09: "Tab", 0x08: "Backspace", 0x25: "Left", 0x26: "Up",
    0x27: "Right", 0x28: "Down", 0x2D: "Insert", 0x2E: "Delete", 0x24: "Home", 0x23: "End", 0x21: "PageUp",
    0x22: "PageDown", 0x10: "Shift", 0xA0: "Shift", 0xA1: "Shift", 0x11: "Ctrl", 0xA2: "Ctrl", 0xA3: "Ctrl",
    0x12: "Alt", 0xA4: "Alt", 0xA5: "Alt", 0x14: "CapsLock", 0x5B: "Win", 0x5C: "Win", 0x5D: "Menu",
    0x90: "NumLock", 0x91: "ScrollLock", 0x2C: "PrintScreen", 0x13: "Pause", 0x6A: "Num*", 0x6B: "Num+",
    0x6D: "Num-", 0x6E: "Num.", 0x6F: "Num/", 0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}


def key_name(vk: int) -> str:
    if 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    if 0x60 <= vk <= 0x69:
        return f"Num{vk - 0x60}"
    return _NAMED.get(vk, f"VK{vk}")


def _known_names() -> Dict[str, str]:
    names = {key_name(vk) for vk in range(1, 256)}
    return {name.casefold(): name for name in names if not name.startswith("VK")}


KNOWN = _known_names()
ALIASES = {"return": "Enter", "del": "Delete", "ins": "Insert", "pgup": "PageUp", "pgdown": "PageDown",
           "caps lock": "CapsLock", "num lock": "NumLock", "scroll lock": "ScrollLock", "print": "PrintScreen",
           "escape": "Esc", "meta": "Win", "control": "Ctrl"}


def canonical(name: str) -> str:
    """The spelling the keyboard hook uses for a key, whatever the case it was typed in."""
    name = str(name or "").strip()
    found = KNOWN.get(name.casefold()) or ALIASES.get(name.casefold())
    return found or (name.upper() if len(name) == 1 else name)


MODIFIERS = ("Ctrl", "Alt")


def parse(text: Any) -> Tuple[str, str]:
    """("Ctrl", "Q") for "ctrl+q"; the only combinations are one of Ctrl or Alt with one key."""
    text = str(text or "").strip()
    for modifier in MODIFIERS:
        prefix = modifier.casefold() + "+"
        if text.casefold().startswith(prefix) and len(text) > len(prefix):
            return modifier, canonical(text[len(prefix):])
    return "", canonical(text)


def combine(modifier: str, name: str) -> str:
    return f"{modifier}+{name}" if modifier and name not in ("Ctrl", "Alt", "Shift", "Win") else name


def canonical_combo(text: Any) -> str:
    return combine(*parse(text))


def pressed_modifier(held: Iterable[str]) -> str:
    """What the key being pressed counts as having been pressed with."""
    held = set(held)
    if "Ctrl" in held and "Alt" in held:
        return "Ctrl+Alt"
    return "Ctrl" if "Ctrl" in held else "Alt" if "Alt" in held else ""


def same_key(wanted: Any, pressed: Any, held: str) -> bool:
    modifier, name = parse(wanted)
    return name.casefold() == str(pressed or "").casefold() and modifier == (held or "")


def split_keys(text: Any) -> List[str]:
    found: List[str] = []
    for part in str(text or "").split():
        part = part.rstrip(",") if len(part) > 1 else part
        combo = canonical_combo(part)
        if part and combo not in found:
            found.append(combo)
    return found


def pool_of(props: Dict[str, Any]) -> List[str]:
    if props.get("pool") == "custom":
        return split_keys(props.get("custom")) or POOLS["letters"]
    return POOLS.get(props.get("pool") or "letters", POOLS["letters"])


def _new_key(props: Dict[str, Any], previous: Optional[str]) -> str:
    """The next key to hit; with combinations on, one of Ctrl or Alt may come with it."""
    pool = pool_of(props)
    for _ in range(20):
        name = random.choice(pool)
        if props.get("combos") and parse(name)[0] == "":
            name = combine(random.choice(("",) + MODIFIERS), name)
        if name != previous:
            return name
    return name


def _announce(node: Dict[str, Any], key: str) -> None:
    from app.modules.events.bus import bus
    from app.modules.events.event import make_event

    bus.publish(make_event("keyboard", "key.random", data={"node": node["id"], "key": key}))


def state_of(node: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    keys = state.setdefault("keys", {})
    found = keys.get(node["id"])
    if found is None:
        found = keys[node["id"]] = {"current": None, "changed": 0.0}
    return found


def tick(node: Dict[str, Any], state: Dict[str, Any], now: float) -> None:
    props = node["props"]
    if props.get("mode") != "random":
        return
    mine = state_of(node, state)
    period = max(1.0, float(props.get("seconds") or 10))
    if mine["current"] is None or (props.get("change") == "time" and now - mine["changed"] >= period):
        mine["current"] = _new_key(props, mine["current"])
        mine["changed"] = now
        _announce(node, mine["current"])


def pressed(node: Dict[str, Any], state: Dict[str, Any]) -> None:
    """After a random key was hit: a new key when it changes on every press."""
    props = node["props"]
    if props.get("mode") == "random" and props.get("change", "press") == "press":
        import time

        mine = state_of(node, state)
        mine["current"] = _new_key(props, mine["current"])
        mine["changed"] = time.monotonic()
        _announce(node, mine["current"])


def configure(key_nodes: List[Dict[str, Any]]) -> None:
    """Hook the keyboard only while some key trigger exists."""
    global _hook
    with _lock:
        if key_nodes and SUPPORTED and _hook is None:
            _hook = _Hook()
            _hook.start()
        elif not key_nodes and _hook is not None:
            _hook.stop()
            _hook = None


def stop() -> None:
    configure([])


class _Hook(threading.Thread):
    def __init__(self) -> None:
        super().__init__(name="event-keys", daemon=True)
        self._thread_id = 0
        self._ready = threading.Event()

    def run(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        down: set = set()

        @proc_type
        def proc(code, wparam, lparam):
            if code == 0:
                info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = info.vkCode
                if wparam in (0x0100, 0x0104):
                    if vk not in down:
                        down.add(vk)
                        name = key_name(vk)
                        held = {key_name(other) for other in down if key_name(other) in MODIFIERS}
                        _publish(name, "" if name in MODIFIERS else pressed_modifier(held))
                elif wparam in (0x0101, 0x0105):
                    down.discard(vk)
            return user32.CallNextHookEx(None, code, wparam, lparam)

        self._thread_id = kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(13, proc, None, 0)
        self._ready.set()
        if not hook:
            _LOGGER.warning("Keyboard hook for key triggers could not be set")
            return
        _LOGGER.info("Keyboard hook for key triggers on")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        user32.UnhookWindowsHookEx(hook)
        _LOGGER.info("Keyboard hook for key triggers off")

    def stop(self) -> None:
        import ctypes

        self._ready.wait(2)
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
        self.join(2)


def _publish(key: str, modifier: str = "") -> None:
    from app.modules.events.bus import bus
    from app.modules.events.event import make_event

    bus.publish(make_event("keyboard", "key.down", data={"key": key, "mods": modifier}))
