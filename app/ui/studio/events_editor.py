"""The event canvas editor: one board for the whole app, like a whiteboard.

Nodes come from the list on the left (drag, double click, or Tab on the board);
wires go from an output socket to an input socket; frames group nodes and switch
them on and off together; notes are plain text on the board. Every change is saved
at once and the running board picks it up."""
import copy
import json
import secrets
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt, QTimer, Signal, QObject
from PySide6.QtGui import QAction, QBrush, QColor, QCursor, QDrag, QFont, QFontMetricsF, QKeySequence, QPainter, QPainterPath, \
    QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGraphicsItem, QGraphicsObject,
    QGraphicsPathItem, QGraphicsScene, QGraphicsView, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QToolTip, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from app.modules import logic_manager as lm, slots, storage_manager as sm
from app.modules.events import canvas, examples, keys, nodes, templates
from app.modules.widgets import examples as widget_examples
from app.modules.plugins.host import localized, plugins
from app.modules.twitch.account import account
from app.ui import i18n, icons, theme
from app.ui.widgets import dialogs
from app.ui.widgets.key_capture import KeyCapture, KeyList
from app.ui.widgets.common import Combo, ColorButton, muted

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


class NodeItem(QGraphicsObject):
    def __init__(self, board: "BoardView", node: Dict[str, Any]) -> None:
        super().__init__()
        self.board = board
        self.node = node
        self.node_type = nodes.TYPES.get(node["type"])
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(3)
        self.setPos(node["x"], node["y"])
        self.flash = 0.0
        inputs, outputs = nodes.ports_for(node)
        self.inputs, self.outputs = inputs, outputs
        self.summary = _summary(node) if self.node_type else i18n.t("events.unknown")
        rows = max(len(inputs), len(outputs))
        self.height = HEAD_H + rows * ROW_H + (6 + 14 * (self.summary.count("\n") + 1) if self.summary else 6)
        self.problem = board.problems.get(node["id"])
        if self.problem:
            self.setToolTip(i18n.t(next((f"events.{PROBLEM_TEXTS[p]}" for p in self.problem if p in PROBLEM_TEXTS),
                                       "events.bad_wire")))

    def boundingRect(self) -> QRectF:
        return QRectF(-PORT_R - 2, -2, NODE_W + 2 * PORT_R + 4, self.height + 4)

    def port_pos(self, side: str, name: str) -> Optional[QPointF]:
        ports = self.inputs if side == "in" else self.outputs
        for index, (port, _) in enumerate(ports):
            if port == name:
                return QPointF(0 if side == "in" else NODE_W, HEAD_H + index * ROW_H + ROW_H / 2)
        return None

    def port_at(self, point: QPointF) -> Optional[Tuple[str, str, str]]:
        for side, ports in (("in", self.inputs), ("out", self.outputs)):
            for name, kind in ports:
                pos = self.port_pos(side, name)
                if pos is not None and (pos - point).manhattanLength() <= PORT_R * 2.2:
                    return side, name, kind
        return None

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        disabled = not canvas.active(self.board.model.doc, self.node)
        p.setOpacity(0.4 if disabled else 1.0)
        category = self.node_type.category if self.node_type else "missing"
        color = theme.color(CATEGORY_COLORS[category])
        rect = QRectF(0, 0, NODE_W, self.height)
        border = theme.ACCENT if self.isSelected() else (theme.DANGER if self.problem else theme.BORDER_STRONG)
        if self.flash > time.monotonic():
            border = CATEGORY_COLORS[category]
        p.setPen(QPen(theme.color(border), 2 if self.isSelected() or self.flash > time.monotonic() else 1))
        p.setBrush(theme.color(theme.SURFACE))
        p.drawRoundedRect(rect, 8, 8)
        head = QPainterPath()
        head.addRoundedRect(QRectF(1, 1, NODE_W - 2, HEAD_H), 7, 7)
        head.addRect(QRectF(1, HEAD_H - 8, NODE_W - 2, 8))
        tint = QColor(color)
        tint.setAlpha(46)
        p.fillPath(head.simplified(), tint)
        p.setPen(color)
        p.setFont(theme.font(8.5, QFont.DemiBold))
        title = node_title(self.node["type"])
        metrics = QFontMetricsF(p.font())
        p.drawText(QRectF(10, 0, NODE_W - 20, HEAD_H), Qt.AlignVCenter | Qt.AlignLeft,
                   metrics.elidedText(title, Qt.ElideRight, NODE_W - 20))
        p.setFont(theme.font(7.5))
        small = QFontMetricsF(p.font())
        for side, ports in (("in", self.inputs), ("out", self.outputs)):
            for name, kind in ports:
                pos = self.port_pos(side, name)
                self._paint_port(p, pos, kind, name, side)
                label = nodes.port_label(self.node, name) or i18n.t(PORT_NAMES.get((self.node["type"], name), f"port.{name}"))
                if name == "exec" and side == "in":
                    continue
                p.setPen(theme.color(theme.MUTED))
                box = QRectF(10, pos.y() - ROW_H / 2, NODE_W / 2 - 12, ROW_H) if side == "in" else \
                    QRectF(NODE_W / 2, pos.y() - ROW_H / 2, NODE_W / 2 - 10, ROW_H)
                p.drawText(box, Qt.AlignVCenter | (Qt.AlignLeft if side == "in" else Qt.AlignRight),
                           small.elidedText(label, Qt.ElideRight, box.width()))
        if self.summary:
            p.setPen(theme.color(theme.TEXT))
            p.setFont(theme.font(8))
            lines = self.summary.split("\n")
            for index, line in enumerate(lines):
                text_box = QRectF(10, self.height - 4 - 14 * (len(lines) - index), NODE_W - 20, 14)
                p.setPen(theme.color(theme.MUTED if index == 0 and len(lines) > 1 else theme.TEXT))
                p.drawText(text_box, Qt.AlignVCenter | Qt.AlignLeft,
                           QFontMetricsF(p.font()).elidedText(line, Qt.ElideRight, text_box.width()))

    def _paint_port(self, p: QPainter, pos: QPointF, kind: str, name: str = "", side: str = "") -> None:
        color = theme.color(TYPE_COLORS.get(kind, theme.MUTED))
        if name and self.board.wire_reason(self, side, name):
            color.setAlphaF(0.22)
        p.setPen(QPen(color, 1.4))
        p.setBrush(theme.color(theme.SURFACE))
        if kind == "exec":
            p.drawPolygon(QPolygonF([pos + QPointF(-4, -5), pos + QPointF(5, 0), pos + QPointF(-4, 5)]))
        else:
            p.drawEllipse(pos, PORT_R - 1, PORT_R - 1)

    def mousePressEvent(self, event) -> None:
        hit = self.port_at(event.pos())
        if hit is not None and event.button() == Qt.LeftButton:
            self.board.start_wire(self, hit)
            event.accept()
            return
        super().mousePressEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.board.node_moved(self)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        self.board.commit_moves()

class WireItem(QGraphicsPathItem):
    def __init__(self, link: Dict[str, Any], kind: str) -> None:
        super().__init__()
        self.link = link
        self.kind = kind
        self.value: Optional[str] = None
        self.setFlags(QGraphicsItem.ItemIsSelectable)
        self.setZValue(1)
        self._pen()

    def _pen(self) -> None:
        color = theme.color(theme.ACCENT if self.isSelected() else TYPE_COLORS.get(self.kind, theme.MUTED))
        if not self.isSelected():
            color.setAlpha(170)
        self.setPen(QPen(color, 2.4 if self.isSelected() else 1.6))

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedHasChanged:
            self._pen()
        return super().itemChange(change, value)

    def shape(self) -> QPainterPath:
        from PySide6.QtGui import QPainterPathStroker

        stroker = QPainterPathStroker()
        stroker.setWidth(10)
        return stroker.createStroke(self.path())

    def set_ends(self, a: QPointF, b: QPointF) -> None:
        self.setPath(bezier(a, b))

    def boundingRect(self) -> QRectF:
        rect = super().boundingRect()
        return rect.adjusted(-90, -16, 90, 16) if self.value is not None else rect

    def paint(self, p: QPainter, option, widget=None) -> None:
        super().paint(p, option, widget)
        if self.value is None:
            return
        middle = self.path().pointAtPercent(0.5)
        p.setFont(theme.font(8))
        shown = QFontMetricsF(p.font()).elidedText(self.value if self.value != "" else "∅", Qt.ElideRight, 160)
        box = QRectF(0, 0, QFontMetricsF(p.font()).horizontalAdvance(shown) + 12, 16)
        box.moveCenter(middle)
        p.setPen(QPen(theme.color(TYPE_COLORS.get(self.kind, theme.MUTED)), 1))
        p.setBrush(theme.color(theme.SURFACE))
        p.drawRoundedRect(box, 8, 8)
        p.setPen(theme.color(theme.TEXT))
        p.drawText(box, Qt.AlignCenter, shown)


