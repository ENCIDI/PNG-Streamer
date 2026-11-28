"""Readable names of undo steps for the History panel and Edit → Undo.

Edits are recorded with short internal texts ("reorder layer", "edit"…) and a
path. A pro editor shows "Avatar · Position X" or "Delete layer" instead, in
the user's language: known texts have `undo.<text>` strings, the rest are
described from the path (which layer, clip, state… and which property)."""
from typing import Any, Dict, Sequence

from app.studio import project as pj
from app.ui import i18n


def _key(text: str) -> str:
    return "undo." + text.strip().lower().replace(" ", "_").replace("-", "_")


def _name_of(doc: Dict[str, Any], kind: str, item_id: Any) -> str:
    if not isinstance(item_id, str):
        return ""
    item = pj.find(doc.get(kind, []), item_id) or {}
    return item.get("name") or item_id


def _prop(prop: Any) -> str:
    if not isinstance(prop, str):
        return ""
    if prop.startswith(pj.SHAPE_PREFIX):
        return i18n.t("undo.shape", name=prop[len(pj.SHAPE_PREFIX):])
    key = f"studio.prop_{prop}"
    text = i18n.t(key)
    return text if text != key else ""


def layer_change(doc: Dict[str, Any], node_id: str, props) -> str:
    """"Avatar · Rotation" — or "Avatar · Position" for x and y together."""
    names = []
    for prop in props:
        prop = {"y": "x", "scale_y": "scale_x"}.get(prop, prop)
        label = {"x": i18n.t("studio.position"), "scale_x": i18n.t("studio.scale")}.get(prop) or _prop(prop)
        if label and label not in names:
            names.append(label)
    name = _name_of(doc, "nodes", node_id)
    return " · ".join(part for part in (name, ", ".join(names[:3])) if part)


def describe(doc: Dict[str, Any], path: Sequence[Any], text: str) -> str:
    known = i18n.t(_key(text)) if text else ""
    if known and known != _key(text) and text not in ("edit", "add", "remove"):
        return known
    path = list(path)
    if not path:
        return i18n.t("undo.edit")
    head = path[0]
    if head == "nodes" and len(path) >= 2:
        name = _name_of(doc, "nodes", path[1])
        prop = _prop(path[2]) if len(path) >= 3 else ""
        if len(path) >= 3 and path[2] == "mesh":
            prop = i18n.t("undo.mesh")
        if text == "add" and len(path) == 1:
            return i18n.t("undo.add_layer")
        return " · ".join(part for part in (name, prop) if part) or i18n.t("undo.layers")
    if head == "nodes":
        return i18n.t("undo.add_layer") if text == "add" else i18n.t("undo.delete_layer") if text == "remove" else i18n.t("undo.layers")
    if head == "clips":
        clip = _name_of(doc, "clips", path[1]) if len(path) >= 2 else ""
        what = i18n.t("undo.keys") if "tracks" in path else i18n.t("undo.markers") if "markers" in path else ""
        if len(path) == 1:
            what = i18n.t("undo.add_clip") if text == "add" else i18n.t("undo.delete_clip") if text == "remove" else ""
        return " · ".join(part for part in (i18n.t("undo.clip", name=clip) if clip else "", what) if part) or i18n.t("undo.clips")
    if head == "machines":
        machine = _name_of(doc, "machines", path[1]) if len(path) >= 2 else ""
        if "transitions" in path:
            what = i18n.t("undo.transition")
        elif "states" in path:
            index = path.index("states")
            state = path[index + 1] if len(path) > index + 1 else None
            states = (pj.find(doc.get("machines", []), path[1]) or {}).get("states", []) if len(path) >= 2 else []
            what = i18n.t("undo.state", name=(pj.find(states, state) or {}).get("name") or state) if isinstance(state, str) else i18n.t("undo.states")
        else:
            what = ""
        return " · ".join(part for part in (machine, what) if part) or i18n.t("undo.logic")
    if head == "params":
        name = _name_of(doc, "params", path[1]) if len(path) >= 2 else ""
        return i18n.t("undo.input", name=name) if name else i18n.t("undo.inputs")
    if head == "sequences":
        name = _name_of(doc, "sequences", path[1]) if len(path) >= 2 else ""
        return i18n.t("undo.sequence", name=name) if name else i18n.t("undo.sequences")
    if head == "modifiers":
        return i18n.t("undo.modifier")
    if head == "assets":
        return i18n.t("undo.images")
    if head == "canvas":
        return i18n.t("undo.canvas_size")
    if head == "name":
        return i18n.t("undo.rename_scene")
    return i18n.t("undo.edit")
