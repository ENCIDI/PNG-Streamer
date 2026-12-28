"""Board data for the event canvas editor: sizes, colors, text helpers and the model."""
import copy
import json
import secrets
from typing import Any, Dict, List, Optional, Tuple
from PySide6.QtCore import QPointF, Qt, QTimer, Signal, QObject
from app.modules import slots, storage_manager as sm
from app.modules.events import canvas, nodes, templates
from app.ui import i18n


NODE_W = 210


PORT_NAMES = {("trigger.raid", "amount"): "port.viewers", ("trigger.cheer", "amount"): "port.bits",
              ("trigger.gift", "amount"): "port.gifts"}


HEAD_H = 26


ROW_H = 20


PORT_R = 5.5


MIME = "application/x-pngstreamer-node"


CATEGORY_COLORS = {"trigger": "#C8F65A", "flow": "#5AC8FA", "data": "#B58CFF", "action": "#FFB547", "missing": "#6B7080"}


TYPE_COLORS = {"exec": "#E8EAF0", "text": "#FF7AC6", "number": "#5AC8FA", "bool": "#FF6B6B", "user": "#FFB547",
               "list": "#B58CFF", "any": "#8A90A0"}


PROBLEM_TEXTS = {"unknown": "unknown", "cycle": "deny_cycle", "function": "deny_function",
                 "duplicate": "deny_duplicate"}


HANDLE_REACH = 7


MIN_FRAME = (120.0, 60.0)


RESIZE_CURSORS = {(1, 0, 0): Qt.SizeHorCursor, (0, 1, 0): Qt.SizeVerCursor, (1, 1, 1): Qt.SizeFDiagCursor,
                  (1, 1, -1): Qt.SizeBDiagCursor}


GROUP_COLORS = ("#5AC8FA", "#C8F65A", "#FF6B6B", "#FFB547", "#B58CFF", "#FF7AC6")


UNDO_LIMIT = 100


def new_id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(3)}"


def node_title(kind: str) -> str:
    """Node names stay English in every language, so guides and screenshots match."""
    return i18n.english(f"node.{kind}") if nodes.TYPES.get(kind) is not None and not nodes.TYPES[kind].title \
        else (nodes.TYPES[kind].title if kind in nodes.TYPES else kind)


def slot_label(slot_id: Any) -> str:
    """"Name · image profile" of an avatar slot, for pickers and node bodies."""
    slot = slots.get(slot_id)
    if slot is None:
        return i18n.t("events.avatar_missing")
    profile = sm.get_profile_by_id(slot["image-profile"]) or {}
    name = slot.get("name") or i18n.t("events.avatar_n", n=slot["id"])
    return f"{name} · {profile['name']}" if profile.get("name") else name


def _profile_name(kind: str, key: Any) -> str:
    profiles = sm.list_sound_profiles() if kind == "sound" else sm.list_profiles()
    found = next((p for p in profiles if str(p.get("id")) == str(key)), None)
    return found["name"] if found else str(key or "") or "?"


def _avatar_summary(node: Dict[str, Any]) -> str:
    props = node["props"]
    if node["type"] == "action.profile":
        sound = props.get("kind") == "sound"
        what = i18n.t("events.set_sound_profile" if sound else "events.set_image_profile")
        return f"{slot_label(props.get('slot') or 1)}\n{what}: {_profile_name(props.get('kind'), props.get('profile'))}"
    mode = props.get("mode") or "fire"
    target = props.get("sequence") if mode == "sequence" else props.get("param")
    line = f"{i18n.t('events.avatar_' + mode)}: {target or '?'}"
    return f"{slot_label(props.get('slot') or 1)}\n{line}"


