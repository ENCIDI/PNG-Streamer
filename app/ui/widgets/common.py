from typing import Callable, Optional, Tuple

from PySide6.QtCore import Property, QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QColorDialog,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.ui import icons, theme


def eyebrow(text: str = "") -> QLabel:
    label = QLabel(text)
    f = theme.font(8, QFont.DemiBold)
    f.setCapitalization(QFont.AllUppercase)
    f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
    label.setFont(f)
    label.setObjectName("muted")
    return label


def chip(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("chip")
    label.setFont(theme.font(8.5))
    label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    return label


def muted(text: str = "", object_name: str = "muted", wrap: bool = False) -> QLabel:
    label = QLabel(text)
    label.setObjectName(object_name)
    label.setWordWrap(wrap)
    return label


def number_field(minimum: int, maximum: int, step: int = 1) -> QSpinBox:
    field = QSpinBox()
    field.setRange(minimum, maximum)
    field.setSingleStep(step)
    field.setButtonSymbols(QSpinBox.NoButtons)
    field.lineEdit().setTextMargins(10, 0, 10, 0)
    return field


def action_button(text: str, icon: str, slot) -> QPushButton:
    button = QPushButton(" " + text)
    button.setIcon(icons.icon(icon, theme.TEXT))
    button.setProperty("text_button", True)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(slot)
    return button


def url_row(copy_slot: Optional[Callable[[], None]] = None) -> Tuple[QHBoxLayout, QLineEdit, QPushButton]:
    row = QHBoxLayout()
    url = QLineEdit()
    url.setObjectName("url")
    url.setReadOnly(True)
    url.setFont(theme.mono_font())
    button = QPushButton()
    button.setObjectName("primary")
    button.setIcon(icons.icon("copy", theme.ACCENT_INK))
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(copy_slot or (lambda: QGuiApplication.clipboard().setText(url.text())))
    row.addWidget(url, 1)
    row.addWidget(button)
    return row, url, button


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class Card(QFrame):
    def __init__(self, title: str = "", aside: str = "", object_name: str = "card", margins: int = 20):
        super().__init__()
        self.setObjectName(object_name)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(margins, margins - 2, margins, margins)
        self.body.setSpacing(14)
        self.title_label = eyebrow(title)
        self.aside_label = muted(aside, "faint")
        self.head_widget = QWidget()
        self.head = QHBoxLayout(self.head_widget)
        self.head.setContentsMargins(0, 0, 0, 0)
        self.head.setSpacing(8)
        self.head.addWidget(self.title_label)
        self.head.addStretch()
        self.head.addWidget(self.aside_label)
        self.body.addWidget(self.head_widget)
        self._sync_head()

    def _sync_head(self) -> None:
        has_actions = self.head.count() > 3
        self.head_widget.setVisible(bool(self.title_label.text() or self.aside_label.text()) or has_actions)

    def set_title(self, title: str, aside: Optional[str] = None) -> None:
        self.title_label.setText(title)
        if aside is not None:
            self.aside_label.setText(aside)
        self._sync_head()


class PageHeader(QWidget):
    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = QLabel()
        self.title.setFont(theme.font(19, QFont.DemiBold))
        self.subtitle = muted()
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        layout.addLayout(titles)
        layout.addStretch()
        self.actions = QHBoxLayout()
        self.actions.setSpacing(10)
        layout.addLayout(self.actions)

    def set_text(self, title: str, subtitle: str) -> None:
        self.title.setText(title)
        self.subtitle.setText(subtitle)


class Combo(QComboBox):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)

    def wheelEvent(self, event) -> None:
        event.ignore()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        color = theme.MUTED if self.isEnabled() else theme.FAINT
        icons.paint(p, "chevron_down", QRectF(self.width() - 26, self.height() / 2 - 8, 16, 16), color)

    def set_items(self, items, current_data=None) -> None:
        """items: iterable of (text, data). Keeps signals quiet while repopulating."""
        self.blockSignals(True)
        self.clear()
        for text, data in items:
            self.addItem(text, data)
        index = self.findData(current_data) if current_data is not None else -1
        self.setCurrentIndex(index if index >= 0 else (0 if self.count() else -1))
        self.blockSignals(False)


