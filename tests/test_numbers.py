import json

import pytest

from app.modules import audio_manager, output
from app.modules.events import canvas
from app.modules.numbers import clamp, finite
from app.studio import project

BAD = [float("nan"), float("inf"), float("-inf"), "1e999", "-1e999", "nan", "inf", "abc", "", None, True, False, [], {}, 10 ** 400]


@pytest.mark.parametrize("value", BAD)
def test_finite_rejects_what_is_not_a_finite_number(value):
    assert finite(value, 7.0) == 7.0


def test_finite_accepts_numbers_and_numeric_strings():
    assert finite(3, 0.0) == 3.0 and finite(2.5, 0.0) == 2.5
    assert finite("4.5", 0.0) == 4.5 and finite(" 12 ", 0.0) == 12.0 and finite("1e3", 0.0) == 1000.0
    assert finite(10 ** 300, 0.0) == 1e300


def test_finite_default_is_returned_as_given():
    assert finite(None, None) is None
    assert finite("x", "fallback") == "fallback"


@pytest.mark.parametrize("value", BAD)
def test_clamp_gives_the_default_for_bad_input(value):
    assert clamp(value, 0, 10, 5) == 5
    assert clamp(value, 0, 10, 5, integer=True) == 5


def test_clamp_holds_the_bounds():
    assert clamp(-4, 0, 10, 5) == 0.0
    assert clamp(99, 0, 10, 5) == 10.0
    assert clamp("7.5", 0, 10, 5) == 7.5
    assert clamp(10 ** 300, 0, 10, 5) == 10.0
    assert clamp(-10 ** 300, 0, 10, 5) == 0.0


def test_clamp_integer_rounds():
    result = clamp("3.6", 0, 10, 5, integer=True)
    assert result == 4 and isinstance(result, int)
    assert clamp(50, 0, 10, 5, integer=True) == 10


def test_default_is_not_clamped():
    assert clamp("x", 0, 10, 50) == 50


def test_audio_clamp_uses_the_default_for_nan_and_inf():
    assert audio_manager.clamp(float("nan"), 0.0, 100.0, 50.0) == 50.0
    assert audio_manager.clamp(float("inf"), 0.0, 100.0, 50.0) == 50.0


def test_output_num_is_safe_and_clamped():
    assert output.num(float("nan"), 1.0, 0.1, 4.0) == 1.0
    assert output.num(float("inf"), 1.0, 0.1, 4.0) == 1.0
    assert output.num("9", 1.0, 0.1, 4.0) == 4.0
    assert output.normalize_output({"scale": "x", "x": float("inf")})["x"] == 0.0


def test_project_normalize_survives_infinite_sizes():
    doc = project.normalize({"canvas": {"w": float("inf"), "h": "nan"}})
    assert doc["canvas"]["w"] == 1000 and doc["canvas"]["h"] == 1000


def test_canvas_normalize_survives_infinity_and_nan_from_a_file():
    text = ('{"view": {"x": Infinity, "y": NaN, "zoom": Infinity},'
            ' "nodes": [{"id": "a", "type": "trigger.chat", "x": Infinity, "y": -Infinity}],'
            ' "groups": [{"id": "g", "rect": [NaN, Infinity, 300, 200], "fill": Infinity, "border": NaN, "radius": "1e999"}],'
            ' "notes": [{"id": "n", "rect": [0, 0, 10, 10]}]}')
    doc = canvas.normalize(json.loads(text))
    assert doc["view"] == {"x": 0.0, "y": 0.0, "zoom": 1.0}
    assert doc["nodes"][0]["x"] == 0.0 and doc["nodes"][0]["y"] == 0.0
    group = doc["groups"][0]
    assert group["rect"] == [0.0, 0.0, 300.0, 200.0]
    assert (group["fill"], group["border"], group["radius"]) == (8, 1, 12)
    assert json.dumps(doc, allow_nan=False)
