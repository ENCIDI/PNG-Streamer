"""Twitch chat as a trigger for scene inputs.

Events come from the anonymous chat connection (twitch_chat): messages
(commands like !tomato, cheers with bits) and USERNOTICEs (subs, resubs, gift
subs, raids). Each input of the active profile whose binding source is "chat"
says which events fire it, who may fire it, and how often:

    binding["chat"] = {"event": "command" | "bits" | "sub" | "gift" | "raid",
                       "command": "!tomato", "minimum": 0,
                       "who": "all" | "subs" | "vip" | "mods",
                       "cooldown": 10, "user_cooldown": 30}   # seconds

A trigger input fires; a toggle flips. Every fired event goes into a short
log that the Chat screen shows."""
import collections
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional

from app.modules import logging_manager as logm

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


# --- events from chat lines -----------------------------------------------------------------
def _roles(tags: Dict[str, str]) -> set:
    badges = {b.split("/", 1)[0] for b in (tags.get("badges") or "").split(",") if b}
    roles = set()
    if "broadcaster" in badges:
        roles |= {"broadcaster", "mods", "vip", "subs"}
    if tags.get("mod") == "1" or "moderator" in badges:
        roles |= {"mods", "vip"}
    if tags.get("vip") == "1" or "vip" in badges:
        roles.add("vip")
    if tags.get("subscriber") == "1" or "subscriber" in badges or "founder" in badges:
        roles.add("subs")
    return roles


def event_from(parsed: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A chat line (see twitch_chat.parse_line) -> an event, or None."""
    tags = parsed["tags"]
    login = (tags.get("login") or parsed["prefix"].split("!", 1)[0] or "").lower()
    name = tags.get("display-name") or login
    base = {"user": login, "name": name, "roles": _roles(tags), "time": time.time()}
    if parsed["command"] == "PRIVMSG":
        text = parsed["trailing"]
        if text.startswith("\x01ACTION ") and text.endswith("\x01"):
            text = text[8:-1]
        bits = int(tags.get("bits") or 0) if str(tags.get("bits") or "0").isdigit() else 0
        if bits:
            return {**base, "event": "bits", "amount": bits, "text": text}
        words = text.strip().split(" ", 1)
        if words and words[0].startswith("!") and len(words[0]) > 1:
            return {**base, "event": "command", "command": words[0].lower(),
                    "argument": words[1].strip() if len(words) > 1 else "", "text": text}
        return None
    if parsed["command"] == "USERNOTICE":
        kind = tags.get("msg-id", "")
        if kind in ("sub", "resub"):
            return {**base, "event": "sub", "amount": int(tags.get("msg-param-cumulative-months") or 1)}
        if kind in ("subgift", "submysterygift", "anonsubgift", "anonsubmysterygift"):
            count = tags.get("msg-param-mass-gift-count") or "1"
            return {**base, "event": "gift", "amount": int(count) if count.isdigit() else 1}
        if kind == "raid":
            viewers = tags.get("msg-param-viewerCount") or "0"
            return {**base, "event": "raid", "name": tags.get("msg-param-displayName") or name,
                    "amount": int(viewers) if viewers.isdigit() else 0}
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


# --- firing ----------------------------------------------------------------------------------
class ChatTriggers:
    def __init__(self) -> None:
        self.log: Deque[Dict[str, Any]] = collections.deque(maxlen=50)
        self._last: Dict[str, float] = {}               # input -> when it last fired
        self._last_user: Dict[tuple, float] = {}        # (input, user) -> when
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
