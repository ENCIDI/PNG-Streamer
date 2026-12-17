"""Twitch events over the EventSub WebSocket: follows, subs, gifts, bits, raids,
channel point rewards, hype trains, polls, predictions, stream online/offline.

After the welcome message every subscription has to be made within 10 seconds.
Keepalives come every few seconds; when they stop the connection is dead and is
opened again (events missed meanwhile are not replayed by Twitch). A reconnect
message names a new address: connect there, then close the old socket."""
import collections
import json
import threading
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from app.modules import logging_manager as logm
from app.modules.events.event import make_event, make_user
from app.modules.twitch import helix
from app.modules.twitch.auth import AuthError

_LOGGER = logm.get_logger(__name__)

WS_URL = "wss://eventsub.wss.twitch.tv/ws"
KEEPALIVE = 30

SUBSCRIPTIONS: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("channel.follow", "2", ("broadcaster_user_id", "moderator_user_id")),
    ("channel.subscribe", "1", ("broadcaster_user_id",)),
    ("channel.subscription.message", "1", ("broadcaster_user_id",)),
    ("channel.subscription.gift", "1", ("broadcaster_user_id",)),
    ("channel.cheer", "1", ("broadcaster_user_id",)),
    ("channel.raid", "1", ("to_broadcaster_user_id",)),
    ("channel.channel_points_custom_reward_redemption.add", "1", ("broadcaster_user_id",)),
    ("channel.hype_train.begin", "2", ("broadcaster_user_id",)),
    ("channel.hype_train.end", "2", ("broadcaster_user_id",)),
    ("channel.poll.begin", "1", ("broadcaster_user_id",)),
    ("channel.poll.end", "1", ("broadcaster_user_id",)),
    ("channel.prediction.begin", "1", ("broadcaster_user_id",)),
    ("channel.prediction.end", "1", ("broadcaster_user_id",)),
    ("channel.ban", "1", ("broadcaster_user_id",)),
    ("stream.online", "1", ("broadcaster_user_id",)),
    ("stream.offline", "1", ("broadcaster_user_id",)),
]
IRC_TYPES = ("sub", "resub", "gift", "cheer", "raid")


def _user(event: Dict[str, Any], prefix: str = "user") -> Optional[Dict[str, Any]]:
    if event.get("is_anonymous"):
        return make_user(name="Anonymous")
    login = event.get(f"{prefix}_login")
    if not login:
        return None
    return make_user(event.get(f"{prefix}_id", ""), login, event.get(f"{prefix}_name") or login)


def _seconds_between(start: Any, end: Any) -> int:
    try:
        from datetime import datetime

        def moment(value: str) -> float:
            return datetime.fromisoformat(value.split(".")[0].rstrip("Z") + "+00:00").timestamp()

        return max(0, round(moment(str(end)) - moment(str(start))))
    except ValueError:
        return 0


