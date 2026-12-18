"""The widget timeline: the same keyframes, easing and curve editor as an avatar clip, laid
out by element. Rows are the animated properties of each element; keys move, take
an easing, and the playhead drives the preview in the editor."""
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from app.modules.widgets import animate
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio.timeline import TimelineView, _CurveCanvas
from app.ui.widgets.common import Combo

NAMES_W = 190
ROW_H = 22
RULER_H = 26
KEY_HIT = 7
SNAP_MS = 10.0
MARK_COLOR = "#FFB84D"
KEY_EASES = ("linear", "ease", "inOut", "out", "in", "outCubic", "inCubic", "outBack", "inBack", "outBounce", "outElastic",
             "hold")
ADD_LENGTH = 500.0


def prop_name(prop: str) -> str:
    return i18n.t(f"widgets.prop_{prop}")


def element_name(element: Dict[str, Any]) -> str:
    return element.get("name") or f"{i18n.t('widgets.element_' + element['type'])} · {element['id']}"


class _CurveHost:
    """What the shared curve canvas asks of its editor."""

    class _Stack:
        def __init__(self, host: "_CurveHost") -> None:
            self.host = host

        def index(self) -> int:
            return self.host.revision

    def __init__(self, model) -> None:
        self.model = model
        self.revision = 0
        self.document = self
        self.undo_stack = _CurveHost._Stack(self)

    def segment(self) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
        if self.model.widget is None or not self.model.keys:
            return None
        element_id, prop, t = sorted(self.model.keys, key=lambda r: r[2])[0]
        track = next((x for x in self.model.clip()["tracks"] if x["node"] == element_id and x["prop"] == prop), None)
        if track is None:
            return None
        keys = track["keys"]
        index = next((i for i, k in enumerate(keys) if abs(k["t"] - t) <= 1.0), None)
        if index is None or index + 1 >= len(keys):
            return None
        return keys[index], keys[index + 1]

    def apply(self, ease: Any, merge: Optional[str] = None) -> None:
        if self.model.keys:
            self.model.set_ease(self.model.keys, ease, merge=merge or "")


