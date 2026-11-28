"""State machine graph and the transition editor."""
import math
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.studio import easing, project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio import edit_ops as ops
from app.ui.studio.controller import StudioController
from app.ui.studio.hierarchy import tool_button
from app.ui.widgets import dialogs
from app.ui.widgets.common import ElidedButton

STATE_W, STATE_H = 176, 54
ANY_ID = "*"


class StateItem(QGraphicsObject):
    def __init__(self, view: "GraphView", state: Dict[str, Any], any_state: bool = False):
        super().__init__()
        self.view = view
        self.state = state
        self.any_state = any_state
        self.state_id = ANY_ID if any_state else state["id"]
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(2)
        self.progress = None
        self._connecting: Optional[QPointF] = None

    def boundingRect(self) -> QRectF:
        return QRectF(-4, -4, STATE_W + 16, STATE_H + 8)

    def output_point(self) -> QPointF:
        return QPointF(STATE_W, STATE_H / 2)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, STATE_W, STATE_H)
        selected = self.isSelected()
        live = self.progress is not None
        border = theme.ACCENT if (selected or live) else theme.BORDER_STRONG
        p.setPen(QPen(theme.color(border), 2 if (selected or live) else 1))
        p.setBrush(theme.color(theme.SURFACE_3 if not self.any_state else "#1B1F2A"))
        p.drawRoundedRect(rect, 10, 10)
        machine = self.view.machine()
        if not self.any_state and machine and machine.get("entry") == self.state_id:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(theme.ACCENT))
            p.drawRoundedRect(QRectF(0, 10, 4, STATE_H - 20), 2, 2)
        p.setPen(theme.color(theme.TEXT))
        p.setFont(theme.font(9.5, QFont.DemiBold))
        title = i18n.t("studio.any_state") if self.any_state else (self.state.get("name") or self.state_id)
        p.drawText(QRectF(12, 6, STATE_W - 24, 20), Qt.AlignVCenter, p.fontMetrics().elidedText(title, Qt.ElideRight, STATE_W - 24))
        p.setPen(theme.color(theme.MUTED))
        p.setFont(theme.font(8))
        subtitle = self._subtitle()
        p.drawText(QRectF(12, 26, STATE_W - 24, 18), Qt.AlignVCenter, p.fontMetrics().elidedText(subtitle, Qt.ElideRight, STATE_W - 24))
        self.setToolTip(f"{title}\n{subtitle}")
        if live:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(theme.ACCENT, 0.25))
            p.drawRoundedRect(QRectF(6, STATE_H - 7, STATE_W - 12, 3), 1.5, 1.5)
            p.setBrush(theme.color(theme.ACCENT))
            p.drawRoundedRect(QRectF(6, STATE_H - 7, (STATE_W - 12) * min(max(self.progress, 0.0), 1.0), 3), 1.5, 1.5)
        p.setPen(QPen(theme.color(theme.TEXT, 0.8), 1.5))
        p.setBrush(theme.color(theme.BG))
        p.drawEllipse(self.output_point(), 5, 5)

    def _subtitle(self) -> str:
        if self.any_state:
            return i18n.t("studio.any_state_hint")
        kind = self.state.get("kind")
        if kind == "clip":
            clip = pj.find(self.view.document.doc["clips"], self.state.get("clip"))
            return f"▶ {clip['name']}" if clip else i18n.t("studio.no_clip_set")
        if kind == "blend1d":
            return i18n.t("studio.kind_blend1d")
        return i18n.t("studio.kind_empty")

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.view.update_edges()
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        if (event.pos() - self.output_point()).manhattanLength() < 10:
            self._connecting = event.scenePos()
            event.accept()
            return
        # A press on a state that is not selected picks it alone (Ctrl / Shift add it).
        # Qt would keep the other selected states until the release and drag them along.
        if not self.isSelected() and not event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            self.scene().clearSelection()
        super().mousePressEvent(event)
        self.view.select_state(None if self.any_state else self.state_id)

    def mouseMoveEvent(self, event) -> None:
        if self._connecting is not None:
            self.view.show_rubber(self.mapToScene(self.output_point()), event.scenePos())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._connecting is not None:
            self._connecting = None
            self.view.finish_connection(self.state_id, event.scenePos())
            return
        super().mouseReleaseEvent(event)
        self.view.save_position(self)

    def mouseDoubleClickEvent(self, event) -> None:
        if not self.any_state and self.state.get("kind") == "clip" and self.state.get("clip"):
            self.view.open_clip(self.state["clip"])

    def contextMenuEvent(self, event) -> None:
        view, document = self.view, self.view.document
        machine_id = view.machine_id()
        machine = view.machine() or {}
        self.view.select_state(self.state_id)
        menu = QMenu()
        menus.title(menu, i18n.t("studio.any_state") if self.any_state else (self.state.get("name") or self.state_id))
        # Transitions from here to any other state (Unity's "Make Transition").
        others = [s for s in machine.get("states", []) if s["id"] != self.state_id]
        go = menu.addMenu(icons.icon("plus", theme.TEXT), i18n.t("graph.transition_to"))
        for state in others:
            menus.item(go, state.get("name") or state["id"],
                       lambda sid=state["id"]: ops.add_transition(document, machine_id, self.state_id, sid))
        go.setEnabled(bool(others))
        if not self.any_state:
            if self.state.get("kind") == "clip" and self.state.get("clip"):
                menus.item(menu, i18n.t("graph.open_clip"), lambda: view.open_clip(self.state["clip"]), "play")
            if view.controller.mode == "logic":
                menus.item(menu, i18n.t("studio.jump_here"), lambda: view.controller.jump_to_state(machine_id, self.state_id))
            menus.item(menu, i18n.t("studio.make_entry"), lambda: document.set(
                ("machines", machine_id, "entry"), self.state_id, text="entry state"),
                enabled=machine.get("entry") != self.state_id)
            menu.addSeparator()
            menus.item(menu, i18n.t("studio.rename") + "…", lambda: view.rename_state(self.state_id), "edit")
            menu.addSeparator()
            menus.item(menu, i18n.t("studio.delete"), lambda: ops.delete_state(document, machine_id, self.state_id),
                       "trash", "Del", danger=True)
        menus.popup(menu, event.screenPos())


