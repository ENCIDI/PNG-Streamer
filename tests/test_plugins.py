import importlib.util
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
    assert found == {"obs", "streamelements", "streamlabs", "donationalerts", "http", "elevenlabs", "piper"}


def test_plugin_runs_registers_and_survives_crash(tmp_path, events):
    manager = Plugins()
    manager.settings_of = lambda plugin_id: {"greeting": "hi there"}
    process = PluginProcess(manager, {**read_manifest(make_plugin(tmp_path / "p")), "origin": "dev"})
    process.start()
    try:
        assert wait(lambda: process.status == "running"), process.log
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
        assert wait(lambda: process.status == "running", 20), process.log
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
        assert wait(lambda: process.status == "crashed", 30), process.log
    finally:
        process.stop()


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
                                        "inner/../../escape.txt": "x", "inner/lib/mod.py": "x = 1"})
    result = manager.install(source)
    assert result is not None and result["id"] == "packed"
    folder = tmp_path / "installed" / "packed"
    assert (folder / "main.py").exists() and (folder / "lib" / "mod.py").exists()
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path / "installed" / "escape.txt").exists()
    assert manager.install(_pack(tmp_path / "bad.pgx", {"readme.txt": "no"})) is None
    assert manager.install(_pack(tmp_path / "evil.pgx", {"plugin.json": '{"id": "../x", "run": {"python": "a"}}'})) is None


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
