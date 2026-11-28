"""Sequence editor: a multi-track edit of clips (fade in/out, markers), played
by a trigger, the API or a hotkey."""
import copy
from typing import Any, Dict, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QMenu, QSizePolicy, QVBoxLayout, QWidget

from app.studio import project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio import edit_ops as ops
from app.ui.studio.controller import StudioController
from app.ui.studio.hierarchy import tool_button
from app.ui.widgets import dialogs
from app.ui.widgets.common import Combo, ElidedButton

LABEL_W = 70
RULER_H = 24
MARKERS_H = 18
TRACK_H = 34
SNAP = 10


class SequenceView(QWidget):
    def __init__(self, controller: StudioController):
        super().__init__()
        self.panel = None
        self.controller = controller
        self.document = controller.document
        self._drag: Optional[Dict[str, Any]] = None
        self.setMouseTracking(True)
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.document.changed.connect(lambda *_: self.update())
        self.document.selection_changed.connect(self.update)

    def sequence(self) -> Optional[Dict[str, Any]]:
        sid = self.document.selected("sequence")
        return self.document.get(("sequences", sid)) if sid else None

    def _scale(self) -> float:
        sequence = self.sequence()
        length = float(sequence["length"]) if sequence else 3000.0
        return (length * 1.15) / max(self.width() - LABEL_W - 20, 100)

    def x_of(self, t: float) -> float:
        return LABEL_W + 10 + t / self._scale()

    def t_of(self, x: float) -> float:
        return max(0.0, (x - LABEL_W - 10) * self._scale())

    def _item_rect(self, track: int, item: Dict[str, Any]) -> QRectF:
        y = RULER_H + MARKERS_H + track * TRACK_H + 3
        return QRectF(self.x_of(item["start"]), y, max(float(item["length"]) / self._scale(), 6), TRACK_H - 6)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), theme.color(theme.SURFACE))
        sequence = self.sequence()
        if sequence is None:
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(self.rect()), Qt.AlignCenter | Qt.TextWordWrap, i18n.t("studio.no_sequence"))
            return
        length = float(sequence["length"])
        p.fillRect(QRectF(0, 0, self.width(), RULER_H), theme.color(theme.SIDEBAR))
        p.setFont(theme.font(8))
        step = 100
        for candidate in (100, 250, 500, 1000, 2000, 5000, 10000):
            if candidate / self._scale() > 60:
                step = candidate
                break
        t = 0
        while self.x_of(t) < self.width():
            x = self.x_of(t)
            p.setPen(QPen(theme.color(theme.FAINT), 1))
            p.drawLine(QPointF(x, RULER_H - 6), QPointF(x, RULER_H))
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QPointF(x + 3, RULER_H - 8), f"{t / 1000:g}s")
            t += step
        end = self.x_of(length)
        p.fillRect(QRectF(end, RULER_H, self.width() - end, self.height()), theme.color("#0F1014"))
        p.setPen(QPen(theme.color(theme.ACCENT), 2))
        p.drawLine(QPointF(end, 0), QPointF(end, self.height()))
        y = RULER_H
        p.setPen(theme.color(theme.FAINT))
        p.drawText(QRectF(8, y, LABEL_W, MARKERS_H), Qt.AlignVCenter, i18n.t("studio.markers"))
        for marker in sequence.get("markers", []):
            x = self.x_of(float(marker.get("t", 0)))
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color(theme.WARNING))
            p.drawPolygon(QPolygonF([QPointF(x - 5, y + 2), QPointF(x + 5, y + 2), QPointF(x, y + 14)]))
            p.setPen(theme.color(theme.WARNING))
            p.drawText(QPointF(x + 7, y + 12), str(marker.get("name", "")))
        clips = {c["id"]: c for c in self.document.doc["clips"]}
        selected = self.document.selection.get("seq_item")
        for track_index, track in enumerate(sequence["tracks"]):
            ty = RULER_H + MARKERS_H + track_index * TRACK_H
            p.setPen(theme.color(theme.MUTED))
            p.drawText(QRectF(8, ty, LABEL_W, TRACK_H), Qt.AlignVCenter, i18n.t("studio.track", index=track_index + 1))
            p.setPen(QPen(theme.color(theme.BORDER), 1))
            p.drawLine(QPointF(LABEL_W, ty + TRACK_H), QPointF(self.width(), ty + TRACK_H))
            for item_index, item in enumerate(track["items"]):
                rect = self._item_rect(track_index, item)
                is_selected = selected == (track_index, item_index)
                p.setPen(QPen(theme.color(theme.ACCENT if is_selected else theme.BORDER_STRONG), 1.5 if is_selected else 1))
                p.setBrush(theme.color("#26304A"))
                p.drawRoundedRect(rect, 6, 6)
                fade_in = float(item.get("fade_in", 0)) / self._scale()
                fade_out = float(item.get("fade_out", 0)) / self._scale()
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color(theme.ACCENT, 0.18))
                if fade_in:
                    p.drawPolygon(QPolygonF([rect.bottomLeft(), rect.topLeft() + QPointF(fade_in, 0), rect.bottomLeft() + QPointF(fade_in, 0)]))
                if fade_out:
                    p.drawPolygon(QPolygonF([rect.bottomRight(), rect.topRight() - QPointF(fade_out, 0), rect.bottomRight() - QPointF(fade_out, 0)]))
                p.setPen(theme.color(theme.TEXT))
                p.setFont(theme.font(8.5, QFont.DemiBold))
                name = (clips.get(item.get("clip")) or {}).get("name", "?")
                p.drawText(rect.adjusted(8, 0, -6, 0), Qt.AlignVCenter, p.fontMetrics().elidedText(name, Qt.ElideRight, int(rect.width()) - 14))
        playback = next((s for s in (self.controller.debug.get("sequences") or []) if s["id"] == sequence["id"]), None)
        if playback and self.controller.mode == "logic":
            x = self.x_of(playback["t"])
            p.setPen(QPen(theme.color(theme.DANGER), 1.5))
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))

    def _hit(self, point: QPointF) -> Optional[Tuple[str, Any]]:
        sequence = self.sequence()
        if sequence is None:
            return None
        if point.y() < RULER_H and abs(point.x() - self.x_of(float(sequence["length"]))) < 7:
            return ("length", None)
        if RULER_H <= point.y() < RULER_H + MARKERS_H:
            for index, marker in enumerate(sequence.get("markers", [])):
                if abs(self.x_of(float(marker.get("t", 0))) - point.x()) < 7:
                    return ("marker", index)
            return ("markers_lane", None)
        for track_index, track in enumerate(sequence["tracks"]):
            for item_index, item in enumerate(track["items"]):
                rect = self._item_rect(track_index, item)
                if rect.adjusted(-4, 0, 4, 0).contains(point):
                    if abs(point.x() - rect.right()) < 6:
                        return ("item_end", (track_index, item_index))
                    return ("item", (track_index, item_index))
        track = int((point.y() - RULER_H - MARKERS_H) // TRACK_H)
        if 0 <= track < len(sequence["tracks"]):
            return ("track", track)
        return None

    def mousePressEvent(self, event) -> None:
        sequence = self.sequence()
        hit = self._hit(event.position())
        if sequence is not None and event.button() == Qt.RightButton:
            kind, ref = hit or ("empty", None)
            self._context(kind, ref, event.globalPosition().toPoint(), event.position())
            return
        if sequence is None or hit is None:
            return
        kind, ref = hit
        merge = f"seq-{self.document.undo_stack.index()}"
        if kind in ("item", "item_end"):
            self.document.select("seq_item", ref)
            item = sequence["tracks"][ref[0]]["items"][ref[1]]
            self._drag = {"kind": kind, "ref": ref, "x": event.position().x(), "start": item["start"],
                          "length": item["length"], "tracks": copy.deepcopy(sequence["tracks"]), "merge": merge}
        elif kind == "length":
            self._drag = {"kind": "length", "merge": merge}
        elif kind == "marker":
            self._drag = {"kind": "marker", "index": ref, "merge": merge}

    def mouseMoveEvent(self, event) -> None:
        drag = self._drag
        sequence = self.sequence()
        if drag is None or sequence is None:
            return
        t = round(self.t_of(event.position().x()) / SNAP) * SNAP
        base = ("sequences", sequence["id"])
        if drag["kind"] in ("item", "item_end"):
            tracks = copy.deepcopy(drag["tracks"])
            track, index = drag["ref"]
            item = tracks[track]["items"][index]
            delta = round((event.position().x() - drag["x"]) * self._scale() / SNAP) * SNAP
            if drag["kind"] == "item":
                item["start"] = max(0, drag["start"] + delta)
            else:
                item["length"] = max(20, drag["length"] + delta)
            self.document.set((*base, "tracks"), tracks, merge=drag["merge"])
        elif drag["kind"] == "length":
            self.document.set((*base, "length"), max(100, t), merge=drag["merge"])
        elif drag["kind"] == "marker":
            markers = copy.deepcopy(sequence["markers"])
            markers[drag["index"]]["t"] = min(t, float(sequence["length"]))
            self.document.set((*base, "markers"), markers, merge=drag["merge"])

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None

    def mouseDoubleClickEvent(self, event) -> None:
        hit = self._hit(event.position())
        if hit and hit[0] == "markers_lane":
            self._add_marker(self.t_of(event.position().x()))
        elif hit and hit[0] == "track":
            self._add_item(hit[1], self.t_of(event.position().x()))

    def _context(self, kind: str, ref: Any, global_point, point: QPointF) -> None:
        sequence = self.sequence()
        if sequence is None:
            return
        menu = QMenu(self)
        item = menus.item
        t = max(0.0, self.t_of(point.x()))
        clips = self.document.doc["clips"]
        if kind in ("item", "item_end"):
            entry = sequence["tracks"][ref[0]]["items"][ref[1]]
            self.document.select("seq_item", ref)
            clip = pj.find(clips, entry.get("clip")) or {}
            menus.title(menu, clip.get("name") or entry.get("clip") or "")
            item(menu, i18n.t("graph.open_clip"), lambda: self._open_clip(entry.get("clip")), "play", enabled=bool(clip))
            replace = menu.addMenu(i18n.t("sequence.replace_clip"))
            for other in clips:
                item(replace, other["name"] or other["id"], lambda cid=other["id"]: self.document.set(
                    ("sequences", sequence["id"], "tracks", ref[0], "items", ref[1], "clip"), cid, text="replace clip"),
                    checked=other["id"] == entry.get("clip"))
            item(menu, i18n.t("studio.duplicate"), lambda: self._duplicate_item(ref), "duplicate")
            menu.addSeparator()
            item(menu, i18n.t("studio.delete"), lambda: (self.document.remove(
                ("sequences", sequence["id"], "tracks", ref[0], "items"), ref[1], text="remove item"),
                self.document.select("seq_item", None)), "trash", danger=True)
        elif kind == "marker":
            marker = sequence["markers"][ref]
            menus.title(menu, marker.get("name") or i18n.t("studio.marker"))
            fire = menu.addMenu(i18n.t("studio.marker_fire"))
            for param in [p for p in self.document.doc["params"] if p["type"] == "trigger"]:
                item(fire, param["name"] or param["id"], lambda pid=param["id"]: self._marker_fire(ref, pid),
                     checked=marker.get("fire") == param["id"])
            item(fire, i18n.t("studio.none"), lambda: self._marker_fire(ref, None), checked=not marker.get("fire"))
            menu.addSeparator()
            item(menu, i18n.t("studio.delete"), lambda: self.document.remove(
                ("sequences", sequence["id"], "markers"), ref, text="delete marker"), "trash", danger=True)
        elif kind == "markers_lane":
            item(menu, i18n.t("timeline.add_marker_here"), lambda: self._add_marker(t), "plus")
        elif kind == "track":
            menus.title(menu, i18n.t("sequence.track", index=ref + 1))
            add = menu.addMenu(icons.icon("plus", theme.TEXT), i18n.t("studio.add_item"))
            for clip in clips:
                item(add, clip["name"] or clip["id"], lambda cid=clip["id"], tr=ref: self._add_item(tr, t, cid))
            add.setEnabled(bool(clips))
            menu.addSeparator()
            item(menu, i18n.t("studio.delete_track"), lambda: self.document.remove(
                ("sequences", sequence["id"], "tracks"), ref, text="delete track"), "trash", danger=True)
        else:  # the ruler or the empty space
            if self.panel is not None:
                item(menu, i18n.t("studio.add_track"), self.panel._add_track, "plus")
                item(menu, i18n.t("studio.play_sequence"), self.panel._play, "play")
        if not menu.isEmpty():
            menus.popup(menu, global_point)

    def _open_clip(self, clip_id: Optional[str]) -> None:
        if clip_id:
            self.document.select("clip", clip_id)
            window = self.window()
            if hasattr(window, "show_page"):
                window.show_page("animate")

    def _duplicate_item(self, ref) -> None:
        sequence = self.sequence()
        entry = copy.deepcopy(sequence["tracks"][ref[0]]["items"][ref[1]])
        entry["start"] = entry["start"] + entry["length"]
        self.document.insert(("sequences", sequence["id"], "tracks", ref[0], "items"), entry, text="add item")

    def _add_item(self, track: int, t: float, clip_id: Optional[str] = None) -> None:
        sequence = self.sequence()
        clip = pj.find(self.document.doc["clips"], clip_id) if clip_id else (self.document.doc["clips"] or [None])[0]
        if sequence is None or clip is None:
            return
        item = {**copy.deepcopy(pj.SEQUENCE_ITEM_DEFAULTS), "clip": clip["id"], "start": round(t / SNAP) * SNAP,
                "length": clip["duration"]}
        self.document.insert(("sequences", sequence["id"], "tracks", track, "items"), item, text="add item")
        self.document.select("seq_item", (track, len(sequence["tracks"][track]["items"]) - 1))

    def _add_marker(self, t: float) -> None:
        sequence = self.sequence()
        name = dialogs.prompt_text(self.window(), i18n.t("studio.marker_name"), "event")
        if sequence and name:
            markers = sorted(copy.deepcopy(sequence["markers"]) + [{"t": int(t), "name": name, "fire": None}], key=lambda m: m["t"])
            self.document.set(("sequences", sequence["id"], "markers"), markers, text="add marker")

    def _marker_fire(self, index: int, param: str) -> None:
        sequence = self.sequence()
        markers = copy.deepcopy(sequence["markers"])
        markers[index]["fire"] = param
        self.document.set(("sequences", sequence["id"], "markers"), markers, text="marker event")


class SequencesPanel(QWidget):
    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(4)
        self.combo = Combo()
        self.combo.setMinimumWidth(80)
        self.combo.setSizeAdjustPolicy(Combo.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(4)
        self.combo.currentIndexChanged.connect(lambda _: self.document.select("sequence", self.combo.currentData()))
        bar.addWidget(self.combo)
        bar.addWidget(tool_button("plus", i18n.t("studio.add_sequence"), self._add))
        bar.addWidget(tool_button("trash", i18n.t("studio.delete"), self._delete))
        bar.addSpacing(10)
        add_track = ElidedButton()
        add_track.setIcon(icons.icon("plus", theme.TEXT))
        add_track.set_full_text(i18n.t("studio.add_track"))
        add_track.clicked.connect(self._add_track)
        bar.addWidget(add_track)
        play = ElidedButton()
        play.setIcon(icons.icon("play", theme.TEXT))
        play.set_full_text(i18n.t("studio.play_sequence"))
        play.clicked.connect(self._play)
        bar.addWidget(play)
        bar.addStretch()
        layout.addLayout(bar)
        self.view = SequenceView(controller)
        self.view.panel = self  # its right-click menu offers adding a track and playing
        self.view.setStatusTip(i18n.t("studio.sequence_hint"))
        layout.addWidget(self.view, 1)
        self.document.changed.connect(lambda paths: self._refresh() if any(p and p[0] == "sequences" and len(p) <= 3 for p in paths) else None)
        self.document.selection_changed.connect(self._refresh)
        controller.frame_changed.connect(lambda: self.view.update() if controller.mode == "logic" and self.isVisible() else None)
        self._refresh()

    def _refresh(self) -> None:
        sequences = self.document.doc["sequences"]
        selected = self.document.selected("sequence")
        if selected is None and sequences:
            self.document.selection["sequence"] = sequences[0]["id"]
            selected = sequences[0]["id"]
        self.combo.set_items([(s["name"] or s["id"], s["id"]) for s in sequences], selected)

    def _add(self) -> None:
        name = dialogs.prompt_text(self.window(), i18n.t("studio.sequence_name"), i18n.t("studio.new_sequence"))
        if name:
            ops.add_sequence(self.document, name)

    def _delete(self) -> None:
        sequence_id = self.document.selected("sequence")
        if sequence_id:
            self.document.remove(("sequences",), sequence_id, text="delete sequence")
            self.document.select("sequence", None)

    def _add_track(self) -> None:
        sequence_id = self.document.selected("sequence")
        if sequence_id:
            self.document.insert(("sequences", sequence_id, "tracks"), {"items": []}, text="add track")

    def _play(self) -> None:
        sequence_id = self.document.selected("sequence")
        if sequence_id:
            self.controller.set_mode("logic")
            self.controller.play_sequence(sequence_id)
