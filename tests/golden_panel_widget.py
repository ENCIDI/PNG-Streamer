from app.modules import panel_layout as pl
from golden_util import fuzz, outcome

PARAMS = [
    {"id": "wave", "type": "trigger", "manual": True, "name": "Wave", "hotkey": "F1"},
    {"id": "hat", "type": "bool", "manual": True, "name": ""},
    {"id": "size", "type": "number", "manual": True, "name": "Size", "min": 2, "max": 9},
    {"id": "auto", "type": "number", "manual": False},
    {"id": "auto_bool", "type": "bool"},
    {"id": "odd", "type": "weird", "manual": True},
]
CONTEXTS = (
    {"params": PARAMS, "sequences": [], "profiles": [], "sound_profiles": [], "chat_enabled": True,
     "slots": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]},
    {"params": PARAMS, "sequences": [], "profiles": [], "sound_profiles": [], "slots": [{"id": 1, "name": "A"}]},
    {"params": PARAMS, "sequences": [], "profiles": [], "sound_profiles": []},
    {"params": PARAMS, "sequences": [], "profiles": [], "sound_profiles": [], "slots": [{"id": 3, "name": "C"}, {"id": 1, "name": "A"}]},
)
LOOKUP = {
    "params": {p["id"]: p for p in PARAMS},
    "sequences": {"s1": {"id": "s1", "name": "Dance"}, "s2": {"id": "s2", "name": ""}},
    "profiles": {1: {"id": 1, "name": "Main"}, 2: {"id": 2, "name": "Alt"}},
    "sound_profiles": {1: {"id": 1, "name": "Voice"}, 5: {"id": 5, "name": "Far"}},
}
CELL = {"id": "i1", "x": 1, "y": 2, "w": 2, "h": 1}


def bases():
    out = []
    for target in ("wave", "hat", "size", "auto", "auto_bool", "odd", "missing", 3):
        out.append({**CELL, "type": "button", "action": "param", "target": target, "label": "", "color": "#FF6B6B"})
    for target in ("s1", "s2", "none", "", 4):
        out.append({**CELL, "type": "button", "action": "sequence", "target": target, "label": "Go", "color": ""})
    for target in ("tag", "", 7):
        out.append({**CELL, "type": "button", "action": "event", "target": target, "label": "", "color": ""})
    for action in ("profile", "sound-profile"):
        for target in (1, "1", "2", 5, 9, "x", None, 1.7):
            for slot in (None, 1, 2, 3):
                item = {**CELL, "type": "button", "action": action, "target": target, "label": "", "color": ""}
                if slot is not None:
                    item["slot"] = slot
                out.append(item)
    for target in ("wave", "size", "auto", "hat", "missing"):
        out.append({**CELL, "type": "slider", "target": target, "label": "", "color": "#5AC8FA"})
    for text in ("", "hi"):
        out.append({**CELL, "type": "label", "text": text, "align": "center"})
    out.append({**CELL, "type": "chat"})
    for kind in ("profiles", "sounds", "avatar", "meter"):
        for slot in (None, 1, 2, 3, "2", 0):
            item = {**CELL, "type": kind}
            if slot is not None:
                item["slot"] = slot
            out.append(item)
    return out


def t(key):
    return "T:" + key


def run():
    results = {}
    cases = fuzz(bases(), 6, 11)
    for c_index, context in enumerate(CONTEXTS):
        ctx = dict(context)
        ctx["profiles"] = list(LOOKUP["profiles"].values())
        ctx["sound_profiles"] = list(LOOKUP["sound_profiles"].values())
        ctx["sequences"] = list(LOOKUP["sequences"].values())
        for key, item in cases:
            results["c%d|%s" % (c_index, key)] = outcome(pl._widget, item, ctx, LOOKUP, t)
    return results
