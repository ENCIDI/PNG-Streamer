import pytest
from fastapi.testclient import TestClient

from app.modules import lan, storage_manager as sm, twitch_chat as tc, web_manager as wm
from app.modules.web import panel

LOCAL = ("127.0.0.1", 5000)
LOCAL_HOST = {"host": "127.0.0.1:8642"}
PHONE = ("192.168.1.50", 5000)


@pytest.fixture
def data(env):
    sm.init_storage()


def test_local_requests_need_no_token(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    assert client.get("/api/status").json()["ok"]
    assert client.get("/panel").status_code == 200


def test_network_requests_are_refused_while_lan_is_off(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=PHONE)
    assert client.get("/api/status").status_code == 403
    assert client.get(f"/panel?token={lan.token()}").status_code == 403


def test_pairing_with_token_sets_cookie(data):
    sm.update_settings({"lan-access": True})
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=PHONE)
    assert client.get("/panel").status_code == 403
    assert client.get("/api/status").status_code == 403
    assert client.get("/panel?token=wrong").status_code == 403

    paired = client.get(f"/panel?token={lan.token()}", follow_redirects=False)
    assert paired.status_code == 303 and paired.headers["location"] == "/panel"
    assert lan.COOKIE in paired.cookies
    client.cookies.set(lan.COOKIE, paired.cookies[lan.COOKIE])
    assert client.get("/panel").status_code == 200
    assert client.post("/api/profile/1").json()["ok"]
    assert client.get("/panel/assets/icon-192.png").status_code == 200

    lan.reset_token()
    assert client.get("/api/status").status_code == 403, "reset disconnects paired devices"


def test_public_panel_files_without_token(data):
    sm.update_settings({"lan-access": True})
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=PHONE)
    assert client.get("/panel/manifest.json").json()["start_url"] == "/panel"
    assert client.get("/panel/assets/nosleep.mp4").status_code == 403, "only icons and the manifest are public"


def test_panel_socket_sends_state(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    with client.websocket_connect("/panel/ws", headers=LOCAL_HOST) as ws:
        state = ws.receive_json()
    assert state["type"] == "state" and state["profiles"][0]["name"] == "sample"
    assert state["advanced"] is False and state["chat_enabled"] is False


def test_sockets_refuse_unpaired_devices(data):
    sm.update_settings({"lan-access": True})
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=PHONE)
    for path in ("/panel/ws", "/chat/ws", "/ws"):
        with pytest.raises(Exception):
            with client.websocket_connect(path, headers=LOCAL_HOST) as ws:
                ws.receive_json()


def test_addresses_and_urls(data, monkeypatch):
    for address in lan.addresses():
        assert lan._usable(address)
    assert lan.panel_url("192.168.1.5", 8642).startswith("http://192.168.1.5:8642/panel?token=")
    assert lan.is_local("127.0.0.1") and lan.is_local("::1") and not lan.is_local("192.168.1.5")
    assert not lan._usable("169.254.1.1") and not lan._usable("8.8.8.8") and lan._usable("10.0.0.7")
    matrix = lan.qr_matrix("http://192.168.1.5:8642/panel?token=abc")
    assert len(matrix) == len(matrix[0]) >= 21


LINE = ("@badge-info=;color=#1E90FF;display-name=Ник;emotes=25:6-10;id=abc-1;tmi-sent-ts=1 "
        ":nick!nick@nick.tmi.twitch.tv PRIVMSG #chan :hello Kappa !")


def test_parse_privmsg_with_emotes():
    message = tc.message_from(tc.parse_line(LINE))
    assert message["name"] == "Ник" and message["color"] == "#1E90FF" and message["id"] == "abc-1"
    assert [f["type"] for f in message["fragments"]] == ["text", "emote", "text"]
    assert message["fragments"][1]["text"] == "Kappa" and "/25/" in message["fragments"][1]["url"]


def test_action_and_default_color():
    line = ":bob!bob@bob PRIVMSG #chan :\x01ACTION waves\x01"
    message = tc.message_from(tc.parse_line(line))
    assert message["action"] and message["text"] == "waves" and message["color"].startswith("#")


