"""Twitch chat as a trigger for scene inputs.

Twitch events arrive from the event bus (chat commands, cheers, subs, gifts,
raids). Each input of the active profile whose binding source is "chat" says
which events fire it, who may fire it, and how often (cooldowns in seconds):

    binding["chat"] = {"event": "command" | "bits" | "sub" | "gift" | "raid",
                       "command": "!tomato", "minimum": 0,
                       "who": "all" | "subs" | "vip" | "mods",
                       "cooldown": 10, "user_cooldown": 30}

A trigger input fires; a toggle flips. Every fired event goes into a short
log that the Chat screen shows."""
import collections
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional

from app.modules import logging_manager as logm
from app.modules.events.bus import bus

_LOGGER = logm.get_logger(__name__)

EVENTS = ("command", "bits", "sub", "gift", "raid")
WHO = ("all", "subs", "vip", "mods")
CHAT_DEFAULTS: Dict[str, Any] = {"event": "command", "command": "", "minimum": 0, "who": "all",
                                 "cooldown": 10, "user_cooldown": 30}


def normalize_chat(stored: Any) -> Dict[str, Any]:
    chat = dict(CHAT_DEFAULTS)
    if isinstance(stored, dict):
        chat.update({k: v for k, v in stored.items() if k in CHAT_DEFAULTS})
    if chat["event"] not in EVENTS:
        chat["event"] = "command"
    if chat["who"] not in WHO:
        chat["who"] = "all"
    command = str(chat["command"] or "").strip().split(" ")[0].lower()
    chat["command"] = ("!" + command.lstrip("!")) if command.strip("!") else ""
    for key in ("minimum", "cooldown", "user_cooldown"):
        try:
            chat[key] = max(0, int(float(chat[key])))
        except (TypeError, ValueError):
            chat[key] = CHAT_DEFAULTS[key]
    return chat


_LEGACY = {"chat.command": "command", "cheer": "bits", "sub": "sub", "resub": "sub", "gift": "gift", "raid": "raid"}
BUS_TYPES = tuple(_LEGACY)


def from_bus(event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A bus event -> the shape the trigger rules below work with, or None."""
    kind = _LEGACY.get(event.get("type", ""))
    if kind is None:
        return None
    user = event.get("user") or {}
    legacy = {"user": user.get("login", ""), "name": user.get("name") or user.get("login", ""),
              "roles": set(user.get("roles") or ()), "time": event.get("time", time.time()), "event": kind}
    if kind == "command":
        data = event.get("data") or {}
        return {**legacy, "command": data.get("command", ""), "argument": data.get("argument", ""),
                "text": event.get("text") or ""}
    legacy["amount"] = int(event.get("amount") or 0)
    if kind == "bits":
        legacy["text"] = event.get("text") or ""
    return legacy


def event_from(parsed: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A chat line (see twitch_chat.parse_line) -> a trigger event, or None. Bits win over a command."""
    from app.modules.events.twitch_irc import events_from

    found = {e["type"]: e for e in events_from(parsed)}
    for kind in ("cheer", "chat.command", "sub", "resub", "gift", "raid"):
        if kind in found:
            return from_bus(found[kind])
    return None


def matches(chat: Dict[str, Any], event: Dict[str, Any]) -> bool:
    chat = normalize_chat(chat)
    if event["event"] != chat["event"]:
        return False
    if chat["event"] == "command" and event.get("command") != chat["command"]:
        return False
    if chat["event"] in ("bits", "gift", "raid", "sub") and int(event.get("amount", 0)) < chat["minimum"]:
        return False
    if chat["who"] != "all" and chat["who"] not in event.get("roles", set()):
        return False
    return True


class ChatTriggers:
    def __init__(self) -> None:
        self.log: Deque[Dict[str, Any]] = collections.deque(maxlen=50)
        self._last: Dict[str, float] = {}
        self._last_user: Dict[tuple, float] = {}
        self._lock = threading.Lock()
        self._listeners: List[Callable[[], None]] = []
        self.revision = 0

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        self.revision += 1
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                _LOGGER.exception("Chat trigger listener failed")

    def bound_inputs(self) -> List[Dict[str, Any]]:
        from app.modules import logic_manager as lm
        from app.studio.bindings import bound_params

        return [p for p in bound_params(lm.get_active_image_profile()) if p.get("source") == "chat"]

    def handle(self, event: Dict[str, Any], fire: Optional[Callable[[str], bool]] = None, test: bool = False) -> List[str]:
        """Fire every input this event matches; returns the fired input ids."""
        if fire is None:
            from app.studio.service import service

            fire = service.fire
        fired: List[str] = []
        if not event:
            return fired
        now = time.monotonic()
        for param in self.bound_inputs():
            chat = normalize_chat(param.get("chat"))
            if not matches(chat, event):
                continue
            with self._lock:
                key, user_key = param["id"], (param["id"], event.get("user"))
                cooled = now - self._last.get(key, -1e9) >= chat["cooldown"]
                user_cooled = now - self._last_user.get(user_key, -1e9) >= chat["user_cooldown"]
                blocked = None if cooled and user_cooled else ("cooldown" if not cooled else "user_cooldown")
                if blocked is None:
                    self._last[key] = now
                    self._last_user[user_key] = now
            done = blocked is None and fire(param["id"])
            if done:
                fired.append(param["id"])
            self.log.appendleft({
                "time": time.time(), "name": event.get("name") or event.get("user") or "?",
                "event": event["event"], "detail": event.get("command") or event.get("amount") or "",
                "input": param.get("name") or param["id"], "fired": bool(done), "blocked": blocked, "test": test,
            })
        if fired or any(entry["blocked"] for entry in list(self.log)[:3]):
            self._changed()
        return fired

    def simulate(self, text: str, roles: Optional[set] = None, name: str = "test") -> List[str]:
        """The "try without chat" box: a chat line from a pretend viewer."""
        from app.modules.twitch_chat import parse_line

        tags = "@display-name=%s;badges=%s" % (name, ",".join(f"{r}/1" for r in sorted(roles or ())))
        line = f"{tags} :{name.lower()}!{name.lower()}@x PRIVMSG #test :{text}"
        event = event_from(parse_line(line))
        if event is None:
            return []
        return self.handle(event, test=True)


triggers = ChatTriggers()



def _on_bus(event: Dict[str, Any]) -> None:
    if event.get("source") != "twitch" or event.get("test"):
        return
    if event.get("type") == "chat.command" and (event.get("data") or {}).get("bits"):
        return
    if event.get("type") == "sub" and (event.get("data") or {}).get("gifted"):
        return
    legacy = from_bus(event)
    if legacy is not None:
        triggers.handle(legacy)


bus.subscribe(_on_bus, BUS_TYPES)
