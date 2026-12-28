"""Parameters list with live controls, plus the simulation box (microphone,
manual volume, record and replay)."""
from typing import Dict

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget

from app.modules import audio_manager as am
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio import edit_ops as ops
from app.ui.studio.controller import RECORD_SECONDS, StudioController
from app.ui.widgets import dialogs
from app.ui.widgets.common import Combo, Switch, clear_layout, eyebrow, muted


class _ParamRow(QFrame):
    """One input: its name and live control on top, what it is and where its
    value comes from below; a number gets a full-width slider. Nothing has a
    fixed width, so the row never grows wider than a narrow panel."""

    def __init__(self, panel: "ParamsPanel", param: Dict):
        super().__init__()
        self.panel = panel
        self.param = param
        self.setObjectName("subcard")
        self.setCursor(Qt.PointingHandCursor)
        grid = QGridLayout(self)
        grid.setContentsMargins(10, 6, 8, 7)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(1)
        name = QLabel(param["name"] or param["id"])
        name.setWordWrap(True)
        grid.addWidget(name, 0, 0)
        self.source = QLabel()
        self.source.setObjectName("faint")
        self.source.setWordWrap(True)
        grid.addWidget(self.source, 1, 0, 1, 2)
        self.value = QLabel()
        self.value.setObjectName("faint")
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if param["type"] == "trigger":
            self.control = QPushButton()
            self.control.setObjectName("flat")
            self.control.setIcon(icons.icon("play", theme.ACCENT))
            self.control.setToolTip(i18n.t("studio.fire"))
            self.control.clicked.connect(lambda: panel.controller.fire(param["id"]))
            grid.addWidget(self.value, 0, 1)
            grid.addWidget(self.control, 0, 2, 2, 1, Qt.AlignVCenter)
        elif param["type"] == "bool":
            self.control = Switch()
            self.control.toggled.connect(lambda v: panel.controller.set_param(param["id"], v))
            grid.addWidget(self.control, 0, 2, 2, 1, Qt.AlignVCenter)
        else:
            self.control = QSlider(Qt.Horizontal)
            self.control.setRange(0, 1000)
            self.control.setMinimumWidth(40)
            self.control.valueChanged.connect(self._slide)
            grid.addWidget(self.value, 0, 1, 1, 2)
            grid.addWidget(self.control, 2, 0, 1, 3)
        grid.setColumnStretch(0, 1)
        self._source = None

    def _slide(self, position: int) -> None:
        low, high = float(self.param["min"]), float(self.param["max"])
        self.panel.controller.set_param(self.param["id"], low + (high - low) * position / 1000)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.panel.controller.document.select("param", self.param["id"])

    def contextMenuEvent(self, event) -> None:
        controller = self.panel.controller
        document = controller.document
        pid = self.param["id"]
        menu = QMenu(self)
        menus.title(menu, self.param["name"] or pid)
        if self.param["type"] == "trigger":
            menus.item(menu, i18n.t("studio.fire"), lambda: controller.fire(pid), "play")
        else:
            menus.item(menu, i18n.t("params.reset_value"), lambda: controller.set_param(pid, self.param.get("default", 0)),
                       "undo")
        menus.item(menu, i18n.t("studio.properties"), lambda: document.select("param", pid), "settings")
        menus.item(menu, i18n.t("studio.rename") + "…", self._rename, "edit")
        menu.addSeparator()
        menus.item(menu, i18n.t("studio.delete"), lambda: ops.delete_param(document, pid), "trash", danger=True)
        menu.addSeparator()
        self.panel.fill_add_menu(menu.addMenu(icons.icon("plus", theme.TEXT), i18n.t("studio.add_param")))
        menus.popup(menu, event.globalPos())

    def _rename(self) -> None:
        name = dialogs.prompt_text(self.window(), i18n.t("studio.rename"), self.param["name"] or "")
        if name:
            self.panel.controller.document.set(("params", self.param["id"], "name"), name, text="rename")

    def show_value(self, value, live: bool, source: str) -> None:
        manual = source == "none"
        if source != self._source:
            self._source = source
            kind = i18n.t(f"studio.type_{self.param['type']}")
            origin = i18n.t("studio.by_hand") if manual else i18n.t(f"studio.source_{source.replace('.', '_')}")
            parts = [kind] if origin == (self.param["name"] or self.param["id"]) else [kind, origin]
            self.source.setText(" · ".join(parts))
        self.control.setEnabled(live and (manual or self.param["type"] == "trigger"))
        if self.param["type"] == "trigger":
            self.value.setText("●" if value else "")
            self.value.setStyleSheet(f"color: {theme.ACCENT};")
        elif self.param["type"] == "bool":
            self.control.blockSignals(True)
            self.control.setChecked(bool(value))
            self.control.blockSignals(False)
        else:
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = 0.0
            low, high = float(self.param["min"]), float(self.param["max"])
            if not self.control.isSliderDown():
                self.control.blockSignals(True)
                self.control.setValue(int((number - low) / (high - low) * 1000) if high != low else 0)
                self.control.blockSignals(False)
            self.value.setText(f"{number:.2f}")


