"""DonationAlerts donations: OAuth implicit grant (no server: the token comes back to a
short-lived page on 127.0.0.1:8643), then Centrifugo over a WebSocket.

API: https://www.donationalerts.com/apidoc"""
import http.server
import json
import secrets
import threading
import urllib.parse
import urllib.request
import webbrowser

from pngstreamer import Plugin

plugin = Plugin()
plugin.event_type("donation", title={"ru": "DonationAlerts: донат", "en": "DonationAlerts: donation"},
                  standard="donation")
API = "https://www.donationalerts.com"
WS = "wss://centrifugo.donationalerts.com/connection/websocket"
PORT = 8643
REDIRECT = f"http://127.0.0.1:{PORT}/donationalerts"
TOKEN_FILE = plugin.data_dir / "token.txt"
_PAGE = """<!doctype html><meta charset="utf-8"><body style="font:16px sans-serif;background:#111;color:#eee">
<p id="t">…</p><script>
const p = new URLSearchParams(location.hash.slice(1));
fetch("/token", {method: "POST", body: p.get("access_token") || ""}).then(() =>
  document.getElementById("t").textContent = p.get("access_token") ? "PNG Streamer: OK" : "PNG Streamer: no token");
</script>"""


def _get(path: str, token: str) -> dict:
    request = urllib.request.Request(API + path, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def _post(path: str, token: str, body: dict) -> dict:
    request = urllib.request.Request(API + path, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def read_token() -> str:
    try:
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def sign_in(client_id: str, timeout: float = 300) -> str:
    """Opens the DonationAlerts sign-in page and waits for the token on 127.0.0.1:8643."""
    got = {"token": ""}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_PAGE.encode("utf-8"))

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            got["token"] = self.rfile.read(min(length, 4096)).decode("utf-8").strip()
            self.send_response(204)
            self.end_headers()
            done.set()

    server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    query = urllib.parse.urlencode({"client_id": client_id, "redirect_uri": REDIRECT, "response_type": "token",
                                    "scope": "oauth-user-show oauth-donation-subscribe"})
    webbrowser.open(f"{API}/oauth/authorize?{query}")
    done.wait(timeout)
    server.shutdown()
    if got["token"]:
        TOKEN_FILE.parent.mkdir(exist_ok=True)
        TOKEN_FILE.write_text(got["token"], encoding="utf-8")
    return got["token"]


def donation_from(data: dict) -> dict:
    return {"name": str(data.get("username") or ""), "amount": float(data.get("amount") or 0),
            "currency": str(data.get("currency") or ""), "message": str(data.get("message") or "")}


def session(token: str) -> None:
    from websockets.sync.client import connect

    user = _get("/api/v1/user/oauth", token)["data"]
    with connect(WS, open_timeout=10) as sock:
        sock.send(json.dumps({"params": {"token": user["socket_connection_token"]}, "id": 1}))
        hello = json.loads(sock.recv(timeout=10))
        client = (hello.get("result") or {}).get("client", "")
        channel = f"$alerts:donation_{user['id']}"
        answer = _post("/api/v1/centrifuge/subscribe", token, {"channels": [channel], "client": client})
        channel_token = next((c["token"] for c in answer.get("channels") or [] if c.get("channel") == channel), "")
        sock.send(json.dumps({"params": {"channel": channel, "token": channel_token}, "method": 1, "id": 2}))
        plugin.status("running", user.get("name", ""))
        for raw in sock:
            for line in str(raw).splitlines():
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                data = ((message.get("result") or {}).get("data") or {}).get("data")
                if isinstance(data, dict) and "amount" in data:
                    donation = donation_from(data)
                    plugin.emit("donation", user={"name": donation["name"], "login": donation["name"].lower()},
                                text=donation["message"], amount=donation["amount"], currency=donation["currency"])
                elif message == {} or message.get("result") == {}:
                    sock.send(json.dumps({"method": 7, "id": secrets.randbelow(10**6)}))


def _sign_in_in_background(client_id: str) -> None:
    plugin.status("running", "waiting for sign-in in the browser")
    token = sign_in(client_id)
    plugin.status("running" if token else "error", "" if token else "sign-in was not finished")


@plugin.action("sign_in", title={"ru": "DonationAlerts: войти", "en": "DonationAlerts: sign in"})
def sign_in_action(props, event):
    client_id = (plugin.settings.get("client_id") or "").strip()
    if not client_id:
        plugin.status("error", "no application id")
        return False
    threading.Thread(target=_sign_in_in_background, args=(client_id,), daemon=True).start()
    return True


@plugin.on_start
def start(settings):
    delay = 5.0
    while not plugin.stopping.is_set():
        token = (settings.get("token") or "").strip() or read_token()
        if not token:
            plugin.status("error", "sign in first")
            if plugin.stopping.wait(10):
                break
            continue
        try:
            session(token)
            delay = 5.0
        except Exception as error:
            plugin.status("error", str(error))
        if plugin.stopping.wait(delay):
            break
        delay = min(delay * 2, 120.0)


if __name__ == "__main__":
    plugin.run()
