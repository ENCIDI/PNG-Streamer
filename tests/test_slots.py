import time

import numpy
import pytest
from fastapi.testclient import TestClient

from app.modules import audio_capture, audio_manager as am, logic_manager as lm, slots, storage_manager as sm
from app.modules.events.bus import bus

LOCAL = ("127.0.0.1", 5000)
LOCAL_HOST = {"host": "127.0.0.1:8642"}


@pytest.fixture
def data(env, monkeypatch):
    sm.init_storage()
    started = []
    monkeypatch.setattr(am.AudioSource, "start", lambda self, kind="mic", device=None, target="":
                        started.append((self.name, kind, device, target)))
    monkeypatch.setattr(am, "start_monitor", lambda device_id=None: started.append(("main", "mic", device_id, "")))
    yield started
    slots.audio.stop()


def _client():
    from app.modules import web_manager as wm

    return TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)


def test_first_slot_is_the_active_profiles(data):
    assert slots.list_slots() == [{"id": 1, "name": "", "enabled": True, "image-profile": 1, "sound-profile": 1}]
    assert slots.image_profile(1)["id"] == 1 and slots.sound_profile(1)["id"] == 1
    assert slots.get(2) is None and slots.image_profile(5) is None


def test_add_change_rename_disable_remove(data):
    second_image = sm.create_profile("Fox", {})["id"]
    second = slots.add("Friend", image=second_image)
    assert second["id"] == 2 and slots.image_profile(2)["name"] == "Fox"
    assert slots.ids() == [1, 2]
    seen = []
    bus.subscribe(seen.append, ["profile.changed"])
    assert slots.set_profiles(2, image=1)
    assert slots.get(2)["image-profile"] == 1
    assert not slots.set_profiles(2, image=999) and not slots.set_profiles(9, image=1)
    assert bus.drain() and seen[-1]["data"] == {"kind": "image", "profile": 1, "slot": 2}
    assert slots.update(2, name="Pal", enabled=False)
    assert slots.get(2)["name"] == "Pal" and slots.ids() == [1] and slots.ids(enabled_only=False) == [1, 2]
    assert slots.update(1, name="Me", enabled=False) and slots.get(1)["enabled"], "the first slot stays on"
    assert slots.get(1)["name"] == "Me"
    assert not slots.remove(1) and slots.remove(2) and slots.get(2) is None
    assert slots.set_profiles(1, image=second_image)
    assert sm.load_settings()["settings"]["active-image-profile-id"] == second_image


def test_slot_limit(data):
    for _ in range(slots.MAX_SLOTS - 1):
        assert slots.add() is not None
    assert slots.add() is None and len(slots.list_slots()) == slots.MAX_SLOTS


def test_broken_slot_setting_is_ignored(data):
    sm.update_settings({"slots": ["junk", {"id": "x"}, {"id": 3, "image-profile": "2"}, {"id": 3}]})
    assert [s["id"] for s in slots.list_slots()] == [1, 3]


def test_slots_share_and_split_sound_sources(data):
    night = sm.create_sound_profile("Night")
    slots.add(sound=1)
    slots.add(sound=night["id"])
    slots.add(sound=night["id"])
    assert slots.audio.source(1) is am.main and slots.audio.source(2) is am.main, "same profile as slot 1"
    third, fourth = slots.audio.source(3), slots.audio.source(4)
    assert third is fourth and third is not am.main, "one source per profile"
    assert [s for s in data if s[0].startswith("profile-")] == [(f"profile-{night['id']}", "mic", None, "")]
    slots.update(3, enabled=False)
    slots.update(4, enabled=False)
    time.sleep(0.02)
    sm.update_settings({"touch": 1})
    assert slots.audio.source(3) is am.main and not slots.audio._sources, "unused sources stop"


def test_source_settings_and_kinds(data):
    profile = {"source": "app", "app": "Discord.exe", "microphone": 3}
    assert am.source_spec(profile) == ("app", None, "Discord.exe")
    assert am.source_spec({"source": "system", "output-device": "Speakers"}) == ("system", None, "Speakers")
    assert am.source_spec({"source": "bogus", "microphone": 3}) == ("mic", 3, "")
    assert sm.list_sound_profiles()[0]["source"] == "mic", "old profiles stay on the microphone"


