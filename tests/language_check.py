"""Find texts left in the previous language after switching languages at runtime."""
from typing import Dict, List, Set

from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QLabel, QLineEdit, QListWidget, QTabBar, QTabWidget, QTreeWidget, QWidget,
)

from app.ui import i18n


_SCREENS = {"LaunchScreen", "SoundScreen", "ImagesScreen", "ChatScreen", "PanelScreen", "SettingsScreen",
            "StudioWindow", "OnboardingDialog", "Dock"}


def _old_values(old: str, new: str) -> Dict[str, str]:
    """Texts that exist only in the old language: text -> key."""
    old_table, new_table = i18n._TRANSLATIONS[old], i18n._TRANSLATIONS[new]
    values = {}
    for key, text in old_table.items():
        text = text.strip()
        if len(text) < 4 or "{" in text or text == new_table.get(key, "").strip():
            continue
        values[text] = key
    return values


def _texts(widget: QWidget) -> List[str]:
    found: List[str] = []
    if isinstance(widget, QLabel):
        found.append(widget.text())
    if isinstance(widget, QAbstractButton):
        found.append(widget.text())
    if isinstance(widget, QLineEdit):
        found.append(widget.placeholderText())
    if isinstance(widget, QComboBox):
        found += [widget.itemText(i) for i in range(widget.count())]
    if isinstance(widget, QTabBar):
        found += [widget.tabText(i) for i in range(widget.count())]
    if isinstance(widget, QTabWidget):
        found += [widget.tabText(i) for i in range(widget.count())]
    if isinstance(widget, QListWidget):
        found += [widget.item(i).text() for i in range(widget.count())]
    if isinstance(widget, QTreeWidget):
        stack = [widget.topLevelItem(i) for i in range(widget.topLevelItemCount())]
        while stack:
            item = stack.pop()
            found += [item.text(c) for c in range(item.columnCount())]
            stack += [item.child(i) for i in range(item.childCount())]
    found.append(widget.toolTip())
    found.append(widget.statusTip())
    return found


def data_names(doc) -> Set[str]:
    """Names stored in a scene (layers, inputs, states…): user data, not interface text."""
    found: Set[str] = set()
    stack = [doc]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if isinstance(item.get("name"), str):
                found.add(item["name"].strip())
            stack += list(item.values())
        elif isinstance(item, list):
            stack += item
    return found


def stale_texts(roots, old: str, new: str, ignore: Set[str] = frozenset()) -> Set[str]:
    """Keys whose old-language text is still shown somewhere under `roots`
    (texts in `ignore` are data, e.g. names stored in a scene)."""
    values = {text: key for text, key in _old_values(old, new).items() if text not in ignore}
    stale = set()
    for root in roots:
        for widget in [root, *root.findChildren(QWidget)]:
            for text in _texts(widget):
                text = (text or "").strip()
                if not text:
                    continue
                for line in [text, *text.splitlines()]:
                    key = values.get(line.strip())
                    if key is not None:
                        owner = widget
                        while owner.parentWidget() is not None and type(owner).__name__ not in _SCREENS:
                            owner = owner.parentWidget()
                        stale.add(f"{key} ({type(widget).__name__} in {type(owner).__name__})")
    return stale
