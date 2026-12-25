"""Widgets: browser sources for OBS that the user builds in the Studio (alerts, goals,
counters, "press R!"). A widget is data/widgets/<id>/widget.json plus its assets/.

A widget is a description, not a picture: OBS draws it with the page at /w/<id>
and the Studio draws the same description with Qt by the same rules."""
import copy
import json
import os
import re
import secrets
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from app import paths
from app.modules import logging_manager as logm, safe_zip
from app.modules.widgets import animate

_LOGGER = logm.get_logger(__name__)

FORMAT = 1
EXTENSION = ".pgw"
MAX_PACK_FILES = 1000
MAX_PACK_BYTES = 300 << 20
MAX_ASSET_BYTES = 50 << 20
ELEMENT_TYPES = ("text", "image", "shape", "progress", "sound")
ALIGNS = ("left", "center", "right")
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SOUND_SUFFIXES = {".mp3", ".ogg", ".wav"}
FONT_SUFFIXES = {".ttf", ".otf", ".woff", ".woff2"}
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")

ELEMENT_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "text": {"template": "{name}", "font": "Inter", "size": 48, "bold": True, "italic": False, "color": "#FFFFFF",
             "stroke": "#000000", "stroke_width": 0, "shadow": True, "align": "center", "w": 600, "h": 80},
    "image": {"asset": "", "pool": "", "fit": "contain", "w": 300, "h": 300},
    "shape": {"fill": "#16181E", "fill_opacity": 85, "radius": 16, "border": "#C8F65A", "border_width": 0,
              "w": 400, "h": 120},
    "progress": {"value": "{fields.current}", "max": "{fields.goal}", "fill": "#C8F65A", "back": "#16181E",
                 "radius": 12, "w": 600, "h": 36},
    "sound": {"asset": "", "volume": 80, "delay": 0, "w": 64, "h": 64},
}


def root() -> Path:
    return paths.DATA_DIR / "widgets"


def folder(widget_id: str) -> Path:
    if not _ID.match(widget_id or ""):
        raise ValueError("bad widget id")
    return root() / widget_id


def assets_dir(widget_id: str) -> Path:
    return folder(widget_id) / "assets"


