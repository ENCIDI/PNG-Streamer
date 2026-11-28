"""OpenRaster (.ora) import — the layered format Krita and GIMP export.

Layers become nodes (groups become group nodes, so a "head" group turns the
head with everything in it). auto_rig() then wires common setups by layer
names: mouth open/closed, eyes open/closed, hair/ears/tail physics."""
import re
import tempfile
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from app.studio import project as pj

MAX_LAYERS = 300
MAX_TOTAL_BYTES = 400 * 1024 * 1024


class OraError(Exception):
    pass


def _float(value: Optional[str], default: float = 0.0) -> float:
    try:
        return float(value) if value is not None else default
    except ValueError:
        return default


def import_ora(source: Path, name: Optional[str] = None) -> str:
    """Create a new avatar project from an .ora file; returns its id."""
    try:
        archive = zipfile.ZipFile(source)
    except (OSError, zipfile.BadZipFile) as error:
        raise OraError("not an OpenRaster file") from error
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_LAYERS * 2 or sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            raise OraError("file is too large")
        try:
            root = ElementTree.fromstring(archive.read("stack.xml"))
        except (KeyError, ElementTree.ParseError) as error:
            raise OraError("stack.xml is missing or broken") from error
        width = int(_float(root.get("w"), 1000))
        height = int(_float(root.get("h"), 1000))
        stack = root.find("stack")
        if stack is None:
            raise OraError("no layers")

        avatar_id = pj.create(pj.normalize({"name": name or Path(source).stem, "canvas": {"w": width, "h": height}}))
        doc = pj.load(avatar_id) or pj.normalize({})
        doc["canvas"] = {"w": width, "h": height}
        members = {info.filename: info for info in infos}
        nodes: List[Dict[str, Any]] = []
        with tempfile.TemporaryDirectory() as tmp:
            _walk(stack, None, 0.0, 0.0, archive, members, Path(tmp), avatar_id, doc, nodes)
        if not nodes:
            pj.delete(avatar_id)
            raise OraError("no image layers")
        doc["nodes"] = nodes
        doc["name"] = name or Path(source).stem
        from app.studio.convert import humanize

        pj.save(avatar_id, humanize(auto_rig(doc)), snapshot=True)
        return avatar_id


def _walk(element, parent: Optional[Dict[str, Any]], ox: float, oy: float, archive, members, tmp: Path,
          avatar_id: str, doc: Dict[str, Any], nodes: List[Dict[str, Any]]) -> List[Tuple[float, float, float, float]]:
    """Children of `element` in stack.xml are listed top-most first; nodes are
    drawn in list order, so they are added bottom-most first. Returns the
    absolute bounding boxes of the created content."""
    boxes = []
    children = list(element)
    for child in reversed(children):
        if len(nodes) >= MAX_LAYERS:
            break
        x = ox + _float(child.get("x"))
        y = oy + _float(child.get("y"))
        visible = child.get("visibility", "visible") != "hidden"
        opacity = min(max(_float(child.get("opacity"), 1.0), 0.0), 1.0)
        label = (child.get("name") or "").strip()
        if child.tag == "stack":
            group = {
                "id": pj.new_id("node", [n["id"] for n in nodes]),
                "name": label or "group",
                "parent": parent["id"] if parent else None,
                "visible": visible,
                "opacity": opacity,
            }
            nodes.append(group)
            inner = _walk(child, group, x, y, archive, members, tmp, avatar_id, doc, nodes)
            if inner:
                left = min(b[0] for b in inner)
                top = min(b[1] for b in inner)
                right = max(b[2] for b in inner)
                bottom = max(b[3] for b in inner)
                group["_abs"] = ((left + right) / 2, (top + bottom) / 2)
                boxes.append((left, top, right, bottom))
            else:
                group["_abs"] = (x, y)
            continue
        if child.tag != "layer":
            continue
        src = PurePosixPath(child.get("src") or "")
        info = members.get(str(src))
        if info is None or src.suffix.lower() not in pj.ASSET_SUFFIXES or ".." in src.parts:
            continue
        file = tmp / f"layer{len(nodes)}{src.suffix.lower()}"
        file.write_bytes(archive.read(info))
        asset = pj.add_asset(avatar_id, doc, file, name=_safe_name(label, src.suffix.lower()))
        w, h = float(asset["w"]), float(asset["h"])
        node = {
            "id": pj.new_id("node", [n["id"] for n in nodes]),
            "name": label or asset["file"],
            "parent": parent["id"] if parent else None,
            "sprite": asset["id"],
            "pivot": [w / 2, h / 2],
            "visible": visible,
            "opacity": opacity,
            "_abs": (x + w / 2, y + h / 2),
        }
        blend = (child.get("composite-op") or "").split(":")[-1]
        node["blend"] = {"plus": "add", "multiply": "multiply", "screen": "screen"}.get(blend, "normal")
        nodes.append(node)
        boxes.append((x, y, x + w, y + h))
    if parent is None:
        _place(nodes)
    return boxes


def _place(nodes: List[Dict[str, Any]]) -> None:
    """Nodes know their absolute centers; groups get theirs only after their
    children are read. Convert everything to parent-relative positions."""
    by_id = {n["id"]: n for n in nodes}
    for node in nodes:
        ax, ay = node.get("_abs", (0.0, 0.0))
        parent = by_id.get(node.get("parent"))
        if parent is not None:
            px, py = parent.get("_abs", (0.0, 0.0))
            node["x"], node["y"] = ax - px, ay - py
        else:
            node["x"], node["y"] = ax, ay
    for node in nodes:
        node.pop("_abs", None)


