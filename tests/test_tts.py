import json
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


@pytest.fixture
def voice_server(neural_dir):
    import hashlib
    import http.server
    import io
    import tarfile
    import threading

    def archive(folder, extra=None):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:bz2") as pack:
            files = {f"{folder}/model.onnx": b"m" * 5000, f"{folder}/tokens.txt": b"a 1",
                     f"{folder}/MODEL_CARD": b"card", f"{folder}/espeak-ng-data/phontab": b"p"}
            files.update(extra or {})
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                pack.addfile(info, io.BytesIO(data))
        return buffer.getvalue()

    blobs = {"/good.tar.bz2": archive("vits-piper-xx_XX-one-medium-int8"),
             "/second.tar.bz2": archive("vits-piper-xx_XX-two-medium-int8"),
             "/evil.tar.bz2": archive("vits-piper-xx_XX-evil-medium-int8", {"../../escape.txt": b"bad"})}
    served = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            data = blobs.get(self.path)
            if data is None:
                self.send_error(404)
                return
            start = 0
            header = self.headers.get("Range")
            if header:
                start = int(header.split("=")[1].split("-")[0])
                served.append(start)
                self.send_response(206)
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:])

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def entry(path, voice_id):
        data = blobs[path]
        return {"id": voice_id, "url": f"http://127.0.0.1:{server.server_address[1]}{path}", "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}

    yield entry, blobs, served, neural_dir
    server.shutdown()


def test_voice_download_is_verified_unpacked_and_shares_espeak_data(voice_server):
    from app.modules.tts import voices_store as store

    entry, blobs, served, folder = voice_server
    seen = []
    store.install(entry("/good.tar.bz2", "xx_XX-one-medium"), progress=lambda done, total: seen.append((done, total)))
    assert seen and seen[-1][0] == seen[-1][1]
    assert (folder / "xx_XX-one-medium" / "model.onnx").exists() and (folder / "xx_XX-one-medium" / "MODEL_CARD").exists()
    assert not (folder / "xx_XX-one-medium" / "espeak-ng-data").exists()
    assert (folder / "espeak-ng-data" / "phontab").read_bytes() == b"p"
    assert [p.name for p in folder.iterdir() if p.name.startswith(".")] == []
    assert store.is_installed("xx_XX-one-medium")
    store.install(entry("/second.tar.bz2", "xx_XX-two-medium"))
    assert {"xx_XX-one-medium", "xx_XX-two-medium"} <= set(store.installed())
    assert store.disk_size("xx_XX-one-medium") > 5000
    assert store.remove("xx_XX-two-medium") and not store.is_installed("xx_XX-two-medium")
    assert (folder / "espeak-ng-data").exists()
    assert store.remove("xx_XX-one-medium") and (folder / "espeak-ng-data").exists()
    import shutil

    for leftover in ("vits-piper-ru_RU-dmitri-medium-int8", "vits-piper-en_US-amy-medium-int8"):
        shutil.rmtree(folder / leftover)
    store.install(entry("/good.tar.bz2", "xx_XX-one-medium"))
    assert store.remove("xx_XX-one-medium") and not (folder / "espeak-ng-data").exists()
    assert not store.remove("espeak-ng-data") and not store.remove("missing")


def test_voice_download_rejects_bad_hash_bad_archive_cancel_and_resumes(voice_server):
    from app.modules.tts import voices_store as store

    entry, blobs, served, folder = voice_server
    wrong = {**entry("/good.tar.bz2", "xx_XX-bad-medium"), "sha256": "0" * 64}
    with pytest.raises(store.VoiceError) as caught:
        store.install(wrong)
    assert caught.value.reason == "hash" and not store.is_installed("xx_XX-bad-medium")
    assert [p.name for p in folder.iterdir() if p.name.startswith(".")] == []

    with pytest.raises(store.VoiceError) as caught:
        store.install(entry("/evil.tar.bz2", "xx_XX-evil-medium"))
    assert caught.value.reason == "archive" and not (folder.parent / "escape.txt").exists()
    assert not store.is_installed("xx_XX-evil-medium")

    with pytest.raises(store.VoiceError) as caught:
        store.install(entry("/good.tar.bz2", "xx_XX-stop-medium"), cancel=lambda: True)
    assert caught.value.reason == "cancelled"

    good = entry("/good.tar.bz2", "xx_XX-resume-medium")
    half = len(blobs["/good.tar.bz2"]) // 2
    (folder / ".xx_XX-resume-medium.part").write_bytes(blobs["/good.tar.bz2"][:half])
    store.install(good)
    assert served == [half] and store.is_installed("xx_XX-resume-medium")

    with pytest.raises(store.VoiceError) as caught:
        store.install({**good, "id": "xx_XX-missing-medium", "url": good["url"].replace("good", "nothing")})
    assert caught.value.reason == "network"
    with pytest.raises(store.VoiceError):
        store.install({**good, "id": "../escape"})


BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"


def _asset(name, size=21_000_000, url=None, digest=None):
    return {"name": name, "size": size, "browser_download_url": url or BASE + name, "digest": digest}


def test_voice_list_is_built_from_the_release_and_keeps_only_safe_entries(env, monkeypatch):
    from app.modules.tts import voices_store as store

    good = "a" * 64
    sums = "\n".join([f"vits-piper-ru_RU-dmitri-medium-int8.tar.bz2\t{good}",
                      f"vits-piper-en_GB-sweetbbak-amy-int8.tar.bz2\t{good}",
                      f"vits-piper-en_US-glados-int8.tar.bz2\t{good}",
                      f"vits-piper-de_DE-nohash-medium-fp16.tar.bz2\t{good}",
                      "vits-piper-xx_XX-bad-medium-int8.tar.bz2\tnothex"])
    assets = [_asset("vits-piper-ru_RU-dmitri-medium-int8.tar.bz2"),
              _asset("vits-piper-ru_RU-dmitri-medium.tar.bz2"),
              _asset("vits-piper-ru_RU-dmitri-medium-fp16.tar.bz2"),
              _asset("vits-piper-en_GB-sweetbbak-amy-int8.tar.bz2"),
              _asset("vits-piper-en_US-glados-int8.tar.bz2"),
              _asset("vits-piper-de_DE-tiny-medium-int8.tar.bz2", size=1000),
              _asset("vits-piper-xx_XX-bad-medium-int8.tar.bz2"),
              _asset("vits-piper-fr_FR-nohash-medium-int8.tar.bz2"),
              _asset("vits-piper-pl_PL-moved-medium-int8.tar.bz2", url="https://evil.example/x.tar.bz2"),
              _asset("vits-piper-../escape-int8.tar.bz2"),
              _asset("vits-piper-it_IT-viaapi-medium-int8.tar.bz2", digest="sha256:" + "b" * 64),
              _asset("kokoro-multi-lang-v1_0.tar.bz2")]
    found = {v["id"]: v for v in store.build_catalog(assets, sums)}
    assert sorted(found) == ["en_GB-sweetbbak-amy", "en_US-glados", "it_IT-viaapi-medium", "ru_RU-dmitri-medium"]
    assert found["ru_RU-dmitri-medium"]["quality"] == "medium" and found["ru_RU-dmitri-medium"]["language"] == "ru-RU"
    assert found["en_GB-sweetbbak-amy"]["quality"] == "" and found["en_GB-sweetbbak-amy"]["name"] == "Sweetbbak Amy"
    assert found["it_IT-viaapi-medium"]["sha256"] == "b" * 64

    release = {"assets": assets}
    calls = []

    def fake_get(url, timeout=30):
        calls.append(url)
        if url == store.RELEASE_API:
            return json.dumps(release).encode()
        if url == store.CHECKSUMS:
            return sums.encode()
        raise store.VoiceError("network", "unexpected")

    monkeypatch.setattr(store, "_get", fake_get)
    assert store.catalog() == [] and store.is_stale()
    listed = store.refresh()
    assert [v["id"] for v in listed] == [v["id"] for v in store.catalog()] and not store.is_stale()
    assert all(v["url"].startswith(BASE) for v in listed)

    def offline(url, timeout=30):
        raise store.VoiceError("network", "down")

    monkeypatch.setattr(store, "_get", offline)
    with pytest.raises(store.VoiceError):
        store.refresh()
    assert len(store.catalog()) == 4, "the saved list survives a failed refresh"

    cache = json.loads(store._cache_file().read_text(encoding="utf-8"))
    cache["voices"][0]["url"] = "https://evil.example/x.tar.bz2"
    store._cache_file().write_text(json.dumps(cache), encoding="utf-8")
    assert len(store.catalog()) == 3, "an entry pointing outside the release is dropped"


def test_voice_license_is_read_from_the_card_and_classified(env, monkeypatch):
    from app.modules.tts import neural, voices_store as store

    for text, usage in [("CC0", "free"), ("CC BY 4.0", "free"), ("CC BY-NC-SA 4.0", "noncommercial"),
                        ("Research use only", "research"), ("Unknown", "unknown"), ("See URL", "unknown"),
                        ("https://example.org/license.html", "unknown"),
                        ("https://creativecommons.org/licenses/by/4.0/", "free"),
                        ("http://creativecommons.org/licenses/by-nc-sa/4.0/", "noncommercial"),
                        ("https://creativecommons.org/publicdomain/zero/1.0/", "free")]:
        assert store.classify(text) == usage, text
    assert store.parse_card("# Card\n\n* URL: x\n* License: CC0\n") == "CC0" and store.parse_card("nothing") == ""

    voice = {"id": "ru_RU-dmitri-medium", "quality": "medium"}
    assert store.card_url(voice) == store.CARDS + "ru/ru_RU/dmitri/medium/MODEL_CARD"
    assert store.card_url({"id": "en_US-glados", "quality": ""}) == ""
    asked = []

    def fake_get(url, timeout=30):
        asked.append(url)
        return b"# Model card\n\n## Dataset\n\n* License: CC BY-NC-SA 4.0\n"

    def gone(url, timeout=30):
        raise store.VoiceError("missing", "404")

    monkeypatch.setattr(store, "_get", gone)
    assert store.license_of({"id": "xx_XX-community-high", "quality": "high"}) == {"license": "Unknown", "usage": "unknown"}
    monkeypatch.setattr(store, "_get", fake_get)
    assert store.license_of(voice) == {"license": "CC BY-NC-SA 4.0", "usage": "noncommercial"}
    assert store.license_of(voice, allow_network=False) == {"license": "Unknown", "usage": "unknown"}
    folder = neural.voices_dir() / "ru_RU-dmitri-medium"
    folder.mkdir(parents=True)
    (folder / "MODEL_CARD").write_text("* License: CC0\n", encoding="utf-8")
    assert store.license_of(voice) == {"license": "CC0", "usage": "free"} and len(asked) == 1


@pytest.fixture
def slow_voice(env, monkeypatch):
    sm.init_storage()
    sm.update_settings({"tts-enabled": True, "tts-delay": 0, "tts-user-cooldown": 0, "tts-gap": 0,
                        "tts-read-chat": True, "tts-read-names": False})
    log = {"synth": [], "played": []}

    class Slow(engines.Engine):
        id = "slow"
        name = "Slow"

        def available(self):
            return True

        def voices(self):
            return [{"id": "slow:one", "name": "One", "language": "en-US"}]

        def synthesize(self, text, voice, rate, pitch):
            log["synth"].append((text, time.monotonic()))
            time.sleep(0.2)
            return numpy.full(3200, 0.5, dtype=numpy.float32), 16000

    monkeypatch.setattr(engines, "ENGINES", {"slow": Slow()})
    monkeypatch.setattr(engines, "_voices_cache", {})
    speaker = service.Speaker()
    monkeypatch.setattr(service, "speaker", speaker)
    monkeypatch.setattr(speaker, "_open", lambda output, rate: None)
    monkeypatch.setattr(speaker, "_play", lambda samples, rate, config: (log["played"].append(time.monotonic()), time.sleep(0.2)))
    yield speaker, log
    speaker.stop()


def test_next_phrase_is_made_while_the_current_one_plays(slow_voice):
    speaker, log = slow_voice
    speaker.start()
    started = time.monotonic()
    for index in range(4):
        speaker.say(f"phrase {index}", "slow:one", "chat", message_id=f"m{index}", delay=0)
    assert _wait(lambda: len(log["played"]) == 4, 6)
    total = time.monotonic() - started
    assert total < 4 * 0.4 - 0.2, f"no overlap: {total:.2f}s"
    assert [t for t, _ in log["synth"]] == [f"phrase {i}" for i in range(4)]
    assert _wait(lambda: speaker.status()["speaking"] is False and speaker.status()["queue"] == 0)


def test_skip_clear_and_deleted_messages_reach_phrases_made_ahead(slow_voice):
    speaker, log = slow_voice
    speaker.start()
    for index in range(4):
        speaker.say(f"phrase {index}", "slow:one", "chat", message_id=f"m{index}", delay=0)
    assert _wait(lambda: len(log["played"]) >= 1)
    speaker.handle(make_event("twitch", "chat.deleted", data={"message_id": "m2"}))
    speaker.skip()
    assert _wait(lambda: speaker.status()["speaking"] is False and speaker.status()["queue"] == 0, 6)
    spoken_count = len(log["played"])
    assert spoken_count <= 3
    speaker.say("another", "slow:one", "chat", message_id="n1", delay=0)
    speaker.say("and another", "slow:one", "chat", message_id="n2", delay=0)
    assert _wait(lambda: len(log["played"]) > spoken_count)
    speaker.clear()
    assert _wait(lambda: speaker.status()["queue"] == 0 and speaker.status()["speaking"] is False, 4)
    count = len(log["played"])
    time.sleep(0.5)
    assert len(log["played"]) == count


def test_old_chat_messages_are_dropped_but_donations_are_kept(slow_voice):
    speaker, log = slow_voice
    sm.update_settings({"tts-stale": 0.3})
    speaker.say("old chat", "slow:one", "chat", message_id="a", delay=0)
    speaker.say("old donation", "slow:one", "donation", message_id="b", delay=0)
    time.sleep(0.5)
    speaker.start()
    assert _wait(lambda: [t for t, _ in log["synth"]] == ["old donation"], 3)
    time.sleep(0.5)
    assert [t for t, _ in log["synth"]] == ["old donation"]


def test_replacements_and_emoji_are_handled_before_reading():
    settings = {"tts-replacements": "LUL=лул\nbrb = be right back\nbad line\n=nothing"}
    assert filters.clean("LUL that was funny", settings=settings) == "лул that was funny"
    assert filters.clean("ok brb! see you", settings=settings) == "ok be right back ! see you"
    assert filters.clean("lulz", settings=settings) == "lulz"
    assert filters.clean("hello \U0001F600\U0001F44D world ❤️", settings=settings) == "hello world"
    assert filters.clean("\U0001F600\U0001F600", settings=settings) is None


def test_voice_follows_the_script_of_the_message(env, monkeypatch, neural_dir, fake_sherpa):
    monkeypatch.setattr(engines, "_voices_cache", {})
    ru, en = "neural:ru_RU-dmitri-medium", "neural:en_US-amy-medium"
    assert engines.dominant_script("Привет, chat") == "cyrillic" and engines.dominant_script("hello мир") == "latin"
    assert engines.dominant_script("123 !!!") == "" and engines.dominant_script("こんにちは") == "ja"
    assert engines.voice_for("Привет всем", ru) == ru
    assert engines.voice_for("Hello everyone", ru) == en
    assert engines.voice_for("Привет всем", en) == ru
    assert engines.voice_for("Hello everyone", en) == en
    assert engines.voice_for("12345", en) == en and engines.voice_for("hi", "") == ""
    assert engines.voice_for("こんにちは", ru) == ru
    assert engines.voice_for("Hello", "neural:missing") == "neural:missing"


def test_auto_language_can_be_switched_off(voice, monkeypatch):
    speaker, spoken = voice
    seen = []
    monkeypatch.setattr(engines, "voice_for", lambda text, v: seen.append(text) or v)
    sm.update_settings({"tts-read-chat": True, "tts-read-names": False})
    speaker.start()
    speaker.handle(chat("hello there"))
    assert _wait(lambda: spoken == ["hello there"]) and seen == ["hello there"]
    sm.update_settings({"tts-auto-language": False})
    speaker.handle(chat("second one", message_id="m2"))
    assert _wait(lambda: len(spoken) == 2) and seen == ["hello there"]
