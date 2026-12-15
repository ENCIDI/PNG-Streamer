"""Streamlabs donations over its Socket API (socket.io 2 = Engine.IO 3 over a WebSocket)."""
import json
import threading
import urllib.parse

from pngstreamer import Plugin

plugin = Plugin()
plugin.event_type("donation", title={"ru": "Streamlabs: донат", "en": "Streamlabs: donation"}, standard="donation")
HOST = "wss://sockets.streamlabs.com"


def donations(payload) -> list:
    """socket.io "event" payload -> the donations in it."""
    if not isinstance(payload, dict) or payload.get("type") != "donation":
        return []
    found = []
    for item in payload.get("message") or []:
        if not isinstance(item, dict):
            continue
        try:
            amount = float(item.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0.0
        found.append({"name": str(item.get("from") or item.get("name") or ""), "amount": amount,
                      "currency": str(item.get("currency") or ""), "message": str(item.get("message") or "")})
    return found


def session(token: str, url: str = "") -> None:
    from websockets.sync.client import connect

    target = url or f"{HOST}/socket.io/?token={urllib.parse.quote(token)}&EIO=3&transport=websocket"
    with connect(target, open_timeout=10) as sock:
        opened = sock.recv(timeout=10)
        interval = 25.0
        if opened.startswith("0"):
            interval = float(json.loads(opened[1:]).get("pingInterval", 25000)) / 1000.0
        stop = threading.Event()

        def ping():
            while not stop.wait(interval):
                try:
                    sock.send("2")
                except Exception:
                    return

        threading.Thread(target=ping, daemon=True).start()
        plugin.status("running")
        try:
            for raw in sock:
                if not raw.startswith("42"):
                    continue
                try:
                    name, payload = json.loads(raw[2:])[:2]
                except ValueError:
                    continue
                if name != "event":
                    continue
                for donation in donations(payload):
                    plugin.emit("donation", user={"name": donation["name"], "login": donation["name"].lower()},
                                text=donation["message"], amount=donation["amount"], currency=donation["currency"])
        finally:
            stop.set()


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
