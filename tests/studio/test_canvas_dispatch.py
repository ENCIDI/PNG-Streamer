import json
from pathlib import Path

import pytest

from app.ui.studio.edit_ops import add_node
from canvas_dispatch import Rig, cursor_scenarios, key_scenarios, mouse_scenarios
from conftest import open_scene, pump

GOLDEN = Path(__file__).parent / "canvas_dispatch_golden.json"


def make_rig(application, qt_app, monkeypatch):
    window = open_scene(application, qt_app, "classic")
    window.show_page("rig")
    doc = window.document
    second = add_node(doc, doc.doc["assets"][0]["id"], at=(120.0, 140.0), name="Second")
    pump(qt_app)
    return Rig(window, monkeypatch, {"second": second})


@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.mark.parametrize("kind,runner", [("press", key_scenarios), ("mouse", mouse_scenarios), ("cursor", cursor_scenarios)])
def test_canvas_events_behave_as_recorded(application, qt_app, monkeypatch, golden, kind, runner):
    rig = make_rig(application, qt_app, monkeypatch)
    current = runner(rig)
    expected = {k: v for k, v in golden.items() if k.split("|")[0] in ({"press": ("press", "release")}.get(kind, (kind,)))}
    assert current.keys() == expected.keys()
    wrong = [k for k in current if current[k] != expected[k]]
    assert not wrong, wrong[:10]
