"""StreamElements tips over its Astro WebSocket (wss://astro.streamelements.com)."""
import base64
import json
import secrets

from pngstreamer import Plugin

plugin = Plugin()
plugin.event_type("tip", title={"ru": "StreamElements: донат", "en": "StreamElements: tip"}, standard="donation")
URL = "wss://astro.streamelements.com"


def channel_of(token: str) -> str:
    """The channel id inside the JWT (the room to subscribe to)."""
    try:
        payload = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return ""
    return str(data.get("channel") or data.get("channel_id") or "")


def tip_from(data) -> dict:
    """Pulls name, amount, currency and message out of a tip message, whatever its nesting."""
    tip = data.get("donation") if isinstance(data.get("donation"), dict) else data
    user = tip.get("user") if isinstance(tip.get("user"), dict) else {}
    name = user.get("username") or user.get("name") or tip.get("username") or tip.get("name") or ""
    amount = tip.get("amount") or data.get("amount") or 0
    return {"name": name, "amount": float(amount or 0), "currency": tip.get("currency") or data.get("currency") or "",
            "message": tip.get("message") or data.get("message") or ""}


def session(token: str) -> None:
    from websockets.sync.client import connect

    with connect(URL, open_timeout=10) as sock:
        room = channel_of(token)
        for topic in ("channel.tips",):
            sock.send(json.dumps({"type": "subscribe", "nonce": secrets.token_hex(6),
                                  "data": {"topic": topic, "room": room, "token": token, "token_type": "jwt"}}))
        plugin.status("running")
        for raw in sock:
            message = json.loads(raw)
            if message.get("type") == "ping":
                sock.send(json.dumps({"type": "pong"}))
            elif message.get("type") == "response" and message.get("error"):
                plugin.status("error", str(message.get("message") or message.get("error")))
            elif message.get("type") == "message" and message.get("topic") == "channel.tips":
                tip = tip_from(message.get("data") or {})
                plugin.emit("tip", user={"name": tip["name"], "login": tip["name"].lower()}, text=tip["message"],
                            amount=tip["amount"], currency=tip["currency"])


@plugin.on_start
def start(settings):
    token = (settings.get("token") or "").strip()
    if not token:
        plugin.status("error", "no token")
        return
    delay = 2.0
    while not plugin.stopping.is_set():
        try:
            session(token)
            delay = 2.0
        except Exception as error:
            plugin.status("error", str(error))
        if plugin.stopping.wait(delay):
            break
        delay = min(delay * 2, 60.0)


if __name__ == "__main__":
    plugin.run()
