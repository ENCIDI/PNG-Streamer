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
from typing import Dict, List, Optional

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMainWindow, QTabWidget, QWidget

from app.modules import storage_manager as sm
from app.studio import project as pj
from app.ui.main_window import app_icon
from app.ui.studio import cliptime, style, tool_icons
from app.ui.studio.canvas import StudioCanvas
from app.ui.studio.controller import StudioController
from app.ui.studio.document import StudioDocument
from app.ui.studio.library import SceneInfo, SceneLibrary
from app.ui.studio.window_chrome import ChromeMixin
from app.ui.studio.window_layers import LayerActionsMixin
from app.ui.studio.window_menus import MenusMixin
from app.ui.studio.window_mesh import MeshBarMixin
from app.ui.studio.window_scenes import ScenesMixin
from app.ui.studio.window_workspace import WorkspaceMixin
from app.ui.studio.window_parts import (
    ALL_MODES,
    AVATAR_MENUS,
    DOCKS,
    Dock,
    EDIT_PAGES,
    LAYOUT_VERSION,
    MODES,
    MODE_EDITORS,
    MODE_ICONS,
    OPTIONS_BAR_H,
    OPTION_SIZE,
    PAGES,
    PAGE_ICONS,
    PAGE_MODES,
    RIG_TOOLS,
    TOOL_KEYS,
    Transport,
    WORKSPACES,
    ZOOM_PRESETS,
    nav_button,
)


class _Holder:
    window: Optional["StudioWindow"] = None


_HOLDER = _Holder()


def current() -> Optional["StudioWindow"]:
    return _HOLDER.window


def close_current() -> None:
    window = current()
    if window is not None:
        window.close()


def current_window() -> Optional["StudioWindow"]:
    return current()


def close_all() -> None:
    close_current()


def open_studio(avatar_id: Optional[str] = None, state=None, hotkey_manager=None, parent: Optional[QWidget] = None) -> "StudioWindow":
    """Show the Studio (one per app); with a scene id, open that scene for editing."""
    window = current()
    if window is None:
        window = _HOLDER.window = StudioWindow(state, hotkey_manager)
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
    window = current()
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


class StudioWindow(MenusMixin, ChromeMixin, WorkspaceMixin, ScenesMixin, LayerActionsMixin, MeshBarMixin, QMainWindow):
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

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._pending_sizes:
            self._sizes_timer.start()
        if not sm.load_settings()["settings"].get("studio-tour-done") and not getattr(self, "_tour_offered", False):
            self._tour_offered = True
            QTimer.singleShot(400, self.start_tour)

    def closeEvent(self, event) -> None:
        for editor in self.mode_editors.values():
            if hasattr(editor, "flush"):
                editor.flush()
        layouts = self._layout_state()
        self._close_scene()
        sm.update_settings({"studio-layout": layouts, "studio-page": self.page})
        self._refresh_timer.stop()
        if current() is self:
            _HOLDER.window = None
        self.deleteLater()
        super().closeEvent(event)