ENTRY_W, ENTRY_H = 92, 30


class EntryItem(QGraphicsObject):
    """Where the layer starts (Unity's Entry): an arrow to the start state. Drag from
    its dot onto another state to start there instead."""

    def __init__(self, view: "GraphView"):
        super().__init__()
        self.view = view
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setZValue(2)
        self.setToolTip(i18n.t("graph.entry_tip"))
        self._connecting = False

    def contextMenuEvent(self, event) -> None:
        view = self.view
        machine = view.machine() or {}
        menu = QMenu()
        menus.title(menu, i18n.t("graph.entry"))
        for state in machine.get("states", []):
            menus.item(menu, state.get("name") or state["id"], lambda sid=state["id"]: view.document.set(
                ("machines", view.machine_id(), "entry"), sid, text="entry state"), checked=machine.get("entry") == state["id"])
        menus.popup(menu, event.screenPos())

    def boundingRect(self) -> QRectF:
        return QRectF(-4, -4, ENTRY_W + 16, ENTRY_H + 8)

    def output_point(self) -> QPointF:
        return QPointF(ENTRY_W, ENTRY_H / 2)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(theme.color(theme.ACCENT), 1.5))
        p.setBrush(theme.color(theme.ACCENT, 0.14))
        p.drawRoundedRect(QRectF(0, 0, ENTRY_W, ENTRY_H), ENTRY_H / 2, ENTRY_H / 2)
        p.setPen(theme.color(theme.ACCENT))
        p.setFont(theme.font(9, QFont.DemiBold))
        p.drawText(QRectF(0, 0, ENTRY_W, ENTRY_H), Qt.AlignCenter, i18n.t("graph.entry"))
        p.setPen(QPen(theme.color(theme.ACCENT), 1.5))
        p.setBrush(theme.color(theme.BG))
        p.drawEllipse(self.output_point(), 5, 5)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.view.update_edges()
        return super().itemChange(change, value)

    def mousePressEvent(self, event) -> None:
        if (event.pos() - self.output_point()).manhattanLength() < 10:
            self._connecting = True
            event.accept()
            return
        # Qt drags every selected item along with a movable one: Entry moves alone
        # (and the inspector shows the logic layer it belongs to, not a stale state).
        self.scene().clearSelection()
        if self.view.machine_id():
            self.view.document.select("machine", self.view.machine_id())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._connecting:
            self.view.show_rubber(self.mapToScene(self.output_point()), event.scenePos())
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._connecting:
            self._connecting = False
            self.view.finish_entry(event.scenePos())
            return
        super().mouseReleaseEvent(event)
        machine_id = self.view.machine_id()
        pos = [round(self.pos().x()), round(self.pos().y())]
        if machine_id and self.view.document.get(("machines", machine_id, "entry_pos")) != pos:
            self.view.document.set(("machines", machine_id, "entry_pos"), pos, text="move")


class EntryEdge(QGraphicsItem):
    """The arrow from Entry to the start state."""

    def __init__(self, view: "GraphView"):
        super().__init__()
        self.view = view
        self.setZValue(1)
        self._line = QLineF()

    def update_line(self) -> None:
        entry = self.view.entry_item
        machine = self.view.machine()
        target = self.view.state_items.get((machine or {}).get("entry"))
        if entry is None or target is None:
            self._line = QLineF()
        else:
            start = entry.mapToScene(entry.output_point())
            end = target.mapToScene(QPointF(0, STATE_H / 2))
            self._line = QLineF(start, end)
        self.prepareGeometryChange()
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(self._line.p1(), self._line.p2()).normalized().adjusted(-10, -10, 10, 10)

    def paint(self, p: QPainter, option, widget=None) -> None:
        if self._line.isNull():
            return
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(theme.color(theme.ACCENT, 0.8), 1.6))
        p.drawLine(self._line)
        angle = math.atan2(self._line.dy(), self._line.dx())
        tip = self._line.p2()
        wing = 8
        p.setBrush(theme.color(theme.ACCENT, 0.8))
        p.drawPolygon(QPolygonF([tip, tip - QPointF(math.cos(angle - 0.45) * wing, math.sin(angle - 0.45) * wing),
                                 tip - QPointF(math.cos(angle + 0.45) * wing, math.sin(angle + 0.45) * wing)]))