def test_moderation_removes_messages():
    chat = tc.TwitchChat()

    class Sock:
        def sendall(self, data):
            self.sent = data

    sock = Sock()
    chat._handle(sock, LINE)
    chat._handle(sock, LINE.replace("id=abc-1", "id=abc-2").replace("nick!", "eve!"))
    assert len(chat.snapshot()) == 2
    chat._handle(sock, "@target-msg-id=abc-1 :tmi.twitch.tv CLEARMSG #chan :hello")
    assert [m["id"] for m in chat.snapshot()] == ["abc-2"]
    chat._handle(sock, ":tmi.twitch.tv CLEARCHAT #chan :eve")
    assert chat.snapshot() == []
    chat._handle(sock, "PING :tmi.twitch.tv")
    assert sock.sent == b"PONG :tmi.twitch.tv\r\n"


def _initial_style(page: str) -> dict:
    import json

    start = page.index("applyStyle({") + len("applyStyle(")
    return json.loads(page[start:page.index(");", start)])


def test_chat_overlay_page_uses_settings(data):
    sm.update_settings({"chat-max": 7, "chat-fade-seconds": 0, "chat-font-size": 30})
    page = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL).get("/chat").text
    style = _initial_style(page)
    assert style["max"] == 7 and style["fade"] == 0 and style["font"] == 30
    assert style["bg_css"] == "rgba(13, 14, 18, 0.72)", "the page starts with the saved look, no flash of defaults"


def test_chat_overlay_serves_its_font(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    assert client.get("/chat/fonts/Inter-SemiBold.ttf").status_code == 200
    assert client.get("/chat/fonts/..%2Fapp.py").status_code == 404
    assert client.get("/chat/fonts/OFL.txt").status_code == 404


def test_chat_filters_bots_and_commands():
    messages = [
        tc.message_from(tc.parse_line(f"@display-name={name} :{name.lower()}!x@x PRIVMSG #c :{text}"))
        for name, text in (("Nightbot", "Follow!"), ("Viewer", "!discord"), ("Viewer", "hi"))
    ]
    settings = {"chat-hidden-users": "NightBot, @someone", "chat-hide-commands": False}
    assert [m["text"] for m in tc.visible(messages, settings)] == ["!discord", "hi"]
    settings["chat-hide-commands"] = True
    assert [m["text"] for m in tc.visible(messages, settings)] == ["hi"]


def test_chat_socket_sends_style_first(data):
    sm.update_settings({"chat-font-size": 26, "chat-bg-opacity": 40, "chat-bg-color": "#102030",
                        "chat-direction": "down", "chat-align": "right"})
    with TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL).websocket_connect("/chat/ws", headers=LOCAL_HOST) as ws:
        style = ws.receive_json()
    assert style["type"] == "style" and style["max"] == 12 and style["fade"] == 45 and style["font"] == 26
    assert style["bg_css"] == "rgba(16, 32, 48, 0.40)"
    assert style["direction"] == "down" and style["align"] == "right"


def test_chat_style_checks_every_value():
    from app.modules import chat_style

    assert chat_style.style({}) == chat_style.style(chat_style.DEFAULTS), "missing settings fall back to the defaults"
    broken = chat_style.style({"chat-font-size": 999, "chat-text-color": "red", "chat-font-family": "<script>",
                               "chat-direction": "sideways", "chat-radius": "x", "chat-emote-size": 50,
                               "chat-shadow": None})
    assert broken["font"] == 72 and broken["text"] == "#FFFFFF" and broken["family"] == "Inter"
    assert broken["direction"] == "up" and broken["radius"] == 12 and broken["emote"] == 1.0 and broken["shadow"] is True
    assert chat_style.style({"chat-text-color": "#ffe08a"})["text"] == "#FFE08A"


def test_chat_can_hide_links():
    messages = [
        tc.message_from(tc.parse_line(f":viewer!x@x PRIVMSG #c :{text}"))
        for text in ("see https://example.com", "free followers at bit.ly/xyz", "www.site.org", "i like google.com",
                     "version 2.5 is out", "hello... world", "gg")
    ]
    shown = [m["text"] for m in tc.visible(messages, {"chat-hide-links": True, "chat-7tv": False})]
    assert shown == ["version 2.5 is out", "hello... world", "gg"]
    assert len(tc.visible(messages, {"chat-7tv": False})) == len(messages)


