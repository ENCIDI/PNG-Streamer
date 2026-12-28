"""The Studio window's actions, menus and context menus."""
from typing import Callable, Optional
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QActionGroup, QFont, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QMenuBar, QPushButton, QToolButton, QWidget
from app.modules import storage_manager as sm
from app.studio import project as pj
from app.ui import i18n, icons, theme
from app.ui.main_window import app_icon
from app.ui.studio import menus
from app.ui.studio import edit_ops as ops
from app.ui.studio.history_panel import version_label
from app.ui.studio.window_parts import ALL_MODES, DOCKS, EDIT_PAGES, MODE_ICONS, PAGES, PAGE_ICONS, RIG_TOOLS, TOOL_KEYS


class MenusMixin:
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
