"""The Studio: a separate window for making scenes, built like a desktop editor.

    menu bar         File · Edit · Layer · Animation · View · Window · Help, the scene, undo/redo
    tool strip       select, rotate, scale, pivot, mesh | hand, zoom (on the left of the viewer)
    options bar      what the current tool can do, plus Key / Auto-key / Onion skin when animating
    viewer           the scene, with the transport under it
    docks            every panel is a dock: drag it, tab it, float it, close it (Window menu)
    workspaces       Media · Rig · Animation · Logic · Test — each remembers its own dock layout
    status bar       hints, cursor position, selection, zoom, saved state

One Studio window per app. It saves on its own (every edit, on switching scenes,
on closing) and closes when the app quits from the tray."""
import base64
from typing import Callable, Dict, List, Optional

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMenuBar,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.modules import storage_manager as sm
from app.studio import project as pj
from app.ui import i18n, icons, theme
from app.ui.main_window import app_icon
from app.ui.studio import menus
from app.ui.studio import cliptime, edit_ops as ops, style
from app.ui.studio import tool_icons
from app.ui.studio.canvas import EDIT_TOOLS, StudioCanvas
from app.ui.studio.clip_bin import ClipBin
from app.ui.studio.controller import StudioController
from app.ui.studio.document import StudioDocument
from app.ui.studio.graph import GraphPanel
from app.ui.studio.hierarchy import AssetsPanel, HierarchyPanel
from app.ui.studio.history_panel import HistoryPanel, version_label
from app.ui.studio.inspector import InspectorPanel
from app.ui.studio.library import SceneInfo, SceneLibrary
from app.ui.studio.live_state import LiveState
from app.ui.studio.params_panel import ParamsPanel
from app.ui.studio.sequences import SequencesPanel
from app.ui.studio.timeline import CurveEditor, TimelinePanel
from app.ui.widgets import dialogs
from app.ui.widgets.common import BadgeButton, ElidedLabel, muted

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

_WINDOW: Optional["StudioWindow"] = None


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


def open_studio(avatar_id: Optional[str] = None, state=None, hotkey_manager=None, parent: Optional[QWidget] = None) -> "StudioWindow":
    """Show the Studio (one per app); with a scene id, open that scene for editing."""
    global _WINDOW
    if _WINDOW is None:
        _WINDOW = StudioWindow(state, hotkey_manager)
    window = _WINDOW
    if avatar_id and avatar_id != window.scene_id:
        window.open_scene(avatar_id)
        window.show_mode("avatar")
        window.show_page("rig")
    elif avatar_id is None and window.mode == "avatar":
        last = sm.load_settings()["settings"].get("studio_mode")
        if last in MODES:
            window.show_mode(last)
    window.show()
    window.setWindowState(window.windowState() & ~Qt.WindowMinimized)
    window.raise_()
    window.activateWindow()
    return window


def reopen_for_language() -> None:
    """The language changed: build the Studio anew in it, on the same scene, page and
    tool (it saves on closing, so nothing is lost)."""
    window = _WINDOW
    if window is None:
        return
    scene, page, tool = window.scene_id, window.page, window.tool
    geometry, maximized = window.geometry(), window.isMaximized()
    state, hotkeys = window.state, window.hotkey_manager
    window.close()
    again = open_studio(None, state, hotkeys)
    if scene:
        again.open_scene(scene)
    again.show_page(page)
    again.set_tool(tool)
    again.setGeometry(geometry)
    if maximized:
        again.showMaximized()


def close_all() -> None:
    if _WINDOW is not None:
        _WINDOW.close()


def current_window() -> Optional["StudioWindow"]:
    return _WINDOW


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


