import math
import random

from app.studio.params import Inputs, ParamState
from golden_util import canon

SOURCES = ("none", "mic.volume", "mic.speaking", "mic.start", "mic.end", "blink", "time", "keyboard", "keyboard.press",
           "mouse.x", "mouse.y")
KINDS = ("number", "bool", "trigger")


def definitions(extra):
    defs = []
    for source in SOURCES:
        for kind in KINDS:
            item = {"id": "%s_%s" % (source, kind), "type": kind, "source": source, "min": -2.0, "max": 6.0,
                    "default": 1, "smooth": {"attack_ms": 80, "release_ms": 200},
                    "blink": {"min_ms": 100, "max_ms": 300}, "manual": source == "none"}
            item.update(extra)
            defs.append(item)
    defs.append({"id": "hold_bool", "type": "bool", "source": "none", "default": False, "hotkey_mode": "hold"})
    defs.append({"id": "hold_kb", "type": "bool", "source": "keyboard", "default": False})
    defs.append({"id": "flat", "type": "number", "source": "mouse.x", "min": 3, "max": 3})
    defs.append({"id": "instant", "type": "number", "source": "mic.volume", "min": 0, "max": 1,
                 "curve": [[0, 0], [0.5, 1], [1, 0.2]]})
    return defs


EXTRAS = ({}, {"threshold": 0.5}, {"smooth": {"attack_ms": 0, "release_ms": 0}}, {"smooth": None}, {"blink": None},
          {"curve": [[0, 1], [1, 0]]}, {"min": 0.0, "max": 1.0, "default": "bad"})


def steps(rng):
    values = [0, 5, 10, 30, 55, 100, 250, -40, math.nan, math.inf, -math.inf]
    result = []
    now = 0.0
    for index in range(60):
        now += rng.choice((16.0, 33.0, 0.0, 500.0, 1200.0))
        dt = rng.choice((16.0, 33.0, 0.0, -5.0, 400.0, math.nan))
        inputs = Inputs(volume=rng.choice(values), keyboard=rng.random() < 0.5, key_presses=rng.choice((0, 0, 1, 3)),
                        mouse_x=rng.choice((-1.0, 0.0, 0.5, 1.0, 3.0, -4.0)), mouse_y=rng.choice((-1.0, 0.0, 0.25, 1.0)))
        result.append((inputs, now, dt, index))
    return result


def run():
    results = {}
    for e_index, extra in enumerate(EXTRAS):
        for seed in range(4):
            rng = random.Random(seed * 100 + e_index)
            state = ParamState(definitions(extra), random.Random(seed))
            log = []
            for inputs, now, dt, index in steps(rng):
                if index % 7 == 0:
                    state.set_held("hold_bool", index % 2 == 0)
                if index % 11 == 0:
                    state.fire("hold_bool", now)
                    state.fire("none_trigger", now)
                    state.set("none_bool", "yes", now)
                try:
                    state.update(inputs, now, dt)
                    log.append([canon(state.values), canon(state.triggers), canon(state.snapshot())])
                except Exception as error:
                    log.append(["raise", type(error).__name__])
            results["e%d_s%d" % (e_index, seed)] = log
    return results
