"""The user's own templates: a group of the event board saved as a file (.pgg) in the data folder.

A template carries its nodes, wires and frame, plus the widgets its nodes point at, so one file brings a whole
feature (a board and the widget it drives) to another computer."""
import base64
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from app import paths

KEY = "pngstreamer-events-group"
EXTENSION = ".pgg"
MAX_BYTES = 40 * 1024 * 1024
MAX_NODES = 600
WIDGET_KINDS = ("action.widget", "trigger.widget_marker")


def folder() -> Path:
    return paths.DATA_DIR / "event_templates"


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:40] or "template"


def parse(text: str) -> Optional[Dict[str, Any]]:
    """The template inside a text, or None when it is not one (or is not safe to take)."""
    if len(text) > MAX_BYTES:
        return None
    try:
        data = json.loads(text)
        frame = data["group"]
        width, height = (float(v) for v in frame["size"])
    except (ValueError, KeyError, TypeError):
        return None
    if not isinstance(data, dict) or KEY not in data or not isinstance(frame, dict):
        return None
    nodes = [n for n in data.get("nodes") or [] if isinstance(n, dict) and n.get("id") and n.get("type")]
    if not nodes or len(nodes) > MAX_NODES or width <= 0 or height <= 0:
        return None
    widgets = data.get("widgets") if isinstance(data.get("widgets"), dict) else {}
    return {**data, "nodes": nodes, "widgets": {str(k): str(v) for k, v in widgets.items() if isinstance(v, str)}}


def widget_ids(nodes: List[Dict[str, Any]]) -> List[str]:
    found = {str((n.get("props") or {}).get("widget") or "") for n in nodes if n.get("type") in WIDGET_KINDS}
    return sorted(found - {""})


def widgets_payload(ids: List[str]) -> Dict[str, str]:
    """The widgets (with their pictures and sounds) packed so they travel inside the template file."""
    from app.modules.widgets import store

    payload: Dict[str, str] = {}
    for widget_id in ids:
        try:
            if store.load(widget_id) is None:
                continue
        except ValueError:
            continue
        with tempfile.TemporaryDirectory() as temp:
            packed = store.export(widget_id, Path(temp) / "w.pgw")
            payload[widget_id] = base64.b64encode(packed.read_bytes()).decode("ascii")
    return payload


def install_widgets(payload: Dict[str, str]) -> List[str]:
    """Brings the packed widgets in under their own names; one the user already has is left alone."""
    from app.modules.widgets import store

    made: List[str] = []
    for widget_id, text in payload.items():
        if not store._ID.match(widget_id) or store.find(widget_id) is not None:
            continue
        try:
            raw = base64.b64decode(text.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError):
            continue
        with tempfile.TemporaryDirectory() as temp:
            pack = Path(temp) / "w.pgw"
            pack.write_bytes(raw)
            if store.import_pack(pack, widget_id) is not None:
                made.append(widget_id)
    return made


def _path(template_id: str) -> Path:
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,60}$", template_id or ""):
        raise ValueError("bad template id")
    return folder() / (template_id + EXTENSION)


def list_user() -> List[Dict[str, str]]:
    found = []
    if folder().is_dir():
        for path in sorted(folder().glob("*" + EXTENSION)):
            try:
                data = parse(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                data = None
            if data is not None:
                found.append({"id": path.stem, "title": str(data["group"].get("title") or path.stem)})
    return sorted(found, key=lambda t: t["title"].casefold())


def read(template_id: str) -> Optional[Dict[str, Any]]:
    try:
        return parse(_path(template_id).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None


def add(text: str, title: str = "") -> Optional[str]:
    """Keeps a template file's content in the library; returns its id."""
    data = parse(text)
    if data is None:
        return None
    if title.strip():
        data["group"]["title"] = title.strip()
    name = str(data["group"].get("title") or "") or "template"
    base = _slug(name)
    template_id, counter = base, 2
    while _path(template_id).exists():
        template_id, counter = f"{base}-{counter}", counter + 1
    folder().mkdir(parents=True, exist_ok=True)
    _path(template_id).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return template_id


def rename(template_id: str, title: str) -> bool:
    data = read(template_id)
    if data is None or not title.strip():
        return False
    data["group"]["title"] = title.strip()
    _path(template_id).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return True


def remove(template_id: str) -> bool:
    try:
        _path(template_id).unlink()
    except (OSError, ValueError):
        return False
    return True


def export(template_id: str, destination: Path) -> bool:
    try:
        text = _path(template_id).read_text(encoding="utf-8")
        Path(destination).write_text(text, encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    return True
