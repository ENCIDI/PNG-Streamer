"""Properties of whatever is selected (layer, state, transition, parameter,
clip, machine layer, sequence item)."""
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Signal, Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.studio import easing, project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import cliptime, edit_ops as ops
from app.ui.studio.controller import StudioController
from app.ui.studio.forms import ColorField, ComboField, Field, Form, NumberField, SwitchField, TextField, ValueBox
from app.ui.widgets.common import Combo, Switch, muted


class KeyButton(QPushButton):
    """◆ beside an animatable property (Animation page): hollow grey — not
    animated, hollow accent — animated, filled — a key at the playhead, filled
    orange — changed but not recorded. A click adds or removes the key here (an
    unrecorded change gets recorded)."""

    def __init__(self, controller: StudioController, node_id: str, prop: str):
        super().__init__()
        self.controller = controller
        self.node_id = node_id
        self.prop = prop
        self.state = "none"
        self.setFixedSize(22, 22)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("keyButton")
        self.clicked.connect(lambda: controller.toggle_key(node_id, prop))

    def refresh(self) -> None:
        animate = self.controller.mode == "animate" and self.controller.clip() is not None
        self.setVisible(animate)
        if not animate:
            return
        self.state = self.controller.key_state(self.node_id, self.prop)
        self.setToolTip(i18n.t(f"keys.button_{self.state}"))
        self.update()

    def paintEvent(self, event) -> None:
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPainter, QPen, QPolygonF

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = 6.5 if self.underMouse() else 5.5
        diamond = QPolygonF([c + QPointF(0, -r), c + QPointF(r, 0), c + QPointF(0, r), c + QPointF(-r, 0)])
        color = theme.color({"none": theme.FAINT, "pending": theme.WARNING}.get(self.state, theme.ACCENT))
        p.setPen(QPen(color, 1.4))
        p.setBrush(color if self.state in ("key", "pending") else Qt.NoBrush)
        p.drawPolygon(diamond)


class AnimatedField(Field):
    """A node property: on the Rig page it edits the rest pose, on the
    Animation page it keys the playhead; the ◆ shows and toggles the key.
    kind: "number", "sprite" (image) or "bool"."""

    def __init__(self, controller: StudioController, node_id: str, prop: str, minimum=-1e6, maximum=1e6,
                 step=1.0, decimals=2, kind: str = "number", suffix: str = "", factor: float = 1.0):
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        super().__init__(controller.document, ("nodes", node_id), holder)
        self.controller = controller
        self.node_id = node_id
        self.prop = prop
        self.kind = kind
        merge = f"inspector-{node_id}-{prop}"
        if kind == "sprite":
            self.editor = Combo()
            self.editor.setMinimumContentsLength(6)
            self.editor.currentIndexChanged.connect(lambda _: controller.edit_prop(node_id, prop, self.editor.currentData()))
        elif kind == "bool":
            self.editor = Switch()
            self.editor.toggled.connect(lambda on: controller.edit_prop(node_id, prop, bool(on)))
        else:
            # A value is shown with its unit; `factor` turns stored values into shown ones
            # (opacity 0.5 is shown as 50 %).
            self.factor = factor
            self.editor = ValueBox()
            self.editor.setRange(minimum * factor, maximum * factor)
            self.editor.setSingleStep(step * factor)
            self.editor.setDecimals(max(0, decimals - (2 if factor == 100 else 0)))
            self.editor.setSuffix(suffix)
            self.editor.lineEdit().setTextMargins(6, 0, 6, 0)
            self.editor.setMinimumWidth(64)
            self.editor.valueChanged.connect(lambda v: controller.edit_prop(node_id, prop, round(v / self.factor, 6), merge=merge))
        row.addWidget(self.editor, 1)
        if kind == "bool":
            row.addStretch()
        self.key_button = KeyButton(controller, node_id, prop)
        row.addWidget(self.key_button)

    DEFAULTS = {"rotation": 0.0, "scale_x": 1.0, "scale_y": 1.0, "skew": 0.0, "opacity": 1.0, "tint_amount": 0.0,
                "shake": 0.0, "visible": True}

    def reset(self) -> None:
        """Rig: the neutral value. Animation: back to the rig's value (keyed)."""
        from app.studio.evaluator import rest_pose

        if self.controller.mode == "animate" and self.controller.clip() is not None:
            node = self.controller.document.get(("nodes", self.node_id))
            if node is not None:
                self.controller.edit_prop(self.node_id, self.prop, rest_pose(node).get(self.prop))
        elif self.prop in self.DEFAULTS:
            self.controller.edit_prop(self.node_id, self.prop, self.DEFAULTS[self.prop])

    def refresh(self) -> None:
        value = self.controller.current_value(self.node_id, self.prop)
        self.editor.blockSignals(True)
        if self.kind == "sprite":
            items = [(i18n.t("studio.none"), None)] + [(a["file"], a["id"]) for a in self.controller.document.doc["assets"]]
            self.editor.set_items(items, value)
        elif self.kind == "bool":
            self.editor.setChecked(bool(value))
        else:
            try:
                self.editor.setValue(float(value) * self.factor)
            except (TypeError, ValueError):
                self.editor.setValue(0.0)
        self.editor.blockSignals(False)
        # An unrecorded change (Animation) is drawn orange until it is keyed.
        pending = self.controller.mode == "animate" and self.controller.is_pending(self.node_id, self.prop)
        if pending != bool(self.editor.property("pending")):
            self.editor.setProperty("pending", pending)
            self.editor.style().unpolish(self.editor)
            self.editor.style().polish(self.editor)
        self.key_button.refresh()


