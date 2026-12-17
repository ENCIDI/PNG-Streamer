"""How an advanced profile drives its scene's inputs (the bindings card of the
image profile editor)."""
import copy
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from app.studio import bindings as bd
from app.ui import hotkeys, i18n, icons, theme
from app.ui.widgets.common import Card, Combo, LabeledSlider, SwitchRow, chip, muted, number_field


def _source_label(source: str) -> str:
    return i18n.t(f"studio.source_{source.replace('.', '_')}")


class _BindingRow(QFrame):
    changed = Signal()

    def __init__(self, param: Dict[str, Any], binding: Dict[str, Any], port: Callable[[], int]):
        super().__init__()
        self.setObjectName("subcard")
        self.param = param
        self.binding = copy.deepcopy(binding)
        self._port = port
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        name = QLabel(param.get("name") or param["id"])
        name.setFont(theme.font(10, QFont.DemiBold))
        top.addWidget(name)
        top.addWidget(chip(i18n.t(f"grid.kind_{param['type']}")))
        top.addStretch()
        top.addWidget(muted(i18n.t("bind.source")))
        self.source = Combo()
        self.source.setMinimumWidth(280)
        options = bd.SOURCES_FOR_TYPE.get(param["type"], ("none",))
        self.source.set_items([(_source_label(s), s) for s in options],
                              self.binding["source"] if self.binding["source"] in options else "none")
        self.source.currentIndexChanged.connect(self._on_source)
        top.addWidget(self.source)
        layout.addLayout(top)
        self.details = QHBoxLayout()
        self.details.setSpacing(12)
        layout.addLayout(self.details)
        self._build_details()

    def value(self) -> Dict[str, Any]:
        """Only what differs from the scene's suggestion and the defaults."""
        base = bd.normalize_binding(None, self.param)
        return {key: copy.deepcopy(value) for key, value in self.binding.items() if value != base.get(key)}

    def _on_source(self, _index: int) -> None:
        self.binding["source"] = self.source.currentData()
        self._build_details()
        self.changed.emit()

    def _set(self, key: str, value: Any, sub: Optional[str] = None) -> None:
        if sub is None:
            self.binding[key] = value
        else:
            self.binding[key] = {**self.binding[key], sub: value}
        self.changed.emit()

    def _ms(self, key: str, sub: str, label: str, maximum: int = 5000) -> None:
        box = QVBoxLayout()
        box.setSpacing(4)
        box.addWidget(muted(label))
        field = number_field(0, maximum, 10)
        field.setSuffix(" " + i18n.t("studio.unit_ms"))
        field.setValue(int(self.binding[key][sub]))
        field.valueChanged.connect(lambda v: self._set(key, v, sub))
        box.addWidget(field)
        self.details.addLayout(box)

    SHAPES = {"linear": 0.5, "soft": 0.72, "strong": 0.28}

    @staticmethod
    def _read_curve(curve) -> tuple:
        points = sorted((float(p[0]), float(p[1])) for p in curve if len(p) >= 2)
        low = max((x for x, y in points if y <= 0.0), default=0.0)
        high = min((x for x, y in points if y >= 1.0), default=1.0)
        middle = [(x, y) for x, y in points if 0.0 < y < 1.0]
        shape = "linear"
        if middle:
            _, y = middle[0]
            shape = min(_BindingRow.SHAPES, key=lambda name: abs(_BindingRow.SHAPES[name] - y))
        return low, high, shape

    def _write_curve(self, low: float, high: float, shape: str) -> None:
        high = max(high, low + 0.05)
        middle = (low + high) / 2
        curve = [[0.0, 0.0], [round(low, 3), 0.0], [round(middle, 3), self.SHAPES[shape]], [round(high, 3), 1.0], [1.0, 1.0]]
        self._set("curve", curve)

    def _sensitivity(self) -> None:
        low, high, shape = self._read_curve(self.binding["curve"])
        box = QVBoxLayout()
        box.setSpacing(4)
        box.addWidget(muted(i18n.t("bind.curve_shape")))
        combo = Combo()
        combo.set_items([(i18n.t(f"bind.curve_{name}"), name) for name in self.SHAPES], shape)
        box.addWidget(combo)
        self.details.addLayout(box)
        start = LabeledSlider(0, 60, lambda v: f"{v}%", i18n.t("bind.curve_low"))
        start.setValue(round(low * 100))
        full = LabeledSlider(20, 100, lambda v: f"{v}%", i18n.t("bind.curve_high"))
        full.setValue(round(high * 100))
        update = lambda *_: self._write_curve(start.value() / 100, full.value() / 100, combo.currentData())  # noqa: E731
        start.valueChanged.connect(update)
        full.valueChanged.connect(update)
        combo.currentIndexChanged.connect(update)
        self.details.addWidget(start, 1)
        self.details.addWidget(full, 1)

    def _build_details(self) -> None:
        while self.details.count():
            item = self.details.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                inner = item.layout()
                while inner.count():
                    child = inner.takeAt(0)
                    if child.widget():
                        child.widget().deleteLater()
        source, kind = self.binding["source"], self.param["type"]
        if source == "mic.volume":
            self._sensitivity()
            self._ms("smooth", "attack_ms", i18n.t("bind.attack"))
            self._ms("smooth", "release_ms", i18n.t("bind.release"))
        elif source in ("mouse.x", "mouse.y"):
            self._ms("smooth", "attack_ms", i18n.t("bind.attack"))
            self._ms("smooth", "release_ms", i18n.t("bind.release"))
            self.details.addWidget(muted(i18n.t("bind.smooth_hint"), "faint", wrap=True), 1)
        elif source in ("mic.speaking", "mic.start", "mic.end"):
            slider = LabeledSlider(1, 100, lambda v: f"{v}%", i18n.t("bind.threshold"))
            slider.setValue(round(self.binding["threshold"] * 100))
            slider.valueChanged.connect(lambda v: self._set("threshold", v / 100))
            self.details.addWidget(slider, 1)
        elif source == "blink":
            self._ms("blink", "min_ms", i18n.t("images.blink_min"), 60000)
            self._ms("blink", "max_ms", i18n.t("images.blink_max"), 60000)
            self.details.addStretch()
        elif source == "none" and kind in ("trigger", "bool"):
            if hotkeys.SUPPORTED:
                box = QVBoxLayout()
                box.setSpacing(4)
                box.addWidget(muted(i18n.t("studio.hotkey")))
                edit = hotkeys.HotkeyEdit()
                edit.set_value(self.binding["hotkey"])
                edit.set_placeholder(i18n.t("expressions.hotkey_placeholder"))
                edit.keySequenceChanged.connect(lambda *_: self._set("hotkey", edit.value()))
                box.addWidget(edit)
                self.details.addLayout(box, 1)
                if kind == "bool":
                    mode_box = QVBoxLayout()
                    mode_box.setSpacing(4)
                    mode_box.addWidget(muted(i18n.t("studio.hotkey_mode")))
                    mode = Combo()
                    mode.set_items([(i18n.t("studio.hotkey_toggle"), "toggle"), (i18n.t("studio.hotkey_hold"), "hold")],
                                   self.binding["hotkey_mode"])
                    mode.currentIndexChanged.connect(lambda _: self._set("hotkey_mode", mode.currentData()))
                    mode_box.addWidget(mode)
                    self.details.addLayout(mode_box)
            else:
                copy_command = QPushButton(" " + i18n.t("expressions.copy_command"))
                copy_command.setIcon(icons.icon("copy", theme.TEXT))
                copy_command.setToolTip(i18n.t("expressions.command_hint"))
                copy_command.clicked.connect(lambda: QGuiApplication.clipboard().setText(
                    hotkeys.shortcut_command(self.param["id"], self._port())))
                self.details.addWidget(copy_command)
                self.details.addStretch()
            launch = SwitchRow(i18n.t("studio.show_in_launch"))
            launch.setChecked(self.binding["show_in_launch"])
            launch.toggled.connect(lambda on: self._set("show_in_launch", on))
            self.details.addWidget(launch)
        elif source == "none":
            self.details.addWidget(muted(i18n.t("bind.manual_number"), "faint", wrap=True), 1)
        else:
            self.details.addWidget(muted(i18n.t(f"bind.hint_{source.replace('.', '_')}"), "faint", wrap=True), 1)


