"""Clip timeline (dope sheet) and the per-segment curve editor."""
import copy
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.studio import clips as cl, easing, project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio import cliptime, edit_ops as ops
from app.ui.studio.controller import StudioController
from app.ui.studio.hierarchy import tool_button
from app.ui.widgets import dialogs
from app.ui.widgets.common import Combo, ElidedLabel

NAMES_W = 210
KEY_COL = 22       # the ◆ column at the right edge of the names
RULER_H = 26
MARKERS_H = 20
ROW_H = 24
SNAP_MS = 10


def prop_label(prop: str) -> str:
    if prop.startswith(pj.SHAPE_PREFIX):
        return f"◇ {prop[len(pj.SHAPE_PREFIX):]}"
    return i18n.t(f"studio.prop_{prop}")


class TimelineView(QWidget):
    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self.ms_per_px: Optional[float] = None
        self.scroll_ms = 0.0
        self._drag: Optional[Dict[str, Any]] = None
        self.clipboard: List[Dict[str, Any]] = []
        self.folded: Set[str] = set()  # layers whose property rows are hidden
        self.panel = None  # the TimelinePanel around (its fit and unit are in the right-click menu)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        for prop in ("changed",):
            getattr(self.document, prop).connect(lambda *_: self.update())
        self.document.selection_changed.connect(self._on_selection)
        controller.playhead_changed.connect(self.update)
        # Delete / Ctrl+C / Ctrl+V / Ctrl+A come from the window's Edit menu, which
        # sends them here while the timeline has the focus.
        self.setStatusTip(i18n.t("studio.timeline_hint"))

    def _on_selection(self) -> None:
        self.ms_per_px = None if self._drag is None else self.ms_per_px
        self.update()

    # --- geometry --------------------------------------------------------------------
    def clip(self) -> Optional[Dict[str, Any]]:
        return self.controller.clip()

    def _scale(self) -> float:
        clip = self.clip()
        if self.ms_per_px is None:
            width = max(self.width() - NAMES_W - 30, 100)
            self.ms_per_px = (float(clip["duration"]) if clip else 1000.0) / width
        return self.ms_per_px

    def x_of(self, t: float) -> float:
        return NAMES_W + 10 + (t - self.scroll_ms) / self._scale()

    def t_of(self, x: float) -> float:
        return (x - NAMES_W - 10) * self._scale() + self.scroll_ms

    def _rows(self) -> List[Tuple[int, Dict[str, Any]]]:
        """(index in clip["tracks"], track) for the tracks, in layer order."""
        clip = self.clip()
        if clip is None:
            return []
        order = {n["id"]: i for i, n in enumerate(pj.ordered_nodes(self.document.doc))}
        tracks = list(enumerate(clip["tracks"]))
        return sorted(tracks, key=lambda item: (order.get(item[1]["node"], 999), item[1]["prop"]))

    def lines(self) -> List[Dict[str, Any]]:
        """What is drawn, top to bottom: a header row per layer (its keys summarised),
        then that layer's properties unless the layer is folded."""
        result: List[Dict[str, Any]] = []
        previous = None
        for index, track in self._rows():
            if track["node"] != previous:
                previous = track["node"]
                result.append({"kind": "group", "node": track["node"],
                               "tracks": [t for _, t in self._rows() if t["node"] == track["node"]]})
            if track["node"] not in self.folded:
                result.append({"kind": "track", "node": track["node"], "index": index, "track": track})
        return result

    def row_y(self, row: int) -> float:
        return RULER_H + MARKERS_H + row * ROW_H

    # --- painting -------------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.color(theme.SURFACE))
        clip = self.clip()
        if clip is None:
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(self.rect()), Qt.AlignCenter, i18n.t("studio.no_clip"))
            return
        duration = float(clip["duration"])
        right = self.width()
        end_x = self.x_of(duration)
        p.fillRect(QRectF(end_x, 0, max(right - end_x, 0), self.height()), theme.color("#0F1014"))
        self._paint_ruler(p, duration)
        nodes = {n["id"]: n for n in self.document.doc["nodes"]}
        selected = self.document.selected("keys")
        group_colors = ("#C8F65A", "#5AC8FA", "#FFB547", "#B58CFF", "#FF7AC6", "#4CD9A0")
        node_order = [n["id"] for n in pj.ordered_nodes(self.document.doc)]
        self._paint_work_area(p, duration)
        for row, line in enumerate(self.lines()):
            y = self.row_y(row)
            node = nodes.get(line["node"])
            color = group_colors[(node_order.index(line["node"]) if line["node"] in node_order else 0) % len(group_colors)]
            if line["kind"] == "group":
                p.fillRect(QRectF(0, y, right, ROW_H), theme.color(theme.TEXT, 0.035))
                if row:
                    p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1))
                    p.drawLine(QPointF(0, y), QPointF(right, y))
                p.fillRect(QRectF(0, y + 1, 3, ROW_H - 2), theme.color(color, 0.85 if node else 0.3))
                folded = line["node"] in self.folded
                self._paint_twisty(p, QPointF(12, y + ROW_H / 2), folded)
                p.setFont(theme.font(8.5, QFont.DemiBold))
                p.setPen(theme.color(theme.TEXT if node else theme.DANGER))
                name = (node or {}).get("name") or line["node"]
                p.drawText(QRectF(24, y, NAMES_W - 30 - KEY_COL, ROW_H), Qt.AlignVCenter,
                           p.fontMetrics().elidedText(name, Qt.ElideRight, NAMES_W - 30 - KEY_COL))
                # every time this layer has a key, as a small grey diamond
                times = sorted({float(k["t"]) for t in line["tracks"] for k in t["keys"]})
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color(theme.MUTED, 0.8))
                for t in times:
                    self._paint_key(p, self.x_of(t), y + ROW_H / 2, "linear", 4.0)
                continue
            track = line["track"]
            p.fillRect(QRectF(0, y + 1, 3, ROW_H - 2), theme.color(color, 0.35))
            p.setFont(theme.font(8.5))
            p.setPen(theme.color(theme.MUTED))
            label_w = NAMES_W - 30 - KEY_COL
            p.drawText(QRectF(26, y, label_w, ROW_H), Qt.AlignVCenter,
                       p.fontMetrics().elidedText(prop_label(track["prop"]), Qt.ElideRight, label_w))
            self._paint_key_toggle(p, QPointF(NAMES_W - KEY_COL / 2 - 2, y + ROW_H / 2), track)
            keys = track["keys"]
            step = cl.is_step(track["prop"])
            p.setPen(QPen(theme.color(theme.MUTED, 0.5), 1.4))
            for left, right_key in zip(keys, keys[1:]):
                if left.get("ease") != "hold" and not step and left.get("v") != right_key.get("v"):
                    p.drawLine(QPointF(self.x_of(left["t"]), y + ROW_H / 2), QPointF(self.x_of(right_key["t"]), y + ROW_H / 2))
            for key in keys:
                is_selected = (track["node"], track["prop"], key["t"]) in selected
                p.setPen(QPen(theme.color(theme.BG), 1))
                p.setBrush(theme.color(theme.ACCENT if is_selected else theme.TEXT))
                self._paint_key(p, self.x_of(key["t"]), y + ROW_H / 2, "hold" if step else key.get("ease", "linear"), 6.0)
        p.setPen(QPen(theme.color(theme.BORDER), 1))
        p.drawLine(QPointF(NAMES_W, 0), QPointF(NAMES_W, self.height()))
        self._paint_markers(p, clip)
        x = self.x_of(self.controller.playhead)
        p.setPen(QPen(theme.color(theme.DANGER), 1.5))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        p.setBrush(theme.color(theme.DANGER))
        p.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 8)]))
        if self._drag and self._drag["kind"] == "box":
            p.setPen(QPen(theme.color(theme.ACCENT, 0.8), 1, Qt.DashLine))
            p.setBrush(theme.color(theme.ACCENT, 0.08))
            p.drawRect(QRectF(self._drag["start"], self._drag["now"]).normalized())

    @staticmethod
    def _paint_key(p: QPainter, x: float, y: float, ease: Any, r: float) -> None:
        """The key's shape tells its easing, as in After Effects: diamond — linear,
        square — hold (jumps), circle — eased, hourglass — a custom curve."""
        if ease == "hold":
            p.drawRect(QRectF(x - r * 0.8, y - r * 0.8, r * 1.6, r * 1.6))
        elif ease in (None, "linear"):
            p.drawPolygon(QPolygonF([QPointF(x, y - r), QPointF(x + r, y), QPointF(x, y + r), QPointF(x - r, y)]))
        elif isinstance(ease, list):
            p.drawPolygon(QPolygonF([QPointF(x - r, y - r), QPointF(x + r, y - r), QPointF(x - r, y + r), QPointF(x + r, y + r)]))
        else:
            p.drawEllipse(QPointF(x, y), r * 0.85, r * 0.85)

    @staticmethod
    def _paint_twisty(p: QPainter, c: QPointF, folded: bool) -> None:
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color(theme.MUTED))
        if folded:
            p.drawPolygon(QPolygonF([c + QPointF(-2.5, -4), c + QPointF(3, 0), c + QPointF(-2.5, 4)]))
        else:
            p.drawPolygon(QPolygonF([c + QPointF(-4, -2.5), c + QPointF(4, -2.5), c + QPointF(0, 3)]))

    def _paint_key_toggle(self, p: QPainter, c: QPointF, track: Dict[str, Any]) -> None:
        """The row's ◆: filled — a key at the playhead, orange — an unrecorded change."""
        state = self.controller.key_state(track["node"], track["prop"])
        color = theme.color({"pending": theme.WARNING, "key": theme.ACCENT}.get(state, theme.MUTED))
        p.setPen(QPen(color, 1.3))
        p.setBrush(color if state in ("key", "pending") else Qt.NoBrush)
        r = 5.0
        p.drawPolygon(QPolygonF([c + QPointF(0, -r), c + QPointF(r, 0), c + QPointF(0, r), c + QPointF(-r, 0)]))

    def _paint_work_area(self, p: QPainter, duration: float) -> None:
        """Outside the work area (B / N) is shaded; playback loops inside it."""
        area = self.controller.work_area
        if not area:
            return
        start, end = area
        shade = theme.color("#000000", 0.28)
        left = self.x_of(0)
        p.fillRect(QRectF(left, 0, max(self.x_of(start) - left, 0), self.height()), shade)
        p.fillRect(QRectF(self.x_of(end), 0, max(self.x_of(duration) - self.x_of(end), 0), self.height()), shade)
        p.fillRect(QRectF(self.x_of(start), RULER_H - 4, self.x_of(end) - self.x_of(start), 4), theme.color(theme.ACCENT, 0.55))

    def _paint_ruler(self, p: QPainter, duration: float) -> None:
        p.fillRect(QRectF(0, 0, self.width(), RULER_H), theme.color(theme.SIDEBAR))
        clip = self.clip()
        driven = cliptime.driver(self.document.doc, clip) is not None
        scale = self._scale()
        p.setFont(theme.font(8))
        if driven:
            # An input picks the position: the ruler is the input's 0..100 %.
            percent_step = next((c for c in (1, 2, 5, 10, 20, 25, 50) if c / 100 * duration / scale >= 80), 50)
            ticks = [(cliptime.to_time(clip, v), f"{v} %") for v in range(0, 101, percent_step)]
        elif cliptime.unit() == "frames":
            frame = cliptime.frame_ms()
            frames = next((c for c in (1, 2, 5, 10, 15, 30, 60, 150, 300, 600, 1800) if c * frame / scale >= 56), 1800)
            step = frames * frame
            t = math.floor(self.scroll_ms / step) * step
            ticks = []
            while self.x_of(t) <= self.width():
                ticks.append((t, str(int(round(t / frame)))))
                t += step
        else:
            step = next((c for c in (10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 30000, 60000)
                         if c / scale >= 70), 60000)
            t = math.floor(self.scroll_ms / step) * step
            ticks = []
            while self.x_of(t) <= self.width():
                ticks.append((t, f"{t / 1000:g} s" if step >= 1000 else f"{int(t)}"))
                t += step
        metrics = p.fontMetrics()
        taken = NAMES_W  # right edge of the last label drawn
        for t, text in ticks:
            x = self.x_of(t)
            if x < NAMES_W or x > self.width():
                continue
            p.setPen(QPen(theme.color(theme.FAINT), 1))
            p.drawLine(QPointF(x, RULER_H - 8), QPointF(x, RULER_H))
            # A label at the right edge goes left of its tick; one that would touch
            # its neighbour is skipped (the tick stays).
            width = metrics.horizontalAdvance(text)
            left = x + 3 if x + 3 + width <= self.width() - 2 else x - 3 - width
            if left < taken + 6:
                continue
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QPointF(left, RULER_H - 10), text)
            taken = left + width
        end = self.x_of(duration)
        p.setPen(QPen(theme.color(theme.ACCENT), 2))
        p.drawLine(QPointF(end, 0), QPointF(end, RULER_H + MARKERS_H))
        p.setPen(theme.color(theme.ACCENT if driven else theme.MUTED))
        p.setFont(theme.font(8.5, QFont.DemiBold))
        text = cliptime.headline(self.document.doc, clip, self.controller.playhead)
        p.drawText(QRectF(10, 0, NAMES_W - 14, RULER_H), Qt.AlignVCenter,
                   p.fontMetrics().elidedText(text, Qt.ElideRight, NAMES_W - 14))

    def _paint_markers(self, p: QPainter, clip: Dict[str, Any]) -> None:
        y = RULER_H
        p.fillRect(QRectF(NAMES_W, y, self.width(), MARKERS_H), theme.color(theme.SIDEBAR, 0.6))
        p.setPen(theme.color(theme.FAINT))
        p.drawText(QRectF(10, y, NAMES_W - 14, MARKERS_H), Qt.AlignVCenter, i18n.t("studio.markers"))
        p.setFont(theme.font(8))
        for marker in clip.get("markers", []):
            x = self.x_of(float(marker.get("t", 0)))
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(theme.WARNING))
            p.drawPolygon(QPolygonF([QPointF(x - 5, y + 3), QPointF(x + 5, y + 3), QPointF(x + 5, y + 11), QPointF(x, y + 16),
                                     QPointF(x - 5, y + 11)]))
            p.setPen(theme.color(theme.WARNING))
            p.drawText(QPointF(x + 8, y + 13), str(marker.get("name", "")))

    # --- hit testing -------------------------------------------------------------------------
    def _line_at(self, y: float) -> Optional[Dict[str, Any]]:
        row = int((y - RULER_H - MARKERS_H) // ROW_H)
        lines = self.lines()
        return lines[row] if 0 <= row < len(lines) and y >= RULER_H + MARKERS_H else None

    def _key_at(self, point: QPointF) -> Optional[Tuple[str, str, float]]:
        line = self._line_at(point.y())
        if line is None or line["kind"] != "track":
            return None
        track = line["track"]
        for key in track["keys"]:
            if abs(self.x_of(key["t"]) - point.x()) <= 7:
                return (track["node"], track["prop"], key["t"])
        return None

    def _marker_at(self, point: QPointF) -> Optional[int]:
        clip = self.clip()
        if clip is None or not RULER_H <= point.y() < RULER_H + MARKERS_H:
            return None
        for index, marker in enumerate(clip.get("markers", [])):
            if abs(self.x_of(float(marker.get("t", 0))) - point.x()) <= 7:
                return index
        return None

    def _row_at(self, y: float) -> Optional[Dict[str, Any]]:
        line = self._line_at(y)
        return line["track"] if line is not None and line["kind"] == "track" else None

    def _snap(self, t: float, modifiers) -> float:
        if modifiers & Qt.AltModifier:
            return t
        playhead = self.controller.playhead
        if abs(self.x_of(t) - self.x_of(playhead)) < 6:
            return playhead
        if cliptime.unit() == "frames":
            return cliptime.to_frame(t)
        return round(t / SNAP_MS) * SNAP_MS

    # --- interaction ---------------------------------------------------------------------------
    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            anchor = self.t_of(event.position().x())
            factor = 1 / 1.2 if event.angleDelta().y() > 0 else 1.2
            self.ms_per_px = max(0.2, min(self._scale() * factor, 500.0))
            self.scroll_ms = max(0.0, anchor - (event.position().x() - NAMES_W - 10) * self.ms_per_px)
        else:
            delta = -event.angleDelta().y() or -event.angleDelta().x()
            self.scroll_ms = max(0.0, self.scroll_ms + delta * self._scale() * 0.5)
        self.update()

    def zoom_time(self, factor: float) -> None:
        center = self.t_of(NAMES_W + 10 + (self.width() - NAMES_W - 10) / 2)
        self.ms_per_px = max(0.2, min(self._scale() * factor, 500.0))
        self.scroll_ms = max(0.0, center - (self.width() - NAMES_W - 10) / 2 * self.ms_per_px)
        self.update()

    def resizeEvent(self, event) -> None:
        self.ms_per_px = None
        super().resizeEvent(event)

    def mousePressEvent(self, event) -> None:
        self.setFocus()
        clip = self.clip()
        if clip is None:
            return
        point = event.position()
        if event.button() == Qt.RightButton:
            self._context(point, event.globalPosition().toPoint())
            return
        if event.button() != Qt.LeftButton:
            return
        line = self._line_at(point.y())
        if line is not None and point.x() < NAMES_W:
            if line["kind"] == "group":
                self.folded ^= {line["node"]}
                self.document.select("node", line["node"])
            elif point.x() >= NAMES_W - KEY_COL - 4:
                self.document.select("node", line["node"], focus=False)
                self.controller.toggle_key(line["node"], line["track"]["prop"])
            else:
                self.document.select("node", line["node"])
            self.update()
            return
        if point.y() < RULER_H:
            if abs(point.x() - self.x_of(float(clip["duration"]))) < 6:
                self._drag = {"kind": "duration", "merge": f"dur-{self.document.undo_stack.index()}"}
            else:
                self._drag = {"kind": "scrub"}
                self.controller.set_playhead(self._snap(self.t_of(point.x()), event.modifiers()))
            return
        marker = self._marker_at(point)
        if marker is not None:
            self._drag = {"kind": "marker", "index": marker, "merge": f"marker-{self.document.undo_stack.index()}"}
            return
        key = self._key_at(point)
        selected: Set = set(self.document.selected("keys"))
        if key is not None:
            if event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
                selected ^= {key}
            elif key not in selected:
                selected = {key}
            self.document.select("node", key[0], focus=False)
            self.document.select("keys", selected, focus=bool(selected))
            self.controller.set_playhead(key[2])
            self._drag = {"kind": "keys", "origin": copy.deepcopy(clip["tracks"]), "refs": set(selected),
                          "start_t": key[2], "merge": f"keys-{self.document.undo_stack.index()}"}
            return
        if point.x() > NAMES_W:
            self._drag = {"kind": "box", "start": point, "now": point, "additive": bool(event.modifiers() & Qt.ShiftModifier)}

    def mouseMoveEvent(self, event) -> None:
        drag = self._drag
        if drag is None:
            return
        point = event.position()
        clip = self.clip()
        if clip is None:
            return
        if drag["kind"] == "scrub":
            self.controller.set_playhead(self._snap(self.t_of(point.x()), event.modifiers()))
        elif drag["kind"] == "duration":
            duration = max(50, int(self._snap(self.t_of(point.x()), event.modifiers())))
            self.document.set(("clips", clip["id"], "duration"), duration, merge=drag["merge"])
        elif drag["kind"] == "marker":
            t = max(0, min(int(self._snap(self.t_of(point.x()), event.modifiers())), int(clip["duration"])))
            markers = copy.deepcopy(clip["markers"])
            markers[drag["index"]]["t"] = t
            self.document.set(("clips", clip["id"], "markers"), markers, merge=drag["merge"])
        elif drag["kind"] == "keys":
            target = self._snap(self.t_of(point.x()), event.modifiers())
            delta = target - drag["start_t"]
            moved = ops.move_keys(self.document, clip["id"], drag["refs"], delta, merge=drag["merge"], origin=drag["origin"])
            self.document.select("keys", moved)
        elif drag["kind"] == "box":
            drag["now"] = point
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        drag = self._drag
        self._drag = None
        if drag and drag["kind"] == "box":
            rect = QRectF(drag["start"], drag["now"]).normalized()
            found = set(self.document.selected("keys")) if drag["additive"] else set()
            for row, line in enumerate(self.lines()):
                y = self.row_y(row) + ROW_H / 2
                tracks = line["tracks"] if line["kind"] == "group" else [line["track"]]
                for track in tracks:
                    for key in track["keys"]:
                        if rect.contains(QPointF(self.x_of(key["t"]), y)):
                            found.add((track["node"], track["prop"], key["t"]))
            self.document.select("keys", found, focus=bool(found))
            if not found:  # clicked on empty space: back to the layer's properties
                self.document.select("node", self.document.selected("node"))
            if rect.width() < 3 and rect.height() < 3:
                self.controller.set_playhead(self._snap(self.t_of(drag["start"].x()), event.modifiers()))
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        clip = self.clip()
        if clip is None:
            return
        point = event.position()
        if RULER_H <= point.y() < RULER_H + MARKERS_H:
            self._add_marker(self._snap(self.t_of(point.x()), event.modifiers()))
            return
        track = self._row_at(point.y())
        if track is not None and point.x() > NAMES_W:
            t = self._snap(self.t_of(point.x()), event.modifiers())
            value = ops.value_at(self.document.doc, clip, track["node"], track["prop"], t)
            ops.set_key(self.document, clip["id"], track["node"], track["prop"], t, value)
            self.document.select("keys", {(track["node"], track["prop"], round(t))})

    def _add_marker(self, t: float) -> None:
        clip = self.clip()
        name = dialogs.prompt_text(self.window(), i18n.t("studio.marker_name"), "hit")
        if clip and name:
            markers = sorted(copy.deepcopy(clip["markers"]) + [{"t": int(t), "name": name, "fire": None}], key=lambda m: m["t"])
            self.document.set(("clips", clip["id"], "markers"), markers, text="add marker")

    def _context(self, point: QPointF, global_point) -> None:
        """Right click: what fits the spot - the ruler, a marker, a layer or property
        name, a key, a row, or the empty space below."""
        clip = self.clip()
        if clip is None:
            return
        menu = QMenu(self)
        item = menus.item
        controller = self.controller
        t = max(0.0, min(self._snap(self.t_of(point.x()), Qt.NoModifier), float(clip["duration"])))
        line = self._line_at(point.y())
        if point.y() < RULER_H:
            menus.title(menu, cliptime.time_text(t))
            item(menu, i18n.t("timeline.playhead_here"), lambda: controller.set_playhead(t), "play")
            menu.addSeparator()
            item(menu, i18n.t("timeline.work_start_here"), lambda: controller.set_work_area(start=t), shortcut="B")
            item(menu, i18n.t("timeline.work_end_here"), lambda: controller.set_work_area(end=t), shortcut="N")
            item(menu, i18n.t("menu.work_clear"), controller.clear_work_area, enabled=controller.work_area is not None)
            menu.addSeparator()
            item(menu, i18n.t("timeline.duration_here"), lambda: self.document.set(
                ("clips", clip["id"], "duration"), max(50, int(round(t))), text="clip length"), enabled=t >= 50)
            menu.addSeparator()
            self._view_items(menu)
        elif point.y() < RULER_H + MARKERS_H:
            marker = self._marker_at(point)
            if marker is not None:
                data = clip["markers"][marker]
                menus.title(menu, data.get("name") or i18n.t("studio.marker"))
                item(menu, i18n.t("timeline.playhead_to_marker"), lambda: controller.set_playhead(float(data.get("t", 0))), "play")
                item(menu, i18n.t("studio.rename") + "…", lambda: self._rename_marker(marker), "edit")
                fire = menu.addMenu(i18n.t("studio.marker_fire"))
                for param in [p for p in self.document.doc["params"] if p["type"] == "trigger"]:
                    item(fire, param["name"] or param["id"], lambda pid=param["id"]: self._marker_fire(marker, pid),
                         checked=data.get("fire") == param["id"])
                item(fire, i18n.t("studio.none"), lambda: self._marker_fire(marker, None), checked=not data.get("fire"))
                menu.addSeparator()
                item(menu, i18n.t("studio.delete"), lambda: self._delete_marker(marker), "trash", danger=True)
            else:
                item(menu, i18n.t("timeline.add_marker_here"), lambda: self._add_marker(t), "plus")
        elif line is not None and point.x() < NAMES_W:
            node_id = line["node"]
            node = self.document.get(("nodes", node_id), {})
            if line["kind"] == "group":
                menus.title(menu, node.get("name") or node_id)
                props = [track["prop"] for track in line["tracks"]]
                item(menu, i18n.t("timeline.key_layer"), lambda: controller.add_keys(node_id, props), "key", "I",
                     enabled=bool(props))
                item(menu, i18n.t("timeline.select_layer_keys"), lambda: self._select_tracks(line["tracks"]))
                menu.addSeparator()
                folded = node_id in self.folded
                item(menu, i18n.t("timeline.unfold" if folded else "timeline.fold"), lambda: self._fold({node_id}, not folded))
                item(menu, i18n.t("timeline.fold_all"), lambda: self._fold(self._group_ids(), True))
                item(menu, i18n.t("timeline.unfold_all"), lambda: self._fold(self._group_ids(), False))
                menu.addSeparator()
                self._add_track_menu(menu, node)
                item(menu, i18n.t("timeline.delete_layer_tracks"), lambda: self._delete_tracks(line["tracks"]), "trash",
                     danger=True)
            else:
                track = line["track"]
                menus.title(menu, f"{node.get('name') or node_id} · {prop_label(track['prop'])}")
                state = controller.key_state(node_id, track["prop"])
                item(menu, i18n.t("timeline.unkey_here" if state == "key" else "timeline.key_here"),
                     lambda: controller.toggle_key(node_id, track["prop"]), "key")
                item(menu, i18n.t("timeline.select_track_keys"), lambda: self._select_tracks([track]))
                menu.addSeparator()
                item(menu, i18n.t("studio.delete_track"), lambda: self._delete_track(track), "trash", danger=True)
        else:
            key = self._key_at(point)
            if key is not None:
                selected = set(self.document.selected("keys"))
                if key not in selected:
                    selected = {key}
                    self.document.select("keys", selected, focus=False)
                menus.title(menu, i18n.t("timeline.keys_selected", count=len(selected)))
                ease_menu = menu.addMenu(i18n.t("studio.ease"))
                for name in easing.PRESET_NAMES:
                    label = i18n.t(f"keys.ease_{name}") if name in ("linear", "hold") else name
                    item(ease_menu, label, lambda n=name: ops.set_ease(self.document, clip["id"], selected, n))
                item(menu, i18n.t("timeline.playhead_to_key"), lambda: controller.set_playhead(key[2]), "play")
                menu.addSeparator()
                item(menu, i18n.t("menu.cut"), lambda: (self._copy(), self._delete()), shortcut="Ctrl+X")
                item(menu, i18n.t("studio.copy"), self._copy, "copy", "Ctrl+C")
                item(menu, i18n.t("studio.paste"), lambda: self._paste_at(t), shortcut="Ctrl+V", enabled=bool(self.clipboard))
                menu.addSeparator()
                item(menu, i18n.t("studio.delete"), self._delete, "trash", "Del", danger=True)
            else:
                track = self._row_at(point.y())
                if track is not None:
                    item(menu, i18n.t("studio.add_key_here"), lambda: self.mouseDoubleClickEvent(_FakeEvent(point)), "key")
                    item(menu, i18n.t("timeline.select_track_keys"), lambda: self._select_tracks([track]))
                    menu.addSeparator()
                item(menu, i18n.t("timeline.paste_here"), lambda: self._paste_at(t), shortcut="Ctrl+V",
                     enabled=bool(self.clipboard))
                item(menu, i18n.t("menu.select_all"), self._select_all, shortcut="Ctrl+A",
                     enabled=any(tr["keys"] for tr in clip["tracks"]))
                menu.addSeparator()
                node_id = self.document.selected("node")
                node = self.document.get(("nodes", node_id)) if node_id else None
                if node:
                    self._add_track_menu(menu, node)
                self._view_items(menu)
        if not menu.isEmpty():
            menus.popup(menu, global_point)

    def _view_items(self, menu: QMenu) -> None:
        menus.item(menu, i18n.t("timeline.fit"), lambda: self.panel.view_fit() if self.panel else None, "fit")
        menus.item(menu, i18n.t("timeline.frames_unit"), lambda: self.panel._toggle_unit() if self.panel else None,
                   checked=cliptime.unit() == "frames",
                   enabled=cliptime.driver(self.document.doc, self.clip()) is None)

    def _add_track_menu(self, menu: QMenu, node: Dict[str, Any]) -> None:
        clip = self.clip()
        have = {t["prop"] for t in clip["tracks"] if t["node"] == node["id"]}
        submenu = menu.addMenu(icons.icon("plus", theme.TEXT), i18n.t("studio.add_track"))
        props = list(pj.NUMERIC_PROPS) + list(pj.STEP_PROPS)
        props += [f"{pj.SHAPE_PREFIX}{s}" for s in ((node.get("mesh") or {}).get("shapes") or {})]
        for prop in props:
            action = menus.item(submenu, prop_label(prop), lambda pr=prop: self._add_track(node["id"], pr))
            action.setEnabled(prop not in have)

    def _add_track(self, node_id: str, prop: str) -> None:
        clip = self.clip()
        value = ops.value_at(self.document.doc, clip, node_id, prop, self.controller.playhead)
        ops.set_key(self.document, clip["id"], node_id, prop, self.controller.playhead, value)

    def _group_ids(self) -> set:
        return {line["node"] for line in self.lines() if line["kind"] == "group"} | set(self.folded)

    def _fold(self, node_ids, fold: bool) -> None:
        self.folded = (self.folded | set(node_ids)) if fold else (self.folded - set(node_ids))
        self.update()

    def _select_tracks(self, tracks) -> None:
        self.document.select("keys", {(t["node"], t["prop"], k["t"]) for t in tracks for k in t["keys"]}, focus=True)

    def _delete_tracks(self, tracks) -> None:
        clip = self.clip()
        with self.document.edit("delete track"):
            for track in tracks:
                index = ops.track_index(self.clip(), track["node"], track["prop"])
                if index is not None:
                    self.document.remove(("clips", clip["id"], "tracks"), index, text="delete track")

    def _paste_at(self, t: float) -> None:
        clip = self.clip()
        if clip and self.clipboard:
            self.document.select("keys", ops.paste_keys(self.document, clip["id"], self.clipboard, t))

    def _rename_marker(self, index: int) -> None:
        clip = self.clip()
        name = dialogs.prompt_text(self.window(), i18n.t("studio.marker_name"), clip["markers"][index].get("name", ""))
        if name:
            markers = copy.deepcopy(clip["markers"])
            markers[index]["name"] = name
            self.document.set(("clips", clip["id"], "markers"), markers, text="rename marker")

    def _marker_fire(self, index: int, param: Optional[str]) -> None:
        clip = self.clip()
        markers = copy.deepcopy(clip["markers"])
        markers[index]["fire"] = param
        self.document.set(("clips", clip["id"], "markers"), markers, text="marker event")

    def _delete_marker(self, index: int) -> None:
        clip = self.clip()
        self.document.remove(("clips", clip["id"], "markers"), index, text="delete marker")

    def _delete_track(self, track: Dict[str, Any]) -> None:
        clip = self.clip()
        index = ops.track_index(clip, track["node"], track["prop"])
        if index is not None:
            self.document.remove(("clips", clip["id"], "tracks"), index, text="delete track")

    def _delete(self) -> None:
        clip = self.clip()
        if clip and self.document.selected("keys"):
            ops.delete_keys(self.document, clip["id"], self.document.selected("keys"))

    def _copy(self) -> None:
        clip = self.clip()
        if clip:
            self.clipboard = ops.copy_keys(self.document.doc, clip["id"], self.document.selected("keys"))

    def _paste(self) -> None:
        clip = self.clip()
        if clip and self.clipboard:
            pasted = ops.paste_keys(self.document, clip["id"], self.clipboard, self.controller.playhead)
            self.document.select("keys", pasted)

    def _select_all(self) -> None:
        clip = self.clip()
        if clip:
            self.document.select("keys", {(t["node"], t["prop"], k["t"]) for t in clip["tracks"] for k in t["keys"]}, focus=False)


class _FakeEvent:
    def __init__(self, point: QPointF):
        self._point = point

    def position(self) -> QPointF:
        return self._point

    def modifiers(self):
        return Qt.NoModifier


class TimelinePanel(QWidget):
    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 0)
        layout.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.clip_combo = Combo()
        self.clip_combo.setMinimumWidth(180)
        self.clip_combo.currentIndexChanged.connect(lambda _: self.document.select("clip", self.clip_combo.currentData()))
        self.clip_combo.hide()  # the clip bin chooses the clip
        self.clip_title = ElidedLabel("", "clipTitle")
        bar.addWidget(self.clip_title, 1)
        bar.addSpacing(12)
        self.play_button = tool_button("play", i18n.t("studio.play"), controller.toggle_play)
        bar.addWidget(self.play_button)
        # Keying lives by the timeline: the window puts its Key / Auto-key buttons here.
        self.key_tools = QHBoxLayout()
        self.key_tools.setContentsMargins(0, 0, 0, 0)
        self.key_tools.setSpacing(2)
        bar.addLayout(self.key_tools)
        self.add_track = tool_button("plus", i18n.t("studio.add_track"), self._track_menu)
        bar.addWidget(self.add_track)
        bar.addStretch()
        # The playhead's time, typed in the chosen unit; the unit itself; the zoom.
        from app.ui.studio.forms import ValueBox

        self.time_field = ValueBox()
        self.time_field.setObjectName("timeField")
        self.time_field.setDecimals(0)
        self.time_field.setButtonSymbols(ValueBox.NoButtons)
        self.time_field.setKeyboardTracking(False)
        self.time_field.setFixedWidth(84)
        self.time_field.setToolTip(i18n.t("timeline.time_tip"))
        self.time_field.valueChanged.connect(self._time_typed)
        bar.addWidget(self.time_field)
        self.unit_button = QPushButton()
        self.unit_button.setObjectName("flat")
        self.unit_button.setFixedWidth(44)
        self.unit_button.setToolTip(i18n.t("timeline.unit_tip"))
        self.unit_button.clicked.connect(self._toggle_unit)
        bar.addWidget(self.unit_button)
        bar.addSpacing(8)
        bar.addWidget(tool_button("zoom_out", i18n.t("menu.zoom_out") + " (Ctrl+wheel)", lambda: self.view.zoom_time(1.5)))
        bar.addWidget(tool_button("tool_zoom", i18n.t("menu.zoom_in") + " (Ctrl+wheel)", lambda: self.view.zoom_time(1 / 1.5)))
        bar.addWidget(tool_button("fit", i18n.t("timeline.fit"), self.view_fit))
        layout.addLayout(bar)
        self.view = TimelineView(controller)
        self.view.panel = self  # the view's menu offers the panel's fit and unit
        layout.addWidget(self.view, 1)
        self.document.changed.connect(lambda paths: self._refresh_clips() if any(p and p[0] == "clips" and len(p) <= 3 for p in paths) else None)
        self.document.selection_changed.connect(self._refresh_clips)
        controller.playing_changed.connect(self._sync_play)
        controller.playhead_changed.connect(self._sync_time)
        controller.pending_changed.connect(self.view.update)
        self._refresh_clips()
        self._sync_time()

    def view_fit(self) -> None:
        self.view.ms_per_px = None
        self.view.scroll_ms = 0.0
        self.view.update()

    def _toggle_unit(self) -> None:
        cliptime.set_unit("ms" if cliptime.unit() == "frames" else "frames")
        self._sync_time()
        self.view.update()

    def _sync_time(self) -> None:
        clip = self.controller.clip()
        frames = cliptime.unit() == "frames"
        driven = clip is not None and cliptime.driver(self.document.doc, clip) is not None
        self.unit_button.setText(i18n.t("studio.unit_frames") if frames else i18n.t("studio.unit_ms"))
        self.unit_button.setEnabled(not driven)
        self.time_field.blockSignals(True)
        duration = float(clip["duration"]) if clip else 0.0
        if driven:
            self.time_field.setSuffix(" %")
            self.time_field.setRange(0, 100)
            self.time_field.setValue(cliptime.percent(clip, self.controller.playhead))
        elif frames:
            self.time_field.setSuffix("")
            self.time_field.setRange(0, round(duration / cliptime.frame_ms()))
            self.time_field.setValue(round(self.controller.playhead / cliptime.frame_ms()))
        else:
            self.time_field.setSuffix("")
            self.time_field.setRange(0, duration)
            self.time_field.setValue(self.controller.playhead)
        self.time_field.setEnabled(clip is not None)
        self.time_field.blockSignals(False)

    def _time_typed(self, value: float) -> None:
        clip = self.controller.clip()
        if clip is None:
            return
        if cliptime.driver(self.document.doc, clip) is not None:
            self.controller.set_playhead(cliptime.to_time(clip, value))
        elif cliptime.unit() == "frames":
            self.controller.set_playhead(value * cliptime.frame_ms())
        else:
            self.controller.set_playhead(value)

    def _refresh_clips(self) -> None:
        clips = self.document.doc["clips"]
        selected = self.document.selected("clip")
        if selected is None and clips and self.controller.mode == "animate":
            self.document.select("clip", clips[0]["id"], focus=False)
            return
        self.clip_combo.set_items([(c["name"] or c["id"], c["id"]) for c in clips], selected)
        clip = self.controller.clip()
        self.clip_title.set_full_text((clip["name"] or clip["id"]) if clip else i18n.t("studio.no_clip"))
        if hasattr(self, "time_field"):
            self._sync_time()  # another clip: another length and maybe another unit
        self.add_track.setEnabled(selected is not None)

    def _sync_play(self) -> None:
        self.play_button.setIcon(icons.icon("pause" if self.controller.playing else "play", theme.TEXT))

    def _add_clip(self) -> None:
        name = dialogs.prompt_text(self.window(), i18n.t("studio.clip_name"), i18n.t("studio.new_clip"))
        if name:
            ops.add_clip(self.document, name)

    def _duplicate_clip(self) -> None:
        if self.document.selected("clip"):
            ops.duplicate_clip(self.document, self.document.selected("clip"))

    def _delete_clip(self) -> None:
        clip = self.controller.clip()
        if clip and dialogs.confirm(self.window(), i18n.t("studio.delete_clip_title"),
                                    i18n.t("studio.delete_clip_text", name=clip["name"]), i18n.t("common.delete"), danger=True):
            ops.delete_clip(self.document, clip["id"])

    def _track_menu(self) -> None:
        clip = self.controller.clip()
        if clip is None:
            return
        menu = QMenu(self)
        selected = self.document.selected("node")
        nodes = pj.ordered_nodes(self.document.doc)
        if selected:
            nodes = [n for n in nodes if n["id"] == selected] + [n for n in nodes if n["id"] != selected]
        for node in nodes:
            submenu = menu.addMenu(node["name"] or node["id"])
            props = list(pj.NUMERIC_PROPS) + list(pj.STEP_PROPS)
            props += [f"{pj.SHAPE_PREFIX}{s}" for s in ((node.get("mesh") or {}).get("shapes") or {})]
            for prop in props:
                submenu.addAction(prop_label(prop), lambda nid=node["id"], pr=prop: self._add_track(nid, pr))
        menus.popup(menu, self.add_track.mapToGlobal(self.add_track.rect().bottomLeft()))

    def _add_track(self, node_id: str, prop: str) -> None:
        self.view._add_track(node_id, prop)


