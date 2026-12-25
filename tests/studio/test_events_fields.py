import json
from pathlib import Path

from app.ui.studio.events_editor import EventsEditor
from events_fields import all_scenarios, install_stubs

GOLDEN = Path(__file__).parent / "events_fields_golden.json"


def test_inspector_fields_and_choices_behave_as_recorded(application, qt_app, monkeypatch):
    install_stubs(monkeypatch)
    editor = EventsEditor()
    current = json.loads(json.dumps(all_scenarios(editor), default=str))
    expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert current.keys() == expected.keys()
    wrong = [key for key in current if current[key] != expected[key]]
    assert not wrong, wrong[:10]
