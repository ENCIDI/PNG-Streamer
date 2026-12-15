"""One event shape for every source (Twitch, YouTube, keys, the panel, the API, plugins)."""
import itertools
import time
from typing import Any, Dict, Iterable, Optional

ROLES = ("broadcaster", "mods", "vip", "subs")

_counter = itertools.count(1)


def make_user(user_id: str = "", login: str = "", name: str = "", color: str = "",
              roles: Iterable[str] = ()) -> Dict[str, Any]:
    login = (login or name or "").strip().lower()
    return {"id": str(user_id or ""), "login": login, "name": name or login, "color": color or "",
            "roles": sorted({r for r in roles if r in ROLES})}


def make_event(source: str, type_: str, user: Optional[Dict[str, Any]] = None, text: Optional[str] = None,
               amount: Optional[float] = None, currency: Optional[str] = None,
               data: Optional[Dict[str, Any]] = None, test: bool = False) -> Dict[str, Any]:
    return {
        "id": f"evt_{int(time.time() * 1000):x}_{next(_counter)}",
        "time": time.time(),
        "source": source,
        "type": type_,
        "user": user,
        "text": text,
        "amount": amount,
        "currency": currency,
        "data": dict(data or {}),
        "test": bool(test),
        "depth": 0,
    }


def brief(event: Dict[str, Any]) -> str:
    """What the log may keep: no message text, no viewer names."""
    parts = [event.get("source", "?"), event.get("type", "?")]
    if event.get("amount") is not None:
        parts.append(str(event["amount"]))
    if event.get("text"):
        parts.append(f"{len(event['text'])} chars")
    if event.get("test"):
        parts.append("test")
    return " ".join(parts)
