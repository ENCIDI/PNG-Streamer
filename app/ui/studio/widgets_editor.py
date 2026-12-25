"""The widget editor: a list of widgets, the widget drawn at its real size, and the
properties of the widget or of the selected element. Saved at once; open copies
in OBS redraw by themselves."""
import copy
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGraphicsItem, QGraphicsObject, QGraphicsScene, QGridLayout,
    QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)

from app.modules import storage_manager as sm
from app.modules.chat_style import FONTS
from app.modules.widgets import animate, runtime, store
from app.ui import i18n, icons, theme
from app.ui.studio.widget_timeline import WidgetTimelinePanel, prop_name
from app.ui.studio.widget_render import COLOR_FIELD, AssetCache, paint_element, pose_origin, pose_transform, posed
from app.ui.widgets import dialogs
from app.ui.widgets.common import ColorButton, Combo, muted

HANDLE = 10
KEY_EPSILON = 1.0
KeyRef = Tuple[str, str, float]
UNDO_LIMIT = 80
COLOR_KEYS = ("color", "stroke", "fill", "border", "back")


def parse_variants(text: str) -> List[Dict[str, Any]]:
    """Lines like "amount >= 1000: t.color=#FF0000; img.asset=big.png"."""
    variants = []
    for line in (text or "").splitlines():
        if ":" not in line:
            continue
        condition, changes = line.split(":", 1)
        parts = condition.split()
        if len(parts) < 3:
            continue
        override: Dict[str, Dict[str, Any]] = {}
        for change in changes.split(";"):
            if "=" not in change or "." not in change.split("=", 1)[0]:
                continue
            target, value = change.split("=", 1)
            element, prop = target.strip().split(".", 1)
            value = value.strip()
            try:
                parsed: Any = float(value) if value.replace(".", "", 1).lstrip("-").isdigit() else value
            except ValueError:
                parsed = value
            override.setdefault(element.strip(), {})[prop.strip()] = parsed
        if override:
            variants.append({"when": {"field": parts[0], "op": parts[1], "value": " ".join(parts[2:])},
                             "override": override})
    return variants


def format_variants(variants: List[Dict[str, Any]]) -> str:
    lines = []
    for variant in variants:
        when = variant["when"]
        changes = "; ".join(f"{element}.{prop}={value}" for element, props in variant["override"].items()
                            for prop, value in props.items())
        lines.append(f"{when['field']} {when['op']} {when['value']}: {changes}")
    return "\n".join(lines)


def parse_fields(text: str) -> Dict[str, Any]:
    fields = {}
    for line in (text or "").splitlines():
        if "=" not in line:
            continue
        key, value = (x.strip() for x in line.split("=", 1))
        try:
            fields[key] = int(value) if value.lstrip("-").isdigit() else float(value)
        except ValueError:
            fields[key] = value
    return fields


