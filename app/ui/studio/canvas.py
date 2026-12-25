"""The Studio canvas: draws the avatar and lets you move, rotate, scale, set
pivots and sculpt mesh shapes directly."""
import copy
import math
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.studio import math2d, mesh as meshes, project as pj
from app.ui import theme
from app.ui.studio.controller import StudioController
from app.ui.studio.render import AssetCache, paint_items

ASSET_MIME = "application/x-pngstreamer-asset"


def ops_ancestors(doc: Dict[str, Any], node_id: str) -> List[str]:
    result = []
    node = pj.find(doc["nodes"], node_id)
    while node is not None and node.get("parent"):
        result.append(node["parent"])
        node = pj.find(doc["nodes"], node["parent"])
    return result

HANDLE = 7.0
RULER = 18
ROTATE_ZONE = 22
CHECKER = 8


def _to_q(m) -> QTransform:
    a, b, c, d, e, f = m
    return QTransform(a, b, c, d, e, f)


ARROW_STEPS = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
SCALE_CURSORS = {0: Qt.SizeFDiagCursor, 2: Qt.SizeFDiagCursor, 1: Qt.SizeBDiagCursor, 3: Qt.SizeBDiagCursor,
                 4: Qt.SizeVerCursor, 6: Qt.SizeVerCursor}
TOOLS = ("select", "rotate", "scale", "pivot", "mesh", "hand", "zoom")
EDIT_TOOLS = ("select", "rotate", "scale", "pivot", "mesh")


def _nudge_amount(event) -> int:
    return 10 if event.modifiers() & Qt.ShiftModifier else 1


