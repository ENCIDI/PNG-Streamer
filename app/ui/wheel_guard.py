from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSlider, QApplication, QScrollBar, QWidget


def _scroll_target(widget: QWidget):
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QAbstractScrollArea):
            return parent.viewport()
        parent = parent.parentWidget()
    return None


class WheelGuard(QObject):
    """The mouse wheel never moves a slider. It scrolls the page under the slider instead."""

    def eventFilter(self, watched, event) -> bool:
        if event.type() != QEvent.Type.Wheel:
            return False
        if not isinstance(watched, QAbstractSlider) or isinstance(watched, QScrollBar):
            return False
        target = _scroll_target(watched)
        if target is None:
            event.ignore()
            return True
        QApplication.sendEvent(target, event)
        event.accept()
        return True


_GUARD = None


def install(app: QApplication) -> WheelGuard:
    global _GUARD
    if _GUARD is None:
        _GUARD = WheelGuard(app)
        app.installEventFilter(_GUARD)
    return _GUARD