class KeyField(Field):
    """One property of the selected keys (time, value or easing)."""

    def __init__(self, inspector: "InspectorPanel", what: str, widget: QWidget):
        super().__init__(inspector.document, ("clips",), widget)
        self.inspector = inspector
        self.what = what

    def refresh(self) -> None:
        self.inspector.refresh_key_field(self)

def _params(doc: Dict[str, Any], kinds=("number", "bool", "trigger"), none: bool = True) -> List:
    items = [(i18n.t("studio.none"), None)] if none else []
    return items + [(p["name"] or p["id"], p["id"]) for p in doc["params"] if p["type"] in kinds]


def _clips(doc: Dict[str, Any], none: bool = True) -> List:
    return ([(i18n.t("studio.none"), None)] if none else []) + [(c["name"] or c["id"], c["id"]) for c in doc["clips"]]


class InspectorPanel(QScrollArea):
    rig_requested = Signal()  # "Edit in Rig": the window opens the Rig page

    def __init__(self, controller: StudioController, hotkey_manager=None):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        self.hotkey_manager = hotkey_manager
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.form: Optional[Form] = None
        self._key = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh)
        self.document.selection_changed.connect(self.rebuild)
        self.document.changed.connect(self._on_change)
        controller.playhead_changed.connect(lambda: self._refresh_timer.start(30))
        controller.pending_changed.connect(lambda: self._refresh_timer.start(0))
        controller.mode_changed.connect(self.rebuild)
        self.rebuild()

    # --- lifecycle ---------------------------------------------------------------------
    def _on_change(self, paths) -> None:
        key = self._selection_key()
        if key != self._key or any(len(p) <= 1 for p in paths):
            self.rebuild()
        else:
            self._refresh_timer.start(30)

    def _refresh(self) -> None:
        if self.form is not None:
            self.form.refresh()

    def _selection_key(self):
        focus = self.document.focus
        value = self.document.selected(focus) if focus != "keys" else tuple(sorted(self.document.selected("keys") or ()))
        structure = None
        if focus == "node" and value:
            node = self.document.get(("nodes", value), {})
            mods = [m["id"] for m in self.document.doc["modifiers"] if m.get("node") == value]
            structure = (bool(node.get("mesh")), tuple((node.get("mesh") or {}).get("shapes", {})), tuple(mods),
                         self.document.selection.get("shape"))
        elif focus == "state" and value:
            machine = self.document.selected("machine")
            state = self.document.get(("machines", machine, "states", value), {})
            structure = (state.get("kind"), len((state.get("blend") or {}).get("points", [])))
        elif focus == "transition" and value:
            machine = self.document.selected("machine")
            transition = self.document.get(("machines", machine, "transitions", value), {})
            structure = (len(transition.get("conditions", [])), (transition.get("exit") or {}).get("mode"))
        elif focus == "param" and value:
            param = self.document.get(("params", value), {})
            structure = (param.get("type"), param.get("source"))
        return (focus, value, self.controller.mode, structure, len(self.document.doc["params"]), len(self.document.doc["clips"]))

    def rebuild(self) -> None:
        self._key = self._selection_key()
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(10, 8, 10, 10)
        self.form = Form()
        layout.addWidget(self.form)
        layout.addStretch()
        focus = self.document.focus
        builders = {
            "keys": self._keys,
            "node": self._node, "state": self._state, "transition": self._transition, "param": self._param,
            "clip": self._clip, "machine": self._machine, "sequence": self._sequence, "seq_item": self._seq_item,
        }
        builder = builders.get(focus)
        built = False
        if builder is not None:
            try:
                built = builder()
            except Exception:  # selection pointing at something just removed
                built = False
        if not built:
            hint = muted(i18n.t("studio.inspector_empty"), "faint", wrap=True)
            self.form.add_widget(hint)
        self.form.refresh()
        self.setWidget(holder)

    # --- keys ----------------------------------------------------------------------------
    def _selected_keys(self):
        clip = self.controller.clip()
        if clip is None:
            return None, []
        found = []
        for ref in sorted(self.document.selected("keys") or ()):
            index = ops.track_index(clip, ref[0], ref[1])
            if index is None:
                continue
            key = next((k for k in clip["tracks"][index]["keys"] if abs(k["t"] - ref[2]) <= ops.KEY_EPSILON), None)
            if key is not None:
                found.append((ref, key))
        return clip, found

    def _keys(self) -> bool:
        from app.ui.studio.timeline import prop_label

        clip, found = self._selected_keys()
        if not found:
            return False
        f = self.form
        nodes = {n["id"]: n.get("name") or n["id"] for n in self.document.doc["nodes"]}
        f.section(i18n.t("keys.title_one") if len(found) == 1 else i18n.t("keys.title_many", count=len(found)))
        if len(found) == 1:
            (node, prop, _), key = found[0]
            f.add_widget(QLabel(f"{nodes.get(node, node)}  ›  {prop_label(prop)}"))
            time = ValueBox()
            # A clip driven by an input has no time: its keys sit at a % of the input.
            driven = cliptime.driver(self.document.doc, clip) is not None
            time.setRange(0, 100 if driven else float(clip["duration"]))
            time.setDecimals(1 if driven else 0)
            time.setSuffix(" %" if driven else " " + i18n.t("studio.unit_ms"))
            time.setButtonSymbols(QDoubleSpinBox.NoButtons)
            time.setKeyboardTracking(False)
            time.lineEdit().setTextMargins(8, 0, 8, 0)
            time.valueChanged.connect(lambda v: self._set_key_time(v))
            f.add(i18n.t("keys.time"), KeyField(self, "time", time))
            if prop == "sprite":
                value = Combo()
                value.currentIndexChanged.connect(lambda _: self._set_key_value(value.currentData()))
            elif prop == "visible":
                value = Switch()
                value.toggled.connect(lambda on: self._set_key_value(bool(on)))
            else:
                value = ValueBox()
                value.setRange(-1e6, 1e6)
                value.setDecimals(3)
                value.setButtonSymbols(QDoubleSpinBox.NoButtons)
                value.setKeyboardTracking(False)
                value.lineEdit().setTextMargins(8, 0, 8, 0)
                value.valueChanged.connect(lambda v: self._set_key_value(round(v, 6)))
            f.add(i18n.t("keys.value"), KeyField(self, "value", value))
        steps = {ref[1] for ref, _ in found}
        if not all(prop in ("sprite", "visible", "z") for prop in steps):
            ease = Combo()
            ease.currentIndexChanged.connect(lambda _: self._set_key_ease(ease.currentData()))
            f.add(i18n.t("keys.ease"), KeyField(self, "ease", ease))
            f.add_widget(muted(i18n.t("keys.ease_hint"), "faint", wrap=True))
        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        for icon, tip, step in (("key_prev", "keys.prev", -1), ("key_next", "keys.next", 1)):
            button = QPushButton()
            button.setObjectName("flat")
            button.setIcon(icons.icon(icon, theme.TEXT))
            button.setToolTip(i18n.t(tip))
            button.clicked.connect(lambda _=False, d=step: self._step_key(d))
            nav.addWidget(button)
        nav.addStretch()
        delete = QPushButton(" " + i18n.t("studio.delete"))
        delete.setObjectName("danger")
        delete.setIcon(icons.icon("trash", theme.DANGER))
        delete.clicked.connect(lambda: ops.delete_keys(self.document, clip["id"], [ref for ref, _ in self._selected_keys()[1]]))
        nav.addWidget(delete)
        holder = QWidget()
        holder.setLayout(nav)
        f.add_widget(holder)
        return True

    def refresh_key_field(self, field: "KeyField") -> None:
        clip, found = self._selected_keys()
        if not found:
            return
        widget = field.widget
        widget.blockSignals(True)
        (node, prop, t), key = found[0]
        if field.what == "time":
            driven = cliptime.driver(self.document.doc, clip) is not None
            widget.setValue(cliptime.percent(clip, float(key["t"])) if driven else float(key["t"]))
        elif field.what == "value":
            if prop == "sprite":
                widget.set_items([(a["file"], a["id"]) for a in self.document.doc["assets"]], key.get("v"))
            elif prop == "visible":
                widget.setChecked(bool(key.get("v")))
            else:
                try:
                    widget.setValue(float(key.get("v", 0.0)))
                except (TypeError, ValueError):
                    widget.setValue(0.0)
        elif field.what == "ease":
            eases = {str(k.get("ease", "linear")) if not isinstance(k.get("ease"), list) else "custom" for _, k in found}
            items = [(i18n.t("keys.ease_mixed"), None)] if len(eases) > 1 else []
            items += [(i18n.t(f"keys.ease_{name}") if name in ("linear", "hold") else name, name) for name in easing.PRESET_NAMES]
            if "custom" in eases:
                items.append((i18n.t("keys.ease_custom"), "custom"))
            widget.set_items(items, eases.pop() if len(eases) == 1 else None)
        widget.blockSignals(False)

    def _set_key_value(self, value) -> None:
        clip, found = self._selected_keys()
        if clip is None or len(found) != 1:
            return
        (node, prop, t), key = found[0]
        ops.set_key(self.document, clip["id"], node, prop, t, value, merge=f"keyvalue-{node}-{prop}-{t}")

    def _set_key_time(self, value: float) -> None:
        clip, found = self._selected_keys()
        if clip is None or len(found) != 1:
            return
        ref = found[0][0]
        if cliptime.driver(self.document.doc, clip) is not None:
            value = cliptime.to_time(clip, value)
        moved = ops.move_keys(self.document, clip["id"], {ref}, round(value) - ref[2])
        self.document.select("keys", moved)
        self.controller.set_playhead(round(value))

    def _set_key_ease(self, ease) -> None:
        clip, found = self._selected_keys()
        if clip is None or ease in (None, "custom"):
            return
        ops.set_ease(self.document, clip["id"], [ref for ref, _ in found], ease)

    def _step_key(self, direction: int) -> None:
        """Select the previous / next key on the same track."""
        clip, found = self._selected_keys()
        if not found:
            return
        (node, prop, t), _ = found[0]
        index = ops.track_index(clip, node, prop)
        times = [float(k["t"]) for k in clip["tracks"][index]["keys"]]
        candidates = [x for x in times if (x > t if direction > 0 else x < t)]
        if candidates:
            target = candidates[0] if direction > 0 else candidates[-1]
            self.document.select("keys", {(node, prop, target)})
            self.controller.set_playhead(target)

    # --- node ----------------------------------------------------------------------------
    def _node(self) -> bool:
        node_id = self.document.selected("node")
        node = self.document.get(("nodes", node_id)) if node_id else None
        if node is None:
            return False
        f, d, c = self.form, self.document, self.controller
        base = ("nodes", node_id)
        # Animation shows only what a clip can animate; how the layer is built (name,
        # pivot, blend, order, mesh, modifiers) is the Rig page's job.
        rig = c.mode != "animate"
        f.section(i18n.t("studio.layer"))
        if rig:
            f.add(i18n.t("studio.name"), TextField(d, (*base, "name")))
        f.add(i18n.t("studio.image"), AnimatedField(c, node_id, "sprite", kind="sprite"))
        if c.mode == "animate" and c.clip() is None:
            f.add_widget(muted(i18n.t("keys.no_clip"), "faint", wrap=True))
        f.section(i18n.t("studio.transform"))
        f.add_pair(i18n.t("studio.position"), AnimatedField(c, node_id, "x", suffix=" px"),
                   AnimatedField(c, node_id, "y", suffix=" px"))
        f.add(i18n.t("studio.rotation"), AnimatedField(c, node_id, "rotation", step=1, suffix="°"))
        f.add_pair(i18n.t("studio.scale"), AnimatedField(c, node_id, "scale_x", -100, 100, 0.01, 3, suffix=" %", factor=100),
                   AnimatedField(c, node_id, "scale_y", -100, 100, 0.01, 3, suffix=" %", factor=100))
        f.add(i18n.t("studio.skew"), AnimatedField(c, node_id, "skew", -80, 80, suffix="°"))
        if rig:
            # The pivot as a share of the picture (50 % / 100 % = bottom middle) — clearly
            # not the position on the canvas, and it survives replacing the image.
            w, h = self._image_size(node)
            pivot_x = NumberField(d, (*base, "pivot", 0), -1000, 1000, 1, 1, " %", self._share(w))
            pivot_y = NumberField(d, (*base, "pivot", 1), -1000, 1000, 1, 1, " %", self._share(h))
            for field in (pivot_x, pivot_y):
                field.widget.setToolTip(i18n.t("studio.pivot_share_tip"))
            f.add_pair(i18n.t("studio.pivot_share"), pivot_x, pivot_y)
        f.section(i18n.t("studio.appearance"))
        if not rig:  # on Rig opacity sits above the layers list
            f.add(i18n.t("studio.opacity"), AnimatedField(c, node_id, "opacity", 0, 1, 0.01, 3, suffix=" %", factor=100))
        if rig:
            f.add(i18n.t("studio.tint"), ColorField(d, (*base, "tint", "color")))
        f.add(i18n.t("studio.tint_amount"), AnimatedField(c, node_id, "tint_amount", 0, 1, 0.01, 3, suffix=" %", factor=100))
        f.add(i18n.t("studio.visible"), AnimatedField(c, node_id, "visible", kind="bool"))
        if not rig:
            # The order is the layers list on Rig; a clip can still bring a layer forward.
            f.add(i18n.t("studio.z_animated"), AnimatedField(c, node_id, "z", -100, 100, 1, 0))
        f.add(i18n.t("studio.shake"), AnimatedField(c, node_id, "shake", 0, 500, suffix=" px"))
        if rig:
            self._mesh_section(node_id, node)
            self._modifiers_section(node_id)
        else:
            self._shapes_section(node_id, node)
            f.section(i18n.t("studio.rig_settings"))
            f.add_widget(muted(i18n.t("studio.rig_settings_hint"), "faint", wrap=True))
            to_rig = QPushButton(" " + i18n.t("studio.edit_in_rig"))
            to_rig.setIcon(icons.icon("move", theme.TEXT))
            to_rig.clicked.connect(self.rig_requested.emit)
            f.add_widget(to_rig)
        return True

    def _image_size(self, node: Dict[str, Any]):
        asset = pj.find(self.document.doc["assets"], node.get("sprite")) if node.get("sprite") else None
        return (float(asset["w"]), float(asset["h"])) if asset else (0.0, 0.0)

    @staticmethod
    def _share(size: float):
        """Pixels inside the picture <-> % of its size (plain pixels for a group)."""
        if not size:
            return None
        return (lambda v: v / size * 100.0, lambda v: v / 100.0 * size)

    def _shapes_section(self, node_id: str, node: Dict[str, Any]) -> None:
        """Animation: the weights of the layer's mesh shapes are animatable."""
        shapes = list(((node.get("mesh") or {}).get("shapes") or {}))
        if not shapes:
            return
        self.form.section(i18n.t("studio.mesh"))
        for shape in shapes:
            self.form.add(shape, AnimatedField(self.controller, node_id, f"{pj.SHAPE_PREFIX}{shape}", 0, 1, 0.01, 3,
                                               suffix=" %", factor=100))

    def _mesh_section(self, node_id: str, node: Dict[str, Any]) -> None:
        """Rig: the mesh is on or off; the base deformation changes the picture at rest,
        shapes are extra deformations whose strength clips animate."""
        f, d = self.form, self.document
        f.section(i18n.t("studio.mesh"))
        if not node.get("sprite"):
            f.add_widget(muted(i18n.t("mesh.needs_image"), "faint", wrap=True))
            return
        switch_row = QHBoxLayout()
        enable = QPushButton(i18n.t("studio.mesh_off" if node.get("mesh") else "studio.mesh_on"))
        enable.setCursor(Qt.PointingHandCursor)
        enable.clicked.connect(lambda: self._toggle_mesh(node_id, not node.get("mesh")))
        holder = QWidget()
        switch_row.setContentsMargins(0, 0, 0, 0)
        switch_row.addWidget(enable)
        switch_row.addStretch()
        holder.setLayout(switch_row)
        f.add_widget(holder)
        mesh = node.get("mesh")
        if not mesh:
            f.add_widget(muted(i18n.t("studio.mesh_hint"), "faint", wrap=True))
            return
        actions = self._mesh_actions()
        current = d.selection.get("shape") if d.selection.get("shape") in mesh["shapes"] else None
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        target = Combo()
        target.setMinimumContentsLength(4)  # the panel may be narrow: never wider than it
        target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        target.setToolTip(i18n.t("mesh.target_tip"))
        target.set_items([(i18n.t("mesh.base"), ""), *[(s, s) for s in mesh["shapes"]]], current or "")
        target.currentIndexChanged.connect(
            lambda _: actions.set_target(target.currentData() or None) if actions else d.select("shape", target.currentData() or None, focus=False))
        row.addWidget(target, 1)

        if actions is not None:
            add = QPushButton()
            add.setObjectName("flat")
            add.setFixedSize(26, 26)
            add.setIcon(icons.icon("plus", theme.TEXT))
            add.setToolTip(i18n.t("studio.add_shape"))
            add.clicked.connect(lambda _=False: actions.add_shape())
            row.addWidget(add)
            more = QPushButton()
            more.setObjectName("flat")
            more.setFixedSize(26, 26)
            more.setIcon(icons.icon("more", theme.TEXT if current else theme.FAINT))
            more.setToolTip(i18n.t("mesh.shape_menu"))
            more.setEnabled(bool(current))
            menu = QMenu(more)
            for icon, key, slot in (("edit", "mesh.rename_shape", actions.rename_shape),
                                    ("check", "mesh.apply_shape", actions.apply_shape),
                                    ("trash", "mesh.delete_shape", actions.delete_shape)):
                action = menu.addAction(icons.icon(icon, theme.TEXT), i18n.t(key))
                action.setToolTip(i18n.t("mesh.apply_shape_tip") if key == "mesh.apply_shape" else "")
                action.triggered.connect(lambda _=False, run=slot: run())
            more.setMenu(menu)
            row.addWidget(more)
        holder = QWidget()
        holder.setLayout(row)
        f.add_widget(self._labeled(i18n.t("mesh.target"), holder))
        f.add_widget(muted(i18n.t("mesh.shape_hint" if current else "mesh.base_hint"), "faint", wrap=True))

    def _mesh_actions(self):
        return getattr(self.window(), "mesh_actions", None)

    def _toggle_mesh(self, node_id: str, on: bool) -> None:
        ops.enable_mesh(self.document, node_id, on)
        self.document.select("shape", None, focus=False)

    def _modifiers_section(self, node_id: str) -> None:
        f, d = self.form, self.document
        f.section(i18n.t("studio.modifiers"))
        for modifier in [m for m in d.doc["modifiers"] if m.get("node") == node_id]:
            base = ("modifiers", modifier["id"])
            title = QHBoxLayout()
            title.setContentsMargins(0, 6, 0, 0)
            label = QLabel(i18n.t(f"studio.mod_{modifier['type']}"))
            title.addWidget(label)
            title.addStretch()
            enabled = SwitchField(d, (*base, "enabled"))
            f.fields.append(enabled)
            title.addWidget(enabled.widget)
            remove = QPushButton()
            remove.setObjectName("flat")
            remove.setIcon(icons.icon("trash", theme.MUTED))
            remove.clicked.connect(lambda _=False, mid=modifier["id"]: d.remove(("modifiers",), mid, text="remove modifier"))
            title.addWidget(remove)
            holder = QWidget()
            holder.setLayout(title)
            f.add_widget(holder)
            kind = modifier["type"]
            props = lambda: [(i18n.t(f"studio.prop_{p}"), p) for p in pj.NUMERIC_PROPS]  # noqa: E731
            if kind == "spring":
                f.add(i18n.t("studio.spring_mode"), ComboField(d, (*base, "mode"), lambda: [
                    (i18n.t("studio.spring_rotation"), "rotation"), (i18n.t("studio.spring_position"), "position")]))
                for key in ("stiffness", "damping", "strength"):
                    f.add(i18n.t(f"studio.spring_{key}"), NumberField(d, (*base, key), 0, 1, 0.05, 2))
                f.add(i18n.t("studio.spring_gravity"), NumberField(d, (*base, "gravity"), -2000, 2000, 10, 0))
                f.add(i18n.t("studio.spring_limit"), NumberField(d, (*base, "limit"), 0, 360, 1, 0))
            elif kind == "look":
                f.add(i18n.t("studio.look_mode"), ComboField(d, (*base, "mode"), lambda: [
                    (i18n.t("studio.look_offset"), "offset"), (i18n.t("studio.look_rotate"), "rotate")]))
                f.add(i18n.t("studio.param_x"), ComboField(d, (*base, "param_x"), lambda: _params(d.doc, ("number",))))
                f.add(i18n.t("studio.param_y"), ComboField(d, (*base, "param_y"), lambda: _params(d.doc, ("number",))))
                f.add_pair(i18n.t("studio.range"), NumberField(d, (*base, "range_x")), NumberField(d, (*base, "range_y")))
                f.add(i18n.t("studio.smooth"), NumberField(d, (*base, "smooth_ms"), 0, 5000, 10, 0, " " + i18n.t("studio.unit_ms")))
            elif kind in ("noise", "wave"):
                f.add(i18n.t("studio.property"), ComboField(d, (*base, "prop"), props))
                if kind == "noise":
                    f.add(i18n.t("studio.amount"), NumberField(d, (*base, "amount"), -1000, 1000, 0.5, 2))
                    f.add(i18n.t("studio.frequency"), NumberField(d, (*base, "frequency"), 0, 50, 0.1, 2))
                else:
                    f.add(i18n.t("studio.amplitude"), NumberField(d, (*base, "amplitude"), -1000, 1000, 0.01, 3))
                    f.add(i18n.t("studio.period"), NumberField(d, (*base, "period_ms"), 50, 60000, 50, 0, " " + i18n.t("studio.unit_ms")))
                f.add(i18n.t("studio.scaled_by"), ComboField(d, (*base, "param"), lambda: _params(d.doc)))
            elif kind == "drive":
                f.add(i18n.t("studio.property"), ComboField(d, (*base, "prop"), props))
                f.add(i18n.t("studio.param"), ComboField(d, (*base, "param"), lambda: _params(d.doc)))
                f.add(i18n.t("studio.drive_mode"), ComboField(d, (*base, "mode"), lambda: [
                    (i18n.t("studio.drive_add"), "add"), (i18n.t("studio.drive_set"), "set")]))
                f.add(i18n.t("studio.curve"), _CurveText(d, (*base, "curve")))
        add = QPushButton(" " + i18n.t("studio.add_modifier"))
        add.setIcon(icons.icon("plus", theme.TEXT))
        add.setCursor(Qt.PointingHandCursor)
        menu = QMenu(add)
        for kind in pj.MODIFIER_TYPES:
            menu.addAction(i18n.t(f"studio.mod_{kind}"), lambda k=kind: ops.add_modifier(d, node_id, k))
        add.setMenu(menu)
        f.add_widget(add)

    # --- state / transition ---------------------------------------------------------------
    def _state(self) -> bool:
        machine = self.document.selected("machine")
        state_id = self.document.selection.get("state")
        state = self.document.get(("machines", machine, "states", state_id)) if machine and state_id else None
        if state is None:
            return False
        f, d = self.form, self.document
        base = ("machines", machine, "states", state_id)
        f.section(i18n.t("studio.state"))
        f.add(i18n.t("studio.name"), TextField(d, (*base, "name")))
        f.add(i18n.t("studio.state_kind"), ComboField(d, (*base, "kind"), lambda: [
            (i18n.t(f"studio.kind_{k}"), k) for k in pj.STATE_KINDS]))
        if state["kind"] == "clip":
            f.add(i18n.t("studio.clip"), ComboField(d, (*base, "clip"), lambda: _clips(d.doc)))
        if state["kind"] == "blend1d":
            f.add(i18n.t("studio.blend_param"), ComboField(d, (*base, "blend", "param"), lambda: _params(d.doc, ("number",))))
            for index, _ in enumerate(state["blend"].get("points", [])):
                point = (*base, "blend", "points", index)
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                clip = ComboField(d, (*point, "clip"), lambda: _clips(d.doc, none=False))
                at = NumberField(d, (*point, "at"), -1e6, 1e6, 0.05, 3)
                f.fields.extend([clip, at])
                row.addWidget(clip.widget, 2)
                row.addWidget(at.widget, 1)
                remove = QPushButton()
                remove.setObjectName("flat")
                remove.setIcon(icons.icon("trash", theme.MUTED))
                remove.clicked.connect(lambda _=False, i=index: d.remove((*base, "blend", "points"), i, text="remove point"))
                row.addWidget(remove)
                holder = QWidget()
                holder.setLayout(row)
                f.add_widget(holder)
            add = QPushButton(" " + i18n.t("studio.add_blend_point"))
            add.setIcon(icons.icon("plus", theme.TEXT))
            add.clicked.connect(lambda: d.insert((*base, "blend", "points"), {
                "clip": d.doc["clips"][0]["id"] if d.doc["clips"] else None,
                "at": float(len(state["blend"].get("points", [])))}, text="add point"))
            f.add_widget(add)
        f.add(i18n.t("studio.speed"), NumberField(d, (*base, "speed"), -10, 10, 0.1, 2))
        f.add(i18n.t("studio.group"), TextField(d, (*base, "group"), i18n.t("studio.group_hint")))
        entry = QPushButton(i18n.t("studio.make_entry"))
        entry.setEnabled(d.get(("machines", machine, "entry")) != state_id)
        entry.clicked.connect(lambda: d.set(("machines", machine, "entry"), state_id, text="entry state"))
        f.add_widget(entry)
        return True

    def _transition(self) -> bool:
        machine = self.document.selected("machine")
        transition_id = self.document.selection.get("transition")
        transition = self.document.get(("machines", machine, "transitions", transition_id)) if machine and transition_id else None
        if transition is None:
            return False
        f, d = self.form, self.document
        base = ("machines", machine, "transitions", transition_id)
        states = {s["id"]: s["name"] or s["id"] for s in d.get(("machines", machine, "states"), [])}
        f.section(i18n.t("studio.transition"))
        source = i18n.t("studio.any_state") if transition["from"] == "*" else states.get(transition["from"], "?")
        f.add_widget(QLabel(f"{source}  →  {states.get(transition['to'], '?')}"))
        f.add(i18n.t("studio.trigger"), ComboField(d, (*base, "trigger"), lambda: _params(d.doc, ("trigger",))))
        f.section(i18n.t("studio.conditions"))
        for index, _ in enumerate(transition.get("conditions", [])):
            condition = (*base, "conditions", index)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            param = ComboField(d, (*condition, "param"), lambda: _params(d.doc, ("number", "bool"), none=False))
            op = ComboField(d, (*condition, "op"), lambda: [(o, o) for o in pj.OPERATORS])
            value = NumberField(d, (*condition, "value"), -1e6, 1e6, 0.05, 3)
            f.fields.extend([param, op, value])
            row.addWidget(param.widget, 2)
            row.addWidget(op.widget, 1)
            row.addWidget(value.widget, 1)
            remove = QPushButton()
            remove.setObjectName("flat")
            remove.setIcon(icons.icon("trash", theme.MUTED))
            remove.clicked.connect(lambda _=False, i=index: d.remove((*base, "conditions"), i, text="remove condition"))
            row.addWidget(remove)
            holder = QWidget()
            holder.setLayout(row)
            f.add_widget(holder)
        add = QPushButton(" " + i18n.t("studio.add_condition"))
        add.setIcon(icons.icon("plus", theme.TEXT))
        numeric = [p for p in d.doc["params"] if p["type"] in ("number", "bool")]
        add.setEnabled(bool(numeric))
        add.clicked.connect(lambda: d.insert((*base, "conditions"), {
            "param": numeric[0]["id"], "op": ">", "value": 0.5}, text="add condition"))
        f.add_widget(add)
        f.section(i18n.t("studio.timing"))
        f.add(i18n.t("studio.exit"), ComboField(d, (*base, "exit", "mode"), lambda: [
            (i18n.t(f"studio.exit_{m}"), m) for m in pj.EXIT_MODES]))
        exit_mode = (transition.get("exit") or {}).get("mode")
        if exit_mode == "marker":
            f.add(i18n.t("studio.marker"), ComboField(d, (*base, "exit", "marker"), lambda: self._markers(machine, transition)))
        if exit_mode == "time":
            f.add(i18n.t("studio.exit_time"), NumberField(d, (*base, "exit", "time"), 0, 600000, 50, 0, " " + i18n.t("studio.unit_ms")))
        f.add(i18n.t("studio.duration"), NumberField(d, (*base, "duration"), 0, 60000, 10, 0, " " + i18n.t("studio.unit_ms")))
        f.add(i18n.t("studio.curve"), ComboField(d, (*base, "curve"), lambda: [(n, n) for n in easing.PRESET_NAMES]))
        f.add(i18n.t("studio.offset"), NumberField(d, (*base, "offset"), 0, 600000, 10, 0, " " + i18n.t("studio.unit_ms")))
        f.add(i18n.t("studio.interruptible"), SwitchField(d, (*base, "interruptible")))
        f.add(i18n.t("studio.priority"), NumberField(d, (*base, "priority"), -100, 100, 1, 0))
        return True

    def _markers(self, machine: str, transition: Dict[str, Any]) -> List:
        state = self.document.get(("machines", machine, "states", transition["from"])) if transition["from"] != "*" else None
        clip = pj.find(self.document.doc["clips"], state.get("clip")) if state else None
        names = sorted({m.get("name") for m in (clip or {}).get("markers", []) if m.get("name")})
        return [(n, n) for n in names] or [(i18n.t("studio.no_markers"), None)]

    # --- parameters ---------------------------------------------------------------------------
    def _param(self) -> bool:
        param_id = self.document.selected("param")
        param = self.document.get(("params", param_id)) if param_id else None
        if param is None:
            return False
        f, d = self.form, self.document
        base = ("params", param_id)
        f.section(i18n.t("studio.parameter"))
        f.add(i18n.t("studio.name"), TextField(d, (*base, "name")))
        f.add(i18n.t("studio.param_type"), ComboField(d, (*base, "type"), lambda: [
            (i18n.t(f"studio.type_{t}"), t) for t in pj.PARAM_TYPES]))
        f.add(i18n.t("studio.source_hint_label"), ComboField(d, (*base, "source"), lambda: [
            (i18n.t(f"studio.source_{s.replace('.', '_')}"), s) for s in pj.PARAM_SOURCES]))
        kind = param["type"]
        if kind == "number":
            f.add(i18n.t("studio.default"), NumberField(d, (*base, "default"), -1e6, 1e6, 0.05, 3))
            f.add_pair(i18n.t("studio.range"), NumberField(d, (*base, "min"), -1e6, 1e6, 0.1, 3),
                       NumberField(d, (*base, "max"), -1e6, 1e6, 0.1, 3))
        elif kind == "bool":
            f.add(i18n.t("studio.default"), SwitchField(d, (*base, "default")))
        f.add_widget(muted(i18n.t("studio.input_hint"), "faint", wrap=True))
        api = QLabel(f"/api/param/{param_id}")
        api.setFont(theme.mono_font(8.5))
        api.setTextInteractionFlags(Qt.TextSelectableByMouse)
        f.add_widget(self._labeled("API", api))
        delete = QPushButton(" " + i18n.t("studio.delete"))
        delete.setObjectName("danger")
        delete.setIcon(icons.icon("trash", theme.DANGER))
        delete.clicked.connect(lambda: ops.delete_param(d, param_id))
        f.add_widget(delete)
        return True

    # --- clip, machine, sequence -------------------------------------------------------------
    def _clip(self) -> bool:
        clip_id = self.document.selected("clip")
        if not clip_id or self.document.get(("clips", clip_id)) is None:
            return False
        f, d = self.form, self.document
        base = ("clips", clip_id)
        f.section(i18n.t("studio.clip"))
        f.add(i18n.t("studio.name"), TextField(d, (*base, "name")))
        f.add(i18n.t("studio.duration"), NumberField(d, (*base, "duration"), 1, 600000, 50, 0, " " + i18n.t("studio.unit_ms")))
        f.add(i18n.t("studio.loop"), ComboField(d, (*base, "loop"), lambda: [(i18n.t(f"studio.loop_{m}"), m) for m in pj.LOOP_MODES]))
        f.add(i18n.t("studio.driver"), ComboField(d, (*base, "driver"), lambda: _params(d.doc, ("number",))))
        f.add_widget(muted(i18n.t("studio.driver_hint"), "faint", wrap=True))
        return True

    def _machine(self) -> bool:
        machine_id = self.document.selected("machine")
        machine = self.document.get(("machines", machine_id)) if machine_id else None
        if machine is None:
            return False
        f, d = self.form, self.document
        base = ("machines", machine_id)
        f.section(i18n.t("studio.machine"))
        f.add(i18n.t("studio.name"), TextField(d, (*base, "name")))
        f.add(i18n.t("studio.machine_mode"), ComboField(d, (*base, "mode"), lambda: [
            (i18n.t("studio.mode_override"), "override"), (i18n.t("studio.mode_additive"), "additive")]))
        f.add(i18n.t("studio.weight"), NumberField(d, (*base, "weight"), 0, 1, 0.05, 2))
        mask = machine.get("mask")
        button = QPushButton(i18n.t("studio.mask_all") if not mask else i18n.t("studio.mask_count", count=len(mask)))
        menu = QMenu(button)
        for node in pj.ordered_nodes(d.doc):
            action = menu.addAction(node["name"] or node["id"])
            action.setCheckable(True)
            action.setChecked(not mask or node["id"] in mask)
            action.toggled.connect(lambda checked, nid=node["id"]: self._toggle_mask(machine_id, nid, checked))
        button.setMenu(menu)
        f.add_widget(self._labeled(i18n.t("studio.mask"), button))
        f.add_widget(muted(i18n.t("studio.mask_hint"), "faint", wrap=True))
        return True

    def _toggle_mask(self, machine_id: str, node_id: str, checked: bool) -> None:
        all_nodes = [n["id"] for n in self.document.doc["nodes"]]
        mask = list(self.document.get(("machines", machine_id, "mask")) or all_nodes)
        if checked and node_id not in mask:
            mask.append(node_id)
        elif not checked and node_id in mask:
            mask.remove(node_id)
        self.document.set(("machines", machine_id, "mask"), None if set(mask) >= set(all_nodes) else mask, text="mask")

    def _sequence(self) -> bool:
        sequence_id = self.document.selected("sequence")
        if not sequence_id or self.document.get(("sequences", sequence_id)) is None:
            return False
        f, d = self.form, self.document
        base = ("sequences", sequence_id)
        f.section(i18n.t("studio.sequence"))
        f.add(i18n.t("studio.name"), TextField(d, (*base, "name")))
        f.add(i18n.t("studio.trigger"), ComboField(d, (*base, "trigger"), lambda: _params(d.doc, ("trigger",))))
        f.add(i18n.t("studio.length"), NumberField(d, (*base, "length"), 100, 600000, 100, 0, " " + i18n.t("studio.unit_ms")))
        api = QLabel(f"/api/sequence/{sequence_id}")
        api.setFont(theme.mono_font(8.5))
        api.setTextInteractionFlags(Qt.TextSelectableByMouse)
        f.add_widget(self._labeled("API", api))
        return True

    def _seq_item(self) -> bool:
        sequence_id = self.document.selected("sequence")
        ref = self.document.selection.get("seq_item")
        if not sequence_id or not ref:
            return False
        track, index = ref
        base = ("sequences", sequence_id, "tracks", track, "items", index)
        if self.document.get(base) is None:
            return False
        f, d = self.form, self.document
        f.section(i18n.t("studio.sequence_item"))
        f.add(i18n.t("studio.clip"), ComboField(d, (*base, "clip"), lambda: _clips(d.doc, none=False)))
        f.add(i18n.t("studio.start"), NumberField(d, (*base, "start"), 0, 600000, 50, 0, " " + i18n.t("studio.unit_ms")))
        f.add(i18n.t("studio.length"), NumberField(d, (*base, "length"), 10, 600000, 50, 0, " " + i18n.t("studio.unit_ms")))
        f.add(i18n.t("studio.speed"), NumberField(d, (*base, "speed"), 0.05, 10, 0.1, 2))
        f.add_pair(i18n.t("studio.fades"), NumberField(d, (*base, "fade_in"), 0, 60000, 10, 0, " " + i18n.t("studio.unit_ms")),
                   NumberField(d, (*base, "fade_out"), 0, 60000, 10, 0, " " + i18n.t("studio.unit_ms")))
        delete = QPushButton(" " + i18n.t("studio.delete"))
        delete.setObjectName("danger")
        delete.setIcon(icons.icon("trash", theme.DANGER))
        delete.clicked.connect(lambda: (d.remove(("sequences", sequence_id, "tracks", track, "items"), index, text="remove item"),
                                        d.select("seq_item", None)))
        f.add_widget(delete)
        return True

    @staticmethod
    def _labeled(label: str, widget: QWidget) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        caption = Form.caption(label)
        caption.setMinimumWidth(min(90, caption.minimumSizeHint().width()))
        row.addWidget(caption)
        row.addWidget(Form.shrinkable(widget), 1)
        return holder


class _CurveText(Field):
    """Mapping curve as "in:out" pairs, e.g. "0:0, 0.2:0, 1:1"."""

    def __init__(self, document, path):
        edit = QLineEdit()
        edit.setPlaceholderText("0:0, 1:1")
        super().__init__(document, path, edit)
        edit.editingFinished.connect(self._commit)

    def _commit(self) -> None:
        points = []
        for chunk in self.widget.text().replace(";", ",").split(","):
            if ":" not in chunk:
                continue
            a, b = chunk.split(":", 1)
            try:
                points.append([float(a), float(b)])
            except ValueError:
                continue
        if points:
            self.write(sorted(points))

    def refresh(self) -> None:
        points = self.document.get(self.path) or []
        self.widget.blockSignals(True)
        self.widget.setText(", ".join(f"{p[0]:g}:{p[1]:g}" for p in points if len(p) >= 2))
        self.widget.blockSignals(False)