def _number(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def normalize_element(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or raw.get("type") not in ELEMENT_TYPES:
        return None
    kind = raw["type"]
    defaults = ELEMENT_DEFAULTS[kind]
    element: Dict[str, Any] = {"id": str(raw.get("id") or "e" + secrets.token_hex(3)), "type": kind,
                               "x": _number(raw.get("x"), 0, -10000, 10000), "y": _number(raw.get("y"), 0, -10000, 10000),
                               "w": _number(raw.get("w"), defaults["w"], 1, 10000),
                               "h": _number(raw.get("h"), defaults["h"], 1, 10000),
                               "opacity": _number(raw.get("opacity"), 100, 0, 100),
                               "pivot_x": _number(raw.get("pivot_x"), 50, -200, 300),
                               "pivot_y": _number(raw.get("pivot_y"), 50, -200, 300),
                               "name": str(raw.get("name") or "")}
    for key, default in defaults.items():
        if key in ("w", "h"):
            continue
        value = raw.get(key, default)
        if isinstance(default, bool):
            element[key] = bool(value)
        elif isinstance(default, (int, float)):
            element[key] = _number(value, default, 0, 10000)
        else:
            element[key] = str(value if value is not None else default)
    if kind == "text" and element["align"] not in ALIGNS:
        element["align"] = "center"
    if kind == "image" and element["fit"] not in ("contain", "cover", "stretch"):
        element["fit"] = "contain"
    for key in ("asset",):
        if key in element:
            element[key] = Path(element[key]).name
    if "pool" in element:
        element["pool"] = ",".join(n for n in (Path(p.strip()).name for p in element["pool"].split(",")) if n)
    return element


def normalize(raw: Any, widget_id: str = "") -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    size = raw.get("size") if isinstance(raw.get("size"), list) and len(raw.get("size")) == 2 else [1920, 1080]
    widget = {
        "format": FORMAT,
        "id": widget_id or str(raw.get("id") or ""),
        "name": str(raw.get("name") or ""),
        "size": [int(_number(size[0], 1920, 16, 7680)), int(_number(size[1], 1080, 16, 4320))],
        "kind": raw.get("kind") if raw.get("kind") in ("alert", "overlay") else "alert",
        "slug": str(raw.get("slug") or "").strip().lower() if _ID.match(str(raw.get("slug") or "").strip().lower()) else "",
        "gap": int(_number(raw.get("gap"), 500, 0, 30000)),
        "queue": int(_number(raw.get("queue"), 30, 1, 500)),
        "parallel": bool(raw.get("parallel", False)),
        "elements": [e for e in (normalize_element(x) for x in raw.get("elements") or []) if e is not None],
        "variants": [],
        "fields": {},
        "sample": raw.get("sample") if isinstance(raw.get("sample"), dict) else
        {"name": "Viewer", "amount": 500, "currency": "RUB", "text": "Hello!"},
    }
    widget["clip"] = animate.normalize_clip(raw.get("clip"), [e["id"] for e in widget["elements"]], widget["kind"])
    for variant in raw.get("variants") or []:
        if not isinstance(variant, dict) or not isinstance(variant.get("when"), dict):
            continue
        when = variant["when"]
        widget["variants"].append({
            "when": {"field": str(when.get("field") or "amount"), "op": str(when.get("op") or ">="),
                     "value": str(when.get("value") if when.get("value") is not None else "")},
            "override": {str(k): dict(v) for k, v in (variant.get("override") or {}).items() if isinstance(v, dict)},
        })
    for name, value in (raw.get("fields") or {}).items():
        if re.match(r"^[a-z_][a-z0-9_]{0,30}$", str(name)):
            widget["fields"][str(name)] = value if isinstance(value, (int, float, str)) else str(value)
    return widget


def new_widget(name: str, kind: str = "alert") -> Dict[str, Any]:
    widget_id = "w" + secrets.token_hex(4)
    elements = []
    if kind == "alert":
        elements = [
            {"id": "box", "type": "shape", "x": 610, "y": 380, "w": 700, "h": 220, "radius": 24, "border_width": 2},
            {"id": "name", "type": "text", "x": 660, "y": 410, "w": 600, "h": 80, "template": "{name}", "size": 56,
             "color": "#C8F65A"},
            {"id": "amount", "type": "text", "x": 660, "y": 500, "w": 600, "h": 70, "template": "{amount} {currency}",
             "size": 40},
        ]
    widget = normalize({"name": name, "kind": kind, "elements": elements, "clip": {"duration": 5000}}, widget_id)
    if kind == "alert":
        for element_id, preset, start, length in (("box", "pop_in", 0, 400), ("name", "slide_up", 100, 450),
                                                  ("amount", "fade_in", 250, 450)):
            animate.apply_preset(widget, element_id, preset, start, length)
        for element in widget["elements"]:
            animate.apply_preset(widget, element["id"], "fade_out", 4700, 300)
    save(widget)
    return widget


def find(name: str) -> Optional[str]:
    """The id of the widget a link names: its id or its own address."""
    name = str(name or "").strip().lower()
    if not _ID.match(name):
        return None
    if (folder(name) / "widget.json").is_file():
        return name
    return next((w["id"] for w in list_widgets() if w["slug"] == name), None)


def slug_free(slug: str, widget_id: str) -> bool:
    slug = slug.strip().lower()
    if not slug:
        return True
    if not _ID.match(slug):
        return False
    other = find(slug)
    return other is None or other == widget_id


def load(widget_id: str) -> Optional[Dict[str, Any]]:
    try:
        raw = json.loads((folder(widget_id) / "widget.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return normalize(raw, widget_id)


def save(widget: Dict[str, Any]) -> None:
    target = folder(widget["id"])
    target.mkdir(parents=True, exist_ok=True)
    (target / "assets").mkdir(exist_ok=True)
    temp = target / "widget.tmp"
    temp.write_text(json.dumps(normalize(widget, widget["id"]), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, target / "widget.json")


def list_widgets() -> List[Dict[str, Any]]:
    found = []
    if root().exists():
        for item in sorted(root().iterdir()):
            if item.is_dir() and _ID.match(item.name):
                widget = load(item.name)
                if widget is not None:
                    found.append(widget)
    return sorted(found, key=lambda w: (w["name"] or w["id"]).casefold())


def delete(widget_id: str) -> None:
    shutil.rmtree(folder(widget_id), ignore_errors=True)


def duplicate(widget_id: str) -> Optional[Dict[str, Any]]:
    widget = load(widget_id)
    if widget is None:
        return None
    copy_id = "w" + secrets.token_hex(4)
    shutil.copytree(folder(widget_id), folder(copy_id))
    widget = copy.deepcopy(widget)
    widget["id"] = copy_id
    widget["slug"] = ""
    widget["name"] = (widget["name"] or widget_id) + " 2"
    save(widget)
    return widget


def import_asset(widget_id: str, source: Path) -> Optional[str]:
    source = Path(source)
    if source.suffix.lower() not in IMAGE_SUFFIXES | SOUND_SUFFIXES | FONT_SUFFIXES or not source.is_file():
        return None
    target_dir = assets_dir(widget_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w.\-]+", "_", source.name)
    target = target_dir / name
    counter = 2
    while target.exists() and target.read_bytes() != source.read_bytes():
        target = target_dir / f"{Path(name).stem}-{counter}{Path(name).suffix}"
        counter += 1
    shutil.copy2(source, target)
    return target.name


def assets(widget_id: str) -> List[str]:
    directory = assets_dir(widget_id)
    return sorted(p.name for p in directory.iterdir() if p.is_file()) if directory.exists() else []


def asset_path(widget_id: str, name: str) -> Optional[Path]:
    try:
        directory = assets_dir(widget_id).resolve()
    except ValueError:
        return None
    path = (directory / Path(name).name).resolve()
    return path if path.is_file() and path.parent == directory else None


def export(widget_id: str, destination: Path) -> Path:
    destination = Path(destination)
    if destination.suffix.lower() != EXTENSION:
        destination = destination.with_suffix(EXTENSION)
    widget = load(widget_id)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("widget.json", json.dumps(widget, ensure_ascii=False, indent=1))
        for name in assets(widget_id):
            pack.write(assets_dir(widget_id) / name, f"assets/{name}")
    return destination


def import_pack(source: Path, widget_id: str = "") -> Optional[Dict[str, Any]]:
    """A .pgw file -> a new widget; paths inside the zip never leave its assets folder."""
    try:
        with zipfile.ZipFile(source) as pack, tempfile.TemporaryDirectory() as staging:
            infos = safe_zip.validate(pack, MAX_PACK_FILES, names=False)
            raw = json.loads(safe_zip.read_member(pack, "widget.json", MAX_ASSET_BYTES).decode("utf-8"))
            widget = normalize(raw, widget_id or "w" + secrets.token_hex(4))
            widget["slug"] = ""
            kept = []
            budget = MAX_PACK_BYTES
            for info in infos:
                parts = Path(info.filename).parts
                if len(parts) != 2 or parts[0] != "assets" or info.is_dir():
                    continue
                name = Path(parts[1]).name
                if Path(name).suffix.lower() not in IMAGE_SUFFIXES | SOUND_SUFFIXES | FONT_SUFFIXES:
                    continue
                if info.file_size > MAX_ASSET_BYTES:
                    continue
                with pack.open(info) as member:
                    budget -= safe_zip.copy_limited(member, Path(staging) / name, min(MAX_ASSET_BYTES, budget))
                kept.append(name)
            target = assets_dir(widget["id"])
            target.mkdir(parents=True, exist_ok=True)
            for name in kept:
                shutil.copyfile(Path(staging) / name, target / name)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        _LOGGER.warning("Widget pack %s could not be read", source)
        return None
    save(widget)
    return widget