def _summary(node: Dict[str, Any]) -> str:
    """The one setting worth seeing on the node itself."""
    props = node["props"]
    known = {p["id"] for p in nodes.TYPES[node["type"]].props}
    if node["type"] in ("action.avatar", "action.profile"):
        return _avatar_summary(node)
    if node["type"] == "trigger.key" and props.get("mode") in ("any", "random"):
        return i18n.t(f"choice.{props['mode']}")
    if node["type"] == "data.compare":
        return f"A {i18n.t('choice.' + str(props.get('op') or '='))} {props.get('value', '')}"
    if node["type"] == "data.math":
        op = props.get("op") or "+"
        if op == "random":
            return f"{props.get('a', 0):g} … {props.get('value', 0):g}"
        return f"A {_choice_text(op)} {props.get('value', '')}" if op not in ("abs", "floor", "ceil") else _choice_text(op)
    if node["type"] == "data.logic":
        return _choice_text(str(props.get("op") or "and"))
    if node["type"] == "flow.loop":
        return _choice_text("while") if props.get("mode") == "while" else f"× {props.get('count', 0):g}"
    if node["type"] == "flow.switch":
        return f"{len(nodes._cases(props))}"
    if node["type"] == "flow.counter":
        every = f"{props.get('every', 0):g}"
        return f"{every} / {props['seconds']:g} s" if props.get("seconds") else f"× {every}"
    if node["type"] == "data.variable":
        return f"{props.get('name') or '?'} · {_choice_text(nodes.variable_kind(props))}"
    if node["type"] in ("action.speech", "action.widget"):
        selector = {"action.speech": "do", "action.widget": "do"}[node["type"]]
        return _choice_text(str(props.get(selector) or ""))
    for key in ("command", "reward", "name", "template", "text", "key", "param", "sequence", "seconds", "percent"):
        value = props.get(key)
        if key in known and value not in (None, ""):
            text = " ".join(str(value).split())
            if key == "seconds":
                return f"{float(value):g} s"
            if key == "percent":
                return f"{float(value):g} %"
            return text
    return ""


def _choice_text(choice: str) -> str:
    text = i18n.t(f"choice.{choice}")
    return choice if text == f"choice.{choice}" else text


