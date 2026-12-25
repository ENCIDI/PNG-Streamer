import json
from pathlib import Path

import pytest

from app.ui import i18n
from app.ui.studio import undo_names

DOC = {
    "nodes": [{"id": "n1", "name": "Avatar"}, {"id": "n2"}],
    "clips": [{"id": "c1", "name": "Wave"}],
    "machines": [{"id": "m1", "name": "Logic", "states": [{"id": "s1", "name": "Idle"}, {"id": "s2"}]}],
    "params": [{"id": "p1", "name": "Mouth"}],
    "sequences": [{"id": "q1", "name": "Intro"}],
}
GOLDEN = json.loads((Path(__file__).parent / "undo_golden.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("path,text,expected", GOLDEN)
def test_describe_matches_recorded_output(path, text, expected):
    i18n.set_language("ru")
    assert undo_names.describe(DOC, path, text) == expected
