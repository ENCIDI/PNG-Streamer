import importlib.util
import io
import json
import sys
import time
import zipfile
from pathlib import Path

import pytest

from app.modules.events import nodes
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.plugins import host
from app.modules.plugins.host import PluginProcess, Plugins, read_manifest

ROOT = Path(__file__).resolve().parents[1]
BUILTIN = ROOT / "app" / "plugins"

PLUGIN = """
import os
from pngstreamer import Plugin

plugin = Plugin()
plugin.event_type("hit", title={"en": "Hit"})
plugin.event_type("tip", standard="donation")


@plugin.action("echo", title={"en": "Echo"}, props=[{"id": "text", "type": "text", "default": "x"}])
def echo(props, event):
    plugin.emit("hit", user={"name": "Ann", "login": "ann"}, text=props.get("text"), amount=2, extra=1)
    return props.get("text") == "ok"


@plugin.action("crash")
def crash(props, event):
    os._exit(3)


@plugin.on_start
def start(settings):
    plugin.emit("tip", user={"name": "Bob"}, amount=5, currency="USD", text=settings.get("greeting", ""))


if __name__ == "__main__":
    plugin.run()
"""


def make_plugin(folder: Path, plugin_id: str = "testplug", source: str = PLUGIN) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.json").write_text(json.dumps({
        "id": plugin_id, "name": {"en": "Test"}, "version": "1.2.3", "run": {"python": "main.py"},
        "settings": [{"id": "greeting", "type": "text", "default": "hello"}, {"id": "key", "type": "secret"},
                     {"id": "bad id", "type": "text"}, {"id": "x", "type": "weird"}]}), encoding="utf-8")
    (folder / "main.py").write_text(source, encoding="utf-8")
    return folder


def wait(condition, seconds: float = 20.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def events():
    seen = []
    unsubscribe = bus.subscribe(seen.append)
    yield seen
    unsubscribe()


def test_manifest_is_checked(tmp_path):
    manifest = read_manifest(make_plugin(tmp_path / "a"))
    assert manifest["id"] == "testplug" and manifest["version"] == "1.2.3"
    assert [s["id"] for s in manifest["settings"]] == ["greeting", "key"]
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "plugin.json").write_text('{"id": "../evil", "run": {"python": "main.py"}}', encoding="utf-8")
    assert read_manifest(tmp_path / "b") is None
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "plugin.json").write_text('{"id": "norun"}', encoding="utf-8")
    assert read_manifest(tmp_path / "c") is None


def test_builtin_plugins_have_valid_manifests():
    found = {read_manifest(folder)["id"] for folder in BUILTIN.iterdir() if folder.is_dir()}
    assert found == {"obs", "streamelements", "streamlabs", "http", "elevenlabs", "piper"}


def test_plugin_runs_registers_and_survives_crash(tmp_path, events):
    manager = Plugins()
    manager.settings_of = lambda plugin_id: {"greeting": "hi there"}
    process = PluginProcess(manager, {**read_manifest(make_plugin(tmp_path / "p")), "origin": "dev"})
    process.start()
    try:
        assert wait(lambda: process.status == "running"), "\n".join(l[:150] for l in process.log)
        assert "trigger.plugin.testplug.hit" in nodes.TYPES
        assert nodes.TYPES["trigger.plugin.testplug.hit"].title == "Hit"
        assert "trigger.plugin.testplug.tip" not in nodes.TYPES
        assert "action.plugin.testplug.echo" in nodes.TYPES
        assert "plugin.testplug.echo" in actions.names()
        assert wait(lambda: any(e["type"] == "donation" and e["text"] == "hi there" for e in events))
        tip = next(e for e in events if e["type"] == "donation")
        assert tip["amount"] == 5.0 and tip["currency"] == "USD" and tip["source"] == "plugin:testplug"

        assert manager._run_action(process, "echo", {"text": "ok"}, None) is True
        assert manager._run_action(process, "echo", {"text": "no"}, None) is False
        assert wait(lambda: any(e["type"] == "plugin.testplug.hit" for e in events))
        hit = next(e for e in events if e["type"] == "plugin.testplug.hit")
        assert hit["user"]["name"] == "Ann" and hit["data"]["extra"] == 1

        assert manager._run_action(process, "crash", {}, None) is False
        assert wait(lambda: process.status in ("restarting", "starting"), 10)
        assert wait(lambda: process.status == "running", 20), "\n".join(l[:150] for l in process.log)
        assert manager._run_action(process, "echo", {"text": "ok"}, None) is True
    finally:
        process.stop()
    assert "trigger.plugin.testplug.hit" not in nodes.TYPES
    assert "plugin.testplug.echo" not in actions.names()


