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


def create_reward(broadcaster_id: str, title: str, cost: int, prompt: str = "", needs_text: bool = False,
                  cooldown: int = 0) -> Tuple[Optional[Dict[str, Any]], str]:
    body: Dict[str, Any] = {"title": title[:45], "cost": max(1, int(cost)), "prompt": prompt[:200],
                            "is_user_input_required": bool(needs_text)}
    if cooldown > 0:
        body.update(is_global_cooldown_enabled=True, global_cooldown_seconds=int(cooldown))
    status, data = call("POST", "channel_points/custom_rewards", {"broadcaster_id": broadcaster_id}, body)
    created = (data.get("data") or [None])[0]
    return (created, "") if status == 200 and created else (None, str(data.get("message") or status))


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