class Switch(QAbstractButton):
    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(38, 22)
        self._offset = 0.0
        self._animation = QPropertyAnimation(self, b"offset", self)
        self._animation.setDuration(140)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = value
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - Qt API
        super().setChecked(checked)
        self._animation.stop()
        self._offset = 1.0 if checked else 0.0
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(38, 22)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        enabled = self.isEnabled()
        track_off = theme.color(theme.SURFACE_3)
        track_on = theme.color(theme.ACCENT if enabled else theme.FAINT)
        t = self._offset
        track = track_off if t < 0.5 else track_on
        p.setPen(QPen(theme.color(theme.BORDER_HOVER), 1) if t < 0.5 else Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 11, 11)
        knob_x = 11 + t * (self.width() - 22)
        p.setPen(Qt.NoPen)
        knob = theme.ACCENT_INK if t >= 0.5 else (theme.TEXT if enabled else theme.FAINT)
        p.setBrush(theme.color(knob))
        p.drawEllipse(QPointF(knob_x, self.height() / 2), 7.5, 7.5)


class SwitchRow(QWidget):
    """A label (with optional hint) and a switch on the right."""

    toggled = Signal(bool)

    def __init__(self, text: str = "", hint: str = ""):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.hint = muted(hint, "faint", wrap=True)
        self.hint.setVisible(bool(hint))
        texts.addWidget(self.label)
        texts.addWidget(self.hint)
        layout.addLayout(texts, 1)
        self.switch = Switch()
        self.switch.toggled.connect(self.toggled)
        layout.addWidget(self.switch, 0, Qt.AlignTop)

    def set_text(self, text: str, hint: Optional[str] = None) -> None:
        self.label.setText(text)
        if hint is not None:
            self.hint.setText(hint)
            self.hint.setVisible(bool(hint))

    def isChecked(self) -> bool:  # noqa: N802 - mirrors Qt API
        return self.switch.isChecked()

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - mirrors Qt API
        self.switch.blockSignals(True)
        self.switch.setChecked(checked)
        self.switch.blockSignals(False)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 - mirrors Qt API
        super().setEnabled(enabled)
        self.label.setObjectName("" if enabled else "faint")
        self.label.style().polish(self.label)


class LabeledSlider(QWidget):
    valueChanged = Signal(int)

    def __init__(
        self,
        minimum: int,
        maximum: int,
        formatter: Callable[[int], str] = str,
        label: str = "",
    ):
        super().__init__()
        self._formatter = formatter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        top = QHBoxLayout()
        self.label = muted(label)
        self.value_label = QLabel()
        self.value_label.setFont(theme.font(theme.BASE_POINT_SIZE, QFont.DemiBold))
        top.addWidget(self.label)
        top.addStretch()
        top.addWidget(self.value_label)
        layout.addLayout(top)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.slider.valueChanged.connect(self._on_change)
        layout.addWidget(self.slider)
        self._on_change(self.slider.value())

    def _on_change(self, value: int) -> None:
        self.value_label.setText(self._formatter(value))
        self.valueChanged.emit(value)

    def set_label(self, text: str) -> None:
        self.label.setText(text)

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, value: float) -> None:  # noqa: N802 - mirrors Qt API
        self.slider.blockSignals(True)
        self.slider.setValue(int(round(value)))
        self.slider.blockSignals(False)
        self.value_label.setText(self._formatter(self.slider.value()))

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802 - mirrors Qt API
        super().setEnabled(enabled)
        self.value_label.setObjectName("" if enabled else "faint")
        self.value_label.style().polish(self.value_label)