class TransitionItem(QGraphicsItem):
    def __init__(self, view: "GraphView", transition: Dict[str, Any]):
        super().__init__()
        self.view = view
        self.transition = transition
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setZValue(1)
        self._line = QLineF()
        self._hover = False
        self.live = None

    def update_line(self) -> None:
        source = self.view.state_items.get(self.transition["from"])
        target = self.view.state_items.get(self.transition["to"])
        if source is None or target is None:
            return
        self.prepareGeometryChange()
        a = source.sceneBoundingRect().center()
        b = target.sceneBoundingRect().center()
        line = QLineF(a, b)
        normal = line.normalVector().unitVector()
        offset = QPointF(normal.dx(), normal.dy()) * 12
        self._line = QLineF(self._clip(source, a + offset, b + offset), self._clip(target, b + offset, a + offset))

    @staticmethod
    def _clip(item: StateItem, inside: QPointF, outside: QPointF) -> QPointF:
        rect = item.sceneBoundingRect().adjusted(4, 4, -12, -4)
        line = QLineF(inside, outside)
        edges = [QLineF(rect.topLeft(), rect.topRight()), QLineF(rect.topRight(), rect.bottomRight()),
                 QLineF(rect.bottomRight(), rect.bottomLeft()), QLineF(rect.bottomLeft(), rect.topLeft())]
        for edge in edges:
            kind, point = line.intersects(edge)
            if kind == QLineF.BoundedIntersection:
                return point
        return inside

    def boundingRect(self) -> QRectF:
        return QRectF(self._line.p1(), self._line.p2()).normalized().adjusted(-14, -14, 14, 14).united(self._label_rect())

    def _label_rect(self) -> QRectF:
        text = self._label_text()
        if not text:
            return QRectF()
        metrics = QFontMetricsF(theme.font(7.5))
        width = metrics.horizontalAdvance(text) + 12
        mid = self._line.pointAt(0.5)
        # Beside the arrow, on the side the edge is offset to, so the two
        # directions of a pair of states never put their labels on each other.
        normal = self._line.normalVector().unitVector() if self._line.length() > 0 else QLineF(0, 0, 0, -1)
        side = QPointF(normal.dx(), normal.dy()) * 16
        center = mid + side
        return QRectF(center.x() - width / 2, center.y() - 9, width, 18)

    def _label_text(self) -> str:
        label = self.view.transition_label(self.transition)
        return label if len(label) <= 26 else label[:25] + "…"

    def shape(self) -> QPainterPath:
        path = QPainterPath(self._line.p1())
        path.lineTo(self._line.p2())
        stroker = QPainterPathStroker()
        stroker.setWidth(12)
        return stroker.createStroke(path)

    def paint(self, p: QPainter, option, widget=None) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        active = self.isSelected() or self.live is not None
        color = theme.color(theme.ACCENT if active else (theme.TEXT if self._hover else theme.MUTED))
        pen = QPen(color, 2.2 if active else 1.5)
        if self.live is not None:
            pen.setStyle(Qt.DashLine)
            pen.setDashOffset(-self.live * 20)
        p.setPen(pen)
        p.drawLine(self._line)
        mid = self._line.pointAt(0.5)
        angle = math.atan2(self._line.dy(), self._line.dx())
        size = 8
        head = QPolygonF([
            mid + QPointF(math.cos(angle) * size, math.sin(angle) * size),
            mid + QPointF(math.cos(angle + 2.5) * size, math.sin(angle + 2.5) * size),
            mid + QPointF(math.cos(angle - 2.5) * size, math.sin(angle - 2.5) * size),
        ])
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawPolygon(head)
        text = self._label_text()
        if text:
            rect = self._label_rect()
            p.setPen(QPen(color if active else theme.color(theme.BORDER_STRONG), 1))
            p.setBrush(theme.color("#181B22"))
            p.drawRoundedRect(rect, 9, 9)
            p.setPen(theme.color(theme.ACCENT if active else theme.MUTED))
            p.setFont(theme.font(7.5))
            p.drawText(rect, Qt.AlignCenter, text)
            self.setToolTip(self.view.transition_label(self.transition))

    def hoverEnterEvent(self, event) -> None:
        self._hover = True
        self.update()

    def hoverLeaveEvent(self, event) -> None:
        self._hover = False
        self.update()

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        self.view.select_transition(self.transition["id"])
        if event.button() == Qt.LeftButton:
            self.view.panel.transition_opened.emit()  # its timing opens in its own panel

    def contextMenuEvent(self, event) -> None:
        view, document = self.view, self.view.document
        machine_id = view.machine_id()
        view.select_transition(self.transition["id"])
        states = {s["id"]: s for s in (view.machine() or {}).get("states", [])}

        def name(state_id):
            return i18n.t("studio.any_state") if state_id == ANY_ID else (states.get(state_id, {}).get("name") or state_id)

        menu = QMenu()
        menus.title(menu, f"{name(self.transition['from'])} → {name(self.transition['to'])}")
        menus.item(menu, i18n.t("graph.preview_transition"), lambda: view.controller.preview_transition(
            machine_id, self.transition["id"]), "play", enabled=view.controller.mode == "logic")
        back = any(t["from"] == self.transition["to"] and t["to"] == self.transition["from"]
                   for t in (view.machine() or {}).get("transitions", []))
        menus.item(menu, i18n.t("graph.add_reverse"), lambda: ops.add_transition(
            document, machine_id, self.transition["to"], self.transition["from"]), "plus",
            enabled=not back and self.transition["from"] != ANY_ID)
        menu.addSeparator()
        menus.item(menu, i18n.t("studio.delete"), lambda: document.remove(
            ("machines", machine_id, "transitions"), self.transition["id"], text="delete transition"),
            "trash", "Del", danger=True)
        menus.popup(menu, event.screenPos())