class BoardModel(QObject):
    """The board being edited, its undo history and saving."""

    changed = Signal()
    selection = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.doc = canvas.load()
        self._undo: List[str] = []
        self._redo: List[str] = []
        self._merge = ""
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(self.save_now)
        self.selected: List[Tuple[str, str]] = []

    def node(self, node_id: str) -> Optional[Dict[str, Any]]:
        return next((n for n in self.doc["nodes"] if n["id"] == node_id), None)

    def item(self, kind: str, item_id: str) -> Optional[Dict[str, Any]]:
        return next((g for g in self.doc[kind] if g["id"] == item_id), None)

    def edit(self, change, merge: str = "") -> None:
        if not merge or merge != self._merge:
            self._undo.append(json.dumps(self.doc))
            del self._undo[:-UNDO_LIMIT]
            self._redo.clear()
        self._merge = merge
        change(self.doc)
        self.doc = canvas.normalize(self.doc)
        self._save_timer.start()
        self.changed.emit()

    def undo(self) -> None:
        self._step(self._undo, self._redo)

    def redo(self) -> None:
        self._step(self._redo, self._undo)

    def _step(self, source: List[str], target: List[str]) -> None:
        if not source:
            return
        target.append(json.dumps(self.doc))
        self.doc = canvas.normalize(json.loads(source.pop()))
        self._merge = ""
        self._save_timer.start()
        self.changed.emit()

    def save_now(self) -> None:
        self._save_timer.stop()
        canvas.save(self.doc)

    def select(self, items: List[Tuple[str, str]]) -> None:
        if items != self.selected:
            self.selected = items
            self.selection.emit()

    def add_node(self, kind: str, pos: QPointF) -> str:
        node_id = new_id("n")
        node_type = nodes.TYPES[kind]
        self.edit(lambda doc: doc["nodes"].append({"id": node_id, "type": kind, "x": round(pos.x()), "y": round(pos.y()),
                                                    "props": node_type.defaults()}))
        return node_id

    def connect_ports(self, out_node: str, out_port: str, in_node: str, in_port: str) -> bool:
        if canvas.connect_error(self.doc, out_node, out_port, in_node, in_port):
            return False
        in_type = next(t for n, t in nodes.ports_for(self.node(in_node))[0] if n == in_port)

        def change(doc):
            if in_type != "exec":
                doc["links"] = [l for l in doc["links"] if l["to"] != [in_node, in_port]]
            if not any(l["from"] == [out_node, out_port] and l["to"] == [in_node, in_port] for l in doc["links"]):
                doc["links"].append({"from": [out_node, out_port], "to": [in_node, in_port]})

        self.edit(change)
        return True

    def delete(self, items: List[Tuple[str, str]]) -> None:
        if not items:
            return

        def change(doc):
            node_ids = {i for k, i in items if k == "node"}
            doc["nodes"] = [n for n in doc["nodes"] if n["id"] not in node_ids]
            doc["links"] = [l for l in doc["links"] if l["from"][0] not in node_ids and l["to"][0] not in node_ids
                            and ("link", _link_key(l)) not in items]
            for kind in ("groups", "notes"):
                ids = {i for k, i in items if k == kind[:-1]}
                doc[kind] = [g for g in doc[kind] if g["id"] not in ids]

        self.edit(change)
        self.select([])

    def copy_text(self, node_ids: List[str]) -> str:
        chosen = [copy.deepcopy(n) for n in self.doc["nodes"] if n["id"] in node_ids]
        ids = {n["id"] for n in chosen}
        links = [copy.deepcopy(l) for l in self.doc["links"] if l["from"][0] in ids and l["to"][0] in ids]
        return json.dumps({"pngstreamer-events": 1, "nodes": chosen, "links": links})

    def export_group(self, group_id: str) -> Optional[str]:
        """A group with everything inside its frame, ready to be saved as a file and brought into any board."""
        group = self.item("groups", group_id)
        if group is None:
            return None
        x, y, w, h = group["rect"]
        inside = [copy.deepcopy(n) for n in self.doc["nodes"] if x <= n["x"] <= x + w and y <= n["y"] <= y + h]
        ids = {n["id"] for n in inside}
        links = [copy.deepcopy(l) for l in self.doc["links"] if l["from"][0] in ids and l["to"][0] in ids]
        for node in inside:
            node["x"], node["y"] = node["x"] - x, node["y"] - y
        frame = {k: group[k] for k in ("title", "color", "fill", "border", "radius")}
        return json.dumps({templates.KEY: 1, "group": {**frame, "size": [w, h]}, "nodes": inside, "links": links,
                           "widgets": templates.widgets_payload(templates.widget_ids(inside))},
                          ensure_ascii=False, indent=1)

    def save_template(self, group_id: str, title: str) -> Optional[str]:
        text = self.export_group(group_id)
        return templates.add(text, title) if text is not None else None

    def import_group(self, text: str, offset: QPointF) -> Optional[str]:
        """Brings a saved group in: new ids for everything, wires kept when they are still allowed."""
        data = templates.parse(text)
        if data is None:
            return None
        frame, raw_nodes = data["group"], data["nodes"]
        width, height = (float(v) for v in frame["size"])
        templates.install_widgets(data["widgets"])
        mapping = {n["id"]: new_id("n") for n in raw_nodes}
        group_id = new_id("g")

        def change(doc):
            for raw in raw_nodes:
                doc["nodes"].append({**raw, "id": mapping[raw["id"]], "x": round(raw.get("x", 0) + offset.x()),
                                     "y": round(raw.get("y", 0) + offset.y())})
            doc["groups"].append({"id": group_id, "rect": [offset.x(), offset.y(), max(120.0, width), max(60.0, height)],
                                  "title": str(frame.get("title") or ""), "color": str(frame.get("color") or "#5AC8FA"),
                                  "enabled": True, "fill": int(frame.get("fill", 8)), "border": int(frame.get("border", 1)),
                                  "radius": int(frame.get("radius", 12))})
            for raw in data.get("links") or []:
                try:
                    link = {"from": [mapping[raw["from"][0]], raw["from"][1]], "to": [mapping[raw["to"][0]], raw["to"][1]]}
                except (KeyError, TypeError, IndexError):
                    continue
                rest = {"links": doc["links"], "nodes": doc["nodes"]}
                if not canvas.connect_error(rest, *link["from"], *link["to"]):
                    doc["links"].append(link)

        self.edit(change)
        return group_id

    def paste_text(self, text: str, offset: QPointF) -> List[str]:
        try:
            data = json.loads(text)
        except ValueError:
            return []
        if not isinstance(data, dict) or "pngstreamer-events" not in data:
            return []
        mapping = {n["id"]: new_id("n") for n in data.get("nodes") or [] if isinstance(n, dict) and n.get("id")}
        if not mapping:
            return []
        xs = [n.get("x", 0) for n in data["nodes"]]
        ys = [n.get("y", 0) for n in data["nodes"]]

        def change(doc):
            for raw in data["nodes"]:
                if raw.get("id") in mapping:
                    doc["nodes"].append({**raw, "id": mapping[raw["id"]], "x": raw.get("x", 0) - min(xs) + offset.x(),
                                         "y": raw.get("y", 0) - min(ys) + offset.y()})
            for raw in data.get("links") or []:
                try:
                    if raw["from"][0] in mapping and raw["to"][0] in mapping:
                        doc["links"].append({"from": [mapping[raw["from"][0]], raw["from"][1]],
                                             "to": [mapping[raw["to"][0]], raw["to"][1]]})
                except (KeyError, TypeError, IndexError):
                    continue
            fresh = set(mapping.values())
            for link in [l for l in doc["links"] if l["from"][0] in fresh and l["to"][0] in fresh]:
                rest = {"links": [m for m in doc["links"] if m is not link], "nodes": doc["nodes"]}
                if canvas.connect_error(rest, *link["from"], *link["to"]):
                    doc["links"].remove(link)

        self.edit(change)
        return list(mapping.values())


def _link_key(link: Dict[str, Any]) -> str:
    return "|".join(link["from"] + link["to"])