def test_audio_source_levels_gates_and_silence():
    source = am.AudioSource("t")
    loud = numpy.full(480, 0.5, dtype=numpy.float32)
    for _ in range(30):
        source.feed(loud)
    assert source.volume() > 80
    source.configure({"unnoised": True, "noise-algorithm": "fixed", "noise-threshold": 95})
    for _ in range(60):
        source.feed(loud)
    assert source.volume() < 1, "below the fixed gate"
    source.kind = "system"
    source.configure({})
    for _ in range(30):
        source.feed(loud)
    source._last_block = time.monotonic() - 1
    assert source.volume() == 0, "a loopback that stopped sending is silent, not stuck"
    assert am.level_of(numpy.zeros(10)) == 0 and am.level_of(numpy.ones(10)) == 100
    assert am.level_of(numpy.full(10, numpy.nan)) == 0 and am.level_of(numpy.full(10, numpy.inf)) == 0
    broken = am.AudioSource("broken")
    broken.feed(numpy.full(10, numpy.nan))
    broken.feed(numpy.ones(10))
    assert broken.volume() > 0
    broken._volume = float("nan")
    assert broken.volume() == 0
    broken.set_volume(float("nan"))
    assert broken.volume() == 0


def test_capture_failure_is_reported(monkeypatch):
    def broken(target, feed):
        raise OSError("nope")

    monkeypatch.setattr(audio_capture, "open_system", broken)
    monkeypatch.setattr(audio_capture, "supported", lambda: {"system": True, "app": True})
    source = am.AudioSource("t")
    source.start("system", None, "")
    assert source.status() == "failed"

    class Waiting:
        waiting = True

        def stop(self):
            pass

    monkeypatch.setattr(audio_capture, "open_app", lambda target, feed: Waiting())
    source.start("app", None, "Game.exe")
    assert source.status() == "waiting"
    source.stop()


def test_simple_slots_blink_on_their_own_timers(data):
    profile = sm.get_profile_by_id(1)
    profile["blink"] = {"interval-min-ms": 1, "interval-max-ms": 1, "duration-ms": 1000}
    first = lm.compute_state(volume=0, profile=profile, slot=1)
    time.sleep(0.01)
    assert lm.compute_state(volume=0, profile=profile, slot=1)["blink"]
    lm._BLINKS.pop(2, None)
    assert not lm.compute_state(volume=0, profile=profile, slot=2)["blink"], "slot 2 starts its own timer"
    assert first["profile"] == 1


def test_widget_and_api_per_slot(data):
    fox = sm.create_profile("Fox", {})
    slots.add("Friend", image=fox["id"])
    client = _client()
    assert client.get("/widget/2").status_code == 200
    assert client.get("/widget/7").status_code == 404
    status = client.get("/api/status?slot=2").json()
    assert status["slot"] == 2 and status["profile"]["name"] == "Fox" and len(status["slots"]) == 2
    assert client.get("/api/status?slot=9").status_code == 404
    assert client.get("/api/status").json()["slot"] == 1
    assert client.post("/api/profile/1?slot=2").json() == {"ok": True, "profile": {"id": 1, "name": "sample"}, "slot": 2}
    assert slots.get(2)["image-profile"] == 1 and lm.active_image_profile_id() == 1
    assert client.post(f"/api/profile/{fox['id']}").json()["slot"] == 1
    assert lm.active_image_profile_id() == fox["id"]
    assert client.post("/api/param/x?slot=2").status_code == 409
    with client.websocket_connect("/ws?slot=2", headers=LOCAL_HOST) as ws:
        assert ws.receive_json()["type"] == "simple"
    with pytest.raises(Exception):
        with client.websocket_connect("/ws?slot=9", headers=LOCAL_HOST) as ws:
            ws.receive_json()


def test_widget_page_reads_its_slot():
    from app.modules import web_manager as wm

    assert 'location.pathname.split("/")[2]' in wm._WIDGET_HTML and "/ws?slot=" in wm._WIDGET_HTML
