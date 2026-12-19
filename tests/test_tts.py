import time
from pathlib import Path

import numpy
import pytest

from app.modules import audio_manager as am, storage_manager as sm
from app.modules.events.event import make_event, make_user
from app.modules.tts import engines, filters, service


@pytest.fixture
def voice(env, monkeypatch):
    sm.init_storage()
    sm.update_settings({"tts-enabled": True, "tts-delay": 0, "tts-user-cooldown": 0, "tts-gap": 0})
    spoken = []

    class Fake(engines.Engine):
        id = "fake"
        name = "Fake"

        def available(self):
            return True

        def voices(self):
            return [{"id": "fake:one", "name": "One", "language": "en-US"}]

        def synthesize(self, text, voice, rate, pitch):
            spoken.append(text)
            return numpy.full(1600, 0.5, dtype=numpy.float32), 16000

    monkeypatch.setattr(engines, "ENGINES", {"fake": Fake()})
    monkeypatch.setattr(engines, "_voices_cache", {})
    speaker = service.Speaker()
    monkeypatch.setattr(service, "speaker", speaker)
    monkeypatch.setattr(speaker, "_open", lambda output, rate: None)
    monkeypatch.setattr(service, "BLOCK_SECONDS", 0.001)
    yield speaker, spoken
    speaker.stop()


