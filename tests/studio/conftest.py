"""Shared fixtures and helpers for the Studio tests."""
import time

import pytest
from PySide6.QtWidgets import QApplication

from app.modules import audio_manager as am, storage_manager as sm, web_manager as wm
from app.ui import i18n, theme


@pytest.fixture(scope="session")
def qt_app():
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


@pytest.fixture
def application(qt_app, env, monkeypatch):
    monkeypatch.setattr(am, "start_monitor", lambda device_id=None: None)
    monkeypatch.setattr(am, "get_current_volume", lambda: 50.0)
    sm.init_storage()
    i18n.set_language("ru")
    from app.ui.app import Application

    app = Application(qt_app, launched_by_autostart=False, self_test=True)
    yield app
    from app.ui.studio import window as studio

    studio.close_all()
    wm.stop_server()
    app.window.allow_close = True
    app.window.close()
    app.window.deleteLater()
    qt_app.processEvents()


def wait_for(condition, timeout_ms=2000):
    from PySide6.QtTest import QTest

    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if condition():
            return True
        QTest.qWait(20)
    return condition()


def open_scene(application, qt_app, template="bouncy", scene=None):
    """The Studio window on a scene made from the sample profile (or `scene`)."""
    from app.studio import convert
    from app.ui.studio import window as studio

    sm.update_settings({"studio-tour-done": True, "studio-tour-events-done": True, "studio-tour-widgets-done": True})
    avatar = scene or convert.create_from_simple(sm.get_profile_by_id(1), template)
    window = studio.open_studio(avatar, application.state)
    window.open_scene(avatar)
    window.resize(1500, 900)
    window.show()
    qt_app.processEvents()
    return window


def pump(qt_app, times=5):
    for _ in range(times):
        qt_app.processEvents()
