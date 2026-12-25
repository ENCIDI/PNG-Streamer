import threading
import time

import pytest

from app.modules import storage_manager as sm, twitch_chat as tc
from app.modules.events import bus as bus_module
from app.modules.events.actions import ActionRegistry, actions
from app.modules.events.bus import EventBus, bus
from app.modules.events.event import brief, make_event, make_user
from app.modules.events.twitch_irc import events_from


@pytest.fixture
def fresh():
    local = EventBus()
    yield local
    local.stop()


def _collect(target, types=None):
    seen = []
    target.subscribe(seen.append, types)
    return seen


def test_events_arrive_in_order_on_one_thread(fresh):
    threads = set()
    seen = []

    def record(event):
        threads.add(threading.get_ident())
        seen.append(event["data"]["n"])

    fresh.subscribe(record)
    workers = [threading.Thread(target=lambda k=k: fresh.publish(make_event(f"s{k}", "x", data={"n": k})))
               for k in range(20)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert fresh.drain()
    assert sorted(seen) == list(range(20)) and len(threads) == 1
    assert threading.get_ident() not in threads


def test_type_filter_unsubscribe_and_failing_subscriber(fresh):
    chat = _collect(fresh, ["chat.message"])
    every = _collect(fresh)
    fresh.subscribe(lambda e: 1 / 0)
    fresh.publish(make_event("twitch", "chat.message", text="hi"))
    fresh.publish(make_event("twitch", "follow"))
    assert fresh.drain()
    assert [e["type"] for e in chat] == ["chat.message"]
    assert [e["type"] for e in every] == ["chat.message", "follow"], "a broken subscriber does not stop the others"
    stop = fresh.subscribe(chat.append)
    stop()
    fresh.publish(make_event("twitch", "chat.message"))
    assert fresh.drain() and len(chat) == 2


def test_flood_and_depth_limits(fresh, monkeypatch):
    monkeypatch.setattr(bus_module, "FLOOD_PER_SECOND", 5)
    seen = _collect(fresh)
    accepted = [fresh.publish(make_event("spam", "x")) for _ in range(8)]
    assert accepted == [True] * 5 + [False] * 3
    assert fresh.publish(make_event("other", "x")), "other sources are not affected"
    parent = make_event("events", "x")
    parent["depth"] = bus_module.MAX_DEPTH
    assert not fresh.publish(make_event("events", "y"), parent=parent)
    child = make_event("events", "z")
    test_parent = make_event("events", "x", test=True)
    assert fresh.publish(child, parent=test_parent) and child["test"] and child["depth"] == 1
    assert fresh.drain() and len(seen) == 7


def test_irc_lines_become_events():
    def ev(line):
        return {e["type"]: e for e in events_from(tc.parse_line(line))}

    said = ev("@id=m1;user-id=9;display-name=Vasya;color=#FF0000;badges=subscriber/6;first-msg=1 "
              ":vasya!v@v PRIVMSG #chan :!Tomato please")
    assert set(said) == {"chat.message", "chat.command"}
    command = said["chat.command"]
    assert command["data"]["command"] == "!tomato" and command["data"]["argument"] == "please"
    assert command["user"] == {"id": "9", "login": "vasya", "name": "Vasya", "color": "#FF0000", "roles": ["subs"]}
    assert said["chat.message"]["data"]["first"] and said["chat.message"]["data"]["channel"] == "chan"
    cheer = ev("@bits=250;display-name=Rich :rich!r@r PRIVMSG #c :!hat Cheer250")
    assert cheer["cheer"]["amount"] == 250 and cheer["chat.command"]["data"]["bits"] == 250
    resub = ev("@msg-id=resub;login=fan;msg-param-cumulative-months=7;msg-param-sub-plan=1000 "
               ":tmi.twitch.tv USERNOTICE #c :hi")["resub"]
    assert resub["amount"] == 7 and resub["user"]["login"] == "fan" and resub["text"] == "hi"
    mass = ev("@msg-id=submysterygift;login=g;msg-param-mass-gift-count=5 :tmi.twitch.tv USERNOTICE #c")["gift"]
    assert mass["amount"] == 5 and mass["data"]["mass"]
    single = ev("@msg-id=subgift;login=g;msg-param-community-gift-id=77;msg-param-recipient-display-name=Lucky "
                ":tmi.twitch.tv USERNOTICE #c")["gift"]
    assert single["amount"] == 1 and single["data"]["part_of_mass"] and single["data"]["recipient"] == "Lucky"
    raid = ev("@msg-id=raid;login=r;msg-param-displayName=Raider;msg-param-viewerCount=42 "
              ":tmi.twitch.tv USERNOTICE #c")["raid"]
    assert raid["amount"] == 42 and raid["user"]["name"] == "Raider"
    deleted = ev("@login=bad;target-msg-id=m1 :tmi.twitch.tv CLEARMSG #c :oops")["chat.deleted"]
    assert deleted["data"]["message_id"] == "m1"
    assert ev(":tmi.twitch.tv CLEARCHAT #c :baduser")["chat.cleared"]["data"]["login"] == "baduser"
    assert ev("@msg-id=announcement :tmi.twitch.tv USERNOTICE #c :hello") == {}
    mod = ev("@badges=broadcaster/1 :me!m@m PRIVMSG #c :hey")["chat.message"]
    assert mod["user"]["roles"] == ["broadcaster", "mods", "subs", "vip"]


def test_chat_client_publishes_to_the_bus():
    seen = _collect(bus, ["chat.message", "chat.deleted"])
    client = tc.TwitchChat()
    client._handle(None, "@id=a1;display-name=Ann :ann!a@a PRIVMSG #c :hello")
    client._handle(None, "@target-msg-id=a1 :tmi.twitch.tv CLEARMSG #c :hello")
    assert bus.drain()
    assert [e["type"] for e in seen[-2:]] == ["chat.message", "chat.deleted"]
    assert len(client.snapshot()) == 0, "the overlay drops the deleted message as before"


def test_the_log_line_keeps_no_private_text():
    event = make_event("twitch", "chat.message", make_user(login="secret_name"), "my password is 123", amount=5)
    line = brief(event)
    assert "secret" not in line and "password" not in line and "18 chars" in line and "5" in line


def test_action_registry():
    registry = ActionRegistry()
    calls = []
    registry.register("say", lambda props, event: calls.append((props["text"], event)) or True)
    registry.register("broken", lambda props, event: 1 / 0)
    assert registry.run("say", {"text": "hi"}) and calls == [("hi", None)]
    assert not registry.run("broken") and not registry.run("missing")
    assert {"avatar.fire", "avatar.set", "avatar.sequence", "profile.image", "profile.sound",
            "event.publish"} <= set(actions.names())


def test_profile_actions_and_profile_events(env):
    sm.init_storage()
    target = sm.create_profile("Second", {})["id"]
    seen = _collect(bus, ["profile.changed"])
    assert actions.run("profile.image", {"profile": str(target)})
    assert sm.load_settings()["settings"]["active-image-profile-id"] == target
    assert bus.drain()
    assert seen and seen[-1]["data"] == {"kind": "image", "profile": target}
    assert not actions.run("profile.image", {"profile": "no such profile"})


def test_event_publish_action_chains_with_depth():
    seen = _collect(bus, ["custom.wave"])
    parent = make_event("events", "x")
    assert actions.run("event.publish", {"name": "wave", "data": {"n": 1}}, parent)
    assert not actions.run("event.publish", {"name": ""})
    assert bus.drain()
    assert seen[-1]["data"] == {"n": 1} and seen[-1]["depth"] == 1


def test_api_event_route(env):
    from fastapi.testclient import TestClient

    from app.modules import web_manager as wm

    sm.init_storage()
    seen = _collect(bus, ["api.event", "api.call", "panel.button"])
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=("127.0.0.1", 5000))
    assert client.get("/api/event/rain?count=3").json() == {"ok": True, "event": "rain"}
    assert client.post("/api/event/rain", json={"who": "bot"}).json()["ok"]
    assert client.get("/api/event/" + "x" * 65).status_code == 400
    assert client.post("/api/profile/1", headers={"X-PNGS-Source": "panel"}).json()["ok"]
    assert client.post("/api/profile/1").json()["ok"]
    assert bus.drain()
    assert seen[0]["data"] == {"count": "3", "name": "rain"} and seen[1]["data"] == {"who": "bot", "name": "rain"}
    assert [(e["type"], e["data"]["kind"]) for e in seen[2:]] == [("panel.button", "profile"), ("api.call", "profile")]