def to_bus(kind: str, event: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """An EventSub notification -> a bus event (the same shape YouTube will use)."""
    source = "twitch"
    if kind == "channel.follow":
        return make_event(source, "follow", _user(event))
    if kind == "channel.subscribe":
        return make_event(source, "sub", _user(event), amount=1,
                          data={"tier": event.get("tier", ""), "months": 1, "gifted": bool(event.get("is_gift"))})
    if kind == "channel.subscription.message":
        message = (event.get("message") or {}).get("text") or None
        months = int(event.get("cumulative_months") or 1)
        return make_event(source, "resub", _user(event), message, amount=months,
                          data={"tier": event.get("tier", ""), "months": months,
                                "streak": event.get("streak_months")})
    if kind == "channel.subscription.gift":
        total = int(event.get("total") or 1)
        return make_event(source, "gift", _user(event), amount=total, data={
            "tier": event.get("tier", ""), "anonymous": bool(event.get("is_anonymous")), "mass": total > 1,
            "part_of_mass": False, "recipient": "", "cumulative": event.get("cumulative_total")})
    if kind == "channel.cheer":
        return make_event(source, "cheer", _user(event), event.get("message") or None,
                          amount=int(event.get("bits") or 0), currency="bits")
    if kind == "channel.raid":
        return make_event(source, "raid", _user(event, "from_broadcaster_user"), amount=int(event.get("viewers") or 0))
    if kind == "channel.channel_points_custom_reward_redemption.add":
        reward = event.get("reward") or {}
        return make_event(source, "reward", _user(event), event.get("user_input") or None,
                          amount=int(reward.get("cost") or 0), currency="points", data={
                              "reward_id": reward.get("id", ""), "reward": reward.get("title", ""),
                              "redemption_id": event.get("id", ""), "status": event.get("status", "")})
    if kind.startswith("channel.hype_train."):
        return make_event(source, "hype_train." + kind.rsplit(".", 1)[1], amount=int(event.get("level") or 0),
                          data={"total": event.get("total"), "goal": event.get("goal")})
    if kind.startswith("channel.poll.") or kind.startswith("channel.prediction."):
        area = "poll" if ".poll." in kind else "prediction"
        return make_event(source, f"{area}.{kind.rsplit('.', 1)[1]}", text=event.get("title"),
                          data={"id": event.get("id", ""), "status": event.get("status", "")})
    if kind == "channel.ban":
        permanent = bool(event.get("is_permanent"))
        seconds = 0 if permanent else _seconds_between(event.get("banned_at"), event.get("ends_at"))
        return make_event(source, "ban" if permanent else "timeout", _user(event), event.get("reason") or None,
                          amount=seconds, data={"moderator": event.get("moderator_user_name", ""),
                                                "permanent": permanent})
    if kind in ("stream.online", "stream.offline"):
        return make_event(source, kind, data={"type": event.get("type", "")})
    return None


class EventSub:
    """Keeps one EventSub session open while signed in."""

    def __init__(self, publish: Callable[[Dict[str, Any]], Any]) -> None:
        self._publish = publish
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._socket = None
        self.user_id = ""
        self.status = "off"
        self.error = ""
        self.active: set = set()
        self._seen: Deque[str] = collections.deque(maxlen=500)
        self._listeners: List[Callable[[], None]] = []

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _set(self, status: str, error: str = "") -> None:
        if (status, error) != (self.status, self.error):
            self.status, self.error = status, error
            for callback in list(self._listeners):
                try:
                    callback()
                except Exception:
                    _LOGGER.exception("EventSub listener failed")

    def covers_irc(self) -> bool:
        """Subs, gifts, bits and raids come from here; the chat connection must not repeat them."""
        return self.status == "connected" and {"channel.subscribe", "channel.subscription.gift",
                                               "channel.cheer", "channel.raid"} <= self.active

    def start(self, user_id: str) -> None:
        if self._thread is not None and self._thread.is_alive() and user_id == self.user_id:
            return
        self.stop()
        self.user_id = user_id
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="twitch-eventsub", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        sock = self._socket
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(3.0)
        self._thread = None
        self.active = set()
        self._set("off")

    def _run(self) -> None:
        delay = 2.0
        url = WS_URL
        while not self._stop.is_set():
            self._set("connecting")
            try:
                url = self._session(url) or WS_URL
                delay = 2.0
                continue
            except AuthError as error:
                self._set("auth", str(error))
                return
            except Exception as error:
                if self._stop.is_set():
                    break
                _LOGGER.warning("Twitch EventSub connection lost: %s", error)
                self._set("error", str(error))
                url = WS_URL
            if self._stop.wait(delay):
                break
            delay = min(delay * 2, 60.0)

    def _session(self, url: str) -> Optional[str]:
        from websockets.sync.client import connect

        separator = "&" if "?" in url else "?"
        target = url if "keepalive_timeout_seconds" in url else f"{url}{separator}keepalive_timeout_seconds={KEEPALIVE}"
        with connect(target, open_timeout=15, close_timeout=2) as sock:
            self._socket = sock
            welcome = json.loads(sock.recv(timeout=15))
            if (welcome.get("metadata") or {}).get("message_type") != "session_welcome":
                raise OSError("no welcome from Twitch")
            session = welcome["payload"]["session"]
            keepalive = float(session.get("keepalive_timeout_seconds") or KEEPALIVE)
            if not self.active or url == WS_URL:
                self._subscribe(session["id"])
            self._set("connected")
            while not self._stop.is_set():
                raw = sock.recv(timeout=keepalive + 5)
                message = json.loads(raw)
                meta = message.get("metadata") or {}
                kind = meta.get("message_type")
                if kind == "session_reconnect":
                    return message["payload"]["session"]["reconnect_url"]
                if kind == "revocation":
                    revoked = (message.get("payload") or {}).get("subscription", {}).get("type", "")
                    self.active.discard(revoked)
                    _LOGGER.warning("Twitch stopped sending %s", revoked)
                    continue
                if kind != "notification":
                    continue
                message_id = meta.get("message_id", "")
                if message_id in self._seen:
                    continue
                self._seen.append(message_id)
                payload = message.get("payload") or {}
                event = to_bus(meta.get("subscription_type", ""), payload.get("event") or {})
                if event is not None:
                    self._publish(event)
        return None

    def _subscribe(self, session_id: str) -> None:
        """All at once: Twitch closes a session that has no subscription after 10 seconds."""
        from concurrent.futures import ThreadPoolExecutor

        def one(item):
            kind, version, fields = item
            return kind, helix.subscribe(kind, version, {field: self.user_id for field in fields}, session_id)

        self.active = set()
        failed = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(one, SUBSCRIPTIONS))
        for kind, (status, message) in results:
            if status in (200, 202, 409):
                self.active.add(kind)
            else:
                failed.append(f"{kind} ({status} {message})")
        if failed:
            _LOGGER.warning("Twitch EventSub subscriptions failed: %s", ", ".join(failed))
        _LOGGER.info("Twitch EventSub: %d of %d subscriptions", len(self.active), len(SUBSCRIPTIONS))
