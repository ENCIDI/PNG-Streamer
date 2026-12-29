import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget

from app.ui import wheel_guard


def _wheel(target, delta=-120):
    event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, delta),
        Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False,
    )
    QApplication.sendEvent(target, event)
    return event


def _slider():
    slider = QSlider(Qt.Horizontal)
    slider.setRange(0, 100)
    slider.setValue(50)
    return slider


@pytest.fixture
def page(qt_app):
    wheel_guard.install(qt_app)
    slider = _slider()
    spin = QSpinBox()
    spin.setRange(0, 100)
    spin.setValue(50)
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.addWidget(slider)
    layout.addWidget(spin)
    filler = QWidget()
    filler.setMinimumHeight(2000)
    layout.addWidget(filler)
    area = QScrollArea()
    area.setWidget(body)
    area.setWidgetResizable(True)
    area.resize(300, 300)
    area.show()
    qt_app.processEvents()
    yield area, slider, spin
    area.close()


def test_wheel_does_not_move_a_slider(page):
    area, slider, spin = page
    _wheel(slider)
    _wheel(slider, 120)
    assert slider.value() == 50


def test_wheel_over_a_slider_scrolls_the_page(page):
    area, slider, spin = page
    bar = area.verticalScrollBar()
    assert bar.value() == 0
    _wheel(slider)
    assert bar.value() > 0


def test_a_slider_without_a_scroll_area_ignores_the_wheel(qt_app):
    wheel_guard.install(qt_app)
    slider = _slider()
    slider.show()
    event = _wheel(slider)
    assert slider.value() == 50
    assert not event.isAccepted()
    slider.close()


def test_number_fields_keep_their_own_wheel_behavior(page):
    area, slider, spin = page
    spin.setFocus()
    _wheel(spin, 120)
    assert spin.value() == 51


def test_the_scroll_bar_itself_still_takes_the_wheel(page):
    area, slider, spin = page
    bar = area.verticalScrollBar()
    _wheel(bar)
    assert bar.value() > 0


def test_install_is_done_once(qt_app):
    assert wheel_guard.install(qt_app) is wheel_guard.install(qt_app)
