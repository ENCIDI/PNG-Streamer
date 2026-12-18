"""Widget animation: one keyframed clip per widget, the same keys, easing and loop modes
as an avatar clip (app/studio). The clip is baked into dense per-property samples that the
OBS page and the Studio preview both play, so they never disagree about a curve."""
import copy
import random
import re
from typing import Any, Dict, List, Optional

from app.studio import clips, easing

LOOPS = ("once", "loop", "pingpong")
NUMBER_PROPS = ("x", "y", "scale_x", "scale_y", "rotation", "opacity")
STEP_PROPS = ("asset", "visible")
ANIM_PROPS = NUMBER_PROPS + ("color",) + STEP_PROPS
LIMITS = {"x": (-20000, 20000), "y": (-20000, 20000), "scale_x": (-20, 20), "scale_y": (-20, 20),
          "rotation": (-36000, 36000), "opacity": (0, 100)}
FPS = 60
MIN_DURATION, MAX_DURATION = 300, 120000
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
PRESETS = ("fade_in", "fade_out", "pop_in", "pop_out", "slide_up", "slide_down", "slide_left", "slide_right",
           "bounce", "shake", "spin", "fly_across", "fly_back")


def number(value: Any, default: float, low: float, high: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        result = default
    return max(low, min(high, result))


def clean_value(prop: str, value: Any) -> Any:
    if prop in NUMBER_PROPS:
        low, high = LIMITS[prop]
        return number(value, 0.0, low, high)
    if prop == "color":
        return str(value).upper() if _COLOR.match(str(value or "")) else None
    if prop == "visible":
        return 1 if value in (1, True, "1", 1.0) else 0
    if prop == "asset":
        name = str(value or "").replace("\\", "/").rsplit("/", 1)[-1]
        return name
    return None


def clean_ease(value: Any) -> Any:
    if isinstance(value, (list, tuple)) and len(value) == 4:
        try:
            return [float(v) for v in value]
        except (TypeError, ValueError):
            return "linear"
    return value if isinstance(value, str) and value in easing.PRESET_NAMES else "linear"


def normalize_clip(raw: Any, element_ids: List[str], kind: str = "alert") -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    duration = int(number(raw.get("duration"), 3000, MIN_DURATION, MAX_DURATION))
    loop = raw.get("loop") if raw.get("loop") in LOOPS else ("loop" if kind == "overlay" else "once")
    tracks, seen = [], set()
    for track in raw.get("tracks") or []:
        if not isinstance(track, dict):
            continue
        node, prop = str(track.get("node") or ""), track.get("prop")
        if node not in element_ids or prop not in ANIM_PROPS or (node, prop) in seen:
            continue
        keys = []
        for key in track.get("keys") or []:
            if not isinstance(key, dict):
                continue
            value = clean_value(prop, key.get("v"))
            if value is None:
                continue
            keys.append({"t": number(key.get("t"), 0, 0, duration), "v": value, "ease": clean_ease(key.get("ease"))})
        if not keys:
            continue
        keys.sort(key=lambda k: k["t"])
        seen.add((node, prop))
        tracks.append({"node": node, "prop": prop, "keys": keys,
                       "random": number(track.get("random"), 0, 0, 20000) if prop in NUMBER_PROPS else 0.0})
    markers = []
    for marker in raw.get("markers") or []:
        if isinstance(marker, dict) and str(marker.get("name") or "").strip():
            markers.append({"t": number(marker.get("t"), 0, 0, duration), "name": str(marker["name"]).strip()[:40]})
    markers.sort(key=lambda m: m["t"])
    return {"duration": duration, "loop": loop, "tracks": tracks, "markers": markers}


def rest_values(element: Dict[str, Any]) -> Dict[str, Any]:
    """What an element shows when nothing animates it."""
    color = element.get("color") or element.get("fill") or "#FFFFFF"
    return {"x": element["x"], "y": element["y"], "scale_x": 1.0, "scale_y": 1.0, "rotation": 0.0,
            "opacity": element.get("opacity", 100), "color": color, "asset": element.get("asset", ""), "visible": 1}


def _mix(a: str, b: str, t: float) -> str:
    def channels(color: str):
        return [int(color[i:i + 2], 16) for i in (1, 3, 5)]

    return "#" + "".join(f"{max(0, min(255, round(x + (y - x) * t))):02X}" for x, y in zip(channels(a), channels(b)))


def sample_track(track: Dict[str, Any], t: float) -> Any:
    keys, prop = track["keys"], track["prop"]
    if prop == "color":
        if t <= keys[0]["t"]:
            return keys[0]["v"]
        for left, right in zip(keys, keys[1:]):
            if t < right["t"]:
                if left.get("ease") == "hold":
                    return left["v"]
                span = right["t"] - left["t"]
                progress = easing.ease(left.get("ease", "linear"), (t - left["t"]) / span if span > 0 else 1.0)
                return _mix(left["v"], right["v"], max(0.0, min(1.0, progress)))
        return keys[-1]["v"]
    return clips.sample_keys(keys, t, prop in STEP_PROPS)


def pose(widget: Dict[str, Any], t: float, offsets: Optional[Dict[int, float]] = None) -> Dict[str, Dict[str, Any]]:
    """Animated values of every element at clip time t (ms); only animated properties are present."""
    result: Dict[str, Dict[str, Any]] = {}
    for index, track in enumerate(widget["clip"]["tracks"]):
        value = sample_track(track, t)
        if value is None:
            continue
        if track["prop"] in NUMBER_PROPS and offsets:
            low, high = LIMITS[track["prop"]]
            value = max(low, min(high, value + offsets.get(index, 0.0)))
        result.setdefault(track["node"], {})[track["prop"]] = value
    return result


def offsets_for(widget: Dict[str, Any], rng: Optional[random.Random] = None) -> Dict[int, float]:
    rng = rng or random
    return {i: rng.uniform(-t["random"], t["random"]) for i, t in enumerate(widget["clip"]["tracks"]) if t["random"]}


def bake(widget: Dict[str, Any], offsets: Optional[Dict[int, float]] = None, fps: int = FPS) -> Dict[str, Any]:
    """Dense samples of every animated property: {"fps", "frames", "props": {element: {prop: [values]}}}."""
    clip = widget["clip"]
    frames = int(clip["duration"] / 1000.0 * fps) + 1
    props: Dict[str, Dict[str, List[Any]]] = {}
    for frame in range(frames):
        current = pose(widget, min(frame * 1000.0 / fps, clip["duration"]), offsets)
        for node, values in current.items():
            for prop, value in values.items():
                props.setdefault(node, {}).setdefault(prop, []).append(round(value, 3) if isinstance(value, float) else value)
    return {"fps": fps, "frames": frames, "duration": clip["duration"], "loop": clip["loop"], "props": props}


def preset_keys(name: str, element: Dict[str, Any], start: float, length: float, canvas_w: float = 1920) -> Dict[str, List[Dict[str, Any]]]:
    x, y, opacity = element["x"], element["y"], element.get("opacity", 100)
    end = start + length

    def key(t: float, value: Any, ease: str = "out") -> Dict[str, Any]:
        return {"t": round(t), "v": value, "ease": ease}

    if name == "fade_in":
        return {"opacity": [key(start, 0), key(end, opacity)]}
    if name == "fade_out":
        return {"opacity": [key(start, opacity, "in"), key(end, 0)]}
    if name == "pop_in":
        return {"opacity": [key(start, 0), key(end, opacity)], "scale_x": [key(start, 0.6, "outBack"), key(end, 1)],
                "scale_y": [key(start, 0.6, "outBack"), key(end, 1)]}
    if name == "pop_out":
        return {"opacity": [key(start, opacity, "in"), key(end, 0)], "scale_x": [key(start, 1, "in"), key(end, 0.6)],
                "scale_y": [key(start, 1, "in"), key(end, 0.6)]}
    moves = {"slide_up": ("y", 40), "slide_down": ("y", -40), "slide_left": ("x", 40), "slide_right": ("x", -40)}
    if name in moves:
        prop, shift = moves[name]
        base = y if prop == "y" else x
        return {prop: [key(start, base + shift, "outCubic"), key(end, base)],
                "opacity": [key(start, 0), key(end, opacity)]}
    if name == "bounce":
        return {"y": [key(start, y, "out"), key(start + length * .3, y - 60, "in"), key(start + length * .55, y, "out"),
                      key(start + length * .75, y - 24, "in"), key(end, y)]}
    if name == "shake":
        offsets = (0, -14, 14, -10, 10, -5, 5, 0)
        return {"x": [key(start + length * i / (len(offsets) - 1), x + d, "linear") for i, d in enumerate(offsets)]}
    if name == "spin":
        return {"rotation": [key(start, 0, "inOut"), key(end, 360)]}
    if name == "fly_across":
        return {"x": [key(start, -element["w"], "linear"), key(end, canvas_w)]}
    if name == "fly_back":
        return {"x": [key(start, canvas_w, "linear"), key(end, -element["w"])]}
    return {}


def apply_preset(widget: Dict[str, Any], element_id: str, name: str, start: float, length: float) -> bool:
    element = next((e for e in widget["elements"] if e["id"] == element_id), None)
    made = preset_keys(name, element, start, length, widget["size"][0]) if element else {}
    if not made:
        return False
    clip = widget["clip"]
    for prop, keys in made.items():
        track = next((t for t in clip["tracks"] if t["node"] == element_id and t["prop"] == prop), None)
        if track is None:
            track = {"node": element_id, "prop": prop, "keys": [], "random": 0.0}
            clip["tracks"].append(track)
        low, high = min(k["t"] for k in keys), max(k["t"] for k in keys)
        track["keys"] = sorted([k for k in track["keys"] if not low <= k["t"] <= high] + copy.deepcopy(keys),
                               key=lambda k: k["t"])
        clip["duration"] = int(max(clip["duration"], high))
    return True
