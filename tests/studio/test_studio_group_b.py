"""Group B of the Studio rework: the editor frame — menus, tools, status bar,
docks and workspaces, history, context menus."""
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QContextMenuEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from app.modules import storage_manager as sm
from app.ui import i18n
from conftest import open_scene, pump


def _point(window, fx=0.6, fy=0.75):
    canvas = window.canvas
    doc = window.document.doc
    p = canvas.to_widget(doc["canvas"]["w"] * fx, doc["canvas"]["h"] * fy)
    return QPoint(int(p.x()), int(p.y()))


def _drag(widget, start, end, modifiers=Qt.NoModifier):
    QTest.mousePress(widget, Qt.LeftButton, modifiers, start)
    QTest.mouseMove(widget, (start + end) / 2)
    QTest.mouseMove(widget, end)
    QTest.mouseRelease(widget, Qt.LeftButton, modifiers, end)


# --- B7: the menu bar ---------------------------------------------------------------------------
def test_menu_bar_has_the_editor_menus_with_translated_commands(application, qt_app):
    from app.ui.studio.window import DOCKS, TOOL_KEYS

    window = open_scene(application, qt_app)
    titles = [a.text() for a in window.menuBar().actions()]
    for key in ("menu.file", "menu.edit", "menu.layer", "menu.animation", "menu.view", "menu.window", "menu.help"):
        assert i18n.t(key) in titles
    for name, action in window.actions_.items():
        assert action.text() and "." not in action.text().split(" ")[0], (name, action.text())
    for tool in TOOL_KEYS:
        assert i18n.t(f"tool.{tool}") != f"tool.{tool}" and i18n.t(f"tool.{tool}_hint") != f"tool.{tool}_hint"
    window_menu = [a.text() for a in window.window_menu.actions()]
    for key in DOCKS:
        assert i18n.t(DOCKS[key]) in window_menu


# --- B8: tools ---------------------------------------------------------------------------------
def test_tools_rotate_scale_pivot_hand_zoom(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    doc = window.document
    doc.select("node", "avatar")
    pump(qt_app)
    canvas = window.canvas
    canvas.fit()

    QTest.keyClick(canvas, Qt.Key_R)
    assert window.tool == "rotate" and canvas.tool == "rotate" and window.actions_["tool_rotate"].isChecked()
    _drag(canvas, _point(window, 0.9, 0.3), _point(window, 0.6, 0.1))
    assert abs(doc.get(("nodes", "avatar", "rotation"))) > 1, "a drag anywhere rotates"

    window.set_tool("scale")
    sx = window.controller.current_value("avatar", "scale_x")
    _drag(canvas, _point(window, 0.9, 0.3), _point(window, 1.1, 0.1))
    assert window.controller.current_value("avatar", "scale_x") != sx

    window.set_tool("pivot")
    pivot = list(doc.get(("nodes", "avatar", "pivot")))
    _drag(canvas, _point(window, 0.6, 0.9), _point(window, 0.5, 0.5))
    assert list(doc.get(("nodes", "avatar", "pivot"))) != pivot

    window.set_tool("hand")
    x = doc.get(("nodes", "avatar", "x"))
    offset = QPointF(canvas.offset)
    _drag(canvas, _point(window, 0.6, 0.7), _point(window, 0.4, 0.5))
    assert canvas.offset != offset and doc.get(("nodes", "avatar", "x")) == x, "the hand moves the view only"

    window.set_tool("zoom")
    canvas.fit()
    zoom = canvas.zoom
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, _point(window))
    assert abs(canvas.zoom - zoom * 1.5) < 0.01, "a click zooms in"
    zoom = canvas.zoom
    QTest.qWait(600)  # not a double click
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.AltModifier, _point(window))
    assert abs(canvas.zoom - zoom / 1.5) < 0.01, "Alt+click zooms out"

    window.show_page("test")
    assert not window.tool_strip.isVisible() and not window.viewer_tools.isVisible()
    assert not window.actions_["tool_rotate"].isEnabled()