class StatusPill(QWidget):
    def __init__(self):
        super().__init__()
        self._text = ""
        self._live = False
        self._phase = 0.0
        self.setFont(theme.font(theme.BASE_POINT_SIZE, QFont.DemiBold))
        self.setFixedHeight(32)

    def set_state(self, live: bool, text: str) -> None:
        self._live = live
        self._text = text
        self.setFixedWidth(self.fontMetrics().horizontalAdvance(text) + 46)
        self.update()

    def tick(self, dt: float) -> None:
        if self._live and self.isVisible():
            self._phase = (self._phase + dt / 1.6) % 1.0
            self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        base = theme.ACCENT if self._live else theme.MUTED
        p.setPen(QPen(theme.color(base, 0.28 if self._live else 0.3), 1))
        p.setBrush(theme.color(base, 0.08 if self._live else 0.06))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 16, 16)
        center = QPointF(17, self.height() / 2)
        p.setPen(Qt.NoPen)
        if self._live:
            radius = 3.5 + 6 * self._phase
            p.setBrush(theme.color(base, 0.45 * (1 - self._phase)))
            p.drawEllipse(center, radius, radius)
        p.setBrush(theme.color(base))
        p.drawEllipse(center, 3.5, 3.5)
        p.setPen(theme.color(base))
        p.drawText(QRectF(30, 0, self.width() - 30, self.height()), Qt.AlignVCenter, self._text)


class ColorButton(QPushButton):
    """A color swatch with its hex code; a click opens the color picker."""

    colorChanged = Signal(str)

    def __init__(self, color: str = "#FFFFFF"):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(36)
        self._color = color
        self._title = ""
        self.clicked.connect(self._pick)

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        self._color = QColor(color).name().upper() if QColor(color).isValid() else self._color
        self.update()

    def set_title(self, title: str) -> None:
        self._title = title

    def _pick(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self.window(), self._title)
        if chosen.isValid() and chosen.name().upper() != self._color:
            self.set_color(chosen.name())
            self.colorChanged.emit(self._color)

    def sizeHint(self) -> QSize:
        return QSize(120, 36)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hover = self.underMouse() and self.isEnabled()
        p.setPen(QPen(theme.color(theme.BORDER_HOVER if hover else theme.BORDER_STRONG), 1))
        p.setBrush(theme.color(theme.SURFACE_2))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 10, 10)
        swatch = QRectF(8, (self.height() - 20) / 2, 20, 20)
        p.setPen(QPen(theme.color(theme.BORDER_HOVER), 1))
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(swatch, 5, 5)
        p.setPen(theme.color(theme.TEXT if self.isEnabled() else theme.FAINT))
        p.setFont(theme.mono_font(9))
        p.drawText(QRectF(swatch.right() + 8, 0, self.width() - swatch.right() - 12, self.height()),
                   Qt.AlignVCenter | Qt.AlignLeft, self._color)


class Segmented(QFrame):
    """A few mutually exclusive choices side by side (the app's segmented control)."""

    changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("segmented")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._buttons: list = []

    def set_options(self, options, current=None) -> None:
        """options: (text, data) pairs."""
        clear_layout(self._layout)
        self._buttons = []
        for text, data in options:
            button = QPushButton(text)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setProperty("data", data)
            button.clicked.connect(lambda _=False, d=data: self._choose(d))
            self._layout.addWidget(button, 1)
            self._buttons.append(button)
        self.set_value(current)

    def value(self):
        return next((b.property("data") for b in self._buttons if b.isChecked()), None)

    def set_value(self, data) -> None:
        for button in self._buttons:
            button.setChecked(button.property("data") == data)

    def _choose(self, data) -> None:
        self.set_value(data)
        self.changed.emit(data)


class ElidedLabel(QLabel):
    """One line of secondary text that gives way when room is short: cut with "…",
    the whole text in the tooltip. Takes no minimum width, so it never pushes the
    controls beside it out of view."""

    def __init__(self, text: str = "", object_name: str = "faint"):
        super().__init__()
        self.setObjectName(object_name)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._full = ""
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = text
        self._elide()

    def full_text(self) -> str:
        return self._full

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(0, super().minimumSizeHint().height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.fontMetrics().horizontalAdvance(self._full) + 4, super().sizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(0, self.width()))
        if shown != self.text():
            self.setText(shown)
        self.setToolTip(self._full if shown != self._full else "")