def test_dark_name_colors_are_lightened():
    assert tc.readable("#000000") != "#000000"
    assert tc.readable("#0000FF") != "#0000FF"
    assert tc.readable("#C8F65A") == "#C8F65A"


_CONTEXT = {
    "params": [
        {"id": "wave", "name": "Wave", "type": "trigger", "min": 0, "max": 1, "hotkey": "", "manual": True},
        {"id": "hat", "name": "Hat", "type": "bool", "min": 0, "max": 1, "hotkey": "F2", "manual": True},
        {"id": "size", "name": "Size", "type": "number", "min": 0, "max": 2, "hotkey": "", "manual": True},
        {"id": "volume", "name": "volume", "type": "number", "min": 0, "max": 1, "hotkey": "", "manual": False},
    ],
    "sequences": [{"id": "dance", "name": "Dance"}],
    "profiles": [{"id": 1, "name": "Fox"}, {"id": 2, "name": "Cat"}],
    "sound_profiles": [{"id": 1, "name": "Mic"}],
}


def _t(key, **kwargs):
    return key


def test_automatic_layout_is_a_grid_of_everything_manual():
    from app.modules import panel_layout as pl

    result = pl.resolve(None, {**_CONTEXT, "chat_enabled": True}, _t)
    assert result["auto"] is True
    main, chat = result["pages"]
    placed = [(w["kind"], w.get("target", w.get("action")), w["x"], w["y"], w["w"], w["h"]) for w in main["widgets"]]
    assert placed == [
        ("button", "wave", 0, 0, 1, 1), ("button", "dance", 1, 0, 1, 1), ("button", "hat", 2, 0, 1, 1),
        ("slider", "size", 0, 1, 4, 1), ("chips", "profile", 0, 2, 4, 1),
    ], "automatic parameters (volume) are never on the panel; one sound profile needs no switcher"
    assert chat["name"] == "panel.chat" and chat["widgets"][0]["kind"] == "chat"
    assert len(pl.resolve(None, _CONTEXT, _t)["pages"]) == 1, "no chat page while the chat is off"


def test_grid_normalize_places_and_resolves():
    from app.modules import panel_layout as pl

    layout = {"pages": [
        {"name": "Main", "cols": 3, "items": [
            {"id": "a", "type": "button", "action": "param", "target": "wave", "label": "Hi!", "color": "#FF6B6B",
             "x": 0, "y": 0, "w": 2, "h": 2},
            {"id": "b", "type": "button", "action": "param", "target": "gone", "x": 2, "y": 0},
            {"id": "c", "type": "button", "action": "param", "target": "hat", "x": 1, "y": 1},
            {"id": "d", "type": "slider", "target": "size", "h": 3, "w": 1},
            {"id": "e", "type": "button", "action": "profile", "target": 2, "color": "#123456"},
            {"type": "bogus"},
            {"id": "f", "type": "label", "text": "", "x": 0, "y": 9},
            {"id": "g", "type": "chat", "x": 0, "y": 10, "w": 3, "h": 2},
            {"id": "h", "type": "meter", "w": 9},
        ]},
        {"cols": 99},
    ]}
    normal = pl.normalize(layout)
    page = normal["pages"][0]
    spots = {i["id"]: (i["x"], i["y"], i["w"], i["h"]) for i in page["items"]}
    assert spots["a"] == (0, 0, 2, 2) and spots["b"] == (2, 0, 1, 1)
    assert spots["c"] == (2, 1, 1, 1), "an overlapping widget moves to the next free cell"
    assert spots["d"][2:] == (1, 3) and spots["h"][2] == 3, "too wide widgets are clamped to the columns"
    assert normal["pages"][1]["cols"] == pl.MAX_COLS
    for one in page["items"]:
        for other in page["items"]:
            assert one is other or not (pl.cells(one) & pl.cells(other))

    widgets = {w["id"]: w for w in pl.resolve(layout, _CONTEXT, _t)["pages"][0]["widgets"]}
    assert set(widgets) == {"a", "c", "d", "e", "h"}
    assert widgets["a"]["label"] == "Hi!" and widgets["a"]["action"] == "trigger" and widgets["a"]["color"] == "#FF6B6B"
    assert widgets["c"]["action"] == "toggle" and widgets["c"]["sub"] == "F2"
    assert widgets["d"]["kind"] == "slider" and widgets["d"]["max"] == 2
    assert widgets["e"]["label"] == "Cat" and widgets["e"]["color"] == ""
    assert widgets["h"]["kind"] == "meter"


