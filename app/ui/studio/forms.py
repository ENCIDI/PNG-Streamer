"""Small form fields bound to document paths (used by the inspector and panels)."""
from typing import Any, Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui import theme
from app.ui.studio.document import StudioDocument
from app.ui.widgets.common import Combo, Switch

Path = Tuple[Any, ...]


def i18n_t(key: str) -> str:
    from app.ui import i18n

    return i18n.t(key)


class Field:
    """Binds one widget to a document path."""

    def __init__(self, document: StudioDocument, path: Path, widget: QWidget):
        self.document = document
        self.path = tuple(path)
        self.widget = widget

    def refresh(self) -> None:
        raise NotImplementedError

    def write(self, value: Any, merge: bool = False) -> None:
        if self.document.exists(self.path[:-1]):
            self.document.set(self.path, value, merge=repr(self.path) if merge else None)


class ValueBox(QDoubleSpinBox):
    """The Studio's number field:
    - one format everywhere: a dot, no thousands separator, no trailing zeros ("1", "0.5", "223");
    - drag on it sideways to change the value, like Blender or After Effects (Shift ×10,
      Ctrl ×0.1); a click without dragging edits the text as usual;
    - the wheel only acts on a focused field, so scrolling a panel never changes values."""

    def __init__(self):
        super().__init__()
        from PySide6.QtCore import QLocale

        locale = QLocale.c()
        locale.setNumberOptions(QLocale.OmitGroupSeparator)
        self.setLocale(locale)
        self.setButtonSymbols(QDoubleSpinBox.NoButtons)
        self.setKeyboardTracking(False)
        self.setCursor(Qt.SizeHorCursor)
        self._press: Optional[Tuple[float, float]] = None
        self._scrubbing = False
        self.lineEdit().installEventFilter(self)

    def textFromValue(self, value: float) -> str:  # noqa: N802 - Qt API
        text = f"{value:.{self.decimals()}f}"
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text in ("-0", "") else text

    def valueFromText(self, text: str) -> float:  # noqa: N802 - Qt API
        cleaned = text.replace(self.suffix(), "").replace(",", ".").strip()
        try:
            return float(cleaned)
        except ValueError:
            return self.value()

    def validate(self, text, position):  # noqa: D401 - Qt API
        from PySide6.QtGui import QValidator

        cleaned = text.replace(self.suffix(), "").replace(",", ".").strip()
        if cleaned in ("", "-", ".", "-."):
            return QValidator.Intermediate, text, position
        try:
            float(cleaned)
        except ValueError:
            return QValidator.Invalid, text, position
        return QValidator.Acceptable, text, position

    def scrub_by(self, pixels: float, modifiers) -> None:
        factor = 10.0 if modifiers & Qt.ShiftModifier else 0.1 if modifiers & Qt.ControlModifier else 1.0
        self.setValue(self.value() + pixels * self.singleStep() * factor)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt API
        kind = event.type()
        if kind == event.Type.MouseButtonPress and event.button() == Qt.LeftButton and not self.hasFocus():
            self._press = (event.globalPosition().x(), event.globalPosition().x())
            self._scrubbing = False
            return True
        if kind == event.Type.MouseMove and self._press is not None:
            x = event.globalPosition().x()
            if not self._scrubbing and abs(x - self._press[0]) > 3:
                self._scrubbing = True
            if self._scrubbing:
                self.scrub_by(x - self._press[1], event.modifiers())
                self._press = (self._press[0], x)
            return True
        if kind == event.Type.MouseButtonRelease and self._press is not None:
            scrubbed, self._press, self._scrubbing = self._scrubbing, None, False
            if not scrubbed:  # a plain click: type a value
                self.setFocus(Qt.MouseFocusReason)
                self.selectAll()
            return True
        return False

    def wheelEvent(self, event) -> None:
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def scrub_caption(caption: QLabel, box: QDoubleSpinBox) -> None:
    """Dragging a field's label left or right changes the field (Photoshop's scrubby labels)."""
    if not isinstance(box, ValueBox):
        return
    caption.setCursor(Qt.SizeHorCursor)
    state = {"x": None}

    def press(event, c=caption):
        if event.button() == Qt.LeftButton:
            state["x"] = event.globalPosition().x()

    def move(event):
        if state["x"] is not None:
            x = event.globalPosition().x()
            box.scrub_by(x - state["x"], event.modifiers())
            state["x"] = x

    def release(event):
        state["x"] = None

    caption.mousePressEvent = press
    caption.mouseMoveEvent = move
    caption.mouseReleaseEvent = release


