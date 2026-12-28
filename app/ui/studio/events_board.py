"""The event board view: scene, mouse and key handling."""
import json
import time
from typing import Dict, List, Optional, Tuple
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QCursor, QPainter, QPen
from PySide6.QtWidgets import QGraphicsPathItem, QGraphicsScene, QGraphicsView, QMenu, QToolTip
from app.modules.events import canvas, nodes, templates
from app.modules.widgets import examples as widget_examples
from app.ui import i18n, theme
from app.ui.widgets import dialogs
from app.ui.studio.events_model import BoardModel, GROUP_COLORS, MIME, TYPE_COLORS, _link_key, new_id, node_title
from app.ui.studio.events_items import FrameItem, NodeItem, WireItem, bezier
from app.ui.studio.events_library import TEMPLATES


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