def test_plugin_that_keeps_crashing_is_turned_off(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "MAX_CRASHES", 2)
    manager = Plugins()
    manager.settings_of = lambda plugin_id: {}
    folder = make_plugin(tmp_path / "bad", "badplug", "raise SystemExit(1)\n")
    process = PluginProcess(manager, {**read_manifest(folder), "origin": "dev"})
    process.start()
    try:
        assert wait(lambda: process.status == "crashed", 30), "\n".join(l[:150] for l in process.log)
    finally:
        process.stop()


POISON = """
import sys
from pngstreamer import Plugin

plugin = Plugin()
plugin.event_type("hit")

LINES = [
    '{"type":"result","call":[]}',
    '{"type":"result","call":true}',
    '{"type":"register","events":5,"actions":"x","tts":1}',
    '{"type":"register","events":[{"id":"e","standard":[]},7],"actions":[{"id":"a","props":5},"s"]}',
    '{"type":5}',
    '{"type":["pong"]}',
    '12',
    '"text"',
    '[1, 2]',
    'not json',
    '{"type":"result"',
    '[' * 100000,
    '{"type":"event","id":[],"user":{"roles":5},"amount":"x","data":3}',
]


@plugin.action("poison")
def poison(props, event):
    for line in LINES:
        plugin._out.write(line + "\\n")
    plugin._out.write("y" * 5000 + "\\n")
    plugin._out.write("z" * 5000)
    plugin._out.write("\\n")
    plugin._out.flush()
    return True


@plugin.action("ping")
def ping(props, event):
    return True


if __name__ == "__main__":
    plugin.run()
"""


def test_malformed_messages_do_not_stop_the_plugin(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "MAX_LINE", 1000)
    warnings = []
    monkeypatch.setattr(host._LOGGER, "warning", lambda *args, **kwargs: warnings.append(args))
    manager = Plugins()
    manager.settings_of = lambda plugin_id: {}
    original = manager.publish
    manager.publish = lambda process, message: (_ for _ in ()).throw(RuntimeError("boom"))
    process = PluginProcess(manager, {**read_manifest(make_plugin(tmp_path / "p", "poisonplug", POISON)),
                                      "origin": "dev"})
    process.start()
    try:
        assert wait(lambda: process.status == "running"), "\n".join(l[:150] for l in process.log)
        assert manager._run_action(process, "poison", {}, None) is True
        assert manager._run_action(process, "ping", {}, None) is True
        assert process.status == "running" and process._thread.is_alive()
        assert any("too long" in line for line in process.log), "\n".join(l[:150] for l in process.log)
        assert warnings
        manager.publish = original
        assert manager._run_action(process, "ping", {}, None) is True
    finally:
        process.stop()


def test_a_message_of_the_wrong_shape_is_ignored(tmp_path):
    manager = Plugins()
    process = PluginProcess(manager, {**read_manifest(make_plugin(tmp_path / "p")), "origin": "dev"})
    waiter = {"done": host.threading.Event(), "result": None}
    process._calls[1] = waiter
    for message in ({"type": "result", "call": []}, {"type": "result", "call": True}, {"type": []}, {"type": 3}):
        process._handle(message)
    assert not waiter["done"].is_set()
    process._handle({"type": "register", "events": 5, "actions": "x"})
    assert process.registered == {"events": [], "actions": [], "tts": False}
    process._handle({"type": "result", "call": 1, "ok": True})
    assert waiter["done"].is_set()
    process.stop()


