import pytest

from app.modules import storage_manager as sm, twitch_chat as tc, web_manager as wm

LOCAL = ("127.0.0.1", 5000)
PHONE = ("192.168.1.50", 5000)


@pytest.fixture
def data(env):
    sm.init_storage()


def test_chat_events_from_irc_lines():
    from app.studio.chat_triggers import event_from

    def ev(line):
        return event_from(tc.parse_line(line))

    command = ev("@display-name=Vasya;badges=subscriber/6 :vasya!v@v PRIVMSG #c :!Tomato please")
    assert command["event"] == "command" and command["command"] == "!tomato" and command["argument"] == "please"
    assert "subs" in command["roles"]
    assert ev(":v!v@v PRIVMSG #c :just talking") is None
    bits = ev("@bits=250;display-name=Rich :rich!r@r PRIVMSG #c :Cheer250 nice")
    assert bits["event"] == "bits" and bits["amount"] == 250
    sub = ev("@msg-id=resub;login=fan;msg-param-cumulative-months=7 :tmi.twitch.tv USERNOTICE #c :hi")
    assert sub["event"] == "sub" and sub["amount"] == 7 and sub["user"] == "fan"
    gift = ev("@msg-id=submysterygift;login=g;msg-param-mass-gift-count=5 :tmi.twitch.tv USERNOTICE #c")
    assert gift["event"] == "gift" and gift["amount"] == 5
    raid = ev("@msg-id=raid;login=r;msg-param-displayName=Raider;msg-param-viewerCount=42 :tmi.twitch.tv USERNOTICE #c")
    assert raid["event"] == "raid" and raid["amount"] == 42 and raid["name"] == "Raider"
    mod = ev("@badges=moderator/1;mod=1 :m!m@m PRIVMSG #c :!hat")
    assert {"mods", "vip"} <= mod["roles"]


def test_chat_trigger_rules_and_cooldowns(monkeypatch):
    from app.studio import chat_triggers as ct

    runner = ct.ChatTriggers()
    inputs = [
        {"id": "tomato", "name": "Tomato", "type": "trigger", "source": "chat",
         "chat": {"event": "command", "command": "tomato", "who": "all", "cooldown": 0, "user_cooldown": 30}},
        {"id": "hat", "name": "Hat", "type": "bool", "source": "chat",
         "chat": {"event": "command", "command": "!hat", "who": "subs", "cooldown": 0, "user_cooldown": 0}},
        {"id": "party", "name": "Party", "type": "trigger", "source": "chat",
         "chat": {"event": "bits", "minimum": 100, "cooldown": 60, "user_cooldown": 0}},
    ]
    monkeypatch.setattr(runner, "bound_inputs", lambda: inputs)
    fired = []
    fire = lambda pid: fired.append(pid) or True  # noqa: E731

    def say(text, user="viewer", badges=""):
        return ct.event_from(tc.parse_line(f"@badges={badges};display-name={user} :{user}!x@x PRIVMSG #c :{text}"))

    assert runner.handle(say("!tomato"), fire) == ["tomato"]
    assert runner.handle(say("!tomato"), fire) == [], "the same viewer waits 30 s"
    assert runner.handle(say("!tomato", "other"), fire) == ["tomato"], "another viewer may"
    assert runner.handle(say("!hat"), fire) == [], "subscribers only"
    assert runner.handle(say("!hat", "subby", "subscriber/1"), fire) == ["hat"]
    small = ct.event_from(tc.parse_line("@bits=50;display-name=Rich :rich!x@x PRIVMSG #c :Cheer50"))
    assert runner.handle(small, fire) == [], "below the minimum"
    cheer = ct.event_from(tc.parse_line("@bits=100;display-name=Rich :rich!x@x PRIVMSG #c :Cheer100"))
    assert runner.handle(cheer, fire) == ["party"]
    assert runner.handle(cheer, fire) == [], "60 s cooldown for everyone"
    assert fired == ["tomato", "tomato", "hat", "party"]
    assert runner.log[0]["blocked"] == "cooldown" and runner.log[0]["input"] == "Party"


def test_chat_trigger_fires_the_avatar_from_a_chat_line(data, monkeypatch):
    from app.studio import chat_triggers as ct
    from app.studio import convert, project as pj
    from app.studio.service import service

    avatar = convert.create_from_simple(sm.get_profile_by_id(1), "classic")
    doc = pj.load(avatar)
    doc["params"].append({"id": "wave", "name": "Wave", "type": "trigger"})
    pj.save(avatar, doc)
    profile = sm.get_profile_by_id(1)
    profile.update(mode="advanced", avatar=avatar,
                   bindings={"wave": {"source": "chat", "chat": {"event": "command", "command": "!wave", "cooldown": 0}}})
    sm.update_profile(profile)
    service._tick(16)
    fired = []
    monkeypatch.setattr(service, "fire", lambda key: fired.append(key) or True)
    chat = tc.TwitchChat()
    chat._handle(None, "@display-name=Ann :ann!a@a PRIVMSG #c :!wave hi")
    from app.modules.events.bus import bus

    assert bus.drain()
    assert fired == ["wave"]
    assert ct.triggers.log[0]["name"] == "Ann" and ct.triggers.log[0]["fired"]
    assert any(p["id"] == "wave" and p["manual"] for p in wm.panel_state()["params"]), "chat inputs can be pressed too"


def test_each_slot_runs_its_own_avatar(data):
    from app.modules import slots
    from app.studio import convert
    from app.studio.service import service, service_for, stop_all, sync_slots

    avatar = convert.create_from_simple(sm.get_profile_by_id(1), "classic")
    fox = sm.create_profile("Fox", {"mode": "advanced", "avatar": avatar})
    slots.add("Fox", image=fox["id"])
    second = service_for(2)
    assert second is service_for(2) and second is not service and second.slot_id == 2
    second._tick(16)
    service._tick(16)
    assert second.frame() is not None and second.avatar_id() == avatar
    assert service.frame() is None, "slot 1 still shows the simple sample profile"
    sync_slots([1])
    assert service_for(2) is not second, "a stopped slot gets a fresh avatar next time"
    stop_all()


def test_every_avatar_follows_the_mouse(data):
    from app.studio.service import service, service_for

    service.set_mouse(0.5, -0.25)
    assert service_for(3)._shared_mouse() == (0.5, -0.25)
