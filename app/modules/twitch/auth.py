"""Signing in to Twitch with the Device Code Grant flow (a public client: no secret).

The user opens twitch.tv/activate (or scans a QR code), types the shown code and
confirms; the app polls until the tokens arrive. Access tokens live about 4 hours;
refresh tokens work once each and expire after 30 days without use, so every new
pair is saved at once and only one refresh runs at a time."""
import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from app.modules import logging_manager as logm, secrets_store
from app.modules.twitch import http

_LOGGER = logm.get_logger(__name__)

CLIENT_ID = "g5uj96n2c4cyveiioji238pe8hdzxh"
ID_URL = "https://id.twitch.tv/oauth2"
SCOPES = (
    "user:read:chat", "user:write:chat", "moderator:read:followers", "channel:read:subscriptions", "bits:read",
    "channel:manage:redemptions", "channel:read:hype_train", "channel:read:polls", "channel:read:predictions",
    "channel:moderate",
)
SECRET = "twitch-tokens"
REFRESH_BEFORE = 600


class AuthError(Exception):
    """The sign-in is gone (revoked, expired after 30 days): the user has to sign in again."""


class DeviceLogin:
    """One sign-in attempt. start() asks Twitch for a code; poll() waits for the user."""

    def __init__(self) -> None:
        self.user_code = ""
        self.verification_uri = ""
        self.expires_at = 0.0
        self.interval = 5.0
        self._device_code = ""
        self._cancel = threading.Event()

    def start(self) -> bool:
        status, data = http.request("POST", f"{ID_URL}/device", form={"client_id": CLIENT_ID, "scopes": " ".join(SCOPES)})
        if status != 200 or not data.get("device_code"):
            _LOGGER.warning("Twitch device code request failed: %s %s", status, data.get("message", ""))
            return False
        self._device_code = data["device_code"]
        self.user_code = data.get("user_code", "")
        self.verification_uri = data.get("verification_uri", "https://www.twitch.tv/activate")
        self.expires_at = time.time() + float(data.get("expires_in", 1800))
        self.interval = max(1.0, float(data.get("interval", 5)))
        return True

    def cancel(self) -> None:
        self._cancel.set()

    def poll(self) -> Optional[Dict[str, Any]]:
        """Blocks until the user confirms (tokens), declines, the code expires or cancel()."""
        while not self._cancel.wait(self.interval):
            if time.time() > self.expires_at:
                return None
            status, data = http.request("POST", f"{ID_URL}/token", form={
                "client_id": CLIENT_ID, "scopes": " ".join(SCOPES), "device_code": self._device_code,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
            if status == 200 and data.get("access_token"):
                return _tokens(data)
            message = str(data.get("message", ""))
            if status == 0 or message == "authorization_pending":
                continue
            if message == "slow_down":
                self.interval += 5
                continue
            _LOGGER.info("Twitch sign-in ended: %s %s", status, message)
            return None
        return None


def _tokens(data: Dict[str, Any]) -> Dict[str, Any]:
    scopes = data.get("scope") or []
    return {"access": data["access_token"], "refresh": data.get("refresh_token", ""),
            "expires_at": time.time() + float(data.get("expires_in", 14400)),
            "scopes": list(scopes) if isinstance(scopes, list) else str(scopes).split()}


class Tokens:
    """The saved tokens, refreshed before they run out."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._listeners: List[Callable[[], None]] = []

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                _LOGGER.exception("Twitch token listener failed")

    def load(self) -> Optional[Dict[str, Any]]:
        raw = secrets_store.load(SECRET)
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        return data if isinstance(data, dict) and data.get("access") else None

    def save(self, tokens: Dict[str, Any]) -> None:
        secrets_store.save(SECRET, json.dumps(tokens))
        self._changed()

    def clear(self) -> None:
        secrets_store.delete(SECRET)
        self._changed()

    def access(self, force_refresh: bool = False) -> str:
        """A valid access token; raises AuthError when signing in again is needed."""
        with self._lock:
            tokens = self.load()
            if tokens is None:
                raise AuthError("not signed in")
            if not force_refresh and tokens["expires_at"] - time.time() > REFRESH_BEFORE:
                return tokens["access"]
            if not tokens.get("refresh"):
                raise AuthError("no refresh token")
            status, data = http.request("POST", f"{ID_URL}/token", form={
                "client_id": CLIENT_ID, "grant_type": "refresh_token", "refresh_token": tokens["refresh"]})
            if status == 200 and data.get("access_token"):
                fresh = {**tokens, **_tokens(data)}
                if not data.get("refresh_token"):
                    fresh["refresh"] = tokens["refresh"]
                self.save(fresh)
                return fresh["access"]
            if status == 0:
                if tokens["expires_at"] > time.time():
                    return tokens["access"]
                raise ConnectionError("Twitch is unreachable")
            _LOGGER.warning("Twitch token refresh failed: %s %s", status, data.get("message", ""))
            raise AuthError(str(data.get("message") or status))

    def revoke(self) -> None:
        tokens = self.load()
        if tokens is not None:
            http.request("POST", f"{ID_URL}/revoke", form={"client_id": CLIENT_ID, "token": tokens["access"]})
        self.clear()


def validate(access: str) -> Optional[Dict[str, Any]]:
    """{login, user_id, scopes, expires_in} of a token, or None when Twitch rejects it."""
    status, data = http.request("GET", f"{ID_URL}/validate", headers={"Authorization": f"OAuth {access}"})
    return data if status == 200 and data.get("user_id") else None


tokens = Tokens()