def bezier(a: QPointF, b: QPointF) -> QPainterPath:
    path = QPainterPath(a)
    bend = max(40.0, abs(b.x() - a.x()) * 0.5)
    path.cubicTo(a + QPointF(bend, 0), b - QPointF(bend, 0), b)
    return path


class FrameItem(QGraphicsObject):
    """A group frame or a note. Groups carry the nodes inside when dragged."""

    def __init__(self, board: "BoardView", data: Dict[str, Any], kind: str) -> None:
        super().__init__()
        self.board = board
        self.data = data
        self.kind = kind
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(0 if kind == "group" else 2)
        self._edges: Optional[Tuple[int, int]] = None
        self._origin: Optional[Tuple[QPointF, QPointF, Tuple[float, float]]] = None
        self._carried: List[NodeItem] = []
        x, y, w, h = data["rect"]
        self.size = (w, h)
        self.setPos(x, y)

    def boundingRect(self) -> QRectF:
        return QRectF(-HANDLE_REACH, -HANDLE_REACH, self.size[0] + 2 * HANDLE_REACH, self.size[1] + 2 * HANDLE_REACH)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        reach = HANDLE_REACH if self.isSelected() else 1
        path.addRect(QRectF(-reach, -reach, self.size[0] + 2 * reach, self.size[1] + 2 * reach))
        return path

    def _edges_at(self, pos: QPointF) -> Optional[Tuple[int, int]]:
        """Which sides a point grabs: -1 left or top, 1 right or bottom, 0 neither; None when it grabs nothing."""
        w, h = self.size
        if not self.isSelected():
            return (1, 1) if pos.x() > w - 16 and pos.y() > h - 16 else None
        if not (-HANDLE_REACH <= pos.x() <= w + HANDLE_REACH and -HANDLE_REACH <= pos.y() <= h + HANDLE_REACH):
            return None
        across = -1 if abs(pos.x()) <= HANDLE_REACH else 1 if abs(pos.x() - w) <= HANDLE_REACH else 0
        down = -1 if abs(pos.y()) <= HANDLE_REACH else 1 if abs(pos.y() - h) <= HANDLE_REACH else 0
        return (across, down) if across or down else None

    def hoverMoveEvent(self, event) -> None:
        edges = self._edges_at(event.pos())
        if edges is None or self._toggle_hit(event.pos()):
            self.unsetCursor()
        else:
            self.setCursor(RESIZE_CURSORS[(abs(edges[0]), abs(edges[1]), edges[0] * edges[1])])
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event) -> None:
        self.unsetCursor()
        super().hoverLeaveEvent(event)

    def _toggle_hit(self, pos: QPointF) -> bool:
        return self.kind == "group" and self._toggle_rect().contains(pos)

    def _toggle_rect(self) -> QRectF:
        metrics = QFontMetricsF(theme.font(7.5, QFont.DemiBold))
        width = max(metrics.horizontalAdvance(i18n.t("events.group_on")),
                    metrics.horizontalAdvance(i18n.t("events.group_off"))) + 18
        return QRectF(self.size[0] - width - 6, 5, width, 18)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.size
        if self.kind == "group":
            color = theme.color(self.data["color"])
            fill = QColor(color)
            alpha = round(255 * self.data.get("fill", 8) / 100)
            fill.setAlpha(alpha if self.data["enabled"] else round(alpha * 0.4))
            line = self.data.get("border", 1)
            if self.isSelected():
                p.setPen(QPen(theme.color(theme.ACCENT), max(1.6, line)))
            elif line:
                p.setPen(QPen(color, line, Qt.SolidLine if self.data["enabled"] else Qt.DashLine))
            else:
                p.setPen(Qt.NoPen)
            p.setBrush(fill)
            radius = self.data.get("radius", 12)
            p.drawRoundedRect(QRectF(0, 0, w, h), radius, radius)
            p.setPen(color)
            p.setFont(theme.font(9, QFont.DemiBold))
            p.drawText(QRectF(12, 4, max(10.0, self._toggle_rect().left() - 18), 20), Qt.AlignVCenter | Qt.AlignLeft,
                       self.data["title"] or i18n.t("events.group_title"))
            pill = self._toggle_rect()
            on = self.data["enabled"]
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(theme.ACCENT if on else theme.BORDER_STRONG))
            p.drawRoundedRect(pill, 9, 9)
            p.setPen(theme.color(theme.ACCENT_INK if on else theme.MUTED))
            p.setFont(theme.font(7.5, QFont.DemiBold))
            p.drawText(pill, Qt.AlignCenter, i18n.t("events.group_on" if on else "events.group_off"))
        else:
            p.setPen(QPen(theme.color(theme.ACCENT if self.isSelected() else "#5A5236"), 1))
            p.setBrush(theme.color("#2A2618"))
            p.drawRoundedRect(QRectF(0, 0, w, h), 8, 8)
            p.setPen(theme.color("#F5D547"))
            p.setFont(theme.font(9))
            p.drawText(QRectF(10, 8, w - 20, h - 16), Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop,
                       self.data["text"] or i18n.t("events.note_text"))
        if self.isSelected():
            p.setPen(QPen(theme.color(theme.ACCENT), 1.4))
            p.setBrush(theme.color(theme.BG))
            for x in (0, w / 2, w):
                for y in (0, h / 2, h):
                    if (x, y) != (w / 2, h / 2):
                        p.drawRect(QRectF(x - 3.5, y - 3.5, 7, 7))
        else:
            p.setPen(QPen(theme.color(theme.FAINT), 1))
            p.drawLine(QPointF(w - 4, h - 12), QPointF(w - 12, h - 4))
            p.drawLine(QPointF(w - 4, h - 7), QPointF(w - 7, h - 4))

    def mousePressEvent(self, event) -> None:
        w, h = self.size
        if self.kind == "group" and self._toggle_rect().contains(event.pos()):
            self.board.model.edit(lambda doc: self.board.model.item("groups", self.data["id"]).update(
                enabled=not self.data["enabled"]))
            event.accept()
            return
        edges = self._edges_at(event.pos())
        if edges is not None and event.button() == Qt.LeftButton:
            self._edges = edges
            self._origin = (event.scenePos(), self.pos(), self.size)
            self.setSelected(True)
            event.accept()
            return
        if self.kind == "group":
            if event.pos().y() > 28 and not (event.modifiers() & Qt.AltModifier):
                event.ignore()
                return
            rect = QRectF(self.pos(), QRectF(0, 0, w, h).size())
            self._carried = [i for i in self.board.node_items.values() if rect.contains(i.pos())]
            self._last = self.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._edges is not None and self._origin is not None:
            start, origin, (w0, h0) = self._origin
            delta = event.scenePos() - start
            x, y, w, h = origin.x(), origin.y(), w0, h0
            if self._edges[0]:
                w = max(MIN_FRAME[0], w0 + self._edges[0] * delta.x())
                x = origin.x() + (w0 - w if self._edges[0] < 0 else 0)
            if self._edges[1]:
                h = max(MIN_FRAME[1], h0 + self._edges[1] * delta.y())
                y = origin.y() + (h0 - h if self._edges[1] < 0 else 0)
            self.prepareGeometryChange()
            self.size = (w, h)
            self.setPos(x, y)
            self.update()
            return
        super().mouseMoveEvent(event)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged and self._carried:
            delta = self.pos() - self._last
            self._last = self.pos()
            for item in self._carried:
                if not item.isSelected():
                    item.setPos(item.pos() + delta)
        return super().itemChange(change, value)

    def mouseReleaseEvent(self, event) -> None:
        self._edges = None
        self._origin = None
        super().mouseReleaseEvent(event)
        self._carried = []
        self.board.commit_moves()

    def mouseDoubleClickEvent(self, event) -> None:
        if self.kind == "group":
            text = dialogs.prompt_text(self.board.window(), i18n.t("events.rename"), self.data["title"])
            if text is not None:
                self.board.model.edit(lambda doc: self.board.model.item("groups", self.data["id"]).update(title=text))
        else:
            self.board.edit_note(self.data["id"])


