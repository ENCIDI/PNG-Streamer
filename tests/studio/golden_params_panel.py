from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QLayout, QSlider, QWidget

from app.ui.studio.params_panel import ParamsPanel
from golden_util import canon
from conftest import open_scene, pump


def widget_info(widget):
    info = [type(widget).__name__, widget.objectName(), widget.toolTip(), widget.statusTip(), widget.isEnabled(),
            widget.minimumWidth() if widget.minimumWidth() == widget.maximumWidth() else None,
            widget.property("class")]
    if isinstance(widget, (QLabel, QAbstractButton)):
        info.append(widget.text())
    if isinstance(widget, QAbstractButton):
        info.append([widget.isCheckable(), widget.isChecked(), widget.icon().isNull(), getattr(widget, "menu", lambda: None)() is not None])
    if isinstance(widget, QSlider):
        info.append([widget.minimum(), widget.maximum(), widget.value(), int(widget.orientation().value)])
    if isinstance(widget, QComboBox):
        info.append([widget.count(), widget.minimumContentsLength(), int(widget.sizeAdjustPolicy().value)])
    if isinstance(widget, QLabel):
        info.append(widget.wordWrap())
    layout = widget.layout()
    if layout is not None:
        info.append(layout_info(layout))
    else:
        info.append([widget_info(c) for c in widget.children() if isinstance(c, QWidget)])
    return info


def layout_info(layout):
    items = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            items.append(["w", widget_info(item.widget())])
        elif item.layout() is not None:
            items.append(["l", layout_info(item.layout())])
        else:
            items.append("spacer")
    margins = layout.contentsMargins()
    stretch = [layout.stretch(i) for i in range(layout.count())] if hasattr(layout, "stretch") else []
    return [type(layout).__name__, margins.left(), margins.top(), margins.right(), margins.bottom(), layout.spacing(),
            stretch, items]


def run(application, qt_app, monkeypatch):
    results = {}
    window = open_scene(application, qt_app)
    pump(qt_app)
    panel = window.findChildren(ParamsPanel)[0]
    controller = panel.controller
    log = []
    monkeypatch.setattr(panel, "_toggle_record", lambda: log.append("record"))
    results["tree"] = widget_info(panel)
    results["attrs"] = sorted(k for k in vars(panel) if not k.startswith("__"))
    panel.volume.setValue(37)
    results["volume"] = [controller.sim_volume, panel.volume_value.text()]
    for button in panel.sim.findChildren(QAbstractButton):
        results["button|" + button.text() + "|" + button.toolTip()] = widget_info(button)
    typing_button = next(b for b in panel.sim.findChildren(QAbstractButton) if b.text().strip() and b.toolTip())
    before = controller.sim_presses
    typing_button.pressed.emit()
    results["pressed"] = [controller.sim_typing, controller.sim_presses - before]
    typing_button.released.emit()
    results["released"] = [controller.sim_typing]
    panel.mic_switch.setChecked(not panel.mic_switch.isChecked())
    results["mic"] = [controller.live_mic, panel.mic_switch.isChecked()]
    panel.record.click()
    results["record"] = list(log)
    panel._syncing = True
    panel.profile_combo.setCurrentIndex(0)
    panel._syncing = False
    results["rows"] = sorted(panel.rows)
    results["timer"] = [panel._timer.interval(), panel._timer.isActive()]
    window.close()
    return canon(results)