class ElidedButton(QPushButton):
    """A button with an icon and a label that gives way in a narrow panel: the label
    is cut with "…", and with no room left only the icon stays (the label moves to
    the tooltip). Never narrower than its icon, so it is never cut off itself."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._full = ""
        self._tip = ""
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full = text.strip()
        self._fit()

    def full_text(self) -> str:
        return self._full

    def setToolTip(self, tip: str) -> None:  # noqa: N802 - Qt API
        self._tip = tip
        self._fit()

    def _chrome(self) -> int:
        """Room the button needs besides its text: padding, borders and the icon."""
        icon = self.iconSize().width() + 6 if not self.icon().isNull() else 0
        return 32 + icon

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        hint = super().minimumSizeHint()
        return QSize(self._chrome() if not self.icon().isNull() else min(hint.width(), 60), hint.height())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        width = self._chrome() + self.fontMetrics().horizontalAdvance(self._full) + 4
        return QSize(width, super().sizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        room = self.width() - self._chrome()
        shown = self.fontMetrics().elidedText(self._full, Qt.ElideRight, max(0, room))
        if not self.icon().isNull() and shown != self._full and room < 110:
            shown = ""
        text = (" " + shown) if shown and not self.icon().isNull() else shown
        if text != self.text():
            super().setText(text)
        cut = shown != self._full
        tip = self._tip
        if cut and self._full not in tip:
            tip = f"{self._full} — {tip}" if tip else self._full
        super().setToolTip(tip)


class Caption(QLabel):
    """A field's caption: on one line while there is room, wrapped at the spaces when the
    panel gets narrow (never narrower than its longest word, never wider than `widest`)."""

    def __init__(self, text: str = "", widest: int = 140, object_name: str = "muted"):
        super().__init__(text)
        self.setObjectName(object_name)
        self.setWordWrap(True)
        self._widest = widest

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        width = min(self.fontMetrics().horizontalAdvance(self.text()) + 2, self._widest)
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        words = self.text().split() or [""]
        width = min(max(self.fontMetrics().horizontalAdvance(w) for w in words) + 2, self._widest)
        return QSize(width, self.heightForWidth(width))


def paint_badge(p: QPainter, right: float, center_y: float, text: str, ink: str, fill: str) -> float:
    """A small rounded tag ("BETA") ending at x = `right`; returns its width."""
    font = theme.font(7, QFont.Bold)
    font.setLetterSpacing(QFont.AbsoluteSpacing, 0.8)
    p.save()
    p.setFont(font)
    metrics = p.fontMetrics()
    width = metrics.horizontalAdvance(text) + 12
    height = metrics.height() + 2
    rect = QRectF(right - width, center_y - height / 2, width, height)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(theme.color(fill))
    p.drawRoundedRect(rect, height / 2, height / 2)
    p.setPen(theme.color(ink))
    p.drawText(rect, Qt.AlignCenter, text)
    p.restore()
    return width


def badge_width(text: str) -> int:
    from PySide6.QtGui import QFontMetrics

    font = theme.font(7, QFont.Bold)
    font.setLetterSpacing(QFont.AbsoluteSpacing, 0.8)
    return QFontMetrics(font).horizontalAdvance(text) + 12


class BadgeButton(QPushButton):
    """A button with a small tag at its right edge ("BETA"). The room for the tag is
    kept free (padding), so the label and the tag never overlap."""

    def __init__(self, padding: int = 12, fill: str = "", ink: str = ""):
        super().__init__()
        self._badge = ""
        self._padding = padding
        self._fill = fill or theme.WARNING
        self._ink = ink or theme.ACCENT_INK

    def set_badge(self, text: str, tip: str = "") -> None:
        self._badge = text.upper()
        if tip:
            self.setToolTip(tip)
        room = badge_width(self._badge) + self._padding + 8 if self._badge else self._padding
        name = self.objectName()
        selector = f"QPushButton#{name}" if name else "QPushButton"
        self.setStyleSheet(f"{selector} {{ padding-right: {room}px; }}")
        self.updateGeometry()
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._badge:
            p = QPainter(self)
            paint_badge(p, self.width() - self._padding, self.height() / 2, self._badge, self._ink, self._fill)
