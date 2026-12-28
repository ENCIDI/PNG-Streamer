"""The graphics items of the event board: nodes, wires and frames."""
import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsPathItem
from app.modules.events import canvas, nodes
from app.ui import i18n, theme
from app.ui.widgets import dialogs
from app.ui.studio.events_model import (
    CATEGORY_COLORS,
    HANDLE_REACH,
    HEAD_H,
    MIN_FRAME,
    NODE_W,
    PORT_NAMES,
    PORT_R,
    PROBLEM_TEXTS,
    RESIZE_CURSORS,
    ROW_H,
    TYPE_COLORS,
    _summary,
    node_title,
)

if TYPE_CHECKING:
    from app.ui.studio.events_board import BoardView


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
