"""Constants and small widgets shared by the Studio window."""
from typing import TYPE_CHECKING, Dict, List, Optional
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from app.ui import i18n, icons, theme
from app.ui.studio import menus
from app.ui.studio import cliptime
from app.ui.studio.controller import StudioController
from app.ui.widgets.common import BadgeButton, muted

if TYPE_CHECKING:
    from app.ui.studio.window import StudioWindow


PAGES = ("media", "rig", "animate", "logic", "test")
MODES = ("events", "widgets")
ALL_MODES = ("avatar",) + MODES
MODE_ICONS = {"avatar": "image", "events": "points", "widgets": "grid"}
AVATAR_MENUS = ("file_menu", "edit_menu", "layer_menu", "animation_menu", "view_menu")


def _events_editor() -> QWidget:
    from app.ui.studio.events_editor import EventsEditor

    return EventsEditor()


def _widgets_editor() -> QWidget:
    from app.ui.studio.widgets_editor import WidgetsEditor

    return WidgetsEditor()


MODE_EDITORS = {"events": _events_editor, "widgets": _widgets_editor}
PAGE_ICONS = {"media": "image", "rig": "move", "animate": "play", "logic": "grid", "test": "launch"}
PAGE_MODES = {"media": "rig", "rig": "rig", "animate": "animate", "logic": "logic", "test": "logic"}
EDIT_PAGES = ("rig", "animate")
OPTIONS_BAR_H = 34
OPTION_SIZE = 26

DOCKS: Dict[str, str] = {
    "library": "studio.panel_library",
    "scene_info": "studio.panel_scene",
    "images": "studio.images",
    "layers": "studio.layers",
    "inspector": "studio.inspector",
    "history": "studio.panel_history",
    "clips": "studio.clips",
    "timeline": "studio.timeline",
    "curves": "studio.curves",
    "sequences": "studio.sequences",
    "inputs": "studio.parameters",
    "graph": "studio.graph",
    "transition": "studio.panel_transition",
    "live": "studio.panel_live",
}
WORKSPACES: Dict[str, Dict[str, List[List[str]]]] = {
    "media": {"left": [["library"]], "right": [["scene_info"]], "bottom": [["images"]]},
    "rig": {"left": [["layers"], ["images"]], "right": [["inspector", "history"]]},
    "animate": {"left": [["clips"], ["layers"]], "right": [["inspector", "history"]], "bottom": [["timeline", "curves"]]},
    "logic": {"left": [["inputs"], ["sequences"]], "right": [["inspector"]], "bottom": [["graph"]]},
    "test": {"right": [["inputs"], ["live"]]},
}
_AREAS = {"left": Qt.LeftDockWidgetArea, "right": Qt.RightDockWidgetArea, "bottom": Qt.BottomDockWidgetArea}
_AREA_SIZE = {"left": 290, "right": 360, "bottom": 330}
_DOCK_MIN_WIDTH = {"inspector": 320, "inputs": 270, "layers": 230, "clips": 220, "library": 260, "history": 240}
LAYOUT_VERSION = 2

TOOL_KEYS = {"select": "V", "rotate": "R", "scale": "S", "pivot": "P", "mesh": "M", "hand": "H", "zoom": "Z"}
RIG_TOOLS = ("pivot", "mesh")
ZOOM_PRESETS = (0.25, 0.5, 1.0, 2.0, 4.0, 8.0)


class _NavButton(BadgeButton):
    """The Studio button in the main window's sidebar, tagged "beta"."""

    def __init__(self, signal):
        super().__init__(padding=10, fill=theme.ACCENT_INK, ink=theme.ACCENT)
        self.setObjectName("studioNav")
        self.setIcon(icons.icon("edit", theme.ACCENT_INK))
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(signal)

    def retranslate(self) -> None:
        self.setText("  " + i18n.t("nav.studio"))
        self.set_badge(i18n.t("beta.badge"), i18n.t("nav.studio_hint") + chr(10) + i18n.t("beta.tip"))


def nav_button(signal) -> QPushButton:
    return _NavButton(signal)


def _tool_tip(text: str, keys: str = "") -> str:
    return f"{text}  ({keys})" if keys else text


class _DockTitle(QFrame):
    """A thin header: the panel's name and a close button. Dragging it moves the
    dock, a double click floats it — as in other editors."""

    def __init__(self, dock: "Dock"):
        super().__init__()
        self.setObjectName("dockTitle")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 4, 0)
        layout.setSpacing(2)
        self.label = QLabel(dock.windowTitle().upper())
        self.label.setObjectName("dockTitleText")
        layout.addWidget(self.label, 1)
        close = QToolButton()
        close.setObjectName("dockButton")
        close.setIcon(icons.icon("close", theme.FAINT, size=14))
        close.setIconSize(QSize(14, 14))
        close.setToolTip(i18n.t("dock.close"))
        close.clicked.connect(dock.close)
        layout.addWidget(close)
        self.dock = dock

    def contextMenuEvent(self, event) -> None:
        dock, window = self.dock, self.window()
        menu = QMenu(self)
        menus.title(menu, dock.windowTitle())
        menus.item(menu, i18n.t("dock.dock_back" if dock.isFloating() else "dock.float"),
                   lambda: dock.setFloating(not dock.isFloating()))
        menus.item(menu, i18n.t("dock.close_panel"), dock.close, "close")
        if hasattr(window, "reset_workspace"):
            menu.addSeparator()
            panels = window.createPopupMenu()
            if panels is not None:
                panels.setTitle(i18n.t("menu.window"))
                menu.addMenu(panels)
            menus.item(menu, i18n.t("menu.reset_layout"), window.reset_workspace)
        menus.popup(menu, event.globalPos())


