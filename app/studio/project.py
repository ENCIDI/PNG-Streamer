"""Avatar project format and storage.

A project lives in data/avatars/<id>/: avatar.json, assets/ (images) and
history/ (snapshots). See docs/internal/studio-design.md for the format."""
import copy
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from app import paths
from app.modules import imagesize, logging_manager as logm

_LOGGER = logm.get_logger(__name__)

FORMAT = 1
MAX_HISTORY = 30
ASSET_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

# Properties animation can drive. Step properties switch instead of blending.
NUMERIC_PROPS = ("x", "y", "rotation", "scale_x", "scale_y", "skew", "opacity", "tint_amount", "shake")
STEP_PROPS = ("sprite", "visible", "z")
SHAPE_PREFIX = "shape:"

PARAM_TYPES = ("number", "bool", "trigger")
PARAM_SOURCES = (
    "none",
    "mic.volume",
    "mic.speaking",
    "mic.start",
    "mic.end",
    "blink",
    "time",
    "keyboard",
    "keyboard.press",
    "mouse.x",
    "mouse.y",
    "chat",
)
BLEND_MODES = ("normal", "add", "multiply", "screen")
LOOP_MODES = ("once", "loop", "pingpong")
EXIT_MODES = ("any", "end", "marker", "time")
OPERATORS = (">", ">=", "<", "<=", "==", "!=")
STATE_KINDS = ("clip", "blend1d", "empty")
MODIFIER_TYPES = ("spring", "look", "noise", "wave", "drive")

NODE_DEFAULTS: Dict[str, Any] = {
    "name": "",
    "parent": None,
    "sprite": None,
    "pivot": [0.0, 0.0],
    "x": 0.0,
    "y": 0.0,
    "rotation": 0.0,
    "scale": [1.0, 1.0],
    "skew": 0.0,
    "opacity": 1.0,
    "tint": {"color": "#ffffff", "amount": 0.0},
    "blend": "normal",
    "visible": True,
    "z": 0,
    "shake": 0.0,
    "mesh": None,
    "locked": False,
}


# A scene input. "source" is only a suggestion (used by the Studio preview and
# as the starting binding); how the input is driven on stream lives in the
# image profile, see app/studio/bindings.py.
PARAM_DEFAULTS: Dict[str, Any] = {
    "name": "",
    "type": "number",
    "default": 0.0,
    "min": 0.0,
    "max": 1.0,
    "source": "none",
}
# Fields of a binding that 3.1 development builds kept inside the scene.
PROFILE_KEYS = ("curve", "smooth", "threshold", "blink", "hotkey", "hotkey_mode", "show_in_launch")

CLIP_DEFAULTS: Dict[str, Any] = {"name": "", "duration": 1000, "loop": "loop", "driver": None, "tracks": [], "markers": []}
STATE_DEFAULTS: Dict[str, Any] = {
    "name": "",
    "kind": "clip",
    "clip": None,
    "speed": 1.0,
    "blend": {"param": None, "points": []},
    "pos": [0.0, 0.0],
    "group": None,
}
TRANSITION_DEFAULTS: Dict[str, Any] = {
    "from": "*",
    "to": None,
    "trigger": None,
    "conditions": [],
    "exit": {"mode": "any", "marker": None, "time": 0},
    "duration": 150,
    "curve": "inOut",
    "offset": 0,
    "interruptible": True,
    "priority": 0,
}
MACHINE_DEFAULTS: Dict[str, Any] = {
    "name": "",
    "mask": None,
    "mode": "override",
    "weight": 1.0,
    "entry": None,
    "states": [],
    "transitions": [],
    "groups": [],
}
SEQUENCE_DEFAULTS: Dict[str, Any] = {"name": "", "trigger": None, "length": 3000, "tracks": [], "markers": []}
SEQUENCE_ITEM_DEFAULTS: Dict[str, Any] = {"clip": None, "start": 0, "length": 1000, "speed": 1.0, "fade_in": 0, "fade_out": 0}
MODIFIER_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "spring": {"mode": "rotation", "stiffness": 0.4, "damping": 0.5, "strength": 0.5, "gravity": 0.0, "limit": 35.0},
    "look": {"mode": "offset", "param_x": None, "param_y": None, "range_x": 20.0, "range_y": 20.0, "smooth_ms": 120},
    "noise": {"prop": "rotation", "amount": 3.0, "frequency": 1.0, "param": None},
    "wave": {"prop": "scale_y", "amplitude": 0.02, "period_ms": 3600, "phase": 0.0, "param": None},
    "drive": {"prop": "rotation", "param": None, "curve": [[0.0, 0.0], [1.0, 10.0]], "mode": "add"},
}

