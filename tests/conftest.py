import os
import socket

import pytest
from PySide6.QtWidgets import QApplication

from app import paths
from app.modules import storage_manager as sm
from app.ui import theme

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REAL_DEFAULTS_DIR = paths.DEFAULTS_DIR


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Point all data locations into a temporary app root."""
    root = tmp_path / "root"
    data = root / "data"
    monkeypatch.setattr(paths, "APP_ROOT", root)
    monkeypatch.setattr(paths, "DATA_DIR", data)
    monkeypatch.setattr(paths, "IMAGES_DIR", data / "images")
    monkeypatch.setattr(paths, "LOGS_DIR", data / "logs")
    monkeypatch.setattr(paths, "BACKUPS_DIR", data / "backups")
    monkeypatch.setattr(paths, "LEGACY_STORAGE_DIR", root / "app" / "storage")
    monkeypatch.setattr(paths, "LEGACY_IMAGES_DIR", root / "images")
    monkeypatch.setattr(paths, "DEFAULTS_DIR", REAL_DEFAULTS_DIR)
    return root


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def free_port():
    return _free_port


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


def pytest_ignore_collect(collection_path, config):
    from app import features

    return collection_path.name == "studio" and not features.STUDIO


def _join_widget_threads(runtime_module):
    live = runtime_module.widgets
    live.stop()
    for channel in list(live._channels.values()):
        thread = channel.thread
        if thread is not None and thread.is_alive():
            thread.join(2.0)
    live._stop.clear()


@pytest.fixture(autouse=True)
def reset_singletons():
    from app.modules import twitch_chat
    from app.modules import web_manager as wm
    from app.modules.events import bus as bus_module
    from app.modules.events.canvas import engine
    from app.modules.plugins.host import plugins
    from app.modules.tts.service import speaker
    from app.modules.widgets import runtime

    bus = bus_module.bus
    with bus._lock:
        before = list(bus._subscribers)
    yield
    wm.stop_server()
    if engine._ticker is not None or engine._unsubscribe is not None:
        engine.stop()
    if speaker._thread is not None or speaker._unsubscribe is not None:
        speaker.stop()
    if twitch_chat.chat._thread is not None:
        twitch_chat.chat.stop()
    if plugins.running:
        plugins.stop_all()
    if any(c.thread is not None for c in runtime.widgets._channels.values()):
        _join_widget_threads(runtime)
    bus.drain(2.0)
    bus.stop()
    with bus._lock:
        bus._subscribers[:] = before
    bus.recent.clear()