class GraphView(QGraphicsView):
    def __init__(self, controller: StudioController, panel: "GraphPanel"):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self.panel = panel
        self.scene_ = QGraphicsScene(self)
        self.scene_.setSceneRect(-2000, -2000, 4000, 4000)
        self.setScene(self.scene_)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setBackgroundBrush(theme.color("#101116"))
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # No scrollbars: the middle button pans, the wheel zooms, the minimap jumps.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.state_items: Dict[str, StateItem] = {}
        self.edges: List[TransitionItem] = []
        self.entry_item: Optional[EntryItem] = None
        self.entry_edge: Optional[EntryEdge] = None
        self._rubber = None
        self._building = False
        self.auto_fit = True

    def machine_id(self) -> Optional[str]:
        return self.document.selected("machine")

    def machine(self) -> Optional[Dict[str, Any]]:
        mid = self.machine_id()
        return self.document.get(("machines", mid)) if mid else None

    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        super().drawBackground(p, rect)
        p.setPen(QPen(theme.color(theme.TEXT, 0.04), 1))
        step = 24
        left = int(rect.left()) - int(rect.left()) % step
        top = int(rect.top()) - int(rect.top()) % step
        for x in range(left, int(rect.right()), step):
            for y in range(top, int(rect.bottom()), step):
                p.drawPoint(x, y)
        machine = self.machine()
        if not machine:
            return
        groups: Dict[str, List[QRectF]] = {}
        for state in machine["states"]:
            if state.get("group"):
                x, y = state.get("pos", [0, 0])
                groups.setdefault(state["group"], []).append(QRectF(x, y, STATE_W, STATE_H))
        for name, rects in groups.items():
            box = rects[0]
            for r in rects[1:]:
                box = box.united(r)
            box = box.adjusted(-16, -30, 16, 16)
            p.setPen(QPen(theme.color(theme.ACCENT, 0.25), 1))
            p.setBrush(theme.color(theme.ACCENT, 0.04))
            p.drawRoundedRect(box, 12, 12)
            p.setPen(theme.color(theme.ACCENT, 0.7))
            p.setFont(theme.font(8.5, QFont.DemiBold))
            p.drawText(box.topLeft() + QPointF(12, 18), name)

    def rebuild(self) -> None:
        machine_changed = getattr(self, "_shown_machine", None) != self.machine_id()
        self._shown_machine = self.machine_id()
        self._building = True
        self.scene_.clear()
        self.state_items = {}
        self.edges = []
        self.entry_item = None
        self.entry_edge = None
        machine = self.machine()
        if machine:
            self.entry_item = EntryItem(self)
            entry_target = pj.find(machine["states"], machine.get("entry"))
            default = (entry_target or {}).get("pos", [0, 0])
            self.entry_item.setPos(*(machine.get("entry_pos") or [default[0] - 150, default[1] + (STATE_H - ENTRY_H) / 2]))
            self.scene_.addItem(self.entry_item)
            self.entry_edge = EntryEdge(self)
            self.scene_.addItem(self.entry_edge)
            any_item = StateItem(self, {"id": ANY_ID, "name": ""}, any_state=True)
            any_pos = machine.get("any_pos") or [-260, 0]
            any_item.setPos(*any_pos)
            self.scene_.addItem(any_item)
            self.state_items[ANY_ID] = any_item
            for state in machine["states"]:
                item = StateItem(self, state)
                item.setPos(*state.get("pos", [0, 0]))
                self.scene_.addItem(item)
                self.state_items[state["id"]] = item
                if self.document.selection.get("state") == state["id"] and self.document.focus == "state":
                    item.setSelected(True)
            for transition in machine["transitions"]:
                edge = TransitionItem(self, transition)
                self.scene_.addItem(edge)
                self.edges.append(edge)
                if self.document.selection.get("transition") == transition["id"] and self.document.focus == "transition":
                    edge.setSelected(True)
            self.update_edges()
            if machine_changed:
                QTimer.singleShot(0, self.panel.view_fit)
        self._building = False

    def sync_selection(self) -> None:
        """Mark the selected state or transition (the scene's own selection follows a click
        already; this covers selecting from the inspector, the menus or undo)."""
        doc = self.document
        state = doc.selection.get("state") if doc.focus == "state" else None
        transition = doc.selection.get("transition") if doc.focus == "transition" else None
        chosen = {sid for sid, item in self.state_items.items() if item.isSelected()}
        if state is None or state not in chosen:  # keep a box selection that already holds it
            for state_id, item in self.state_items.items():
                if item.isSelected() != (state_id == state):
                    item.setSelected(state_id == state)
        for edge in self.edges:
            wanted = edge.transition["id"] == transition
            if wanted != edge.isSelected():
                edge.setSelected(wanted)

    def update_edges(self) -> None:
        for edge in self.edges:
            edge.update_line()
        if self.entry_edge is not None:
            self.entry_edge.update_line()
        self.panel.minimap.refresh()

    def transition_label(self, transition: Dict[str, Any]) -> str:
        params = {p["id"]: p["name"] or p["id"] for p in self.document.doc["params"]}
        parts = []
        if transition.get("trigger"):
            parts.append("⚡" + params.get(transition["trigger"], "?"))
        for condition in transition.get("conditions", []):
            parts.append(f"{params.get(condition.get('param'), '?')}{condition.get('op')}{condition.get('value')}")
        mode = (transition.get("exit") or {}).get("mode")
        if mode and mode != "any":
            parts.append(i18n.t(f"studio.exit_{mode}"))
        return "  ".join(parts)

    def select_state(self, state_id: Optional[str]) -> None:
        if state_id is None:
            return
        self.document.select("state", state_id)

    def select_transition(self, transition_id: str) -> None:
        self.document.select("transition", transition_id)

    def save_position(self, item: StateItem) -> None:
        machine_id = self.machine_id()
        if machine_id is None:
            return
        pos = [round(item.pos().x()), round(item.pos().y())]
        if item.any_state:
            self.document.set(("machines", machine_id, "any_pos"), pos, text="move")
        elif self.document.get(("machines", machine_id, "states", item.state_id, "pos")) != pos:
            self.document.set(("machines", machine_id, "states", item.state_id, "pos"), pos, text="move state")

    def show_rubber(self, start: QPointF, end: QPointF) -> None:
        if self._rubber is None:
            self._rubber = self.scene_.addLine(QLineF(start, end), QPen(theme.color(theme.ACCENT), 1.5, Qt.DashLine))
        else:
            self._rubber.setLine(QLineF(start, end))

    def finish_connection(self, source: str, point: QPointF) -> None:
        if self._rubber is not None:
            self.scene_.removeItem(self._rubber)
            self._rubber = None
        target = next((sid for sid, item in self.state_items.items()
                       if sid != ANY_ID and item.sceneBoundingRect().contains(point)), None)
        machine_id = self.machine_id()
        if target and machine_id and target != source:
            ops.add_transition(self.document, machine_id, source, target)

    def finish_entry(self, point: QPointF) -> None:
        """Dropped Entry's arrow on a state: the layer starts there."""
        if self._rubber is not None:
            self.scene_.removeItem(self._rubber)
            self._rubber = None
        target = next((sid for sid, item in self.state_items.items()
                       if sid != ANY_ID and item.sceneBoundingRect().contains(point)), None)
        machine_id = self.machine_id()
        if target and machine_id:
            self.document.set(("machines", machine_id, "entry"), target, text="entry state")

    def rename_state(self, state_id: str) -> None:
        machine_id = self.machine_id()
        current = self.document.get(("machines", machine_id, "states", state_id, "name"), "")
        name = dialogs.prompt_text(self.window(), i18n.t("studio.rename"), current)
        if name:
            self.document.set(("machines", machine_id, "states", state_id, "name"), name, text="rename state")

    def open_clip(self, clip_id: str) -> None:
        self.document.select("clip", clip_id)
        self.controller.set_mode("animate")

    def contextMenuEvent(self, event) -> None:
        if self.itemAt(event.pos()) is not None:
            super().contextMenuEvent(event)
            return
        machine_id = self.machine_id()
        if machine_id is None:
            return
        point = self.mapToScene(event.pos())
        menu = QMenu(self)
        menus.item(menu, i18n.t("studio.add_empty_state"), lambda: ops.add_state(
            self.document, machine_id, (point.x(), point.y())), "plus")
        clips = menu.addMenu(icons.icon("play", theme.TEXT), i18n.t("studio.add_clip_state"))
        for clip in self.document.doc["clips"]:
            menus.item(clips, clip["name"] or clip["id"], lambda cid=clip["id"]: ops.add_state(
                self.document, machine_id, (point.x(), point.y()), clip=cid))
        clips.setEnabled(bool(self.document.doc["clips"]))
        menu.addSeparator()
        menus.item(menu, i18n.t("menu.select_all"), lambda: [item.setSelected(True) for item in self.state_items.values()],
                   shortcut="Ctrl+A", enabled=bool(self.state_items))
        menus.item(menu, i18n.t("studio.fit"), self.panel.view_fit, "fit", "F")
        menus.popup(menu, event.globalPos())

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.auto_fit = False  # the user took over the view
        self.scale(factor, factor)
        self.panel.minimap.refresh()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.panel.minimap.refresh()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.auto_fit:  # until the user zooms or pans, the graph follows the panel's size
            self.panel.view_fit()
        self.panel.minimap.place()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton:
            self.auto_fit = False
            self._pan = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            return
        super().mousePressEvent(event)
        if self.itemAt(event.pos()) is None and self.machine_id():
            self.document.select("machine", self.machine_id())

    def mouseMoveEvent(self, event) -> None:
        if getattr(self, "_pan", None) is not None:
            delta = event.position() - self._pan
            self._pan = event.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(delta.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(delta.y()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if getattr(self, "_pan", None) is not None and event.button() == Qt.MiddleButton:
            self._pan = None
            self.unsetCursor()
            return
        super().mouseReleaseEvent(event)

    def delete_selected(self) -> bool:
        """Delete the selected transition or state (Edit → Delete, the Delete key)."""
        machine_id = self.machine_id()
        if self.document.focus == "transition" and self.document.selection.get("transition"):
            self.document.remove(("machines", machine_id, "transitions"), self.document.selection["transition"], text="delete transition")
            return True
        if self.document.focus == "state" and self.document.selection.get("state"):
            ops.delete_state(self.document, machine_id, self.document.selection["state"])
            return True
        return False

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.delete_selected():
            return
        super().keyPressEvent(event)

    def live_update(self) -> None:
        machine_id = self.machine_id()
        info = (self.controller.debug.get("machines") or {}).get(machine_id) if self.controller.mode == "logic" else None
        for sid, item in self.state_items.items():
            progress = info["progress"] if info and info.get("state") == sid else None
            if progress != item.progress:
                item.progress = progress
                item.update()
        active = (info or {}).get("transition") or {}
        for edge in self.edges:
            live = active.get("progress") if active.get("id") == edge.transition["id"] else None
            if live != edge.live:
                edge.live = live
                edge.update()


class TransitionTimeline(QWidget):
    """Two clips overlapping like in a video editor: drag the exit time, the
    blend duration and the target offset; the curve shows the blend."""

    LANE_H = 30

    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self.setMinimumHeight(150)
        self._drag: Optional[str] = None
        self._merge = ""
        self.document.selection_changed.connect(self.update)
        self.document.changed.connect(lambda *_: self.update())

    def _data(self) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        machine_id = self.document.selected("machine")
        transition_id = self.document.selection.get("transition")
        machine = self.document.get(("machines", machine_id)) if machine_id else None
        transition = pj.find(machine["transitions"], transition_id) if machine and transition_id else None
        return (machine, transition) if transition else None

    def _clip_length(self, machine: Dict[str, Any], state_id: Any) -> float:
        state = pj.find(machine["states"], state_id)
        clip = pj.find(self.document.doc["clips"], state.get("clip")) if state else None
        return float(clip["duration"]) if clip else 600.0

    def _layout(self, machine, transition):
        start = self.controller.transition_times(transition, machine)
        source_len = self._clip_length(machine, transition["from"]) if transition["from"] != "*" else max(start, 400.0)
        duration = float(transition.get("duration", 0) or 0)
        offset = float(transition.get("offset", 0) or 0)
        target_len = self._clip_length(machine, transition["to"])
        span = max(source_len, start + duration + max(target_len - offset, 300.0)) * 1.1
        scale = (self.width() - self.LEFT - 20) / span if span else 1.0
        return start, source_len, duration, offset, target_len, scale

    LEFT = 120   # lane labels
    TOP = 22     # ruler

    def _x(self, t: float, scale: float) -> float:
        return self.LEFT + t * scale

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.color(theme.SURFACE))
        data = self._data()
        if data is None:
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(self.rect()), Qt.AlignCenter, i18n.t("studio.transition_editor_hint"))
            return
        machine, transition = data
        start, source_len, duration, offset, target_len, scale = self._layout(machine, transition)
        states = {s["id"]: s for s in machine["states"]}
        any_source = transition["from"] == "*"
        # ruler in milliseconds
        span = (self.width() - self.LEFT - 20) / scale if scale else 1000.0
        step = next(v for v in (50, 100, 200, 250, 500, 1000, 2000, 5000, 10000) if v * scale >= 60) if scale else 1000
        p.setFont(theme.font(7.5))
        t = 0
        while t <= span:
            x = self._x(t, scale)
            p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1))
            p.drawLine(QPointF(x, self.TOP - 6), QPointF(x, self.TOP))
            p.setPen(theme.color(theme.FAINT))
            p.drawText(QPointF(x + 3, self.TOP - 8), f"{t / 1000:g} s" if t >= 1000 else f"{t} {i18n.t('studio.unit_ms')}")
            t += step
        lane_a = QRectF(self._x(0, scale), self.TOP + 8, source_len * scale, self.LANE_H)
        lane_b = QRectF(self._x(start - offset, scale), lane_a.bottom() + 12, target_len * scale, self.LANE_H)
        p.setFont(theme.font(8))
        p.setPen(theme.color(theme.MUTED))
        p.drawText(QRectF(8, lane_a.top(), self.LEFT - 14, self.LANE_H), Qt.AlignVCenter | Qt.AlignRight, i18n.t("studio.tl_from"))
        p.drawText(QRectF(8, lane_b.top(), self.LEFT - 14, self.LANE_H), Qt.AlignVCenter | Qt.AlignRight, i18n.t("studio.tl_to"))
        for rect, state_id, color, dashed in ((lane_a, transition["from"], theme.SURFACE_3, any_source),
                                              (lane_b, transition["to"], "#26304A", False)):
            p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1, Qt.DashLine if dashed else Qt.SolidLine))
            p.setBrush(theme.color(color, 0.5 if dashed else 1.0))
            p.drawRoundedRect(rect, 6, 6)
            p.setPen(theme.color(theme.TEXT))
            p.setFont(theme.font(8.5, QFont.DemiBold))
            if state_id == "*":
                name = i18n.t("studio.tl_any_source")
            else:
                state = states.get(state_id, {})
                clip = pj.find(self.document.doc["clips"], state.get("clip"))
                name = (state.get("name") or state_id) + (f"  ·  {clip['name']} {int(clip['duration'])} {i18n.t('studio.unit_ms')}" if clip else "")
            p.drawText(rect.adjusted(8, 0, -8, 0), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, int(max(rect.width() - 16, 40))))
        # the blend: shaded, with its curve
        blend = QRectF(self._x(start, scale), lane_a.top(), max(duration * scale, 2), lane_b.bottom() - lane_a.top())
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color(theme.ACCENT, 0.12))
        p.drawRect(blend)
        if duration > 0:
            path = QPainterPath(QPointF(blend.left(), blend.bottom()))
            for i in range(1, 41):
                f = i / 40
                path.lineTo(QPointF(blend.left() + f * blend.width(), blend.bottom() - easing.ease(transition.get("curve"), f) * blend.height()))
            p.setPen(QPen(theme.color(theme.ACCENT), 2))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        # handles with labels: when to leave, blend end, where the target clip starts
        exit_mode = (transition.get("exit") or {}).get("mode", "any")
        draggable_exit = exit_mode in ("time", "any")
        handles = [
            (blend.left(), {"end": i18n.t("studio.tl_exit_end"), "marker": i18n.t("studio.tl_exit_marker"),
                            "time": i18n.t("studio.tl_exit_time")}.get(exit_mode, i18n.t("studio.tl_exit_any")), draggable_exit),
            (blend.right(), i18n.t("studio.tl_blend", ms=int(duration)), True),
        ]
        for x, label, active in handles:
            p.setPen(QPen(theme.color(theme.ACCENT if active else theme.MUTED), 1.5, Qt.SolidLine if active else Qt.DashLine))
            p.drawLine(QPointF(x, self.TOP + 2), QPointF(x, blend.bottom() + 6))
            p.setBrush(theme.color(theme.ACCENT if active else theme.MUTED))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x, self.TOP + 2), 4, 4)
        p.setFont(theme.font(7.5))
        p.setPen(theme.color(theme.ACCENT))
        p.drawText(QPointF(blend.left() + 6, lane_b.bottom() + 16), handles[0][1])
        p.drawText(QPointF(max(blend.right() + 6, blend.left() + 140), lane_b.bottom() + 16), handles[1][1])
        if offset:
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QPointF(lane_b.left() + 6, lane_b.top() - 3), i18n.t("studio.tl_offset", ms=int(offset)))
        p.setPen(theme.color(theme.FAINT))
        p.drawText(QRectF(8, self.height() - 18, self.width() - 16, 16), Qt.AlignLeft | Qt.AlignVCenter, i18n.t("studio.tl_hint"))

    def mousePressEvent(self, event) -> None:
        data = self._data()
        if data is None:
            return
        machine, transition = data
        start, source_len, duration, offset, target_len, scale = self._layout(machine, transition)
        x = event.position().x()
        exit_x = self._x(start, scale)
        end_x = exit_x + duration * scale
        b_start = self._x(start - offset, scale)
        self._merge = f"tr-{self.document.undo_stack.index()}"
        if abs(x - end_x) < 8:
            self._drag = "duration"
        elif abs(x - exit_x) < 8 and (transition.get("exit") or {}).get("mode") in ("time", "any"):
            self._drag = "exit"
        elif event.position().y() > self.TOP + 8 + self.LANE_H + 6 and x > b_start:
            self._drag = "offset"
            self._anchor = (x, offset)

    def mouseMoveEvent(self, event) -> None:
        data = self._data()
        if data is None or self._drag is None:
            return
        machine, transition = data
        start, source_len, duration, offset, target_len, scale = self._layout(machine, transition)
        base = ("machines", machine["id"], "transitions", transition["id"])
        x = event.position().x()
        if self._drag == "duration":
            value = max(0, round(((x - self.LEFT) / scale - start) / 10) * 10)
            self.document.set((*base, "duration"), value, merge=self._merge)
        elif self._drag == "exit":
            value = max(0, round(((x - self.LEFT) / scale) / 10) * 10)
            exit_spec = dict(transition.get("exit") or {})
            exit_spec.update(mode="time", time=value)
            self.document.set((*base, "exit"), exit_spec, merge=self._merge)
        elif self._drag == "offset":
            anchor_x, anchor_offset = self._anchor
            value = max(0, round((anchor_offset - (x - anchor_x) / scale) / 10) * 10)
            self.document.set((*base, "offset"), value, merge=self._merge)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None