class StudioCanvas(QWidget):
    status = Signal(str)
    cursor_moved = Signal(float, float)
    cursor_left = Signal()
    zoom_changed = Signal(float)
    context_menu = Signal(object, object)
    mesh_menu = Signal(object, object)
    ruler_menu = Signal(object)

    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self.cache = AssetCache()
        self.cache.set_project(self.document.avatar_id, self.document.doc)
        self._images: Dict[str, QImage] = {}
        self.zoom = 1.0
        self.offset = QPointF(0, 0)
        self._fitted = False
        self.auto_fit = True
        self.tool = "select"
        self.brush = 60.0
        self.mesh_mode = "points"
        self.mesh_density = 6
        self.snap = True
        self.onion = False
        self.editable = True
        self.rulers = True
        self._checker = None
        self._mouse: Optional[QPointF] = None
        self._guides: List[Tuple[str, float]] = []
        from app.ui.studio.mesh_edit import MeshEditor

        self.mesh = MeshEditor(self)
        self._drag: Optional[Dict[str, Any]] = None
        self._space = False
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(320, 240)
        controller.frame_changed.connect(self.update)
        self.document.changed.connect(self._on_doc_changed)
        self.document.selection_changed.connect(self.update)

    def _on_doc_changed(self, paths) -> None:
        if any(p and p[0] == "assets" for p in paths):
            self.cache.set_project(self.document.avatar_id, self.document.doc)
            self._images.clear()

    def view(self) -> QTransform:
        return QTransform(self.zoom, 0, 0, self.zoom, self.offset.x(), self.offset.y())

    def fit(self) -> None:
        self.auto_fit = True
        canvas = self.document.doc["canvas"]
        margin = 40
        inset = RULER if self.rulers else 0
        w, h = max(self.width() - inset - margin * 2, 50), max(self.height() - inset - margin * 2, 50)
        self.zoom = min(w / canvas["w"], h / canvas["h"])
        self.offset = QPointF(inset + (self.width() - inset - canvas["w"] * self.zoom) / 2,
                              inset + (self.height() - inset - canvas["h"] * self.zoom) / 2)
        self.zoom_changed.emit(self.zoom)
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._fitted or self.auto_fit:
            self._fitted = True
            self.fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.auto_fit:
            self.fit()

    def to_canvas(self, point: QPointF) -> Tuple[float, float]:
        return ((point.x() - self.offset.x()) / self.zoom, (point.y() - self.offset.y()) / self.zoom)

    def to_widget(self, x: float, y: float) -> QPointF:
        return QPointF(x * self.zoom + self.offset.x(), y * self.zoom + self.offset.y())

    def _frame(self) -> Optional[Dict[str, Any]]:
        return self.controller.frame

    def _item(self, node_id: str) -> Optional[Dict[str, Any]]:
        frame = self._frame()
        if not frame:
            return None
        found = [i for i in frame["items"] if i["node"] == node_id]
        return found[-1] if found else None

    def _world(self, node_id: str):
        frame = self._frame()
        return frame["world"].get(node_id) if frame else None

    def _node_frame(self, node_id: str):
        frame = self._frame()
        return frame["frames"].get(node_id) if frame else None

    def _size(self, node: Dict[str, Any]) -> Tuple[float, float]:
        asset = pj.find(self.document.doc["assets"], node.get("sprite")) if node.get("sprite") else None
        return (float(asset["w"]), float(asset["h"])) if asset else (0.0, 0.0)

    def _image(self, asset_id: str) -> Optional[QImage]:
        image = self._images.get(asset_id)
        if image is None:
            pm = self.cache.pixmap(asset_id)
            if pm is None:
                return None
            image = pm.toImage()
            self._images[asset_id] = image
        return image

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), theme.color("#0A0B0E"))
        canvas = self.document.doc["canvas"]
        view = self.view()
        area = view.mapRect(QRectF(0, 0, canvas["w"], canvas["h"]))
        self._paint_checker(p, area)
        frame = self._frame()
        self._paint_onion(p, view)
        if frame:
            paint_items(p, frame["items"], self.cache, view)
        p.setPen(QPen(theme.color(theme.ACCENT, 0.5), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(area)
        p.setPen(theme.color(theme.FAINT))
        p.setFont(theme.font(8))
        p.drawText(area.topLeft() + QPointF(0, -6), f"OBS  {canvas['w']}×{canvas['h']}")
        node_id = self.document.selected("node") if self.editable else None
        others = [n for n in self.document.selected_nodes() if n != node_id] if self.editable else []
        if frame and (others or (node_id and len(self.document.selected_nodes()) > 1)):
            p.setPen(QPen(theme.color(theme.ACCENT, 0.9), 1.4, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            for nid in self.document.selected_nodes():
                node = pj.find(self.document.doc["nodes"], nid)
                outline = self._outline(node) if node else None
                if outline is not None:
                    p.drawPolygon(outline)
            node_id = None if self.tool != "mesh" else node_id
        if self._drag is not None and self._drag.get("kind") == "marquee":
            p.setPen(QPen(theme.color(theme.ACCENT, 0.9), 1, Qt.DashLine))
            p.setBrush(theme.color(theme.ACCENT, 0.08))
            p.drawRect(QRectF(self._drag["start"], self._drag["now"]).normalized())
        if not self.document.doc["nodes"]:
            self._paint_empty(p, area)
        if self.tool == "mesh" and self.mesh.drawing is not None:
            self.mesh.paint(p)
        elif node_id and frame:
            if self.tool == "mesh":
                self._paint_mesh(p, node_id)
            else:
                self._paint_gizmo(p, node_id)
        self._paint_shape_badge(p)
        self._paint_guides(p, area)
        self._paint_rulers(p)
        self._paint_zoom(p)
        if self.controller.mode == "animate" and self.controller.auto_key:
            p.setPen(QPen(theme.color(theme.DANGER, 0.8), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))

    def _tr(self, key: str, **kwargs) -> str:
        from app.ui import i18n

        return i18n.t(key, **kwargs)

    def _paint_empty(self, p: QPainter, area: QRectF) -> None:
        """An empty scene says what to do first."""
        p.setPen(QPen(theme.color(theme.ACCENT, 0.5), 1.5, Qt.DashLine))
        p.setBrush(theme.color(theme.ACCENT, 0.03))
        box = area.adjusted(24, 24, -24, -24)
        p.drawRoundedRect(box, 14, 14)
        p.setPen(theme.color(theme.TEXT))
        p.setFont(theme.font(13))
        p.drawText(box.adjusted(20, 0, -20, -30), Qt.AlignCenter | Qt.TextWordWrap, self._tr("studio.empty_canvas_title"))
        p.setPen(theme.color(theme.MUTED))
        p.setFont(theme.font(9.5))
        p.drawText(box.adjusted(20, 50, -20, 0), Qt.AlignCenter | Qt.TextWordWrap, self._tr("studio.empty_canvas_text"))

    def set_editable(self, editable: bool) -> None:
        self.editable = editable
        self._drag = None
        self._guides = []
        if not editable and self.tool in EDIT_TOOLS:
            self.tool = "select"
        self._update_cursor()
        self.update()

    def dragEnterEvent(self, event) -> None:
        if not self.editable:
            return
        if self._dropped_files(event.mimeData()) or event.mimeData().hasFormat(ASSET_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction()

    @staticmethod
    def _dropped_files(mime) -> List[str]:
        if not mime.hasUrls():
            return []
        return [u.toLocalFile() for u in mime.urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(tuple(pj.ASSET_SUFFIXES))]

    def dropEvent(self, event) -> None:
        from pathlib import Path

        from app.ui.studio import edit_ops as ops

        x, y = self.to_canvas(event.position())
        mime = event.mimeData()
        added_ids: List[str] = []
        with self.document.edit("add layers"):
            if mime.hasFormat(ASSET_MIME):
                added_ids.append(bytes(mime.data(ASSET_MIME)).decode("utf-8"))
            files = self._dropped_files(mime)
            if files:
                temp = {"assets": list(self.document.doc["assets"]), "nodes": [], "params": [], "clips": [],
                        "machines": [], "sequences": [], "modifiers": []}
                for file in files:
                    try:
                        added_ids.append(pj.add_asset(self.document.avatar_id, temp, Path(file))["id"])
                    except (OSError, ValueError):
                        continue
                self.document.set(("assets",), temp["assets"], text="import images")
            parent = self.document.selected("node")
            parent_node = pj.find(self.document.doc["nodes"], parent) if parent else None
            parent = parent if parent_node is not None and not parent_node["sprite"] else None
            created = []
            for index, asset_id in enumerate(added_ids):
                created.append(ops.add_node(self.document, asset_id, parent=parent, at=(x + index * 20, y + index * 20)))
        if created:
            self.document.select_nodes(created)
        event.acceptProposedAction()

    def _paint_checker(self, p: QPainter, area: QRectF) -> None:
        """Transparency is a checkerboard, as in every image editor: OBS shows the
        avatar on a see-through background, so empty pixels must look empty."""
        if self._checker is None:
            from PySide6.QtGui import QPixmap

            tile = QPixmap(CHECKER * 2, CHECKER * 2)
            tile.fill(theme.color("#2A2D35"))
            painter = QPainter(tile)
            dark = theme.color("#1F2228")
            painter.fillRect(0, 0, CHECKER, CHECKER, dark)
            painter.fillRect(CHECKER, CHECKER, CHECKER, CHECKER, dark)
            painter.end()
            self._checker = tile
        p.save()
        p.setClipRect(area)
        p.setBrushOrigin(area.topLeft())
        p.fillRect(area, self._checker)
        p.restore()

    def _paint_rulers(self, p: QPainter) -> None:
        """Rulers in canvas pixels along the top and left, with the cursor marked."""
        if not self.rulers:
            return
        band = theme.color("#121318")
        p.fillRect(QRectF(0, 0, self.width(), RULER), band)
        p.fillRect(QRectF(0, 0, RULER, self.height()), band)
        p.setPen(QPen(theme.color(theme.BORDER), 1))
        p.drawLine(QPointF(0, RULER - 0.5), QPointF(self.width(), RULER - 0.5))
        p.drawLine(QPointF(RULER - 0.5, 0), QPointF(RULER - 0.5, self.height()))
        step = next((s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000) if s * self.zoom >= 60), 5000)
        minor = step / (5 if step % 5 == 0 else 2)
        p.setFont(theme.font(7))
        for horizontal in (True, False):
            length = self.width() if horizontal else self.height()
            origin = self.offset.x() if horizontal else self.offset.y()
            first = math.floor((RULER - origin) / self.zoom / minor) * minor
            value = first
            while True:
                pos = origin + value * self.zoom
                if pos > length:
                    break
                if pos >= RULER:
                    is_major = abs(value / step - round(value / step)) < 1e-6
                    size = 7 if is_major else 3
                    p.setPen(QPen(theme.color(theme.MUTED if is_major else theme.FAINT), 1))
                    if horizontal:
                        p.drawLine(QPointF(pos, RULER - size), QPointF(pos, RULER))
                    else:
                        p.drawLine(QPointF(RULER - size, pos), QPointF(RULER, pos))
                    if is_major:
                        text = f"{value:g}"
                        p.setPen(theme.color(theme.MUTED))
                        if horizontal:
                            p.drawText(QPointF(pos + 2, RULER - 8), text)
                        else:
                            p.save()
                            p.translate(RULER - 8, pos - 2)
                            p.rotate(-90)
                            p.drawText(QPointF(0, 0), text)
                            p.restore()
                value += minor
        if self._mouse is not None:
            p.setPen(QPen(theme.color(theme.ACCENT), 1))
            p.drawLine(QPointF(self._mouse.x(), 0), QPointF(self._mouse.x(), RULER))
            p.drawLine(QPointF(0, self._mouse.y()), QPointF(RULER, self._mouse.y()))
        p.fillRect(QRectF(0, 0, RULER, RULER), band)

    def _paint_grid(self, p: QPainter, area: QRectF) -> None:
        step = 100 * self.zoom
        if step < 12:
            return
        p.setPen(QPen(theme.color(theme.TEXT, 0.035), 1))
        x = area.left() + step
        while x < area.right():
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            x += step
        y = area.top() + step
        while y < area.bottom():
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
            y += step

    def _outline(self, node: Dict[str, Any]) -> Optional[QPolygonF]:
        world = self._world(node["id"])
        if world is None:
            return None
        w, h = self._size(node)
        if not w:
            return None
        transform = _to_q(world) * self.view()
        return transform.map(QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(w, h), QPointF(0, h)]))

    def _pivot_point(self, node_id: str) -> Optional[QPointF]:
        frame = self._node_frame(node_id)
        if frame is None:
            return None
        x, y = math2d.apply(frame, 0, 0)
        return self.to_widget(x, y)

    @staticmethod
    def _handles(outline: QPolygonF) -> List[QPointF]:
        """Corners 0..3 (clockwise from top-left) and edge middles 4..7 (top, right, bottom, left)."""
        corners = [outline[i] for i in range(4)]
        middles = [(corners[i] + corners[(i + 1) % 4]) / 2 for i in range(4)]
        return corners + middles

    def _paint_gizmo(self, p: QPainter, node_id: str) -> None:
        node = pj.find(self.document.doc["nodes"], node_id)
        if node is None:
            return
        p.setRenderHint(QPainter.Antialiasing)
        outline = self._outline(node)
        accent = theme.color(theme.ACCENT)
        if outline is not None:
            p.setPen(QPen(accent, 1.2))
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(outline)
            p.setBrush(theme.color(theme.BG))
            for handle in self._handles(outline):
                p.drawRect(QRectF(handle.x() - HANDLE / 2, handle.y() - HANDLE / 2, HANDLE, HANDLE))
        pivot = self._pivot_point(node_id)
        if pivot is not None and self.controller.mode == "rig":
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(theme.color(theme.TEXT), 1.5))
            p.drawEllipse(pivot, 6, 6)
            p.drawLine(pivot + QPointF(-10, 0), pivot + QPointF(10, 0))
            p.drawLine(pivot + QPointF(0, -10), pivot + QPointF(0, 10))

    def _mesh_points(self, node_id: str) -> Optional[List[QPointF]]:
        item = self._item(node_id)
        world = self._world(node_id)
        if item is None or world is None or not item.get("mesh"):
            return None
        transform = _to_q(world) * self.view()
        pts = item["mesh"]["pts"]
        return [transform.map(QPointF(pts[i], pts[i + 1])) for i in range(0, len(pts), 2)]

    def _paint_mesh(self, p: QPainter, node_id: str) -> None:
        node = pj.find(self.document.doc["nodes"], node_id)
        if node is None or not node.get("mesh"):
            return
        self.mesh.paint(p)
        if self.mesh_mode == "brush" and self.underMouse():
            cursor = self.mapFromGlobal(self.cursor().pos())
            world = self._world(node_id)
            if world is not None:
                radius = self.brush * math.hypot(world[0], world[1]) * self.zoom
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(theme.color(theme.TEXT, 0.35), 1, Qt.DashLine))
                p.drawEllipse(QPointF(cursor), radius, radius)

    def mesh_changed(self) -> None:
        """Tell the tool options bar (softness, brush size) to refresh."""
        callback = getattr(self, "on_mesh_options", None)
        if callback is not None:
            callback()

    def _paint_shape_badge(self, p: QPainter) -> None:
        """While a shape is sculpted it is shown at full strength - say so, so it is
        not taken for the picture at rest (there the shape is off)."""
        preview = self.controller.preview_shape if self.controller.mode == "rig" else None
        if not preview:
            return
        text = self._tr("mesh.preview_badge", name=preview[1])
        p.setFont(theme.font(9))
        metrics = p.fontMetrics()
        box = QRectF(0, 0, metrics.horizontalAdvance(text) + 20, metrics.height() + 10)
        inset = RULER if self.rulers else 0
        box.moveTopLeft(QPointF(inset + 10, inset + 10))
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color(theme.WARNING, 0.9))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(theme.color(theme.BG))
        p.drawText(box, Qt.AlignCenter, text)

    def node_at(self, point: QPointF) -> Optional[str]:
        frame = self._frame()
        if not frame:
            return None
        cx, cy = self.to_canvas(point)
        for item in reversed(frame["items"]):
            node = pj.find(self.document.doc["nodes"], item["node"])
            if node is None or node.get("locked"):
                continue
            ix, iy = math2d.apply(math2d.invert(tuple(item["m"])), cx, cy)
            if not (0 <= ix < item["w"] and 0 <= iy < item["h"]):
                continue
            image = self._image(item["asset"])
            if image is None:
                return item["node"]
            sx = image.width() / item["w"]
            sy = image.height() / item["h"]
            if image.pixelColor(int(ix * sx), int(iy * sy)).alpha() > 16:
                return item["node"]
        return None

    def _hit_handle(self, point: QPointF, node_id: str) -> Optional[Tuple[str, Any]]:
        """("scale", 0..7) on a handle, ("pivot", None) on the cross, ("rotate", None)
        just outside a corner — the way Photoshop's free transform works."""
        node = pj.find(self.document.doc["nodes"], node_id)
        outline = self._outline(node) if node else None
        if outline is not None:
            for index, handle in enumerate(self._handles(outline)):
                if abs(handle.x() - point.x()) <= HANDLE + 2 and abs(handle.y() - point.y()) <= HANDLE + 2:
                    return ("scale", index)
        pivot = self._pivot_point(node_id)
        if pivot is not None and self.controller.mode == "rig" and (pivot - point).manhattanLength() < 10:
            return ("pivot", None)
        if outline is None:
            return None
        if not outline.containsPoint(point, Qt.OddEvenFill):
            for index in range(4):
                corner = outline[index]
                if math.hypot(corner.x() - point.x(), corner.y() - point.y()) <= ROTATE_ZONE:
                    return ("rotate", None)
        return None

    def wheelEvent(self, event) -> None:
        if event.angleDelta().y() == 0:
            event.accept()
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        if self.tool == "mesh" and event.modifiers() & Qt.AltModifier:
            if self.mesh_mode == "brush":
                self.brush = max(5.0, min(self.brush * factor, 2000.0))
            elif self.mesh.softness == 0 and factor > 1:
                self.mesh.softness = 20.0
            else:
                softness = self.mesh.softness * factor
                self.mesh.softness = 0.0 if softness < 10 else min(softness, 2000.0)
            self.mesh_changed()
            self.update()
            return
        self.zoom_at(event.position(), self.zoom * factor)

    def zoom_at(self, anchor: QPointF, zoom: float) -> None:
        """Zoom keeping the canvas point under `anchor` where it is."""
        cx, cy = self.to_canvas(anchor)
        self.auto_fit = False
        self.zoom = max(0.05, min(zoom, 32.0))
        self.offset = QPointF(anchor.x() - cx * self.zoom, anchor.y() - cy * self.zoom)
        self.zoom_changed.emit(self.zoom)
        self.update()

    def _boxes(self, node_ids: List[str]) -> Optional[QRectF]:
        """Canvas-space bounds of the layers at drag start."""
        box: Optional[QRectF] = None
        inverse, _ = self.view().inverted()
        for node_id in node_ids:
            node = pj.find(self.document.doc["nodes"], node_id)
            outline = self._outline(node) if node else None
            if outline is None:
                continue
            rect = inverse.map(outline).boundingRect()
            box = rect if box is None else box.united(rect)
        return box

    def _snapped(self, dx: float, dy: float, box: Optional[QRectF], moving: List[str], modifiers) -> Tuple[float, float]:
        """Pull the moved bounds onto the canvas center/edges and other layers'
        centers/edges when close (8 px on screen). Alt turns it off."""
        self._guides = []
        if not self.snap or box is None or modifiers & Qt.AltModifier:
            return dx, dy
        canvas = self.document.doc["canvas"]
        xs = [0.0, canvas["w"] / 2, float(canvas["w"])]
        ys = [0.0, canvas["h"] / 2, float(canvas["h"])]
        others = [n["id"] for n in self.document.doc["nodes"] if n["id"] not in moving]
        inverse, _ = self.view().inverted()
        for node_id in others:
            node = pj.find(self.document.doc["nodes"], node_id)
            outline = self._outline(node) if node else None
            if outline is not None and node.get("visible", True):
                rect = inverse.map(outline).boundingRect()
                xs += [rect.left(), rect.center().x(), rect.right()]
                ys += [rect.top(), rect.center().y(), rect.bottom()]
        limit = 8.0 / max(self.zoom, 1e-6)
        moved = box.translated(dx, dy)

        def best(values, targets):
            choice = None
            for value in values:
                for target in targets:
                    if abs(target - value) <= limit and (choice is None or abs(target - value) < abs(choice[0])):
                        choice = (target - value, target)
            return choice

        snap_x = best([moved.left(), moved.center().x(), moved.right()], xs)
        snap_y = best([moved.top(), moved.center().y(), moved.bottom()], ys)
        if snap_x:
            dx += snap_x[0]
            self._guides.append(("x", snap_x[1]))
        if snap_y:
            dy += snap_y[0]
            self._guides.append(("y", snap_y[1]))
        return dx, dy

    def _paint_guides(self, p: QPainter, area: QRectF) -> None:
        p.setPen(QPen(theme.color("#FF7AC6"), 1))
        for axis, value in self._guides:
            if axis == "x":
                x = self.to_widget(value, 0).x()
                p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            else:
                y = self.to_widget(0, value).y()
                p.drawLine(QPointF(0, y), QPointF(self.width(), y))

    def _paint_onion(self, p: QPainter, view) -> None:
        """Ghosts of the selected layers at their previous and next keys."""
        clip = self.controller.clip()
        node_id = self.document.selected("node")
        if not self.onion or self.controller.mode != "animate" or clip is None or node_id is None:
            return
        times = self.controller.key_times(node_id)
        now = self.controller.playhead
        previous = [t for t in times if t < now - 0.5]
        following = [t for t in times if t > now + 0.5]
        for t, color in ((previous[-1] if previous else None, "#5AC8FA"), (following[0] if following else None, "#FFB547")):
            if t is None:
                continue
            frame = self.controller.runtime.clip_frame(clip["id"], t)
            items = [i for i in frame["items"] if i["node"] in self.document.selected_nodes()]
            p.save()
            p.setOpacity(0.28)
            paint_items(p, items, self.cache, view)
            p.restore()
            p.save()
            p.setPen(QPen(theme.color(color, 0.7), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            for item in items:
                p.drawPolygon(view.map(_to_q(tuple(item["m"])).map(QPolygonF(QRectF(0, 0, item["w"], item["h"])))))
            p.restore()

    def _paint_zoom(self, p: QPainter) -> None:
        text = f"{round(self.zoom * 100)}%"
        p.setFont(theme.font(8))
        width = p.fontMetrics().horizontalAdvance(text) + 14
        box = QRectF(self.width() - width - 10, self.height() - 26, width, 18)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color(theme.SIDEBAR, 0.85))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(theme.color(theme.MUTED))
        p.drawText(box, Qt.AlignCenter, text)

    def zoom_to(self, zoom: float) -> None:
        self.zoom_at(QPointF(self.width() / 2, self.height() / 2), zoom)

    def zoom_step(self, direction: int) -> None:
        """Ctrl+= / Ctrl+-: to the next round zoom level, like drawing apps."""
        levels = (0.05, 0.1, 0.125, 0.25, 1 / 3, 0.5, 2 / 3, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0, 32.0)
        if direction > 0:
            target = next((z for z in levels if z > self.zoom * 1.01), levels[-1])
        else:
            target = next((z for z in reversed(levels) if z < self.zoom * 0.99), levels[0])
        self.zoom_to(target)

    def set_tool(self, tool: str) -> None:
        self.tool = tool if tool in TOOLS else "select"
        self._drag = None
        self._update_cursor()
        self.update()

    @staticmethod
    def _icon_cursor(name: str, *hotspot: int):
        from app.ui.studio.tool_icons import cursor

        return cursor(name, *hotspot)

    def _update_cursor(self, point: Optional[QPointF] = None) -> None:
        from PySide6.QtWidgets import QApplication

        if self._space or self.tool == "hand":
            panning = self._drag is not None and self._drag.get("kind") == "pan"
            self.setCursor(Qt.ClosedHandCursor if panning else Qt.OpenHandCursor)
            return
        if self.tool == "zoom":
            out = QApplication.keyboardModifiers() & Qt.AltModifier
            self.setCursor(self._icon_cursor("zoom_out" if out else "tool_zoom", 8, 8))
            return
        if not self.editable:
            self.unsetCursor()
            return
        if self.tool in ("rotate", "scale", "pivot"):
            self.setCursor(self._icon_cursor(f"tool_{self.tool}"))
            return
        if self.tool == "mesh":
            self._update_mesh_cursor(point)
            return
        if self.tool == "select" and point is not None:
            self._update_select_cursor(point)
            return
        self.unsetCursor()

    def _update_mesh_cursor(self, point: Optional[QPointF]) -> None:
        if point is not None and (self.mesh.drawing is not None or (
                self.mesh_mode != "brush" and self.mesh.target() is not None)):
            self.setCursor(self.mesh.cursor_for(point))
        elif self.mesh_mode == "brush":
            self.setCursor(Qt.CrossCursor)
        else:
            self.unsetCursor()

    def _update_select_cursor(self, point: QPointF) -> None:
        node_id = self.document.selected("node")
        hit = self._hit_handle(point, node_id) if node_id and len(self.document.selected_nodes()) <= 1 else None
        if hit and hit[0] == "scale":
            self.setCursor(SCALE_CURSORS.get(hit[1], Qt.SizeHorCursor))
        elif hit and hit[0] in ("rotate", "pivot"):
            self.setCursor(self._icon_cursor(f"tool_{hit[0]}"))
        elif self.node_at(point) is not None:
            self.setCursor(Qt.SizeAllCursor)
        else:
            self.unsetCursor()

    def contextMenuEvent(self, event) -> None:
        if self.rulers and (event.pos().x() < RULER or event.pos().y() < RULER):
            self.ruler_menu.emit(event.globalPos())
            return
        if not self.editable:
            return
        if self.tool == "mesh" and (self.mesh.drawing is not None or self.mesh.node() is not None):
            point = QPointF(event.pos())
            hit = self.mesh.hit(point) if self.mesh.drawing is None else ("drawing", None)
            if hit[0] == "point" and hit[1] not in self.mesh.selection:
                self.mesh.selection = {hit[1]}
                self.update()
            self.mesh_menu.emit(event.globalPos(), (hit, point))
            return
        target = self.node_at(QPointF(event.pos()))
        if target is not None and target not in self.document.selected_nodes():
            self.document.select("node", target)
        self.context_menu.emit(event.globalPos(), target)

    def leaveEvent(self, event) -> None:
        self._mouse = None
        self.update()
        self.cursor_left.emit()
        super().leaveEvent(event)

    def _finish_marquee(self, drag: Dict[str, Any]) -> None:
        rect = QRectF(drag["start"], drag["now"]).normalized()
        if rect.width() < 4 and rect.height() < 4:
            return
        frame = self._frame()
        found = list(self.document.selected_nodes()) if drag["additive"] else []
        for item in (frame or {}).get("items", []):
            node = pj.find(self.document.doc["nodes"], item["node"])
            if node is None or node.get("locked") or item["node"] in found:
                continue
            outline = self.view().map(_to_q(tuple(item["m"])).map(QPolygonF(QRectF(0, 0, item["w"], item["h"]))))
            if rect.intersects(outline.boundingRect()):
                found.append(item["node"])
        self.document.select_nodes(found)

    def _clipboard(self):
        from PySide6.QtWidgets import QApplication

        return QApplication.instance().property("studio_layers")

    def _dispatch_key(self, table, event) -> bool:
        handler = table.get(event.key())
        return bool(handler and handler(self, event))

    def _key_pan_start(self, event) -> bool:
        self._space = True
        self.setCursor(Qt.OpenHandCursor)
        return True

    def _key_fit(self, event) -> bool:
        self.fit()
        return True

    def _key_zoom_actual(self, event) -> bool:
        if not event.modifiers() & Qt.ControlModifier:
            return False
        self.zoom_to(1.0)
        return True

    def _draw_finish(self, event) -> bool:
        self.mesh.finish_drawing()
        return True

    def _draw_cancel(self, event) -> bool:
        self.mesh.cancel_drawing()
        return True

    def _draw_undo_point(self, event) -> bool:
        self.mesh.undo_draw_point()
        return True

    def _rig_delete(self, event) -> bool:
        from app.ui.studio import edit_ops as ops

        ids = self.document.selected_nodes()
        if not ids:
            return False
        ops.delete_nodes(self.document, ids)
        self.status.emit(self._tr("studio.deleted_undo"))
        return True

    def _rig_copy(self, event) -> bool:
        from PySide6.QtWidgets import QApplication
        from app.ui.studio import edit_ops as ops

        ids = self.document.selected_nodes()
        if not event.modifiers() & Qt.ControlModifier or not ids:
            return False
        QApplication.instance().setProperty("studio_layers", ops.copy_nodes(self.document.doc, ids))
        self.status.emit(self._tr("studio.copied_layers", count=len(ids)))
        return True

    def _rig_paste(self, event) -> bool:
        from app.ui.studio import edit_ops as ops

        if not event.modifiers() & Qt.ControlModifier or not self._clipboard():
            return False
        ops.paste_nodes(self.document, self._clipboard())
        return True

    def _rig_duplicate(self, event) -> bool:
        from app.ui.studio import edit_ops as ops

        ids = self.document.selected_nodes()
        if not event.modifiers() & Qt.ControlModifier or not ids:
            return False
        ops.paste_nodes(self.document, ops.copy_nodes(self.document.doc, ids))
        return True

    def _rig_select_all(self, event) -> bool:
        if not event.modifiers() & Qt.ControlModifier:
            return False
        self.document.select_nodes([n["id"] for n in self.document.doc["nodes"] if not n.get("locked")])
        return True

    def _rig_deselect(self, event) -> bool:
        self.document.select("node", None)
        return True

    def _mesh_nudge(self, event) -> bool:
        if not self.mesh.selection:
            return False
        dx, dy = ARROW_STEPS[event.key()]
        amount = _nudge_amount(event)
        self.mesh.nudge(dx * amount, dy * amount)
        return True

    def _mesh_select_all(self, event) -> bool:
        if not event.modifiers() & Qt.ControlModifier:
            return False
        self.mesh.select_all()
        return True

    def _mesh_clear(self, event) -> bool:
        self.mesh.clear()
        return True

    _READ_ONLY_KEYS = {Qt.Key_Space: _key_pan_start, Qt.Key_F: _key_fit, Qt.Key_0: _key_zoom_actual}
    _DRAWING_KEYS = {Qt.Key_Return: _draw_finish, Qt.Key_Enter: _draw_finish, Qt.Key_Escape: _draw_cancel,
                     Qt.Key_Backspace: _draw_undo_point, Qt.Key_Delete: _draw_undo_point}
    _RIG_KEYS = {Qt.Key_Delete: _rig_delete, Qt.Key_Backspace: _rig_delete, Qt.Key_C: _rig_copy, Qt.Key_V: _rig_paste,
                 Qt.Key_D: _rig_duplicate, Qt.Key_A: _rig_select_all, Qt.Key_Escape: _rig_deselect,
                 Qt.Key_0: _key_zoom_actual}
    _MESH_EDIT_KEYS = {Qt.Key_Left: _mesh_nudge, Qt.Key_Right: _mesh_nudge, Qt.Key_Up: _mesh_nudge, Qt.Key_Down: _mesh_nudge,
                       Qt.Key_A: _mesh_select_all, Qt.Key_Escape: _mesh_clear}

    def _key_mesh_drawing(self, event) -> bool:
        if self.tool != "mesh" or self.mesh.drawing is None:
            return False
        self._dispatch_key(self._DRAWING_KEYS, event)
        return True

    def _key_mesh_delete(self, event) -> bool:
        if self.tool != "mesh" or event.key() not in (Qt.Key_Delete, Qt.Key_Backspace) or self.mesh.target() is None:
            return False
        if self.mesh.selection and not self.mesh.delete_selected():
            self.status.emit(self._tr("mesh.outline_min"))
        return True

    def _key_rig(self, event) -> bool:
        if self.tool == "mesh" or self.controller.mode != "rig":
            return False
        return self._dispatch_key(self._RIG_KEYS, event)

    def _key_space(self, event) -> bool:
        return event.key() == Qt.Key_Space and self._key_pan_start(event)

    def _key_mesh_edit(self, event) -> bool:
        if self.tool != "mesh" or self.mesh_mode == "brush" or self.mesh.target() is None:
            return False
        return self._dispatch_key(self._MESH_EDIT_KEYS, event)

    def _key_nudge(self, event) -> bool:
        step = ARROW_STEPS.get(event.key())
        if step is None:
            return False
        ids = self.document.selected_nodes()
        node_id = self.document.selected("node")
        amount = _nudge_amount(event)
        dx, dy = step[0] * amount, step[1] * amount
        if len(ids) > 1:
            self.controller.edit_many({nid: {"x": round(float(self.controller.current_value(nid, "x") or 0) + dx, 2),
                                             "y": round(float(self.controller.current_value(nid, "y") or 0) + dy, 2)}
                                       for nid in ids}, merge="nudge-group")
            return True
        if node_id:
            x = float(self.controller.current_value(node_id, "x") or 0) + dx
            y = float(self.controller.current_value(node_id, "y") or 0) + dy
            self.controller.edit_props(node_id, {"x": round(x, 2), "y": round(y, 2)}, merge=f"nudge{node_id}")
            return True
        return False

    def _key_fit_view(self, event) -> bool:
        return event.key() == Qt.Key_F and self._key_fit(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Alt and self.tool == "zoom":
            self._update_cursor()
        if not self.editable:
            if not self._dispatch_key(self._READ_ONLY_KEYS, event):
                super().keyPressEvent(event)
            return
        stages = (self._key_mesh_drawing, self._key_mesh_delete, self._key_rig, self._key_space,
                  self._key_mesh_edit, self._key_nudge, self._key_fit_view)
        if not any(stage(event) for stage in stages):
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not event.isAutoRepeat():
            self._space = False
            self._update_cursor()
            return
        if event.key() == Qt.Key_Alt and self.tool == "zoom":
            self._update_cursor()
        super().keyReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.tool == "mesh" and self.mesh.drawing is not None:
            self.mesh.finish_drawing()
            return
        if self.tool == "mesh" and self.mesh.node() is not None:
            self.mousePressEvent(event)
            return
        if self.tool in ("zoom", "hand"):
            self.mousePressEvent(event)
            return
        if not self.editable or self.node_at(event.position()) is None:
            self.fit()

    def _start_pan(self, point: QPointF) -> None:
        self.auto_fit = False
        self._drag = {"kind": "pan", "start": point, "offset": QPointF(self.offset)}
        self.setCursor(Qt.ClosedHandCursor)

    def _start_zoom_drag(self, event, point: QPointF) -> None:
        self._drag = {"kind": "zoom", "start": point, "zoom": self.zoom, "moved": False,
                      "out": bool(event.modifiers() & Qt.AltModifier)}

    def _press_transform_tool(self, event, point: QPointF) -> bool:
        target = self.node_at(point)
        if target is not None and target not in self.document.selected_nodes():
            self.document.select("node", target)
        node_id = self.document.selected("node")
        if node_id is None:
            self._drag = {"kind": "marquee", "start": point, "now": point, "additive": False}
        else:
            self._start_drag(node_id, (self.tool, None), point)
        return True

    def _press_mesh(self, event, point: QPointF) -> bool:
        if self.mesh.drawing is not None:
            self.mesh.draw_click(point)
            return True
        node_id = self.document.selected("node")
        if not node_id:
            return False
        other = self.node_at(point)
        if self.mesh.hit(point)[0] == "none" and other is not None and other != node_id:
            self.document.select("node", other)
        elif self.mesh_mode == "brush":
            self._start_mesh_drag(node_id, point)
        else:
            self.mesh.press(point, event.modifiers())
        return True

    _PRESS_TOOLS = {"rotate": _press_transform_tool, "scale": _press_transform_tool, "pivot": _press_transform_tool,
                    "mesh": _press_mesh}

    def _toggle_in_selection(self, target: str) -> None:
        ids = self.document.selected_nodes()
        ids = [n for n in ids if n != target] if target in ids else ids + [target]
        self.document.select_nodes(ids, target if target in ids else None)

    def _start_marquee(self, point: QPointF, additive: bool) -> None:
        self._drag = {"kind": "marquee", "start": point, "now": point, "additive": additive}
        if not additive:
            self.document.select("node", None)

    def _press_select(self, event, point: QPointF) -> None:
        node_id = self.document.selected("node")
        multi = len(self.document.selected_nodes()) > 1
        hit = self._hit_handle(point, node_id) if node_id and not multi else None
        if hit is None:
            target = self.node_at(point)
            modifiers = event.modifiers()
            if modifiers & (Qt.ShiftModifier | Qt.ControlModifier) and target is not None:
                self._toggle_in_selection(target)
                return
            if target is None:
                self._start_marquee(point, bool(modifiers & Qt.ShiftModifier))
                return
            if target not in self.document.selected_nodes():
                self.document.select("node", target)
            elif target != node_id:
                self.document.select_nodes(self.document.selected_nodes(), target)
            node_id = target
            if len(self.document.selected_nodes()) > 1:
                self._start_group_move(point)
                return
            hit = ("move", None)
        self._start_drag(node_id, hit, point)

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        point = event.position()
        button = event.button()
        if button == Qt.MiddleButton or (button == Qt.LeftButton and (self._space or self.tool == "hand")):
            self._start_pan(point)
            return
        if button == Qt.LeftButton and self.tool == "zoom":
            self._start_zoom_drag(event, point)
            return
        if button != Qt.LeftButton or not self.editable:
            return
        handler = self._PRESS_TOOLS.get(self.tool)
        if handler is None or not handler(self, event, point):
            self._press_select(event, point)

    def _start_group_move(self, point: QPointF) -> None:
        frame = self._frame()
        if not frame:
            return
        items = {}
        for node_id in self.document.selected_nodes():
            node = pj.find(self.document.doc["nodes"], node_id)
            if node is None or node.get("locked"):
                continue
            parent_frame = frame["frames"].get(node["parent"], math2d.IDENTITY) if node["parent"] else math2d.IDENTITY
            items[node_id] = {
                "x": float(self.controller.current_value(node_id, "x") or 0),
                "y": float(self.controller.current_value(node_id, "y") or 0),
                "parent_inv": math2d.invert(parent_frame),
            }
        selected = set(items)
        items = {nid: v for nid, v in items.items() if not (set(ops_ancestors(self.document.doc, nid)) & selected)}
        self._drag = {"kind": "group", "start": self.to_canvas(point), "items": items,
                      "merge": f"group-{self.document.undo_stack.index()}"}

    def _start_drag(self, node_id: str, hit: Tuple[str, Any], point: QPointF) -> None:
        node = pj.find(self.document.doc["nodes"], node_id)
        frame = self._frame()
        if node is None or not frame:
            return
        parent_frame = frame["frames"].get(node["parent"], math2d.IDENTITY) if node["parent"] else math2d.IDENTITY
        values = {prop: self.controller.current_value(node_id, prop) for prop in ("x", "y", "rotation", "scale_x", "scale_y")}
        self._drag = {
            "kind": hit[0],
            "index": hit[1],
            "node": node_id,
            "start": self.to_canvas(point),
            "values": {k: float(v or 0) for k, v in values.items()},
            "parent_inv": math2d.invert(parent_frame),
            "world": self._world(node_id),
            "pivot": list(node["pivot"]),
            "merge": f"canvas-{hit[0]}-{node_id}-{id(self)}-{self.document.undo_stack.index()}",
        }
        pivot = self._pivot_point(node_id)
        if pivot is not None:
            px, py = self.to_canvas(pivot)
            self._drag["pivot_canvas"] = (px, py)
            sx, sy = self._drag["start"]
            self._drag["angle0"] = math.degrees(math.atan2(sy - py, sx - px))
            rotation = math.radians(self._drag["values"]["rotation"])
            parent_rotation = math.radians(math2d.rotation_of(parent_frame))
            self._drag["axis"] = rotation + parent_rotation
            self._drag["local0"] = self._local(sx - px, sy - py, self._drag["axis"])

    @staticmethod
    def _local(dx: float, dy: float, angle: float) -> Tuple[float, float]:
        c, s = math.cos(-angle), math.sin(-angle)
        return dx * c - dy * s, dx * s + dy * c

    @staticmethod
    def _lock_axis(dx: float, dy: float, modifiers) -> Tuple[float, float]:
        if modifiers & Qt.ShiftModifier:
            return (dx, 0) if abs(dx) > abs(dy) else (0, dy)
        return dx, dy

    def _move_zoom(self, drag: Dict[str, Any], point: QPointF) -> None:
        dx = point.x() - drag["start"].x()
        if abs(dx) > 3 or drag["moved"]:
            drag["moved"] = True
            self.zoom_at(drag["start"], drag["zoom"] * (1.01 ** dx))

    def _move_pan(self, event, drag: Dict[str, Any], point: QPointF) -> None:
        self.offset = drag["offset"] + (point - drag["start"])
        self.update()

    def _move_mesh(self, event, drag: Dict[str, Any], point: QPointF) -> None:
        self._mesh_drag(point)

    def _move_marquee(self, event, drag: Dict[str, Any], point: QPointF) -> None:
        drag["now"] = point
        self.update()

    def _move_group(self, event, drag: Dict[str, Any], point: QPointF) -> None:
        cx, cy = self.to_canvas(point)
        dx, dy = self._lock_axis(cx - drag["start"][0], cy - drag["start"][1], event.modifiers())
        dx, dy = self._snapped(dx, dy, drag.setdefault("box", self._boxes(list(drag["items"]))),
                               list(drag["items"]), event.modifiers())
        values = {}
        for node_id, item in drag["items"].items():
            a, b, c, d = item["parent_inv"][:4]
            values[node_id] = {"x": round(item["x"] + a * dx + c * dy, 2), "y": round(item["y"] + b * dx + d * dy, 2)}
        self.controller.edit_many(values, merge=drag["merge"])

    def _move_layer(self, event, drag: Dict[str, Any], cx: float, cy: float) -> None:
        sx, sy = drag["start"]
        node_id = drag["node"]
        a, b, c, d = drag["parent_inv"][:4]
        dx, dy = self._snapped(cx - sx, cy - sy, drag.setdefault("box", self._boxes([node_id])),
                               [node_id], event.modifiers())
        lx, ly = self._lock_axis(a * dx + c * dy, b * dx + d * dy, event.modifiers())
        values = drag["values"]
        self.controller.edit_props(node_id, {"x": round(values["x"] + lx, 2), "y": round(values["y"] + ly, 2)}, merge=drag["merge"])

    def _move_rotate(self, event, drag: Dict[str, Any], cx: float, cy: float) -> None:
        if "pivot_canvas" not in drag:
            return
        px, py = drag["pivot_canvas"]
        angle = math.degrees(math.atan2(cy - py, cx - px))
        rotation = drag["values"]["rotation"] + (angle - drag["angle0"])
        if event.modifiers() & Qt.ShiftModifier:
            rotation = round(rotation / 15) * 15
        self.controller.edit_props(drag["node"], {"rotation": round(rotation, 2)}, merge=drag["merge"])

    def _move_scale(self, event, drag: Dict[str, Any], cx: float, cy: float) -> None:
        if "pivot_canvas" not in drag:
            return
        px, py = drag["pivot_canvas"]
        lx0, ly0 = drag["local0"]
        lx, ly = self._local(cx - px, cy - py, drag["axis"])
        rx = lx / lx0 if abs(lx0) > 1e-3 else 1.0
        ry = ly / ly0 if abs(ly0) > 1e-3 else 1.0
        index = drag.get("index")
        if index in (4, 6):
            rx = 1.0
        elif index in (5, 7):
            ry = 1.0
        elif event.modifiers() & Qt.ShiftModifier:
            rx = ry = (rx + ry) / 2
        values = drag["values"]
        self.controller.edit_props(
            drag["node"],
            {"scale_x": round(values["scale_x"] * rx, 4), "scale_y": round(values["scale_y"] * ry, 4)},
            merge=drag["merge"],
        )

    def _move_pivot(self, event, drag: Dict[str, Any], cx: float, cy: float) -> None:
        world = drag.get("world")
        if world is None:
            return
        ix, iy = math2d.apply(math2d.invert(world), cx, cy)
        wx, wy = math2d.apply(world, ix, iy)
        px, py = math2d.apply(drag["parent_inv"], wx, wy)
        self.controller.set_pivot(drag["node"], [ix, iy], [px, py], merge=drag["merge"])

    _MOVE_ONLY = {"pan": _move_pan, "mesh": _move_mesh, "marquee": _move_marquee, "group": _move_group}
    _MOVE_LAYER = {"move": _move_layer, "rotate": _move_rotate, "scale": _move_scale, "pivot": _move_pivot}

    def _update_hover(self, point: QPointF) -> None:
        if self.tool == "mesh" and self.editable:
            self._update_cursor(point)
            self.update()

    def mouseMoveEvent(self, event) -> None:
        drag = self._drag
        point = event.position()
        self.cursor_moved.emit(*self.to_canvas(point))
        self._mouse = point
        if self.rulers:
            self.update(QRectF(0, 0, self.width(), RULER).toRect().adjusted(0, 0, 0, 1))
            self.update(QRectF(0, 0, RULER, self.height()).toRect().adjusted(0, 0, 1, 0))
        if drag is not None and drag["kind"] == "zoom":
            self._move_zoom(drag, point)
            return
        if drag is None and not (self.tool == "mesh" and self.editable):
            self._update_cursor(point)
        if self.tool == "mesh" and self.mesh.drag is not None:
            self.mesh.move(point, event.modifiers())
            return
        if drag is None:
            self._update_hover(point)
            return
        terminal = self._MOVE_ONLY.get(drag["kind"])
        if terminal is not None:
            terminal(self, event, drag, point)
            return
        cx, cy = self.to_canvas(point)
        transform = self._MOVE_LAYER.get(drag["kind"])
        if transform is not None:
            transform(self, event, drag, cx, cy)
        self.status.emit(f"{cx:.0f}, {cy:.0f}")

    def mouseReleaseEvent(self, event) -> None:
        self._guides = []
        if self._drag is not None and self._drag["kind"] == "zoom":
            drag, self._drag = self._drag, None
            if not drag["moved"]:
                self.zoom_at(drag["start"], self.zoom * (1 / 1.5 if drag["out"] else 1.5))
            return
        if self.mesh.drag is not None:
            self.mesh.release(event.position())
        if self._drag is not None and self._drag["kind"] == "marquee":
            self._finish_marquee(self._drag)
            self._drag = None
            self.update()
            return
        self._drag = None
        self._update_cursor(event.position())

    def _start_mesh_drag(self, node_id: str, point: QPointF) -> None:
        """The brush: points under it move with the mouse, less towards its edge."""
        node = pj.find(self.document.doc["nodes"], node_id)
        world = self._world(node_id)
        if node is None or not node.get("mesh") or world is None:
            return
        shape = self.mesh.shape(node)
        offsets = copy.deepcopy(self.mesh.layer(node["mesh"], shape))
        ix, iy = math2d.apply(math2d.invert(world), *self.to_canvas(point))
        shown = self.mesh.local_points(node_id) or meshes.source_points(node["mesh"], *self._size(node))
        weights = []
        for (vx, vy) in shown:
            distance = math.hypot(vx - ix, vy - iy)
            weights.append(max(0.0, 1.0 - distance / self.brush) ** 2 if self.brush > 0 else 0.0)
        if not any(weights):
            return
        self._drag = {
            "kind": "mesh", "node": node_id, "shape": shape, "offsets": offsets, "weights": weights,
            "start": (ix, iy), "world": world, "mesh": copy.deepcopy(node["mesh"]),
            "merge": f"mesh-{node_id}-{shape}-{self.document.undo_stack.index()}",
        }

    def _mesh_drag(self, point: QPointF) -> None:
        drag = self._drag
        ix, iy = math2d.apply(math2d.invert(drag["world"]), *self.to_canvas(point))
        dx, dy = ix - drag["start"][0], iy - drag["start"][1]
        moved = [[round(o[0] + dx * w, 2), round(o[1] + dy * w, 2)] for o, w in zip(drag["offsets"], drag["weights"])]
        self.mesh._write(drag["node"], drag["mesh"], drag["shape"], moved, drag["merge"])
