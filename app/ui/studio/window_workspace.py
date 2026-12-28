"""Modes, pages, tools and the dock layouts of the Studio window."""
import base64
from typing import Dict, List, Optional
from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtWidgets import QWidget
from app.modules import storage_manager as sm
from app.ui import i18n
from app.ui.studio.canvas import EDIT_TOOLS
from app.ui.studio.window_parts import (
    ALL_MODES,
    AVATAR_MENUS,
    Dock,
    EDIT_PAGES,
    LAYOUT_VERSION,
    MODE_EDITORS,
    PAGES,
    PAGE_MODES,
    RIG_TOOLS,
    WORKSPACES,
    _AREAS,
    _AREA_SIZE,
)


class WorkspaceMixin:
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
