from app.studio import project
from golden_util import fuzz, outcome, canon
import copy

RICH = {
    "format": 1, "name": "Rich", "canvas": {"w": 800, "h": 600},
    "assets": [{"id": "a1", "file": "a.png", "w": 10, "h": 10}, {"id": "a2"}, "junk", {"file": "x"}],
    "nodes": [
        {"id": "n1", "name": "Body", "sprite": "a1", "parent": None, "blend": "add", "mesh": {"cols": 3, "rows": 2}},
        {"id": "n2", "parent": "n1", "blend": "nope", "x": 4},
        {"id": "n3", "parent": "n3"},
        {"id": "n4", "parent": "ghost", "mesh": {"points": [[0, 0], [1, 0], [0, 1], [1, 1]], "hull": [0, 1, 3, 2]}},
        {"id": "c1", "parent": "c2"}, {"id": "c2", "parent": "c1"},
        {"id": "n5", "mesh": "bad"},
    ],
    "params": [
        {"id": "p1", "type": "bool", "source": "keyboard"}, {"id": "p2", "type": "weird", "source": "weird"},
        {"id": "p3", "name": "Size", "min": 0, "max": 4, "source": "mic.volume"}, {"id": "p4", "type": "trigger"}, 5,
    ],
    "clips": [
        {"id": "k1", "duration": 2500, "loop": "pingpong", "tracks": [
            {"node": "n1", "prop": "x", "keys": [{"t": 500, "v": 1}, {"t": 0, "v": 0}, {"v": 3}, "bad"]},
            {"node": "", "prop": "x"}, {"prop": "y"}, "t"]},
        {"id": "k2", "duration": "bad", "loop": "sideways", "tracks": []},
        {"id": "k3", "duration": 0.2},
    ],
    "machines": [
        {"id": "m1", "mode": "additive", "entry": "s2", "states": [
            {"id": "s1", "kind": "clip", "clip": "k1"}, {"id": "s2", "kind": "blend1d"}, "x"],
         "transitions": [{"id": "t1", "from": "s1", "to": "s2"}, {"id": "t2", "from": "*", "to": "s1"},
                         {"id": "t3", "from": "zz", "to": "s1"}, {"id": "t4", "from": "s1", "to": "gone"}]},
        {"id": "m2", "mode": "weird", "entry": "none", "states": [{"id": "q1"}], "transitions": []},
        {"id": "m3"},
    ],
    "sequences": [
        {"id": "q1", "name": "Dance", "tracks": [{"items": [{"clip": "k1", "start": 5}, "bad", {}]}, "bad", {}]},
        {"id": "q2", "tracks": "x"},
    ],
    "modifiers": [
        {"id": "d1", "type": "spring", "node": "n1"}, {"id": "d2", "type": "look"}, {"id": "d3", "type": "noise", "amount": 9},
        {"id": "d4", "type": "wave"}, {"id": "d5", "type": "drive", "curve": [[0, 1]]}, {"id": "d6", "type": "bogus"}, {"id": "d7"},
    ],
}
SMALL = {"canvas": {"w": 5, "h": "x"}, "nodes": [{"id": "z"}], "params": [{"id": "p"}], "clips": [{"id": "c", "tracks": [{"node": "z", "prop": "x"}]}]}
DIRECT = (None, [], "text", 0, {}, {"canvas": None}, {"canvas": {"w": float("nan"), "h": float("inf")}},
          {"nodes": "x", "params": {"id": "a"}, "clips": 3}, {"format": 99, "name": 3}, copy.deepcopy(RICH))


def run():
    results = {}
    for index, value in enumerate(DIRECT):
        results["direct%d" % index] = outcome(project.normalize, copy.deepcopy(value))
    for key, doc in fuzz([RICH, SMALL], 400, 5):
        data = copy.deepcopy(doc)
        results[key] = [outcome(project.normalize, data), canon(data)]
    return results