class BoardView(QGraphicsView):
    """The board: pan with the middle button or Space, zoom with the wheel."""

    def __init__(self, model: BoardModel) -> None:
        super().__init__()
        self.model = model
        self.scene_ = QGraphicsScene(self)
        self.scene_.setSceneRect(-20000, -20000, 40000, 40000)
        self.setScene(self.scene_)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.node_items: Dict[str, NodeItem] = {}
        self.frames: Dict[str, FrameItem] = {}
        self.wires: List[WireItem] = []
        self.problems: Dict[str, List[str]] = {}
        self._wire: Optional[Tuple[NodeItem, Tuple[str, str, str], QGraphicsPathItem]] = None
        self._reasons: Dict[Tuple[str, str, str], Optional[str]] = {}
        self._pan: Optional[QPointF] = None
        self._space = False
        self._moved = False
        self._rebuilding = False
        self.scene_.selectionChanged.connect(self._selection_changed)
        model.changed.connect(self.rebuild)
        self.rebuild()
        view = model.doc["view"]
        self.scale(view["zoom"], view["zoom"])
        self.centerOn(view["x"], view["y"])
        self._fit_on_show = bool(model.doc["nodes"]) and (view["x"], view["y"], view["zoom"]) == (0, 0, 1.0)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._fit_on_show:
            self._fit_on_show = False
            QTimer.singleShot(0, self.fit)

    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        p.fillRect(rect, theme.color("#0F1115"))
        step = 24
        p.setPen(QPen(theme.color("#1A1D24"), 1))
        left = int(rect.left()) - int(rect.left()) % step
        top = int(rect.top()) - int(rect.top()) % step
        for x in range(left, int(rect.right()), step):
            for y in range(top, int(rect.bottom()), step):
                p.drawPoint(x, y)

    def rebuild(self) -> None:
        self._rebuilding = True
        selected = list(self.model.selected)
        self.scene_.clear()
        self.node_items, self.frames, self.wires = {}, {}, []
        self.problems = canvas.problems(self.model.doc)
        for kind in ("groups", "notes"):
            for data in self.model.doc[kind]:
                item = FrameItem(self, data, kind[:-1])
                self.scene_.addItem(item)
                self.frames[data["id"]] = item
        for node in self.model.doc["nodes"]:
            item = NodeItem(self, node)
            self.scene_.addItem(item)
            self.node_items[node["id"]] = item
        for link in self.model.doc["links"]:
            a, b = self.node_items.get(link["from"][0]), self.node_items.get(link["to"][0])
            if a is None or b is None:
                continue
            kind = a.node_type.port_type("out", link["from"][1]) if a.node_type else "any"
            wire = WireItem(link, kind or "any")
            start, end = a.port_pos("out", link["from"][1]), b.port_pos("in", link["to"][1])
            if start is None or end is None:
                continue
            wire.set_ends(a.mapToScene(start), b.mapToScene(end))
            self.scene_.addItem(wire)
            self.wires.append(wire)
        for kind, item_id in selected:
            item = self.node_items.get(item_id) if kind == "node" else self.frames.get(item_id)
            if item is not None:
                item.setSelected(True)
        self._rebuilding = False
        self.viewport().update()

    def _selection_changed(self) -> None:
        if self._rebuilding:
            return
        chosen: List[Tuple[str, str]] = []
        for item in self.scene_.selectedItems():
            if isinstance(item, NodeItem):
                chosen.append(("node", item.node["id"]))
            elif isinstance(item, FrameItem):
                chosen.append((item.kind, item.data["id"]))
            elif isinstance(item, WireItem):
                chosen.append(("link", _link_key(item.link)))
        self.model.select(chosen)

    def node_moved(self, item: NodeItem) -> None:
        if self._rebuilding:
            return
        self._moved = True
        for wire in self.wires:
            a, b = self.node_items.get(wire.link["from"][0]), self.node_items.get(wire.link["to"][0])
            if item in (a, b) and a is not None and b is not None:
                wire.set_ends(a.mapToScene(a.port_pos("out", wire.link["from"][1])),
                              b.mapToScene(b.port_pos("in", wire.link["to"][1])))

    def commit_moves(self) -> None:
        positions = {i: (round(item.pos().x()), round(item.pos().y())) for i, item in self.node_items.items()}
        frames = {i: [round(f.pos().x()), round(f.pos().y()), round(f.size[0]), round(f.size[1])]
                  for i, f in self.frames.items()}
        changed = any((n["x"], n["y"]) != positions.get(n["id"], (n["x"], n["y"])) for n in self.model.doc["nodes"]) or \
            any(g["rect"] != frames.get(g["id"], g["rect"]) for k in ("groups", "notes") for g in self.model.doc[k])
        if not changed:
            return

        def change(doc):
            for node in doc["nodes"]:
                if node["id"] in positions:
                    node["x"], node["y"] = positions[node["id"]]
            for kind in ("groups", "notes"):
                for item in doc[kind]:
                    if item["id"] in frames:
                        item["rect"] = frames[item["id"]]

        self.model.edit(change)

    def start_wire(self, item: NodeItem, hit: Tuple[str, str, str]) -> None:
        path = QGraphicsPathItem()
        path.setPen(QPen(theme.color(TYPE_COLORS.get(hit[2], theme.MUTED)), 1.8, Qt.DashLine))
        path.setZValue(10)
        self.scene_.addItem(path)
        self._wire = (item, hit, path)
        self._reasons = {}
        self.scene_.update()

    def wire_reason(self, item: "NodeItem", side: str, name: str) -> Optional[str]:
        """While a wire is dragged: why this port cannot take it (None when it can or nothing is dragged)."""
        if self._wire is None:
            return None
        start, hit, _ = self._wire
        if side == hit[0]:
            return "side"
        key = (item.node["id"], side, name)
        if key not in self._reasons:
            if hit[0] == "out":
                reason = canvas.connect_error(self.model.doc, start.node["id"], hit[1], item.node["id"], name)
            else:
                reason = canvas.connect_error(self.model.doc, item.node["id"], name, start.node["id"], hit[1])
            self._reasons[key] = reason
        return self._reasons[key]

    def mousePressEvent(self, event) -> None:
        if event.button() in (Qt.BackButton, Qt.ForwardButton):
            event.accept()
            return
        if event.button() == Qt.MiddleButton or (event.button() == Qt.LeftButton and self._space):
            self._pan = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._pan is not None:
            delta = event.position() - self._pan
            self._pan = event.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(delta.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(delta.y()))
            return
        if self._wire is not None:
            item, hit, path = self._wire
            start = item.mapToScene(item.port_pos(hit[0], hit[1]))
            end = self.mapToScene(event.position().toPoint())
            path.setPath(bezier(start, end) if hit[0] == "out" else bezier(end, start))
            self._explain(end, hit)
            return
        super().mouseMoveEvent(event)

    def _explain(self, point: QPointF, hit: Tuple[str, str, str]) -> None:
        for other in self.node_items.values():
            target = other.port_at(other.mapFromScene(point))
            if target is None or target[0] == hit[0]:
                continue
            reason = self.wire_reason(other, target[0], target[1])
            if reason:
                QToolTip.showText(QCursor.pos(), i18n.t(f"events.deny_{reason}"), self)
                self.setCursor(Qt.ForbiddenCursor)
                return
        QToolTip.hideText()
        self.setCursor(Qt.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() in (Qt.BackButton, Qt.ForwardButton):
            event.accept()
            return
        if self._pan is not None:
            self._pan = None
            self.setCursor(Qt.ArrowCursor)
            return
        if self._wire is not None:
            item, hit, path = self._wire
            self._wire = None
            self._reasons = {}
            QToolTip.hideText()
            self.setCursor(Qt.ArrowCursor)
            self.scene_.update()
            self.scene_.removeItem(path)
            point = self.mapToScene(event.position().toPoint())
            for other in self.node_items.values():
                target = other.port_at(other.mapFromScene(point))
                if target is None or target[0] == hit[0]:
                    continue
                if hit[0] == "out":
                    self.model.connect_ports(item.node["id"], hit[1], other.node["id"], target[1])
                else:
                    self.model.connect_ports(other.node["id"], target[1], item.node["id"], hit[1])
                return
            if hit[0] == "in":
                self.model.edit(lambda doc: doc.__setitem__("links", [
                    l for l in doc["links"] if l["to"] != [item.node["id"], hit[1]]]))
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        if event.angleDelta().y() == 0:
            event.accept()
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        zoom = self.transform().m11() * factor
        if 0.2 <= zoom <= 3.0:
            self.scale(factor, factor)
            self._remember_view()

    def _remember_view(self) -> None:
        centre = self.mapToScene(self.viewport().rect().center())
        self.model.doc["view"] = {"x": centre.x(), "y": centre.y(), "zoom": self.transform().m11()}

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space = True
            return
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.model.delete(list(self.model.selected))
            return
        if event.key() == Qt.Key_Tab:
            self.quick_add(self.mapToScene(self.mapFromGlobal(self.cursor().pos())))
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space = False
            return
        super().keyReleaseEvent(event)

    def focusNextPrevChild(self, forward: bool) -> bool:
        return False

    def mouseDoubleClickEvent(self, event) -> None:
        if self.itemAt(event.position().toPoint()) is None:
            self.quick_add(self.mapToScene(event.position().toPoint()))
            return
        super().mouseDoubleClickEvent(event)

    def quick_add(self, point: QPointF) -> None:
        menu = QMenu(self)
        for category in nodes.CATEGORIES:
            sub = menu.addMenu(i18n.t(f"events.category_{category}"))
            for kind in sorted((k for k, t in list(nodes.TYPES.items()) if t.category == category), key=node_title):
                sub.addAction(node_title(kind), lambda k=kind: self._add_at(k, point))
        menu.exec(self.mapToGlobal(self.mapFromScene(point)))

    def _add_at(self, kind: str, point: QPointF) -> None:
        node_id = self.model.add_node(kind, point)
        self.model.select([("node", node_id)])
        self.rebuild()

    def contextMenuEvent(self, event) -> None:
        item = self.itemAt(event.pos())
        point = self.mapToScene(event.pos())
        menu = QMenu(self)
        if isinstance(item, NodeItem):
            node_id = item.node["id"]
            disabled = item.node.get("disabled")
            menu.addAction(i18n.t("events.enable_node" if disabled else "events.disable_node"),
                           lambda: self.model.edit(lambda doc: self.model.node(node_id).update(disabled=not disabled)))
            menu.addAction(i18n.t("events.duplicate"), lambda: self.duplicate([node_id]))
            menu.addSeparator()
            menu.addAction(i18n.t("events.delete"), lambda: self.model.delete([("node", node_id)]))
        elif isinstance(item, (FrameItem, WireItem)):
            kind = item.kind if isinstance(item, FrameItem) else "link"
            key = item.data["id"] if isinstance(item, FrameItem) else _link_key(item.link)
            menu.addAction(i18n.t("events.delete"), lambda: self.model.delete([(kind, key)]))
        else:
            menu.addAction(i18n.t("events.add_note"), lambda: self.add_note(point))
            for category in nodes.CATEGORIES:
                sub = menu.addMenu(i18n.t(f"events.category_{category}"))
                for kind in sorted((k for k, t in list(nodes.TYPES.items()) if t.category == category), key=node_title):
                    sub.addAction(node_title(kind), lambda k=kind: self._add_at(k, point))
        menu.exec(event.globalPos())

    def duplicate(self, node_ids: List[str]) -> None:
        added = self.model.paste_text(self.model.copy_text(node_ids), self._offset(node_ids))
        self.model.select([("node", i) for i in added])
        self.rebuild()

    def _offset(self, node_ids: List[str]) -> QPointF:
        chosen = [self.model.node(i) for i in node_ids if self.model.node(i)]
        if not chosen:
            return self.mapToScene(self.viewport().rect().center())
        return QPointF(min(n["x"] for n in chosen) + 40, min(n["y"] for n in chosen) + 40)

    def add_note(self, point: QPointF) -> None:
        note_id = new_id("t")
        self.model.edit(lambda doc: doc["notes"].append({"id": note_id, "rect": [point.x(), point.y(), 220, 90],
                                                         "text": ""}))
        self.edit_note(note_id)

    def edit_note(self, note_id: str) -> None:
        note = self.model.item("notes", note_id)
        if note is None:
            return
        text = dialogs.prompt_text(self.window(), i18n.t("events.note_text"), note["text"])
        if text is not None:
            self.model.edit(lambda doc: self.model.item("notes", note_id).update(text=text))

    def group_selection(self) -> None:
        chosen = [self.node_items[i] for k, i in self.model.selected if k == "node" and i in self.node_items]
        if not chosen:
            return
        rect = QRectF()
        for item in chosen:
            rect = rect.united(item.sceneBoundingRect())
        rect = rect.adjusted(-24, -40, 24, 24)
        group_id = new_id("g")
        color = GROUP_COLORS[len(self.model.doc["groups"]) % len(GROUP_COLORS)]
        self.model.edit(lambda doc: doc["groups"].append({"id": group_id, "title": i18n.t("events.group_title"),
                                                          "color": color, "enabled": True,
                                                          "rect": [rect.x(), rect.y(), rect.width(), rect.height()]}))

    def fit(self) -> None:
        items = self.scene_.itemsBoundingRect()
        if items.isEmpty():
            self.centerOn(0, 0)
            return
        self.fitInView(items.adjusted(-60, -60, 60, 60), Qt.KeepAspectRatio)
        if self.transform().m11() > 1.2:
            self.resetTransform()
            self.centerOn(items.center())
        self._remember_view()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        kind = bytes(event.mimeData().data(MIME)).decode("utf-8")
        point = self.mapToScene(event.position().toPoint())
        if kind.startswith("template:"):
            self.insert_template(kind.split(":", 1)[1], point)
        elif kind.startswith("usertemplate:"):
            self.insert_user_template(kind.split(":", 1)[1], point)
        elif kind in nodes.TYPES:
            self._add_at(kind, point)
        event.acceptProposedAction()

    def insert_template(self, name: str, point: QPointF) -> None:
        template = TEMPLATES.get(name)
        if template is None:
            return
        data = {"pngstreamer-events": 1, "nodes": template()[0], "links": template()[1]}
        widget_examples.ensure(name)
        added = self.model.paste_text(json.dumps(data), point)
        self.rebuild()
        self.model.select([("node", i) for i in added])
        self.rebuild()
        if added:
            self.group_selection()
            self.model.edit(lambda doc: doc["groups"][-1].update(title=i18n.t(f"events.template_{name}")))

    def insert_user_template(self, template_id: str, point: QPointF) -> None:
        data = templates.read(template_id)
        if data is None:
            return
        group_id = self.model.import_group(json.dumps(data), point)
        self.rebuild()
        if group_id is not None:
            self.model.select([("group", group_id)])
            self.rebuild()

    def show_values(self, values: Dict[str, str]) -> None:
        """Puts what travelled along each wire in the last run on the wire itself."""
        for wire in self.wires:
            wire.value = values.get("|".join(wire.link["from"]))
            wire.prepareGeometryChange()
            wire.update()

    def replay(self, node_ids: List[str]) -> None:
        """Walks the run's path node by node, so the order things happened in can be followed by eye."""
        for index, node_id in enumerate(node_ids):
            QTimer.singleShot(index * 320, lambda i=node_id: self.flash([i]))

    def flash(self, node_ids: List[str]) -> None:
        until = time.monotonic() + 0.8
        for node_id in node_ids:
            item = self.node_items.get(node_id)
            if item is not None:
                item.flash = until
                item.update()
        QTimer.singleShot(850, self.viewport().update)


def _template_tomato():
    return ([{"id": "t", "type": "trigger.chat_command", "x": 0, "y": 0, "props": {"command": "!tomato", "who": "all"}},
             {"id": "c", "type": "flow.cooldown", "x": 260, "y": 0, "props": {"seconds": 30, "scope": "user"}},
             {"id": "a", "type": "action.avatar", "x": 520, "y": 0, "props": {"mode": "fire", "slot": 1, "param": ""}}],
            [{"from": ["t", "exec"], "to": ["c", "exec"]}, {"from": ["c", "passed"], "to": ["a", "exec"]}])


def _template_key():
    return ([{"id": "t", "type": "trigger.key", "x": 0, "y": 0,
              "props": {"mode": "random", "pool": "letters", "change": "time", "seconds": 15}},
             {"id": "a", "type": "action.avatar", "x": 260, "y": 0, "props": {"mode": "fire", "slot": 1, "param": ""}}],
            [{"from": ["t", "exec"], "to": ["a", "exec"]}])


def _template_subs():
    return ([{"id": "t", "type": "trigger.sub", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "k", "type": "flow.counter", "x": 260, "y": 0, "props": {"every": 10}},
             {"id": "a", "type": "action.avatar", "x": 520, "y": 0, "props": {"mode": "sequence", "slot": 1, "sequence": ""}}],
            [{"from": ["t", "exec"], "to": ["k", "exec"]}, {"from": ["k", "hit"], "to": ["a", "exec"]}])


def _template_raid():
    text = "{a}, " + ("спасибо за рейд!" if i18n.get_language() == "ru" else "thanks for the raid!")
    return ([{"id": "t", "type": "trigger.raid", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "s", "type": "data.text", "x": 260, "y": 120, "props": {"template": text}},
             {"id": "m", "type": "action.chat", "x": 520, "y": 0, "props": {"text": ""}}],
            [{"from": ["t", "exec"], "to": ["m", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["s", "text"], "to": ["m", "text"]}])


def _words(ru: str, en: str) -> str:
    return ru if i18n.get_language() == "ru" else en


def _template_sub_thanks():
    return ([{"id": "t", "type": "trigger.sub", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "s", "type": "data.text", "x": 260, "y": 130,
              "props": {"template": _words("{a}, спасибо за подписку!", "{a}, thanks for subscribing!")}},
             {"id": "m", "type": "action.chat", "x": 520, "y": 0, "props": {"text": ""}}],
            [{"from": ["t", "exec"], "to": ["m", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["s", "text"], "to": ["m", "text"]}])


def _template_chat_voice():
    return ([{"id": "t", "type": "trigger.chat_message", "x": 0, "y": 0, "props": {"who": "all", "contains": ""}},
             {"id": "s", "type": "data.text", "x": 260, "y": 150, "props": {"template": "{a}: {b}"}},
             {"id": "v", "type": "action.speech", "x": 520, "y": 0, "props": {"do": "say", "text": "", "voice": ""}}],
            [{"from": ["t", "exec"], "to": ["v", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["t", "text"], "to": ["s", "b"]}, {"from": ["s", "text"], "to": ["v", "text"]}])


def _template_followers():
    return ([{"id": "t", "type": "trigger.follow", "x": 0, "y": 0, "props": {}},
             {"id": "n", "type": "data.variable", "x": 260, "y": 0,
              "props": {"type": "number", "name": "followers", "op": "add", "value": 1, "scope": "global"}},
             {"id": "r", "type": "data.variable", "x": 260, "y": 130,
              "props": {"type": "number", "name": "followers", "scope": "global"}},
             {"id": "s", "type": "data.text", "x": 520, "y": 130,
              "props": {"template": _words("Новый подписчик №{a}!", "New follower no. {a}!")}},
             {"id": "m", "type": "action.chat", "x": 780, "y": 0, "props": {"text": ""}}],
            [{"from": ["t", "exec"], "to": ["n", "exec"]}, {"from": ["n", "exec"], "to": ["m", "exec"]},
             {"from": ["r", "value"], "to": ["s", "a"]}, {"from": ["s", "text"], "to": ["m", "text"]}])


def _template_donation():
    return ([{"id": "t", "type": "trigger.donation", "x": 0, "y": 0, "props": {"minimum": 0}},
             {"id": "s", "type": "data.text", "x": 260, "y": 170, "props": {"template": "{a}: {b} {c}"}},
             {"id": "w", "type": "action.widget", "x": 520, "y": 0, "props": {"do": "show", "widget": ""}}],
            [{"from": ["t", "exec"], "to": ["w", "exec"]}, {"from": ["t", "name"], "to": ["s", "a"]},
             {"from": ["t", "amount"], "to": ["s", "b"]}, {"from": ["t", "currency"], "to": ["s", "c"]},
             {"from": ["s", "text"], "to": ["w", "text"]}])


TEMPLATES = {"tomato": _template_tomato, "key": _template_key, "subs": _template_subs, "raid": _template_raid,
             "sub_thanks": _template_sub_thanks, "chat_voice": _template_chat_voice,
             "followers": _template_followers, "donation": _template_donation, **examples.BUILDERS}


class Library(QTreeWidget):
    """Node types by category and the templates; drag onto the board or double click."""

    add_requested = Signal(str)
    plugins_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.itemDoubleClicked.connect(self._double)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu_for)
        self._text = ""
        self.plugins_changed.connect(lambda: self.fill(self._text))
        listener = self.plugins_changed.emit
        plugins.on_change(listener)
        self.destroyed.connect(lambda *_, callback=listener: plugins.off_change(callback))
        self.fill("")

    def fill(self, text: str) -> None:
        self._text = text
        self.clear()
        needle = text.strip().casefold()
        for category in nodes.CATEGORIES:
            kinds = [k for k, t in list(nodes.TYPES.items()) if t.category == category
                     and (not needle or needle in node_title(k).casefold())]
            if not kinds:
                continue
            head = QTreeWidgetItem([i18n.t(f"events.category_{category}")])
            head.setFlags(Qt.ItemIsEnabled)
            head.setForeground(0, QBrush(theme.color(CATEGORY_COLORS[category])))
            self.addTopLevelItem(head)
            for kind in sorted(kinds, key=node_title):
                item = QTreeWidgetItem([node_title(kind)])
                item.setData(0, Qt.UserRole, kind)
                head.addChild(item)
            head.setExpanded(True)
        ready = [n for n in TEMPLATES if not needle or needle in i18n.t(f"events.template_{n}").casefold()]
        if ready:
            head = QTreeWidgetItem([i18n.t("events.templates")])
            head.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(head)
            for name in ready:
                item = QTreeWidgetItem([i18n.t(f"events.template_{name}")])
                item.setData(0, Qt.UserRole, f"template:{name}")
                head.addChild(item)
            head.setExpanded(True)
        own = [t for t in templates.list_user() if not needle or needle in t["title"].casefold()]
        if own or not needle:
            head = QTreeWidgetItem([i18n.t("events.my_templates")])
            head.setFlags(Qt.ItemIsEnabled)
            self.addTopLevelItem(head)
            for entry in own:
                item = QTreeWidgetItem([entry["title"]])
                item.setData(0, Qt.UserRole, f"usertemplate:{entry['id']}")
                head.addChild(item)
            if not own:
                hint = QTreeWidgetItem([i18n.t("events.my_templates_empty")])
                hint.setFlags(Qt.NoItemFlags)
                head.addChild(hint)
            head.setExpanded(True)

    def menu_for(self, point) -> None:
        item = self.itemAt(point)
        kind = item.data(0, Qt.UserRole) if item is not None else None
        if not kind or not str(kind).startswith("usertemplate:"):
            return
        template_id = str(kind).split(":", 1)[1]
        menu = QMenu(self)
        rename = menu.addAction(i18n.t("events.template_rename"))
        export = menu.addAction(i18n.t("events.template_export"))
        delete = menu.addAction(i18n.t("events.template_delete"))
        chosen = menu.exec(self.viewport().mapToGlobal(point))
        if chosen is rename:
            title = dialogs.prompt_text(self.window(), i18n.t("events.template_name"), item.text(0))
            if title and templates.rename(template_id, title):
                self.fill(self._text)
        elif chosen is export:
            path, _ = QFileDialog.getSaveFileName(self.window(), i18n.t("events.template_export"),
                                                  f"{item.text(0)}{templates.EXTENSION}", i18n.t("events.group_filter"))
            if path:
                templates.export(template_id, Path(path))
        elif chosen is delete and dialogs.confirm(self.window(), i18n.t("events.template_delete"),
                                                  i18n.t("events.template_delete_ask", name=item.text(0)),
                                                  i18n.t("common.delete"), danger=True):
            templates.remove(template_id)
            self.fill(self._text)

    def _double(self, item, column) -> None:
        kind = item.data(0, Qt.UserRole)
        if kind:
            self.add_requested.emit(kind)

    def startDrag(self, actions) -> None:
        item = self.currentItem()
        kind = item.data(0, Qt.UserRole) if item else None
        if not kind:
            return
        mime = QMimeData()
        mime.setData(MIME, kind.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)


EDITABLE = ("param", "reward", "event_name", "variable", "sequence", "widget_field", "widget_marker")


class CommitEdit(QPlainTextEdit):
    """A multi-line field that says so when it loses focus, so the text is saved at that moment."""

    committed = Signal()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.committed.emit()


class Inspector(QWidget):
    """The properties of the selected node or group."""

    def __init__(self, model: BoardModel, board: BoardView) -> None:
        super().__init__()
        self.model = model
        self.board = board
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self.title = QLabel()
        self.title.setFont(theme.font(10.5, QFont.DemiBold))
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.hint = muted("", "faint", wrap=True)
        layout.addWidget(self.hint)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(6)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        layout.addWidget(self.form_host)
        self.test = QPushButton(" " + i18n.t("events.test"))
        self.test.setIcon(icons.icon("play", theme.TEXT))
        self.test.setToolTip(i18n.t("events.test_hint"))
        self.test.clicked.connect(self._test)
        layout.addWidget(self.test)
        layout.addStretch()
        self._node_id: Optional[str] = None
        self._shown: Optional[Tuple[str, str]] = None
        self._busy = False
        model.selection.connect(self.refresh)
        model.changed.connect(self.refresh)
        self.refresh()

    def _target(self) -> Optional[Tuple[str, str]]:
        selected = self.model.selected
        if len(selected) == 1 and selected[0][0] in ("node", "groups", "group"):
            return selected[0]
        return None

    def refresh(self) -> None:
        if self._busy:
            return
        target = self._target()
        focused = self.focusWidget()
        editing = focused is not None and self.isAncestorOf(focused) and isinstance(
            focused, (QLineEdit, QPlainTextEdit, QDoubleSpinBox))
        if editing and target is not None and target == self._shown:
            return
        self._busy = True
        try:
            self._clear_form()
            self._shown = target
            self._build(target)
        finally:
            self._busy = False

    def _clear_form(self) -> None:
        """Widgets leave the form one by one: a focused field first gives up its focus (and so saves what was
        typed into the node it belongs to), then it is deleted later, never from inside its own event."""
        while self.form.rowCount():
            row = self.form.takeRow(0)
            for item in (row.labelItem, row.fieldItem):
                widget = item.widget() if item is not None else None
                if widget is not None:
                    widget.clearFocus()
                    widget.hide()
                    widget.deleteLater()

    def _build(self, target: Optional[Tuple[str, str]]) -> None:
        node = self.model.node(target[1]) if target and target[0] == "node" else None
        group = self.model.item("groups", target[1]) if target and target[0] != "node" else None
        self._node_id = node["id"] if node else None
        self.test.setVisible(bool(node) and nodes.TYPES.get(node["type"]) is not None
                             and nodes.TYPES[node["type"]].category == "trigger")
        if group is not None:
            self.title.setText(group["title"] or i18n.t("events.group_title"))
            self.hint.setText("")
            self._group_fields(group)
            return
        if node is None:
            self.title.setText(i18n.t("events.properties"))
            self.hint.setText(i18n.t("events.nothing") if self.model.doc["nodes"] else i18n.t("events.empty"))
            return
        node_type = nodes.TYPES.get(node["type"])
        self.title.setText(node_title(node["type"]))
        if node_type is None:
            self.hint.setText(i18n.t("events.unknown"))
            return
        hint = ""
        if node["type"] == "trigger.key":
            if not keys.SUPPORTED:
                hint = i18n.t("events.keys_unsupported")
            elif node["props"].get("mode") == "random":
                current = canvas.engine.state.get("keys", {}).get(node["id"], {}).get("current")
                hint = i18n.t("events.current_key", key=current or "…")
        elif node["type"] == "data.variable":
            hint = self._variable_hint(node)
        elif node["type"] == "trigger.ban" and account.status() == "connected" and "channel.ban" not in \
                account.eventsub.active:
            hint = i18n.t("events.ban_scope")
        self.hint.setText(hint)
        for prop in node_type.props:
            if not self._visible(node, prop):
                continue
            label = localized(prop.get("label")) if prop.get("label") else i18n.t(f"prop.{prop['id']}")
            field = self._field(node, prop)
            if any(l["to"] == [node["id"], prop["id"]] for l in self.model.doc["links"]):
                field.setEnabled(False)
                field.setToolTip(i18n.t("events.from_wire"))
                label = f"{label} ← {i18n.t('events.from_wire')}"
            self.form.addRow(label, field)

    @staticmethod
    def _visible(node: Dict[str, Any], prop: Dict[str, Any]) -> bool:
        return all(node["props"].get(key, "") in values for key, values in (prop.get("when") or {}).items())

    def _variable_hint(self, node: Dict[str, Any]) -> str:
        props = node["props"]
        if props.get("scope") == "user":
            return i18n.t("events.var_per_user")
        stored = canvas.engine.variable(props.get("name") or "", None)
        return i18n.t("events.var_unset") if stored is None else i18n.t("events.var_now", value=stored)

    def _group_fields(self, group: Dict[str, Any]) -> None:
        title = QLineEdit(group["title"])
        title.editingFinished.connect(lambda: self.model.edit(
            lambda doc: self.model.item("groups", group["id"]).update(title=title.text())))
        self.form.addRow(i18n.t("prop.name"), title)
        enabled = QCheckBox(i18n.t("events.group_on"))
        enabled.setChecked(group["enabled"])
        enabled.toggled.connect(lambda on: self.model.edit(lambda doc: self.model.item("groups", group["id"]).update(
            enabled=on)))
        self.form.addRow("", enabled)
        self.form.addRow(i18n.t("events.group_color"), self._swatches(group))
        for label, key, low, high in (("events.group_fill", "fill", 0, 60), ("events.group_border", "border", 0, 6),
                                      ("events.group_radius", "radius", 0, 40)):
            self.form.addRow(i18n.t(label), self._group_spin(group, key, low, high))
        grid = QWidget()
        cells = QGridLayout(grid)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(6)
        for index, (label, number) in enumerate((("X", 0), ("Y", 1), ("W", 2), ("H", 3))):
            spin = QDoubleSpinBox()
            spin.setDecimals(0)
            low = -100000 if number < 2 else (120 if number == 2 else 60)
            spin.setRange(low, 100000)
            spin.setValue(group["rect"][number])
            spin.setPrefix(label + "  ")
            spin.editingFinished.connect(lambda n=number, s=spin: self._group_rect(group["id"], n, s.value()))
            cells.addWidget(spin, index // 2, index % 2)
        self.form.addRow(i18n.t("events.group_bounds"), grid)
        fit = QPushButton(i18n.t("events.group_fit"))
        fit.setToolTip(i18n.t("events.group_fit_hint"))
        fit.clicked.connect(lambda: self._group_fit(group["id"]))
        self.form.addRow("", fit)

    def _swatches(self, group: Dict[str, Any]) -> QWidget:
        button = ColorButton(group["color"])
        button.set_title(i18n.t("events.group_color"))
        button.colorChanged.connect(lambda color: self.model.edit(
            lambda doc: self.model.item("groups", group["id"]).update(color=color)))
        return button

    def _group_spin(self, group: Dict[str, Any], key: str, low: int, high: int) -> QWidget:
        spin = QDoubleSpinBox()
        spin.setDecimals(0)
        spin.setRange(low, high)
        spin.setValue(group.get(key, 0))
        spin.editingFinished.connect(lambda: self.model.edit(
            lambda doc: self.model.item("groups", group["id"]).update({key: int(spin.value())}),
            merge=f"{group['id']}:{key}"))
        return spin

    def _group_rect(self, group_id: str, index: int, value: float) -> None:
        group = self.model.item("groups", group_id)
        if group is None or group["rect"][index] == value:
            return
        old = list(group["rect"])

        def change(doc):
            target = self.model.item("groups", group_id)
            target["rect"][index] = value
            if index < 2:
                shift = value - old[index]
                for node in doc["nodes"]:
                    if old[0] <= node["x"] <= old[0] + old[2] and old[1] <= node["y"] <= old[1] + old[3]:
                        node["x" if index == 0 else "y"] += shift

        self.model.edit(change)

    def _group_fit(self, group_id: str) -> None:
        group = self.model.item("groups", group_id)
        if group is None:
            return
        x, y, w, h = group["rect"]
        inside = [n for n in self.model.doc["nodes"] if x <= n["x"] <= x + w and y <= n["y"] <= y + h]
        if not inside:
            return
        area = QRectF()
        for node in inside:
            item = self.board.node_items.get(node["id"])
            size = item.boundingRect() if item is not None else QRectF(0, 0, 200, 80)
            area = area.united(size.translated(node["x"], node["y"]))
        rect = [round(area.left() - 20), round(area.top() - 40), round(area.width() + 40), round(area.height() + 60)]
        self.model.edit(lambda doc: self.model.item("groups", group_id).update(rect=rect))

    def _set(self, node_id: str, key: str, value: Any) -> None:
        node = self.model.node(node_id)
        if node is None or node["props"].get(key) == value:
            return
        self.model.edit(lambda doc: self.model.node(node_id)["props"].__setitem__(key, value), merge=f"{node_id}:{key}")

    def _data_combo(self, node_id: str, key: str, items, current: Any, convert=None) -> QWidget:
        combo = Combo()
        combo.set_items(items, current)
        combo.currentIndexChanged.connect(
            lambda _: self._set(node_id, key, convert(combo.currentData()) if convert else combo.currentData()))
        return combo

    def _field_bool(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        box = QCheckBox()
        box.setChecked(bool(value))
        box.toggled.connect(lambda on: self._set(node_id, key, on))
        return box

    def _field_number(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        spin = QDoubleSpinBox()
        spin.setRange(float(prop.get("low", -1_000_000)), float(prop.get("high", 1_000_000)))
        spin.setDecimals(0 if key in ("slot", "outputs", "every", "count", "minimum") else 2)
        try:
            spin.setValue(float(value or 0))
        except (TypeError, ValueError):
            spin.setValue(0)
        spin.editingFinished.connect(lambda: self._set(node_id, key, spin.value()))
        return spin

    def _field_choice(self, node, prop, value, kind) -> QWidget:
        choices = (prop.get("by_type") or {}).get(node["props"].get("type")) or prop.get("choices") or ()
        return self._data_combo(node["id"], prop["id"], [(_choice_text(c), c) for c in choices], value)

    def _field_slot(self, node, prop, value, kind) -> QWidget:
        items = [(slot_label(s["id"]), s["id"]) for s in slots.list_slots()]
        return self._data_combo(node["id"], prop["id"], items, int(value or 1))

    def _field_widget(self, node, prop, value, kind) -> QWidget:
        from app.modules.widgets import store

        items = [(w["name"] or w["id"], w["id"]) for w in store.list_widgets()]
        return self._data_combo(node["id"], prop["id"], items, value or "", lambda data: data or "")

    def _field_voice(self, node, prop, value, kind) -> QWidget:
        from app.modules.tts import engines

        items = [(i18n.t("tts.voice_default"), "")] + [(f"{v['name']} · {v['engine']}", v["id"]) for v in engines.voices()]
        return self._data_combo(node["id"], prop["id"], items, value or "")

    def _field_key(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        capture = KeyCapture()
        capture.set_key(str(value or ""))
        capture.captured.connect(lambda name: self._set(node_id, key, name))
        return capture

    def _field_keys(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        picked = KeyList(keys.split_keys(value))
        picked.changed.connect(lambda text: self._set(node_id, key, text))
        return picked

    def _field_picker(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        combo = Combo()
        combo.setEditable(kind in EDITABLE)
        combo.set_items(self._choices(node, kind), value)
        if kind in EDITABLE and not combo.count():
            combo.lineEdit().setPlaceholderText(i18n.t("events.pick_empty"))
        if kind in EDITABLE and value and combo.findData(value) < 0:
            combo.setEditText(str(value))
        combo.currentIndexChanged.connect(lambda _: self._set(node_id, key, combo.currentData() or combo.currentText()))
        if combo.isEditable():
            combo.lineEdit().editingFinished.connect(lambda: self._set(
                node_id, key, combo.currentData() if combo.currentText() == combo.itemText(combo.currentIndex())
                else combo.currentText()))
        return combo

    def _field_list(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        edit = CommitEdit(chr(10).join(nodes.nodes_data.as_text(i) for i in nodes.nodes_data.to_list(value)))
        edit.setFixedHeight(64)
        edit.committed.connect(lambda: self._set(node_id, key, nodes.nodes_data.to_list(edit.toPlainText())))
        return edit

    def _field_text(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        if key in ("template", "lines", "cases") or (key == "text" and node["type"].startswith("action.")):
            edit = CommitEdit(str(value or ""))
            edit.setFixedHeight(64)
            edit.committed.connect(lambda: self._set(node_id, key, edit.toPlainText()))
            if key != "template":
                return edit
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(4)
            column.addWidget(edit)
            column.addWidget(self._insert_menu(node, edit))
            return holder
        line = QLineEdit(str(value or ""))
        line.editingFinished.connect(lambda: self._set(node_id, key, line.text()))
        return line

    _FIELD_BUILDERS = {
        "bool": _field_bool, "number": _field_number, "choice": _field_choice, "slot": _field_slot,
        "widget": _field_widget, "voice": _field_voice, "key": _field_key, "keys": _field_keys, "list": _field_list,
        "param": _field_picker, "image_profile": _field_picker, "sound_profile": _field_picker,
        "reward": _field_picker, "event_name": _field_picker, "variable": _field_picker, "sequence": _field_picker,
        "widget_field": _field_picker, "widget_marker": _field_picker, "function": _field_picker,
    }

    def _field(self, node: Dict[str, Any], prop: Dict[str, Any]) -> QWidget:
        kind = prop["type"]
        if kind == "typed":
            kind = nodes.variable_kind(node["props"])
        elif kind == "profile":
            kind = "sound_profile" if node["props"].get("kind") == "sound" else "image_profile"
        builder = self._FIELD_BUILDERS.get(kind, Inspector._field_text)
        return builder(self, node, prop, node["props"].get(prop["id"]), kind)

    def _insert_menu(self, node: Dict[str, Any], edit: "CommitEdit") -> QWidget:
        combo = Combo()
        combo.setFocusPolicy(Qt.NoFocus)
        combo.set_items([(i18n.t("events.insert_field"), "")] + [("{" + n + "}", n) for n in ("a", "b", "c")], "")

        def insert(_: int) -> None:
            name = combo.currentData()
            if name:
                edit.insertPlainText("{" + name + "}")
                edit.setFocus()
            combo.setCurrentIndex(0)

        combo.currentIndexChanged.connect(insert)
        return combo

    @staticmethod
    def _profile_options(profiles) -> List[Tuple[str, Any]]:
        return [(p.get("name") or str(p["id"]), str(p["id"])) for p in profiles]

    def _choices_image_profile(self, node, kind) -> List[Tuple[str, Any]]:
        return self._profile_options(sm.list_profiles())

    def _choices_sound_profile(self, node, kind) -> List[Tuple[str, Any]]:
        return self._profile_options(sm.list_sound_profiles())

    def _choices_reward(self, node, kind) -> List[Tuple[str, Any]]:
        return [(title, title) for title in account.reward_titles() if title]

    def _choices_names(self, node, kind) -> List[Tuple[str, Any]]:
        wanted = {"trigger.custom": "action.publish", "action.publish": "trigger.custom",
                  "flow.wait_event": "action.publish", "data.variable": "data.variable"}[node["type"]]
        names = sorted({str(n["props"].get("name") or "") for n in self.model.doc["nodes"]
                        if n["type"] == wanted and n["id"] != node["id"]} - {""})
        return [(name, name) for name in names]

    def _choices_widget_field(self, node, kind) -> List[Tuple[str, Any]]:
        from app.modules.widgets import store

        found = store.load(str(node["props"].get("widget") or "")) or {}
        return [(name, name) for name in sorted(found.get("fields") or {})]

    def _choices_function(self, node, kind) -> List[Tuple[str, Any]]:
        return [(name, name) for name in sorted(set(nodes.nodes_flow.function_names(self.model.doc)) - {""})]

    def _choices_widget_marker(self, node, kind) -> List[Tuple[str, Any]]:
        from app.modules.widgets import store

        found = store.load(str(node["props"].get("widget") or "")) or {"clip": {"markers": []}}
        return [(name, name) for name in sorted({m["name"] for m in found["clip"]["markers"]})]

    @staticmethod
    def _slot_profile(node):
        slot = int(node["props"].get("slot") or 1)
        return lm.get_active_image_profile() if slot == 1 else slots.image_profile(slot)

    def _choices_sequence(self, node, kind) -> List[Tuple[str, Any]]:
        from app.modules.studio_bridge import sequence_names

        return [(name, name) for name in sequence_names(self._slot_profile(node))]

    def _choices_param(self, node, kind) -> List[Tuple[str, Any]]:
        profile = self._slot_profile(node)
        from app.modules.studio_bridge import bound_params

        return [(p.get("name") or p["id"], p["id"]) for p in bound_params(profile)]

    _CHOICE_SOURCES = {
        "image_profile": _choices_image_profile, "sound_profile": _choices_sound_profile, "reward": _choices_reward,
        "event_name": _choices_names, "variable": _choices_names, "widget_field": _choices_widget_field,
        "function": _choices_function, "widget_marker": _choices_widget_marker, "sequence": _choices_sequence,
    }

    def _choices(self, node: Dict[str, Any], kind: str) -> List[Tuple[str, Any]]:
        return self._CHOICE_SOURCES.get(kind, Inspector._choices_param)(self, node, kind)

    def _test(self) -> None:
        if self._node_id:
            self.model.save_now()
            run = canvas.engine.test(self._node_id)
            if run is not None:
                self.board.replay(run.path)
                self.board.show_values(run.seen)


class RunLog(QListWidget):
    """What fired lately; a click shows the path on the board."""

    def __init__(self, board: BoardView) -> None:
        super().__init__()
        self.board = board
        self.itemClicked.connect(self._show)
        self._revision = -1

    def refresh(self) -> None:
        if canvas.engine.revision == self._revision:
            return
        first = self._revision < 0
        self._revision = canvas.engine.revision
        self.clear()
        entries = list(canvas.engine.log)[:80]
        if not entries:
            item = QListWidgetItem(i18n.t("events.log_empty"))
            item.setFlags(Qt.NoItemFlags)
            self.addItem(item)
            return
        for entry in entries:
            stamp = time.strftime("%H:%M:%S", time.localtime(entry["time"]))
            title = node_title(entry["type"]) if entry["type"] in nodes.TYPES else entry["type"]
            parts = [stamp, title, entry["event"]]
            if entry["test"]:
                parts.append(i18n.t("events.log_test"))
            if entry["error"]:
                parts.append(i18n.t("events.log_error", error=entry["error"]))
            item = QListWidgetItem("  ·  ".join(p for p in parts if p))
            item.setData(Qt.UserRole, entry["path"])
            item.setData(Qt.UserRole + 1, entry.get("values") or {})
            if entry["error"]:
                item.setForeground(theme.color(theme.DANGER))
            self.addItem(item)
        if not first and entries:
            self.board.flash(entries[0]["path"])

    def _show(self, item) -> None:
        path = item.data(Qt.UserRole) or []
        chosen = [("node", i) for i in path if i in self.board.node_items]
        if chosen:
            self.board.model.select(chosen)
            self.board.rebuild()
        self.board.replay(path)
        self.board.show_values(item.data(Qt.UserRole + 1) or {})


class EventsEditor(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.model = BoardModel()
        self.board = BoardView(self.model)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter)

        left = QFrame()
        left.setObjectName("panelBody")
        self.palette = left
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText(i18n.t("events.search"))
        self.search.textChanged.connect(lambda text: self.library.fill(text))
        left_layout.addWidget(self.search)
        self.library = Library()
        self.library.add_requested.connect(self._add_from_library)
        left_layout.addWidget(self.library, 3)
        left_layout.addWidget(muted(i18n.t("events.groups")))
        self.groups = QListWidget()
        self.groups.itemChanged.connect(self._group_toggled)
        self.groups.itemClicked.connect(self._group_clicked)
        left_layout.addWidget(self.groups, 1)
        self.groups_hint = muted(i18n.t("events.no_groups"), "faint", wrap=True)
        left_layout.addWidget(self.groups_hint)
        left.setMinimumWidth(200)
        splitter.addWidget(left)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("optionsBar")
        self.toolbar = bar
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(8, 3, 8, 3)
        bar_layout.setSpacing(4)
        for icon, tip, slot in (("grid", "events.add_group", self.board.group_selection),
                                ("folder", "events.save_template", self._save_template),
                                ("upload", "events.import_group", self._import_template),
                                ("download", "events.export_group", self._export_group),
                                ("edit", "events.add_note",
                                 lambda: self.board.add_note(self.board.mapToScene(self.board.viewport().rect().center()))),
                                ("move", "events.fit", self.board.fit),
                                ("undo", "grid.undo", self.model.undo),
                                ("redo", "grid.redo", self.model.redo)):
            button = QPushButton()
            button.setObjectName("flat")
            button.setIcon(icons.icon(icon, theme.TEXT))
            button.setToolTip(i18n.t(tip))
            button.setFixedSize(30, 28)
            button.clicked.connect(slot)
            bar_layout.addWidget(button)
        bar_layout.addStretch()
        middle_layout.addWidget(bar)
        vertical = QSplitter(Qt.Vertical)
        vertical.setChildrenCollapsible(False)
        vertical.addWidget(self.board)
        log_box = QWidget()
        self.log_box = log_box
        log_layout = QVBoxLayout(log_box)
        log_layout.setContentsMargins(8, 6, 8, 6)
        log_layout.setSpacing(4)
        log_layout.addWidget(muted(i18n.t("events.log")))
        self.log = RunLog(self.board)
        log_layout.addWidget(self.log)
        vertical.addWidget(log_box)
        vertical.setSizes([600, 150])
        middle_layout.addWidget(vertical, 1)
        splitter.addWidget(middle)

        self.inspector = Inspector(self.model, self.board)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.inspector)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(240)
        self.side = scroll
        splitter.addWidget(scroll)
        splitter.setSizes([230, 900, 280])
        splitter.setStretchFactor(1, 1)

        self._actions()
        self.model.changed.connect(self._fill_groups)
        self._fill_groups()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(250)

    def tour_targets(self, name: str) -> List[QWidget]:
        return {"palette": [self.palette], "board": [self.board], "toolbar": [self.toolbar], "inspector": [self.side],
                "groups": [self.groups], "log": [self.log_box]}.get(name, [])

    def _actions(self) -> None:
        for keys_, slot in ((QKeySequence.Undo, self.model.undo), (QKeySequence.Redo, self.model.redo),
                            ("Ctrl+Shift+Z", self.model.redo), (QKeySequence.Copy, self._copy),
                            (QKeySequence.Paste, self._paste), ("Ctrl+D", self._duplicate),
                            ("Ctrl+G", self.board.group_selection), ("F", self.board.fit)):
            action = QAction(self)
            action.setShortcut(QKeySequence(keys_))
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            action.triggered.connect(slot)
            self.addAction(action)

    def _selected_nodes(self) -> List[str]:
        return [i for k, i in self.model.selected if k == "node"]

    def _copy(self) -> None:
        from PySide6.QtGui import QGuiApplication

        if self._selected_nodes():
            QGuiApplication.clipboard().setText(self.model.copy_text(self._selected_nodes()))

    def _paste(self) -> None:
        from PySide6.QtGui import QGuiApplication

        point = self.board.mapToScene(self.board.mapFromGlobal(self.board.cursor().pos()))
        if not self.board.viewport().rect().contains(self.board.mapFromScene(point)):
            point = self.board.mapToScene(self.board.viewport().rect().center())
        added = self.model.paste_text(QGuiApplication.clipboard().text(), point)
        if added:
            self.model.select([("node", i) for i in added])
            self.board.rebuild()

    def _duplicate(self) -> None:
        if self._selected_nodes():
            self.board.duplicate(self._selected_nodes())

    def _add_from_library(self, kind: str) -> None:
        point = self.board.mapToScene(self.board.viewport().rect().center())
        if kind.startswith("template:"):
            self.board.insert_template(kind.split(":", 1)[1], point)
        elif kind.startswith("usertemplate:"):
            self.board.insert_user_template(kind.split(":", 1)[1], point)
        else:
            self.board._add_at(kind, point)

    def _chosen_group(self) -> Optional[str]:
        for kind, item_id in self.model.selected:
            if kind == "group":
                return item_id
        item = self.groups.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _export_group(self) -> None:
        group_id = self._chosen_group()
        text = self.model.export_group(group_id) if group_id else None
        if text is None:
            QToolTip.showText(QCursor.pos(), i18n.t("events.export_pick"), self)
            return
        title = self.model.item("groups", group_id)["title"] or "group"
        path, _ = QFileDialog.getSaveFileName(self.window(), i18n.t("events.export_group"), f"{title}.pgg",
                                              i18n.t("events.group_filter"))
        if path:
            Path(path).write_text(text, encoding="utf-8")

    def _save_template(self) -> None:
        group_id = self._chosen_group()
        if not group_id:
            QToolTip.showText(QCursor.pos(), i18n.t("events.export_pick"), self)
            return
        group = self.model.item("groups", group_id)
        title = dialogs.prompt_text(self.window(), i18n.t("events.template_name"),
                                    group["title"] or i18n.t("events.group_title"))
        if title and self.model.save_template(group_id, title):
            self.library.fill(self.search.text())
            QToolTip.showText(QCursor.pos(), i18n.t("events.template_saved"), self)

    def import_template_file(self, path: str) -> Optional[str]:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        template_id = templates.add(text)
        if template_id is not None:
            self.library.fill(self.search.text())
        return template_id

    def _import_template(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.window(), i18n.t("events.import_group"), "",
                                              i18n.t("events.group_filter"))
        if not path:
            return
        if self.import_template_file(path) is None:
            QToolTip.showText(QCursor.pos(), i18n.t("events.import_bad"), self)
        else:
            QToolTip.showText(QCursor.pos(), i18n.t("events.template_added"), self)

    def _fill_groups(self) -> None:
        self.groups.blockSignals(True)
        self.groups.clear()
        for group in self.model.doc["groups"]:
            item = QListWidgetItem(group["title"] or i18n.t("events.group_title"))
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            item.setCheckState(Qt.Checked if group["enabled"] else Qt.Unchecked)
            item.setData(Qt.UserRole, group["id"])
            self.groups.addItem(item)
        self.groups.blockSignals(False)
        self.groups_hint.setVisible(not self.model.doc["groups"])

    def _group_toggled(self, item) -> None:
        group_id = item.data(Qt.UserRole)
        on = item.checkState() == Qt.Checked
        self.model.edit(lambda doc: self.model.item("groups", group_id).update(enabled=on))

    def _group_clicked(self, item) -> None:
        frame = self.board.frames.get(item.data(Qt.UserRole))
        if frame is not None:
            self.board.centerOn(frame.sceneBoundingRect().center())

    def _tick(self) -> None:
        if self.isVisible():
            self.log.refresh()

    def flush(self) -> None:
        self.model.save_now()