class WidgetModel(QObject):
    changed = Signal()
    selection = Signal()
    time_changed = Signal()
    playing_changed = Signal()
    keys_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.widget: Optional[Dict[str, Any]] = None
        self.selected: Optional[str] = None
        self.time = 0.0
        self.playing = False
        self.autokey = False
        self.keys: List[KeyRef] = []
        self._direction = 1
        self._last_tick = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(16)
        self._clock.timeout.connect(self._tick)
        self._undo: List[str] = []
        self._redo: List[str] = []
        self._merge = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self.save_now)

    def open(self, widget_id: Optional[str]) -> None:
        self.save_now()
        self.pause()
        self.widget = store.load(widget_id) if widget_id else None
        self.selected = None
        self.time = 0.0
        self.keys = []
        self._undo.clear()
        self._redo.clear()
        self.changed.emit()
        self.selection.emit()
        self.time_changed.emit()
        self.keys_changed.emit()

    def element(self, element_id: Optional[str]) -> Optional[Dict[str, Any]]:
        if self.widget is None:
            return None
        return next((e for e in self.widget["elements"] if e["id"] == element_id), None)

    def edit(self, change, merge: str = "") -> None:
        if self.widget is None:
            return
        if not merge or merge != self._merge:
            self._undo.append(json.dumps(self.widget))
            del self._undo[:-UNDO_LIMIT]
            self._redo.clear()
        self._merge = merge
        change(self.widget)
        self.widget = store.normalize(self.widget, self.widget["id"])
        self._timer.start()
        self.changed.emit()

    def undo(self) -> None:
        self._step(self._undo, self._redo)

    def redo(self) -> None:
        self._step(self._redo, self._undo)

    def _step(self, source: List[str], target: List[str]) -> None:
        if not source or self.widget is None:
            return
        target.append(json.dumps(self.widget))
        self.widget = store.normalize(json.loads(source.pop()), self.widget["id"])
        self._merge = ""
        self._timer.start()
        self.changed.emit()

    def save_now(self) -> None:
        self._timer.stop()
        if self.widget is not None:
            store.save(self.widget)
            runtime.widgets.refresh(self.widget["id"])

    def select(self, element_id: Optional[str]) -> None:
        if element_id != self.selected:
            self.selected = element_id
            self.selection.emit()

    def clip(self) -> Dict[str, Any]:
        return self.widget["clip"]

    def duration(self) -> float:
        return float(self.widget["clip"]["duration"]) if self.widget else 0.0

    def set_time(self, ms: float) -> None:
        ms = max(0.0, min(self.duration(), float(ms)))
        if ms != self.time:
            self.time = ms
            self.time_changed.emit()

    def play(self) -> None:
        if self.widget is None:
            return
        if self.time >= self.duration():
            self.time = 0.0
        self.playing, self._direction, self._last_tick = True, 1, time.monotonic()
        self._clock.start()
        self.playing_changed.emit()

    def pause(self) -> None:
        if self.playing:
            self.playing = False
            self._clock.stop()
            self.playing_changed.emit()

    def toggle_play(self) -> None:
        self.pause() if self.playing else self.play()

    def _tick(self) -> None:
        now = time.monotonic()
        step = (now - self._last_tick) * 1000.0 * self._direction
        self._last_tick = now
        end, mode = self.duration(), self.clip()["loop"]
        position = self.time + step
        if mode == "loop":
            position %= max(end, 1.0)
        elif mode == "pingpong" and (position > end or position < 0):
            self._direction = -self._direction
            position = max(0.0, min(end, end - (position - end) if position > end else -position))
        elif position >= end or position < 0:
            self.time = max(0.0, min(end, position))
            self.time_changed.emit()
            self.pause()
            return
        self.time = position
        self.time_changed.emit()

    def pose(self) -> Dict[str, Dict[str, Any]]:
        return animate.pose(self.widget, self.time) if self.widget else {}

    def value_at(self, element_id: str, prop: str) -> Any:
        """What an element property shows at the playhead: its animated value or its resting one."""
        current = self.pose().get(element_id, {})
        if prop in current:
            return current[prop]
        element = self.element(element_id)
        return animate.rest_values(element)[prop] if element else None

    def has_track(self, element_id: str, prop: str) -> bool:
        return self.widget is not None and any(t["node"] == element_id and t["prop"] == prop
                                               for t in self.clip()["tracks"])

    def key_at(self, element_id: str, prop: str, t: Optional[float] = None) -> bool:
        if self.widget is None:
            return False
        t = self.time if t is None else t
        return any(tr["node"] == element_id and tr["prop"] == prop and any(abs(k["t"] - t) <= KEY_EPSILON for k in tr["keys"])
                   for tr in self.clip()["tracks"])

    def select_keys(self, refs: List[KeyRef]) -> None:
        self.keys = list(refs)
        self.keys_changed.emit()

    @staticmethod
    def _track(widget: Dict[str, Any], element_id: str, prop: str, create: bool = False) -> Optional[Dict[str, Any]]:
        found = next((t for t in widget["clip"]["tracks"] if t["node"] == element_id and t["prop"] == prop), None)
        if found is None and create:
            found = {"node": element_id, "prop": prop, "keys": [], "random": 0.0}
            widget["clip"]["tracks"].append(found)
        return found

    def set_key(self, element_id: str, prop: str, value: Any, t: Optional[float] = None, ease: Any = None,
                merge: str = "") -> None:
        """A key at time t (the playhead by default); a new track also keeps the resting value at the start."""
        if self.widget is None or self.element(element_id) is None:
            return
        at = max(0.0, min(self.duration(), self.time if t is None else float(t)))
        rest = animate.rest_values(self.element(element_id))[prop]

        def change(widget: Dict[str, Any]) -> None:
            fresh = self._track(widget, element_id, prop) is None
            track = self._track(widget, element_id, prop, True)
            if fresh and at > KEY_EPSILON:
                track["keys"].append({"t": 0.0, "v": rest, "ease": "linear"})
            for key in track["keys"]:
                if abs(key["t"] - at) <= KEY_EPSILON:
                    key["v"] = value
                    if ease is not None:
                        key["ease"] = ease
                    return
            track["keys"].append({"t": at, "v": value, "ease": ease or "linear"})
            track["keys"].sort(key=lambda k: k["t"])

        self.edit(change, merge=merge)

    def set_prop(self, element_id: str, prop: str, value: Any, merge: str = "") -> None:
        """Edit an animatable property: a key when it is animated (or auto-key is on), else its resting value."""
        element = self.element(element_id)
        if element is None:
            return
        based = prop in ("x", "y", "opacity", "color", "asset")
        if prop in animate.ANIM_PROPS and (self.has_track(element_id, prop) or self.autokey or not based):
            self.set_key(element_id, prop, value, merge=merge)
            return
        field = COLOR_FIELD.get(element["type"], "color") if prop == "color" else prop
        self.edit(lambda widget: self.element(element_id).__setitem__(field, value), merge=merge or f"{element_id}:{field}")

    def toggle_key(self, element_id: str, prop: str) -> None:
        if self.key_at(element_id, prop):
            self.delete_keys([(element_id, prop, self.time)])
        else:
            self.set_key(element_id, prop, self.value_at(element_id, prop))

    def delete_keys(self, refs: List[KeyRef]) -> None:
        def change(widget: Dict[str, Any]) -> None:
            for element_id, prop, t in refs:
                track = self._track(widget, element_id, prop)
                if track is not None:
                    track["keys"] = [k for k in track["keys"] if abs(k["t"] - t) > KEY_EPSILON]
            widget["clip"]["tracks"] = [t for t in widget["clip"]["tracks"] if t["keys"]]

        self.edit(change)
        self.select_keys([])

    def move_keys(self, refs: List[KeyRef], delta: float, merge: str = "") -> List[KeyRef]:
        low = min(t for _, _, t in refs) + delta
        high = max(t for _, _, t in refs) + delta
        delta += -low if low < 0 else (self.duration() - high if high > self.duration() else 0)
        moved = [(e, p, t + delta) for e, p, t in refs]

        def change(widget: Dict[str, Any]) -> None:
            for element_id, prop, t in refs:
                track = self._track(widget, element_id, prop)
                for key in track["keys"] if track else ():
                    if abs(key["t"] - t) <= KEY_EPSILON:
                        key["t"] = t + delta
                        break
            for track in widget["clip"]["tracks"]:
                track["keys"].sort(key=lambda k: k["t"])

        self.edit(change, merge=merge)
        return moved

    def set_ease(self, refs: List[KeyRef], ease: Any, merge: str = "") -> None:
        def change(widget: Dict[str, Any]) -> None:
            for element_id, prop, t in refs:
                track = self._track(widget, element_id, prop)
                for key in track["keys"] if track else ():
                    if abs(key["t"] - t) <= KEY_EPSILON:
                        key["ease"] = ease

        self.edit(change, merge=merge)

    def delete_track(self, element_id: str, prop: str) -> None:
        self.edit(lambda widget: widget["clip"].__setitem__("tracks", [
            t for t in widget["clip"]["tracks"] if not (t["node"] == element_id and t["prop"] == prop)]))
        self.select_keys([])

    def set_jitter(self, element_id: str, prop: str, amount: float) -> None:
        def change(widget: Dict[str, Any]) -> None:
            track = self._track(widget, element_id, prop)
            if track is not None:
                track["random"] = amount

        self.edit(change, merge=f"jitter:{element_id}:{prop}")

    def add_marker(self, name: str, t: Optional[float] = None) -> None:
        at = self.time if t is None else t
        self.edit(lambda widget: widget["clip"]["markers"].append({"t": at, "name": name}))

    def remove_marker(self, index: int) -> None:
        self.edit(lambda widget: widget["clip"]["markers"].pop(index))

    def rename_marker(self, index: int, name: str) -> None:
        self.edit(lambda widget: widget["clip"]["markers"][index].__setitem__("name", name))

    def move_marker(self, index: int, t: float, merge: str = "") -> None:
        def change(widget: Dict[str, Any]) -> None:
            widget["clip"]["markers"][index]["t"] = max(0.0, min(widget["clip"]["duration"], t))

        self.edit(change, merge=merge)

    def set_clip(self, key: str, value: Any) -> None:
        self.edit(lambda widget: widget["clip"].__setitem__(key, value), merge=f"clip:{key}")

    def apply_preset(self, element_id: str, name: str, start: float, length: float) -> None:
        self.edit(lambda widget: animate.apply_preset(widget, element_id, name, start, length))

    def add_element(self, kind: str) -> None:
        if self.widget is None:
            return
        w, h = self.widget["size"]
        element = store.normalize_element({"type": kind})
        element["x"], element["y"] = (w - element["w"]) / 2, (h - element["h"]) / 2
        if kind == "text":
            element["template"] = "{name}"
        self.edit(lambda widget: widget["elements"].append(element))
        self.select(element["id"])

    def delete_selected(self) -> None:
        if self.selected:
            chosen = self.selected
            self.edit(lambda widget: widget.__setitem__("elements", [e for e in widget["elements"] if e["id"] != chosen]))
            self.select(None)

    def move_layer(self, step: int) -> None:
        if not self.selected:
            return
        chosen = self.selected

        def change(widget):
            elements = widget["elements"]
            index = next(i for i, e in enumerate(elements) if e["id"] == chosen)
            target = max(0, min(len(elements) - 1, index + step))
            elements.insert(target, elements.pop(index))

        self.edit(change)