class WidgetTimeline(QWidget):
    def __init__(self, model) -> None:
        super().__init__()
        self.model = model
        self.ms_per_px: Optional[float] = None
        self.scroll_ms = 0.0
        self.scroll_y = 0
        self.folded: set = set()
        self._drag: Optional[Dict[str, Any]] = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        for signal in (model.changed, model.time_changed, model.keys_changed, model.selection):
            signal.connect(self.update)

    def _scale(self) -> float:
        if self.ms_per_px is None:
            usable = max(100.0, self.width() - NAMES_W - 24)
            self.ms_per_px = max(self.model.duration(), 100.0) * 1.04 / usable
        return self.ms_per_px

    def x_of(self, t: float) -> float:
        return NAMES_W + 8 + (t - self.scroll_ms) / self._scale()

    def t_of(self, x: float) -> float:
        return (x - NAMES_W - 8) * self._scale() + self.scroll_ms

    def rows(self) -> List[Dict[str, Any]]:
        widget = self.model.widget
        if widget is None:
            return []
        result = []
        for element in widget["elements"]:
            tracks = [t for t in widget["clip"]["tracks"] if t["node"] == element["id"]]
            result.append({"kind": "element", "element": element, "tracks": tracks})
            if element["id"] not in self.folded:
                result += [{"kind": "track", "element": element, "track": t} for t in tracks]
        return result

    def row_y(self, index: int) -> float:
        return RULER_H + index * ROW_H - self.scroll_y

    def _row_at(self, y: float) -> Optional[Dict[str, Any]]:
        index = int((y - RULER_H + self.scroll_y) // ROW_H)
        rows = self.rows()
        return rows[index] if 0 <= index < len(rows) and y >= RULER_H else None

    def _key_at(self, point: QPointF) -> Optional[Tuple[str, str, float]]:
        row = self._row_at(point.y())
        if row is None or row["kind"] != "track":
            return None
        for key in row["track"]["keys"]:
            if abs(self.x_of(key["t"]) - point.x()) <= KEY_HIT:
                return row["track"]["node"], row["track"]["prop"], key["t"]
        return None

    def _marker_at(self, point: QPointF) -> Optional[int]:
        if point.y() > RULER_H:
            return None
        for index, marker in enumerate(self.model.clip()["markers"] if self.model.widget else ()):
            if abs(self.x_of(marker["t"]) - point.x()) <= 6:
                return index
        return None

    def _snap(self, t: float, modifiers) -> float:
        return t if modifiers & Qt.AltModifier else round(t / SNAP_MS) * SNAP_MS

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.color(theme.SURFACE))
        if self.model.widget is None:
            return
        duration = self.model.duration()
        end_x = self.x_of(duration)
        p.fillRect(QRectF(end_x, 0, max(0.0, self.width() - end_x), self.height()), theme.color(theme.BG, 0.5))
        rows = self.rows()
        selected = set(self.model.keys)
        for index, row in enumerate(rows):
            y = self.row_y(index)
            if y + ROW_H < RULER_H or y > self.height():
                continue
            element = row["element"]
            if row["kind"] == "element":
                chosen = element["id"] == self.model.selected
                p.fillRect(QRectF(0, y, self.width(), ROW_H), theme.color(theme.ACCENT, 0.10 if chosen else 0.04))
                folded = element["id"] in self.folded
                if row["tracks"]:
                    TimelineView._paint_twisty(p, QPointF(12, y + ROW_H / 2), folded)
                p.setPen(theme.color(theme.TEXT))
                p.setFont(theme.font(8.5, QFont.DemiBold))
                p.drawText(QRectF(26, y, NAMES_W - 32, ROW_H), Qt.AlignVCenter,
                           p.fontMetrics().elidedText(element_name(element), Qt.ElideRight, NAMES_W - 32))
                for track in row["tracks"] if folded else ():
                    for key in track["keys"]:
                        p.setPen(QPen(theme.color(theme.BG), 1))
                        p.setBrush(theme.color(theme.MUTED))
                        TimelineView._paint_key(p, self.x_of(key["t"]), y + ROW_H / 2, "linear", 4.0)
                continue
            track = row["track"]
            p.setFont(theme.font(8.5))
            p.setPen(theme.color(theme.MUTED))
            label = prop_name(track["prop"]) + (f" ±{track['random']:g}" if track.get("random") else "")
            p.drawText(QRectF(26, y, NAMES_W - 34, ROW_H), Qt.AlignVCenter, label)
            keys, step = track["keys"], track["prop"] in animate.STEP_PROPS
            p.setPen(QPen(theme.color(theme.MUTED, 0.5), 1.4))
            for left, right in zip(keys, keys[1:]):
                if left.get("ease") != "hold" and not step and left["v"] != right["v"]:
                    p.drawLine(QPointF(self.x_of(left["t"]), y + ROW_H / 2), QPointF(self.x_of(right["t"]), y + ROW_H / 2))
            for key in keys:
                chosen = (track["node"], track["prop"], key["t"]) in selected
                p.setPen(QPen(theme.color(theme.BG), 1))
                p.setBrush(theme.color(theme.ACCENT if chosen else theme.TEXT))
                TimelineView._paint_key(p, self.x_of(key["t"]), y + ROW_H / 2, "hold" if step else key.get("ease", "linear"), 6.0)
        self._paint_ruler(p, duration)
        p.setPen(QPen(theme.color(theme.BORDER), 1))
        p.drawLine(QPointF(NAMES_W, 0), QPointF(NAMES_W, self.height()))
        x = self.x_of(self.model.time)
        p.setPen(QPen(theme.color(theme.DANGER), 1.5))
        p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
        p.setBrush(theme.color(theme.DANGER))
        p.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 8)]))

    def _paint_ruler(self, p: QPainter, duration: float) -> None:
        p.fillRect(QRectF(0, 0, self.width(), RULER_H), theme.color(theme.BG))
        p.setFont(theme.font(7.5))
        step = 100.0
        for candidate in (50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 30000):
            step = candidate
            if candidate / self._scale() >= 60:
                break
        t = int(self.scroll_ms // step) * step
        while self.x_of(t) < self.width():
            x = self.x_of(t)
            if x >= NAMES_W:
                p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1))
                p.drawLine(QPointF(x, RULER_H - 8), QPointF(x, RULER_H))
                p.setPen(theme.color(theme.MUTED))
                p.drawText(QPointF(x + 3, RULER_H - 10), f"{t / 1000:g}s")
            t += step
        for marker in self.model.clip()["markers"]:
            x = self.x_of(marker["t"])
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(MARK_COLOR))
            p.drawPolygon(QPolygonF([QPointF(x - 5, 2), QPointF(x + 5, 2), QPointF(x + 5, 10), QPointF(x, 15), QPointF(x - 5, 10)]))
            p.setPen(theme.color(MARK_COLOR))
            p.drawText(QPointF(x + 8, 11), marker["name"])

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            before = self.t_of(event.position().x())
            self.ms_per_px = max(0.05, min(200.0, self._scale() * (0.85 if event.angleDelta().y() > 0 else 1 / 0.85)))
            self.scroll_ms = before - (event.position().x() - NAMES_W - 8) * self._scale()
        elif event.modifiers() & Qt.ShiftModifier:
            self.scroll_ms -= event.angleDelta().y() * self._scale() * 0.5
        else:
            rows = len(self.rows()) * ROW_H
            self.scroll_y = int(max(0, min(max(0, rows - (self.height() - RULER_H)), self.scroll_y - event.angleDelta().y() / 4)))
        self.scroll_ms = max(-200.0, self.scroll_ms)
        self.update()

    def fit(self) -> None:
        self.ms_per_px = None
        self.scroll_ms = 0.0
        self.update()

    def resizeEvent(self, event) -> None:
        if self._drag is None:
            self.ms_per_px = None

    def mousePressEvent(self, event) -> None:
        if self.model.widget is None:
            return
        point = event.position()
        self.setFocus()
        if event.button() == Qt.RightButton:
            return
        if point.y() <= RULER_H and point.x() > NAMES_W:
            marker = self._marker_at(point)
            if marker is not None:
                self._drag = {"kind": "marker", "index": marker, "merge": f"marker:{marker}"}
                return
            self._drag = {"kind": "scrub"}
            self.model.set_time(self._snap(self.t_of(point.x()), Qt.NoModifier))
            return
        row = self._row_at(point.y())
        if point.x() <= NAMES_W:
            if row is not None:
                self.model.select(row["element"]["id"])
                if row["kind"] == "element" and point.x() < 24 and row["tracks"]:
                    ident = row["element"]["id"]
                    self.folded.symmetric_difference_update({ident})
                    self.update()
            return
        key = self._key_at(point)
        if key is not None:
            self.model.select(key[0])
            if event.modifiers() & Qt.ShiftModifier:
                self.model.select_keys([k for k in self.model.keys if k != key] if key in self.model.keys else self.model.keys + [key])
            elif key not in self.model.keys:
                self.model.select_keys([key])
            self._drag = {"kind": "keys", "start": self.t_of(point.x()), "refs": list(self.model.keys), "merge": f"keys:{id(event)}"}
            return
        self.model.select_keys([])
        if row is not None:
            self.model.select(row["element"]["id"])

    def mouseMoveEvent(self, event) -> None:
        drag, point = self._drag, event.position()
        if drag is None:
            return
        if drag["kind"] == "scrub":
            self.model.set_time(self._snap(self.t_of(point.x()), event.modifiers()))
        elif drag["kind"] == "marker":
            self.model.move_marker(drag["index"], self._snap(self.t_of(point.x()), event.modifiers()), merge=drag["merge"])
        elif drag["kind"] == "keys":
            delta = self._snap(self.t_of(point.x()), event.modifiers()) - self._snap(drag["start"], event.modifiers())
            if delta:
                moved = self.model.move_keys(drag["refs"], delta, merge=drag["merge"])
                drag["refs"], drag["start"] = moved, drag["start"] + (moved[0][2] - drag["refs"][0][2])
                self.model.select_keys(moved)

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None

    def mouseDoubleClickEvent(self, event) -> None:
        point = event.position()
        row = self._row_at(point.y())
        if point.x() <= NAMES_W or row is None or self.model.widget is None:
            return
        t = max(0.0, min(self.model.duration(), self._snap(self.t_of(point.x()), event.modifiers())))
        if row["kind"] == "track":
            element_id, prop = row["track"]["node"], row["track"]["prop"]
            sample = animate.pose(self.model.widget, t).get(element_id, {}).get(prop)
            self.model.set_key(element_id, prop, sample if sample is not None else self.model.value_at(element_id, prop), t=t)
            self.model.select_keys([(element_id, prop, t)])

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key_Delete, Qt.Key_Backspace) and self.model.keys:
            self.model.delete_keys(self.model.keys)
        elif key == Qt.Key_Space:
            self.model.toggle_play()
        elif key == Qt.Key_Home:
            self.model.set_time(0)
        elif key == Qt.Key_End:
            self.model.set_time(self.model.duration())
        elif key in (Qt.Key_Left, Qt.Key_Right):
            step = (100.0 if event.modifiers() & Qt.ShiftModifier else 1000.0 / animate.FPS) * (-1 if key == Qt.Key_Left else 1)
            self.model.set_time(self.model.time + step)
        elif key == Qt.Key_A and event.modifiers() & Qt.ControlModifier:
            self.model.select_keys([(t["node"], t["prop"], k["t"]) for t in self.model.clip()["tracks"] for k in t["keys"]])
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        if self.model.widget is None:
            return
        point = event.pos()
        position = QPointF(point)
        menu = QMenu(self)
        marker = self._marker_at(position)
        if point.y() <= RULER_H and point.x() > NAMES_W:
            t = self._snap(self.t_of(point.x()), Qt.NoModifier)
            if marker is not None:
                menus.item(menu, i18n.t("widgets.marker_rename"), lambda: self._rename_marker(marker))
                menus.item(menu, i18n.t("widgets.marker_delete"), lambda: self.model.remove_marker(marker))
            else:
                menus.item(menu, i18n.t("widgets.marker_add"), lambda: self._add_marker(t))
            menus.popup(menu, event.globalPos())
            return
        key = self._key_at(position)
        row = self._row_at(point.y())
        if key is not None:
            if key not in self.model.keys:
                self.model.select_keys([key])
            ease_menu = menu.addMenu(i18n.t("widgets.ease"))
            for name in KEY_EASES:
                label = i18n.t(f"keys.ease_{name}") if name in ("linear", "hold") else name
                menus.item(ease_menu, label, lambda n=name: self.model.set_ease(self.model.keys, n))
            menus.item(menu, i18n.t("widgets.keys_delete"), lambda: self.model.delete_keys(self.model.keys), icon="trash")
        elif row is not None and row["kind"] == "track":
            element_id, prop = row["track"]["node"], row["track"]["prop"]
            if prop in animate.NUMBER_PROPS:
                menus.item(menu, i18n.t("widgets.jitter"), lambda: self._jitter(element_id, prop, row["track"]["random"]))
            menus.item(menu, i18n.t("widgets.track_delete"), lambda: self.model.delete_track(element_id, prop), icon="trash")
        elif row is not None:
            element = row["element"]
            self.model.select(element["id"])
            self._element_menu(menu, element, row["tracks"])
        menus.popup(menu, event.globalPos())

    def _element_menu(self, menu: QMenu, element: Dict[str, Any], tracks: List[Dict[str, Any]]) -> None:
        used = {t["prop"] for t in tracks}
        add = menu.addMenu(i18n.t("widgets.track_add"))
        for prop in animate.ANIM_PROPS:
            if prop in used or (prop == "asset" and element["type"] != "image") or (
                    prop == "color" and element["type"] not in ("text", "shape", "progress")):
                continue
            menus.item(add, prop_name(prop), lambda p=prop: self._add_track(element, p))
        presets = menu.addMenu(i18n.t("widgets.preset"))
        for name in animate.PRESETS:
            menus.item(presets, i18n.t(f"widgets.preset_{name}"),
                       lambda n=name: self.model.apply_preset(element["id"], n, self.model.time, ADD_LENGTH))

    def _add_track(self, element: Dict[str, Any], prop: str) -> None:
        self.model.set_key(element["id"], prop, self.model.value_at(element["id"], prop))
        self.model.select_keys([(element["id"], prop, self.model.time if self.model.time > 1 else 0.0)])

    def _add_marker(self, t: float) -> None:
        name, ok = QInputDialog.getText(self, i18n.t("widgets.marker_add"), i18n.t("widgets.marker_name"), text="hit")
        if ok and name.strip():
            self.model.add_marker(name.strip(), t)

    def _rename_marker(self, index: int) -> None:
        current = self.model.clip()["markers"][index]["name"]
        name, ok = QInputDialog.getText(self, i18n.t("widgets.marker_rename"), i18n.t("widgets.marker_name"), text=current)
        if ok and name.strip():
            self.model.rename_marker(index, name.strip())

    def _jitter(self, element_id: str, prop: str, current: float) -> None:
        value, ok = QInputDialog.getDouble(self, i18n.t("widgets.jitter"), i18n.t("widgets.jitter_hint"), current, 0, 20000, 1)
        if ok:
            self.model.set_jitter(element_id, prop, value)


