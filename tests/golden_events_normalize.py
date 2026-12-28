import copy

from app.modules.events import canvas, nodes
from golden_util import canon, fuzz, outcome


def board():
    types = sorted(nodes.TYPES)[::3] + sorted(nodes.LEGACY_VARIABLES) + sorted(nodes.LEGACY_SIMPLE)
    types += ["data.number", "data.random", "flow.window", "action.tts_control", "trigger.stream", "plugin.gone"]
    items = []
    for index, kind in enumerate(types):
        item = {"id": "n%d" % index, "type": kind, "x": index * 10, "y": 5.5, "props": {"value": index, "mode": "sub", "count": 3},
                "disabled": index % 5 == 0}
        items.append(item)
    items.append({"id": "n0", "type": "data.number"})
    items.append({"id": "p", "type": "data.random", "props": {"min": 2, "max": 9}})
    items.append({"id": "w", "type": "flow.window", "props": {"count": 4}})
    items.append("junk")
    items.append({"type": "x"})
    ids = [i["id"] for i in items if isinstance(i, dict) and i.get("id")]
    links = [{"from": [ids[a], "out"], "to": [ids[b], "in"]} for a, b in ((0, 1), (1, 2), (3, 1))]
    links += [{"from": ["p", "value"], "to": ["w", "in"]}, {"from": ["w", "reached"], "to": ["p", "in"]},
              {"from": ["ghost", "out"], "to": ["n1", "in"]}, {"from": "bad", "to": []}, {"from": [1], "to": [2]}, 5]
    return {
        "format": 1, "view": {"x": 12, "y": -3, "zoom": 2.5}, "nodes": items, "links": links,
        "groups": [{"id": "g1", "rect": [0, 0, 50, 60], "title": "T", "color": "#fff", "enabled": False, "fill": 99,
                    "border": -2, "radius": 3.7},
                   {"id": "g2", "rect": [1, 2, 3]}, {"id": "g3"}, {"rect": [0, 0, 1, 1]}, "x"],
        "notes": [{"id": "t1", "rect": [1, 2, 3, 4], "text": "hello"}, {"id": "t2", "rect": "bad", "text": None}, 4],
    }


DIRECT = (None, [], "x", 3, {}, {"view": None}, {"view": {"zoom": 0}}, {"view": {"zoom": 99, "x": float("nan")}},
          {"nodes": "x", "links": 4, "groups": None, "notes": {"a": 1}}, {"links": [{"from": [["a", "b"]], "to": []}]})


def run():
    results = {}
    for index, value in enumerate(DIRECT):
        results["direct%d" % index] = outcome(canvas.normalize, copy.deepcopy(value))
    base = board()
    results["board"] = outcome(canvas.normalize, copy.deepcopy(base))
    for key, doc in fuzz([base, {"nodes": [{"id": "a", "type": "data.number"}, {"id": "b", "type": "trigger.custom"}],
                                  "links": [{"from": ["a", "value"], "to": ["b", "in"]}], "groups": [{"id": "g", "rect": [1, 2, 3, 4]}]}],
                         300, 17):
        data = copy.deepcopy(doc)
        results[key] = [outcome(canvas.normalize, data), canon(data)]
    return results