class StudioWindow(QMainWindow):
    def __init__(self, state=None, hotkey_manager=None):
        super().__init__()
        self.state = state
        self.hotkey_manager = hotkey_manager
        self.setObjectName("studio")
        self.setStyleSheet(style.QSS)
        self.setWindowIcon(app_icon())
        self.resize(1600, 960)
        self.setMinimumSize(1180, 720)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks)
        self.setTabPosition(Qt.AllDockWidgetAreas, QTabWidget.North)
        self.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
        self.setCorner(Qt.BottomRightCorner, Qt.RightDockWidgetArea)
        self.scene_id: Optional[str] = None
        self.document: Optional[StudioDocument] = None
        self.controller: Optional[StudioController] = None
        self.page = "media"
        self.mode = "avatar"
        self._mode_state: Optional[QByteArray] = None
        self.mode_editors: Dict[str, QWidget] = {}
        self.canvas: Optional[StudioCanvas] = None
        self.tool = "select"
        self._scene_widgets: List[QWidget] = []
        self._workspaces: Dict[str, QByteArray] = {}
        self.actions_: Dict[str, QAction] = {}
        tool_icons.register()
        cliptime.forget_unit()
        from app.ui.studio.mesh_actions import MeshActions

        self.mesh_actions = MeshActions(self)
        self._mesh_bar_key = None

        self.library = SceneLibrary()
        self.library.open_requested.connect(self.open_scene)
        self.library.edit_requested.connect(lambda scene: (self.open_scene(scene), self.show_page("rig")))
        self.library.library_changed.connect(self._library_changed)
        self.scene_info = SceneInfo()

        self._build_actions()
        self._build_menus()
        self._build_central()
        self._titles_timer = QTimer(self)
        self._titles_timer.setSingleShot(True)
        self._titles_timer.setInterval(0)
        self._titles_timer.timeout.connect(self._refresh_dock_titles)
        self._sizes_timer = QTimer(self)
        self._sizes_timer.setSingleShot(True)
        self._sizes_timer.setInterval(0)
        self._sizes_timer.timeout.connect(self._apply_dock_sizes)
        self._pending_sizes: Dict[str, List] = {}
        self.docks: Dict[str, Dock] = {key: Dock(key) for key in DOCKS}
        for dock in self.docks.values():
            self.addDockWidget(Qt.LeftDockWidgetArea, dock)
            dock.hide()
            dock.dockLocationChanged.connect(self._titles_timer.start)
            dock.topLevelChanged.connect(self._titles_timer.start)
            dock.visibilityChanged.connect(self._titles_timer.start)
        self.docks["library"].set_content(self.library)
        self.docks["scene_info"].set_content(self.scene_info)
        self._build_window_menu()
        self._build_workspace_bar()
        self._build_mode_switch()
        self._build_status_bar()

        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self.transport.refresh)
        self._refresh_timer.start(100)

        settings = sm.load_settings()["settings"]
        self._restore_layouts(settings.get("studio-layout"))
        self.library.refresh()
        last = settings.get("studio-last-scene")
        if last and pj.load(last) is not None:
            self.open_scene(last)
        self.show_page(settings.get("studio-page") if settings.get("studio-page") in PAGES and self.scene_id else "media")
        self._update_title()

    def _action(self, name: str, text_key: str, slot: Optional[Callable] = None, shortcut=None, icon: str = "",
                checkable: bool = False, tip_key: str = "") -> QAction:
        action = QAction(i18n.t(text_key), self)
        if shortcut is not None:
            shortcuts = shortcut if isinstance(shortcut, (list, tuple)) else [shortcut]
            action.setShortcuts([QKeySequence(s) for s in shortcuts])
        if icon:
            action.setIcon(icons.icon(icon, theme.MUTED, theme.ACCENT))
        if tip_key:
            action.setStatusTip(i18n.t(tip_key))
        action.setCheckable(checkable)
        if slot is not None:
            if checkable:
                action.toggled.connect(slot)
            else:
                action.triggered.connect(lambda _=False: slot())
        self.addAction(action)
        action.changed.connect(lambda a=action: self._tooltip(a))
        self._tooltip(action)
        self.actions_[name] = action
        return action

    @staticmethod
    def _tooltip(action: QAction) -> None:
        """The name next to the cursor on hover, with the shortcut: "Key position… (I)"."""
        keys = action.shortcut().toString()
        tip = f"{action.text()}  ({keys})" if keys else action.text()
        if action.toolTip() != tip:
            action.setToolTip(tip)

    def _build_actions(self) -> None:
        a = self._action
        a("new_empty", "menu.new_empty", lambda: self.library._new_empty(), "Ctrl+N")
        a("new_ora", "menu.new_ora", lambda: self.library.new_ora(), icon="upload")
        a("import_scene", "menu.import_scene", lambda: self.library._import(), "Ctrl+O")
        a("export_scene", "menu.export_scene", lambda: self.library._export(), "Ctrl+E")
        a("save", "menu.save", self._save_now, QKeySequence.Save, tip_key="menu.save_tip")
        a("canvas_size", "studio.canvas_size", self._canvas_size, "Ctrl+Alt+C")
        a("close", "menu.close", self.close, "Ctrl+W")
        a("undo", "studio.undo", lambda: self.document and self.document.undo_stack.undo(), QKeySequence.Undo, icon="undo")
        a("redo", "studio.redo", lambda: self.document and self.document.undo_stack.redo(), ["Ctrl+Shift+Z", "Ctrl+Y"], icon="redo")
        a("cut", "menu.cut", lambda: self._edit("cut"), QKeySequence.Cut)
        a("copy", "menu.copy", lambda: self._edit("copy"), QKeySequence.Copy, icon="copy")
        a("paste", "menu.paste", lambda: self._edit("paste"), QKeySequence.Paste)
        a("duplicate", "studio.duplicate", lambda: self._edit("duplicate"), "Ctrl+D", icon="duplicate")
        a("delete", "studio.delete", lambda: self._edit("delete"), [QKeySequence.Delete, "Backspace"], icon="trash")
        a("select_all", "menu.select_all", lambda: self._edit("select_all"), QKeySequence.SelectAll)
        a("deselect", "menu.deselect", lambda: self._edit("deselect"), "Ctrl+Shift+A")
        a("import_layers", "studio.import_as_layers", lambda: self.hierarchy._import_layers(), "Ctrl+Shift+I", icon="upload")
        a("add_group", "studio.add_group", lambda: self.hierarchy._add_group(), "Ctrl+G", icon="folder")
        a("layer_up", "menu.layer_up", lambda: self._layer_order(1), "Ctrl+]")
        a("layer_down", "menu.layer_down", lambda: self._layer_order(-1), "Ctrl+[")
        a("layer_top", "menu.layer_top", lambda: self._layer_edge(True), "Ctrl+Shift+]")
        a("layer_bottom", "menu.layer_bottom", lambda: self._layer_edge(False), "Ctrl+Shift+[")
        a("layer_hide", "menu.layer_hide", lambda: self._layer_toggle("visible"), "Ctrl+,", icon="eye")
        a("layer_lock", "menu.layer_lock", lambda: self._layer_toggle("locked"), "Ctrl+/", icon="lock")
        a("reset_transform", "menu.reset_transform", self._reset_transform, tip_key="menu.reset_transform_tip")
        a("new_clip", "menu.new_clip", lambda: self._clip_bin_action("_add"), icon="plus")
        a("key", "menu.key_transform", self._key_selected, "I", icon="key", tip_key="keys.key_tip")
        a("auto_key", "keys.auto", self._set_auto_key, "Shift+K", icon="record", checkable=True, tip_key="keys.auto_tip")
        a("play", "studio.play", lambda: self.controller and self.controller.toggle_play(), ["Ctrl+Space"], icon="play")
        a("play_l", "menu.play_forward", lambda: self._transport("play"), "L")
        a("stop_k", "menu.stop", lambda: self._transport("stop"), "K")
        a("back_j", "menu.step_back", lambda: self._transport("back"), "J")
        a("to_start", "studio.to_start", lambda: self._transport("start"), "Home", icon="to_start")
        a("to_end", "studio.to_end", lambda: self._transport("end"), "End", icon="to_end")
        a("prev_key", "keys.prev_any", lambda: self.page == "animate" and self.controller and self.controller.jump_key(-1), "[", icon="key_prev")
        a("next_key", "keys.next_any", lambda: self.page == "animate" and self.controller and self.controller.jump_key(1), "]", icon="key_next")
        a("work_start", "menu.work_start", lambda: self.controller and self.page == "animate"
          and self.controller.set_work_area(start=self.controller.playhead), "B")
        a("work_end", "menu.work_end", lambda: self.controller and self.page == "animate"
          and self.controller.set_work_area(end=self.controller.playhead), "N")
        a("work_clear", "menu.work_clear", lambda: self.controller and self.controller.clear_work_area())
        a("prev_frame", "menu.prev_frame", lambda: self._transport("prev"), ",")
        a("next_frame", "menu.next_frame", lambda: self._transport("next"), ".")
        a("loop", "studio.loop", self._set_loop, icon="loop", checkable=True)
        a("onion", "canvas.onion", self._set_onion, "O", icon="onion", checkable=True, tip_key="canvas.onion_tip")
        a("zoom_in", "menu.zoom_in", lambda: self._zoom("in"), ["Ctrl+=", "Ctrl++"], icon="tool_zoom")
        a("zoom_out", "menu.zoom_out", lambda: self._zoom("out"), "Ctrl+-", icon="zoom_out")
        a("zoom_fit", "studio.fit", lambda: self._zoom("fit"), ["F", "Ctrl+0"], icon="fit")
        a("zoom_100", "menu.zoom_100", lambda: self._zoom("100"), "Ctrl+1")
        self.actions_["zoom_100"].setIconText("100%")
        a("snap", "canvas.snap", self._set_snap, "Ctrl+;", icon="snap", checkable=True, tip_key="canvas.snap_tip")
        self.actions_["snap"].setChecked(True)
        a("rulers", "menu.rulers", self._set_rulers, "Ctrl+R", checkable=True)
        self.actions_["rulers"].setChecked(bool(sm.load_settings()["settings"].get("studio-rulers", True)))
        a("tour", "lesson.tour", self.start_tour, "F1")
        a("shortcuts", "menu.shortcuts", self._show_shortcuts, "Ctrl+F1")
        a("about", "menu.about", self._about)
        self.tool_actions = QActionGroup(self)
        for tool, key in TOOL_KEYS.items():
            action = a(f"tool_{tool}", f"tool.{tool}", lambda t=tool: self.set_tool(t), key, icon=f"tool_{tool}",
                       checkable=False, tip_key=f"tool.{tool}_hint")
            action.setCheckable(True)
            self.tool_actions.addAction(action)
        self.actions_["tool_select"].setChecked(True)
        for index, page in enumerate(PAGES):
            a(f"page_{page}", f"studio.page_{page}", lambda p=page: self.show_page(p), f"Shift+{index + 1}", icon=PAGE_ICONS[page])
        for index, mode in enumerate(ALL_MODES):
            a(f"mode_{mode}", f"{mode}.mode", lambda m=mode: self.show_mode(m), f"Alt+{index + 1}",
              icon=MODE_ICONS[mode])

    def _build_menus(self) -> None:
        bar = QMenuBar(self)
        bar.setObjectName("studioMenu")
        self.setMenuBar(bar)
        x = self.actions_

        def menu(title_key: str, items) -> QMenu:
            m = bar.addMenu(i18n.t(title_key))
            for item in items:
                if item is None:
                    m.addSeparator()
                elif isinstance(item, QMenu):
                    m.addMenu(item)
                else:
                    m.addAction(x[item] if isinstance(item, str) else item)
            return m

        self.recent_menu = QMenu(i18n.t("menu.open_scene"), self)
        self.recent_menu.aboutToShow.connect(self._fill_scene_menu)
        self.from_profile_menu = QMenu(i18n.t("library.new_from_profile"), self)
        self.from_profile_menu.aboutToShow.connect(self._fill_from_profile_menu)
        self.versions_menu = QMenu(i18n.t("menu.versions"), self)
        self.versions_menu.aboutToShow.connect(self._fill_versions_menu)
        self.file_menu = menu("menu.file", ["new_empty", "new_ora", self.from_profile_menu, None, self.recent_menu,
                                            "import_scene", "export_scene", None, "save", self.versions_menu, None,
                                            "canvas_size", None, "close"])
        self.edit_menu = menu("menu.edit", ["undo", "redo", None, "cut", "copy", "paste", "duplicate", "delete", None,
                                            "select_all", "deselect"])
        self.edit_menu.aboutToShow.connect(self._refresh_undo_texts)
        self.add_layer_menu = QMenu(i18n.t("studio.add_layer_from_image"), self)
        self.add_layer_menu.aboutToShow.connect(self._fill_add_layer_menu)
        self.layer_menu = menu("menu.layer", [self.add_layer_menu, "import_layers", "add_group", None, "layer_up", "layer_down",
                                              "layer_top", "layer_bottom", None, "layer_hide", "layer_lock", None,
                                              "reset_transform"])
        self.animation_menu = menu("menu.animation", ["new_clip", None, "key", "auto_key", None, "play", "to_start", "to_end",
                                                      "prev_key", "next_key", "prev_frame", "next_frame", "loop", None,
                                                      "work_start", "work_end", "work_clear", None, "onion"])
        tools_menu = QMenu(i18n.t("menu.tools"), self)
        for tool in TOOL_KEYS:
            tools_menu.addAction(x[f"tool_{tool}"])
        workspaces_menu = QMenu(i18n.t("menu.workspaces"), self)
        for page in PAGES:
            workspaces_menu.addAction(x[f"page_{page}"])
        self.view_menu = menu("menu.view", ["zoom_in", "zoom_out", "zoom_fit", "zoom_100", None, "rulers", "snap", None,
                                            tools_menu, workspaces_menu])
        self.window_menu = bar.addMenu(i18n.t("menu.window"))
        self.lessons_menu = QMenu(i18n.t("menu.lessons"), self)
        self.lessons_menu.aboutToShow.connect(self._fill_lessons_menu)
        self.help_menu = menu("menu.help", ["tour", self.lessons_menu, None, "shortcuts", None, "about"])

        brand = QWidget(bar)
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(4, 0, 6, 0)
        brand_layout.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(18, 18))
        brand_layout.addWidget(logo)
        title = QLabel(i18n.t("studio.title"))
        title.setObjectName("studioBrand")
        brand_layout.addWidget(title)
        beta = QLabel(i18n.t("beta.badge").upper())
        beta.setObjectName("betaBadge")
        beta.setToolTip(i18n.t("beta.tip"))
        brand_layout.addWidget(beta)
        bar.setCornerWidget(brand, Qt.TopLeftCorner)
        right = QWidget(bar)
        right_layout = QHBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 4, 0)
        right_layout.setSpacing(2)
        self.scene_button = QPushButton()
        self.scene_button.setObjectName("sceneTitle")
        self.scene_button.setFont(theme.font(9.5, QFont.DemiBold))
        self.scene_button.setToolTip(i18n.t("menu.switch_scene"))
        self.scene_button.clicked.connect(self._scene_menu)
        right_layout.addWidget(self.scene_button)
        self.save_state = QLabel()
        self.save_state.setObjectName("saveState")
        right_layout.addWidget(self.save_state)
        right_layout.addSpacing(8)
        for name in ("undo", "redo"):
            button = QToolButton()
            button.setObjectName("chromeButton")
            button.setDefaultAction(x[name])
            button.setIcon(icons.icon(name, theme.TEXT))
            button.setIconSize(QSize(18, 18))
            button.setAutoRaise(True)
            right_layout.addWidget(button)
            setattr(self, f"{name}_button", button)
        bar.setCornerWidget(right, Qt.TopRightCorner)
        self._menu_right = right

    def _build_window_menu(self) -> None:
        menu = self.window_menu
        menu.clear()
        for key in DOCKS:
            action = self.docks[key].toggleViewAction()
            action.setText(i18n.t(DOCKS[key]))
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(i18n.t("menu.reset_layout"), self.reset_workspace)

    def _build_central(self) -> None:
        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.tool_strip = QFrame()
        self.tool_strip.setObjectName("toolStrip")
        strip = QVBoxLayout(self.tool_strip)
        strip.setContentsMargins(5, 6, 5, 6)
        strip.setSpacing(3)
        self.tool_buttons: Dict[str, QToolButton] = {}
        for tool in TOOL_KEYS:
            if tool == "hand":
                line = QFrame()
                line.setObjectName("toolSeparator")
                strip.addWidget(line)
            button = QToolButton()
            button.setObjectName("tool")
            button.setDefaultAction(self.actions_[f"tool_{tool}"])
            button.setIcon(icons.icon(f"tool_{tool}", theme.MUTED, theme.ACCENT))
            button.setIconSize(QSize(20, 20))
            button.setToolTip(_tool_tip(i18n.t(f"tool.{tool}"), TOOL_KEYS[tool]) + "\n" + i18n.t(f"tool.{tool}_hint"))
            strip.addWidget(button)
            self.tool_buttons[tool] = button
        strip.addStretch()
        row.addWidget(self.tool_strip)

        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.viewer_tools = self._build_options_bar()
        column.addWidget(self.viewer_tools)
        self.viewer_box = QFrame()
        self.viewer_box.setObjectName("viewerFrame")
        viewer = QVBoxLayout(self.viewer_box)
        viewer.setContentsMargins(0, 0, 0, 0)
        viewer.setSpacing(0)
        self.viewer_stack = QStackedWidget()
        self.no_scene = muted(i18n.t("studio.no_scene"), "faint", wrap=True)
        self.no_scene.setAlignment(Qt.AlignCenter)
        self.viewer_stack.addWidget(self.no_scene)
        viewer.addWidget(self.viewer_stack, 1)
        self.transport = Transport(self)
        viewer.addWidget(self.transport)
        column.addWidget(self.viewer_box, 1)
        row.addLayout(column, 1)
        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(central)
        self.setCentralWidget(self.mode_stack)

    def _option_button(self, action: QAction) -> QToolButton:
        """An icon; its name and shortcut show in the tooltip by the cursor (and the status bar)."""
        button = QToolButton()
        button.setObjectName("option")
        button.setDefaultAction(action)
        button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        button.setProperty("iconOnly", True)
        button.setIconSize(QSize(16, 16))
        button.setFixedSize(QSize(OPTION_SIZE, OPTION_SIZE))
        return button

    def _build_options_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("optionsBar")
        bar.setFixedHeight(OPTIONS_BAR_H)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(10, 0, 8, 0)
        layout.setSpacing(4)
        options = QWidget()
        options.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        row = QHBoxLayout(options)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.tool_name = QLabel()
        self.tool_name.setObjectName("toolName")
        row.addWidget(self.tool_name)
        self.tool_options = QHBoxLayout()
        self.tool_options.setContentsMargins(0, 0, 0, 0)
        self.tool_options.setSpacing(4)
        row.addLayout(self.tool_options)
        self.mesh_bar = QWidget()
        self.mesh_bar_layout = QHBoxLayout(self.mesh_bar)
        self.mesh_bar_layout.setContentsMargins(0, 0, 0, 0)
        self.mesh_bar_layout.setSpacing(4)
        row.addWidget(self.mesh_bar)
        row.addStretch()
        layout.addWidget(options, 1)
        x = self.actions_
        self.onion_button = self._option_button(x["onion"])
        layout.addWidget(self.onion_button)
        self.snap_button = self._option_button(x["snap"])
        layout.addWidget(self.snap_button)
        x["key"].setIcon(icons.icon("key", theme.ACCENT))
        x["auto_key"].setIcon(icons.icon("record", theme.MUTED, theme.DANGER))
        self.key_button = self._option_button(x["key"])
        self.key_button.setObjectName("keyAction")
        self.auto_key_button = self._option_button(x["auto_key"])
        self.auto_key_button.setObjectName("autoKey")
        return bar

    def _refresh_tool_options(self) -> None:
        from app.ui.widgets.common import clear_layout

        clear_layout(self.tool_options)
        tool = self.tool
        self.tool_name.setText(i18n.t(f"tool.{tool}"))
        hint = {"rotate": "tool.rotate_option", "scale": "tool.scale_option", "pivot": "tool.pivot_option",
                "hand": "tool.hand_option", "select": "tool.select_option"}.get(tool)
        if tool == "zoom":
            for name in ("zoom_out", "zoom_in", "zoom_fit"):
                self.tool_options.addWidget(self._option_button(self.actions_[name]))
            one = QToolButton()
            one.setObjectName("option")
            one.setDefaultAction(self.actions_["zoom_100"])
            one.setToolButtonStyle(Qt.ToolButtonTextOnly)
            one.setFixedHeight(OPTION_SIZE)
            self.tool_options.addWidget(one)
        elif hint:
            self.tool_options.addWidget(ElidedLabel(i18n.t(hint)), 1)
        self.snap_button.setEnabled(tool == "select")
        self._refresh_mesh_bar()

    def _build_workspace_bar(self) -> None:
        bar = QToolBar(i18n.t("menu.workspaces"), self)
        bar.setObjectName("workspaces")
        bar.setMovable(False)
        bar.setFloatable(False)
        bar.toggleViewAction().setEnabled(False)
        self.page_bar = bar
        left = QWidget()
        left.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(left)
        group = QButtonGroup(self)
        self.page_buttons: Dict[str, QPushButton] = {}
        for index, page in enumerate(PAGES):
            button = QPushButton(i18n.t(f"studio.page_{page}"))
            button.setObjectName("pageButton")
            button.setCheckable(True)
            button.setIcon(icons.icon(PAGE_ICONS[page], theme.MUTED, theme.ACCENT))
            button.setIconSize(QSize(16, 16))
            button.setToolTip(f"{i18n.t(f'studio.page_{page}_hint')}  (Shift+{index + 1})")
            button.setStatusTip(i18n.t(f"studio.page_{page}_hint"))
            button.clicked.connect(lambda _=False, p=page: self.show_page(p))
            group.addButton(button)
            bar.addWidget(button)
            self.page_buttons[page] = button
        right = QWidget()
        right.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(right)
        self.addToolBar(Qt.BottomToolBarArea, bar)

    def _build_mode_switch(self) -> None:
        """Which program the Studio is: the avatar, the events board or the widget editor. It sits in the
        top-right corner, apart from the workspaces of the avatar, and each mode has its own shortcut."""
        strip = QWidget(self._menu_right)
        strip.setObjectName("modeSwitch")
        self.mode_strip = strip
        row = QHBoxLayout(strip)
        row.setContentsMargins(0, 0, 10, 0)
        row.setSpacing(2)
        group = QButtonGroup(self)
        self.mode_buttons: Dict[str, QToolButton] = {}
        for index, mode in enumerate(ALL_MODES):
            button = QToolButton()
            button.setObjectName("modeButton")
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setIcon(icons.icon(MODE_ICONS[mode], theme.MUTED, theme.ACCENT))
            button.setIconSize(QSize(18, 18))
            button.setFixedSize(30, 28)
            button.setToolTip(f"{i18n.t(f'{mode}.mode')} — {i18n.t(f'{mode}.mode_hint')}  (Alt+{index + 1})")
            button.setStatusTip(i18n.t(f"{mode}.mode_hint"))
            button.clicked.connect(lambda _=False, m=mode: self.show_mode(m))
            group.addButton(button)
            row.addWidget(button)
            self.mode_buttons[mode] = button
        self.mode_buttons["avatar"].setChecked(True)
        self._menu_right.layout().insertWidget(0, strip)

    def _build_status_bar(self) -> None:
        status = QStatusBar(self)
        status.setObjectName("studioStatus")
        status.setSizeGripEnabled(False)
        self.setStatusBar(status)
        self.status_hint = QLabel()
        self.status_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status_hint.setMinimumWidth(80)
        status.addWidget(self.status_hint, 1)
        self.status_cursor = QLabel()
        self.status_cursor.setObjectName("statusCell")
        self.status_cursor.setFont(theme.mono_font(8.5))
        self.status_cursor.setMinimumWidth(130)
        status.addPermanentWidget(self.status_cursor)
        self.status_selection = QLabel()
        self.status_selection.setObjectName("statusCell")
        self.status_selection.setMinimumWidth(150)
        status.addPermanentWidget(self.status_selection)
        self.zoom_box = QComboBox()
        self.zoom_box.setObjectName("zoomBox")
        self.zoom_box.setEditable(True)
        self.zoom_box.setInsertPolicy(QComboBox.NoInsert)
        self.zoom_box.addItem(i18n.t("studio.fit"), "fit")
        for zoom in ZOOM_PRESETS:
            self.zoom_box.addItem(f"{zoom * 100:g}%", zoom)
        self.zoom_box.setToolTip(i18n.t("menu.zoom_tip"))
        self.zoom_box.activated.connect(self._zoom_picked)
        self.zoom_box.lineEdit().returnPressed.connect(self._zoom_typed)
        self.zoom_box.setFocusPolicy(Qt.ClickFocus)
        status.addPermanentWidget(self.zoom_box)
        status.messageChanged.connect(lambda text: self.status_hint.setVisible(not text))

    def _show_pending(self) -> None:
        """An unrecorded change on Animation: say so until it is keyed or dropped."""
        if self.controller is not None and self.controller.pending:
            self.statusBar().showMessage(i18n.t("keys.pending_status"))
        else:
            self.statusBar().clearMessage()

    def _show_hint(self) -> None:
        """The status bar's resting text: how the current tool works."""
        self.status_hint.setText(i18n.t(f"tool.{self.tool}_hint") if self.page in EDIT_PAGES else
                                 i18n.t(f"studio.page_{self.page}_hint"))

    def _zoom_picked(self, index: int) -> None:
        data = self.zoom_box.itemData(index)
        if self.canvas is None:
            return
        if data == "fit":
            self.canvas.fit()
        else:
            self.canvas.zoom_to(float(data))
        self.canvas.setFocus()

    def _zoom_typed(self) -> None:
        if self.canvas is None:
            return
        text = self.zoom_box.currentText().replace("%", "").replace(",", ".").strip()
        try:
            value = float(text) / 100
        except ValueError:
            self._show_zoom(self.canvas.zoom)
            return
        self.canvas.zoom_to(max(0.05, min(value, 32.0)))
        self.canvas.setFocus()

    def _show_zoom(self, zoom: float) -> None:
        self.zoom_box.blockSignals(True)
        self.zoom_box.setEditText(f"{zoom * 100:.0f}%")
        self.zoom_box.blockSignals(False)

    def _show_cursor(self, x: float, y: float) -> None:
        self.status_cursor.setText(f"X {x:7.0f}   Y {y:7.0f}")

    def _show_selection(self) -> None:
        if self.document is None:
            self.status_selection.setText("")
            return
        ids = self.document.selected_nodes()
        if len(ids) > 1:
            text = i18n.t("status.layers", count=len(ids))
        elif ids:
            node = self.document.get(("nodes", ids[0]), {})
            text = i18n.t("status.layer", name=node.get("name") or ids[0])
        else:
            text = i18n.t("status.nothing")
        self.status_selection.setText(text)

    def _refresh_dock_titles(self) -> None:
        """A dock in a tab group shows its tab instead of a title bar (one header, not two)."""
        for dock in self.docks.values():
            tabbed = any(other.isVisible() for other in self.tabifiedDockWidgets(dock)) and not dock.isFloating()
            dock.show_title(not tabbed)

    def open_transition_panel(self) -> None:
        """A transition's timing, opened by a click on its arrow: a small window over the
        graph, closed with its ×. Docked by the user, it simply stays where it was put."""
        dock = self.docks["transition"]
        if dock.isVisible():
            dock.raise_()
            return
        anchor = self.graph.view if self.docks["graph"].isVisible() else self
        dock.setFloating(True)
        width, height = max(520, min(anchor.width() - 24, 900)), 210
        dock.resize(width, height)
        corner = anchor.mapToGlobal(anchor.rect().bottomLeft())
        dock.move(corner.x() + (anchor.width() - width) // 2, corner.y() - height - 12)
        dock.show()
        dock.raise_()

    def _default_workspace(self, page: str) -> None:
        plan = WORKSPACES[page]
        for dock in self.docks.values():
            dock.setFloating(False)
            dock.hide()
        sizes: Dict[str, List] = {}
        for area_name, groups in plan.items():
            area = _AREAS[area_name]
            previous: Optional[Dock] = None
            for group in groups:
                first = self.docks[group[0]]
                if previous is None:
                    self.addDockWidget(area, first)
                else:
                    self.splitDockWidget(previous, first, Qt.Horizontal if area_name == "bottom" else Qt.Vertical)
                first.show()
                for key in group[1:]:
                    other = self.docks[key]
                    self.tabifyDockWidget(first, other)
                    other.show()
                first.raise_()
                previous = first
            sizes[area_name] = [self.docks[groups[0][0]]]
        self._pending_sizes = sizes
        self._apply_dock_sizes()
        self._sizes_timer.start()
        self._titles_timer.start()

    def _apply_dock_sizes(self) -> None:
        for area_name, docks in self._pending_sizes.items():
            orientation = Qt.Vertical if area_name == "bottom" else Qt.Horizontal
            self.resizeDocks(docks, [_AREA_SIZE[area_name]] * len(docks), orientation)

    def _apply_workspace(self, page: str) -> None:
        state = self._workspaces.get(page)
        if state is None or not self.restoreState(state, LAYOUT_VERSION):
            self._default_workspace(page)
        self._refresh_dock_titles()

    def reset_workspace(self) -> None:
        self._workspaces.pop(self.page, None)
        self._default_workspace(self.page)

    def show_mode(self, mode: str) -> None:
        """Avatar editing (the pages) or a board of its own: events, widgets."""
        if mode == self.mode:
            return
        if mode == "avatar":
            self._leave_mode()
            return
        if self.mode == "avatar":
            self._mode_state = self.saveState(LAYOUT_VERSION) if self.isVisible() else None
            if self.isVisible():
                self._workspaces[self.page] = self._mode_state
        for dock in self.docks.values():
            dock.hide()
        if self.mode == "avatar":
            keep = {f"page_{p}" for p in PAGES} | {f"mode_{m}" for m in ALL_MODES} | {"tour", "shortcuts", "about"}
            self._mode_disabled = [action for name, action in self.actions_.items()
                                   if name not in keep and action.isEnabled()]
            for action in self._mode_disabled:
                action.setEnabled(False)
        editor = self.mode_editors.get(mode)
        if editor is None:
            editor = self.mode_editors[mode] = MODE_EDITORS[mode]()
            self.mode_stack.addWidget(editor)
        self.mode_stack.setCurrentWidget(editor)
        self.mode = mode
        self._stop_foreign_lesson()
        self._show_avatar_chrome(False)
        for name, button in self.mode_buttons.items():
            button.setChecked(name == mode)
        self._update_title()
        self.statusBar().showMessage(i18n.t(f"{mode}.mode_hint"), 3000)
        from app.modules import storage_manager as sm

        sm.update_settings({"studio_mode": mode})
        settings = sm.load_settings()["settings"]
        if settings.get("studio-tour-done") and not settings.get(f"studio-tour-{mode}-done"):
            QTimer.singleShot(600, lambda m=mode: self._offer_mode_tour(m))

    def _offer_mode_tour(self, mode: str) -> None:
        from app.ui.studio.tour import TourOverlay

        if self.mode == mode and self.isVisible() and not any(o.isVisible() for o in self.findChildren(TourOverlay)):
            self.start_tour()

    def _show_avatar_chrome(self, shown: bool) -> None:
        """The workspaces, the avatar menus and the avatar's status cells belong to the avatar mode only."""
        self.page_bar.setVisible(shown)
        self.scene_button.setVisible(shown)
        self.save_state.setVisible(shown)
        for name in AVATAR_MENUS:
            getattr(self, name).menuAction().setVisible(shown)
        for widget in (self.status_cursor, self.status_selection, self.zoom_box):
            widget.setVisible(shown)

    def _stop_foreign_lesson(self) -> None:
        runner = getattr(self, "lesson_runner", None)
        if runner is not None and runner.mode != self.mode:
            runner.stop()

    def _leave_mode(self) -> None:
        if self.mode == "avatar":
            return
        editor = self.mode_editors.get(self.mode)
        if editor is not None and hasattr(editor, "flush"):
            editor.flush()
        self.mode = "avatar"
        for action in getattr(self, "_mode_disabled", []):
            action.setEnabled(True)
        self._mode_disabled = []
        self._stop_foreign_lesson()
        self.mode_stack.setCurrentIndex(0)
        self._show_avatar_chrome(True)
        for name, button in self.mode_buttons.items():
            button.setChecked(name == "avatar")
        self._update_title()
        if self._mode_state is None or not self.restoreState(self._mode_state, LAYOUT_VERSION):
            self._default_workspace(self.page)
        page, self.page = self.page, ""
        self.show_page(page)

    def show_page(self, page: str) -> None:
        if self.mode != "avatar":
            self.page = page if (page == "media" or self.scene_id is not None) else "media"
            self._leave_mode()
            return
        if page != "media" and self.scene_id is None:
            page = "media"
        if page != self.page and self.page in PAGES and self.isVisible():
            self._workspaces[self.page] = self.saveState(LAYOUT_VERSION)
        first = not getattr(self, "_shown_once", False)
        self._shown_once = True
        changed = page != self.page or first
        self.page = page
        if changed and not first:
            sm.update_settings({"studio-page": page})
        for name, button in self.page_buttons.items():
            button.setChecked(name == page)
            button.setEnabled(name == "media" or self.scene_id is not None)
            self.actions_[f"page_{name}"].setEnabled(name == "media" or self.scene_id is not None)
        if changed:
            self._apply_workspace(page)
        editing = page in EDIT_PAGES
        self.tool_strip.setVisible(editing)
        self.viewer_tools.setVisible(editing)
        self.onion_button.setVisible(page == "animate")
        if self.controller is not None:
            self.controller.set_mode(PAGE_MODES[page])
            self.canvas.set_editable(editing)
            self.hierarchy.set_structure_editable(page == "rig")
            if self.tool in RIG_TOOLS and page != "rig":
                self.tool = "select"
                self.actions_["tool_select"].setChecked(True)
                self.canvas.mesh.cancel_drawing()
            if editing:
                self.canvas.set_tool(self.tool)
            self._sync_shape_preview()
            self.params.show_simulation(page == "test")
            self._focus_for_page(page)
        self._refresh_tool_options()
        self._refresh_actions()
        self._show_hint()
        self.transport.refresh()

    _PAGE_FOCUS = {
        "rig": ("node",),
        "animate": ("keys", "node", "clip", "sequence", "seq_item"),
        "logic": ("state", "transition", "machine", "param"),
    }

    def _focus_for_page(self, page: str) -> None:
        wanted = self._PAGE_FOCUS.get(page)
        doc = self.document
        if wanted is None or doc.focus in wanted:
            return
        if page == "logic":
            machine = doc.selected("machine") or next((m["id"] for m in doc.doc["machines"]), None)
            state = doc.selected("state")
            if machine and state and doc.exists(("machines", machine, "states", state)):
                doc.select("state", state)
            elif machine:
                doc.select("machine", machine)
        elif page == "animate" and doc.selected("node") is None and doc.selected("clip"):
            doc.select("clip", doc.selected("clip"))
        else:
            doc.select("node", doc.selected("node"))

    def set_tool(self, tool: str) -> None:
        if tool in EDIT_TOOLS and self.page not in EDIT_PAGES:
            return
        if tool in RIG_TOOLS and self.page != "rig":
            self.statusBar().showMessage(i18n.t("studio.rig_only_tool"), 3000)
            return
        self.tool = tool
        self.actions_[f"tool_{tool}"].setChecked(True)
        if self.canvas is not None:
            if tool != "mesh" and self.canvas.mesh.drawing is not None:
                self.canvas.mesh.cancel_drawing()
            self.canvas.set_tool(tool)
            self._sync_shape_preview()
        self._refresh_tool_options()
        self._show_hint()

    def _set_tool(self, tool: str) -> None:
        self.set_tool("select" if tool == "transform" else tool)

    def open_scene(self, scene_id: Optional[str]) -> None:
        if not scene_id or scene_id == self.scene_id:
            return
        doc = pj.load(scene_id)
        if doc is None:
            return
        self._close_scene()
        self.scene_id = scene_id
        self.document = StudioDocument(scene_id)
        self.controller = StudioController(self.document)
        self.document.setParent(self)
        self.controller.setParent(self)
        self.canvas = StudioCanvas(self.controller)
        self.canvas.on_mesh_options = self._refresh_mesh_bar
        self.canvas.snap = self.actions_["snap"].isChecked()
        self.canvas.rulers = self.actions_["rulers"].isChecked()
        self.canvas.onion = self.actions_["onion"].isChecked()
        self.canvas.set_tool(self.tool)
        self.canvas.cursor_moved.connect(self._show_cursor)
        self.canvas.cursor_left.connect(lambda: self.status_cursor.setText(""))
        self.canvas.zoom_changed.connect(self._show_zoom)
        self.canvas.context_menu.connect(self._canvas_menu)
        self.canvas.ruler_menu.connect(self._ruler_menu)
        self.canvas.mesh_menu.connect(self.mesh_actions.menu)
        self.canvas.status.connect(lambda text: self.statusBar().showMessage(text, 1500))
        self.hierarchy = HierarchyPanel(self.document)
        self.hierarchy.ora_requested.connect(self.library.new_ora)
        self.assets = AssetsPanel(self.document)
        self.inspector = InspectorPanel(self.controller, self.hotkey_manager)
        self.params = ParamsPanel(self.controller)
        self.timeline = TimelinePanel(self.controller)
        for button in (self.key_button, self.auto_key_button):
            self.timeline.key_tools.addWidget(button)
            button.show()
        self.curves = CurveEditor(self.controller)
        self.sequences = SequencesPanel(self.controller)
        self.graph = GraphPanel(self.controller)
        self.clip_bin = ClipBin(self.document)
        self.live_state = LiveState(self.controller)
        self.history = HistoryPanel(self.document)
        contents = {"images": self.assets, "layers": self.hierarchy, "inspector": self.inspector, "history": self.history,
                    "clips": self.clip_bin, "timeline": self.timeline, "curves": self.curves, "sequences": self.sequences,
                    "inputs": self.params, "graph": self.graph, "live": self.live_state,
                    "transition": self.graph.transition_timeline}
        for key, widget in contents.items():
            self.docks[key].set_content(widget)
        self._scene_widgets = [self.canvas, *contents.values()]
        self.viewer_stack.addWidget(self.canvas)
        self.viewer_stack.setCurrentWidget(self.canvas)
        self.document.saved.connect(self._on_saved)
        self.document.changed.connect(lambda *_: self._update_title())
        self.document.undo_stack.cleanChanged.connect(lambda *_: self._update_title())
        self.document.undo_stack.canUndoChanged.connect(lambda *_: self._refresh_undo_texts())
        self.document.undo_stack.canRedoChanged.connect(lambda *_: self._refresh_undo_texts())
        self.document.undo_stack.indexChanged.connect(lambda *_: self._refresh_undo_texts())
        self.document.selection_changed.connect(self._on_selection)
        self.document.selection_changed.connect(self._refresh_mesh_bar)
        self.document.selection_changed.connect(self._show_selection)
        self.document.selection_changed.connect(self._refresh_actions)
        self.document.changed.connect(lambda paths: self._refresh_mesh_bar()
                                      if any(len(p) >= 3 and p[0] == "nodes" and p[2] == "mesh" or len(p) <= 2 and p[:1] == ("nodes",) for p in paths) else None)
        self.controller.playhead_changed.connect(self.transport.refresh)
        self.controller.pending_changed.connect(self._show_pending)
        self.inspector.rig_requested.connect(lambda: self.show_page("rig"))
        self.graph.transition_opened.connect(self.open_transition_panel)
        self.controller.auto_key = self.actions_["auto_key"].isChecked()
        self.controller.loop = self.actions_["loop"].isChecked() or self.controller.loop
        self.actions_["loop"].setChecked(self.controller.loop)
        self.controller.playing_changed.connect(self.transport.refresh)
        self.scene_info.show_scene(scene_id, self.document.doc)
        self.library.refresh(scene_id)
        sm.update_settings({"studio-last-scene": scene_id})
        page, self.page = self.page, ""
        self.show_page(page)
        self._update_title()
        self._show_selection()
        self._refresh_undo_texts()
        QTimer.singleShot(0, self.canvas.fit)

    def _close_scene(self) -> None:
        if self.document is None:
            return
        self.controller._timer.stop()
        self.document.close()
        for button in (self.key_button, self.auto_key_button):
            button.setParent(None)
        for dock in self.docks.values():
            if dock.key not in ("library", "scene_info"):
                dock.set_content(None)
        for widget in self._scene_widgets:
            widget.setParent(None)
            widget.deleteLater()
        self._scene_widgets = []
        self.controller.deleteLater()
        self.document.deleteLater()
        self.document = None
        self.controller = None
        self.canvas = None
        self.scene_id = None
        self.viewer_stack.setCurrentWidget(self.no_scene)
        self._refresh_actions()
        self._notify_app()

    def _on_saved(self) -> None:
        self._update_title()
        if self.scene_id:
            self.library.refresh(self.scene_id)
            self.scene_info.show_scene(self.scene_id, self.document.doc)
        self._notify_app()

    def _library_changed(self) -> None:
        if self.scene_id and pj.load(self.scene_id) is None:
            self._close_scene()
            self.show_page("media")
        self._update_title()
        self._notify_app()

    def _notify_app(self) -> None:
        if self.state is not None:
            self.state.profiles_changed.emit()
        if self.hotkey_manager is not None:
            self.hotkey_manager.reload()

    def _scene_menu(self) -> None:
        menu = QMenu(self)
        self._fill_scene_menu(menu)
        menu.addSeparator()
        menu.addAction(self.actions_["page_media"])
        menus.popup(menu, self.scene_button.mapToGlobal(self.scene_button.rect().bottomLeft()))

    def _fill_scene_menu(self, menu: Optional[QMenu] = None) -> None:
        menu = menu or self.recent_menu
        menu.clear()
        scenes = pj.list_scenes()
        for scene in scenes:
            action = menu.addAction(scene["name"], lambda s=scene["id"]: self.open_scene(s))
            action.setCheckable(True)
            action.setChecked(scene["id"] == self.scene_id)
        if not scenes:
            menu.addAction(i18n.t("menu.no_scenes")).setEnabled(False)

    def _fill_from_profile_menu(self) -> None:
        menu = self.from_profile_menu
        menu.clear()
        simple = [p for p in sm.list_profiles() if p.get("images")]
        for profile in simple:
            sub = menu.addMenu(profile.get("name") or str(profile["id"]))
            sub.addAction(i18n.t("create.classic"), lambda p=profile: self.library._new_from_profile(p, "classic"))
            sub.addAction(i18n.t("create.bouncy"), lambda p=profile: self.library._new_from_profile(p, "bouncy"))
        if not simple:
            menu.addAction(i18n.t("menu.no_profiles")).setEnabled(False)

    def _fill_versions_menu(self) -> None:
        menu = self.versions_menu
        menu.clear()
        snapshots = pj.history(self.scene_id) if self.scene_id else []
        for path in snapshots[:20]:
            menu.addAction(version_label(path), lambda p=path: self._restore(p))
        if not snapshots:
            menu.addAction(i18n.t("studio.history_empty")).setEnabled(False)
        menu.addSeparator()
        menu.addAction(self.docks["history"].toggleViewAction())

    def _fill_add_layer_menu(self) -> None:
        menu = self.add_layer_menu
        menu.clear()
        assets = self.document.doc["assets"] if self.document else []
        for asset in assets:
            menu.addAction(icons.icon("image", theme.MUTED), asset["file"],
                           lambda a=asset["id"]: ops.add_node(self.document, a, parent=self.hierarchy._group_parent()))
        if not assets:
            menu.addAction(i18n.t("menu.no_images")).setEnabled(False)

    def _fill_lessons_menu(self) -> None:
        from app.ui.studio.lessons import LESSON_MODES, LESSONS, start_lesson

        self.lessons_menu.clear()
        for name in LESSONS:
            if LESSON_MODES.get(name, "avatar") == self.mode:
                self.lessons_menu.addAction(i18n.t(f"lesson.{name}_name"), lambda n=name: start_lesson(self, n))

    def _restore(self, path) -> None:
        import json

        if not dialogs.confirm(self, i18n.t("studio.restore_title"), i18n.t("studio.restore_text"), i18n.t("studio.restore")):
            return
        try:
            snapshot = pj.normalize(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return
        self.document.restore(snapshot)

    def _refresh_actions(self) -> None:
        x = self.actions_
        scene = self.document is not None
        editing = scene and self.page in EDIT_PAGES
        layer = editing and bool(self.document.selected_nodes())
        animate = scene and self.page == "animate"
        for name in ("export_scene", "save", "canvas_size", "select_all", "deselect", "zoom_in", "zoom_out", "zoom_fit", "zoom_100"):
            x[name].setEnabled(scene)
        for name in ("cut", "copy", "duplicate", "delete", "paste"):
            x[name].setEnabled(editing or self.page == "logic")
        for name in ("import_layers", "add_group"):
            x[name].setEnabled(editing)
        self.add_layer_menu.setEnabled(editing)
        for name in ("layer_up", "layer_down", "layer_top", "layer_bottom", "layer_hide", "layer_lock", "reset_transform"):
            x[name].setEnabled(layer)
        for name in ("key", "auto_key", "play", "to_start", "to_end", "prev_key", "next_key", "prev_frame", "next_frame",
                     "loop", "onion", "new_clip", "work_start", "work_end", "work_clear"):
            x[name].setEnabled(animate)
        for name in ("play_l", "stop_k", "back_j"):
            x[name].setEnabled(animate)
        for tool in TOOL_KEYS:
            x[f"tool_{tool}"].setEnabled(editing and (tool not in RIG_TOOLS or self.page == "rig"))
        rig = scene and self.page == "rig"
        for name in ("import_layers", "add_group", "layer_up", "layer_down", "layer_top", "layer_bottom", "layer_lock",
                     "reset_transform"):
            x[name].setEnabled(x[name].isEnabled() and rig)
        self.add_layer_menu.setEnabled(rig)
        self.versions_menu.setEnabled(scene)
        if layer:
            node = self.document.get(("nodes", self.document.selected("node")), {})
            x["layer_hide"].setText(i18n.t("menu.layer_show" if not node.get("visible", True) else "menu.layer_hide"))
            x["layer_lock"].setText(i18n.t("menu.layer_unlock" if node.get("locked") else "menu.layer_lock"))
        self._refresh_undo_texts()

    def _refresh_undo_texts(self) -> None:
        """Edit → Undo says what it undoes: "Undo: Avatar · Position X"."""
        stack = self.document.undo_stack if self.document else None
        undo, redo = self.actions_["undo"], self.actions_["redo"]
        undo.setEnabled(bool(stack and stack.canUndo()))
        redo.setEnabled(bool(stack and stack.canRedo()))
        undo.setText(i18n.t("menu.undo_named", name=stack.undoText()) if stack and stack.canUndo() else i18n.t("studio.undo"))
        redo.setText(i18n.t("menu.redo_named", name=stack.redoText()) if stack and stack.canRedo() else i18n.t("studio.redo"))
        for name in ("undo", "redo"):
            button = getattr(self, f"{name}_button", None)
            if button is not None:
                button.setToolTip(self.actions_[name].text() + f"  ({self.actions_[name].shortcut().toString()})")
                button.setIcon(icons.icon(name, theme.TEXT))

    def _focused_panel(self) -> str:
        widget = self.focusWidget()
        while widget is not None:
            if isinstance(widget, Dock):
                return widget.key
            if widget is self.canvas:
                return "viewer"
            widget = widget.parentWidget()
        return "viewer"

    def _edit(self, command: str) -> None:
        focus = self.focusWidget()
        if isinstance(focus, (QLineEdit, QAbstractSpinBox)):
            line = focus if isinstance(focus, QLineEdit) else focus.lineEdit()
            {"cut": line.cut, "copy": line.copy, "paste": line.paste, "select_all": line.selectAll,
             "delete": line.del_, "deselect": line.deselect}.get(command, lambda: None)()
            return
        if self.document is None:
            return
        panel = self._focused_panel()
        if panel in ("timeline", "curves") and self.page == "animate":
            view = self.timeline.view
            handlers = {"copy": view._copy, "paste": view._paste, "delete": view._delete, "select_all": view._select_all,
                        "cut": lambda: (view._copy(), view._delete()),
                        "deselect": lambda: self.document.select("keys", set(), focus=False)}
            handler = handlers.get(command)
            if handler is not None:
                handler()
            return
        if panel == "graph" and self.page == "logic":
            if command == "delete":
                self.graph.view.delete_selected()
            return
        if self.page not in EDIT_PAGES:
            return
        self._edit_layers(command)

    def _edit_layers(self, command: str, points: bool = True) -> None:
        doc = self.document
        mesh = self.canvas.mesh if self.canvas is not None else None
        if points and self.tool == "mesh" and mesh is not None and mesh.target() is not None:
            if command == "select_all":
                mesh.select_all()
                return
            if command == "deselect":
                mesh.clear()
                return
            if command == "delete":
                if mesh.selection and not mesh.delete_selected():
                    self.statusBar().showMessage(i18n.t("mesh.outline_min"), 3000)
                return
        ids = doc.selected_nodes()
        clipboard = QApplication.instance().property("studio_layers")
        if command == "copy" or (command == "cut" and self.page == "rig") and ids:
            if not ids:
                return
            QApplication.instance().setProperty("studio_layers", ops.copy_nodes(doc.doc, ids))
            self.statusBar().showMessage(i18n.t("studio.copied_layers", count=len(ids)), 2000)
            if command == "cut":
                ops.delete_nodes(doc, ids)
        elif command in ("paste", "duplicate", "delete", "cut") and self.page != "rig":
            self.statusBar().showMessage(i18n.t("studio.rig_only_layers"), 3000)
        elif command == "paste" and clipboard:
            ops.paste_nodes(doc, clipboard)
        elif command == "duplicate" and ids:
            ops.paste_nodes(doc, ops.copy_nodes(doc.doc, ids))
        elif command == "delete" and ids:
            ops.delete_nodes(doc, ids)
            self.statusBar().showMessage(i18n.t("studio.deleted_undo"), 2500)
        elif command == "select_all":
            doc.select_nodes([n["id"] for n in doc.doc["nodes"] if not n.get("locked")])
        elif command == "deselect":
            doc.select("node", None)

    def _layer_order(self, delta: int) -> None:
        node = self.document.selected("node") if self.document else None
        if node:
            ops.move_node_order(self.document, node, delta)

    def _layer_edge(self, top: bool) -> None:
        node = self.document.selected("node") if self.document else None
        if node:
            ops.move_node_to_edge(self.document, node, top)

    def _layer_toggle(self, field: str) -> None:
        if self.document is None:
            return
        ids = self.document.selected_nodes()
        if not ids:
            return
        first = self.document.get(("nodes", ids[0]), {})
        value = not first.get(field, field == "visible")
        with self.document.edit("edit layer"):
            for node_id in ids:
                self.document.set(("nodes", node_id, field), value)
        self._refresh_actions()

    def _reset_transform(self) -> None:
        """Rotation, scale and skew back to none; the position stays."""
        if self.controller is None:
            return
        values = {"rotation": 0.0, "scale_x": 1.0, "scale_y": 1.0, "skew": 0.0}
        with self.document.edit("reset transform"):
            for node_id in self.document.selected_nodes():
                self.controller.edit_props(node_id, values)

    def _clip_bin_action(self, name: str) -> None:
        if self.document is not None:
            getattr(self.clip_bin, name)()

    def _key_selected(self) -> None:
        if self.controller is None or self.page != "animate":
            return
        node = self.document.selected("node")
        if node is None:
            self.statusBar().showMessage(i18n.t("keys.pick_layer"), 3000)
            return
        if self.controller.clip() is None:
            self.statusBar().showMessage(i18n.t("keys.no_clip"), 3000)
            return
        pending = {prop for props in self.controller.pending.values() for prop in props}
        self.controller.key_pending()
        props = tuple(dict.fromkeys((*self.controller.TRANSFORM_PROPS, *pending)))
        self.controller.add_keys(node, props)
        self.statusBar().showMessage(i18n.t("keys.added"), 2000)

    def _set_auto_key(self, on: bool) -> None:
        if self.controller is not None:
            self.controller.auto_key = on
            self.inspector.rebuild()
            self.canvas.update()

    def _set_loop(self, on: bool) -> None:
        if self.controller is not None:
            self.controller.loop = on

    def _set_onion(self, on: bool) -> None:
        if self.canvas is not None:
            self.canvas.onion = on
            self.canvas.update()

    def _set_rulers(self, on: bool) -> None:
        sm.update_settings({"studio-rulers": on})
        if self.canvas is not None:
            self.canvas.rulers = on
            if self.canvas.auto_fit:
                self.canvas.fit()
            self.canvas.update()

    def _set_snap(self, on: bool) -> None:
        if self.canvas is not None:
            self.canvas.snap = on

    def _zoom(self, how: str) -> None:
        if self._focused_panel() == "graph" and how == "fit" and self.page == "logic":
            self.graph.view_fit()
            return
        if self.canvas is None:
            return
        if how == "in":
            self.canvas.zoom_step(1)
        elif how == "out":
            self.canvas.zoom_step(-1)
        elif how == "100":
            self.canvas.zoom_to(1.0)
        else:
            self.canvas.fit()

    def _transport(self, action: str) -> None:
        controller = self.controller
        focus = self.focusWidget()
        if controller is None or self.page != "animate" or (focus is not None and focus.inherits("QLineEdit")):
            return
        clip = controller.clip()
        end = float(clip["duration"]) if clip else 0.0
        frame = cliptime.frame_ms()
        if action == "play":
            controller.set_playing(True)
        elif action == "stop":
            controller.set_playing(False)
        elif action == "back":
            controller.set_playing(False)
            controller.set_playhead(max(0.0, controller.playhead - 100.0))
        elif action == "start":
            controller.set_playhead(0.0)
        elif action == "end":
            controller.set_playhead(end)
        elif action in ("prev", "next"):
            controller.set_playing(False)
            controller.set_playhead(controller.playhead + (frame if action == "next" else -frame))

    def _canvas_menu(self, position, node_id: Optional[str]) -> None:
        x = self.actions_
        menu = QMenu(self)
        if node_id is not None:
            node = self.document.get(("nodes", node_id), {})
            title = menu.addAction(node.get("name") or node_id)
            title.setEnabled(False)
            menu.addSeparator()
            self._fill_layer_menu(menu, node_id)
        else:
            menu.addAction(x["paste"])
            menu.addMenu(self.add_layer_menu)
            menu.addAction(x["import_layers"])
            menu.addSeparator()
            menu.addAction(x["select_all"])
            menu.addSeparator()
            menu.addAction(x["zoom_fit"])
            menu.addAction(x["zoom_100"])
            menu.addAction(x["canvas_size"])
        menus.popup(menu, position)

    def _ruler_menu(self, position) -> None:
        x = self.actions_
        menu = QMenu(self)
        for name in ("rulers", "snap", None, "zoom_fit", "zoom_100", "zoom_in", "zoom_out"):
            if name is None:
                menu.addSeparator()
            else:
                menu.addAction(x[name])
        menus.popup(menu, position)

    def _fill_layer_menu(self, menu: QMenu, node_id: str) -> None:
        x = self.actions_
        for name in ("cut", "copy", "paste", "duplicate", "delete"):
            if self.tool == "mesh":
                action = menu.addAction(x[name].icon(), x[name].text())
                action.triggered.connect(lambda _=False, n=name: self._edit_layers(n, points=False))
            else:
                menu.addAction(x[name])
        menu.addSeparator()
        for name in ("layer_up", "layer_down", "layer_top", "layer_bottom"):
            menu.addAction(x[name])
        menu.addSeparator()
        menu.addAction(x["layer_hide"])
        menu.addAction(x["layer_lock"])
        if self.page == "animate":
            menu.addSeparator()
            menu.addAction(x["key"])
        menu.addSeparator()
        menu.addAction(x["reset_transform"])
        if self.page == "rig":
            node = self.document.get(("nodes", node_id), {})
            if node.get("sprite") and self.tool != "mesh":
                menu.addSeparator()
                edit_mesh = menu.addAction(icons.icon("tool_mesh", theme.TEXT), i18n.t("mesh.edit_layer_mesh"))
                edit_mesh.triggered.connect(lambda: self.set_tool("mesh"))

    def _refresh_mesh_bar(self, force: bool = False) -> None:
        """The mesh tool's options. Rebuilt only when what it shows changes (not on
        every point dragged)."""
        from app.ui.studio.mesh_actions import DENSITIES, MODES
        from app.ui.widgets.common import Combo, clear_layout, number_field

        active = self.canvas is not None and self.tool == "mesh" and self.page in EDIT_PAGES
        node = self.mesh_actions.node() if active else None
        mesh = node.get("mesh") if node else None
        key = (active, node["id"] if node else None, bool(node and node.get("sprite")), bool(mesh),
               tuple(mesh["shapes"]) if mesh else (), self.mesh_actions.shape() if active else None,
               self.canvas.mesh_mode if active else None, self.canvas.mesh.drawing is not None if active else None,
               )
        if not force and key == self._mesh_bar_key:
            return
        self._mesh_bar_key = key
        layout = self.mesh_bar_layout
        clear_layout(layout)
        self.mesh_bar.setVisible(active)
        if not active:
            return
        actions = self.mesh_actions

        def label(text: str, style_name: str = "muted"):
            widget = ElidedLabel(text) if style_name == "faint" else muted(text, style_name)
            layout.addWidget(widget, 1 if style_name == "faint" else 0)
            return widget

        def button(icon: str, tip: str, slot, checked: Optional[bool] = None) -> QToolButton:
            widget = QToolButton()
            widget.setObjectName("option")
            widget.setIcon(icons.icon(icon, theme.MUTED, theme.ACCENT) if checked is not None else icons.icon(icon, theme.TEXT))
            widget.setToolTip(tip)
            if checked is not None:
                widget.setCheckable(True)
                widget.setChecked(checked)
            widget.clicked.connect(lambda _=False: slot())
            layout.addWidget(widget)
            return widget

        if node is None:
            label(i18n.t("mesh.pick_layer"), "faint")
            return
        if not node.get("sprite"):
            label(i18n.t("mesh.needs_image"), "faint")
            return
        if self.canvas.mesh.drawing is not None:
            label(i18n.t("mesh.draw_hint"), "faint")
            button("check", i18n.t("mesh.finish_outline") + " (Enter)", self.canvas.mesh.finish_drawing)
            button("undo", i18n.t("mesh.cancel_outline") + " (Esc)",
                   lambda: (self.canvas.mesh.cancel_drawing(), self._refresh_mesh_bar(force=True)))
            return
        if not mesh:
            enable = QPushButton(" " + i18n.t("studio.mesh_on"))
            enable.setObjectName("primary")
            enable.setIcon(icons.icon("grid", theme.ACCENT_INK))
            enable.clicked.connect(lambda: actions.toggle(True))
            layout.addWidget(enable)
            button("mesh_trace", i18n.t("mesh.trace_tip"), actions.trace)
            button("mesh_draw", i18n.t("mesh.draw_tip"), actions.draw)
            label(i18n.t("mesh.enable_hint"), "faint")
            return
        for mode in MODES:
            button(f"mesh_{mode}", i18n.t(f"mesh.mode_{mode}"), lambda m=mode: actions.set_mode(m), self.canvas.mesh_mode == mode)
        layout.addSpacing(6)
        target = Combo()
        target.setMinimumContentsLength(8)
        target.setToolTip(i18n.t("mesh.target_tip"))
        target.set_items([(i18n.t("mesh.base"), ""), *[(s, s) for s in mesh["shapes"]]], actions.shape() or "")
        target.currentIndexChanged.connect(lambda _: actions.set_target(target.currentData() or None))
        layout.addWidget(target)
        button("plus", i18n.t("studio.add_shape"), actions.add_shape)
        layout.addSpacing(6)
        if self.canvas.mesh_mode == "points":
            label(i18n.t("mesh.softness"))
            soft = number_field(0, 2000, 5)
            soft.setFixedWidth(84)
            soft.setSuffix(" px")
            soft.setValue(int(self.canvas.mesh.softness))
            soft.setToolTip(i18n.t("mesh.softness_tip"))
            soft.valueChanged.connect(lambda v: (setattr(self.canvas.mesh, "softness", float(v)), self.canvas.update()))
            layout.addWidget(soft)
            button("undo", i18n.t("mesh.reset_tip"), self.canvas.mesh.reset_selected)
        elif self.canvas.mesh_mode == "brush":
            label(i18n.t("mesh.brush"))
            brush = number_field(5, 2000, 5)
            brush.setFixedWidth(84)
            brush.setSuffix(" px")
            brush.setValue(int(self.canvas.brush))
            brush.valueChanged.connect(lambda v: (setattr(self.canvas, "brush", float(v)), self.canvas.update()))
            layout.addWidget(brush)
            button("undo", i18n.t("mesh.reset_all_tip"), lambda: actions.reset(False))
        else:
            density = Combo()
            density.setToolTip(i18n.t("mesh.density_tip"))
            density.set_items([(f"{n}×{n}", n) for n in DENSITIES], self.canvas.mesh_density)
            density.currentIndexChanged.connect(lambda _: actions.set_density(density.currentData()))
            layout.addWidget(density)
            button("grid", i18n.t("mesh.grid_tip"), actions.rebuild_grid)
            button("mesh_trace", i18n.t("mesh.trace_tip"), actions.trace)
            button("mesh_draw", i18n.t("mesh.draw_tip"), actions.draw)

    def _on_selection(self) -> None:
        self._sync_shape_preview()

    def _sync_shape_preview(self) -> None:
        """A shape being sculpted shows at full strength - only while it is sculpted
        (the mesh tool on Rig); everywhere else the scene shows as it really is."""
        if self.controller is None:
            return
        shape = self.mesh_actions.shape() if self.canvas is not None else None
        sculpting = self.page == "rig" and self.tool == "mesh" and shape is not None
        wanted = (self.document.selected("node"), shape) if sculpting else None
        if wanted != self.controller.preview_shape:
            self.controller.set_preview_shape(*(wanted or (None, None)))

    def _update_title(self) -> None:
        name = (self.document.doc.get("name") if self.document else None) or i18n.t("studio.no_scene_title")
        dirty = bool(self.document and self.document.dirty)
        where = "" if self.mode == "avatar" else f" — {i18n.t(f'{self.mode}.mode')}"
        self.setWindowTitle(f"{name}{' •' if dirty else ''}{where} — {i18n.t('studio.title')} ({i18n.t('beta.badge')}) · PNG Streamer")
        self.scene_button.setText(f"{name}  ▾")
        self.save_state.setText("" if self.document is None else
                                (i18n.t("studio.unsaved") if dirty else i18n.t("studio.saved")))
        self.save_state.setProperty("dirty", dirty)
        self.save_state.style().polish(self.save_state)
        self._menu_right.adjustSize()
        self.menuBar().setCornerWidget(self._menu_right, Qt.TopRightCorner)

    def _save_now(self) -> None:
        if self.document is None:
            return
        self.document.save()
        pj.make_snapshot(self.scene_id)
        if hasattr(self, "history"):
            self.history.refresh_versions()
        self.statusBar().showMessage(i18n.t("studio.saved_version"), 2500)

    def _canvas_size(self) -> None:
        if self.document is None:
            return
        from app.ui.studio.canvas_dialog import CanvasSizeDialog

        dialog = CanvasSizeDialog(self, self.document, self.controller)
        if dialog.exec():
            self.canvas.fit()

    def _show_shortcuts(self) -> None:
        from app.ui.studio.shortcuts_dialog import ShortcutsDialog

        ShortcutsDialog(self, self.actions_).exec()

    def _about(self) -> None:
        dialogs.confirm(self, i18n.t("studio.title"), i18n.t("menu.about_text"), "OK")

    def tour_targets(self, name: str) -> List[QWidget]:
        if self.mode != "avatar":
            editor = self.mode_editors.get(self.mode)
            return list(editor.tour_targets(name)) if hasattr(editor, "tour_targets") else []
        if name in self.docks:
            dock = self.docks[name]
            return [dock] if dock.isVisible() else []
        return {
            "page_bar": [self.page_bar],
            "menu": [self.menuBar()],
            "tools": [self.tool_strip],
            "viewer_tools": [self.viewer_tools],
            "viewer": [self.viewer_box],
            "transport": [self.transport],
            "status": [self.statusBar()],
            "top_save": [self.scene_button, self.save_state],
        }.get(name, [])

    def start_tour(self) -> None:
        from app.ui.studio.tour import TourOverlay, start_tour

        for running in self.findChildren(TourOverlay):
            if running.isVisible():
                running.close_tour()
        runner = getattr(self, "lesson_runner", None)
        if runner is not None:
            runner.stop()
        from app.ui.studio.tour import MODE_STEPS

        if self.mode != "avatar":
            mode = self.mode
            start_tour(self, lambda: sm.update_settings({f"studio-tour-{mode}-done": True}), MODE_STEPS[mode])
            return
        if self.scene_id is None:
            self._tutorial_scene()
        page = self.page
        start_tour(self, lambda: (sm.update_settings({"studio-tour-done": True}), self.show_page(page)))

    def _tutorial_scene(self) -> None:
        """Something to look at during the tour when the library is empty."""
        from app.modules import logic_manager as lm
        from app.studio import convert

        if pj.list_scenes():
            self.open_scene(pj.list_scenes()[0]["id"])
            return
        profile = next((p for p in sm.list_profiles() if lm.sorted_frames(p)), None)
        if profile is None:
            return
        scene = convert.create_from_simple(profile, "bouncy", i18n.t("tour.scene_name"))
        self.library.refresh(scene)
        self.open_scene(scene)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._pending_sizes:
            self._sizes_timer.start()
        if not sm.load_settings()["settings"].get("studio-tour-done") and not getattr(self, "_tour_offered", False):
            self._tour_offered = True
            QTimer.singleShot(400, self.start_tour)

    def _layout_state(self) -> Dict[str, str]:
        if self.isVisible() and self.mode == "avatar":
            self._workspaces[self.page] = self.saveState(LAYOUT_VERSION)
        return {"version": LAYOUT_VERSION, **{page: base64.b64encode(bytes(state)).decode("ascii")
                                               for page, state in self._workspaces.items()}}

    def _restore_layouts(self, stored) -> None:
        if not isinstance(stored, dict) or stored.get("version") != LAYOUT_VERSION:
            return
        for page in PAGES:
            value = stored.get(page)
            if isinstance(value, str):
                try:
                    self._workspaces[page] = QByteArray(base64.b64decode(value))
                except (ValueError, TypeError):
                    continue

    def closeEvent(self, event) -> None:
        global _WINDOW
        for editor in self.mode_editors.values():
            if hasattr(editor, "flush"):
                editor.flush()
        layouts = self._layout_state()
        self._close_scene()
        sm.update_settings({"studio-layout": layouts, "studio-page": self.page})
        self._refresh_timer.stop()
        if _WINDOW is self:
            _WINDOW = None
        self.deleteLater()
        super().closeEvent(event)
