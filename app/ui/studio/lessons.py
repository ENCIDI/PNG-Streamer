"""Hands-on lessons: a card with one step at a time, the place to act ringed on
the window, and the step completes by itself when the scene shows it was done
(a check runs a few times a second). Unlike the tour the window stays fully
usable — the user does the work.

Each lesson works on a copy of the current scene ("… — lesson"), so nothing
the user made is touched."""
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.studio import project as pj
from app.ui import i18n, icons, theme
from app.ui.studio.tour import place_card, ring_rect, target_rect

Check = Callable[["LessonRunner"], bool]


def _scene(runner) -> Dict[str, Any]:
    return runner.window.document.doc


def _has_new(kind: str) -> Check:
    return lambda r: len(_scene(r)[kind]) > r.baseline.get(kind, 0)


def _layer_moved(r) -> bool:
    start = r.baseline.get("positions", {})
    return any((n["x"], n["y"]) != start.get(n["id"], (n["x"], n["y"])) for n in _scene(r)["nodes"])


def _clip_keys(minimum: int) -> Check:
    def check(r) -> bool:
        clip = r.window.controller.clip() if r.window.controller else None
        if clip is None:
            return False
        times = {k["t"] for t in clip["tracks"] for k in t["keys"]}
        return len(times) >= minimum
    return check


def _new_trigger(r) -> Optional[Dict[str, Any]]:
    known = r.baseline.get("params_ids", set())
    return next((p for p in _scene(r)["params"] if p["id"] not in known and p["type"] == "trigger"), None)


def _new_state(r) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    known = r.baseline.get("state_ids", set())
    for machine in _scene(r)["machines"]:
        for state in machine["states"]:
            if state["id"] not in known:
                return machine, state
    return None


def _state_has_clip(r) -> bool:
    found = _new_state(r)
    return bool(found and found[1].get("clip"))


def _transition_to_state(r) -> bool:
    found = _new_state(r)
    return bool(found and any(t["to"] == found[1]["id"] for t in found[0]["transitions"]))


def _transition_triggered(r) -> bool:
    found, trigger = _new_state(r), _new_trigger(r)
    return bool(found and trigger and any(t["to"] == found[1]["id"] and t.get("trigger") == trigger["id"]
                                          for t in found[0]["transitions"]))


def _reaction_played(r) -> bool:
    found = _new_state(r)
    controller = r.window.controller
    if not found or controller is None or controller.mode != "logic":
        return False
    info = (controller.debug or {}).get("machines", {}).get(found[0]["id"]) or {}
    return info.get("state") == found[1]["id"]


def _mesh_on(r) -> bool:
    node = r.window.document.selected("node")
    return bool(node and r.window.document.get(("nodes", node, "mesh")))


def _mesh_pulled(r) -> bool:
    """The base deformation (the picture at rest) has moved points."""
    node = r.window.document.selected("node")
    mesh = r.window.document.get(("nodes", node, "mesh")) if node else None
    return bool(mesh and any(o[0] or o[1] for o in mesh["base"]))


def _shape_pulled(r) -> bool:
    node = r.window.document.selected("node")
    mesh = r.window.document.get(("nodes", node, "mesh")) if node else None
    return bool(mesh and any(o[0] or o[1] for offsets in mesh["shapes"].values() for o in offsets))


def _shape_keyed(r) -> bool:
    clip = r.window.controller.clip() if r.window.controller else None
    return bool(clip and any(t["prop"].startswith(pj.SHAPE_PREFIX) and len(t["keys"]) >= 2 for t in clip["tracks"]))


def _events(r):
    return r.window.mode_editors["events"]


def _widgets(r):
    return r.window.mode_editors["widgets"]


def _new_node(category: str) -> Check:
    def check(r) -> bool:
        from app.modules.events import nodes

        known = r.baseline.get("node_ids", set())
        return any(n["id"] not in known and nodes.TYPES[n["type"]].category == category
                   for n in _events(r).model.doc["nodes"] if n["type"] in nodes.TYPES)
    return check


def _new_link(r) -> bool:
    return len(_events(r).model.doc["links"]) > r.baseline.get("links", 0)


def _node_edited(r) -> bool:
    import json

    before = r.baseline.get("props", {})
    return any(json.dumps(n["props"], sort_keys=True) != before.get(n["id"], json.dumps(n["props"], sort_keys=True))
               for n in _events(r).model.doc["nodes"])


def _tested(r) -> bool:
    from app.modules.events import canvas

    return sum(1 for e in canvas.engine.log if e["test"]) > r.baseline.get("tests", 0)


def _new_group(r) -> bool:
    return len(_events(r).model.doc["groups"]) > r.baseline.get("groups", 0)


def _new_widget(r) -> bool:
    from app.modules.widgets import store

    return len(store.list_widgets()) > r.baseline.get("widgets", 0)


def _new_element(r) -> bool:
    widget = _widgets(r).model.widget
    return bool(widget and len(widget["elements"]) > r.baseline.get("elements", 0))


