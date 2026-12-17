from typing import List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from app.modules.events import keys
from app.ui import i18n, icons, theme


def key_of(event: QKeyEvent) -> str:
    """The key of a key press, spelled the way the keyboard hook of the event canvas spells it."""
    vk = event.nativeVirtualKey()
    if keys.SUPPORTED and vk:
        return keys.key_name(vk)
    return keys.canonical(QKeySequence(event.key()).toString())


HELD = {Qt.Key_Control: "Ctrl", Qt.Key_Alt: "Alt"}


class KeyCapture(QPushButton):
    """A button that waits for one key press instead of asking for the key's name.

    Ctrl or Alt held with the key make a combination; Ctrl or Alt alone count when released without another key.
    Esc stops waiting without choosing anything."""

    captured = Signal(str)

    def __init__(self, idle_text: str = "") -> None:
        super().__init__()
        self._key = ""
        self._idle = idle_text
        self._waiting = False
        self._held = ""
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.clicked.connect(self._listen)
        self._show()

    def key(self) -> str:
        return self._key

    def set_key(self, name: str) -> None:
        self._key = keys.canonical_combo(name) if name else ""
        self._show()

    def set_idle_text(self, text: str) -> None:
        self._idle = text
        self._show()

    def _show(self) -> None:
        if self._waiting:
            self.setText(f"{self._held} + …" if self._held else i18n.t("keycap.press"))
        else:
            self.setText(self._idle or self._key or i18n.t("keycap.none"))
        self.setObjectName("primary" if self._waiting else "")
        self.style().polish(self)

    def _listen(self) -> None:
        if self._waiting:
            self._stop()
            return
        self._waiting = True
        self._held = ""
        self.grabKeyboard()
        self._show()

    def _stop(self) -> None:
        if self._waiting:
            self._waiting = False
            self._held = ""
            self.releaseKeyboard()
        self._show()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._waiting:
            super().keyPressEvent(event)
            return
        event.accept()
        if event.isAutoRepeat():
            return
        if event.key() == Qt.Key_Escape:
            self._stop()
            return
        if event.key() in HELD:
            self._held = HELD[event.key()]
            self._show()
            return
        modifiers = event.modifiers()
        held = "Ctrl" if modifiers & Qt.ControlModifier else "Alt" if modifiers & Qt.AltModifier else ""
        self._finish(keys.combine(held, key_of(event)))

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self._waiting and self._held and not event.isAutoRepeat() and HELD.get(event.key()) == self._held:
            self._finish(self._held)
            return
        super().keyReleaseEvent(event)

    def _finish(self, name: str) -> None:
        self._stop()
        if not self._idle:
            self._key = name
            self._show()
        self.captured.emit(name)

    def focusOutEvent(self, event) -> None:
        self._stop()
        super().focusOutEvent(event)

    def hideEvent(self, event) -> None:
        self._stop()
        super().hideEvent(event)


class KeyList(QWidget):
    """Several keys, added by pressing them."""

    changed = Signal(str)

    def __init__(self, names: List[str]) -> None:
        super().__init__()
        self._keys = list(names)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.label = QLabel()
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.add = KeyCapture(i18n.t("keycap.add"))
        self.add.captured.connect(self._add)
        row.addWidget(self.add)
        self.clear = QPushButton()
        self.clear.setObjectName("icon")
        self.clear.setIcon(icons.icon("trash", theme.MUTED, theme.TEXT))
        self.clear.setToolTip(i18n.t("keycap.clear"))
        self.clear.clicked.connect(self._clear)
        row.addWidget(self.clear)
        self._show()

    def keys(self) -> List[str]:
        return list(self._keys)

    def _show(self) -> None:
        self.label.setText("  ".join(self._keys) if self._keys else i18n.t("keycap.empty"))
        self.label.setObjectName("" if self._keys else "muted")
        self.label.style().polish(self.label)
        self.clear.setEnabled(bool(self._keys))

    def _add(self, name: str) -> None:
        if name not in self._keys:
            self._keys.append(name)
            self._show()
            self.changed.emit(" ".join(self._keys))

    def _clear(self) -> None:
        self._keys = []
        self._show()
        self.changed.emit("")
