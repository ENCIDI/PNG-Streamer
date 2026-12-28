import golden_events_normalize
import golden_project_normalize
import golden_panel_widget
import golden_params_update
from golden_util import compare


def test_param_update_matches_recording():
    compare("params_update", golden_params_update.run())


def test_panel_widget_matches_recording():
    compare("panel_widget", golden_panel_widget.run())


def test_project_normalize_matches_recording():
    compare("project_normalize", golden_project_normalize.run())


def test_events_normalize_matches_recording():
    compare("events_normalize", golden_events_normalize.run())
