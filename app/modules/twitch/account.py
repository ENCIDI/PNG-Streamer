"""The signed-in Twitch account: who it is, its EventSub session, and the actions
that need it (chat messages, reward redemptions). Without signing in everything
from before keeps working through the anonymous chat connection."""
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from app.modules import logging_manager as logm, storage_manager as sm
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.twitch import helix
from app.modules.twitch.auth import AuthError, DeviceLogin, tokens, validate
from app.modules.twitch.eventsub import IRC_TYPES, EventSub

_LOGGER = logm.get_logger(__name__)

CHAT_GAP = 1.5
SETTING = "twitch-account"


class Account:
    def __init__(self) -> None:
        self._reward_titles: List[str] = []
        self.eventsub = EventSub(bus.publish)
        self.login: Optional[DeviceLogin] = None
        self._listeners: List[Callable[[], None]] = []
        self._chat_lock = threading.Lock()
        self._last_chat = 0.0
        self.problem = ""
        self.eventsub.on_change(self._changed)

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                _LOGGER.exception("Twitch account listener failed")

    def user(self) -> Optional[Dict[str, str]]:
        stored = sm.load_settings()["settings"].get(SETTING)
        return stored if isinstance(stored, dict) and stored.get("id") else None

    def signed_in(self) -> bool:
        return self.user() is not None and tokens.load() is not None

    def status(self) -> str:
        """off (not signed in), connecting, connected, error, auth (sign in again)."""
        if self.problem == "auth":
            return "auth"
        if not self.signed_in():
            return "off"
        return self.eventsub.status if self.eventsub.status != "off" else "connecting"

    def start(self) -> None:
        """At app start: reconnect a saved sign-in in the background."""
        if self.signed_in():
            threading.Thread(target=self._connect, name="twitch-account", daemon=True).start()

    def _connect(self) -> None:
        user = self.user()
        try:
            tokens.access()
        except AuthError:
            self.problem = "auth"
            self._changed()
            return
        except ConnectionError:
            pass
        self.problem = ""
        if user:
            self.eventsub.start(user["id"])
        self._changed()

    def begin_sign_in(self) -> Optional[DeviceLogin]:
        login = DeviceLogin()
        if not login.start():
            return None
        self.login = login
        return login

    def finish_sign_in(self, login: DeviceLogin) -> bool:
        """Runs on a worker thread: waits for the user, then saves who signed in."""
        got = login.poll()
        if got is None:
            return False
        info = validate(got["access"])
        if info is None:
            return False
        tokens.save(got)
        user = {"id": str(info["user_id"]), "login": info.get("login", ""), "name": info.get("login", "")}
        try:
            found = helix.me()
            if found:
                user["name"] = found.get("display_name") or user["name"]
        except (AuthError, ConnectionError):
            pass
        update = {SETTING: user}
        if not sm.load_settings()["settings"].get("twitch-channel"):
            update["twitch-channel"] = user["login"]
        sm.update_settings(update)
        self.problem = ""
        _LOGGER.info("Signed in to Twitch as %s", user["login"])
        self.eventsub.start(user["id"])
        self._changed()
        return True

    def sign_out(self) -> None:
        if self.login is not None:
            self.login.cancel()
        self.eventsub.stop()
        try:
            tokens.revoke()
        except Exception:
            tokens.clear()
        sm.update_settings({SETTING: None})
        self.problem = ""
        self._changed()

    def stop(self) -> None:
        if self.login is not None:
            self.login.cancel()
        self.eventsub.stop()

    def covers_irc(self) -> bool:
        return self.eventsub.covers_irc()

    def send_chat(self, text: str) -> bool:
        user = self.user()
        text = (text or "").strip()
        if user is None or not text:
            return False
        with self._chat_lock:
            wait = CHAT_GAP - (time.monotonic() - self._last_chat)
            if wait > 0:
                time.sleep(wait)
            self._last_chat = time.monotonic()
        try:
            return helix.send_chat(user["id"], user["id"], text)
        except (AuthError, ConnectionError) as error:
            _LOGGER.warning("Chat message not sent: %s", error)
            return False

    def rewards(self) -> List[Dict[str, Any]]:
        user = self.user()
        if user is None:
            return []
        try:
            found = helix.rewards(user["id"])
        except (AuthError, ConnectionError):
            return []
        self._reward_titles = [r.get("title", "") for r in found]
        return found

    def reward_titles(self) -> List[str]:
        """The titles seen on the last look at the channel's rewards (no request is made)."""
        return list(self._reward_titles)

    def save_reward(self, reward_id: str, options: Dict[str, Any]) -> str:
        """Creates a reward (no id) or changes one of ours; "" when done, else Twitch's reason."""
        user = self.user()
        if user is None:
            return "not signed in"
        try:
            if reward_id:
                saved, error = helix.update_reward(user["id"], reward_id, options)
            else:
                saved, error = helix.create_reward(user["id"], options)
        except (AuthError, ConnectionError) as failure:
            return str(failure)
        return "" if saved else error

    def delete_reward(self, reward_id: str) -> str:
        user = self.user()
        if user is None:
            return "not signed in"
        try:
            return helix.delete_reward(user["id"], reward_id)
        except (AuthError, ConnectionError) as failure:
            return str(failure)

    def settle(self, event: Optional[Dict[str, Any]], fulfilled: bool) -> bool:
        """Mark the redemption of a reward event done, or give the points back."""
        user = self.user()
        data = (event or {}).get("data") or {}
        if user is None or not data.get("redemption_id") or (event or {}).get("test"):
            return False
        try:
            return helix.update_redemption(user["id"], data["reward_id"], data["redemption_id"], fulfilled)
        except (AuthError, ConnectionError):
            return False


account = Account()


def _chat_send(props: Dict[str, Any], event: Optional[Dict[str, Any]]) -> bool:
    if (event or {}).get("test"):
        return True
    return account.send_chat(str(props.get("text", "")))


actions.register("chat.send", _chat_send)
actions.register("reward.fulfill", lambda props, event: account.settle(event, True))
actions.register("reward.refund", lambda props, event: account.settle(event, False))
actions.register("reward.settle", lambda props, event: account.settle(event, props.get("result") != "refund"))


def irc_duplicate(event: Dict[str, Any]) -> bool:
    """True for a chat-connection event that EventSub already delivers."""
    return event.get("type") in IRC_TYPES and account.covers_irc()
