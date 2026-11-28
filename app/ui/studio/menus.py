"""Showing the Studio's context menus goes through one place, so every menu
behaves the same and tests can look at a menu without it blocking.

Every right-click menu is built the same way: a greyed title naming what was
clicked, the things to do with it (with their icons and shortcuts, like the
menu bar shows them), then the usual Cut / Copy / Paste / Delete."""
from typing import Callable, Optional

from PySide6.QtCore import QPoint
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu


def popup(menu: QMenu, position: QPoint) -> None:
    menu.exec(position)
    menu.deleteLater()  # menus are built for each click; do not let them pile up


def title(menu: QMenu, text: str) -> QAction:
    action = menu.addAction(text)
    action.setEnabled(False)
    menu.addSeparator()
    return action


def item(menu: QMenu, text: str, slot: Callable[[], object], icon: Optional[str] = None, shortcut: str = "",
         enabled: bool = True, checked: Optional[bool] = None, danger: bool = False) -> QAction:
    """One entry. The shortcut is only shown (the menu bar or the panel owns it)."""
    from app.ui import icons, theme

    action = menu.addAction(text)
    if icon:
        action.setIcon(icons.icon(icon, theme.DANGER if danger else theme.TEXT))
    if shortcut:
        action.setShortcut(QKeySequence(shortcut))
    if checked is not None:
        action.setCheckable(True)
        action.setChecked(checked)
    action.setEnabled(enabled)
    action.triggered.connect(lambda _=False: slot())
    return action


def find(menu: QMenu, text: str) -> Optional[QAction]:
    """The entry with this text, also inside submenus (for tests)."""
    for action in menu.actions():
        if action.text() == text:
            return action
        if action.menu() is not None:
            found = find(action.menu(), text)
            if found is not None:
                return found
    return None