class NumberField(Field):
    def __init__(self, document, path, minimum=-1e6, maximum=1e6, step=1.0, decimals=2, suffix="",
                 transform: Optional[Tuple[Callable[[float], float], Callable[[float], float]]] = None):
        spin = ValueBox()
        spin.setRange(minimum, maximum)
        spin.setSingleStep(step)
        spin.setDecimals(decimals)
        spin.setSuffix(suffix)
        spin.lineEdit().setTextMargins(6, 0, 6, 0)
        spin.setMinimumWidth(64)
        super().__init__(document, path, spin)
        self._to_view, self._from_view = transform or (lambda v: v, lambda v: v)
        spin.valueChanged.connect(lambda v: self.write(round(self._from_view(v), 6), merge=True))

    def refresh(self) -> None:
        value = self.document.get(self.path, 0.0)
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 0.0
        self.widget.blockSignals(True)
        self.widget.setValue(self._to_view(value))
        self.widget.blockSignals(False)


class TextField(Field):
    def __init__(self, document, path, placeholder: str = ""):
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        super().__init__(document, path, edit)
        edit.editingFinished.connect(lambda: self.write(edit.text().strip()))

    def refresh(self) -> None:
        self.widget.blockSignals(True)
        self.widget.setText(str(self.document.get(self.path, "") or ""))
        self.widget.blockSignals(False)


class ComboField(Field):
    def __init__(self, document, path, items: Callable[[], Sequence[Tuple[str, Any]]]):
        combo = Combo()
        combo.setMinimumContentsLength(6)
        super().__init__(document, path, combo)
        self._items = items
        combo.currentIndexChanged.connect(lambda _: self.write(combo.currentData()))

    def refresh(self) -> None:
        self.widget.set_items(list(self._items()), self.document.get(self.path))
        value = self.document.get(self.path)
        if value is None and self.widget.findData(None) < 0:
            self.widget.blockSignals(True)
            self.widget.setCurrentIndex(-1)
            self.widget.blockSignals(False)


class SwitchField(Field):
    def __init__(self, document, path):
        switch = Switch()
        super().__init__(document, path, switch)
        switch.toggled.connect(lambda checked: self.write(bool(checked)))

    def refresh(self) -> None:
        self.widget.blockSignals(True)
        self.widget.setChecked(bool(self.document.get(self.path, False)))
        self.widget.blockSignals(False)


class ColorField(Field):
    def __init__(self, document, path):
        button = QPushButton()
        button.setFixedHeight(32)
        button.setCursor(Qt.PointingHandCursor)
        super().__init__(document, path, button)
        button.clicked.connect(self._pick)

    def _pick(self) -> None:
        current = QColor(str(self.document.get(self.path, "#ffffff")))
        color = QColorDialog.getColor(current, self.widget.window())
        if color.isValid():
            self.write(color.name())

    def refresh(self) -> None:
        value = str(self.document.get(self.path, "#ffffff") or "#ffffff")
        self.widget.setText(value)
        self.widget.setStyleSheet(
            f"QPushButton {{ background: {value}; color: {'#000' if QColor(value).lightness() > 140 else '#fff'};"
            f" border: 1px solid {theme.BORDER_STRONG}; border-radius: 8px; }}"
        )


