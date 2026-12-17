"""How a profile drives a scene: input bindings and the output in OBS.

A scene (Studio project) only declares its inputs: id, name, type, range and a
suggested source. Everything about the stream lives in the image profile:

    profile["bindings"][input_id] = {source, curve, smooth, threshold, blink,
                                     hotkey, hotkey_mode, show_in_launch}
    profile["output"] = {anchor, scale, x, y, flip}

bind() merges both into the param list the engine runs, so the runtime keeps
working with one flat definition per input."""
import copy
from typing import Any, Dict, Iterable, Optional

from app.modules.output import ANCHOR_POINTS, ANCHORS, OUTPUT_DEFAULTS, merge as _merge, normalize_output, num as _num, place  # noqa: F401
from app.studio.project import PARAM_SOURCES

BINDING_DEFAULTS: Dict[str, Any] = {
    "source": "none",
    "curve": [[0.0, 0.0], [1.0, 1.0]],
    "smooth": {"attack_ms": 0, "release_ms": 0},
    "threshold": 0.1,
    "blink": {"min_ms": 2000, "max_ms": 5000},
    "hotkey": "",
    "hotkey_mode": "toggle",
    "show_in_launch": False,
    "chat": {"event": "command", "command": "", "minimum": 0, "who": "all", "cooldown": 10, "user_cooldown": 30},
}
BINDING_KEYS = tuple(BINDING_DEFAULTS)
HOTKEY_MODES = ("toggle", "hold")

def normalize_binding(stored: Any, param: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Defaults <- the scene's suggested source <- what the profile stored."""
    suggested = {"source": param.get("source", "none")} if param else {}
    binding = _merge(_merge(BINDING_DEFAULTS, suggested), stored)
    if binding["source"] not in PARAM_SOURCES:
        binding["source"] = "none"
    if binding["hotkey_mode"] not in HOTKEY_MODES:
        binding["hotkey_mode"] = "toggle"
    binding["threshold"] = _num(binding["threshold"], 0.1, 0.0, 1.0)
    binding["hotkey"] = str(binding["hotkey"] or "")
    binding["show_in_launch"] = bool(binding["show_in_launch"])
    from app.studio.chat_triggers import normalize_chat

    binding["chat"] = normalize_chat(binding.get("chat"))
    if not isinstance(binding["curve"], list) or not binding["curve"]:
        binding["curve"] = copy.deepcopy(BINDING_DEFAULTS["curve"])
    return binding


def _clean_partial(stored: Dict[str, Any]) -> Dict[str, Any]:
    """Only the fields a profile actually set, each made valid; the rest keeps
    following the scene's suggestion and the defaults."""
    full = normalize_binding(stored)
    return {key: full[key] for key in BINDING_KEYS if key in stored}


def normalize_bindings(stored: Any) -> Dict[str, Dict[str, Any]]:
    """Keeps only what the profile changed; unknown inputs are kept too, so a
    binding survives while an input is temporarily missing from the scene."""
    if not isinstance(stored, dict):
        return {}
    return {str(pid): _clean_partial(value) for pid, value in stored.items() if isinstance(value, dict)}


def binding_for(profile: Optional[Dict[str, Any]], param: Dict[str, Any]) -> Dict[str, Any]:
    stored = ((profile or {}).get("bindings") or {}).get(param["id"])
    return normalize_binding(stored, param)


def bind(doc: Dict[str, Any], profile: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """A copy of the scene whose params carry the profile's bindings."""
    bound = copy.copy(doc)
    bound["params"] = [{**copy.deepcopy(p), **binding_for(profile, p)} for p in doc.get("params", [])]
    return bound


def is_manual(binding: Dict[str, Any]) -> bool:
    """Inputs people press (hotkey, panel, API) — chat-driven ones too."""
    return binding.get("source", "none") in ("none", "chat")


def extract_legacy(params: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    """Bindings that 3.1 development builds stored inside the scene."""
    result: Dict[str, Dict[str, Any]] = {}
    for param in params or []:
        if not isinstance(param, dict) or not param.get("id"):
            continue
        found = {key: copy.deepcopy(param[key]) for key in BINDING_KEYS if key in param}
        if found:
            result[str(param["id"])] = _clean_partial(found)
    return result


def bound_params(profile: Optional[Dict[str, Any]]) -> list:
    """The inputs of the profile's scene with the profile's bindings."""
    from app.studio import project as pj

    if not profile or profile.get("mode") != "advanced" or not profile.get("avatar"):
        return []
    doc = pj.load(profile["avatar"])
    return bind(doc, profile)["params"] if doc else []


def sequence_names(profile: Optional[Dict[str, Any]]) -> list:
    """The names of the sequences of the profile's scene."""
    from app.studio import project as pj

    if not profile or profile.get("mode") != "advanced" or not profile.get("avatar"):
        return []
    doc = pj.load(profile["avatar"])
    return [str(s.get("name") or s.get("id")) for s in (doc or {}).get("sequences", [])]


SOURCES_FOR_TYPE = {
    "number": ("none", "mic.volume", "mouse.x", "mouse.y", "time", "keyboard"),
    "bool": ("none", "chat", "mic.speaking", "keyboard"),
    "trigger": ("none", "chat", "mic.start", "mic.end", "blink", "keyboard.press", "keyboard"),
}