def _wait(check, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def chat(text, login="viewer", roles=(), message_id="m1", emotes=""):
    words = text.split(" ", 1)
    data = {"message_id": message_id, "emotes": emotes}
    if text.startswith("!"):
        data.update(command=words[0].lower(), argument=words[1] if len(words) > 1 else "")
    return make_event("twitch", "chat.command" if text.startswith("!") else "chat.message",
                      make_user("1", login, login.title(), roles=roles), text, data=data)


def test_filters():
    settings = {"tts-link-word": "link", "tts-max-length": 40, "tts-too-long": "cut", "tts-banned": "bad, worse"}
    assert filters.clean("look www.site.com now", settings=settings) == "look link now"
    assert filters.clean("hiiiiiiiii", settings=settings) == "hiii"
    assert filters.clean("this is bad", settings=settings) is None
    assert filters.clean("this is bad", settings={**settings, "tts-banned-mode": "remove"}) == "this is"
    assert filters.clean("Kappa Kappa hello", ["Kappa"], settings) == "hello"
    assert filters.clean("Kappa", ["Kappa"], settings) is None, "nothing left to read"
    long = filters.clean("word " * 30, settings=settings)
    assert len(long) <= 40 and not long.endswith("wor")
    assert filters.clean("word " * 30, settings={**settings, "tts-too-long": "skip"}) is None
    assert filters.emote_words("Kappa hi Kappa", "25:0-4,9-13") == ["Kappa", "Kappa"]
    assert filters.sentences("One. Two! " + "x " * 120, 60)[0] == "One."


def test_reads_the_tts_command_and_names(voice):
    speaker, spoken = voice
    speaker.start()
    speaker.handle(chat("!tts hello there", "ann"))
    speaker.handle(chat("just chatting"))
    assert _wait(lambda: spoken == ["Ann: hello there"])
    sm.update_settings({"tts-read-chat": True, "tts-read-names": False})
    speaker.handle(chat("just chatting", message_id="m2"))
    speaker.handle(chat("!other command", message_id="m3"))
    assert _wait(lambda: spoken[-1] == "just chatting") and len(spoken) == 2


def test_moderation_delay_drops_deleted_messages(voice):
    speaker, spoken = voice
    sm.update_settings({"tts-read-chat": True, "tts-delay": 0.4})
    speaker.start()
    speaker.handle(chat("delete me", "troll", message_id="bad"))
    speaker.handle(chat("keep me", "nice", message_id="good"))
    speaker.handle(make_event("twitch", "chat.deleted", data={"message_id": "bad"}))
    assert _wait(lambda: spoken)
    time.sleep(0.2)
    assert spoken == ["Nice: keep me"]
    speaker.handle(chat("banned soon", "troll2", message_id="x"))
    speaker.handle(make_event("twitch", "chat.cleared", data={"login": "troll2"}))
    time.sleep(0.7)
    assert spoken == ["Nice: keep me"]


def test_roles_cooldowns_hidden_users_and_mod_skip(voice, monkeypatch):
    speaker, spoken = voice
    sm.update_settings({"tts-who": "subs", "tts-user-cooldown": 60, "chat-hidden-users": "nightbot"})
    speaker.handle(chat("!tts not a sub", "pleb"))
    speaker.handle(chat("!tts I am", "sub", ("subs",), message_id="a"))
    speaker.handle(chat("!tts again", "sub", ("subs",), message_id="b"))
    speaker.handle(chat("!tts bot", "nightbot", ("subs",), message_id="c"))
    assert [i.text for i in speaker.queue] == ["Sub: I am"]
    skipped = []
    monkeypatch.setattr(speaker, "skip", lambda: skipped.append(1))
    speaker.handle(chat("!skip", "viewer"))
    speaker.handle(chat("!skip", "mod", ("mods",)))
    assert skipped == [1]


def test_queue_priority_and_limit(voice):
    speaker, spoken = voice
    sm.update_settings({"tts-read-chat": True, "tts-queue": 2})
    speaker.handle(chat("one", "a", message_id="1"))
    speaker.handle(chat("two", "b", message_id="2"))
    speaker.handle(make_event("plugin", "donation", make_user(name="Rich"), "big money", amount=500))
    assert [i.text for i in speaker.queue] == ["B: two", "Rich: big money"], "the oldest chat line gives way"
    speaker.start()
    assert _wait(lambda: len(spoken) == 2)
    assert spoken[0] == "Rich: big money", "donations first"


def test_rewards_bits_and_disabled(voice):
    speaker, spoken = voice
    sm.update_settings({"tts-reward": "Say it", "tts-bits": 100})
    reward = make_event("twitch", "reward", make_user(name="Fan"), "from a reward", data={"reward": "say it"})
    other = make_event("twitch", "reward", make_user(name="Fan"), "other", data={"reward": "Hat"})
    small = make_event("twitch", "cheer", make_user(name="Cheap"), "Cheer50 hi", amount=50)
    big = make_event("twitch", "cheer", make_user(name="Rich"), "Cheer200 hello", amount=200)
    for event in (reward, other, small, big):
        speaker.handle(event)
    assert [i.text for i in speaker.queue] == ["Fan: from a reward", "Rich: hello"]
    speaker.clear()
    sm.update_settings({"tts-enabled": False})
    speaker.handle(reward)
    assert speaker.queue == []


def test_voice_moves_tts_sources_and_actions(voice):
    from app.modules.events.actions import actions

    speaker, spoken = voice
    mouth = am.AudioSource("bot")
    mouth.start("tts")
    levels = []
    speaker.start()
    assert actions.run("tts.say", {"text": "from the canvas"})
    deadline = time.time() + 3
    while time.time() < deadline and not spoken:
        levels.append(mouth.volume())
        time.sleep(0.005)
    assert _wait(lambda: spoken == ["from the canvas"])
    assert max(levels + [mouth.volume()]) > 0 or mouth._last_block > 0
    mouth.stop()
    assert mouth not in am._TTS_SOURCES


def test_api_routes(voice):
    from fastapi.testclient import TestClient

    from app.modules import web_manager as wm

    speaker, spoken = voice
    client = TestClient(wm._APP, client=("127.0.0.1", 5000))
    assert client.get("/api/tts/say?text=hello").json()["queued"]
    assert client.get("/api/tts/say").status_code == 400
    assert client.post("/api/tts/pause").json()["paused"]
    assert client.post("/api/tts/clear").json()["queue"] == 0
    assert "AudioContext" in client.get("/tts").text


def test_engines_fall_back_by_script(monkeypatch):
    calls = []

    class Picky(engines.Engine):
        id = "picky"

        def available(self):
            return True

        def voices(self):
            return [{"id": "picky:en", "name": "En", "language": "en-US"},
                    {"id": "picky:ru", "name": "Ru", "language": "ru-RU"}]

        def synthesize(self, text, voice, rate, pitch):
            calls.append(voice)
            empty = voice.endswith("en") and any("Ѐ" <= c <= "ӿ" for c in text)
            return numpy.zeros(0 if empty else 10, dtype=numpy.float32), 16000

    monkeypatch.setattr(engines, "ENGINES", {"picky": Picky()})
    monkeypatch.setattr(engines, "_voices_cache", {})
    samples, _ = engines.synthesize("Привет", "picky:en")
    assert len(samples) == 10 and calls == ["picky:en", "picky:ru"]
    assert engines.script_language("hello") == "en" and engines.script_language("日本") == "zh"


def test_real_windows_voices_speak():
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows voices")
    found = [v for v in engines.voices(refresh=True) if v["id"].startswith(("onecore:", "sapi:"))]
    if not found:
        pytest.skip("no voices installed")
    samples, rate = engines.synthesize("test", found[0]["id"])
    assert len(samples) > rate // 10 and rate >= 8000


@pytest.fixture
def neural_dir(env, monkeypatch, tmp_path):
    from app.modules.tts import neural

    sm.init_storage()
    folder = tmp_path / "voices"
    monkeypatch.setattr(neural, "voices_dir", lambda: folder)
    (folder / "espeak-ng-data").mkdir(parents=True)
    for name in ("vits-piper-ru_RU-dmitri-medium-int8", "vits-piper-en_US-amy-medium-int8"):
        (folder / name).mkdir()
        (folder / name / (name + ".onnx")).write_bytes(b"x")
        (folder / name / "tokens.txt").write_text("a 1", encoding="utf-8")
    (folder / "broken").mkdir()
    return folder


@pytest.fixture
def fake_sherpa(monkeypatch):
    import sys
    import types

    made = []

    class Audio:
        def __init__(self, count):
            self.samples = [0.1] * count
            self.sample_rate = 22050

    class Tts:
        def __init__(self, config):
            self.config = config
            self.calls = []
            made.append(self)

        def generate(self, text, sid=0, speed=1.0):
            self.calls.append((text, speed))
            return Audio(len(text) * 100)

    module = types.SimpleNamespace(
        OfflineTts=Tts,
        OfflineTtsConfig=lambda **kw: types.SimpleNamespace(**kw),
        OfflineTtsModelConfig=lambda **kw: types.SimpleNamespace(**kw),
        OfflineTtsVitsModelConfig=lambda **kw: types.SimpleNamespace(**kw))
    monkeypatch.setitem(sys.modules, "sherpa_onnx", module)
    return made


def test_neural_voices_are_listed_from_the_folder(neural_dir, fake_sherpa):
    from app.modules.tts import neural

    engine = neural.Neural()
    found = engine.voices()
    assert [v["id"] for v in found] == ["neural:en_US-amy-medium", "neural:ru_RU-dmitri-medium"]
    assert {v["language"] for v in found} == {"en-US", "ru-RU"}
    assert engine.available()


def test_neural_engine_loads_once_speaks_and_unloads_when_idle(neural_dir, fake_sherpa, monkeypatch):
    from app.modules.tts import neural

    engine = neural.Neural()
    samples, rate = engine.synthesize("hello", "neural:en_US-amy-medium", 1.5, 1.0)
    assert rate == 22050 and len(samples) == 500 and samples.dtype == numpy.float32
    engine.synthesize("again", "neural:en_US-amy-medium", 1.0, 1.0)
    assert len(fake_sherpa) == 1 and fake_sherpa[0].calls == [("hello", 1.5), ("again", 1.0)]
    assert engine.loaded() == ["en_US-amy-medium"]
    clock = time.monotonic() + neural.IDLE_SECONDS + 5
    monkeypatch.setattr(neural.time, "monotonic", lambda: clock)
    engine.synthesize("x", "neural:ru_RU-dmitri-medium", 1.0, 1.0)
    assert engine.loaded() == ["ru_RU-dmitri-medium"]
    engine.unload()
    assert engine.loaded() == []
    with pytest.raises(RuntimeError):
        engine.synthesize("x", "neural:missing", 1.0, 1.0)


def test_neural_voice_needs_espeak_data_and_non_ascii_paths_get_a_plain_copy(neural_dir, fake_sherpa, monkeypatch, tmp_path):
    import shutil

    from app.modules.tts import neural

    shutil.rmtree(neural_dir / "espeak-ng-data")
    with pytest.raises(RuntimeError):
        neural.Neural().synthesize("x", "neural:en_US-amy-medium", 1.0, 1.0)

    monkeypatch.setattr(neural.sys, "platform", "win32")
    monkeypatch.setattr(neural, "_short_path", lambda path: path)
    monkeypatch.setenv("PUBLIC", str(tmp_path / "public"))
    source = tmp_path / "Привет" / "data"
    source.mkdir(parents=True)
    (source / "a.txt").write_text("1", encoding="utf-8")
    copied = neural.native_path(source, "copy")
    assert copied.startswith(str(tmp_path / "public")) and (tmp_path / "public" / "PNGStreamer" / "voice-cache" / "copy" / "a.txt").exists()
    assert neural.native_path(Path("C:/plain/x"), "x") == str(Path("C:/plain/x"))
    monkeypatch.setattr(neural, "_short_path", lambda path: "C:\SHORT~1")
    assert neural.native_path(source, "copy") == "C:\SHORT~1"


def test_neural_engine_is_the_first_default_voice(env, monkeypatch, neural_dir, fake_sherpa):
    monkeypatch.setattr(engines, "_voices_cache", {})
    ids = [v["id"] for v in engines.voices(refresh=True) if v["engine"] == "Neural"]
    assert ids and list(engines.ENGINES)[0] == "neural"
    assert engines.default_voice("ru-RU") == "neural:ru_RU-dmitri-medium"
    assert engines.default_voice("en") == "neural:en_US-amy-medium"