class Form(QWidget):
    """Labelled rows of fields in sections that fold (the folded ones are
    remembered for the session, so long inspectors stay short)."""

    collapsed: set = set()

    def __init__(self):
        super().__init__()
        self.fields: List[Field] = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)
        self._form: Optional[QFormLayout] = None
        self._body: QVBoxLayout = self._layout

    def section(self, title: str) -> None:
        header = QPushButton()
        header.setObjectName("formSection")
        header.setCursor(Qt.PointingHandCursor)
        header.setCheckable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(8)
        open_ = title not in Form.collapsed
        header.setChecked(open_)
        body.setVisible(open_)

        def show(on: bool, h=header, b=body, t=title) -> None:
            h.setText(("▾  " if on else "▸  ") + t.upper())
            b.setVisible(on)
            (Form.collapsed.discard if on else Form.collapsed.add)(t)

        header.toggled.connect(show)
        show(open_)
        self._layout.addWidget(header)
        self._layout.addWidget(body)
        self._body = layout
        self._form = None

    # A narrow panel must never cut a control off: captions wrap onto a second line
    # rather than push the fields out, and the fields themselves may get narrow.
    CAPTION_MAX = 140

    @staticmethod
    def caption(text: str) -> QLabel:
        from app.ui.widgets.common import Caption

        return Caption(text, Form.CAPTION_MAX)

    @staticmethod
    def shrinkable(widget: QWidget) -> QWidget:
        from PySide6.QtWidgets import QComboBox

        for combo in [widget, *widget.findChildren(QComboBox)]:
            if isinstance(combo, QComboBox):
                combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(min(combo.minimumContentsLength() or 3, 3))
        return widget

    def _add_row(self, caption: QLabel, widget: QWidget) -> None:
        self._rows().addRow(caption, self.shrinkable(widget))

    def _rows(self) -> QFormLayout:
        if self._form is None:
            self._form = QFormLayout()
            self._form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            self._form.setHorizontalSpacing(12)
            self._form.setVerticalSpacing(6)
            self._body.addLayout(self._form)
        return self._form

    def add(self, label: str, field: Field) -> Field:
        self.fields.append(field)
        caption = self.caption(label)
        self._resettable(caption, [field])
        box = field.widget if isinstance(field.widget, QDoubleSpinBox) else field.widget.findChild(QDoubleSpinBox)
        if box is not None:
            scrub_caption(caption, box)
        self._add_row(caption, field.widget)
        return field

    @staticmethod
    def _resettable(caption: QLabel, fields: List["Field"]) -> None:
        """Right click on a label: back to the default (double click does it too) and,
        on Animation, a key for the property at the playhead."""
        resets = [f for f in fields if callable(getattr(f, "reset", None))]
        if not resets:
            return
        caption.setToolTip(i18n_t("forms.reset_tip"))
        caption.setContextMenuPolicy(Qt.CustomContextMenu)

        def menu(point, c=caption):
            from PySide6.QtWidgets import QMenu

            from app.ui.studio import menus

            m = QMenu(c)
            menus.title(m, c.text())
            animated = [f for f in fields if getattr(f, "prop", None) and getattr(f, "controller", None) is not None]
            controller = animated[0].controller if animated else None
            if controller is not None and controller.mode == "animate" and controller.clip() is not None:
                keyed = all(controller.key_state(f.node_id, f.prop) == "key" for f in animated)
                menus.item(m, i18n_t("timeline.unkey_here" if keyed else "timeline.key_here"),
                           lambda: [controller.toggle_key(f.node_id, f.prop) for f in animated], "key")
                m.addSeparator()
            menus.item(m, i18n_t("forms.reset"), lambda: [f.reset() for f in resets], "undo")
            menus.popup(m, c.mapToGlobal(point))

        caption.customContextMenuRequested.connect(menu)
        caption.mouseDoubleClickEvent = lambda event: [f.reset() for f in resets]

    def add_pair(self, label: str, first: Field, second: Field) -> None:
        self.fields.extend([first, second])
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(first.widget)
        row.addWidget(second.widget)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        caption = self.caption(label)
        self._resettable(caption, [first, second])
        self._add_row(caption, holder)

    def add_widget(self, widget: QWidget) -> None:
        self._body.addWidget(widget)
        self._form = None

    def stretch(self) -> None:
        self._layout.addStretch()

    def refresh(self) -> None:
        for field in self.fields:
            try:
                field.refresh()
            except Exception:  # a stale path while the selection changes
                pass
