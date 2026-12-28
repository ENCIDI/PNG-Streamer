"""The Studio window's central area, options bar, mode switch and status bar."""
from typing import Dict
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from app.ui import i18n, icons, theme
from app.ui.widgets import dialogs
from app.ui.widgets.common import ElidedLabel, muted
from app.ui.studio.window_parts import (
    ALL_MODES,
    EDIT_PAGES,
    MODE_ICONS,
    OPTIONS_BAR_H,
    OPTION_SIZE,
    PAGES,
    PAGE_ICONS,
    TOOL_KEYS,
    Transport,
    ZOOM_PRESETS,
    _tool_tip,
)


class ChromeMixin:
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
