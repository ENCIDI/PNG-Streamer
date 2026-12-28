"""The mesh bar and the selection hooks of the Studio window."""
from typing import Optional
from PySide6.QtWidgets import QPushButton, QToolButton
from app.ui import i18n, icons, theme
from app.ui.widgets.common import ElidedLabel, muted
from app.ui.studio.window_parts import EDIT_PAGES


class MeshBarMixin:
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