class ElementItem(QGraphicsObject):
    def __init__(self, view: "WidgetView", element: Dict[str, Any]) -> None:
        super().__init__()
        self.view = view
        self.element = element
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable | QGraphicsItem.ItemSendsGeometryChanges)
        self.setPos(element["x"], element["y"])
        self._resizing = False
        self.pose: Dict[str, Any] = {}

    def apply_pose(self, pose: Optional[Dict[str, Any]]) -> None:
        self.pose = pose or {}
        self.setPos(pose_origin(self.element, self.pose))
        self.setTransform(pose_transform(self.element, self.pose))
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(-2, -2, self.element["w"] + 4 + HANDLE, self.element["h"] + 4 + HANDLE)

    def paint(self, p: QPainter, option, widget=None) -> None:
        resolved = self.view.resolved.get(self.element["id"], self.element)
        drawn = {**posed(resolved, self.pose), "x": 0, "y": 0}
        if self.pose.get("visible", 1):
            paint_element(p, self.view.model.widget["id"], drawn, self.view.cache)
        rect = QRectF(0, 0, self.element["w"], self.element["h"])
        if not self.pose.get("visible", 1):
            p.setPen(QPen(theme.color(theme.MUTED), 1, Qt.DotLine))
            p.drawRect(rect)
        if self.element["type"] == "sound":
            p.setPen(QPen(theme.color(theme.MUTED), 1, Qt.DashLine))
            p.drawRoundedRect(rect, 8, 8)
            icons.paint(p, "speak", rect.adjusted(rect.width() / 4, rect.height() / 4, -rect.width() / 4,
                                                  -rect.height() / 4), theme.MUTED)
        if self.isSelected():
            p.setPen(QPen(theme.color(theme.ACCENT), 1.5 / max(0.1, self.view.transform().m11())))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect)
            p.setBrush(theme.color(theme.ACCENT))
            size = HANDLE / max(0.1, self.view.transform().m11())
            p.drawRect(QRectF(rect.right() - size / 2, rect.bottom() - size / 2, size, size))
        elif self.view.underMouse():
            p.setPen(QPen(QColor(200, 246, 90, 60), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(rect)

    def _on_handle(self, point: QPointF) -> bool:
        size = HANDLE / max(0.1, self.view.transform().m11())
        return abs(point.x() - self.element["w"]) <= size and abs(point.y() - self.element["h"]) <= size

    def mousePressEvent(self, event) -> None:
        if self.isSelected() and self._on_handle(event.pos()):
            self._resizing = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resizing:
            self.prepareGeometryChange()
            self.element["w"] = max(8.0, round(event.pos().x()))
            self.element["h"] = max(8.0, round(event.pos().y()))
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._resizing = False
        super().mouseReleaseEvent(event)
        element_id = self.element["id"]
        x, y = round(self.pos().x()), round(self.pos().y())
        w, h = self.element["w"], self.element["h"]
        model = self.view.model
        current = model.element(element_id)
        if current is None:
            return
        if (current["w"], current["h"]) != (w, h):
            model.edit(lambda widget: model.element(element_id).update(w=w, h=h))
        shown = animate.rest_values(current) | model.pose().get(element_id, {})
        for prop, value in (("x", x), ("y", y)):
            if round(shown[prop]) != value:
                model.set_prop(element_id, prop, value)


class WidgetView(QGraphicsView):
    def __init__(self, model: WidgetModel) -> None:
        super().__init__()
        self.model = model
        self.scene_ = QGraphicsScene(self)
        self.setScene(self.scene_)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.cache = AssetCache()
        self.items_: Dict[str, ElementItem] = {}
        self.resolved: Dict[str, Dict[str, Any]] = {}
        self._rebuilding = False
        self.scene_.selectionChanged.connect(self._selected)
        model.changed.connect(self.rebuild)
        model.selection.connect(self._sync_selection)
        model.time_changed.connect(self.apply_poses)

    def drawBackground(self, p: QPainter, rect: QRectF) -> None:
        p.fillRect(rect, theme.color("#0B0C10"))
        widget = self.model.widget
        if widget is None:
            return
        area = QRectF(0, 0, widget["size"][0], widget["size"][1])
        step = 32
        p.save()
        p.setClipRect(area)
        light, dark = QColor("#1E2027"), QColor("#16181E")
        for y in range(0, int(area.height()) + step, step):
            for x in range(0, int(area.width()) + step, step):
                p.fillRect(QRectF(x, y, step, step), light if (x // step + y // step) % 2 else dark)
        p.restore()
        p.setPen(QPen(theme.color(theme.BORDER_STRONG), 1))
        p.drawRect(area)

    def rebuild(self) -> None:
        self._rebuilding = True
        self.scene_.clear()
        self.items_ = {}
        widget = self.model.widget
        if widget is None:
            self._rebuilding = False
            self.viewport().update()
            return
        self.cache.clear()
        self.resolved = {e["id"]: e for e in runtime.resolve(widget, widget["sample"])}
        poses = self.model.pose()
        self.scene_.setSceneRect(QRectF(-400, -400, widget["size"][0] + 800, widget["size"][1] + 800))
        for element in widget["elements"]:
            item = ElementItem(self, copy.deepcopy(element))
            item.apply_pose(poses.get(element["id"]))
            self.scene_.addItem(item)
            self.items_[element["id"]] = item
        self._rebuilding = False
        self._sync_selection()
        self.viewport().update()

    def apply_poses(self) -> None:
        poses = self.model.pose()
        for element_id, item in self.items_.items():
            item.apply_pose(poses.get(element_id))
        self.viewport().update()

    def _selected(self) -> None:
        if self._rebuilding:
            return
        chosen = [i for i in self.scene_.selectedItems() if isinstance(i, ElementItem)]
        self.model.select(chosen[0].element["id"] if chosen else None)

    def _sync_selection(self) -> None:
        self._rebuilding = True
        for element_id, item in self.items_.items():
            item.setSelected(element_id == self.model.selected)
        self._rebuilding = False

    def fit(self) -> None:
        widget = self.model.widget
        if widget is not None:
            self.fitInView(QRectF(-40, -40, widget["size"][0] + 80, widget["size"][1] + 80), Qt.KeepAspectRatio)

    def wheelEvent(self, event) -> None:
        if event.angleDelta().y() == 0:
            event.accept()
            return
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        if 0.05 <= self.transform().m11() * factor <= 4:
            self.scale(factor, factor)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.model.delete_selected()
            return
        element = self.model.element(self.model.selected)
        moves = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
        if element is not None and event.key() in moves:
            step = 10 if event.modifiers() & Qt.ShiftModifier else 1
            dx, dy = moves[event.key()]
            element_id = element["id"]
            shown = animate.rest_values(element) | self.model.pose().get(element_id, {})
            if dx:
                self.model.set_prop(element_id, "x", shown["x"] + dx * step, merge=f"nudge:{element_id}:x")
            if dy:
                self.model.set_prop(element_id, "y", shown["y"] + dy * step, merge=f"nudge:{element_id}:y")
            return
        super().keyPressEvent(event)


class Properties(QWidget):
    def __init__(self, model: WidgetModel, editor: "WidgetsEditor") -> None:
        super().__init__()
        self.model = model
        self.editor = editor
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self.title = QLabel()
        self.title.setFont(theme.font(10.5, QFont.DemiBold))
        layout.addWidget(self.title)
        self.hint = muted("", "faint", wrap=True)
        layout.addWidget(self.hint)
        host = QWidget()
        self.form = QFormLayout(host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        self.form.setSpacing(6)
        layout.addWidget(host)
        layout.addStretch()
        model.changed.connect(self.refresh)
        model.selection.connect(self.refresh)
        model.time_changed.connect(self._time)
        model.playing_changed.connect(self.refresh)
        self.refresh()

    def _time(self) -> None:
        if not self.model.playing:
            self.refresh()

    def refresh(self) -> None:
        focused = self.focusWidget()
        if focused is not None and self.isAncestorOf(focused) and isinstance(focused, (QLineEdit, QPlainTextEdit,
                                                                                       QDoubleSpinBox)):
            return
        while self.form.rowCount():
            self.form.removeRow(0)
        widget = self.model.widget
        if widget is None:
            self.title.setText(i18n.t("widgets.title"))
            self.hint.setText("")
            return
        element = self.model.element(self.model.selected)
        if element is None:
            self._widget_fields(widget)
        else:
            self._element_fields(element)

    def _set_widget(self, key: str, value: Any) -> None:
        if self.model.widget is not None and self.model.widget.get(key) != value:
            self.model.edit(lambda widget: widget.__setitem__(key, value), merge=f"widget:{key}")

    def _set(self, element_id: str, key: str, value: Any) -> None:
        element = self.model.element(element_id)
        if element is not None and element.get(key) != value:
            self.model.edit(lambda widget: self.model.element(element_id).__setitem__(key, value),
                            merge=f"{element_id}:{key}")

    def _number(self, value: float, low: float, high: float, setter, decimals: int = 0) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(decimals)
        spin.setValue(float(value))
        spin.editingFinished.connect(lambda: setter(spin.value() if decimals else int(spin.value())))
        return spin

    def _line(self, value: str, setter) -> QLineEdit:
        line = QLineEdit(str(value))
        line.editingFinished.connect(lambda: setter(line.text()))
        return line

    def _combo(self, items, value, setter) -> Combo:
        combo = Combo()
        combo.set_items(items, value)
        combo.currentIndexChanged.connect(lambda _: setter(combo.currentData()))
        return combo

    def _pool(self, element: Dict[str, Any]) -> QWidget:
        """Pick one of several images at random on every show."""
        chosen = {n for n in element["pool"].split(",") if n}
        button = QPushButton(i18n.t("widgets.pool_count", n=len(chosen)) if chosen else i18n.t("widgets.pool_none"))
        menu = QMenu(button)
        for name in store.assets(self.model.widget["id"]):
            if Path(name).suffix.lower() not in store.IMAGE_SUFFIXES:
                continue
            action = menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(name in chosen)

            def toggled(on: bool, n=name) -> None:
                now = set(chosen)
                now.add(n) if on else now.discard(n)
                self._set(element["id"], "pool", ",".join(sorted(now)))

            action.toggled.connect(toggled)
        button.setMenu(menu)
        return button

    def _animated(self, element_id: str, prop: str, field: QWidget) -> QWidget:
        """The field with a key button: filled on a key, outlined while the property is animated."""
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(field, 1)
        button = QPushButton()
        button.setObjectName("flat")
        button.setFixedSize(26, 26)
        on_key, animated = self.model.key_at(element_id, prop), self.model.has_track(element_id, prop)
        button.setIcon(icons.icon("key", theme.ACCENT if on_key else (theme.TEXT if animated else theme.MUTED)))
        button.setToolTip(i18n.t("widgets.key_here"))
        button.clicked.connect(lambda _=False: self.model.toggle_key(element_id, prop))
        row.addWidget(button)
        return box

    def _widget_fields(self, widget: Dict[str, Any]) -> None:
        self.title.setText(widget["name"] or widget["id"])
        self.hint.setText(i18n.t("widgets.alert_hint" if widget["kind"] == "alert" else "widgets.overlay_hint"))
        add = self.form.addRow
        add(i18n.t("widgets.name"), self._line(widget["name"], lambda v: self._set_widget("name", v)))
        add(i18n.t("widgets.kind"), self._combo([(i18n.t("widgets.kind_alert"), "alert"),
                                                 (i18n.t("widgets.kind_overlay"), "overlay")], widget["kind"],
                                                lambda v: self._set_widget("kind", v)))
        add(i18n.t("widgets.slug"), self._slug(widget))
        size = QWidget()
        row = QHBoxLayout(size)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._number(widget["size"][0], 16, 7680, lambda v: self._set_widget("size", [v, widget["size"][1]])))
        row.addWidget(QLabel("×"))
        row.addWidget(self._number(widget["size"][1], 16, 4320, lambda v: self._set_widget("size", [widget["size"][0], v])))
        add(i18n.t("widgets.size"), size)
        if widget["kind"] == "alert":
            parallel = QCheckBox(i18n.t("widgets.parallel"))
            parallel.setToolTip(i18n.t("widgets.parallel_hint"))
            parallel.setChecked(widget["parallel"])
            parallel.toggled.connect(lambda on: self._set_widget("parallel", on))
            add("", parallel)
            if not widget["parallel"]:
                add(i18n.t("widgets.gap"), self._number(widget["gap"] / 1000, 0, 30,
                                                        lambda v: self._set_widget("gap", int(v * 1000)), 1))
            add(i18n.t("widgets.queue_parallel" if widget["parallel"] else "widgets.queue"),
                self._number(widget["queue"], 1, 500, lambda v: self._set_widget("queue", v)))
        sample = widget["sample"]
        add(i18n.t("widgets.sample"), self._text_block(
            "\n".join(f"{k}={v}" for k, v in sample.items()), lambda text: self._set_widget("sample", parse_fields(text))))
        add(i18n.t("widgets.fields"), self._text_block(
            "\n".join(f"{k}={v}" for k, v in widget["fields"].items()), lambda text: self._set_widget("fields", parse_fields(text))))
        add(i18n.t("widgets.variants"), self._text_block(format_variants(widget["variants"]),
                                                          lambda text: self._set_widget("variants", parse_variants(text))))
        self.form.addRow("", muted(i18n.t("widgets.variants_hint"), "faint", wrap=True))

    def _slug(self, widget: Dict[str, Any]) -> QLineEdit:
        line = QLineEdit(widget["slug"])
        line.setPlaceholderText(widget["id"])
        line.setToolTip(i18n.t("widgets.slug_hint"))

        def done() -> None:
            text = line.text().strip().lower()
            if text == widget["slug"]:
                return
            if not store.slug_free(text, widget["id"]):
                line.setText(widget["slug"])
                line.setToolTip(i18n.t("widgets.slug_taken"))
                self.editor.notify(i18n.t("widgets.slug_taken"))
                return
            self._set_widget("slug", text)
            self.editor.model.save_now()

        line.editingFinished.connect(done)
        return line

    def _text_block(self, text: str, setter) -> QPlainTextEdit:
        edit = QPlainTextEdit(text)
        edit.setFixedHeight(72)
        edit.focusOutEvent = lambda event, e=edit: (QPlainTextEdit.focusOutEvent(e, event), setter(e.toPlainText()))
        return edit

    def _element_fields(self, element: Dict[str, Any]) -> None:
        element_id = element["id"]

        def set_(key):
            return lambda value: self._set(element_id, key, value)

        self.title.setText(i18n.t(f"widgets.element_{element['type']}"))
        self.hint.setText(i18n.t("widgets.element_id", id=element_id))
        add = self.form.addRow
        if element["type"] == "text":
            add(i18n.t("widgets.template"), self._text_block(element["template"], set_("template")))
            self.form.addRow("", muted(i18n.t("widgets.template_hint"), "faint", wrap=True))
            add(i18n.t("widgets.font"), self._combo([(f, f) for f in FONTS], element["font"], set_("font")))
            add(i18n.t("widgets.font_size"), self._number(element["size"], 4, 400, set_("size")))
            bold = QCheckBox(i18n.t("widgets.bold"))
            bold.setChecked(element["bold"])
            bold.toggled.connect(set_("bold"))
            add("", bold)
            add(i18n.t("widgets.align"), self._combo([(i18n.t(f"widgets.align_{a}"), a) for a in store.ALIGNS],
                                                     element["align"], set_("align")))
            add(i18n.t("widgets.stroke_width"), self._number(element["stroke_width"], 0, 40, set_("stroke_width")))
            shadow = QCheckBox(i18n.t("widgets.shadow"))
            shadow.setChecked(element["shadow"])
            shadow.toggled.connect(set_("shadow"))
            add("", shadow)
        if element["type"] == "image":
            combo = self._combo([(i18n.t("widgets.no_asset"), "")] + [(a, a) for a in store.assets(self.model.widget["id"])],
                                self.model.value_at(element_id, "asset"),
                                lambda value: self.model.set_prop(element_id, "asset", value or ""))
            add(i18n.t("widgets.asset"), self._animated(element_id, "asset", combo))
        if element["type"] == "sound":
            add(i18n.t("widgets.asset"), self._combo([(i18n.t("widgets.no_asset"), "")] +
                                                     [(a, a) for a in store.assets(self.model.widget["id"])],
                                                     element["asset"], set_("asset")))
        if element["type"] == "image":
            add(i18n.t("widgets.pool"), self._pool(element))
            add(i18n.t("widgets.fit"), self._combo([(i18n.t(f"widgets.fit_{f}"), f) for f in ("contain", "cover", "stretch")],
                                                   element["fit"], set_("fit")))
        if element["type"] == "sound":
            add(i18n.t("widgets.volume"), self._number(element["volume"], 0, 100, set_("volume")))
        if element["type"] == "shape":
            add(i18n.t("widgets.fill_opacity"), self._number(element["fill_opacity"], 0, 100, set_("fill_opacity")))
            add(i18n.t("widgets.radius"), self._number(element["radius"], 0, 2000, set_("radius")))
            add(i18n.t("widgets.border_width"), self._number(element["border_width"], 0, 100, set_("border_width")))
        if element["type"] == "progress":
            add(i18n.t("widgets.value"), self._line(element["value"], set_("value")))
            add(i18n.t("widgets.max"), self._line(element["max"], set_("max")))
            add(i18n.t("widgets.radius"), self._number(element["radius"], 0, 2000, set_("radius")))
        main_color = COLOR_FIELD.get(element["type"])
        for key in COLOR_KEYS:
            if key in element and key != main_color:
                button = ColorButton(element[key])
                button.colorChanged.connect(set_(key))
                add(i18n.t(f"widgets.color_{key}"), button)
        if main_color:
            button = ColorButton(self.model.value_at(element_id, "color"))
            button.colorChanged.connect(lambda value: self.model.set_prop(element_id, "color", value.upper()))
            add(i18n.t(f"widgets.color_{main_color}"), self._animated(element_id, "color", button))
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        for index, key in enumerate(("w", "h")):
            grid.addWidget(QLabel(key.upper()), 0, index * 2)
            grid.addWidget(self._number(element[key], 1, 10000, set_(key)), 0, index * 2 + 1)
        add(i18n.t("widgets.dims"), box)
        for prop, low, high, decimals in (("x", -20000, 20000, 0), ("y", -20000, 20000, 0), ("opacity", 0, 100, 0),
                                          ("scale_x", -20, 20, 2), ("scale_y", -20, 20, 2),
                                          ("rotation", -36000, 36000, 1)):
            spin = QDoubleSpinBox()
            spin.setRange(low, high)
            spin.setDecimals(decimals)
            spin.setValue(float(self.model.value_at(element_id, prop)))
            spin.editingFinished.connect(lambda s=spin, p=prop: self.model.set_prop(element_id, p, s.value(), merge=f"{element_id}:{p}"))
            add(prop_name(prop), self._animated(element_id, prop, spin))
        pivot = QWidget()
        pivot_grid = QGridLayout(pivot)
        pivot_grid.setContentsMargins(0, 0, 0, 0)
        for index, key in enumerate(("pivot_x", "pivot_y")):
            pivot_grid.addWidget(QLabel("XY"[index]), 0, index * 2)
            pivot_grid.addWidget(self._number(element[key], -200, 300, set_(key)), 0, index * 2 + 1)
        add(i18n.t("widgets.pivot"), pivot)
        if element["type"] == "sound":
            add(i18n.t("widgets.delay"), self._number(element["delay"] / 1000, 0, 30,
                                                      lambda v: self._set(element_id, "delay", int(v * 1000)), 1))
        order = QWidget()
        row = QHBoxLayout(order)
        row.setContentsMargins(0, 0, 0, 0)
        for icon, step in (("chevron_up", 1), ("chevron_down", -1)):
            button = QPushButton()
            button.setIcon(icons.icon(icon, theme.TEXT))
            button.setToolTip(i18n.t("widgets.forward" if step > 0 else "widgets.backward"))
            button.clicked.connect(lambda _=False, s=step: self.model.move_layer(s))
            row.addWidget(button)
        delete = QPushButton(" " + i18n.t("widgets.delete_element"))
        delete.setObjectName("danger")
        delete.setIcon(icons.icon("trash", theme.DANGER))
        delete.clicked.connect(self.model.delete_selected)
        row.addWidget(delete)
        row.addStretch()
        add("", order)


class WidgetsEditor(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.model = WidgetModel()
        self.view = WidgetView(self.model)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter)

        left = QFrame()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(6)
        bar = QHBoxLayout()
        for icon, tip, slot in (("plus", "widgets.new", self._new_menu), ("duplicate", "widgets.duplicate", self._duplicate),
                                ("upload", "widgets.import", self._import), ("download", "widgets.export", self._export),
                                ("trash", "widgets.delete", self._delete)):
            bar.addWidget(self._tool(icon, tip, slot))
        bar.addStretch()
        left_layout.addLayout(bar)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._chosen)
        left_layout.addWidget(self.list, 2)
        assets_head = QHBoxLayout()
        assets_head.addWidget(muted(i18n.t("widgets.assets")))
        assets_head.addStretch()
        assets_head.addWidget(self._tool("plus", "widgets.add_asset", self._add_asset))
        left_layout.addLayout(assets_head)
        self.assets = QListWidget()
        left_layout.addWidget(self.assets, 1)
        left.setMinimumWidth(200)
        splitter.addWidget(left)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        middle_layout.setSpacing(0)
        tools = QFrame()
        tools.setObjectName("optionsBar")
        self.toolbar = tools
        tools_layout = QHBoxLayout(tools)
        tools_layout.setContentsMargins(8, 3, 8, 3)
        tools_layout.setSpacing(4)
        for kind, icon in (("text", "edit"), ("image", "image"), ("shape", "grid"), ("progress", "move"), ("sound", "speak")):
            button = self._tool(icon, f"widgets.add_{kind}", lambda _=False, k=kind: self.model.add_element(k))
            self.__dict__[f"add_{kind}"] = button
            tools_layout.addWidget(button)
        tools_layout.addSpacing(10)
        tools_layout.addWidget(self._tool("undo", "grid.undo", self.model.undo))
        tools_layout.addWidget(self._tool("redo", "grid.redo", self.model.redo))
        tools_layout.addWidget(self._tool("move", "events.fit", self.view.fit))
        tools_layout.addStretch()
        self.url = QLineEdit()
        self.url.setReadOnly(True)
        self.url.setObjectName("url")
        self.url.setFont(theme.mono_font(8.5))
        self.url.setMinimumWidth(260)
        tools_layout.addWidget(self.url)
        self.copy = self._tool("copy", "panel_ui.copy", self._copy_url)
        tools_layout.addWidget(self.copy)
        self.preview = QPushButton(" " + i18n.t("widgets.preview"))
        self.preview.setIcon(icons.icon("play", theme.TEXT))
        self.preview.setToolTip(i18n.t("widgets.preview_hint"))
        self.preview.clicked.connect(self._preview)
        tools_layout.addWidget(self.preview)
        self.open_browser = self._tool("launch", "widgets.open_browser", self._open_browser)
        tools_layout.addWidget(self.open_browser)
        middle_layout.addWidget(tools)
        self.timeline = WidgetTimelinePanel(self.model)
        self.stage = QSplitter(Qt.Vertical)
        self.stage.setChildrenCollapsible(False)
        self.stage.addWidget(self.view)
        self.stage.addWidget(self.timeline)
        self.stage.setSizes([440, 320])
        self.stage.setStretchFactor(0, 1)
        middle_layout.addWidget(self.stage, 1)
        self.empty = muted(i18n.t("widgets.none"), "faint", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        middle_layout.addWidget(self.empty, 1)
        tools.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        splitter.addWidget(middle)

        self.properties = Properties(self.model, self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.properties)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(260)
        self.side = scroll
        splitter.addWidget(scroll)
        splitter.setSizes([220, 900, 300])
        splitter.setStretchFactor(1, 1)

        for keys, slot in ((QKeySequence.Undo, self.model.undo), (QKeySequence.Redo, self.model.redo),
                           ("Ctrl+Shift+Z", self.model.redo)):
            action = QAction(self)
            action.setShortcut(QKeySequence(keys))
            action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
            action.triggered.connect(slot)
            self.addAction(action)
        self.model.changed.connect(self._refresh_side)
        self._fill_list()
        if self.list.count():
            self.list.setCurrentRow(0)
        self._refresh_side()

    def tour_targets(self, name: str) -> List[QWidget]:
        return {"list": [self.list], "tools": [self.toolbar], "view": [self.view, self.empty], "props": [self.side],
                "timeline": [self.timeline],
                "url": [self.url, self.copy, self.preview]}.get(name, [])

    def _tool(self, icon: str, tip: str, slot) -> QPushButton:
        button = QPushButton()
        button.setObjectName("flat")
        button.setIcon(icons.icon(icon, theme.TEXT))
        button.setToolTip(i18n.t(tip))
        button.setFixedSize(30, 28)
        button.clicked.connect(slot)
        return button

    def _fill_list(self, select: Optional[str] = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for widget in store.list_widgets():
            item = QListWidgetItem(widget["name"] or widget["id"])
            item.setData(Qt.UserRole, widget["id"])
            item.setToolTip(i18n.t("widgets.kind_alert" if widget["kind"] == "alert" else "widgets.kind_overlay"))
            self.list.addItem(item)
            if widget["id"] == select:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        if select is not None:
            self.model.open(select)

    def _chosen(self, current, previous=None) -> None:
        self.model.open(current.data(Qt.UserRole) if current else None)
        QTimer.singleShot(0, self.view.fit)

    def _refresh_side(self) -> None:
        widget = self.model.widget
        has = widget is not None
        self.stage.setVisible(has)
        self.empty.setVisible(not has)
        for name in ("preview", "open_browser", "copy", "url"):
            getattr(self, name).setEnabled(has)
        self.assets.clear()
        if not has:
            self.url.clear()
            return
        port = sm.load_settings()["settings"].get("server-port", 8642)
        self.url.setText(f"http://127.0.0.1:{port}/w/{widget['slug'] or widget['id']}")
        for name in store.assets(widget["id"]):
            self.assets.addItem(name)
        item = self.list.currentItem()
        if item is not None and item.text() != (widget["name"] or widget["id"]):
            item.setText(widget["name"] or widget["id"])

    def _new_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction(i18n.t("widgets.kind_alert"), lambda: self._new("alert"))
        menu.addAction(i18n.t("widgets.kind_overlay"), lambda: self._new("overlay"))
        menu.exec(self.cursor().pos())

    def _new(self, kind: str) -> None:
        widget = store.new_widget(i18n.t("widgets.kind_alert" if kind == "alert" else "widgets.kind_overlay"), kind)
        self._fill_list(widget["id"])
        QTimer.singleShot(0, self.view.fit)

    def _duplicate(self) -> None:
        if self.model.widget is not None:
            self.model.save_now()
            copy_ = store.duplicate(self.model.widget["id"])
            if copy_:
                self._fill_list(copy_["id"])

    def _delete(self) -> None:
        widget = self.model.widget
        if widget is None:
            return
        if dialogs.confirm(self.window(), i18n.t("widgets.delete_title", name=widget["name"] or widget["id"]),
                           i18n.t("widgets.delete_text"), i18n.t("widgets.delete"), danger=True):
            self.model.widget = None
            store.delete(widget["id"])
            self._fill_list()
            self.model.open(self.list.item(0).data(Qt.UserRole) if self.list.count() else None)
            if self.list.count():
                self.list.setCurrentRow(0)

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, i18n.t("widgets.import"), "", i18n.t("widgets.filter"))
        if path:
            widget = store.import_pack(Path(path))
            if widget:
                self._fill_list(widget["id"])

    def _export(self) -> None:
        widget = self.model.widget
        if widget is None:
            return
        self.model.save_now()
        path, _ = QFileDialog.getSaveFileName(self, i18n.t("widgets.export"), (widget["name"] or widget["id"]) + store.EXTENSION,
                                              i18n.t("widgets.filter"))
        if path:
            store.export(widget["id"], Path(path))

    def _add_asset(self) -> None:
        widget = self.model.widget
        if widget is None:
            return
        paths_, _ = QFileDialog.getOpenFileNames(self, i18n.t("widgets.add_asset"), "", i18n.t("widgets.asset_filter"))
        for path in paths_:
            store.import_asset(widget["id"], Path(path))
        self._refresh_side()

    def notify(self, text: str) -> None:
        window = self.window()
        bar = getattr(window, "statusBar", None)
        if callable(bar):
            bar().showMessage(text, 4000)

    def _copy_url(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.clipboard().setText(self.url.text())

    def _preview(self) -> None:
        widget = self.model.widget
        if widget is not None:
            self.model.save_now()
            runtime.widgets.show(widget["id"], widget["sample"])

    def _open_browser(self) -> None:
        if self.url.text():
            QDesktopServices.openUrl(QUrl(self.url.text()))

    def flush(self) -> None:
        self.model.save_now()
