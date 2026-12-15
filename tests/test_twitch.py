import json
import threading
import time

import pytest

from app.modules import secrets_store, storage_manager as sm, twitch_chat as tc
from app.modules.events.bus import bus
from app.modules.twitch import account as account_module, auth, eventsub, helix, http


@pytest.fixture
def data(env):
    sm.init_storage()


class FakeTwitch:
    """Answers the Twitch HTTP endpoints from a script."""

    def __init__(self, monkeypatch):
        self.calls = []
        self.routes = {}
        monkeypatch.setattr(http, "request", self.request)

    def on(self, method, path, *answers):
        self.routes[(method, path)] = list(answers)

    def request(self, method, url, form=None, body=None, headers=None):
        path = url.split("?")[0].replace(auth.ID_URL, "id:").replace(helix.API_URL, "api:")
        self.calls.append((method, path, form, body, headers))
        answers = self.routes.get((method, path)) or [(404, {})]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        return answer(form, body, headers) if callable(answer) else answer


def test_secrets_are_not_stored_in_plain_text(data):
    secrets_store.save("demo", "very-secret-token")
    assert secrets_store.load("demo") == "very-secret-token"
    import sys

    if sys.platform == "win32":
        assert "very-secret-token" not in (sm.paths.DATA_DIR / "secrets.json").read_text(encoding="utf-8")
    secrets_store.delete("demo")
    assert secrets_store.load("demo") is None


def test_device_sign_in(data, monkeypatch):
    fake = FakeTwitch(monkeypatch)
    fake.on("POST", "id:/device", (200, {"device_code": "dev", "user_code": "ABCD-1234", "expires_in": 60,
                                         "interval": 1, "verification_uri": "https://www.twitch.tv/activate?x=1"}))
    fake.on("POST", "id:/token", (400, {"message": "authorization_pending"}), (400, {"message": "slow_down"}),
            (200, {"access_token": "a1", "refresh_token": "r1", "expires_in": 14000, "scope": ["bits:read"]}))
    login = auth.DeviceLogin()
    assert login.start() and login.user_code == "ABCD-1234"
    monkeypatch.setattr(login._cancel, "wait", lambda seconds: False)
    got = login.poll()
    assert got["access"] == "a1" and got["refresh"] == "r1" and got["scopes"] == ["bits:read"]
    assert login.interval == 6, "slow_down asks for a longer pause"
    assert all(c[2]["client_id"] == auth.CLIENT_ID and "client_secret" not in c[2] for c in fake.calls)
    fake.on("POST", "id:/token", (400, {"message": "authorization_declined"}))
    assert login.poll() is None