class Dock(QDockWidget):
    def __init__(self, key: str):
        super().__init__(i18n.t(DOCKS[key]))
        self.key = key
        self.setObjectName(f"dock_{key}")
        self.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.title = _DockTitle(self)
        self._no_title = QWidget()
        self.setTitleBarWidget(self.title)
        body = QFrame()
        body.setObjectName("dockBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self.empty = QLabel(i18n.t("dock.no_scene"))
        self.empty.setObjectName("dockEmpty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.body.addWidget(self.empty)
        self.content: Optional[QWidget] = None
        self.setWidget(body)
        self.setMinimumWidth(_DOCK_MIN_WIDTH.get(key, 180))

    def set_content(self, widget: Optional[QWidget]) -> None:
        if self.content is not None and self.content is not widget:
            self.body.removeWidget(self.content)
            self.content.setParent(None)
        self.content = widget
        if widget is not None:
            self.body.addWidget(widget)
            widget.show()
        self.empty.setVisible(widget is None)

    def show_title(self, shown: bool) -> None:
        widget = self.title if shown else self._no_title
        if self.titleBarWidget() is not widget:
            self.setTitleBarWidget(widget)


class Transport(QFrame):
    """Under the viewer: play / stop / loop and the time, or the live state."""

    def __init__(self, window: "StudioWindow"):
        super().__init__()
        self.setObjectName("transport")
        self.window_ = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 3, 10, 3)
        layout.setSpacing(4)
        self.start_button = self._button("to_start", i18n.t("studio.to_start") + " (Home)", lambda: self._controller().set_playhead(0))
        self.prev_key = self._button("key_prev", i18n.t("keys.prev_any") + " ([)", lambda: self._controller().jump_key(-1))
        self.play_button = self._button("play", i18n.t("studio.play") + " (L / Ctrl+Space)", lambda: self._controller().toggle_play())
        self.next_key = self._button("key_next", i18n.t("keys.next_any") + " (])", lambda: self._controller().jump_key(1))
        self.end_button = self._button("to_end", i18n.t("studio.to_end") + " (End)", self._to_end)
        self.loop_button = self._button("loop", i18n.t("studio.loop"), self._toggle_loop)
        self.loop_button.setCheckable(True)
        layout.addStretch()
        self.buttons = (self.start_button, self.prev_key, self.play_button, self.next_key, self.end_button, self.loop_button)
        for button in self.buttons:
            layout.addWidget(button)
        self.time = QLabel()
        self.time.setObjectName("timecode")
        self.time.setFont(theme.mono_font(10))
        layout.addSpacing(12)
        layout.addWidget(self.time)
        layout.addStretch()
        self.live = muted("", "faint")
        layout.addWidget(self.live)

    def _button(self, icon: str, tip: str, handler) -> QToolButton:
        button = QToolButton()
        button.setObjectName("option")
        button.setIcon(icons.icon(icon, theme.TEXT, theme.ACCENT))
        button.setToolTip(tip)
        button.setFixedSize(QSize(30, 26))
        button.clicked.connect(handler)
        return button

    def _controller(self) -> StudioController:
        return self.window_.controller

    def _to_end(self) -> None:
        clip = self._controller().clip()
        if clip is not None:
            self._controller().set_playhead(float(clip["duration"]))

    def _toggle_loop(self) -> None:
        controller = self.window_.controller
        if controller is not None:
            controller.loop = self.loop_button.isChecked()

    def refresh(self) -> None:
        controller = self.window_.controller
        animate = controller is not None and controller.mode == "animate"
        for button in self.buttons:
            button.setVisible(animate)
        self.time.setVisible(animate)
        live = controller is not None and controller.mode == "logic"
        self.live.setVisible(live)
        self.setVisible(animate or live)
        if controller is None:
            return
        self.play_button.setIcon(icons.icon("pause" if controller.playing else "play", theme.TEXT))
        self.loop_button.setChecked(controller.loop)
        clip = controller.clip()
        if animate:
            total = float(clip["duration"]) if clip else 0.0
            if clip is not None and (cliptime.driver(controller.document.doc, clip) is not None or cliptime.unit() == "frames"):
                self.time.setText(cliptime.headline(controller.document.doc, clip, controller.playhead))
            else:
                self.time.setText(f"{_clock(controller.playhead)} / {_clock(total)}")
        if live:
            profile = controller.preview_profile()
            self.live.setText(i18n.t("sim.live_profile", name=profile.get("name") or profile["id"]) if profile
                              else i18n.t("sim.live_defaults"))


def _clock(ms: float) -> str:
    seconds, millis = divmod(int(ms), 1000)
    return f"{seconds // 60:02d}:{seconds % 60:02d}.{millis:03d}"