def test_voices_of_the_wrong_shape_are_ignored(tmp_path):
    manager = Plugins()
    process = PluginProcess(manager, {**read_manifest(make_plugin(tmp_path / "p")), "origin": "dev"})
    engine = host._PluginVoices(process)
    for value in (5, "x", {"id": "a"}, [1, {"id": "v", "name": "V"}]):
        process.call = lambda message, timeout=0, v=value: {"ok": True, "value": v}
        assert isinstance(engine.voices(), list)
    assert engine.voices() == [{"id": f"{engine.id}:v", "name": "V", "language": ""}]
    process.call = lambda message, timeout=0: {"ok": True, "value": 5}
    with pytest.raises(RuntimeError):
        engine.synthesize("a", "b", 1.0, 1.0)


def _pack(path: Path, files: dict) -> Path:
    with zipfile.ZipFile(path, "w") as pack:
        for name, text in files.items():
            pack.writestr(name, text)
    return path


def test_install_keeps_files_inside_the_plugin_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "installed_dir", lambda: tmp_path / "installed")
    manager = Plugins()
    manager._config = lambda: {}
    manager._save_config = lambda config: None
    manifest = json.dumps({"id": "packed", "run": {"python": "main.py"}})
    source = _pack(tmp_path / "p.pgx", {"inner/plugin.json": manifest, "inner/main.py": "print(1)",
                                        "inner/lib/mod.py": "x = 1"})
    result = manager.install(source)
    assert result is not None and result["id"] == "packed"
    folder = tmp_path / "installed" / "packed"
    assert (folder / "main.py").exists() and (folder / "lib" / "mod.py").exists()
    evil = _pack(tmp_path / "traversal.pgx", {"inner/plugin.json": manifest, "inner/../../escape.txt": "x"})
    assert manager.install(evil) is None
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path / "installed" / "escape.txt").exists()
    assert [p.name for p in (tmp_path / "installed").iterdir()] == ["packed"]
    assert manager.install(_pack(tmp_path / "bad.pgx", {"readme.txt": "no"})) is None
    assert manager.install(_pack(tmp_path / "evil.pgx", {"plugin.json": '{"id": "../x", "run": {"python": "a"}}'})) is None


def _installer(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "installed_dir", lambda: tmp_path / "installed")
    manager = Plugins()
    manager._config = lambda: {}
    manager._save_config = lambda config: None
    return manager


GOOD_MANIFEST = json.dumps({"id": "packed", "run": {"python": "main.py"}})


def _nothing_left(tmp_path) -> bool:
    folder = tmp_path / "installed"
    return not folder.exists() or [p.name for p in folder.iterdir()] == []


def test_install_refuses_a_symlink_and_leaves_nothing(tmp_path, monkeypatch):
    manager = _installer(tmp_path, monkeypatch)
    path = tmp_path / "link.pgx"
    with zipfile.ZipFile(path, "w") as pack:
        pack.writestr("plugin.json", GOOD_MANIFEST)
        info = zipfile.ZipInfo("main.py")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        pack.writestr(info, "/etc/passwd")
    assert manager.install(path) is None
    assert _nothing_left(tmp_path)


def test_install_refuses_too_many_files_and_too_much_data(tmp_path, monkeypatch):
    manager = _installer(tmp_path, monkeypatch)
    many = _pack(tmp_path / "many.pgx", {"plugin.json": GOOD_MANIFEST, "a": "1", "b": "2", "c": "3"})
    monkeypatch.setattr(host, "MAX_PACK_FILES", 3)
    assert manager.install(many) is None
    monkeypatch.setattr(host, "MAX_PACK_FILES", 100)
    monkeypatch.setattr(host, "MAX_PACK_MEMBER", 10)
    big = _pack(tmp_path / "big.pgx", {"plugin.json": GOOD_MANIFEST, "main.py": "x" * 100})
    assert manager.install(big) is None
    monkeypatch.setattr(host, "MAX_PACK_MEMBER", 1000)
    monkeypatch.setattr(host, "MAX_PACK_BYTES", 100)
    assert manager.install(big) is None
    assert _nothing_left(tmp_path)


