from golden_params_panel import run
from golden_util import compare


def test_params_panel_is_built_as_recorded(application, qt_app, monkeypatch):
    compare("params_panel", {"all": run(application, qt_app, monkeypatch)})