def test_drain_waits_for_slow_subscribers(fresh):
    done = []
    fresh.subscribe(lambda e: (time.sleep(0.2), done.append(1)))
    fresh.publish(make_event("s", "x"))
    assert fresh.drain(2) and done == [1]


def test_hotkeys_go_through_the_bus(env, monkeypatch):
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    from app.ui import hotkeys

    app = QApplication.instance() or QApplication([])
    sm.init_storage()
    monkeypatch.setattr(hotkeys, "SUPPORTED", False)
    manager = hotkeys.HotkeyManager()
    pressed = []
    manager.triggered.connect(lambda param, slot: pressed.append(param))
    seen = _collect(bus, ["key.down"])
    hotkeys.publish_hotkey("Ctrl+Shift+1", "wave")
    assert bus.drain()
    for _ in range(5):
        QCoreApplication.processEvents()
    assert pressed == ["wave"]
    assert seen[-1]["source"] == "hotkey" and seen[-1]["data"] == {"hotkey": "Ctrl+Shift+1", "param": "wave"}
    manager.stop()
    hotkeys.publish_hotkey("Ctrl+Shift+1", "wave")
    assert bus.drain()
    QCoreApplication.processEvents()
    assert pressed == ["wave"], "a stopped manager no longer listens"
    assert app is not None


def test_hotkeys_cover_every_running_avatar(env, monkeypatch):
    from app.modules import slots
    from app.ui import hotkeys

    monkeypatch.setattr(slots, "ids", lambda enabled_only=True: [1, 2])
    monkeypatch.setattr(slots, "image_profile", lambda slot_id=1: {"slot": slot_id})
    params = {1: [{"id": "wave", "type": "trigger", "hotkey": "F2"}],
              2: [{"id": "hat", "type": "bool", "hotkey": "F3"}, {"id": "wave", "type": "trigger", "hotkey": "F2"},
                  {"id": "hold", "type": "bool", "hotkey": "F4", "hotkey_mode": "hold"}]}
    monkeypatch.setattr("app.modules.studio_bridge.bound_params", lambda profile: params[profile["slot"]])
    assert hotkeys.collect_bindings() == {"F2": "wave", "F3": "2|hat"}, "the first avatar keeps a shared key"
    assert hotkeys.decode_binding("2|hat") == (2, "hat") and hotkeys.decode_binding("wave") == (1, "wave")
    held = hotkeys.collect_held()
    assert held[1] == {} and list(held[2]) == ["hold"]
    seen = []
    from app.modules.events.bus import bus

    bus.subscribe(seen.append, ("key.down",))
    hotkeys.publish_hotkey("F3", "2|hat")
    time = __import__("time")
    deadline = time.time() + 2
    while not seen and time.time() < deadline:
        time.sleep(0.01)
    assert seen[-1]["data"] == {"hotkey": "F3", "param": "hat", "slot": 2}