def test_install_stops_when_the_real_size_exceeds_the_header(tmp_path, monkeypatch):
    manager = _installer(tmp_path, monkeypatch)
    path = _pack(tmp_path / "lie.pgx", {"plugin.json": GOOD_MANIFEST, "main.png": "x" * 10})

    class Lying(zipfile.ZipFile):
        def open(self, name, *args, **kwargs):
            text = name.filename if isinstance(name, zipfile.ZipInfo) else name
            if text == "main.png":
                return io.BytesIO(b"x" * 5000)
            return super().open(name, *args, **kwargs)

    monkeypatch.setattr(host.zipfile, "ZipFile", Lying)
    monkeypatch.setattr(host, "MAX_PACK_MEMBER", 100)
    assert manager.install(path) is None
    assert _nothing_left(tmp_path)


def test_failed_extraction_removes_the_temp_folder(tmp_path, monkeypatch):
    manager = _installer(tmp_path, monkeypatch)
    path = _pack(tmp_path / "ok.pgx", {"plugin.json": GOOD_MANIFEST, "main.py": "print(1)"})

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(host.safe_zip, "extract", fail)
    assert manager.install(path) is None
    assert _nothing_left(tmp_path)


def test_a_broken_manifest_leaves_no_temp_folder(tmp_path, monkeypatch):
    manager = _installer(tmp_path, monkeypatch)
    path = _pack(tmp_path / "nomain.pgx", {"plugin.json": json.dumps({"id": "packed", "run": {}})})
    assert manager.install(path) is None
    assert _nothing_left(tmp_path)


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"plugin_{name}", BUILTIN / name / "main.py")
    module = importlib.util.module_from_spec(spec)
    from app.modules.plugins import sdk

    sys.modules["pngstreamer"] = sdk
    spec.loader.exec_module(module)
    return module


def test_obs_password_answer():
    obs = _load("obs")
    assert obs.auth_string("supersecretpassword", "lM1GncleQOaCu9lT1yeUZhFYnqhsLLP1G5lAGo3ixaI=",
                           "+IxH4CnCiqpX1rM9scsNynZzbOe4KhDeYcTNS3PDaeY=") == \
        "1Ct943GAT+6YQUUX47Ia/ncufilbe6+oD6lY+5kaCu4="


def test_streamlabs_donations():
    streamlabs = _load("streamlabs")
    payload = {"type": "donation", "message": [{"from": "Ann", "amount": "3.50", "currency": "EUR", "message": "hi"}]}
    assert streamlabs.donations(payload) == [{"name": "Ann", "amount": 3.5, "currency": "EUR", "message": "hi"}]
    assert streamlabs.donations({"type": "follow", "message": [{}]}) == []


def test_streamelements_token_and_tip():
    import base64

    se = _load("streamelements")
    body = base64.urlsafe_b64encode(json.dumps({"channel": "abc123"}).encode()).decode().rstrip("=")
    assert se.channel_of(f"x.{body}.y") == "abc123"
    assert se.channel_of("garbage") == ""
    tip = se.tip_from({"donation": {"user": {"username": "Ann"}, "amount": 5, "currency": "USD", "message": "yo"}})
    assert tip == {"name": "Ann", "amount": 5.0, "currency": "USD", "message": "yo"}


def test_http_only_allowed_hosts():
    http = _load("http")
    assert http.allowed("http://127.0.0.1:8123/api", "127.0.0.1, localhost")
    assert not http.allowed("http://evil.example/", "127.0.0.1")
    assert not http.allowed("file:///etc/passwd", "127.0.0.1")


def test_piper_voice_address():
    piper = _load("piper")
    assert piper.voice_url("ru_RU-ruslan-medium", ".onnx") == \
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium.onnx"


def test_library_refills_on_the_gui_thread():
    import threading

    from PySide6.QtWidgets import QApplication

    from app.ui.studio.events_editor import Library

    app = QApplication.instance() or QApplication([])
    library = Library()
    ran_on_gui = []
    original = library.fill

    def fill(text):
        ran_on_gui.append(threading.current_thread() is threading.main_thread())
        original(text)

    library.fill = fill
    worker = threading.Thread(target=host.plugins.changed)
    worker.start()
    worker.join()
    assert wait(lambda: app.processEvents() or ran_on_gui)
    assert ran_on_gui == [True]
    library.deleteLater()
