"""What can be done with a layer's mesh, in one place: the mesh tool's options
bar, the layer's properties and the viewer's right-click menu all call these."""
from typing import Any, Dict, Optional

from PySide6.QtGui import QAction, QActionGroup, QImage
from PySide6.QtWidgets import QMenu

from app.studio import mesh as meshes, project as pj
from app.ui import i18n, icons, theme
from app.ui.studio import edit_ops as ops, menus
from app.ui.widgets import dialogs

MODES = ("points", "brush", "edit")
DENSITIES = (2, 3, 4, 6, 8, 10, 12)


class MeshActions:
    def __init__(self, window):
        self.window = window

    # --- context ------------------------------------------------------------------------
    @property
    def document(self):
        return self.window.document

    @property
    def canvas(self):
        return self.window.canvas

    def node(self) -> Optional[Dict[str, Any]]:
        if self.document is None:
            return None
        node_id = self.document.selected("node")
        return pj.find(self.document.doc["nodes"], node_id) if node_id else None

    def shape(self) -> Optional[str]:
        """The shape being edited, None for the base."""
        node = self.node()
        shape = self.document.selection.get("shape") if self.document else None
        return shape if node and node.get("mesh") and shape in node["mesh"]["shapes"] else None

    def _changed(self) -> None:
        self.window._refresh_mesh_bar(force=True)
        self.window._sync_shape_preview()
        if self.canvas is not None:
            self.canvas.update()

    # --- the mesh -------------------------------------------------------------------------
    def toggle(self, on: bool) -> None:
        node = self.node()
        if node is None:
            return
        ops.enable_mesh(self.document, node["id"], on)
        self.document.select("shape", None, focus=False)
        self._changed()

    def set_mode(self, mode: str) -> None:
        if self.canvas is None:
            return
        if self.canvas.mesh.drawing is not None and mode != "edit":
            self.canvas.mesh.cancel_drawing()
        self.canvas.mesh_mode = mode
        self.window.statusBar().showMessage(i18n.t(f"mesh.mode_{mode}"), 4000)
        self._changed()

    def set_density(self, density: int) -> None:
        if self.canvas is not None:
            self.canvas.mesh_density = int(density)

    def rebuild_grid(self, density: Optional[int] = None) -> None:
        node = self.node()
        if node is None or not node.get("sprite"):
            return
        density = int(density or self.canvas.mesh_density)
        self.set_density(density)
        ops.rebuild_mesh(self.document, node["id"], "grid", density)
        self._changed()

    def trace(self) -> bool:
        """A mesh around the visible part of the picture."""
        node = self.node()
        if node is None or not node.get("sprite") or self.canvas is None:
            return False
        image = self.canvas._image(node["sprite"])
        if image is None or image.isNull():
            return False
        import numpy as np

        rgba = image.convertToFormat(QImage.Format_RGBA8888)
        width, height = rgba.width(), rgba.height()
        data = np.frombuffer(rgba.constBits(), dtype=np.uint8, count=rgba.sizeInBytes())
        alpha = data.reshape(height, rgba.bytesPerLine())[:, :width * 4].reshape(height, width, 4)[:, :, 3]
        w, h = ops.image_size(self.document.doc, node["id"])
        scale = w / width if width else 1.0
        outline = meshes.trace_outline(alpha, margin=4.0 / scale, detail=2.5 / scale)
        if not outline:
            self.window.statusBar().showMessage(i18n.t("mesh.trace_empty"), 4000)
            return False
        outline = [(x * scale, y * h / height) for x, y in outline]
        ops.rebuild_mesh(self.document, node["id"], "outline", self.canvas.mesh_density, outline)
        self._changed()
        return True

    def draw(self) -> None:
        if self.canvas is None or self.node() is None:
            return
        self.canvas.mesh_mode = "edit"
        self.canvas.mesh.start_drawing()
        self.canvas.setFocus()
        self.window.statusBar().showMessage(i18n.t("mesh.draw_hint"), 8000)
        self._changed()

    # --- what is edited: the base or a shape ----------------------------------------------
    def set_target(self, shape: Optional[str]) -> None:
        self.document.select("shape", shape or None, focus=False)
        self._changed()

    def add_shape(self) -> Optional[str]:
        node = self.node()
        if node is None or not node.get("mesh"):
            return None
        name = dialogs.prompt_text(self.window, i18n.t("studio.shape_name"), i18n.t("mesh.new_shape_name"))
        if not name:
            return None
        created = ops.add_shape(self.document, node["id"], name)
        self.set_target(created)
        return created

    def rename_shape(self) -> None:
        node, shape = self.node(), self.shape()
        if node is None or shape is None:
            return
        name = dialogs.prompt_text(self.window, i18n.t("studio.shape_name"), shape)
        if name:
            self.set_target(ops.rename_shape(self.document, node["id"], shape, name))

    def delete_shape(self) -> None:
        node, shape = self.node(), self.shape()
        if node is None or shape is None:
            return
        ops.delete_shape(self.document, node["id"], shape)
        self.set_target(None)

    def apply_shape(self) -> None:
        node, shape = self.node(), self.shape()
        if node is None or shape is None:
            return
        ops.apply_shape(self.document, node["id"], shape)
        self.set_target(None)
        self.window.statusBar().showMessage(i18n.t("mesh.applied", name=shape), 4000)

    def reset(self, selected_only: bool = False) -> None:
        node = self.node()
        if node is None or not node.get("mesh"):
            return
        indices = sorted(self.canvas.mesh.selection) if selected_only and self.canvas else None
        ops.reset_deformation(self.document, node["id"], self.shape(), indices)

    # --- the right-click menu over the viewer ---------------------------------------------------
    def menu(self, position, hit_and_point) -> None:
        (kind, data), point = hit_and_point
        window, editor = self.window, self.canvas.mesh
        menu = QMenu(window)

        def add(text: str, slot, icon: Optional[str] = None, shortcut: str = "", enabled: bool = True,
                target: Optional[QMenu] = None) -> QAction:
            action = (target or menu).addAction(text)
            if icon:
                action.setIcon(icons.icon(icon, theme.TEXT))
            if shortcut:
                action.setShortcut(shortcut)
            action.setEnabled(enabled)
            action.triggered.connect(lambda _=False: slot())
            return action

        if kind == "drawing":
            count = len(editor.drawing or [])
            add(i18n.t("mesh.finish_outline"), editor.finish_drawing, "check", "Enter", count >= 3)
            add(i18n.t("mesh.undo_outline_point"), editor.undo_draw_point, "undo", "Backspace", count > 0)
            add(i18n.t("mesh.cancel_outline"), editor.cancel_drawing, None, "Esc")
            menus.popup(menu, position)
            return

        node = self.node()
        mesh = node.get("mesh") if node else None
        title = menu.addAction(node.get("name") or node["id"] if node else "")
        title.setEnabled(False)
        menu.addSeparator()
        if not mesh:
            add(i18n.t("studio.mesh_on"), lambda: self.toggle(True), "grid")
            add(i18n.t("mesh.trace"), self.trace, "mesh_trace")
            add(i18n.t("mesh.draw"), self.draw, "mesh_draw")
        else:
            selected = len(editor.selection)
            if kind == "point" or (selected and kind in ("inside",)):
                header = menu.addAction(i18n.t("mesh.points_selected", count=max(selected, 1)))
                header.setEnabled(False)
                add(i18n.t("mesh.reset_points"), lambda: self.reset(True), "undo")
                add(i18n.t("mesh.delete_points"), self._delete_points, "trash", "Del")
            elif kind == "edge":
                add(i18n.t("mesh.split_edge"), lambda: editor.split_edge_at(data), "plus")
                add(i18n.t("mesh.select_edge"), lambda: self._select(set(data[:2])))
            else:
                add(i18n.t("mesh.add_point"), lambda: editor.add_point_at(point), "plus")
            menu.addSeparator()
            add(i18n.t("menu.select_all"), editor.select_all, None, "Ctrl+A")
            add(i18n.t("menu.deselect"), editor.clear, None, "Esc", bool(selected))
            menu.addSeparator()
            modes = menu.addMenu(i18n.t("mesh.mode"))
            group = QActionGroup(modes)
            for mode in MODES:
                action = add(i18n.t(f"mesh.mode_{mode}_name"), lambda m=mode: self.set_mode(m), f"mesh_{mode}", target=modes)
                action.setCheckable(True)
                action.setChecked(self.canvas.mesh_mode == mode)
                group.addAction(action)
            targets = menu.addMenu(i18n.t("mesh.target"))
            group = QActionGroup(targets)
            for shape in [None, *mesh["shapes"]]:
                action = add(shape or i18n.t("mesh.base"), lambda s=shape: self.set_target(s), target=targets)
                action.setCheckable(True)
                action.setChecked(self.shape() == shape)
                group.addAction(action)
            targets.addSeparator()
            add(i18n.t("studio.add_shape") + "…", self.add_shape, "plus", target=targets)
            shape = self.shape()
            if shape:
                add(i18n.t("mesh.rename_shape") + "…", self.rename_shape, "edit")
                add(i18n.t("mesh.apply_shape"), self.apply_shape, "check")
                add(i18n.t("mesh.delete_shape"), self.delete_shape, "trash")
            add(i18n.t("mesh.reset_all_base") if not shape else i18n.t("mesh.reset_all_shape", name=shape),
                lambda: self.reset(False), "undo")
            menu.addSeparator()
            rebuild = menu.addMenu(i18n.t("mesh.rebuild"))
            for density in DENSITIES:
                add(i18n.t("mesh.grid_n", n=density), lambda d=density: self.rebuild_grid(d), target=rebuild)
            rebuild.addSeparator()
            add(i18n.t("mesh.trace"), self.trace, "mesh_trace", target=rebuild)
            add(i18n.t("mesh.draw"), self.draw, "mesh_draw", target=rebuild)
            add(i18n.t("studio.mesh_off"), lambda: self.toggle(False), "trash")
        if node is not None:
            menu.addSeparator()
            layer = menu.addMenu(i18n.t("mesh.layer_menu"))
            window._fill_layer_menu(layer, node["id"])
        menus.popup(menu, position)

    def _delete_points(self) -> None:
        if not self.canvas.mesh.delete_selected():
            self.window.statusBar().showMessage(i18n.t("mesh.outline_min"), 4000)

    def _select(self, indices) -> None:
        self.canvas.mesh.selection = set(indices)
        self.canvas.update()