def test_free_spot_and_fits():
    from app.modules import panel_layout as pl

    items = [{"id": "a", "x": 0, "y": 0, "w": 3, "h": 1}]
    assert pl.free_spot(items, 4, 1, 1) == (3, 0)
    assert pl.free_spot(items, 4, 2, 1) == (0, 1)
    assert not pl.fits(items, 4, 2, 0, 2, 1)
    assert pl.fits(items, 4, 0, 0, 3, 1, ignore="a")
    assert not pl.fits(items, 4, 3, 0, 2, 1), "past the last column"


def test_panel_state_uses_saved_layout(data):
    sm.update_settings({"panel-layout": {"pages": [{"name": "Only", "items": [{"type": "profiles"}, {"type": "meter"}]}]},
                        "chat-enabled": True, "twitch-channel": "someone"})
    state = wm.panel_state()
    assert [p["name"] for p in state["pages"]] == ["Only"]
    assert [w["kind"] for w in state["pages"][0]["widgets"]] == ["chips", "meter"]
    assert state["chat_shown"] is False and state["meter_shown"] is True
    with TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL).websocket_connect("/panel/ws", headers=LOCAL_HOST) as ws:
        assert ws.receive_json()["type"] == "state"
        assert ws.receive_json()["type"] == "level"
    sm.update_settings({"panel-layout": None})
    assert wm.panel_state()["chat_shown"] is True, "automatic layout gets a chat page"


def test_sockets_end_when_clients_leave(data):
    import time

    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    for path in ("/panel/ws", "/chat/ws", "/ws"):
        with client.websocket_connect(path, headers=LOCAL_HOST) as ws:
            ws.receive_json() if path != "/chat/ws" else None
            assert wm._Feed.active >= 1
        deadline = time.monotonic() + 3
        while wm._Feed.active and time.monotonic() < deadline:
            time.sleep(0.05)
        assert wm._Feed.active == 0, f"{path} kept running after the client left"


def test_silent_panel_client_is_dropped(data, monkeypatch):
    import time

    monkeypatch.setattr(panel, "PANEL_HEARTBEAT_TIMEOUT", 0.6)
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    with client.websocket_connect("/panel/ws", headers=LOCAL_HOST) as ws:
        ws.receive_json()
        deadline = time.monotonic() + 3
        while wm._Feed.active and time.monotonic() < deadline:
            time.sleep(0.05)
        assert wm._Feed.active == 0, "no pings -> the server lets the connection go"


def test_7tv_emotes_replace_whole_words():
    from app.modules import seventv as stv

    emotes = stv.parse_set([
        {"name": "catJAM", "flags": 0, "data": {"flags": 0, "host": {"url": "//cdn.7tv.app/emote/A", "files": [
            {"name": "1x.webp", "format": "WEBP", "width": 32, "height": 32},
            {"name": "2x.webp", "format": "WEBP", "width": 128, "height": 64},
            {"name": "2x.avif", "format": "AVIF", "width": 128, "height": 64}]}}},
        {"name": "RainTime", "flags": 1, "data": {"flags": 256, "host": {"url": "//cdn.7tv.app/emote/B", "files": [
            {"name": "2x.webp", "format": "WEBP", "width": 64, "height": 64}]}}},
        {"name": "broken"},
    ])
    assert emotes["catJAM"] == {"url": "https://cdn.7tv.app/emote/A/2x.webp", "zero_width": False, "ratio": 2.0}
    assert emotes["RainTime"]["zero_width"] and "broken" not in emotes

    message = tc.message_from(tc.parse_line(
        "@display-name=V;emotes=25:0-4 :v!v@v PRIVMSG #c :Kappa hi catJAM RainTime catJAMs  catJAM"))
    out = stv.apply(message, emotes)
    kinds = [(f["type"], f["text"]) for f in out["fragments"]]
    assert kinds == [
        ("emote", "Kappa"), ("text", " hi "), ("emote", "catJAM"), ("text", " "), ("emote", "RainTime"),
        ("text", " catJAMs  "), ("emote", "catJAM"),
    ], "Twitch emotes stay, only whole words match, spacing is kept"
    assert out["fragments"][4]["zero_width"] and out["fragments"][2]["provider"] == "7tv"
    assert stv.apply(message, {}) is message


