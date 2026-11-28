"""Switching the language at runtime must leave no text in the previous language."""
import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from app.modules import audio_manager as am, storage_manager as sm, web_manager as wm
from app.ui import i18n, theme
from language_check import stale_texts


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    return app


def _pump(qt_app, times=5):
    for _ in range(times):
        qt_app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def _visit_everything(window, qt_app):
    for index, screen in enumerate(window.screens):
        window.show_page(index)
        for tab in (0, 1):
            if hasattr(screen, "show_tab"):
                screen.show_tab(tab)
        _pump(qt_app)


# Pairs that between them touch every language as "old" and as "new".
PAIRS = [("de", "ru"), ("ru", "en"), ("en", "uk"), ("uk", "es"), ("es", "pt"), ("pt", "fr"), ("fr", "it"),
         ("it", "pl"), ("pl", "tr"), ("tr", "ja"), ("ja", "ko"), ("ko", "zh"), ("zh", "de")]


@pytest.mark.parametrize("old,new", PAIRS)
def test_main_window_and_wizard_switch_language_completely(qt_app, env, monkeypatch, old, new):
    monkeypatch.setattr(am, "start_monitor", lambda device_id=None: None)
    monkeypatch.setattr(am, "get_current_volume", lambda: 50.0)
    sm.init_storage()
    sm.update_settings({"studio-tour-done": True, "lan-access": True})
    i18n.set_language(old)
    from app.ui.app import Application
    from app.ui.onboarding import OnboardingDialog

    app = Application(qt_app, launched_by_autostart=False, self_test=True)
    window = app.window
    window.show()
    wizard = OnboardingDialog(window, app.state)
    _visit_everything(window, qt_app)
    app.state.start_server()
    app.state.set_language(new)
    _visit_everything(window, qt_app)
    assert not stale_texts([window, wizard], old, new)
    wizard.close()
    wm.stop_server()
    window.allow_close = True
    window.close()
    i18n.set_language("ru")
