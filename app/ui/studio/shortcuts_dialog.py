"""Help → Keyboard shortcuts: every shortcut of the Studio, grouped like the menus,
read straight from the window's actions (so the list can never go stale)."""
from typing import Dict, List, Tuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from app.ui import i18n, theme
from app.ui.widgets.common import eyebrow

# (section title, action names). Mouse gestures that are not actions come after.
SECTIONS: List[Tuple[str, List[str]]] = [
    ("menu.file", ["new_empty", "import_scene", "export_scene", "save", "canvas_size", "close"]),
    ("menu.edit", ["undo", "redo", "cut", "copy", "paste", "duplicate", "delete", "select_all", "deselect"]),
    ("menu.tools", ["tool_select", "tool_rotate", "tool_scale", "tool_pivot", "tool_mesh", "tool_hand", "tool_zoom"]),
    ("menu.layer", ["import_layers", "add_group", "layer_up", "layer_down", "layer_top", "layer_bottom", "layer_hide", "layer_lock"]),
    ("menu.animation", ["key", "auto_key", "play", "play_l", "stop_k", "back_j", "to_start", "to_end", "prev_key", "next_key",
                        "prev_frame", "next_frame", "work_start", "work_end", "onion"]),
    ("menu.view", ["zoom_in", "zoom_out", "zoom_fit", "zoom_100", "snap", "page_media", "page_rig", "page_animate",
                   "page_logic", "page_test"]),
    ("menu.help", ["tour", "shortcuts"]),
]
GESTURES = ["shortcut.pan", "shortcut.wheel", "shortcut.shift_drag", "shortcut.alt_drag", "shortcut.box", "shortcut.dblclick"]


class ShortcutsDialog(QDialog):
    def __init__(self, parent: QWidget, actions: Dict[str, QAction]):
        super().__init__(parent)
        self.setWindowTitle(i18n.t("menu.shortcuts"))
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        columns = QHBoxLayout(holder)
        columns.setSpacing(28)
        halves = (QVBoxLayout(), QVBoxLayout())
        for half in halves:
            half.setSpacing(4)
            columns.addLayout(half, 1)
        for index, (title, names) in enumerate(SECTIONS):
            target = halves[0] if index < 4 else halves[1]
            target.addWidget(eyebrow(i18n.t(title)))
            grid = QGridLayout()
            grid.setHorizontalSpacing(16)
            grid.setVerticalSpacing(3)
            row = 0
            for name in names:
                action = actions.get(name)
                if action is None or action.shortcut().isEmpty():
                    continue
                keys = ",  ".join(s.toString(QKeySequence.NativeText) for s in action.shortcuts())
                text = action.text().replace("&", "")
                grid.addWidget(QLabel(text.split(":")[0]), row, 0)
                key_label = QLabel(keys)
                key_label.setFont(theme.mono_font(9))
                key_label.setStyleSheet(f"color: {theme.ACCENT};")
                grid.addWidget(key_label, row, 1, Qt.AlignRight)
                row += 1
            target.addLayout(grid)
            target.addSpacing(10)
        halves[1].addWidget(eyebrow(i18n.t("shortcut.mouse")))
        for key in GESTURES:
            label = QLabel(i18n.t(key))
            label.setWordWrap(True)
            halves[1].addWidget(label)
        for half in halves:
            half.addStretch()
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        close = QPushButton(i18n.t("common.close"))
        close.setDefault(True)
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