# --- B9: the status bar ------------------------------------------------------------------------
def test_status_bar_shows_cursor_selection_and_zoom(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    canvas = window.canvas
    pump(qt_app)
    point = QPointF(_point(window, 0.5, 0.5))
    qt_app.sendEvent(canvas, QMouseEvent(QEvent.MouseMove, point, canvas.mapToGlobal(point), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    assert "X" in window.status_cursor.text() and "Y" in window.status_cursor.text()
    window.document.select("node", "avatar")
    assert window.document.get(("nodes", "avatar", "name")) in window.status_selection.text()
    window.document.select("node", None)
    assert window.status_selection.text() == i18n.t("status.nothing")
    window.zoom_box.setEditText("200")
    window._zoom_typed()
    assert abs(canvas.zoom - 2.0) < 1e-6
    canvas.zoom_to(0.5)
    assert window.zoom_box.currentText() == "50%"
    assert window.status_hint.text() == i18n.t("tool.select_hint")
    # hints of panels are status tips now, not text inside the panels
    assert window.timeline.view.statusTip() and window.graph.view.statusTip()


# --- B10: docks and workspaces -------------------------------------------------------------------
def test_docks_close_reopen_and_each_workspace_remembers_its_layout(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    pump(qt_app)
    history = window.docks["history"]
    assert window.docks["layers"].isVisible() and window.docks["inspector"].isVisible()
    history.close()
    pump(qt_app)
    assert not history.isVisible()
    window.show_page("animate")
    pump(qt_app)
    assert window.docks["timeline"].isVisible() and window.docks["clips"].isVisible()
    window.show_page("rig")
    pump(qt_app)
    assert not history.isVisible(), "Rig kept its own layout"
    history.toggleViewAction().trigger()
    pump(qt_app)
    assert history.isVisible(), "the Window menu brings a panel back"
    history.close()
    window.reset_workspace()
    pump(qt_app)
    assert window.docks["inspector"].isVisible() and window.docks["layers"].isVisible()

    # layouts survive closing the Studio
    window.docks["images"].close()
    pump(qt_app)
    window.close()
    pump(qt_app)
    stored = sm.load_settings()["settings"]["studio-layout"]
    assert stored["version"] and "rig" in stored
    window = open_scene(application, qt_app, scene=window.scene_id if hasattr(window, "scene_id") and window.scene_id else None)
    window.show_page("rig")
    pump(qt_app)
    assert not window.docks["images"].isVisible()


def test_tabbed_docks_show_tabs_instead_of_title_bars(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    pump(qt_app, 10)
    window._refresh_dock_titles()
    inspector, history, layers = window.docks["inspector"], window.docks["history"], window.docks["layers"]
    assert inspector.titleBarWidget() is not inspector.title, "tabbed: the tab is the header"
    assert history.titleBarWidget() is not history.title
    assert layers.titleBarWidget() is layers.title, "alone: a title bar"


# --- B11: history ------------------------------------------------------------------------------------
def test_history_lists_readable_steps_and_versions(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    doc = window.document
    doc.select("node", "avatar")
    window.controller.edit_props("avatar", {"x": 40.0})
    name = doc.get(("nodes", "avatar", "name"))
    label = doc.undo_stack.text(doc.undo_stack.count() - 1)
    assert label == f"{name} · {i18n.t('studio.position')}", label
    window._refresh_undo_texts()
    assert window.actions_["undo"].text() == i18n.t("menu.undo_named", name=label)
    window.history.view.setCurrentIndex(window.history.view.model().index(0, 0))
    assert doc.get(("nodes", "avatar", "x")) != 40.0, "clicking the first row goes back"
    window._save_now()
    assert window.history.versions.count() >= 1


# --- B12: context menus and the Edit menu -----------------------------------------------------------
def _capture_menus(monkeypatch):
    from app.ui.studio import menus

    shown = []

    def fake_popup(menu, position):
        shown.append([a.text() for a in menu.actions() if not a.isSeparator()])

    monkeypatch.setattr(menus, "popup", fake_popup)
    return shown


def test_context_menus_on_viewer_inputs_and_curves(application, qt_app, monkeypatch):
    shown = _capture_menus(monkeypatch)
    window = open_scene(application, qt_app)
    window.show_page("rig")
    pump(qt_app)
    canvas = window.canvas
    point = _point(window)
    qt_app.sendEvent(canvas, QContextMenuEvent(QContextMenuEvent.Mouse, point, canvas.mapToGlobal(point)))
    assert shown and i18n.t("menu.copy") in shown[-1] and i18n.t("menu.layer_top") in shown[-1]
    assert window.document.selected("node") == "avatar", "right click selects the layer under the cursor"
    empty = QPoint(24, 24)  # just inside the rulers: the empty viewer
    qt_app.sendEvent(canvas, QContextMenuEvent(QContextMenuEvent.Mouse, empty, canvas.mapToGlobal(empty)))
    assert i18n.t("menu.paste") in shown[-1] and i18n.t("studio.fit") in shown[-1]

    window.show_page("logic")
    pump(qt_app)
    row = window.params.rows["voice_start"]
    qt_app.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), row.mapToGlobal(QPoint(5, 5))))
    assert i18n.t("studio.fire") in shown[-1] and i18n.t("studio.delete") in shown[-1]


def test_edit_menu_acts_on_the_focused_panel(application, qt_app):
    from app.studio import project as pj

    window = open_scene(application, qt_app)
    window.show_page("rig")
    doc = window.document
    doc.select("node", "avatar")
    window.canvas.setFocus()
    window.actions_["duplicate"].trigger()
    assert len(doc.doc["nodes"]) == 2, "Ctrl+D on the viewer duplicates the layer"
    window.actions_["delete"].trigger()
    assert len(doc.doc["nodes"]) == 1

    # typing in a field: the Edit menu works on the text, not on layers
    field = QLineEdit("hello")
    window.statusBar().addWidget(field)
    field.selectAll()
    window.focusWidget = lambda: field  # offscreen windows are never active, so focus by hand
    window.actions_["delete"].trigger()
    assert field.text() == "" and len(doc.doc["nodes"]) == 1

    # the timeline: Delete removes the selected keys
    window.show_page("animate")
    doc.select("clip", "hop", focus=False)
    pump(qt_app)
    clip = pj.find(doc.doc["clips"], "hop")
    track = clip["tracks"][0]
    key = track["keys"][0]
    doc.select("keys", {(track["node"], track["prop"], key["t"])})
    window.focusWidget = lambda: window.timeline.view
    pump(qt_app)
    before = sum(len(t["keys"]) for t in clip["tracks"])
    window.actions_["delete"].trigger()
    clip = pj.find(doc.doc["clips"], "hop")
    assert sum(len(t["keys"]) for t in clip["tracks"]) == before - 1


def test_layer_menu_order_visibility_and_reset(application, qt_app):
    from app.ui.studio import edit_ops as ops

    window = open_scene(application, qt_app)
    window.show_page("rig")
    doc = window.document
    asset = doc.doc["assets"][0]["id"]
    second = ops.add_node(doc, asset)
    doc.select("node", "avatar")
    window.actions_["layer_top"].trigger()
    assert [n["id"] for n in doc.doc["nodes"]][-1] == "avatar"
    window.actions_["layer_bottom"].trigger()
    assert [n["id"] for n in doc.doc["nodes"]][0] == "avatar"
    window.actions_["layer_hide"].trigger()
    assert doc.get(("nodes", "avatar", "visible")) is False
    assert window.actions_["layer_hide"].text() == i18n.t("menu.layer_show")
    window.controller.edit_props("avatar", {"rotation": 20.0, "scale_x": 2.0})
    window.actions_["reset_transform"].trigger()
    assert window.controller.current_value("avatar", "rotation") == 0.0
    assert window.controller.current_value("avatar", "scale_x") == 1.0
    assert second


def test_shortcuts_window_lists_every_tool_key(application, qt_app):
    from PySide6.QtWidgets import QLabel

    from app.ui.studio.shortcuts_dialog import ShortcutsDialog
    from app.ui.studio.window import TOOL_KEYS

    window = open_scene(application, qt_app)
    dialog = ShortcutsDialog(window, window.actions_)
    texts = {label.text() for label in dialog.findChildren(QLabel)}
    for key in TOOL_KEYS.values():
        assert key in texts
    dialog.close()


def test_tool_changes_never_move_the_layout(application, qt_app):
    """Switching tools must not resize the options bar or the viewer."""
    window = open_scene(application, qt_app)
    for page in ("rig", "animate"):
        window.show_page(page)
        window.document.select("node", "avatar")
        pump(qt_app)
        sizes = set()
        for tool in ("select", "rotate", "scale", "pivot", "mesh", "hand", "zoom"):
            window.set_tool(tool)
            pump(qt_app)
            sizes.add((window.viewer_tools.height(), window.viewer_box.size().toTuple(), window.canvas.size().toTuple()))
        assert len(sizes) == 1, (page, sizes)


def test_key_buttons_are_icons_by_the_timeline(application, qt_app):
    from PySide6.QtWidgets import QToolButton

    window = open_scene(application, qt_app)
    window.show_page("animate")
    pump(qt_app)
    for button in (window.key_button, window.auto_key_button):
        assert window.timeline.isAncestorOf(button), "keying sits by the timeline"
        assert button.toolButtonStyle() == Qt.ToolButtonIconOnly
        assert "(" in button.toolTip(), "name and shortcut on hover"
    assert not window.viewer_tools.isAncestorOf(window.key_button)
    for button in window.viewer_tools.findChildren(QToolButton):
        if button.isVisible() and button.toolButtonStyle() != Qt.ToolButtonTextOnly:
            assert button.toolButtonStyle() == Qt.ToolButtonIconOnly


def test_studio_switches_language_completely(application, qt_app):
    """A language change rebuilds the Studio in the new language, on the same scene and page."""
    from PySide6.QtCore import QCoreApplication, QEvent

    from app.ui.studio import window as studio
    from language_check import data_names, stale_texts

    window = open_scene(application, qt_app)
    scene = window.scene_id
    for page in ("media", "rig", "logic", "test", "animate"):
        window.show_page(page)
        pump(qt_app)
    window.set_tool("rotate")
    application.state.set_language("de")
    for _ in range(5):
        qt_app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    again = studio.current_window()
    assert again is not None and again.scene_id == scene and again.page == "animate" and again.tool == "rotate"
    for page in ("media", "rig", "logic", "test", "animate"):
        again.show_page(page)
        pump(qt_app)
    assert not stale_texts([again], "ru", "de", ignore=data_names(again.document.doc))
    application.state.set_language("ru")