class MiniMap(QWidget):
    """The whole graph, small, in the view's corner; the frame is what the view
    shows. Click or drag on it to move the view."""

    W, H = 160, 100

    def __init__(self, view: "GraphView"):
        super().__init__(view)
        self.view = view
        self.setFixedSize(self.W, self.H)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(i18n.t("graph.minimap_tip"))

    def place(self) -> None:
        self.move(self.view.width() - self.W - 12, self.view.height() - self.H - 12)
        self.raise_()
        self.refresh()

    def refresh(self) -> None:
        """Only there when the graph does not fit in the view (then it is the way around)."""
        box = self.view.scene_.itemsBoundingRect()
        visible = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        self.setVisible(box.isValid() and not visible.contains(box))
        self.update()

    def _bounds(self) -> QRectF:
        box = self.view.scene_.itemsBoundingRect()
        visible = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        return box.united(visible).adjusted(-40, -40, 40, 40) if box.isValid() else visible

    def _transform(self):
        bounds = self._bounds()
        scale = min((self.W - 8) / max(bounds.width(), 1), (self.H - 8) / max(bounds.height(), 1))
        ox = 4 + (self.W - 8 - bounds.width() * scale) / 2 - bounds.left() * scale
        oy = 4 + (self.H - 8 - bounds.height() * scale) / 2 - bounds.top() * scale
        return scale, ox, oy

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1))
        p.setBrush(theme.color("#0B0C10", 0.92))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        scale, ox, oy = self._transform()
        p.setPen(Qt.NoPen)
        for sid, item in self.view.state_items.items():
            r = item.sceneBoundingRect()
            p.setBrush(theme.color(theme.ACCENT if item.isSelected() else theme.MUTED, 0.85 if sid != ANY_ID else 0.4))
            p.drawRoundedRect(QRectF(ox + r.left() * scale, oy + r.top() * scale, max(r.width() * scale, 3),
                                     max(r.height() * scale, 2)), 1.5, 1.5)
        visible = self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(theme.color(theme.TEXT, 0.7), 1))
        p.drawRect(QRectF(ox + visible.left() * scale, oy + visible.top() * scale, visible.width() * scale, visible.height() * scale))

    def _go(self, point) -> None:
        scale, ox, oy = self._transform()
        self.view.centerOn((point.x() - ox) / scale, (point.y() - oy) / scale)
        self.update()

    def mousePressEvent(self, event) -> None:
        self._go(event.position())

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.LeftButton:
            self._go(event.position())


