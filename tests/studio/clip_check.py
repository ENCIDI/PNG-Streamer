"""Finds controls cut off by the edge of their panel: buttons, fields and labels that
stick out of the visible part of a dock (or of the scroll area they live in)."""
from typing import List

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QAbstractSpinBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QSlider,
    QWidget,
)

_CONTROLS = (QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox, QSlider, QLabel)


def _visible_rect(widget: QWidget, top: QWidget) -> QRect:
    """The part of `top` (in its coordinates) through which `widget` can be seen: the
    dock, narrowed by every scroll area's viewport on the way."""
    area = top.rect()
    parent = widget.parentWidget()
    while parent is not None and parent is not top:
        if isinstance(parent, QAbstractScrollArea):
            viewport = parent.viewport()
            corner = viewport.mapTo(top, QPoint(0, 0))
            area = area.intersected(QRect(corner, viewport.size()))
        parent = parent.parentWidget()
    return area


def clipped(top: QWidget, tolerance: int = 1) -> List[str]:
    """Visible controls inside `top` whose width is cut by the panel's right or left edge.
    Only sideways cuts count: scrolling down to a control is fine, a half-shown one is not."""
    found = []
    for widget in top.findChildren(QWidget):
        if not isinstance(widget, _CONTROLS) or not widget.isVisibleTo(top) or widget.width() <= 0:
            continue
        if isinstance(widget, QLabel) and (widget.wordWrap() or not widget.text().strip()):
            continue
        if isinstance(widget.parentWidget(), (QComboBox, QAbstractSpinBox)):
            continue  # their inner editors
        if isinstance(widget, QLabel) and widget.parentWidget() is not None and widget.parentWidget().inherits("QAbstractButton"):
            continue
        corner = widget.mapTo(top, QPoint(0, 0))
        rect = QRect(corner, widget.size())
        area = _visible_rect(widget, top)
        if rect.bottom() < area.top() or rect.top() > area.bottom():
            continue  # scrolled out of view vertically: not cut, just further down
        name = widget.objectName() or type(widget).__name__
        text = (widget.text() if hasattr(widget, "text") else "") or ""
        if rect.right() > area.right() + tolerance or rect.left() < area.left() - tolerance:
            found.append(f"{name} '{text[:30]}' x={rect.left()}..{rect.right()} visible {area.left()}..{area.right()}")
        elif isinstance(widget, (QLabel, QAbstractButton)) and text and \
                widget.width() + tolerance < widget.minimumSizeHint().width():
            # squeezed narrower than its own text: the words are cut inside it
            found.append(f"{name} '{text[:30]}' squeezed to {widget.width()} of {widget.minimumSizeHint().width()}")
    return found