def _element_edited(r) -> bool:
    import json

    widget = _widgets(r).model.widget
    return bool(widget and json.dumps(widget["elements"], sort_keys=True) != r.baseline.get("elements_json"))


def _address_copied(r) -> bool:
    from PySide6.QtGui import QGuiApplication

    return QGuiApplication.clipboard().text().startswith("http")


LESSON_MODES = {"graph": "events", "widget": "widgets"}
REMEMBER_AT = ("bounce_2", "mesh_5", "graph_4", "widget_2", "widget_3")

LESSONS: Dict[str, List[Tuple[Optional[str], Optional[str], str, Optional[Check]]]] = {
    "bounce": [
        ("rig", "viewer", "bounce_1", _layer_moved),
        ("animate", "clips", "bounce_2", _has_new("clips")),
        ("animate", "viewer_tools", "bounce_3", _clip_keys(1)),
        ("animate", "timeline", "bounce_4", _clip_keys(2)),
        ("animate", "transport", "bounce_5", lambda r: bool(r.window.controller and r.window.controller.playing)),
        (None, None, "bounce_done", None),
    ],
    "reaction": [
        ("logic", "inputs", "reaction_1", lambda r: _new_trigger(r) is not None),
        ("logic", "graph", "reaction_2", lambda r: _new_state(r) is not None),
        ("logic", "inspector", "reaction_3", _state_has_clip),
        ("logic", "graph", "reaction_4", _transition_to_state),
        ("logic", "inspector", "reaction_5", _transition_triggered),
        ("test", "inputs", "reaction_6", _reaction_played),
        (None, None, "reaction_done", None),
    ],
    "mesh": [
        ("rig", "tools", "mesh_1", lambda r: bool(r.window.canvas and r.window.canvas.tool == "mesh")),
        ("rig", "viewer_tools", "mesh_2", _mesh_on),
        ("rig", "viewer", "mesh_3", _mesh_pulled),
        ("rig", "viewer_tools", "mesh_4", _shape_pulled),
        ("animate", "inspector", "mesh_5", _shape_keyed),
        (None, None, "mesh_done", None),
    ],
    "graph": [
        (None, "palette", "graph_1", _new_node("trigger")),
        (None, "palette", "graph_2", _new_node("action")),
        (None, "board", "graph_3", _new_link),
        (None, "inspector", "graph_4", _node_edited),
        (None, "inspector", "graph_5", _tested),
        (None, "toolbar", "graph_6", _new_group),
        (None, None, "graph_done", None),
    ],
    "widget": [
        (None, "list", "widget_1", _new_widget),
        (None, "tools", "widget_2", _new_element),
        (None, "props", "widget_3", _element_edited),
        (None, "url", "widget_4", _address_copied),
        (None, None, "widget_done", None),
    ],
}