class BindingsCard(Card):
    """One row per scene input: what drives it and how."""

    changed = Signal()

    def __init__(self, port: Callable[[], int]):
        super().__init__()
        self._port = port
        self.hint = muted("", "faint", wrap=True)
        self.body.addWidget(self.hint)
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setSpacing(8)
        self.body.addLayout(self.rows_layout)
        self.empty = muted("", "faint", wrap=True)
        self.body.addWidget(self.empty)
        self.rows: List[_BindingRow] = []
        self._extra: Dict[str, Dict[str, Any]] = {}
        self.retranslate()

    def set_scene(self, doc: Optional[Dict[str, Any]], bindings: Dict[str, Any]) -> None:
        for row in self.rows:
            row.deleteLater()
        self.rows = []
        params = (doc or {}).get("params", [])
        ids = {p["id"] for p in params}
        self._extra = {k: v for k, v in (bindings or {}).items() if k not in ids}
        for param in params:
            row = _BindingRow(param, bd.normalize_binding((bindings or {}).get(param["id"]), param), self._port)
            row.changed.connect(self.changed)
            self.rows_layout.addWidget(row)
            self.rows.append(row)
        self.empty.setVisible(not self.rows)

    def value(self) -> Dict[str, Dict[str, Any]]:
        result = copy.deepcopy(self._extra)
        for row in self.rows:
            changed = row.value()
            if changed:
                result[row.param["id"]] = changed
        return result

    def retranslate(self) -> None:
        self.set_title(i18n.t("bind.title"))
        self.hint.setText(i18n.t("bind.hint"))
        self.empty.setText(i18n.t("bind.empty"))