class GraphPanel(QWidget):
    # A click on a transition's arrow: the window shows the "Transition" panel (a floating
    # window by default, closed with its ×, or docked for good by the user).
    transition_opened = Signal()

    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        # Left: the logic layers (Unity's Layers panel); right: the graph of the chosen one.
        body = QHBoxLayout()
        body.setSpacing(6)
        side = QVBoxLayout()
        side.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(2)
        caption = QLabel(i18n.t("graph.layers"))
        caption.setObjectName("dockTitleText")
        head.addWidget(caption, 1)
        head.addWidget(tool_button("plus", i18n.t("studio.add_machine"), self._add_machine))
        head.addWidget(tool_button("trash", i18n.t("studio.delete"), self._delete_machine))
        side.addLayout(head)
        self.machine_list = QListWidget()
        self.machine_list.setObjectName("machineList")
        self.machine_list.setMinimumWidth(110)  # narrower in a narrow panel, never wider than this
        self.machine_list.setMaximumWidth(170)
        self.machine_list.currentItemChanged.connect(self._machine_picked)
        self.machine_list.itemDoubleClicked.connect(self._rename_machine)
        self.machine_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.machine_list.customContextMenuRequested.connect(self._machine_menu)
        self.machine_list.setToolTip(i18n.t("graph.layers_tip"))
        side.addWidget(self.machine_list, 1)
        body.addLayout(side)
        right = QVBoxLayout()
        right.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        add_state = ElidedButton()
        add_state.setIcon(icons.icon("plus", theme.TEXT))
        add_state.set_full_text(i18n.t("studio.add_state"))
        add_state.clicked.connect(self._add_state)
        bar.addWidget(add_state, 1)
        self.preview_button = ElidedButton()
        self.preview_button.setIcon(icons.icon("play", theme.TEXT))
        self.preview_button.set_full_text(i18n.t("studio.preview_transition"))
        self.preview_button.setCheckable(True)
        self.preview_button.toggled.connect(self._toggle_preview)
        bar.addWidget(self.preview_button, 1)
        bar.addStretch(2)
        bar.addWidget(tool_button("fit", i18n.t("studio.fit") + " (F)", self.view_fit))
        right.addLayout(bar)
        self.view = GraphView(controller, self)
        right.addWidget(self.view, 1)
        # Lives in the window's "Transition" panel, not here: the graph keeps its size.
        self.transition_timeline = TransitionTimeline(controller)
        body.addLayout(right, 1)
        layout.addLayout(body, 1)
        self.minimap = MiniMap(self.view)
        self._signature = None
        self.document.changed.connect(self._on_change)
        self.document.selection_changed.connect(self._on_selection)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.view.live_update)
        self._timer.start(50)
        self._refresh_machines()
        self.view.setStatusTip(i18n.t("studio.graph_hint"))  # F (View → Fit) fits the graph while it has the focus

    def _on_change(self, paths) -> None:
        if any(p and p[0] in ("machines", "clips", "params") for p in paths):
            self._refresh_machines()

    def view_fit(self) -> None:
        """Everything in view: shrink as far as needed (down to half size), never enlarge."""
        bounds = self.view.scene_.itemsBoundingRect().adjusted(-40, -40, 40, 40)
        if bounds.isValid():
            self.view.fitInView(bounds, Qt.KeepAspectRatio)
            scale = self.view.transform().m11()
            if scale > 1.0 or scale < 0.5:
                scale = min(max(scale, 0.5), 1.0)
                self.view.resetTransform()
                self.view.scale(scale, scale)
            self.view.centerOn(bounds.center())
        self.minimap.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.view.auto_fit = True
        QTimer.singleShot(0, self.view_fit)  # the graph opens with everything in view

    def _on_selection(self) -> None:
        self._refresh_machines()
        if self.document.focus != "transition" and self.preview_button.isChecked():
            self.preview_button.setChecked(False)

    def _refresh_machines(self) -> None:
        machines = self.document.doc["machines"]
        selected = self.document.selected("machine")
        if selected is None and machines:
            self.document.selection["machine"] = machines[0]["id"]
            selected = machines[0]["id"]
        self.machine_list.blockSignals(True)
        self.machine_list.clear()
        for machine in machines:
            mode = i18n.t(f"studio.mode_{machine.get('mode', 'override')}")
            item = QListWidgetItem(machine["name"] or machine["id"])
            item.setData(Qt.UserRole, machine["id"])
            item.setToolTip(mode)
            self.machine_list.addItem(item)
            if machine["id"] == selected:
                self.machine_list.setCurrentItem(item)
        self.machine_list.blockSignals(False)
        machine = self.document.get(("machines", selected)) if selected else None
        # Rebuilt only when what is drawn changes. A new selection just re-marks the items:
        # rebuilding would delete the item under the mouse in the middle of a click, so
        # the first press on another state would select it but never drag it.
        signature = (selected, repr(machine), repr([(c["id"], c["name"]) for c in self.document.doc["clips"]]))
        if signature != self._signature:
            self._signature = signature
            self.view.rebuild()
        else:
            self.view.sync_selection()

    def _machine_picked(self, item, _previous=None) -> None:
        if item is not None:
            self.document.select("machine", item.data(Qt.UserRole))

    def _rename_machine(self, item) -> None:
        machine_id = item.data(Qt.UserRole)
        name = dialogs.prompt_text(self.window(), i18n.t("studio.rename"), item.text())
        if name:
            self.document.set(("machines", machine_id, "name"), name, text="rename")

    def _machine_menu(self, point) -> None:
        item = self.machine_list.itemAt(point)
        menu = QMenu(self)
        if item is not None:
            self.machine_list.setCurrentItem(item)
            menus.title(menu, item.text())
            menus.item(menu, i18n.t("studio.rename") + "…", lambda: self._rename_machine(item), "edit")
            menus.item(menu, i18n.t("studio.add_empty_state"), self._add_state, "plus")
            menu.addSeparator()
            menus.item(menu, i18n.t("studio.delete"), self._delete_machine, "trash", danger=True)
            menu.addSeparator()
        menus.item(menu, i18n.t("graph.add_layer"), self._add_machine, "plus")
        menus.popup(menu, self.machine_list.viewport().mapToGlobal(point))

    def _add_machine(self) -> None:
        name = dialogs.prompt_text(self.window(), i18n.t("studio.machine_name"), i18n.t("studio.new_machine"))
        if name:
            ops.add_machine(self.document, name)

    def _delete_machine(self) -> None:
        machine = self.document.get(("machines", self.document.selected("machine"))) if self.document.selected("machine") else None
        if machine and dialogs.confirm(self.window(), i18n.t("studio.delete_machine_title"),
                                       i18n.t("studio.delete_machine_text", name=machine["name"]), i18n.t("common.delete"), danger=True):
            self.document.remove(("machines",), machine["id"], text="delete layer")
            self.document.select("machine", None)

    def _add_state(self) -> None:
        machine_id = self.document.selected("machine")
        if machine_id is None:
            machine_id = ops.add_machine(self.document, i18n.t("studio.new_machine"))
        center = self.view.mapToScene(self.view.viewport().rect().center())
        ops.add_state(self.document, machine_id, (center.x() - STATE_W / 2, center.y() - STATE_H / 2))

    def _toggle_preview(self, on: bool) -> None:
        if on and self.document.focus == "transition":
            self.controller.preview_transition(self.document.selected("machine"), self.document.selection.get("transition"))
        else:
            self.controller.preview_transition(None, None)
            if self.preview_button.isChecked():
                self.preview_button.setChecked(False)
