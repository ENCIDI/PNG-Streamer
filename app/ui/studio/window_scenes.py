"""Opening, closing and saving scenes in the Studio window."""
from typing import Optional
from PySide6.QtCore import QTimer
from app.modules import storage_manager as sm
from app.studio import project as pj
from app.ui import i18n
from app.ui.studio.canvas import StudioCanvas
from app.ui.studio.clip_bin import ClipBin
from app.ui.studio.controller import StudioController
from app.ui.studio.document import StudioDocument
from app.ui.studio.graph import GraphPanel
from app.ui.studio.hierarchy import AssetsPanel, HierarchyPanel
from app.ui.studio.history_panel import HistoryPanel
from app.ui.studio.inspector import InspectorPanel
from app.ui.studio.live_state import LiveState
from app.ui.studio.params_panel import ParamsPanel
from app.ui.studio.sequences import SequencesPanel
from app.ui.studio.timeline import CurveEditor, TimelinePanel
from app.ui.widgets import dialogs


class ScenesMixin:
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

    def _restore(self, path) -> None:
        import json

        if not dialogs.confirm(self, i18n.t("studio.restore_title"), i18n.t("studio.restore_text"), i18n.t("studio.restore")):
            return
        try:
            snapshot = pj.normalize(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return
        self.document.restore(snapshot)

    def _save_now(self) -> None:
        if self.document is None:
            return
        self.document.save()
        pj.make_snapshot(self.scene_id)
        if hasattr(self, "history"):
            self.history.refresh_versions()
        self.statusBar().showMessage(i18n.t("studio.saved_version"), 2500)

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