class ParamsPanel(QWidget):
    def __init__(self, controller: StudioController):
        super().__init__()
        self.controller = controller
        self.document = controller.document
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        self.setStatusTip(i18n.t("studio.inputs_hint"))
        layout.addLayout(self._build_head())
        content = self._build_scroll(layout)
        self.rows: Dict[str, _ParamRow] = {}
        content.addWidget(self._build_simulation(controller))
        content.addStretch()

        self.document.changed.connect(lambda paths: self.rebuild() if any(p and p[0] == "params" for p in paths) else None)
        controller.simulation_changed.connect(self._sync_sim)
        controller.mode_changed.connect(self._sync_sim)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_values)
        self._timer.start(66)
        self.rebuild()
        self._sync_sim()

    def _build_head(self) -> QHBoxLayout:
        head = QHBoxLayout()
        add = QPushButton(" " + i18n.t("studio.add_param"))
        add.setIcon(icons.icon("plus", theme.TEXT))
        menu = QMenu(add)
        self.fill_add_menu(menu)
        add.setMenu(menu)
        head.addWidget(add)
        head.addStretch()
        return head

    def _build_scroll(self, layout: QVBoxLayout) -> QVBoxLayout:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        content = QVBoxLayout(holder)
        content.setContentsMargins(0, 0, 6, 0)
        content.setSpacing(10)
        rows = QWidget()
        self.rows_layout = QVBoxLayout(rows)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        content.addWidget(rows)
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)
        return content

    def _build_simulation(self, controller: StudioController) -> QFrame:
        sim = QFrame()
        self.sim = sim
        sim.setObjectName("subcard")
        sim_layout = QVBoxLayout(sim)
        sim_layout.setContentsMargins(10, 8, 10, 10)
        sim_layout.setSpacing(6)
        sim_layout.addWidget(eyebrow(i18n.t("studio.simulation")))
        sim_layout.addWidget(muted(i18n.t("sim.controls"), "muted", wrap=True))
        self._build_profile_picker(sim_layout, controller)
        sim_layout.addLayout(self._build_mic_row(controller))
        sim_layout.addLayout(self._build_volume_row(controller))
        sim_layout.addWidget(muted(i18n.t("sim.mouse"), "faint", wrap=True))
        sim_layout.addWidget(self._build_typing_button(controller))
        sim_layout.addLayout(self._build_record_row())
        self.sim_hint = muted("", "faint", wrap=True)
        sim_layout.addWidget(self.sim_hint)
        return sim

    def _build_profile_picker(self, sim_layout: QVBoxLayout, controller: StudioController) -> None:
        self.profile_combo = Combo()
        self.profile_combo.setSizeAdjustPolicy(Combo.AdjustToMinimumContentsLengthWithIcon)
        self.profile_combo.setMinimumContentsLength(8)
        self.profile_combo.currentIndexChanged.connect(
            lambda _: None if self._syncing else controller.set_preview_profile(self.profile_combo.currentData()))
        sim_layout.addWidget(self.profile_combo)
        self.profile_hint = muted("", "faint", wrap=True)
        sim_layout.addWidget(self.profile_hint)
        self._syncing = False

    def _build_mic_row(self, controller: StudioController) -> QHBoxLayout:
        mic_row = QHBoxLayout()
        mic_row.addWidget(QLabel(i18n.t("studio.live_mic")), 1)
        self.mic_switch = Switch()
        self.mic_switch.setChecked(controller.live_mic)
        self.mic_switch.toggled.connect(controller.set_live_mic)
        mic_row.addWidget(self.mic_switch)
        return mic_row

    def _build_volume_row(self, controller: StudioController) -> QHBoxLayout:
        volume_row = QHBoxLayout()
        self.volume_label = muted(i18n.t("sim.mic_level"))
        volume_row.addWidget(self.volume_label)
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.valueChanged.connect(lambda v: (setattr(controller, "sim_volume", float(v)),
                                                    self.volume_value.setText(f"{v}%")))
        volume_row.addWidget(self.volume, 1)
        self.volume_value = muted("0%")
        self.volume_value.setFixedWidth(36)
        volume_row.addWidget(self.volume_value)
        return volume_row

    def _build_typing_button(self, controller: StudioController) -> QPushButton:
        typing = QPushButton(" " + i18n.t("sim.typing"))
        typing.setIcon(icons.icon("key", theme.TEXT))
        typing.setToolTip(i18n.t("sim.typing_tip"))
        typing.pressed.connect(lambda: (setattr(controller, "sim_typing", True),
                                        setattr(controller, "sim_presses", controller.sim_presses + 1)))
        typing.released.connect(lambda: setattr(controller, "sim_typing", False))
        return typing

    def _build_record_row(self) -> QHBoxLayout:
        record_row = QHBoxLayout()
        self.record = QPushButton()
        self.record.setIcon(icons.icon("record", theme.DANGER))
        self.record.clicked.connect(self._toggle_record)
        record_row.addWidget(self.record)
        record_row.addStretch()
        return record_row

    def fill_add_menu(self, menu: QMenu) -> None:
        for kind in ("trigger", "bool", "number"):
            menus.item(menu, i18n.t(f"studio.type_{kind}"), lambda k=kind: ops.add_param(self.document, k))

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        self.fill_add_menu(menu.addMenu(icons.icon("plus", theme.TEXT), i18n.t("studio.add_param")))
        menus.popup(menu, event.globalPos())

    def rebuild(self) -> None:
        clear_layout(self.rows_layout)
        self.rows = {}
        for param in self.document.doc["params"]:
            row = _ParamRow(self, param)
            self.rows_layout.addWidget(row)
            self.rows[param["id"]] = row
        if not self.rows:
            self.rows_layout.insertWidget(0, muted(i18n.t("studio.no_params"), "faint", wrap=True))

    def show_simulation(self, visible: bool) -> None:
        """Only the Test page simulates a stream; Logic edits the inputs themselves."""
        self.sim.setVisible(visible)

    def _update_values(self) -> None:
        if not self.isVisible():
            return
        live = self.controller.mode == "logic"
        values = self.controller.runtime.params.snapshot() if live else {}
        defs = self.controller.runtime.params.defs
        for pid, row in self.rows.items():
            row.show_value(values.get(pid), live, (defs.get(pid) or row.param).get("source", "none"))
        if self.controller.live_mic and self.controller.recording is None and not self.volume.isSliderDown():
            level = int(round(am.get_current_volume()))
            self.volume.blockSignals(True)
            self.volume.setValue(level)
            self.volume.blockSignals(False)
            self.volume_value.setText(f"{level}%")

    def _toggle_record(self) -> None:
        if self.controller.recording is not None:
            self.controller.stop_recording()
        else:
            self.controller.start_recording()

    def _sync_profiles(self) -> None:
        self._syncing = True
        users = self.controller.profiles_using_scene()
        items = [(i18n.t("sim.scene_defaults"), None)] + [(i18n.t("sim.profile", name=p.get("name") or p["id"]), p["id"]) for p in users]
        self.profile_combo.set_items(items, self.controller.preview_profile_id)
        self.profile_hint.setText(i18n.t("sim.profile_hint") if self.controller.preview_profile_id
                                  else (i18n.t("sim.defaults_hint") if users else i18n.t("sim.unused_hint")))
        self._syncing = False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_profiles()

    def _sync_sim(self) -> None:
        self._sync_profiles()
        self.mic_switch.blockSignals(True)
        self.mic_switch.setChecked(self.controller.live_mic)
        self.mic_switch.blockSignals(False)
        manual = not self.controller.live_mic and not self.controller.recorded
        self.volume.setEnabled(manual)
        self.volume_label.setEnabled(manual)
        recording = self.controller.recording is not None
        self.record.setText(" " + i18n.t("studio.record_stop" if recording else "studio.record", seconds=RECORD_SECONDS))
        if recording:
            self.sim_hint.setText(i18n.t("studio.recording"))
        elif self.controller.recorded and not self.controller.live_mic:
            self.sim_hint.setText(i18n.t("studio.replaying"))
        else:
            self.sim_hint.setText(i18n.t("studio.sim_hint"))