class CurveEditor(QWidget):
    """Cubic-bezier of the segment that starts at the first selected key."""

    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self._drag: Optional[int] = None
        self.setMinimumHeight(140)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        from app.ui.studio.value_graph import ValueGraph

        self.graph = ValueGraph(controller)
        layout.addWidget(self.graph, 4)
        side = QVBoxLayout()
        side.setSpacing(4)
        caption = QLabel(i18n.t("graph.ease_title"))
        caption.setWordWrap(True)
        caption.setObjectName("muted")
        side.addWidget(caption)
        self.canvas = _CurveCanvas(self)
        self.canvas.setMinimumSize(170, 150)
        side.addWidget(self.canvas, 1)
        layout.addLayout(side, 1)
        presets = QVBoxLayout()
        presets.setSpacing(2)
        for name in ("linear", "ease", "inOut", "outCubic", "inCubic", "outBack", "inOutBack", "outBounce", "outElastic", "hold"):
            button = QPushButton(name)
            button.setObjectName("flat")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, n=name: self.apply(n))
            presets.addWidget(button)
        presets.addStretch()
        layout.addLayout(presets)
        self.document.selection_changed.connect(self.canvas.update)
        self.document.changed.connect(lambda *_: self.canvas.update())

    def segment(self) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        clip = self.controller.clip()
        keys = sorted(self.document.selected("keys") or (), key=lambda r: r[2])
        if clip is None or not keys:
            return None
        node, prop, t = keys[0]
        index = ops.track_index(clip, node, prop)
        if index is None:
            return None
        track = clip["tracks"][index]["keys"]
        position = next((i for i, k in enumerate(track) if abs(k["t"] - t) <= ops.KEY_EPSILON), None)
        if position is None or position + 1 >= len(track):
            return None
        return track[position], track[position + 1]

    def apply(self, ease: Any, merge: Optional[str] = None) -> None:
        clip = self.controller.clip()
        if clip is not None and self.document.selected("keys"):
            ops.set_ease(self.document, clip["id"], self.document.selected("keys"), ease, merge=merge)


