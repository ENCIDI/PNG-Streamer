from golden_layout_paint import run
from golden_util import compare


def test_layout_editor_paints_as_recorded(application, qt_app, monkeypatch):
    compare("layout_paint", run(monkeypatch, qt_app))