class _Ring(QWidget):
    """Draws an accent ring around the place to act; lets every click through."""

    def __init__(self, window):
        super().__init__(window)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.rect_: Optional[QRectF] = None

    def paintEvent(self, event) -> None:
        if self.rect_ is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(theme.color(theme.ACCENT), 2.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(self.rect_, 10, 10)


class LessonRunner(QObject):
    def __init__(self, window, lesson: str):
        super().__init__(window)
        self.window = window
        self.lesson = lesson
        self.mode = LESSON_MODES.get(lesson, "avatar")
        self.steps = LESSONS[lesson]
        self.index = 0
        self.baseline: Dict[str, Any] = {}
        self.ring = _Ring(window)
        self.card = QFrame(window)
        self.card.setObjectName("tourCard")
        self.card.setFixedWidth(360)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(18, 14, 18, 12)
        layout.setSpacing(6)
        head = QHBoxLayout()
        self.counter = QLabel()
        self.counter.setObjectName("tourCounter")
        head.addWidget(self.counter)
        head.addStretch()
        close = QPushButton()
        close.setObjectName("flat")
        close.setIcon(icons.icon("close", theme.MUTED, theme.TEXT, 14))
        close.setFixedSize(24, 24)
        close.setToolTip(i18n.t("lesson.stop"))
        close.clicked.connect(self.stop)
        head.addWidget(close)
        layout.addLayout(head)
        self.title = QLabel()
        self.title.setFont(theme.font(11.5, QFont.DemiBold))
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.text = QLabel()
        self.text.setObjectName("tourText")
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.RichText)
        layout.addWidget(self.text)
        self.status = QLabel()
        self.status.setObjectName("tourCounter")
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.skip = QPushButton(i18n.t("lesson.skip_step"))
        self.skip.setObjectName("flat")
        self.skip.clicked.connect(lambda: self.go(self.index + 1))
        self.next = QPushButton(i18n.t("tour.finish"))
        self.next.setObjectName("primary")
        self.next.clicked.connect(self.stop)
        buttons.addWidget(self.skip)
        buttons.addStretch()
        buttons.addWidget(self.next)
        layout.addLayout(buttons)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        window.installEventFilter(self)

    def start(self) -> None:
        self._remember()
        self.ring.setGeometry(self.window.rect())
        self.ring.show()
        self.card.show()
        self.go(0)
        self._timer.start(250)

    def _remember_mode(self) -> None:
        import json

        from app.modules.events import canvas
        from app.modules.widgets import store

        if self.mode == "events":
            doc = _events(self).model.doc
            self.baseline.update(
                node_ids={n["id"] for n in doc["nodes"]}, links=len(doc["links"]), groups=len(doc["groups"]),
                props={n["id"]: json.dumps(n["props"], sort_keys=True) for n in doc["nodes"]},
                tests=sum(1 for e in canvas.engine.log if e["test"]))
        else:
            widget = _widgets(self).model.widget
            elements = widget["elements"] if widget else []
            self.baseline.update(widgets=len(store.list_widgets()), elements=len(elements),
                                 elements_json=json.dumps(elements, sort_keys=True))

    def _remember(self) -> None:
        if self.mode != "avatar":
            self._remember_mode()
            return
        doc = self.window.document.doc
        self.baseline = {
            "nodes": len(doc["nodes"]), "clips": len(doc["clips"]), "params": len(doc["params"]),
            "positions": {n["id"]: (n["x"], n["y"]) for n in doc["nodes"]},
            "params_ids": {p["id"] for p in doc["params"]},
            "state_ids": {s["id"] for m in doc["machines"] for s in m["states"]},
        }

    def go(self, index: int) -> None:
        if index >= len(self.steps):
            self.stop()
            return
        self.index = index
        page, target, key, check = self.steps[index]
        if page is not None and page != self.window.page:
            self.window.show_page(page)
        if key in REMEMBER_AT:
            self._remember()
        self.counter.setText(i18n.t("lesson.step", index=index + 1, total=len(self.steps)) if check else "✓")
        self.title.setText(i18n.t(f"lesson.{key}_title"))
        self.text.setText(i18n.t(f"lesson.{key}_text"))
        self.status.setText(i18n.t("lesson.waiting") if check else "")
        self.skip.setVisible(check is not None)
        self.next.setVisible(check is None)
        self._target = target
        self._place()

    def _poll(self) -> None:
        check = self.steps[self.index][3]
        if check is None:
            return
        try:
            done = check(self)
        except Exception:
            done = False
        if done:
            self.status.setText(i18n.t("lesson.done_step"))
            QTimer.singleShot(500, lambda i=self.index: self.index == i and self.go(i + 1))
        else:
            self._place()

    def stop(self) -> None:
        self._timer.stop()
        if getattr(self.window, "lesson_runner", None) is self:
            self.window.lesson_runner = None
        self.window.removeEventFilter(self)
        self.ring.hide()
        self.card.hide()
        self.ring.deleteLater()
        self.card.deleteLater()
        self.deleteLater()

    def _place(self) -> None:
        self.ring.setGeometry(self.window.rect())
        target = target_rect(self.window, self._target)
        ring = ring_rect(self.window, target, 4) if target is not None else None
        if ring != self.ring.rect_:
            self.ring.rect_ = ring
            self.ring.update()
        self.ring.raise_()
        area = self.window.rect().adjusted(20, 40, -20, -40)
        if target is None:
            self.card.setFixedWidth(min(360, area.width()))
            self.card.adjustSize()
            self.card.move(area.bottomRight() - self.card.rect().bottomRight())
        else:
            place_card(self.card, area, target, (360, 310, 270))
        self.card.raise_()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.window and event.type() == QEvent.Resize:
            self._place()
        return False


def start_lesson(window, lesson: str) -> Optional[LessonRunner]:
    """Run a lesson on a copy of the open scene (or a fresh tutorial scene); the lessons of the Events and Widgets
    modes work in that mode on what is there."""
    mode = LESSON_MODES.get(lesson)
    if mode is not None:
        previous = getattr(window, "lesson_runner", None)
        if previous is not None:
            previous.stop()
        window.show_mode(mode)
        runner = LessonRunner(window, lesson)
        window.lesson_runner = runner
        runner.start()
        return runner
    if window.document is None:
        window._tutorial_scene()
    if window.document is None:
        return None
    previous = getattr(window, "lesson_runner", None)
    if previous is not None:
        previous.stop()
    window.document.save()
    source = _LESSON_SOURCES.get(window.scene_id, window.scene_id)
    if pj.load(source) is None:
        source = window.scene_id
    copy_id = pj.duplicate(source)
    _LESSON_SOURCES[copy_id] = source
    doc = pj.load(copy_id)
    if doc is not None:
        doc["name"] = i18n.t("lesson.scene_name", name=doc.get("name") or "", lesson=i18n.t(f"lesson.{lesson}_name"))
        pj.save(copy_id, doc)
    window.library.refresh(copy_id)
    window.open_scene(copy_id)
    runner = LessonRunner(window, lesson)
    window.lesson_runner = runner
    runner.start()
    return runner


_LESSON_SOURCES: Dict[str, str] = {}
