"""Mesh editing on the canvas.

Deform ("points"): select points (click, Shift+click, box), drag points, edges or
the whole selection, scale and rotate the selection with its box, nudge with the
arrows. "Softness" lets the neighbours follow. Edits go to what is being edited:
the base (the picture at rest) or a named shape — as offsets, one undo step per drag.

Edit mesh ("edit"): change the mesh itself, like Spine's Edit mesh. A click on an
empty spot adds a point (outside the outline it extends the outline), a click on
an edge splits it, dragging moves points within the picture, Delete removes them.

Drawing an outline: click around the object, close on the first point (or Enter,
or a double click); the mesh is rebuilt along it with points inside."""
import copy
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen, QPolygonF, QTransform

from app.studio import mesh as meshes, project as pj
from app.ui import theme

HIT_POINT = 8.0   # px around a point
HIT_EDGE = 5.0    # px around an edge
HANDLE = 6.0      # half size of the selection box handles
ROTATE_OFFSET = 26.0
CLICK = 4.0       # px the mouse may move and still click


class MeshEditor:
    def __init__(self, canvas):
        self.canvas = canvas
        self.selection: Set[int] = set()
        self.softness = 0.0  # image px: how far the pull reaches beyond the selection
        self._key: Optional[Tuple[Any, ...]] = None
        self.drag: Optional[Dict[str, Any]] = None
        self.drawing: Optional[List[Tuple[float, float]]] = None  # the outline being drawn, image px
        self.drawing_node: Optional[str] = None

    # --- context -------------------------------------------------------------------------
    @property
    def document(self):
        return self.canvas.document

    @property
    def mode(self) -> str:
        return self.canvas.mesh_mode

    def node(self) -> Optional[Dict[str, Any]]:
        node_id = self.document.selected("node")
        node = pj.find(self.document.doc["nodes"], node_id) if node_id else None
        return node if node is not None and node.get("sprite") else None

    def shape(self, node: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """The shape being edited, None for the base."""
        node = node or self.node()
        shape = self.document.selection.get("shape")
        return shape if node and node.get("mesh") and shape in node["mesh"]["shapes"] else None

    def target(self) -> Optional[Tuple[Dict[str, Any], Optional[str]]]:
        node = self.node()
        if node is None or not node.get("mesh"):
            return None
        shape = self.shape(node)
        key = (node["id"], len(node["mesh"]["points"]))
        if key != self._key:  # another layer or other points: start over
            self._key = key
            self.selection = set()
        return node, shape

    def size(self, node: Dict[str, Any]) -> Tuple[float, float]:
        w, h = self.canvas._size(node)
        return (w or 1.0, h or 1.0)

    @staticmethod
    def layer(mesh: Dict[str, Any], shape: Optional[str]) -> List[List[float]]:
        return mesh["shapes"][shape] if shape else mesh["base"]

    def _transform(self, node_id: str) -> Optional[QTransform]:
        world = self.canvas._world(node_id)
        if world is None:
            return None
        from app.ui.studio.canvas import _to_q

        return _to_q(world) * self.canvas.view()

    def to_local(self, node_id: str, point: QPointF) -> Optional[Tuple[float, float]]:
        transform = self._transform(node_id)
        if transform is None:
            return None
        inverse, ok = transform.inverted()
        if not ok:
            return None
        local = inverse.map(point)
        return local.x(), local.y()

    def widget_points(self) -> List[QPointF]:
        target = self.target()
        return (self.canvas._mesh_points(target[0]["id"]) or []) if target else []

    def local_points(self, node_id: str) -> List[Tuple[float, float]]:
        """The points as shown (deformed), in image px."""
        item = self.canvas._item(node_id)
        pts = (item or {}).get("mesh", {}).get("pts") or []
        return [(pts[i], pts[i + 1]) for i in range(0, len(pts), 2)]

    def _image_points(self, node: Dict[str, Any], offsets: List[List[float]]) -> List[Tuple[float, float]]:
        w, h = self.size(node)
        return [(u * w + o[0], v * h + o[1]) for (u, v), o in zip(node["mesh"]["points"], offsets)]

    # --- hit testing ----------------------------------------------------------------------
    def _selection_box(self, points: List[QPointF]) -> Optional[QRectF]:
        if len(self.selection) < 2 or self.mode != "points":
            return None
        chosen = [points[i] for i in self.selection if i < len(points)]
        if len(chosen) < 2:
            return None
        xs, ys = [p.x() for p in chosen], [p.y() for p in chosen]
        box = QRectF(QPointF(min(xs), min(ys)), QPointF(max(xs), max(ys)))
        return box.adjusted(-8, -8, 8, 8)

    def _handles(self, box: QRectF) -> Dict[str, QPointF]:
        return {
            "tl": box.topLeft(), "tr": box.topRight(), "bl": box.bottomLeft(), "br": box.bottomRight(),
            "rotate": QPointF(box.center().x(), box.top() - ROTATE_OFFSET),
        }

    def hit(self, point: QPointF) -> Tuple[str, Any]:
        """("scale" | "rotate", handle), ("point", index), ("edge", (i, j, t)),
        ("inside", None) in the selection box, ("mesh", None) over the mesh, ("none", None)."""
        target = self.target()
        points = self.widget_points()
        if target is None or not points:
            return ("none", None)
        box = self._selection_box(points)
        if box is not None:
            for name, handle in self._handles(box).items():
                if (handle - point).manhattanLength() <= HANDLE * 2:
                    return ("rotate" if name == "rotate" else "scale", name)
        best, best_d = None, HIT_POINT
        for index, p in enumerate(points):
            d = math.hypot(p.x() - point.x(), p.y() - point.y())
            if d <= best_d:
                best, best_d = index, d
        if best is not None:
            return ("point", best)
        xy = (point.x(), point.y())
        for i, j in meshes.edges(target[0]["mesh"]):
            if i < len(points) and j < len(points):
                d, t = meshes.segment_distance(xy, (points[i].x(), points[i].y()), (points[j].x(), points[j].y()))
                if d <= HIT_EDGE:
                    return ("edge", (i, j, t))
        if box is not None and box.contains(point):
            return ("inside", None)
        outline = [(points[i].x(), points[i].y()) for i in target[0]["mesh"]["hull"] if i < len(points)]
        if len(outline) >= 3 and meshes.inside_polygon(xy, outline):
            return ("mesh", None)
        return ("none", None)

    # --- mouse ----------------------------------------------------------------------------
    def press(self, point: QPointF, modifiers) -> bool:
        if self.drawing is not None:
            self.draw_click(point)
            return True
        target = self.target()
        if target is None:
            return False
        node, shape = target
        kind, data = self.hit(point)
        additive = bool(modifiers & Qt.ShiftModifier)
        if self.mode == "edit":
            return self._press_edit(node, kind, data, point, additive)
        if kind == "point":
            if additive:
                self.selection ^= {data}
            elif data not in self.selection:
                self.selection = {data}
        elif kind == "edge":
            pair = {data[0], data[1]}
            self.selection = (self.selection | pair) if additive else pair
        elif kind in ("none", "mesh"):
            self._start_box(point, additive)
            return True
        if not self.selection:
            self.canvas.update()
            return True
        offsets = copy.deepcopy(self.layer(node["mesh"], shape))
        transform = self._transform(node["id"])
        if transform is None:
            return True
        inverse, _ = transform.inverted()
        image_points = self._image_points(node, offsets)
        chosen = [image_points[i] for i in self.selection]
        center = (sum(p[0] for p in chosen) / len(chosen), sum(p[1] for p in chosen) / len(chosen))
        self.drag = {
            "kind": "move" if kind in ("point", "edge", "inside") else kind,
            "handle": data,
            "node": node["id"], "shape": shape, "mesh": copy.deepcopy(node["mesh"]),
            "origin": offsets, "points": image_points, "inverse": inverse,
            "start": inverse.map(point), "center": center,
            "weights": self._weights(image_points),
            "merge": f"mesh-points-{node['id']}-{shape}-{self.document.undo_stack.index()}",
        }
        return True

    def _start_box(self, point: QPointF, additive: bool, add_on_click: bool = False) -> None:
        self.drag = {"kind": "box", "start": point, "now": point, "additive": additive,
                     "before": set(self.selection), "moved": False, "add_on_click": add_on_click}
        if not additive and not add_on_click:
            self.selection = set()
        self.canvas.update()

    def _press_edit(self, node, kind, data, point: QPointF, additive: bool) -> bool:
        from app.ui.studio import edit_ops as ops

        size = self.size(node)
        if kind == "edge":
            i, j, t = data
            mesh, index = meshes.split_edge(node["mesh"], i, j, t, size)
            ops.set_mesh(self.document, node["id"], mesh, text="add mesh point")
            self._key = (node["id"], len(mesh["points"]))
            self.selection = {index}
            kind, data = "point", index
            node = pj.find(self.document.doc["nodes"], node["id"])
        if kind != "point":
            self._start_box(point, additive, add_on_click=True)
            return True
        if additive:
            self.selection ^= {data}
            self.canvas.update()
            return True
        if data not in self.selection:
            self.selection = {data}
        transform = self._transform(node["id"])
        if transform is None:
            return True
        inverse, _ = transform.inverted()
        self.drag = {
            "kind": "uv", "node": node["id"], "mesh": copy.deepcopy(node["mesh"]), "inverse": inverse,
            "start": inverse.map(point), "size": size, "moved": False,
            "merge": f"mesh-uv-{node['id']}-{self.document.undo_stack.index()}",
        }
        return True

    def _weights(self, image_points: List[Tuple[float, float]]) -> List[float]:
        """1 for selected points, a smooth falloff with distance for the rest."""
        weights = []
        chosen = [image_points[i] for i in self.selection if i < len(image_points)]
        for index, (x, y) in enumerate(image_points):
            if index in self.selection:
                weights.append(1.0)
            elif self.softness > 0 and chosen:
                distance = min(math.hypot(x - cx, y - cy) for cx, cy in chosen)
                t = max(0.0, 1.0 - distance / self.softness)
                weights.append(t * t * (3 - 2 * t))
            else:
                weights.append(0.0)
        return weights

    def move(self, point: QPointF, modifiers) -> None:
        drag = self.drag
        if drag is None:
            return
        if drag["kind"] == "box":
            drag["now"] = point
            if (point - drag["start"]).manhattanLength() > CLICK:
                drag["moved"] = True
            if drag["moved"]:
                rect = QRectF(drag["start"], point).normalized()
                inside = {i for i, p in enumerate(self.widget_points()) if rect.contains(p)}
                self.selection = (drag["before"] | inside) if drag["additive"] else inside
            self.canvas.update()
            return
        current = drag["inverse"].map(point)
        start = drag["start"]
        dx, dy = current.x() - start.x(), current.y() - start.y()
        if modifiers & Qt.ShiftModifier and drag["kind"] in ("move", "uv"):  # along one axis
            if abs(dx) > abs(dy):
                dy = 0.0
            else:
                dx = 0.0
        if drag["kind"] == "uv":
            w, h = drag["size"]
            origin = drag["mesh"]["points"]
            moves = {i: (origin[i][0] + dx / w, origin[i][1] + dy / h) for i in self.selection if i < len(origin)}
            drag["moved"] = True
            from app.ui.studio import edit_ops as ops

            ops.set_mesh(self.document, drag["node"], meshes.move_points(drag["mesh"], moves), text="move mesh points",
                         merge=drag["merge"])
            drag["moves"] = moves
            return
        cx, cy = drag["center"]
        new_offsets = []
        for offset, (px, py), weight in zip(drag["origin"], drag["points"], drag["weights"]):
            if not weight:
                new_offsets.append(list(offset))
                continue
            if drag["kind"] == "move":
                tx, ty = px + dx, py + dy
            elif drag["kind"] == "scale":
                sx = (current.x() - cx) / (start.x() - cx) if abs(start.x() - cx) > 1e-3 else 1.0
                sy = (current.y() - cy) / (start.y() - cy) if abs(start.y() - cy) > 1e-3 else 1.0
                if modifiers & Qt.ShiftModifier:
                    sx = sy = (sx + sy) / 2
                tx, ty = cx + (px - cx) * sx, cy + (py - cy) * sy
            else:  # rotate
                angle = math.atan2(current.y() - cy, current.x() - cx) - math.atan2(start.y() - cy, start.x() - cx)
                if modifiers & Qt.ShiftModifier:
                    angle = round(angle / math.radians(15)) * math.radians(15)
                cos, sin = math.cos(angle), math.sin(angle)
                tx = cx + (px - cx) * cos - (py - cy) * sin
                ty = cy + (px - cx) * sin + (py - cy) * cos
            new_offsets.append([round(offset[0] + (tx - px) * weight, 2), round(offset[1] + (ty - py) * weight, 2)])
        self._write(drag["node"], drag["mesh"], drag["shape"], new_offsets, drag["merge"])

    def release(self, point: Optional[QPointF] = None) -> None:
        drag, self.drag = self.drag, None
        if drag is not None and drag["kind"] == "uv" and drag.get("moves"):
            # the triangles follow the moved points once the drag ends (same undo step)
            from app.ui.studio import edit_ops as ops

            mesh = meshes.move_points(drag["mesh"], drag["moves"], drag["size"])
            ops.set_mesh(self.document, drag["node"], mesh, text="move mesh points", merge=drag["merge"])
        elif drag is not None and drag["kind"] == "box" and drag.get("add_on_click") and not drag["moved"]:
            self.add_point_at(drag["start"])
        self.canvas.update()

    def _write(self, node_id: str, mesh: Dict[str, Any], shape: Optional[str], offsets, merge: Optional[str]) -> None:
        from app.ui.studio import edit_ops as ops

        mesh = copy.deepcopy(mesh)
        if shape:
            mesh["shapes"][shape] = offsets
        else:
            mesh["base"] = offsets
        ops.set_mesh(self.document, node_id, mesh, text="edit mesh", merge=merge)

    # --- changing the mesh itself -----------------------------------------------------------
    def uv_at(self, node: Dict[str, Any], point: QPointF) -> Optional[Tuple[float, float]]:
        """Where in the picture (0..1) the shown point under the cursor is."""
        local = self.to_local(node["id"], point)
        if local is None:
            return None
        w, h = self.size(node)
        shown = self.local_points(node["id"])
        mesh = node["mesh"]
        if len(shown) == len(mesh["points"]):
            found = meshes.find_triangle(local, shown, mesh["triangles"], 1e-6)
            if found is not None:
                tri, weights = found
                return (sum(mesh["points"][v][0] * wgt for v, wgt in zip(tri, weights)),
                        sum(mesh["points"][v][1] * wgt for v, wgt in zip(tri, weights)))
            nearest = min(range(len(shown)), key=lambda i: math.hypot(shown[i][0] - local[0], shown[i][1] - local[1]))
            dx = shown[nearest][0] - mesh["points"][nearest][0] * w
            dy = shown[nearest][1] - mesh["points"][nearest][1] * h
            return ((local[0] - dx) / w, (local[1] - dy) / h)
        return (local[0] / w, local[1] / h)

    def add_point_at(self, point: QPointF) -> Optional[int]:
        from app.ui.studio import edit_ops as ops

        target = self.target()
        if target is None:
            return None
        node = target[0]
        uv = self.uv_at(node, point)
        if uv is None:
            return None
        mesh, index = meshes.add_point(node["mesh"], uv, self.size(node))
        ops.set_mesh(self.document, node["id"], mesh, text="add mesh point")
        self._key = (node["id"], len(mesh["points"]))
        self.selection = {index}
        self.canvas.update()
        return index

    def split_edge_at(self, edge: Tuple[int, int, float]) -> Optional[int]:
        from app.ui.studio import edit_ops as ops

        target = self.target()
        if target is None:
            return None
        node = target[0]
        mesh, index = meshes.split_edge(node["mesh"], edge[0], edge[1], edge[2], self.size(node))
        ops.set_mesh(self.document, node["id"], mesh, text="add mesh point")
        self._key = (node["id"], len(mesh["points"]))
        self.selection = {index}
        self.canvas.update()
        return index

    def delete_selected(self) -> bool:
        """Remove the selected points; False when the outline would get too small."""
        from app.ui.studio import edit_ops as ops

        target = self.target()
        if target is None or not self.selection:
            return False
        node = target[0]
        mesh = meshes.delete_points(node["mesh"], self.selection, self.size(node))
        if mesh is None:
            return False
        ops.set_mesh(self.document, node["id"], mesh, text="delete mesh points")
        self._key = (node["id"], len(mesh["points"]))
        self.selection = set()
        self.canvas.update()
        return True

    # --- drawing an outline -------------------------------------------------------------------
    def start_drawing(self) -> bool:
        node = self.node()
        if node is None:
            return False
        self.drawing, self.drawing_node = [], node["id"]
        self.selection = set()
        self.canvas.update()
        return True

    def cancel_drawing(self) -> None:
        self.drawing, self.drawing_node = None, None
        self.canvas.update()

    def draw_click(self, point: QPointF) -> None:
        if self.drawing is None or self.drawing_node is None:
            return
        transform = self._transform(self.drawing_node)
        if transform is None:
            return
        if len(self.drawing) >= 3:
            first = transform.map(QPointF(*self.drawing[0]))
            if math.hypot(first.x() - point.x(), first.y() - point.y()) <= HIT_POINT * 1.5:
                self.finish_drawing()
                return
        local = self.to_local(self.drawing_node, point)
        if local is not None:
            self.drawing.append(local)
        self.canvas.update()

    def undo_draw_point(self) -> None:
        if self.drawing:
            self.drawing.pop()
            self.canvas.update()

    def finish_drawing(self) -> bool:
        from app.ui.studio import edit_ops as ops

        outline, node_id = self.drawing, self.drawing_node
        if outline is None or node_id is None:
            return False
        if len(outline) < 3 or not meshes.is_simple(outline):
            self.canvas.status.emit(self.canvas._tr("mesh.outline_invalid"))
            return False
        self.drawing, self.drawing_node = None, None
        ops.rebuild_mesh(self.document, node_id, "outline", self.canvas.mesh_density, outline)
        self.selection = set()
        self.canvas.update()
        return True

    # --- keyboard and commands -------------------------------------------------------------
    def select_all(self) -> None:
        points = self.widget_points()
        self.selection = set(range(len(points)))
        self.canvas.update()

    def clear(self) -> None:
        self.selection = set()
        self.canvas.update()

    def nudge(self, dx: float, dy: float) -> None:
        """Arrows: move the selection by screen pixels (in "edit": within the picture)."""
        from app.ui.studio import edit_ops as ops

        target = self.target()
        if target is None or not self.selection:
            return
        node, shape = target
        transform = self._transform(node["id"])
        if transform is None:
            return
        inverse, _ = transform.inverted()
        origin = inverse.map(QPointF(0, 0))
        step = inverse.map(QPointF(dx, dy)) - origin
        if self.mode == "edit":
            w, h = self.size(node)
            points = node["mesh"]["points"]
            moves = {i: (points[i][0] + step.x() / w, points[i][1] + step.y() / h) for i in self.selection}
            ops.set_mesh(self.document, node["id"], meshes.move_points(node["mesh"], moves, (w, h)),
                         text="move mesh points", merge=f"mesh-uv-nudge-{node['id']}")
            return
        offsets = self.layer(node["mesh"], shape)
        weights = self._weights(self._image_points(node, offsets))
        moved = [[round(o[0] + step.x() * w, 2), round(o[1] + step.y() * w, 2)] for o, w in zip(offsets, weights)]
        self._write(node["id"], node["mesh"], shape, moved, f"mesh-nudge-{node['id']}-{shape}")

    def reset_selected(self) -> None:
        """Put the selected points (all if none) back where the mesh has them."""
        from app.ui.studio import edit_ops as ops

        target = self.target()
        if target is None:
            return
        node, shape = target
        ops.reset_deformation(self.document, node["id"], shape, sorted(self.selection) if self.selection else None)

    # --- painting -------------------------------------------------------------------------
    def paint(self, p: QPainter) -> None:
        if self.drawing is not None:
            self._paint_drawing(p)
            return
        target = self.target()
        points = self.widget_points()
        if target is None or not points:
            return
        node, shape = target
        mesh = node["mesh"]
        p.setRenderHint(QPainter.Antialiasing)
        hull = meshes.hull_edges(mesh)
        for i, j in meshes.edges(mesh):
            if i < len(points) and j < len(points):
                outline = (i, j) in hull
                p.setPen(QPen(theme.color(theme.ACCENT, 0.9 if outline else 0.45), 1.6 if outline else 1))
                p.drawLine(points[i], points[j])
        weights = None
        if self.softness and self.mode == "points":
            weights = self._weights(self._image_points(node, self.layer(mesh, shape)))
        layer = self.layer(mesh, shape)
        for index, point in enumerate(points):
            selected = index in self.selection
            if selected:
                p.setPen(QPen(theme.color(theme.ACCENT), 2))
                p.setBrush(theme.color(theme.TEXT))
                p.drawEllipse(point, 5.5, 5.5)
            elif weights and weights[index] > 0:
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color(theme.WARNING, 0.35 + 0.6 * weights[index]))
                p.drawEllipse(point, 4.5, 4.5)
            else:
                moved = index < len(layer) and (layer[index][0] or layer[index][1])
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color(theme.WARNING if moved and self.mode != "edit" else theme.ACCENT))
                p.drawEllipse(point, 3.5, 3.5)
        box = self._selection_box(points)
        if box is not None and not (self.drag and self.drag["kind"] == "box"):
            p.setPen(QPen(theme.color(theme.ACCENT, 0.8), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box)
            handles = self._handles(box)
            p.setPen(QPen(theme.color(theme.ACCENT), 1))
            p.drawLine(QPointF(box.center().x(), box.top()), handles["rotate"])
            p.setBrush(theme.color(theme.BG))
            for name, handle in handles.items():
                if name == "rotate":
                    p.setBrush(theme.color(theme.ACCENT))
                    p.drawEllipse(handle, 5, 5)
                    p.setBrush(theme.color(theme.BG))
                else:
                    p.drawRect(QRectF(handle.x() - HANDLE / 1.5, handle.y() - HANDLE / 1.5, HANDLE * 1.33, HANDLE * 1.33))
        if self.drag and self.drag["kind"] == "box" and self.drag["moved"]:
            p.setPen(QPen(theme.color(theme.ACCENT, 0.9), 1, Qt.DashLine))
            p.setBrush(theme.color(theme.ACCENT, 0.08))
            p.drawRect(QRectF(self.drag["start"], self.drag["now"]).normalized())
        mouse = self.canvas._mouse
        if self.mode == "edit" and mouse is not None and self.drag is None:
            kind, data = self.hit(mouse)
            if kind == "edge":  # where the new point would go
                i, j, t = data
                spot = points[i] + (points[j] - points[i]) * t
                p.setPen(QPen(theme.color(theme.TEXT), 1.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(spot, 4.5, 4.5)

    def _paint_drawing(self, p: QPainter) -> None:
        transform = self._transform(self.drawing_node) if self.drawing_node else None
        if transform is None:
            return
        p.setRenderHint(QPainter.Antialiasing)
        points = [transform.map(QPointF(x, y)) for x, y in self.drawing]
        p.setPen(QPen(theme.color(theme.ACCENT), 1.6))
        p.setBrush(theme.color(theme.ACCENT, 0.07))
        if len(points) >= 2:
            p.drawPolyline(QPolygonF(points))
        mouse = self.canvas._mouse
        if points and mouse is not None:
            p.setPen(QPen(theme.color(theme.ACCENT, 0.7), 1, Qt.DashLine))
            p.drawLine(points[-1], mouse)
        for index, point in enumerate(points):
            closing = index == 0 and len(points) >= 3 and mouse is not None and \
                math.hypot(point.x() - mouse.x(), point.y() - mouse.y()) <= HIT_POINT * 1.5
            p.setPen(QPen(theme.color(theme.ACCENT), 2 if closing else 1.2))
            p.setBrush(theme.color(theme.TEXT if closing or index == 0 else theme.ACCENT))
            p.drawEllipse(point, 6 if closing else 4, 6 if closing else 4)

    def cursor_for(self, point: QPointF):
        if self.drawing is not None:
            return Qt.CrossCursor
        kind, data = self.hit(point)
        if kind in ("point", "inside"):
            return Qt.SizeAllCursor
        if kind == "edge":
            return Qt.CrossCursor if self.mode == "edit" else Qt.SizeAllCursor
        if kind == "scale":
            return Qt.SizeFDiagCursor if data in ("tl", "br") else Qt.SizeBDiagCursor
        if kind == "rotate":
            return Qt.CrossCursor
        if self.mode == "edit":
            return Qt.CrossCursor  # a click adds a point
        return Qt.ArrowCursor
