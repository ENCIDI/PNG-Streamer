from golden_timeline import run
from golden_util import compare


def test_timeline_menu_matches_recording(application, qt_app, monkeypatch):
    compare("timeline_menu", run(application, qt_app, monkeypatch))