class _CurveCanvas(QWidget):
    def __init__(self, editor: CurveEditor):
        super().__init__()
        self.editor = editor
        self._drag: Optional[int] = None
        self._merge = ""
        self.setMinimumSize(200, 130)

    def contextMenuEvent(self, event) -> None:
        segment = self.editor.segment()
        menu = QMenu(self)
        menus.title(menu, i18n.t("graph.ease_title"))
        current = segment[0].get("ease") if segment else None
        for name in easing.PRESET_NAMES:
            label = i18n.t(f"keys.ease_{name}") if name in ("linear", "hold") else name
            menus.item(menu, label, lambda n=name: self.editor.apply(n), checked=current == name, enabled=segment is not None)
        menus.popup(menu, event.globalPos())

    def _box(self) -> QRectF:
        side = min(self.width() - 40, self.height() - 40)
        return QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)

    def _to_widget(self, x: float, y: float) -> QPointF:
        box = self._box()
        return QPointF(box.left() + x * box.width(), box.bottom() - y * box.height())

    def _from_widget(self, point: QPointF) -> Tuple[float, float]:
        box = self._box()
        return ((point.x() - box.left()) / box.width(), (box.bottom() - point.y()) / box.height())

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.color(theme.SURFACE))
        segment = self.editor.segment()
        box = self._box()
        p.setPen(QPen(theme.color(theme.BORDER), 1))
        p.drawRect(box)
        if segment is None:
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(self.rect()), Qt.AlignCenter | Qt.TextWordWrap, i18n.t("studio.curve_hint"))
            return
        spec = segment[0].get("ease", "linear")
        path = QPainterPath(self._to_widget(0, 0))
        for i in range(1, 61):
            t = i / 60
            path.lineTo(self._to_widget(t, easing.ease(spec, t)))
        p.setPen(QPen(theme.color(theme.ACCENT), 2))
        p.drawPath(path)
        if isinstance(spec, list) or (isinstance(spec, str) and spec in easing.BEZIER_PRESETS):
            x1, y1, x2, y2 = easing.as_bezier(spec)
            p.setPen(QPen(theme.color(theme.TEXT, 0.5), 1))
            for (ax, ay), (hx, hy) in (((0, 0), (x1, y1)), ((1, 1), (x2, y2))):
                p.drawLine(self._to_widget(ax, ay), self._to_widget(hx, hy))
                p.setBrush(theme.color(theme.TEXT))
                p.drawEllipse(self._to_widget(hx, hy), 5, 5)
        p.setPen(theme.color(theme.MUTED))
        label = spec if isinstance(spec, str) else "[" + ", ".join(f"{v:.2f}" for v in spec) + "]"
        p.drawText(QPointF(box.left(), box.top() - 6), str(label))

    def mousePressEvent(self, event) -> None:
        segment = self.editor.segment()
        if segment is None:
            return
        x1, y1, x2, y2 = easing.as_bezier(segment[0].get("ease", "linear"))
        point = event.position()
        for index, (hx, hy) in enumerate(((x1, y1), (x2, y2))):
            if (self._to_widget(hx, hy) - point).manhattanLength() < 12:
                self._drag = index
                self._merge = f"curve-{self.editor.document.undo_stack.index()}"
                self._handles = [x1, y1, x2, y2]
                return

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        x, y = self._from_widget(event.position())
        x = min(max(x, 0.0), 1.0)
        y = min(max(y, -1.0), 2.0)
        handles = list(self._handles)
        handles[self._drag * 2] = round(x, 3)
        handles[self._drag * 2 + 1] = round(y, 3)
        self._handles = handles
        self.editor.apply(handles, merge=self._merge)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
