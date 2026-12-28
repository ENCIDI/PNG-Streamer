"""Edit, layer, key and view actions of the Studio window."""
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit
from app.modules import storage_manager as sm
from app.ui import i18n
from app.ui.studio import cliptime, edit_ops as ops
from app.ui.studio.window_parts import Dock, EDIT_PAGES


class LayerActionsMixin:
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