def test_7tv_toggle_in_visible(monkeypatch):
    from app.modules import seventv as stv

    monkeypatch.setattr(stv.seventv, "emotes", lambda: {"EZ": {"url": "u", "zero_width": False, "ratio": 1}})
    message = tc.message_from(tc.parse_line(":v!v@v PRIVMSG #c :EZ win"))
    assert tc.visible([message], {})[0]["fragments"][0]["type"] == "emote"
    assert tc.visible([message], {"chat-7tv": False})[0]["fragments"][0]["type"] == "text"


def test_roomstate_loads_channel_emotes(monkeypatch):
    from app.modules import seventv as stv

    rooms = []
    monkeypatch.setattr(stv.seventv, "load", lambda room_id, force=False: rooms.append(room_id))
    chat = tc.TwitchChat()
    chat._handle(None, "@emote-only=0;room-id=641972806 :tmi.twitch.tv ROOMSTATE #kaicenat")
    assert rooms == ["641972806"] and chat.room_id == "641972806" and chat.status == "connected"


def test_avatar_widget_in_the_panel(data):
    from app.modules import panel_layout as pl

    layout = {"pages": [{"cols": 4, "items": [{"type": "avatar", "x": 1, "y": 0}]}]}
    widget = pl.resolve(layout, _CONTEXT, _t)["pages"][0]["widgets"][0]
    assert widget["kind"] == "avatar" and (widget["w"], widget["h"]) == (2, 2)
    page = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL).get("/panel").text
    assert '`/widget/${w.slot}` : "/widget"' in page, "the panel shows the OBS widget itself"


def test_an_event_button_calls_the_event_api_and_reaches_the_canvas(data, monkeypatch):
    from app.modules import panel_layout as pl
    from app.modules.events.bus import bus

    layout = {"pages": [{"name": "", "cols": 4, "items": [
        {"id": "b1", "type": "button", "action": "event", "target": "votes-reset", "label": "", "color": "", "x": 0, "y": 0,
         "w": 2, "h": 1}]}]}
    widget = pl.resolve(layout, _CONTEXT, _t)["pages"][0]["widgets"][0]
    assert widget["action"] == "event" and widget["target"] == "votes-reset" and widget["label"] == "votes-reset"
    seen = []
    unsubscribe = bus.subscribe(seen.append, ("api.event",))
    try:
        client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
        assert client.post("/api/event/votes-reset", headers={"X-PNGS-Source": "panel"}).json()["ok"]
    finally:
        unsubscribe()
    import time

    deadline = time.time() + 2
    while not seen and time.time() < deadline:
        time.sleep(0.02)
    assert seen and seen[0]["data"]["name"] == "votes-reset"
    assert "event: (id) =>" in (wm._PANEL_ASSETS / "panel.html").read_text(encoding="utf-8")


def test_widget_images_carry_the_file_version_so_unchanged_ones_are_not_reloaded(data):
    import os

    name = "flicker.png"
    path = sm.paths.IMAGES_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"png")
    assert wm._file_version(path) == path.stat().st_mtime_ns > 0
    first = wm._file_version(path)
    os.utime(path, ns=(first + 5_000_000_000, first + 5_000_000_000))
    assert wm._file_version(path) != first
    assert wm._file_version(path.with_name("missing.png")) == 0
    assert wm._file_version(None) == 0
    page = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL).get("/widget").text
    assert "dataset.url === url" in page and "replaceWith" in page and "visibility: hidden" not in page


FOREIGN = {"origin": "https://evil.example"}