def test_refresh_tokens_work_once_and_only_one_refresh_runs(data, monkeypatch):
    fake = FakeTwitch(monkeypatch)
    auth.tokens.save({"access": "old", "refresh": "r1", "expires_at": time.time() - 5, "scopes": []})
    used = []

    def refresh(form, body, headers):
        used.append(form["refresh_token"])
        time.sleep(0.05)
        return 200, {"access_token": f"a{len(used)}", "refresh_token": f"r{len(used) + 1}", "expires_in": 14000}

    fake.on("POST", "id:/token", refresh)
    results = []
    threads = [threading.Thread(target=lambda: results.append(auth.tokens.access())) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert used == ["r1"] and set(results) == {"a1"}, "one refresh, the rest reuse its token"
    assert auth.tokens.load()["refresh"] == "r2"
    fake.on("POST", "id:/token", (400, {"message": "Invalid refresh token"}))
    with pytest.raises(auth.AuthError):
        auth.tokens.access(force_refresh=True)
    auth.tokens.save({"access": "still", "refresh": "r", "expires_at": time.time() + 60, "scopes": []})
    fake.on("POST", "id:/token", (0, {}))
    assert auth.tokens.access() == "still", "offline: the token that still works is used"


def test_helix_retries_once_after_401(data, monkeypatch):
    fake = FakeTwitch(monkeypatch)
    auth.tokens.save({"access": "stale", "refresh": "r1", "expires_at": time.time() + 9999, "scopes": []})
    fake.on("POST", "id:/token", (200, {"access_token": "fresh", "refresh_token": "r2", "expires_in": 14000}))
    fake.on("GET", "api:/users", (401, {}), (200, {"data": [{"id": "42", "login": "me", "display_name": "Me"}]}))
    assert helix.me()["id"] == "42"
    tokens_used = [c[4]["Authorization"] for c in fake.calls if c[1] == "api:/users"]
    assert tokens_used == ["Bearer stale", "Bearer fresh"]
    assert all(c[4]["Client-Id"] == auth.CLIENT_ID for c in fake.calls if c[1].startswith("api:"))


def test_eventsub_notifications_become_bus_events():
    def ev(kind, event):
        return eventsub.to_bus(kind, event)

    follow = ev("channel.follow", {"user_id": "1", "user_login": "fan", "user_name": "Fan"})
    assert follow["type"] == "follow" and follow["user"]["name"] == "Fan" and follow["source"] == "twitch"
    gifted = ev("channel.subscribe", {"user_login": "lucky", "is_gift": True, "tier": "1000"})
    assert gifted["type"] == "sub" and gifted["data"]["gifted"]
    resub = ev("channel.subscription.message", {"user_login": "old", "cumulative_months": 7, "message": {"text": "hi"}})
    assert resub["type"] == "resub" and resub["amount"] == 7 and resub["text"] == "hi"
    gift = ev("channel.subscription.gift", {"user_login": "rich", "total": 5})
    assert gift["amount"] == 5 and gift["data"]["mass"]
    anon = ev("channel.cheer", {"is_anonymous": True, "bits": 100, "message": "cheer100"})
    assert anon["amount"] == 100 and anon["user"]["name"] == "Anonymous"
    raid = ev("channel.raid", {"from_broadcaster_user_login": "raider", "from_broadcaster_user_name": "Raider",
                               "viewers": 42})
    assert raid["type"] == "raid" and raid["amount"] == 42 and raid["user"]["name"] == "Raider"
    reward = ev("channel.channel_points_custom_reward_redemption.add", {
        "id": "red1", "user_login": "v", "user_input": "say hi", "status": "unfulfilled",
        "reward": {"id": "rw1", "title": "TTS", "cost": 500}})
    assert reward["type"] == "reward" and reward["text"] == "say hi" and reward["amount"] == 500
    assert reward["data"] == {"reward_id": "rw1", "reward": "TTS", "redemption_id": "red1", "status": "unfulfilled"}
    assert ev("channel.hype_train.begin", {"level": 2})["type"] == "hype_train.begin"
    assert ev("channel.poll.end", {"title": "Q?"})["type"] == "poll.end"
    assert ev("stream.online", {"type": "live"})["type"] == "stream.online"
    assert ev("channel.unknown", {}) is None


def test_eventsub_session_with_a_fake_server(data, monkeypatch):
    from websockets.sync.server import serve

    subscribed = []
    monkeypatch.setattr(helix, "subscribe", lambda kind, version, condition, session: (
        subscribed.append((kind, condition, session)) or (202, "")))
    sessions = []

    def handler(ws):
        sessions.append(ws.request.path)
        ws.send(json.dumps({"metadata": {"message_type": "session_welcome"},
                            "payload": {"session": {"id": f"s{len(sessions)}", "keepalive_timeout_seconds": 1}}}))
        if len(sessions) == 1:
            note = {"metadata": {"message_type": "notification", "message_id": "m1",
                                 "subscription_type": "channel.follow"},
                    "payload": {"event": {"user_login": "fan", "user_name": "Fan"}}}
            ws.send(json.dumps(note))
            ws.send(json.dumps(note))
            ws.send(json.dumps({"metadata": {"message_type": "session_keepalive"}}))
            port = ws.local_address[1]
            ws.send(json.dumps({"metadata": {"message_type": "session_reconnect"},
                                "payload": {"session": {"reconnect_url": f"ws://127.0.0.1:{port}/again"}}}))
            time.sleep(0.5)
        else:
            ws.send(json.dumps({"metadata": {"message_type": "notification", "message_id": "m2",
                                             "subscription_type": "channel.raid"},
                                "payload": {"event": {"from_broadcaster_user_login": "r", "viewers": 3}}}))
            time.sleep(3)

    seen = []
    with serve(handler, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setattr(eventsub, "WS_URL", f"ws://127.0.0.1:{server.socket.getsockname()[1]}/ws")
        session = eventsub.EventSub(seen.append)
        session.start("123")
        deadline = time.time() + 5
        while time.time() < deadline and len(seen) < 2:
            time.sleep(0.05)
        assert session.status == "connected" and session.covers_irc()
        session.stop()
        server.shutdown()
    assert [e["type"] for e in seen] == ["follow", "raid"], "a repeated message id is delivered once"
    assert len(subscribed) == len(eventsub.SUBSCRIPTIONS), "a reconnect keeps the subscriptions"
    follow = next(s for s in subscribed if s[0] == "channel.follow")
    assert follow[1] == {"broadcaster_user_id": "123", "moderator_user_id": "123"} and follow[2] == "s1"
    raid = next(s for s in subscribed if s[0] == "channel.raid")
    assert raid[1] == {"to_broadcaster_user_id": "123"}
    assert sessions[0].startswith("/ws?keepalive_timeout_seconds=") and sessions[1].startswith("/again")
    assert session.status == "off"


def test_chat_does_not_repeat_what_eventsub_delivers(monkeypatch):
    seen = []
    stop = bus.subscribe(seen.append, ["sub", "chat.message"])
    client = tc.TwitchChat()
    monkeypatch.setattr(account_module.account, "covers_irc", lambda: True)
    client._handle(None, "@msg-id=sub;login=fan :tmi.twitch.tv USERNOTICE #c")
    client._handle(None, "@display-name=Ann :ann!a@a PRIVMSG #c :hello")
    monkeypatch.setattr(account_module.account, "covers_irc", lambda: False)
    client._handle(None, "@msg-id=sub;login=fan :tmi.twitch.tv USERNOTICE #c")
    assert bus.drain()
    stop()
    assert [e["type"] for e in seen] == ["chat.message", "sub"]


def test_sign_in_saves_the_account_and_actions_need_it(data, monkeypatch):
    fake = FakeTwitch(monkeypatch)
    started = []
    acc = account_module.Account()
    monkeypatch.setattr(acc.eventsub, "start", started.append)

    class Login:
        def poll(self):
            return {"access": "a1", "refresh": "r1", "expires_at": time.time() + 9999, "scopes": []}

    fake.on("GET", "id:/validate", (200, {"user_id": "77", "login": "streamer"}))
    fake.on("GET", "api:/users", (200, {"data": [{"id": "77", "login": "streamer", "display_name": "Streamer"}]}))
    assert acc.finish_sign_in(Login())
    assert acc.user() == {"id": "77", "login": "streamer", "name": "Streamer"} and started == ["77"]
    assert sm.load_settings()["settings"]["twitch-channel"] == "streamer", "the chat follows the signed-in channel"
    fake.on("POST", "api:/chat/messages", (200, {"data": [{"is_sent": True}]}))
    monkeypatch.setattr(account_module, "CHAT_GAP", 0)
    assert acc.send_chat("hello chat")
    sent = [c for c in fake.calls if c[1] == "api:/chat/messages"][0][3]
    assert sent == {"broadcaster_id": "77", "sender_id": "77", "message": "hello chat"}
    fake.on("PATCH", "api:/channel_points/custom_rewards/redemptions", (200, {}))
    reward = eventsub.to_bus("channel.channel_points_custom_reward_redemption.add",
                             {"id": "red1", "user_login": "v", "reward": {"id": "rw1", "cost": 5}})
    assert acc.settle(reward, True)
    patch = [c for c in fake.calls if c[0] == "PATCH"][0]
    assert patch[3] == {"status": "FULFILLED"}
    reward["test"] = True
    assert not acc.settle(reward, False), "a test event never touches real points"
    fake.on("POST", "id:/revoke", (200, {}))
    monkeypatch.setattr(acc.eventsub, "stop", lambda: None)
    acc.sign_out()
    assert acc.user() is None and auth.tokens.load() is None and acc.status() == "off"
