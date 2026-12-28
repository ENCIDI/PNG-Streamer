"""The inspector of the event editor: fields of the selected node or frame."""
from typing import Any, Dict, List, Optional, Tuple
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from app.modules import logic_manager as lm, slots, storage_manager as sm
from app.modules.events import canvas, keys, nodes
from app.modules.plugins.host import localized
from app.modules.twitch.account import account
from app.ui import i18n, icons, theme
from app.ui.widgets.key_capture import KeyCapture, KeyList
from app.ui.widgets.common import Combo, ColorButton, muted
from app.ui.studio.events_model import BoardModel, _choice_text, node_title, slot_label
from app.ui.studio.events_board import BoardView


EDITABLE = ("param", "reward", "event_name", "variable", "sequence", "widget_field", "widget_marker")


class CommitEdit(QPlainTextEdit):
    """A multi-line field that says so when it loses focus, so the text is saved at that moment."""

    committed = Signal()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.committed.emit()


class Inspector(QWidget):
    """The properties of the selected node or group."""

    def __init__(self, model: BoardModel, board: BoardView) -> None:
        super().__init__()
        self.model = model
        self.board = board
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        self.title = QLabel()
        self.title.setFont(theme.font(10.5, QFont.DemiBold))
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.hint = muted("", "faint", wrap=True)
        layout.addWidget(self.hint)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(6)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        layout.addWidget(self.form_host)
        self.test = QPushButton(" " + i18n.t("events.test"))
        self.test.setIcon(icons.icon("play", theme.TEXT))
        self.test.setToolTip(i18n.t("events.test_hint"))
        self.test.clicked.connect(self._test)
        layout.addWidget(self.test)
        layout.addStretch()
        self._node_id: Optional[str] = None
        self._shown: Optional[Tuple[str, str]] = None
        self._busy = False
        model.selection.connect(self.refresh)
        model.changed.connect(self.refresh)
        self.refresh()

    def _target(self) -> Optional[Tuple[str, str]]:
        selected = self.model.selected
        if len(selected) == 1 and selected[0][0] in ("node", "groups", "group"):
            return selected[0]
        return None

    def refresh(self) -> None:
        if self._busy:
            return
        target = self._target()
        focused = self.focusWidget()
        editing = focused is not None and self.isAncestorOf(focused) and isinstance(
            focused, (QLineEdit, QPlainTextEdit, QDoubleSpinBox))
        if editing and target is not None and target == self._shown:
            return
        self._busy = True
        try:
            self._clear_form()
            self._shown = target
            self._build(target)
        finally:
            self._busy = False

    def _clear_form(self) -> None:
        """Widgets leave the form one by one: a focused field first gives up its focus (and so saves what was
        typed into the node it belongs to), then it is deleted later, never from inside its own event."""
        while self.form.rowCount():
            row = self.form.takeRow(0)
            for item in (row.labelItem, row.fieldItem):
                widget = item.widget() if item is not None else None
                if widget is not None:
                    widget.clearFocus()
                    widget.hide()
                    widget.deleteLater()

    def _build(self, target: Optional[Tuple[str, str]]) -> None:
        node = self.model.node(target[1]) if target and target[0] == "node" else None
        group = self.model.item("groups", target[1]) if target and target[0] != "node" else None
        self._node_id = node["id"] if node else None
        self.test.setVisible(bool(node) and nodes.TYPES.get(node["type"]) is not None
                             and nodes.TYPES[node["type"]].category == "trigger")
        if group is not None:
            self.title.setText(group["title"] or i18n.t("events.group_title"))
            self.hint.setText("")
            self._group_fields(group)
            return
        if node is None:
            self.title.setText(i18n.t("events.properties"))
            self.hint.setText(i18n.t("events.nothing") if self.model.doc["nodes"] else i18n.t("events.empty"))
            return
        node_type = nodes.TYPES.get(node["type"])
        self.title.setText(node_title(node["type"]))
        if node_type is None:
            self.hint.setText(i18n.t("events.unknown"))
            return
        hint = ""
        if node["type"] == "trigger.key":
            if not keys.SUPPORTED:
                hint = i18n.t("events.keys_unsupported")
            elif node["props"].get("mode") == "random":
                current = canvas.engine.state.get("keys", {}).get(node["id"], {}).get("current")
                hint = i18n.t("events.current_key", key=current or "…")
        elif node["type"] == "data.variable":
            hint = self._variable_hint(node)
        elif node["type"] == "trigger.ban" and account.status() == "connected" and "channel.ban" not in \
                account.eventsub.active:
            hint = i18n.t("events.ban_scope")
        self.hint.setText(hint)
        for prop in node_type.props:
            if not self._visible(node, prop):
                continue
            label = localized(prop.get("label")) if prop.get("label") else i18n.t(f"prop.{prop['id']}")
            field = self._field(node, prop)
            if any(l["to"] == [node["id"], prop["id"]] for l in self.model.doc["links"]):
                field.setEnabled(False)
                field.setToolTip(i18n.t("events.from_wire"))
                label = f"{label} ← {i18n.t('events.from_wire')}"
            self.form.addRow(label, field)

    @staticmethod
    def _visible(node: Dict[str, Any], prop: Dict[str, Any]) -> bool:
        return all(node["props"].get(key, "") in values for key, values in (prop.get("when") or {}).items())

    def _variable_hint(self, node: Dict[str, Any]) -> str:
        props = node["props"]
        if props.get("scope") == "user":
            return i18n.t("events.var_per_user")
        stored = canvas.engine.variable(props.get("name") or "", None)
        return i18n.t("events.var_unset") if stored is None else i18n.t("events.var_now", value=stored)

    def _group_fields(self, group: Dict[str, Any]) -> None:
        title = QLineEdit(group["title"])
        title.editingFinished.connect(lambda: self.model.edit(
            lambda doc: self.model.item("groups", group["id"]).update(title=title.text())))
        self.form.addRow(i18n.t("prop.name"), title)
        enabled = QCheckBox(i18n.t("events.group_on"))
        enabled.setChecked(group["enabled"])
        enabled.toggled.connect(lambda on: self.model.edit(lambda doc: self.model.item("groups", group["id"]).update(
            enabled=on)))
        self.form.addRow("", enabled)
        self.form.addRow(i18n.t("events.group_color"), self._swatches(group))
        for label, key, low, high in (("events.group_fill", "fill", 0, 60), ("events.group_border", "border", 0, 6),
                                      ("events.group_radius", "radius", 0, 40)):
            self.form.addRow(i18n.t(label), self._group_spin(group, key, low, high))
        grid = QWidget()
        cells = QGridLayout(grid)
        cells.setContentsMargins(0, 0, 0, 0)
        cells.setSpacing(6)
        for index, (label, number) in enumerate((("X", 0), ("Y", 1), ("W", 2), ("H", 3))):
            spin = QDoubleSpinBox()
            spin.setDecimals(0)
            low = -100000 if number < 2 else (120 if number == 2 else 60)
            spin.setRange(low, 100000)
            spin.setValue(group["rect"][number])
            spin.setPrefix(label + "  ")
            spin.editingFinished.connect(lambda n=number, s=spin: self._group_rect(group["id"], n, s.value()))
            cells.addWidget(spin, index // 2, index % 2)
        self.form.addRow(i18n.t("events.group_bounds"), grid)
        fit = QPushButton(i18n.t("events.group_fit"))
        fit.setToolTip(i18n.t("events.group_fit_hint"))
        fit.clicked.connect(lambda: self._group_fit(group["id"]))
        self.form.addRow("", fit)

    def _swatches(self, group: Dict[str, Any]) -> QWidget:
        button = ColorButton(group["color"])
        button.set_title(i18n.t("events.group_color"))
        button.colorChanged.connect(lambda color: self.model.edit(
            lambda doc: self.model.item("groups", group["id"]).update(color=color)))
        return button

    def _group_spin(self, group: Dict[str, Any], key: str, low: int, high: int) -> QWidget:
        spin = QDoubleSpinBox()
        spin.setDecimals(0)
        spin.setRange(low, high)
        spin.setValue(group.get(key, 0))
        spin.editingFinished.connect(lambda: self.model.edit(
            lambda doc: self.model.item("groups", group["id"]).update({key: int(spin.value())}),
            merge=f"{group['id']}:{key}"))
        return spin

    def _group_rect(self, group_id: str, index: int, value: float) -> None:
        group = self.model.item("groups", group_id)
        if group is None or group["rect"][index] == value:
            return
        old = list(group["rect"])

        def change(doc):
            target = self.model.item("groups", group_id)
            target["rect"][index] = value
            if index < 2:
                shift = value - old[index]
                for node in doc["nodes"]:
                    if old[0] <= node["x"] <= old[0] + old[2] and old[1] <= node["y"] <= old[1] + old[3]:
                        node["x" if index == 0 else "y"] += shift

        self.model.edit(change)

    def _group_fit(self, group_id: str) -> None:
        group = self.model.item("groups", group_id)
        if group is None:
            return
        x, y, w, h = group["rect"]
        inside = [n for n in self.model.doc["nodes"] if x <= n["x"] <= x + w and y <= n["y"] <= y + h]
        if not inside:
            return
        area = QRectF()
        for node in inside:
            item = self.board.node_items.get(node["id"])
            size = item.boundingRect() if item is not None else QRectF(0, 0, 200, 80)
            area = area.united(size.translated(node["x"], node["y"]))
        rect = [round(area.left() - 20), round(area.top() - 40), round(area.width() + 40), round(area.height() + 60)]
        self.model.edit(lambda doc: self.model.item("groups", group_id).update(rect=rect))

    def _set(self, node_id: str, key: str, value: Any) -> None:
        node = self.model.node(node_id)
        if node is None or node["props"].get(key) == value:
            return
        self.model.edit(lambda doc: self.model.node(node_id)["props"].__setitem__(key, value), merge=f"{node_id}:{key}")

    def _data_combo(self, node_id: str, key: str, items, current: Any, convert=None) -> QWidget:
        combo = Combo()
        combo.set_items(items, current)
        combo.currentIndexChanged.connect(
            lambda _: self._set(node_id, key, convert(combo.currentData()) if convert else combo.currentData()))
        return combo

    def _field_bool(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        box = QCheckBox()
        box.setChecked(bool(value))
        box.toggled.connect(lambda on: self._set(node_id, key, on))
        return box

    def _field_number(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        spin = QDoubleSpinBox()
        spin.setRange(float(prop.get("low", -1_000_000)), float(prop.get("high", 1_000_000)))
        spin.setDecimals(0 if key in ("slot", "outputs", "every", "count", "minimum") else 2)
        try:
            spin.setValue(float(value or 0))
        except (TypeError, ValueError):
            spin.setValue(0)
        spin.editingFinished.connect(lambda: self._set(node_id, key, spin.value()))
        return spin

    def _field_choice(self, node, prop, value, kind) -> QWidget:
        choices = (prop.get("by_type") or {}).get(node["props"].get("type")) or prop.get("choices") or ()
        return self._data_combo(node["id"], prop["id"], [(_choice_text(c), c) for c in choices], value)

    def _field_slot(self, node, prop, value, kind) -> QWidget:
        items = [(slot_label(s["id"]), s["id"]) for s in slots.list_slots()]
        return self._data_combo(node["id"], prop["id"], items, int(value or 1))

    def _field_widget(self, node, prop, value, kind) -> QWidget:
        from app.modules.widgets import store

        items = [(w["name"] or w["id"], w["id"]) for w in store.list_widgets()]
        return self._data_combo(node["id"], prop["id"], items, value or "", lambda data: data or "")

    def _field_voice(self, node, prop, value, kind) -> QWidget:
        from app.modules.tts import engines

        items = [(i18n.t("tts.voice_default"), "")] + [(f"{v['name']} · {v['engine']}", v["id"]) for v in engines.voices()]
        return self._data_combo(node["id"], prop["id"], items, value or "")

    def _field_key(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        capture = KeyCapture()
        capture.set_key(str(value or ""))
        capture.captured.connect(lambda name: self._set(node_id, key, name))
        return capture

    def _field_keys(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        picked = KeyList(keys.split_keys(value))
        picked.changed.connect(lambda text: self._set(node_id, key, text))
        return picked

    def _field_picker(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        combo = Combo()
        combo.setEditable(kind in EDITABLE)
        combo.set_items(self._choices(node, kind), value)
        if kind in EDITABLE and not combo.count():
            combo.lineEdit().setPlaceholderText(i18n.t("events.pick_empty"))
        if kind in EDITABLE and value and combo.findData(value) < 0:
            combo.setEditText(str(value))
        combo.currentIndexChanged.connect(lambda _: self._set(node_id, key, combo.currentData() or combo.currentText()))
        if combo.isEditable():
            combo.lineEdit().editingFinished.connect(lambda: self._set(
                node_id, key, combo.currentData() if combo.currentText() == combo.itemText(combo.currentIndex())
                else combo.currentText()))
        return combo

    def _field_list(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        edit = CommitEdit(chr(10).join(nodes.nodes_data.as_text(i) for i in nodes.nodes_data.to_list(value)))
        edit.setFixedHeight(64)
        edit.committed.connect(lambda: self._set(node_id, key, nodes.nodes_data.to_list(edit.toPlainText())))
        return edit

    def _field_text(self, node, prop, value, kind) -> QWidget:
        node_id, key = node["id"], prop["id"]
        if key in ("template", "lines", "cases") or (key == "text" and node["type"].startswith("action.")):
            edit = CommitEdit(str(value or ""))
            edit.setFixedHeight(64)
            edit.committed.connect(lambda: self._set(node_id, key, edit.toPlainText()))
            if key != "template":
                return edit
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(4)
            column.addWidget(edit)
            column.addWidget(self._insert_menu(node, edit))
            return holder
        line = QLineEdit(str(value or ""))
        line.editingFinished.connect(lambda: self._set(node_id, key, line.text()))
        return line

    _FIELD_BUILDERS = {
        "bool": _field_bool, "number": _field_number, "choice": _field_choice, "slot": _field_slot,
        "widget": _field_widget, "voice": _field_voice, "key": _field_key, "keys": _field_keys, "list": _field_list,
        "param": _field_picker, "image_profile": _field_picker, "sound_profile": _field_picker,
        "reward": _field_picker, "event_name": _field_picker, "variable": _field_picker, "sequence": _field_picker,
        "widget_field": _field_picker, "widget_marker": _field_picker, "function": _field_picker,
    }

    def _field(self, node: Dict[str, Any], prop: Dict[str, Any]) -> QWidget:
        kind = prop["type"]
        if kind == "typed":
            kind = nodes.variable_kind(node["props"])
        elif kind == "profile":
            kind = "sound_profile" if node["props"].get("kind") == "sound" else "image_profile"
        builder = self._FIELD_BUILDERS.get(kind, Inspector._field_text)
        return builder(self, node, prop, node["props"].get(prop["id"]), kind)

    def _insert_menu(self, node: Dict[str, Any], edit: "CommitEdit") -> QWidget:
        combo = Combo()
        combo.setFocusPolicy(Qt.NoFocus)
        combo.set_items([(i18n.t("events.insert_field"), "")] + [("{" + n + "}", n) for n in ("a", "b", "c")], "")

        def insert(_: int) -> None:
            name = combo.currentData()
            if name:
                edit.insertPlainText("{" + name + "}")
                edit.setFocus()
            combo.setCurrentIndex(0)

        combo.currentIndexChanged.connect(insert)
        return combo

    @staticmethod
    def _profile_options(profiles) -> List[Tuple[str, Any]]:
        return [(p.get("name") or str(p["id"]), str(p["id"])) for p in profiles]

    def _choices_image_profile(self, node, kind) -> List[Tuple[str, Any]]:
        return self._profile_options(sm.list_profiles())

    def _choices_sound_profile(self, node, kind) -> List[Tuple[str, Any]]:
        return self._profile_options(sm.list_sound_profiles())

    def _choices_reward(self, node, kind) -> List[Tuple[str, Any]]:
        return [(title, title) for title in account.reward_titles() if title]

    def _choices_names(self, node, kind) -> List[Tuple[str, Any]]:
        wanted = {"trigger.custom": "action.publish", "action.publish": "trigger.custom",
                  "flow.wait_event": "action.publish", "data.variable": "data.variable"}[node["type"]]
        names = sorted({str(n["props"].get("name") or "") for n in self.model.doc["nodes"]
                        if n["type"] == wanted and n["id"] != node["id"]} - {""})
        return [(name, name) for name in names]

    def _choices_widget_field(self, node, kind) -> List[Tuple[str, Any]]:
        from app.modules.widgets import store

        found = store.load(str(node["props"].get("widget") or "")) or {}
        return [(name, name) for name in sorted(found.get("fields") or {})]

    def _choices_function(self, node, kind) -> List[Tuple[str, Any]]:
        return [(name, name) for name in sorted(set(nodes.nodes_flow.function_names(self.model.doc)) - {""})]

    def _choices_widget_marker(self, node, kind) -> List[Tuple[str, Any]]:
        from app.modules.widgets import store

        found = store.load(str(node["props"].get("widget") or "")) or {"clip": {"markers": []}}
        return [(name, name) for name in sorted({m["name"] for m in found["clip"]["markers"]})]

    @staticmethod
    def _slot_profile(node):
        slot = int(node["props"].get("slot") or 1)
        return lm.get_active_image_profile() if slot == 1 else slots.image_profile(slot)

    def _choices_sequence(self, node, kind) -> List[Tuple[str, Any]]:
        from app.modules.studio_bridge import sequence_names

        return [(name, name) for name in sequence_names(self._slot_profile(node))]

    def _choices_param(self, node, kind) -> List[Tuple[str, Any]]:
        profile = self._slot_profile(node)
        from app.modules.studio_bridge import bound_params

        return [(p.get("name") or p["id"], p["id"]) for p in bound_params(profile)]

    _CHOICE_SOURCES = {
        "image_profile": _choices_image_profile, "sound_profile": _choices_sound_profile, "reward": _choices_reward,
        "event_name": _choices_names, "variable": _choices_names, "widget_field": _choices_widget_field,
        "function": _choices_function, "widget_marker": _choices_widget_marker, "sequence": _choices_sequence,
    }

    def _choices(self, node: Dict[str, Any], kind: str) -> List[Tuple[str, Any]]:
        return self._CHOICE_SOURCES.get(kind, Inspector._choices_param)(self, node, kind)

    def _test(self) -> None:
        if self._node_id:
            self.model.save_now()
            run = canvas.engine.test(self._node_id)
            if run is not None:
                self.board.replay(run.path)
                self.board.show_values(run.seen)
