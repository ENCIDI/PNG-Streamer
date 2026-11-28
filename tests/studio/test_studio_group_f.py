"""Group F of the Studio rework: the inspector's fields."""
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from app.ui import i18n
from conftest import open_scene, pump


def _rig(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    window.document.select("node", "avatar")
    pump(qt_app)
    return window


def _field(window, suffix):
    from app.ui.studio.forms import ValueBox

    return [b for b in window.inspector.widget().findChildren(ValueBox) if b.suffix() == suffix]


def test_one_number_format_and_units(application, qt_app):
    from app.ui.studio.forms import ValueBox

    box = ValueBox()
    box.setDecimals(3)
    box.setRange(-1e6, 1e6)
    for value, text in ((1.0, "1"), (0.5, "0.5"), (223.0, "223"), (1234.567, "1234.567"), (-0.0, "0")):
        assert box.textFromValue(value) == text
    assert box.valueFromText("12,5") == 12.5, "a comma is read as the decimal point too"

    window = _rig(application, qt_app)
    assert len(_field(window, " px")) >= 2 and _field(window, "°")
    scale = _field(window, " %")
    assert scale and scale[0].value() == 100, "scale is shown in percent"
    scale[0].setValue(150)
    assert window.document.get(("nodes", "avatar", "scale", 0)) == 1.5 or \
        window.controller.current_value("avatar", "scale_x") == 1.5


def test_pivot_is_a_share_of_the_image(application, qt_app):
    from PySide6.QtWidgets import QLabel

    window = _rig(application, qt_app)
    texts = {label.text() for label in window.inspector.widget().findChildren(QLabel)}
    assert i18n.t("studio.pivot_share") in texts
    node = window.document.get(("nodes", "avatar"))
    asset = next(a for a in window.document.doc["assets"] if a["id"] == node["sprite"])
    shares = _field(window, " %")[2:4]  # after the two scale fields
    assert abs(shares[0].value() - node["pivot"][0] / asset["w"] * 100) < 0.1
    shares[0].setValue(25)
    assert abs(window.document.get(("nodes", "avatar", "pivot"))[0] - asset["w"] * 0.25) < 0.01


def test_drag_on_a_field_or_its_label_changes_the_value(application, qt_app):
    window = _rig(application, qt_app)
    rotation = _field(window, "°")[0]
    start = rotation.value()
    edit = rotation.lineEdit()

    def send(kind, x, buttons):
        point = QPointF(x, 5)
        qt_app.sendEvent(edit, QMouseEvent(kind, point, edit.mapToGlobal(point), Qt.LeftButton, buttons, Qt.NoModifier))

    send(QEvent.MouseButtonPress, 10, Qt.LeftButton)
    send(QEvent.MouseMove, 25, Qt.LeftButton)
    send(QEvent.MouseMove, 40, Qt.LeftButton)
    send(QEvent.MouseButtonRelease, 40, Qt.NoButton)
    assert rotation.value() > start, "dragging a field scrubs it"
    assert window.controller.current_value("avatar", "rotation") == rotation.value()
    # a plain click enters the text instead
    before = rotation.value()
    QTest.mouseClick(edit, Qt.LeftButton, Qt.NoModifier, QPoint(10, 5))
    assert rotation.value() == before