def _safe_name(label: str, suffix: str) -> str:
    base = re.sub(r"[^\w-]+", "_", label, flags=re.UNICODE).strip("_") or "layer"
    return base[:60] + suffix


# --- automatic rigging by layer names -----------------------------------------
_PATTERNS = {
    "mouth": r"mouth|рот|губ",
    "eyes": r"eye|глаз",
    "open": r"open|откр|talk|говор",
    "closed": r"clos|закр|shut|blink|морг",
    "physics": r"hair|волос|чёлк|челк|ear|уш|ухо|tail|хвост|braid|кос[аы]",
}


def _match(kind: str, text: str) -> bool:
    return re.search(_PATTERNS[kind], text or "", re.IGNORECASE) is not None


def auto_rig(doc: Dict[str, Any]) -> Dict[str, Any]:
    doc = pj.normalize(doc)
    nodes = doc["nodes"]
    children: Dict[Any, List[Dict[str, Any]]] = {}
    for node in nodes:
        children.setdefault(node["parent"], []).append(node)

    def variants(kind: str) -> Optional[Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]]:
        for group in nodes:
            if not _match(kind, group["name"]) or group["sprite"]:
                continue
            kids = [n for n in children.get(group["id"], []) if n["sprite"]]
            opened = [n for n in kids if _match("open", n["name"])]
            closed = [n for n in kids if _match("closed", n["name"])]
            if opened and closed:
                return opened, closed
        layers = [n for n in nodes if n["sprite"] and _match(kind, n["name"])]
        opened = [n for n in layers if _match("open", n["name"])]
        closed = [n for n in layers if _match("closed", n["name"])]
        return (opened, closed) if opened and closed else None

    params = {p["id"] for p in doc["params"]}
    mouth = variants("mouth")
    if mouth:
        opened, closed = mouth
        if "volume" not in params:
            doc["params"].append({"id": "volume", "name": "volume", "type": "number", "source": "mic.volume"})
        tracks = []
        for node in closed:
            tracks.append({"node": node["id"], "prop": "visible", "keys": [{"t": 0, "v": True}, {"t": 200, "v": False}]})
        steps = max(len(opened), 1)
        for index, node in enumerate(opened):
            start = 200 + index * 800 / steps
            end = 200 + (index + 1) * 800 / steps
            keys = [{"t": 0, "v": False}, {"t": start, "v": True}]
            if index < len(opened) - 1:
                keys.append({"t": end, "v": False})
            tracks.append({"node": node["id"], "prop": "visible", "keys": keys})
        doc["clips"].append({"id": "mouth_voice", "name": "mouth", "duration": 1000, "loop": "once", "driver": "volume", "tracks": tracks})
        doc["machines"].append({
            "id": "mouth_layer", "name": "mouth", "entry": "talk",
            "states": [{"id": "talk", "name": "talk", "kind": "clip", "clip": "mouth_voice", "pos": [80, 60]}],
        })
    eyes = variants("eyes")
    if eyes:
        opened, closed = eyes
        doc["params"].append({"id": "blink", "name": "blink", "type": "trigger", "source": "blink"})
        open_tracks = [{"node": n["id"], "prop": "visible", "keys": [{"t": 0, "v": True}]} for n in opened]
        open_tracks += [{"node": n["id"], "prop": "visible", "keys": [{"t": 0, "v": False}]} for n in closed]
        shut_tracks = [{"node": n["id"], "prop": "visible", "keys": [{"t": 0, "v": False}]} for n in opened]
        shut_tracks += [{"node": n["id"], "prop": "visible", "keys": [{"t": 0, "v": True}]} for n in closed]
        doc["clips"] += [
            {"id": "eyes_open", "name": "eyes open", "duration": 100, "loop": "loop", "tracks": open_tracks},
            {"id": "eyes_closed", "name": "eyes closed", "duration": 120, "loop": "once", "tracks": shut_tracks},
        ]
        doc["machines"].append({
            "id": "eyes_layer", "name": "eyes", "entry": "open",
            "states": [
                {"id": "open", "name": "open", "kind": "clip", "clip": "eyes_open", "pos": [80, 60]},
                {"id": "closed", "name": "closed", "kind": "clip", "clip": "eyes_closed", "pos": [320, 60]},
            ],
            "transitions": [
                {"id": "blink_on", "from": "open", "to": "closed", "trigger": "blink", "duration": 0},
                {"id": "blink_off", "from": "closed", "to": "open", "exit": {"mode": "end"}, "duration": 0},
            ],
        })
    for node in nodes:
        if node["sprite"] and _match("physics", node["name"]):
            asset = pj.find(doc["assets"], node["sprite"])
            if asset is not None:  # swing around the top edge
                node["y"] = float(node["y"]) - asset["h"] / 2
                node["pivot"] = [asset["w"] / 2, 0.0]
            doc["modifiers"].append({
                "id": pj.new_id("spring", [m["id"] for m in doc["modifiers"]]),
                "node": node["id"], "type": "spring", "mode": "rotation",
            })
    return pj.normalize(doc)