def test_foreign_origin_is_refused_on_http(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    for method in (client.get, client.post):
        assert method("/api/param/x", headers=FOREIGN).status_code == 403
        assert method("/api/event/x", headers=FOREIGN).status_code == 403
    assert client.get("/api/status", headers={"origin": "null"}).status_code == 403
    assert client.get("/api/status", headers={"origin": "http://192.168.77.7:8000"}).status_code == 403


def test_foreign_origin_is_refused_on_sockets(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    for path in ("/panel/ws", "/chat/ws", "/ws", "/tts/ws"):
        with pytest.raises(Exception):
            with client.websocket_connect(path, headers={**LOCAL_HOST, **FOREIGN}) as ws:
                ws.receive_json()


def test_requests_without_origin_and_local_origins_pass(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    assert client.get("/api/status").json()["ok"]
    for origin in ("http://127.0.0.1:8642", "http://localhost:8642", "http://[::1]:8642"):
        assert client.get("/api/status", headers={"origin": origin}).json()["ok"]
    with client.websocket_connect("/panel/ws", headers={**LOCAL_HOST, "origin": "http://localhost:8642"}) as ws:
        assert ws.receive_json()["type"] == "state"


def test_dns_rebinding_host_is_refused(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    assert client.get("/api/status", headers={"host": "evil.example:8642"}).status_code == 403
    assert client.get("/api/status", headers={"host": "evil.example"}).status_code == 403
    with pytest.raises(Exception):
        with client.websocket_connect("/panel/ws", headers={"host": "evil.example"}) as ws:
            ws.receive_json()
    assert client.get("/api/status", headers={"host": "localhost:8642"}).json()["ok"]


def test_cross_site_fetch_is_refused(data):
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    assert client.get("/api/param/x", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.get("/api/status", headers={"sec-fetch-site": "same-origin"}).json()["ok"]
    assert client.get("/api/status", headers={"sec-fetch-site": "none"}).json()["ok"]


def test_lan_panel_origin_matches_its_host(data):
    sm.update_settings({"lan-access": True})
    client = TestClient(wm._APP, base_url="http://192.168.1.5:8642", client=PHONE)
    paired = client.get(f"/panel?token={lan.token()}", follow_redirects=False)
    client.cookies.set(lan.COOKIE, paired.cookies[lan.COOKIE])
    headers = {"origin": "http://192.168.1.5:8642", "x-pngs-source": "panel"}
    assert client.post("/api/profile/1", headers=headers).json()["ok"]
    assert client.post("/api/profile/1", headers={"origin": "https://evil.example"}).status_code == 403


def test_lan_token_query_works_only_on_the_panel_entry(data):
    sm.update_settings({"lan-access": True})
    client = TestClient(wm._APP, base_url="http://192.168.1.5:8642", client=PHONE)
    assert client.get(f"/api/status?token={lan.token()}").status_code == 403
    assert client.get(f"/panel/assets/nosleep.mp4?token={lan.token()}").status_code == 403
    entry = client.get(f"/panel?token={lan.token()}", follow_redirects=False)
    assert entry.status_code == 303 and entry.headers["referrer-policy"] == "no-referrer"
    with pytest.raises(Exception):
        with client.websocket_connect(f"/panel/ws?token={lan.token()}", headers={"host": "192.168.1.5:8642"}) as ws:
            ws.receive_json()


def test_panel_page_sends_no_referrer(data):
    response = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL).get("/panel")
    assert response.headers["referrer-policy"] == "no-referrer"


def test_token_is_kept_in_memory(data, monkeypatch):
    first = lan.ensure_token()
    monkeypatch.setattr(sm, "load_settings", lambda: pytest.fail("the token must come from memory"))
    assert lan.token() == first


def test_json_body_helper():
    import asyncio

    class Fake:
        def __init__(self, raw):
            self.raw = raw

        async def body(self):
            return self.raw

        async def json(self):
            import json

            return json.loads(self.raw)

    run = asyncio.run
    assert run(wm.json_body(Fake(b""))) == {}
    assert run(wm.json_body(Fake(b"{bad"))) == {}
    assert run(wm.json_body(Fake(b"[1]"))) == {}
    assert run(wm.json_body(Fake(b'{"a": 1}'))) == {"a": 1}
