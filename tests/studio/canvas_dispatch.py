import hashlib
import itertools
import re
import json

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QCursor, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from app.ui.studio import edit_ops, tool_icons

TOOLS = ("select", "rotate", "scale", "pivot", "mesh", "hand", "zoom")
MESH_METHODS = ("cancel_drawing", "clear", "cursor_for", "delete_selected", "draw_click", "finish_drawing", "hit", "move",
                "nudge", "press", "release", "select_all", "undo_draw_point", "target", "node")
CANVAS_STUBS = ("_start_mesh_drag", "_mesh_drag")
CONTROLLER_STUBS = ("edit_props", "edit_many", "set_pivot")


def norm(value):
    if isinstance(value, QPointF):
        return [round(value.x(), 3), round(value.y(), 3)]
    if isinstance(value, QCursor):
        return ["cursor", int(value.shape().value)]
    if isinstance(value, dict):
        return {str(k): norm(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple, set)):
        items = [norm(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, set) else items
    if isinstance(value, float):
        return round(value, 4)
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    inner = getattr(value, "value", None)
    if isinstance(inner, int):
        return inner
    try:
        return int(value)
    except (TypeError, ValueError):
        return repr(type(value).__name__)


class Rig:
    def __init__(self, window, monkeypatch, ids):
        self.ids = {"avatar": "avatar", **ids}
        self.window = window
        self.canvas = window.canvas
        self.controller = window.controller
        self.document = window.document
        self.log = []
        self.cfg = {}
        self.keyboard = Qt.NoModifier
        canvas = self.canvas
        for name in MESH_METHODS:
            monkeypatch.setattr(canvas.mesh, name, self._mesh_stub(name))
        for name in CANVAS_STUBS:
            monkeypatch.setattr(canvas, name, self._stub("canvas." + name))
        for name in CONTROLLER_STUBS:
            monkeypatch.setattr(self.controller, name, self._stub("controller." + name))
        for name in ("delete_nodes", "paste_nodes"):
            monkeypatch.setattr(edit_ops, name, self._stub("ops." + name))
        monkeypatch.setattr(edit_ops, "copy_nodes", self._stub("ops.copy_nodes", lambda *a: ["copied"]))
        monkeypatch.setattr(canvas, "setCursor", lambda c: self.log.append(["setCursor", norm(c)]))
        monkeypatch.setattr(canvas, "unsetCursor", lambda: self.log.append(["unsetCursor"]))
        monkeypatch.setattr(tool_icons, "cursor", self._cursor)
        monkeypatch.setattr(QApplication, "keyboardModifiers", staticmethod(lambda: self.keyboard))
        canvas.status.connect(lambda text: self.log.append(["status", text]))
        canvas.fit()
        self.view = (canvas.zoom, QPointF(canvas.offset))

    def _cursor(self, *args):
        self.log.append(["cursor", norm(args)])
        return QCursor(Qt.WhatsThisCursor)

    def _stub(self, name, result=None):
        def call(*args, **kwargs):
            self.log.append([name, norm(args), norm(kwargs)])
            return result(*args) if result else None

        return call

    def _mesh_stub(self, name):
        def call(*args, **kwargs):
            self.log.append(["mesh." + name, norm(args), norm(kwargs)])
            config = self.cfg.get("mesh_" + name)
            if name == "cursor_for":
                return Qt.SizeAllCursor
            if name == "hit":
                return config or ("none", None)
            if name in ("target", "node"):
                return ({"id": "avatar"}, None) if config else None
            return config

        return call

    def apply(self, ctx):
        canvas, mesh = self.canvas, self.canvas.mesh
        self.log.clear()
        self.cfg = {
            "mesh_target": ctx.get("target", False),
            "mesh_node": ctx.get("target", False),
            "mesh_hit": ctx.get("hit"),
            "mesh_delete_selected": ctx.get("delete_ok", True),
        }
        canvas.tool = ctx.get("tool", "select")
        canvas.editable = ctx.get("editable", True)
        canvas.mesh_mode = ctx.get("mesh_mode", "points")
        canvas._space = ctx.get("space", False)
        canvas._drag = None
        canvas.zoom, canvas.offset, canvas.auto_fit = self.view[0], QPointF(self.view[1]), True
        self.controller.mode = ctx.get("mode", "rig")
        mesh.drawing = [] if ctx.get("drawing") else None
        mesh.drag = object() if ctx.get("mesh_drag") else None
        mesh.selection = {1, 2} if ctx.get("mesh_sel") else set()
        self.keyboard = Qt.AltModifier if ctx.get("alt") else Qt.NoModifier
        QApplication.instance().setProperty("studio_layers", ["clip"] if ctx.get("clipboard") else None)
        selection = [self.ids[n] for n in ctx.get("sel", [])]
        if self.document.selected_nodes() != selection:
            self.document.select_nodes(selection, (selection or [None])[0])
        self.log.clear()

    def points(self):
        canvas = self.canvas
        node = next(n for n in self.document.doc["nodes"] if n["id"] == "avatar")
        outline = canvas._outline(node)
        handles = canvas._handles(outline)
        second = next(n for n in self.document.doc["nodes"] if n["id"] == self.ids["second"])
        second_box = canvas._outline(second).boundingRect()
        corner = outline[0]
        return {
            "center": outline.boundingRect().center(),
            "second": second_box.center(),
            "corner": handles[0],
            "edge": handles[5],
            "rotate": corner + QPointF(-14, -14),
            "pivot": canvas._pivot_point("avatar"),
            "empty": QPointF(canvas.width() - 30, canvas.height() - 30),
        }

    def fingerprint(self, event=None):
        canvas = self.canvas
        state = {
            "log": self.log,
            "selected": self.document.selected_nodes(),
            "primary": self.document.selected("node"),
            "space": canvas._space,
            "drag": norm(canvas._drag),
            "zoom": canvas.zoom,
            "offset": canvas.offset,
            "auto_fit": canvas.auto_fit,
            "guides": canvas._guides,
            "clipboard": QApplication.instance().property("studio_layers"),
            "accepted": event.isAccepted() if event is not None else None,
        }
        text = re.sub(r"\d{9,}", "ID", json.dumps(norm(state), sort_keys=True))
        return hashlib.md5(text.encode()).hexdigest()[:12]


def context_list(mesh_full=False):
    contexts = {}
    for tool, editable, sel in itertools.product(TOOLS, (True, False), ((), ("avatar",), ("avatar", "second"))):
        for mode in ("rig", "animate"):
            if mode == "animate" and tool not in ("select", "pivot"):
                continue
            for extra in ({}, {"space": True}, {"clipboard": True}):
                name = f"{tool}-{'e' if editable else 'ro'}-{len(sel)}-{mode}-{'-'.join(extra) or 'plain'}"
                contexts[name] = {"tool": tool, "editable": editable, "sel": sel, "mode": mode, **extra}
    hits = ((None, False, True), (None, False, False)) if not mesh_full else tuple(
        (hit, drag, ok) for hit in (None, ("point", 1), ("edge", (0, 1, 0.5)), ("box", None)) for drag in (False, True)
        for ok in (True, False))
    sels = ((), ("avatar",), ("avatar", "second")) if not mesh_full else (("avatar",),)
    for drawing, target, mesh_sel, mesh_mode, (hit, mesh_drag, delete_ok), sel in itertools.product(
            (False, True), (False, True), (False, True) if not mesh_full else (False,), ("points", "brush"), hits, sels):
        name = f"mesh-{drawing}-{target}-{mesh_sel}-{mesh_mode}-{hit and hit[0]}-{mesh_drag}-{delete_ok}-{len(sel)}"
        contexts[name] = {"tool": "mesh", "editable": True, "sel": sel, "drawing": drawing, "target": target,
                          "mesh_sel": mesh_sel, "mesh_mode": mesh_mode, "hit": hit, "mesh_drag": mesh_drag,
                          "delete_ok": delete_ok}
    for tool in ("zoom", "select"):
        contexts[f"{tool}-alt"] = {"tool": tool, "alt": True, "sel": ("avatar",)}
    return contexts


KEYS = [
    ("alt", Qt.Key_Alt, Qt.NoModifier), ("space", Qt.Key_Space, Qt.NoModifier), ("f", Qt.Key_F, Qt.NoModifier),
    ("ctrl0", Qt.Key_0, Qt.ControlModifier), ("return", Qt.Key_Return, Qt.NoModifier),
    ("enter", Qt.Key_Enter, Qt.NoModifier), ("escape", Qt.Key_Escape, Qt.NoModifier),
    ("backspace", Qt.Key_Backspace, Qt.NoModifier), ("delete", Qt.Key_Delete, Qt.NoModifier),
    ("ctrlc", Qt.Key_C, Qt.ControlModifier), ("ctrlv", Qt.Key_V, Qt.ControlModifier),
    ("ctrld", Qt.Key_D, Qt.ControlModifier), ("ctrla", Qt.Key_A, Qt.ControlModifier),
    ("left", Qt.Key_Left, Qt.NoModifier), ("right", Qt.Key_Right, Qt.NoModifier), ("up", Qt.Key_Up, Qt.NoModifier),
    ("down", Qt.Key_Down, Qt.NoModifier), ("shiftleft", Qt.Key_Left, Qt.ShiftModifier),
    ("shiftdown", Qt.Key_Down, Qt.ShiftModifier), ("a", Qt.Key_A, Qt.NoModifier), ("c", Qt.Key_C, Qt.NoModifier),
    ("ctrlshiftc", Qt.Key_C, Qt.ControlModifier | Qt.ShiftModifier), ("x", Qt.Key_X, Qt.NoModifier),
    ("ctrlx", Qt.Key_X, Qt.ControlModifier), ("ctrl1", Qt.Key_1, Qt.ControlModifier),
]


def key_scenarios(rig):
    out = {}
    for name, ctx in context_list().items():
        for key_name, key, mods in KEYS:
            rig.apply(ctx)
            event = QKeyEvent(QEvent.KeyPress, key, mods, "")
            rig.canvas.keyPressEvent(event)
            out[f"press|{name}|{key_name}"] = rig.fingerprint(event)
    for name, ctx in list(context_list().items())[::7]:
        for key_name, key, repeat in (("space", Qt.Key_Space, False), ("space-repeat", Qt.Key_Space, True),
                                      ("alt", Qt.Key_Alt, False), ("f", Qt.Key_F, False)):
            rig.apply({**ctx, "space": True})
            event = QKeyEvent(QEvent.KeyRelease, key, Qt.NoModifier, "", repeat)
            rig.canvas.keyReleaseEvent(event)
            out[f"release|{name}|{key_name}"] = rig.fingerprint(event)
    return out


STEPS = {
    "click": [("press", 0, 0, Qt.LeftButton), ("release", 0, 0, Qt.LeftButton)],
    "drag": [("press", 0, 0, Qt.LeftButton), ("move", 30, 10, Qt.LeftButton), ("move", 70, 25, Qt.LeftButton),
             ("release", 70, 25, Qt.LeftButton)],
    "drag-back": [("press", 0, 0, Qt.LeftButton), ("move", -50, -40, Qt.LeftButton), ("release", -50, -40, Qt.LeftButton)],
    "drag-mod-move": [("press", 0, 0, Qt.LeftButton), ("movemod", 30, 10, Qt.LeftButton), ("movemod", 20, 40, Qt.LeftButton),
                      ("release", 20, 40, Qt.LeftButton)],
    "hover": [("move", 0, 0, Qt.NoButton), ("move", 12, 5, Qt.NoButton)],
    "middle": [("press", 0, 0, Qt.MiddleButton), ("move", 20, 20, Qt.MiddleButton), ("release", 20, 20, Qt.MiddleButton)],
    "right": [("press", 0, 0, Qt.RightButton), ("release", 0, 0, Qt.RightButton)],
    "double": [("dbl", 0, 0, Qt.LeftButton), ("release", 0, 0, Qt.LeftButton)],
}
MODIFIERS = {"none": Qt.NoModifier, "shift": Qt.ShiftModifier, "ctrl": Qt.ControlModifier, "alt": Qt.AltModifier}
KINDS = {"press": QEvent.MouseButtonPress, "release": QEvent.MouseButtonRelease, "move": QEvent.MouseMove,
         "dbl": QEvent.MouseButtonDblClick}


def mouse_event(kind, pos, button, mods):
    buttons = button if kind in ("press", "move", "dbl") else Qt.NoButton
    return QMouseEvent(KINDS[kind], pos, pos, button, buttons, mods)


def play(rig, steps, start, mods):
    plain = any(step[0] == "movemod" for step in steps)
    canvas = rig.canvas
    handlers = {"press": canvas.mousePressEvent, "release": canvas.mouseReleaseEvent, "move": canvas.mouseMoveEvent,
                "dbl": canvas.mouseDoubleClickEvent}
    last = None
    for kind, dx, dy, button in steps:
        applied = mods
        if kind == "movemod":
            kind = "move"
        elif plain:
            applied = Qt.NoModifier
        last = mouse_event(kind, start + QPointF(dx, dy), button, applied)
        handlers[kind](last)
    return last


def mouse_scenarios(rig):
    out = {}
    names = list(rig.points())
    for name, ctx in context_list(mesh_full=True).items():
        if ctx.get("clipboard"):
            continue
        mesh = ctx["tool"] == "mesh"
        for point_name, steps_name in itertools.product(names, STEPS):
            if mesh and point_name not in ("center", "second", "empty"):
                continue
            if steps_name not in ("click", "drag") and point_name not in ("center", "empty"):
                continue
            mods_options = ("none", "shift", "ctrl", "alt") if steps_name in ("click", "drag", "drag-mod-move") and point_name in (
                "center", "empty") else ("none",)
            for mods_name in mods_options:
                rig.apply(ctx)
                point = rig.points()[point_name]
                event = play(rig, STEPS[steps_name], point, MODIFIERS[mods_name])
                out[f"mouse|{name}|{point_name}|{steps_name}|{mods_name}"] = rig.fingerprint(event)
    for name, ctx in context_list(mesh_full=True).items():
        if ctx["tool"] != "mesh":
            continue
        rig.apply(ctx)
        rig.canvas._drag = {"kind": "mesh"}
        event = play(rig, [("move", 5, 5, Qt.LeftButton), ("release", 5, 5, Qt.LeftButton)], rig.points()["center"], Qt.NoModifier)
        out[f"mouse|{name}|preset-mesh"] = rig.fingerprint(event)
    return out


def cursor_scenarios(rig):
    out = {}
    points = rig.points()
    for name, ctx in context_list().items():
        for point_name in points:
            rig.apply(ctx)
            rig.canvas._update_cursor(points[point_name])
            out[f"cursor|{name}|{point_name}"] = rig.fingerprint()
        rig.apply(ctx)
        rig.canvas._update_cursor()
        out[f"cursor|{name}|none"] = rig.fingerprint()
        rig.apply({**ctx, "tool": ctx["tool"]})
        rig.canvas._drag = {"kind": "pan"}
        rig.canvas._update_cursor(None)
        out[f"cursor|{name}|panning"] = rig.fingerprint()
    return out


def all_scenarios(rig):
    return {**key_scenarios(rig), **mouse_scenarios(rig), **cursor_scenarios(rig)}
