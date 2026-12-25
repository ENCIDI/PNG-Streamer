import copy

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QWidget

from app.modules.events import nodes
from app.modules.twitch.account import account
from app.modules.widgets import store
from app.ui.studio import events_editor as ee
from app.ui.widgets.key_capture import KeyCapture, KeyList

CHOICE_KINDS = ("image_profile", "sound_profile", "reward", "event_name", "variable", "widget_field", "function",
                "widget_marker", "sequence", "param")
KIND_NODES = {"event_name": ("trigger.custom", "action.publish", "flow.wait_event"), "variable": ("data.variable",)}


def install_stubs(monkeypatch):
    monkeypatch.setattr(account, "reward_titles", lambda: ["Hydrate", "", "Dance"])
    monkeypatch.setattr(store, "list_widgets", lambda: [{"id": "w1", "name": "One"}, {"id": "w2", "name": ""}])
    found = {"w1": {"fields": {"score": 1, "name": "x"}, "clip": {"markers": [{"name": "hit"}, {"name": "miss"}, {"name": "hit"}]}}}
    monkeypatch.setattr(store, "load", lambda widget_id: found.get(widget_id))
    from app.modules import studio_bridge

    monkeypatch.setattr(studio_bridge, "sequence_names", lambda profile: ["wave", "nod"])
    monkeypatch.setattr(studio_bridge, "bound_params", lambda profile: [{"id": "p1", "name": "Mouth"}, {"id": "p2"}])
    from app.modules.tts import engines

    monkeypatch.setattr(engines, "voices", lambda: [{"id": "v1", "name": "Anna", "engine": "neural"},
                                                    {"id": "v2", "name": "Bob", "engine": "sapi"}])


def describe(widget):
    if isinstance(widget, QCheckBox):
        return ["check", widget.isChecked()]
    if isinstance(widget, QDoubleSpinBox):
        return ["spin", widget.minimum(), widget.maximum(), widget.decimals(), widget.value()]
    if isinstance(widget, QComboBox):
        items = [[widget.itemText(i), widget.itemData(i)] for i in range(widget.count())]
        placeholder = widget.lineEdit().placeholderText() if widget.isEditable() else None
        return ["combo", type(widget).__name__, widget.isEditable(), items, widget.currentIndex(), widget.currentText(),
                placeholder, int(widget.focusPolicy().value)]
    if isinstance(widget, KeyCapture):
        return ["keycapture", widget.key(), widget.text()]
    if isinstance(widget, KeyList):
        return ["keylist", widget.keys()]
    if isinstance(widget, QPlainTextEdit):
        return ["commit", type(widget).__name__, widget.toPlainText(), widget.minimumHeight(), widget.maximumHeight()]
    if isinstance(widget, QLineEdit):
        return ["line", widget.text()]
    return ["widget", type(widget).__name__, [describe(c) for c in widget.children() if isinstance(c, QWidget)]]


def poke(widget, log_name):
    if isinstance(widget, QCheckBox):
        widget.setChecked(not widget.isChecked())
    elif isinstance(widget, QDoubleSpinBox):
        widget.setValue(min(widget.maximum(), widget.minimum() + 3))
        widget.editingFinished.emit()
    elif isinstance(widget, QComboBox):
        if widget.count() > 1:
            widget.setCurrentIndex(widget.count() - 1)
        if widget.isEditable():
            widget.setEditText("typed")
            widget.lineEdit().editingFinished.emit()
    elif isinstance(widget, KeyCapture):
        widget.captured.emit("F5")
    elif isinstance(widget, KeyList):
        widget.changed.emit("a+b")
    elif isinstance(widget, QPlainTextEdit):
        widget.setPlainText("zz")
        widget.committed.emit()
    elif isinstance(widget, QLineEdit):
        widget.setText("zz")
        widget.editingFinished.emit()
    else:
        for child in widget.children():
            if isinstance(child, QWidget):
                poke(child, log_name)


def make_node(editor, type_name, props):
    node_id = editor.model.add_node(type_name, QPointF(0, 0))
    node = editor.model.node(node_id)
    node["props"].update(copy.deepcopy(props))
    return node


def loose_node(type_name, props):
    return {"id": "loose", "type": type_name, "props": {**nodes.TYPES[type_name].defaults(), **copy.deepcopy(props)}}


def prop_variants(type_name, prop):
    yield {}
    key, kind = prop["id"], prop["type"]
    if kind == "choice":
        choices = list((prop.get("by_type") or {}).get("number") or prop.get("choices") or ())
        for choice in choices:
            yield {key: choice}
        for by_type in (prop.get("by_type") or {}):
            yield {"type": by_type, key: (prop.get("by_type")[by_type] or [None])[0]}
    elif kind == "number":
        yield {key: "oops"}
        yield {key: None}
        yield {key: 7.5}
    elif kind == "bool":
        yield {key: True}
    elif kind == "slot":
        yield {key: 2}
        yield {key: 99}
    elif kind == "typed":
        for variable_kind in nodes.VARIABLE_KINDS:
            yield {"type": variable_kind, key: {"bool": True, "number": 3, "list": ["a", {"b": 1}]}.get(variable_kind, "hello")}
    elif kind == "profile":
        yield {"kind": "sound", key: "1"}
        yield {"kind": "image", key: "1"}
    elif kind in ("key", "keys", "text", "widget", "voice", "reward", "event_name", "variable", "param", "sequence",
                  "widget_field", "widget_marker", "function", "list"):
        for value in ("a+b", "Hydrate", "w1", "v2", "score", "hit", "missing", "1"):
            yield {key: value}
        yield {key: ["x", "y"]}


def field_scenarios(editor):
    out = {}
    inspector = editor.inspector
    for type_name, node_type in nodes.TYPES.items():
        for prop in node_type.props:
            for index, variant in enumerate(prop_variants(type_name, prop)):
                node = loose_node(type_name, {"widget": "w1", **variant})
                widget = inspector._field(node, prop)
                calls = []
                inspector._set = lambda node_id, key, value, calls=calls: calls.append([key, value])
                poke(widget, "x")
                del inspector._set
                out[f"{type_name}|{prop['id']}|{index}"] = {"widget": describe(widget), "calls": calls}
    return out


def choice_scenarios(editor):
    out = {}
    inspector = editor.inspector
    for kind in CHOICE_KINDS:
        types = KIND_NODES.get(kind, ("action.avatar", "trigger.chat_message"))
        for type_name in types:
            for props in ({}, {"widget": "w1"}, {"widget": "none"}, {"slot": 2}, {"slot": 1}):
                node = make_node(editor, type_name, props)
                out[f"{kind}|{type_name}|{sorted(props.items())}"] = inspector._choices(node, kind)
    other = make_node(editor, "trigger.custom", {"name": "alpha"})
    make_node(editor, "action.publish", {"name": "beta"})
    make_node(editor, "action.publish", {"name": ""})
    make_node(editor, "data.variable", {"name": "score"})
    make_node(editor, "function.define", {"name": "helper"})
    for kind in ("event_name", "variable", "function"):
        for type_name in KIND_NODES.get(kind, ("trigger.custom",)):
            node = make_node(editor, type_name, {"name": "own"})
            out[f"with-nodes|{kind}|{type_name}"] = inspector._choices(node, kind)
    assert other
    return out


def all_scenarios(editor):
    return {**{"field|" + k: v for k, v in field_scenarios(editor).items()},
            **{"choices|" + k: v for k, v in choice_scenarios(editor).items()}}