class WidgetTimelinePanel(QWidget):
    """Transport, the clip settings, the timeline and the curve of the selected key."""

    def __init__(self, model) -> None:
        super().__init__()
        self.model = model
        self.timeline = WidgetTimeline(model)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 4)
        bar.setSpacing(4)
        self.to_start = self._button("to_start", "widgets.to_start", lambda: model.set_time(0))
        self.play = self._button("play", "widgets.play", model.toggle_play)
        self.to_end = self._button("to_end", "widgets.to_end", lambda: model.set_time(model.duration()))
        for button in (self.to_start, self.play, self.to_end):
            bar.addWidget(button)
        self.clock = QLabel()
        self.clock.setFont(theme.mono_font(9))
        self.clock.setMinimumWidth(110)
        bar.addWidget(self.clock)
        self.autokey = QCheckBox(i18n.t("widgets.autokey"))
        self.autokey.setToolTip(i18n.t("widgets.autokey_hint"))
        self.autokey.toggled.connect(lambda on: setattr(model, "autokey", on))
        bar.addWidget(self.autokey)
        bar.addSpacing(8)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.3, 120)
        self.duration.setDecimals(2)
        self.duration.setSuffix(" s")
        self.duration.setToolTip(i18n.t("widgets.duration"))
        self.duration.editingFinished.connect(lambda: model.set_clip("duration", int(self.duration.value() * 1000)))
        bar.addWidget(self.duration)
        self.loop = Combo()
        self.loop.set_items([(i18n.t(f"widgets.loop_{m}"), m) for m in animate.LOOPS], "once")
        self.loop.setToolTip(i18n.t("widgets.loop"))
        self.loop.currentIndexChanged.connect(lambda _: model.set_clip("loop", self.loop.currentData())
                                              if model.widget and self.loop.currentData() != model.clip()["loop"] else None)
        bar.addWidget(self.loop)
        self.marker = self._button("plus", "widgets.marker_add", self._marker)
        self.fit = self._button("move", "events.fit", self.timeline.fit)
        bar.addWidget(self.marker)
        bar.addWidget(self.fit)
        bar.addStretch()
        root.addLayout(bar)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.timeline, 1)
        self.curve_host = _CurveHost(model)
        side = QWidget()
        side.setFixedWidth(210)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(6, 4, 6, 4)
        caption = QLabel(i18n.t("graph.ease_title"))
        caption.setObjectName("muted")
        caption.setWordWrap(True)
        side_layout.addWidget(caption)
        self.curve = _CurveCanvas(self.curve_host)
        self.curve.setMinimumSize(170, 130)
        side_layout.addWidget(self.curve, 1)
        body.addWidget(side)
        root.addLayout(body, 1)
        self.side = side
        for signal in (model.changed, model.keys_changed):
            signal.connect(self._sync)
        model.time_changed.connect(self._sync_time)
        model.playing_changed.connect(self._sync_play)
        self._sync()

    def _button(self, icon: str, tip: str, slot) -> QPushButton:
        button = QPushButton()
        button.setObjectName("flat")
        button.setIcon(icons.icon(icon, theme.TEXT))
        button.setToolTip(i18n.t(tip))
        button.setFixedSize(28, 26)
        button.clicked.connect(lambda _=False: slot())
        return button

    def _marker(self) -> None:
        if self.model.widget is not None:
            self.timeline._add_marker(self.model.time)

    def _sync(self) -> None:
        widget = self.model.widget
        self.curve_host.revision += 1
        self.curve.update()
        self.timeline.setEnabled(widget is not None)
        if widget is None:
            return
        self.duration.blockSignals(True)
        self.duration.setValue(widget["clip"]["duration"] / 1000.0)
        self.duration.blockSignals(False)
        self.loop.blockSignals(True)
        self.loop.set_items([(i18n.t(f"widgets.loop_{m}"), m) for m in animate.LOOPS], widget["clip"]["loop"])
        self.loop.blockSignals(False)
        self._sync_time()

    def _sync_time(self) -> None:
        self.clock.setText(f"{self.model.time / 1000:6.2f} / {self.model.duration() / 1000:.2f} s")

    def _sync_play(self) -> None:
        self.play.setIcon(icons.icon("pause" if self.model.playing else "play", theme.TEXT))
