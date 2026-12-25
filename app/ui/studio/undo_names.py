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


def _join(*parts: str) -> str:
    return " · ".join(part for part in parts if part)


def _by_text(text: str, add: str, remove: str, other: str) -> str:
    return i18n.t(add) if text == "add" else i18n.t(remove) if text == "remove" else other


def _describe_nodes(doc, path, text) -> str:
    if len(path) < 2:
        return _by_text(text, "undo.add_layer", "undo.delete_layer", i18n.t("undo.layers"))
    prop = _prop(path[2]) if len(path) >= 3 else ""
    if len(path) >= 3 and path[2] == "mesh":
        prop = i18n.t("undo.mesh")
    return _join(_name_of(doc, "nodes", path[1]), prop) or i18n.t("undo.layers")


def _describe_clips(doc, path, text) -> str:
    clip = _name_of(doc, "clips", path[1]) if len(path) >= 2 else ""
    what = i18n.t("undo.keys") if "tracks" in path else i18n.t("undo.markers") if "markers" in path else ""
    if len(path) == 1:
        what = _by_text(text, "undo.add_clip", "undo.delete_clip", "")
    return _join(i18n.t("undo.clip", name=clip) if clip else "", what) or i18n.t("undo.clips")


def _state_label(doc, path) -> str:
    index = path.index("states")
    state = path[index + 1] if len(path) > index + 1 else None
    if not isinstance(state, str):
        return i18n.t("undo.states")
    states = (pj.find(doc.get("machines", []), path[1]) or {}).get("states", []) if len(path) >= 2 else []
    return i18n.t("undo.state", name=(pj.find(states, state) or {}).get("name") or state)


def _describe_machines(doc, path, text) -> str:
    machine = _name_of(doc, "machines", path[1]) if len(path) >= 2 else ""
    if "transitions" in path:
        what = i18n.t("undo.transition")
    elif "states" in path:
        what = _state_label(doc, path)
    else:
        what = ""
    return _join(machine, what) or i18n.t("undo.logic")


def _named(kind: str, one: str, many: str):
    def describe_item(doc, path, text) -> str:
        name = _name_of(doc, kind, path[1]) if len(path) >= 2 else ""
        return i18n.t(one, name=name) if name else i18n.t(many)

    return describe_item


def _fixed(key: str):
    return lambda doc, path, text: i18n.t(key)


_DESCRIBERS = {
    "nodes": _describe_nodes,
    "clips": _describe_clips,
    "machines": _describe_machines,
    "params": _named("params", "undo.input", "undo.inputs"),
    "sequences": _named("sequences", "undo.sequence", "undo.sequences"),
    "modifiers": _fixed("undo.modifier"),
    "assets": _fixed("undo.images"),
    "canvas": _fixed("undo.canvas_size"),
    "name": _fixed("undo.rename_scene"),
}


def describe(doc: Dict[str, Any], path: Sequence[Any], text: str) -> str:
    known = i18n.t(_key(text)) if text else ""
    if known and known != _key(text) and text not in ("edit", "add", "remove"):
        return known
    path = list(path)
    if not path:
        return i18n.t("undo.edit")
    describer = _DESCRIBERS.get(path[0]) if isinstance(path[0], str) else None
    return describer(doc, path, text) if describer else i18n.t("undo.edit")