EMPTY_PROJECT: Dict[str, Any] = {
    "format": FORMAT,
    "name": "",
    "canvas": {"w": 1000, "h": 1000},
    "assets": [],
    "nodes": [],
    "params": [],
    "clips": [],
    "machines": [],
    "sequences": [],
    "modifiers": [],
}


# --- normalization -------------------------------------------------------------
def _merge(defaults: Any, stored: Any) -> Any:
    if not isinstance(defaults, dict) or not isinstance(stored, dict):
        return copy.deepcopy(stored)
    merged = copy.deepcopy(defaults)
    for key, value in stored.items():
        merged[key] = _merge(merged[key], value) if key in merged else copy.deepcopy(value)
    return merged


def _num(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def _items(doc: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
    value = doc.get(key)
    return [item for item in value if isinstance(item, dict) and item.get("id")] if isinstance(value, list) else []


def normalize(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Fill defaults and drop broken entries so the engine never has to guess."""
    doc = _merge(EMPTY_PROJECT, doc if isinstance(doc, dict) else {})
    doc["format"] = FORMAT
    canvas = doc["canvas"]
    canvas["w"] = max(16, int(_num(canvas.get("w"), 1000)))
    canvas["h"] = max(16, int(_num(canvas.get("h"), 1000)))
    doc["assets"] = [a for a in _items(doc, "assets") if a.get("file")]

    nodes = [_merge(NODE_DEFAULTS, n) for n in _items(doc, "nodes")]
    ids = {n["id"] for n in nodes}
    for node in nodes:
        if node["parent"] not in ids or node["parent"] == node["id"]:
            node["parent"] = None
        if node.get("mesh") is not None:
            from app.studio import mesh as meshes

            node["mesh"] = meshes.normalize(node["mesh"])
        if node["blend"] not in BLEND_MODES:
            node["blend"] = "normal"
    doc["nodes"] = _break_cycles(nodes)

    doc["params"] = [_merge(PARAM_DEFAULTS, p) for p in _items(doc, "params")]
    for param in doc["params"]:
        if param["type"] not in PARAM_TYPES:
            param["type"] = "number"
        if param["source"] not in PARAM_SOURCES:
            param["source"] = "none"
    doc["clips"] = [_merge(CLIP_DEFAULTS, c) for c in _items(doc, "clips")]
    for clip in doc["clips"]:
        clip["duration"] = max(1, int(_num(clip["duration"], 1000)))
        if clip["loop"] not in LOOP_MODES:
            clip["loop"] = "loop"
        clip["tracks"] = [t for t in clip["tracks"] if isinstance(t, dict) and t.get("node") and t.get("prop")]
        for track in clip["tracks"]:
            keys = [k for k in track.get("keys", []) if isinstance(k, dict) and "t" in k]
            track["keys"] = sorted(keys, key=lambda k: _num(k.get("t")))
    doc["machines"] = [_merge(MACHINE_DEFAULTS, m) for m in _items(doc, "machines")]
    for machine in doc["machines"]:
        machine["states"] = [_merge(STATE_DEFAULTS, s) for s in _items(machine, "states")]
        state_ids = {s["id"] for s in machine["states"]}
        machine["transitions"] = [
            t
            for t in (_merge(TRANSITION_DEFAULTS, t) for t in _items(machine, "transitions"))
            if t["to"] in state_ids and (t["from"] == "*" or t["from"] in state_ids)
        ]
        if machine["entry"] not in state_ids:
            machine["entry"] = machine["states"][0]["id"] if machine["states"] else None
        if machine["mode"] not in ("override", "additive"):
            machine["mode"] = "override"
    doc["sequences"] = [_merge(SEQUENCE_DEFAULTS, s) for s in _items(doc, "sequences")]
    for sequence in doc["sequences"]:
        sequence["tracks"] = [
            {"items": [_merge(SEQUENCE_ITEM_DEFAULTS, i) for i in t.get("items", []) if isinstance(i, dict)]}
            for t in sequence["tracks"]
            if isinstance(t, dict)
        ]
    doc["modifiers"] = [
        _merge({"enabled": True, "node": None, "type": m.get("type"), **MODIFIER_DEFAULTS[m["type"]]}, m)
        for m in _items(doc, "modifiers")
        if m.get("type") in MODIFIER_TYPES
    ]
    return doc


def _break_cycles(nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_id = {n["id"]: n for n in nodes}
    for node in nodes:
        seen = {node["id"]}
        parent = node["parent"]
        while parent is not None:
            if parent in seen:
                node["parent"] = None
                break
            seen.add(parent)
            parent = by_id[parent]["parent"]
    return nodes


def new_id(prefix: str, existing: Iterable[str]) -> str:
    taken = set(existing)
    index = 1
    while f"{prefix}{index}" in taken:
        index += 1
    return f"{prefix}{index}"


def all_ids(doc: Dict[str, Any]) -> List[str]:
    ids = []
    for key in ("assets", "nodes", "params", "clips", "machines", "sequences", "modifiers"):
        ids.extend(item["id"] for item in doc.get(key, []))
    for machine in doc.get("machines", []):
        ids.extend(s["id"] for s in machine.get("states", []))
        ids.extend(t["id"] for t in machine.get("transitions", []))
    return ids


def find(items: List[Dict[str, Any]], item_id: Any) -> Optional[Dict[str, Any]]:
    return next((item for item in items if item.get("id") == item_id), None)


def find_param(doc: Dict[str, Any], key: Any) -> Optional[Dict[str, Any]]:
    """By id or by (case-insensitive) name."""
    text = str(key).strip()
    params = doc.get("params", [])
    return find(params, text) or next((p for p in params if str(p.get("name", "")).casefold() == text.casefold()), None)


def ordered_nodes(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Depth-first order (parents before children), keeping sibling order."""
    children: Dict[Any, List[Dict[str, Any]]] = {}
    for node in doc["nodes"]:
        children.setdefault(node["parent"], []).append(node)
    result: List[Dict[str, Any]] = []

    def walk(parent: Any) -> None:
        for node in children.get(parent, []):
            result.append(node)
            walk(node["id"])

    walk(None)
    return result


def node_depths(doc: Dict[str, Any]) -> Dict[str, int]:
    depths: Dict[str, int] = {}
    for node in ordered_nodes(doc):
        depths[node["id"]] = depths.get(node["parent"], -1) + 1 if node["parent"] else 0
    return depths


# --- storage -------------------------------------------------------------------
def avatars_dir() -> Path:
    return paths.DATA_DIR / "avatars"


def project_dir(avatar_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "", str(avatar_id))
    if not safe:
        raise ValueError("bad avatar id")
    return avatars_dir() / safe


def project_file(avatar_id: str) -> Path:
    return project_dir(avatar_id) / "avatar.json"


def assets_dir(avatar_id: str) -> Path:
    return project_dir(avatar_id) / "assets"


_CACHE: Dict[str, Any] = {}


def load(avatar_id: str) -> Optional[Dict[str, Any]]:
    path = project_file(avatar_id)
    try:
        stat = path.stat()
    except OSError:
        return None
    signature = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(str(path))
    if cached and cached[0] == signature:
        return copy.deepcopy(cached[1])
    try:
        doc = normalize(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        _LOGGER.exception("Avatar project %s is broken", avatar_id)
        return None
    _CACHE[str(path)] = (signature, doc)
    return copy.deepcopy(doc)


def revision(avatar_id: str) -> int:
    try:
        return project_file(avatar_id).stat().st_mtime_ns
    except (OSError, ValueError):
        return 0


def save(avatar_id: str, doc: Dict[str, Any], snapshot: bool = False) -> None:
    path = project_file(avatar_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = normalize(doc)
    for param in clean["params"]:  # bindings belong to profiles
        for key in PROFILE_KEYS:
            param.pop(key, None)
    data = json.dumps(clean, ensure_ascii=False, indent=1)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    _CACHE.pop(str(path), None)
    if snapshot:
        make_snapshot(avatar_id)


def make_snapshot(avatar_id: str) -> Optional[Path]:
    source = project_file(avatar_id)
    if not source.exists():
        return None
    history = project_dir(avatar_id) / "history"
    history.mkdir(parents=True, exist_ok=True)
    target = history / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    shutil.copy2(source, target)
    for old in sorted(history.glob("*.json"))[:-MAX_HISTORY]:
        old.unlink(missing_ok=True)
    return target


def history(avatar_id: str) -> List[Path]:
    folder = project_dir(avatar_id) / "history"
    return sorted(folder.glob("*.json"), reverse=True) if folder.exists() else []


def create(doc: Dict[str, Any]) -> str:
    avatars_dir().mkdir(parents=True, exist_ok=True)
    avatar_id = secrets.token_hex(4)
    while project_dir(avatar_id).exists():
        avatar_id = secrets.token_hex(4)
    assets_dir(avatar_id).mkdir(parents=True, exist_ok=True)
    save(avatar_id, doc)
    _LOGGER.info("Avatar project created: %s", avatar_id)
    return avatar_id


def list_scenes() -> List[Dict[str, Any]]:
    """Every scene in the library: [{"id", "name"}], by name."""
    folder = avatars_dir()
    scenes = []
    for entry in (folder.iterdir() if folder.exists() else []):
        if (entry / "avatar.json").exists():
            doc = load(entry.name)
            if doc is not None:
                scenes.append({"id": entry.name, "name": doc.get("name") or entry.name})
    return sorted(scenes, key=lambda s: str(s["name"]).casefold())


def duplicate(avatar_id: str) -> str:
    new = secrets.token_hex(4)
    while project_dir(new).exists():
        new = secrets.token_hex(4)
    shutil.copytree(project_dir(avatar_id), project_dir(new), ignore=shutil.ignore_patterns("history"))
    return new


def delete(avatar_id: str) -> None:
    shutil.rmtree(project_dir(avatar_id), ignore_errors=True)


def add_asset(avatar_id: str, doc: Dict[str, Any], source: Path, name: Optional[str] = None) -> Dict[str, Any]:
    """Copy an image into the project's assets and register it in `doc`."""
    source = Path(source)
    if source.suffix.lower() not in ASSET_SUFFIXES:
        raise ValueError("unsupported image type")
    folder = assets_dir(avatar_id)
    folder.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^\w.-]", "_", name or source.name) or "image.png"
    stem, suffix = Path(base).stem, Path(base).suffix or source.suffix
    target = folder / f"{stem}{suffix}"
    counter = 2
    while target.exists():
        target = folder / f"{stem}-{counter}{suffix}"
        counter += 1
    shutil.copy2(source, target)
    size = imagesize.image_size(target) or (1, 1)
    asset = {"id": new_id("img", all_ids(doc)), "file": target.name, "w": size[0], "h": size[1]}
    doc.setdefault("assets", []).append(asset)
    return asset


def asset_path(avatar_id: str, doc: Dict[str, Any], asset_id: Any) -> Optional[Path]:
    asset = find(doc.get("assets", []), asset_id)
    if asset is None:
        return None
    path = assets_dir(avatar_id) / Path(str(asset["file"])).name
    return path if path.exists() else None


def unused_assets(doc: Dict[str, Any]) -> List[str]:
    used = {n.get("sprite") for n in doc["nodes"]}
    for clip in doc["clips"]:
        for track in clip["tracks"]:
            if track["prop"] == "sprite":
                used.update(k.get("v") for k in track["keys"])
    return [a["id"] for a in doc["assets"] if a["id"] not in used]
