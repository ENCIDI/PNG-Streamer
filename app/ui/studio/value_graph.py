"""The value graph (Curves tab): numeric tracks of the clip drawn as curves of
value over time, like the Spline editor of Fusion or the Graph editor of
After Effects. Keys are points: drag them in time and value, box-select,
double click adds a key on a curve. Each track is normalized to its own range
so position and opacity fit one view; the selected track can be shown alone."""
import copy
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.studio import clips as cl
from app.ui import i18n, theme
from app.ui.studio import menus
from app.ui.studio import edit_ops as ops
from app.ui.studio.controller import StudioController

COLORS = ("#C8F65A", "#5AC8FA", "#FFB547", "#B58CFF", "#FF7AC6", "#4CD9A0", "#F5D547", "#FF6B6B")
LEFT, TOP, BOTTOM, RIGHT = 54.0, 18.0, 22.0, 14.0
HIT = 7.0
Ref = Tuple[str, str, float]


class ValueGraph(QWidget):
    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._drag: Optional[Dict[str, Any]] = None
        self.document.changed.connect(lambda *_: self.update())
        self.document.selection_changed.connect(self.update)
        controller.playhead_changed.connect(self.update)

    # --- data ---------------------------------------------------------------------------
    def tracks(self) -> List[Dict[str, Any]]:
        """Numeric tracks to draw: those of the selected layers (all if none)."""
        clip = self.controller.clip()
        if clip is None:
            return []
        numeric = [t for t in clip["tracks"] if not cl.is_step(t["prop"]) and len(t["keys"]) > 0]
        chosen = set(self.document.selected_nodes())
        selected_tracks = {(r[0], r[1]) for r in self.document.selected("keys") or ()}
        if selected_tracks:
            numeric = [t for t in numeric if (t["node"], t["prop"]) in selected_tracks] or numeric
        elif chosen:
            numeric = [t for t in numeric if t["node"] in chosen] or numeric
        return numeric

    @staticmethod
    def _range(track: Dict[str, Any]) -> Tuple[float, float]:
        values = []
        for key in track["keys"]:
            try:
                values.append(float(key["v"]))
            except (TypeError, ValueError):
                continue
        low, high = (min(values), max(values)) if values else (0.0, 1.0)
        if high - low < 1e-6:
            pad = max(abs(high) * 0.1, 0.5)
            return low - pad, high + pad
        pad = (high - low) * 0.12
        return low - pad, high + pad

    def _plot(self) -> QRectF:
        return QRectF(LEFT, TOP, max(self.width() - LEFT - RIGHT, 10), max(self.height() - TOP - BOTTOM, 10))

    def _duration(self) -> float:
        clip = self.controller.clip()
        return float(clip["duration"]) if clip else 1000.0

    def to_widget(self, t: float, value: float, rng: Tuple[float, float]) -> QPointF:
        plot = self._plot()
        low, high = rng
        x = plot.left() + t / self._duration() * plot.width()
        y = plot.bottom() - (value - low) / (high - low) * plot.height()
        return QPointF(x, y)

    def from_widget(self, point: QPointF, rng: Tuple[float, float]) -> Tuple[float, float]:
        plot = self._plot()
        low, high = rng
        t = (point.x() - plot.left()) / plot.width() * self._duration()
        value = low + (plot.bottom() - point.y()) / plot.height() * (high - low)
        return t, value

    def _key_at(self, point: QPointF) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        for track in self.tracks():
            rng = self._range(track)
            for key in track["keys"]:
                p = self.to_widget(float(key["t"]), float(key["v"]), rng)
                if abs(p.x() - point.x()) <= HIT and abs(p.y() - point.y()) <= HIT:
                    return track, key
        return None

    # --- painting -----------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.color(theme.SURFACE))
        plot = self._plot()
        tracks = self.tracks()
        if self.controller.clip() is None or not tracks:
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(self.rect()), Qt.AlignCenter | Qt.TextWordWrap, i18n.t("graph.empty"))
            return
        p.setPen(QPen(theme.color(theme.TEXT, 0.05), 1))
        for i in range(1, 4):
            y = plot.top() + plot.height() * i / 4
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        duration = self._duration()
        step = next(v for v in (25, 50, 100, 200, 250, 500, 1000, 2000, 5000) if v / duration * plot.width() >= 60)
        p.setFont(theme.font(7.5))
        t = 0
        while t <= duration:
            x = plot.left() + t / duration * plot.width()
            p.setPen(QPen(theme.color(theme.TEXT, 0.05), 1))
            p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
            p.setPen(theme.color(theme.FAINT))
            p.drawText(QPointF(x + 2, self.height() - 6), f"{t}")
            t += step
        selected: Set[Ref] = set(self.document.selected("keys") or ())
        nodes = {n["id"]: n.get("name") or n["id"] for n in self.document.doc["nodes"]}
        from app.ui.studio.timeline import prop_label

        legend_y = plot.top() + 4
        for index, track in enumerate(tracks):
            color = theme.color(COLORS[index % len(COLORS)])
            rng = self._range(track)
            keys = track["keys"]
            path = QPainterPath()
            samples = max(int(plot.width() / 3), 40)
            for i in range(samples + 1):
                t = duration * i / samples
                value = cl.sample_keys(keys, t, False)
                try:
                    point = self.to_widget(t, float(value), rng)
                except (TypeError, ValueError):
                    continue
                if i == 0:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
            p.setPen(QPen(color, 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            for key in keys:
                point = self.to_widget(float(key["t"]), float(key["v"]), rng)
                is_selected = (track["node"], track["prop"], float(key["t"])) in selected or \
                              (track["node"], track["prop"], key["t"]) in selected
                p.setPen(QPen(theme.color(theme.BG), 1.5))
                p.setBrush(theme.color(theme.TEXT) if is_selected else color)
                p.drawEllipse(point, 5.5 if is_selected else 4.5, 5.5 if is_selected else 4.5)
            # legend with this track's range
            p.setFont(theme.font(7.5, QFont.DemiBold))
            p.setPen(color)
            label = f"{nodes.get(track['node'], track['node'])} › {prop_label(track['prop'])}  ({rng[0]:.3g} … {rng[1]:.3g})"
            p.drawText(QPointF(plot.left() + 8, legend_y + 10), label)
            legend_y += 14
        x = plot.left() + self.controller.playhead / duration * plot.width()
        p.setPen(QPen(theme.color(theme.DANGER), 1.5))
        p.drawLine(QPointF(x, plot.top() - 6), QPointF(x, plot.bottom()))
        if self._drag and self._drag["kind"] == "box":
            p.setPen(QPen(theme.color(theme.ACCENT, 0.8), 1, Qt.DashLine))
            p.setBrush(theme.color(theme.ACCENT, 0.08))
            p.drawRect(QRectF(self._drag["start"], self._drag["now"]).normalized())
        # value scale of the first track on the left
        rng = self._range(tracks[0])
        p.setFont(theme.font(7.5))
        p.setPen(theme.color(theme.FAINT))
        for i in range(5):
            value = rng[0] + (rng[1] - rng[0]) * i / 4
            y = plot.bottom() - plot.height() * i / 4
            p.drawText(QRectF(2, y - 8, LEFT - 8, 16), Qt.AlignRight | Qt.AlignVCenter, f"{value:.3g}")

    # --- mouse ----------------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        self.setFocus()
        clip = self.controller.clip()
        if clip is None or event.button() != Qt.LeftButton:
            return
        point = event.position()
        hit = self._key_at(point)
        selected: Set[Ref] = set(self.document.selected("keys") or ())
        if hit is None:
            if point.y() > self.height() - BOTTOM:  # the time ruler scrubs
                self.controller.set_playhead(self.from_widget(point, (0, 1))[0])
                self._drag = {"kind": "scrub"}
                return
            self._drag = {"kind": "box", "start": point, "now": point, "additive": bool(event.modifiers() & Qt.ShiftModifier)}
            return
        track, key = hit
        ref = (track["node"], track["prop"], key["t"])
        if event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier):
            selected ^= {ref}
        elif ref not in selected:
            selected = {ref}
        self.document.select("keys", selected)
        self._drag = {
            "kind": "keys", "start": point, "origin": copy.deepcopy(clip["tracks"]), "refs": set(selected),
            "ranges": {(t["node"], t["prop"]): self._range(t) for t in self.tracks()},
            "merge": f"graph-{self.document.undo_stack.index()}", "axis": None,
        }

    def mouseMoveEvent(self, event) -> None:
        drag = self._drag
        point = event.position()
        if drag is None:
            self.setCursor(Qt.SizeAllCursor if self._key_at(point) else Qt.ArrowCursor)
            return
        clip = self.controller.clip()
        if clip is None:
            return
        if drag["kind"] == "scrub":
            self.controller.set_playhead(max(0.0, self.from_widget(point, (0, 1))[0]))
            return
        if drag["kind"] == "box":
            drag["now"] = point
            self.update()
            return
        delta = point - drag["start"]
        if event.modifiers() & Qt.ShiftModifier and drag["axis"] is None and delta.manhattanLength() > 6:
            drag["axis"] = "t" if abs(delta.x()) > abs(delta.y()) else "v"
        if not event.modifiers() & Qt.ShiftModifier:
            drag["axis"] = None
        plot = self._plot()
        dt = 0.0 if drag["axis"] == "v" else delta.x() / plot.width() * self._duration()
        tracks = copy.deepcopy(drag["origin"])
        moved: Set[Ref] = set()
        duration = self._duration()
        for track in tracks:
            refs = [r for r in drag["refs"] if r[0] == track["node"] and r[1] == track["prop"]]
            if not refs:
                continue
            low, high = drag["ranges"].get((track["node"], track["prop"]), (0.0, 1.0))
            dv = 0.0 if drag["axis"] == "t" else -delta.y() / plot.height() * (high - low)
            for key in track["keys"]:
                if any(abs(float(key["t"]) - r[2]) <= ops.KEY_EPSILON for r in refs):
                    key["t"] = round(max(0.0, min(duration, float(key["t"]) + dt)))
                    try:
                        key["v"] = round(float(key["v"]) + dv, 4)
                    except (TypeError, ValueError):
                        pass
                    moved.add((track["node"], track["prop"], key["t"]))
            track["keys"] = sorted(track["keys"], key=lambda k: k["t"])
        self.document.set(("clips", clip["id"], "tracks"), tracks, text="edit keys", merge=drag["merge"])
        self.document.selection["keys"] = moved

    def mouseReleaseEvent(self, event) -> None:
        drag, self._drag = self._drag, None
        if drag and drag["kind"] == "box":
            rect = QRectF(drag["start"], drag["now"]).normalized()
            found: Set[Ref] = set(self.document.selected("keys") or ()) if drag["additive"] else set()
            for track in self.tracks():
                rng = self._range(track)
                for key in track["keys"]:
                    if rect.contains(self.to_widget(float(key["t"]), float(key["v"]), rng)):
                        found.add((track["node"], track["prop"], key["t"]))
            self.document.select("keys", found, focus=bool(found))
        elif drag and drag["kind"] == "keys":
            self.document.select("keys", set(self.document.selection["keys"]))
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:
        """Add a key on the nearest curve at that time."""
        clip = self.controller.clip()
        if clip is None:
            return
        point = event.position()
        best = None
        for track in self.tracks():
            rng = self._range(track)
            t, _ = self.from_widget(point, rng)
            value = cl.sample_keys(track["keys"], t, False)
            try:
                distance = abs(self.to_widget(t, float(value), rng).y() - point.y())
            except (TypeError, ValueError):
                continue
            if distance < 14 and (best is None or distance < best[0]):
                best = (distance, track, t, value)
        if best is not None:
            _, track, t, value = best
            ops.set_key(self.document, clip["id"], track["node"], track["prop"], round(t), round(float(value), 4))
            self.document.select("keys", {(track["node"], track["prop"], round(t))})

    def contextMenuEvent(self, event) -> None:
        from PySide6.QtWidgets import QMenu

        from app.ui import i18n

        clip = self.controller.clip()
        if clip is None:
            return
        point = QPointF(event.pos())
        hit = self._key_at(point)
        menu = QMenu(self)
        if hit is not None:
            track, key = hit
            ref = (track["node"], track["prop"], key["t"])
            if ref not in (self.document.selected("keys") or set()):
                self.document.select("keys", {ref})
            refs = set(self.document.selected("keys"))
            menus.title(menu, i18n.t("timeline.keys_selected", count=len(refs)))
            ease_menu = menu.addMenu(i18n.t("studio.ease"))
            from app.studio import easing

            for name in easing.PRESET_NAMES:
                label = i18n.t(f"keys.ease_{name}") if name in ("linear", "hold") else name
                menus.item(ease_menu, label, lambda n=name: ops.set_ease(self.document, clip["id"], refs, n))
            menus.item(menu, i18n.t("timeline.playhead_to_key"), lambda: self.controller.set_playhead(key["t"]), "play")
            menu.addSeparator()
            menus.item(menu, i18n.t("studio.delete"), lambda: ops.delete_keys(self.document, clip["id"], refs),
                       "trash", "Del", danger=True)
        else:
            menus.item(menu, i18n.t("studio.add_key_here"), lambda: self.mouseDoubleClickEvent(_PointEvent(point)), "key")
        menus.popup(menu, event.globalPos())

    def keyPressEvent(self, event) -> None:
        clip = self.controller.clip()
        if clip is not None and event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.document.selected("keys"):
            ops.delete_keys(self.document, clip["id"], self.document.selected("keys"))
            return
        super().keyPressEvent(event)


class _PointEvent:
    """A stand-in mouse event for "Add a key here" from the context menu."""

    def __init__(self, point: QPointF):
        self._point = point

    def position(self) -> QPointF:
        return self._point
