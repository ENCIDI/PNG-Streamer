"""The Twitch API calls the app makes."""
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from app.modules.twitch import http
from app.modules.twitch.auth import CLIENT_ID, AuthError, tokens

API_URL = "https://api.twitch.tv/helix"


def call(method: str, path: str, params: Optional[Dict[str, Any]] = None,
         body: Optional[Dict[str, Any]] = None) -> Tuple[int, Dict[str, Any]]:
    """A Helix request with the saved token; refreshes once when Twitch says 401."""
    query = ("?" + urllib.parse.urlencode(params, doseq=True)) if params else ""
    for attempt in range(2):
        access = tokens.access(force_refresh=attempt == 1)
        status, data = http.request(method, f"{API_URL}/{path}{query}", body=body, headers={
            "Authorization": f"Bearer {access}", "Client-Id": CLIENT_ID})
        if status != 401:
            return status, data
    raise AuthError("Twitch rejected the token")


def me() -> Optional[Dict[str, Any]]:
    status, data = call("GET", "users")
    users = data.get("data") or []
    return users[0] if status == 200 and users else None


def rewards(broadcaster_id: str) -> List[Dict[str, Any]]:
    """Every custom reward of the channel; "manageable" marks those this app created."""
    status, data = call("GET", "channel_points/custom_rewards", {"broadcaster_id": broadcaster_id})
    if status != 200:
        return []
    _, ours = call("GET", "channel_points/custom_rewards",
                   {"broadcaster_id": broadcaster_id, "only_manageable_rewards": "true"})
    manageable = {r["id"] for r in ours.get("data") or []}
    return [{**r, "manageable": r["id"] in manageable} for r in data.get("data") or []]


LIMITS = {"max_stream": ("is_max_per_stream_enabled", "max_per_stream"),
          "max_user": ("is_max_per_user_per_stream_enabled", "max_per_user_per_stream"),
          "cooldown": ("is_global_cooldown_enabled", "global_cooldown_seconds")}
FLAGS = {"enabled": "is_enabled", "paused": "is_paused", "needs_text": "is_user_input_required",
         "skip_queue": "should_redemptions_skip_request_queue"}


def reward_body(options: Dict[str, Any]) -> Dict[str, Any]:
    """The request body for the options that are given; a limit of 0 switches that limit off."""
    body: Dict[str, Any] = {}
    if "title" in options:
        body["title"] = str(options["title"])[:45]
    if "cost" in options:
        body["cost"] = max(1, int(options["cost"]))
    if "prompt" in options:
        body["prompt"] = str(options["prompt"])[:200]
    if options.get("color"):
        body["background_color"] = str(options["color"])
    for key, field in FLAGS.items():
        if key in options:
            body[field] = bool(options[key])
    for key, (flag, value) in LIMITS.items():
        if key in options:
            amount = max(0, int(options[key] or 0))
            body[flag] = amount > 0
            if amount > 0:
                body[value] = amount
    return body


def _one(status: int, data: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    reward = (data.get("data") or [None])[0]
    return (reward, "") if status == 200 and reward else (None, str(data.get("message") or status))


def create_reward(broadcaster_id: str, options: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    status, data = call("POST", "channel_points/custom_rewards", {"broadcaster_id": broadcaster_id},
                        reward_body(options))
    return _one(status, data)


def update_reward(broadcaster_id: str, reward_id: str,
                  options: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    status, data = call("PATCH", "channel_points/custom_rewards", {"broadcaster_id": broadcaster_id, "id": reward_id},
                        reward_body(options))
    return _one(status, data)


def delete_reward(broadcaster_id: str, reward_id: str) -> str:
    status, data = call("DELETE", "channel_points/custom_rewards", {"broadcaster_id": broadcaster_id, "id": reward_id})
    return "" if status == 204 else str(data.get("message") or status)


def update_redemption(broadcaster_id: str, reward_id: str, redemption_id: str, fulfilled: bool) -> bool:
    status, _ = call("PATCH", "channel_points/custom_rewards/redemptions",
                     {"broadcaster_id": broadcaster_id, "reward_id": reward_id, "id": redemption_id},
                     {"status": "FULFILLED" if fulfilled else "CANCELED"})
    return status == 200


def send_chat(broadcaster_id: str, sender_id: str, message: str) -> bool:
    status, data = call("POST", "chat/messages", body={
        "broadcaster_id": broadcaster_id, "sender_id": sender_id, "message": message[:500]})
    sent = (data.get("data") or [{}])[0]
    return status == 200 and bool(sent.get("is_sent"))


def subscribe(kind: str, version: str, condition: Dict[str, str], session_id: str) -> Tuple[int, str]:
    status, data = call("POST", "eventsub/subscriptions", body={
        "type": kind, "version": version, "condition": condition,
        "transport": {"method": "websocket", "session_id": session_id}})
    return status, str(data.get("message") or "")
