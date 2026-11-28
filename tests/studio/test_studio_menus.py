"""Every spot the user can right-click in the Studio has a menu that fits it."""
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF
from PySide6.QtGui import QContextMenuEvent

from app.ui import i18n
from app.ui.studio import menus
from conftest import open_scene, pump


@pytest.fixture
def shown(monkeypatch):
    menus_shown = []
    monkeypatch.setattr(menus, "popup", lambda menu, position: menus_shown.append(menu))
    return menus_shown


def texts(menu):
    return [a.text() for a in menu.actions() if a.text()]


def _timeline(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("animate")
    window.document.select("clip", "hop", focus=False)
    window.document.select("node", "avatar")
    pump(qt_app)
    return window, window.timeline.view


def test_timeline_menus(application, qt_app, shown):
    from app.ui.studio.timeline import MARKERS_H, NAMES_W, RULER_H

    window, view = _timeline(application, qt_app)
    clip = window.controller.clip()
    # the ruler: playhead, work area, clip length, view
    view._context(QPointF(view.x_of(200), 5), QPoint())
    assert i18n.t("timeline.work_start_here") in texts(shown[-1])
    menus.find(shown[-1], i18n.t("timeline.work_start_here")).trigger()
    assert window.controller.work_area and window.controller.work_area[0] == pytest.approx(200, abs=40)
    # the markers row: a marker can be added
    view._context(QPointF(view.x_of(300), RULER_H + MARKERS_H / 2), QPoint())
    assert texts(shown[-1]) == [i18n.t("timeline.add_marker_here")]
    # a layer's header: key all, fold, add a track
    view._context(QPointF(20, view.row_y(0) + 6), QPoint())
    assert i18n.t("timeline.key_layer") in texts(shown[-1]) and i18n.t("studio.add_track") in texts(shown[-1])
    menus.find(shown[-1], i18n.t("timeline.fold_all")).trigger()
    assert view.lines() and all(line["kind"] == "group" for line in view.lines())
    view.folded = set()
    # a property row's name
    view._context(QPointF(20, view.row_y(1) + 6), QPoint())
    assert i18n.t("studio.delete_track") in texts(shown[-1])
    # a key: ease, cut / copy / paste, delete
    track = clip["tracks"][0]
    row = next(i for i, line in enumerate(view.lines()) if line["kind"] == "track" and line["track"] is track)
    view._context(QPointF(view.x_of(track["keys"][0]["t"]), view.row_y(row) + 6), QPoint())
    entries = texts(shown[-1])
    assert i18n.t("studio.ease") in entries and i18n.t("studio.copy") in entries and i18n.t("studio.delete") in entries
    # below the rows: paste, select all, add a track, view
    view._context(QPointF(NAMES_W + 50, view.height() - 3), QPoint())
    assert i18n.t("menu.select_all") in texts(shown[-1]) and i18n.t("timeline.fit") in texts(shown[-1])
    window.close()


def test_curve_menu_sets_the_ease(application, qt_app, shown):
    window, view = _timeline(application, qt_app)
    clip = window.controller.clip()
    track = clip["tracks"][0]
    window.document.select("keys", {(track["node"], track["prop"], track["keys"][0]["t"])})
    canvas = window.curves.canvas
    canvas.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), QPoint(5, 5)))
    menus.find(shown[-1], i18n.t("keys.ease_hold")).trigger()
    assert window.document.get(("clips", clip["id"], "tracks", 0, "keys", 0, "ease")) == "hold"
    window.close()


def test_layers_and_images_menus(application, qt_app, shown):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    tree = window.hierarchy.tree
    item = tree.topLevelItem(0)
    point = tree.visualItemRect(item).center()
    window.hierarchy._menu(point)
    entries = texts(shown[-1])
    assert i18n.t("studio.rename") in entries and window.actions_["duplicate"].text() in entries
    assert window.actions_["layer_up"].text() in entries, "the same layer menu as on the viewer"
    window.hierarchy._menu(QPoint(5, tree.viewport().height() - 3))
    assert window.actions_["import_layers"].text() in texts(shown[-1])
    images = window.assets
    images._menu(images.list.visualItemRect(images.list.item(0)).center())
    entries = texts(shown[-1])
    assert i18n.t("studio.add_layer_from_image") in entries and i18n.t("studio.delete_image") in entries
    assert not menus.find(shown[-1], i18n.t("studio.delete_image")).isEnabled(), "an image in use stays"
    images._menu(QPoint(3, images.list.viewport().height() - 3))
    assert i18n.t("studio.import_images") in texts(shown[-1])
    window.close()


def test_clips_and_history_menus(application, qt_app, shown):
    window, view = _timeline(application, qt_app)
    clips = window.clip_bin
    clips._menu(clips.list.visualItemRect(clips.list.item(0)).center())
    entries = texts(shown[-1])
    assert i18n.t("studio.duplicate") in entries and any(e.startswith(i18n.t("clips.used_in", count=0)[:5]) for e in entries)
    window.document.set(("clips", "hop", "name"), "hop!")
    history = window.history
    history._steps_menu(QPoint(5, 5))
    assert i18n.t("studio.undo") in texts(shown[-1])
    menus.find(shown[-1], i18n.t("studio.undo")).trigger()
    assert window.document.get(("clips", "hop", "name")) != "hop!"
    window.close()


def test_logic_menus(application, qt_app, shown):
    from PySide6.QtWidgets import QGraphicsSceneContextMenuEvent

    window = open_scene(application, qt_app)
    window.show_page("logic")
    pump(qt_app)
    graph = window.graph.view
    from app.ui.studio import edit_ops as ops

    ops.add_state(window.document, graph.machine_id(), (400.0, 300.0))
    pump(qt_app)
    machine = graph.machine()
    state = machine["states"][0]
    event = QGraphicsSceneContextMenuEvent(QEvent.GraphicsSceneContextMenu)
    graph.state_items[state["id"]].contextMenuEvent(event)
    entries = texts(shown[-1])
    assert i18n.t("graph.transition_to") in entries and i18n.t("studio.make_entry") in entries
    count = len(machine["transitions"])
    other = next(s for s in machine["states"] if s["id"] != state["id"])
    menus.find(shown[-1], other["name"] or other["id"]).trigger()
    assert len(graph.machine()["transitions"]) == count + 1
    graph.edges[0].contextMenuEvent(event)
    assert i18n.t("graph.preview_transition") in texts(shown[-1])
    graph.entry_item.contextMenuEvent(event)
    assert any(a.isCheckable() and a.isChecked() for a in shown[-1].actions()), "the entry state is ticked"
    window.graph._machine_menu(QPoint(5, 5))
    assert i18n.t("graph.add_layer") in texts(shown[-1])
    row = next(iter(window.params.rows.values()))
    row.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), QPoint(5, 5)))
    assert i18n.t("studio.rename") + "…" in texts(shown[-1]) and i18n.t("studio.add_param") in texts(shown[-1])
    window.close()


def test_sequence_dock_and_ruler_menus(application, qt_app, shown):
    from app.ui.studio import edit_ops as ops

    window = open_scene(application, qt_app)
    window.show_page("logic")
    ops.add_sequence(window.document, "intro")
    pump(qt_app)
    sequences = window.sequences.view
    sequences._context("empty", None, QPoint(), QPointF(5, 5))
    menus.find(shown[-1], i18n.t("studio.add_track")).trigger()
    assert len(window.document.get(("sequences", window.document.selected("sequence"), "tracks"))) >= 1
    dock = window.docks["timeline"]
    dock.title.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), QPoint(5, 5)))
    assert i18n.t("menu.reset_layout") in texts(shown[-1])
    window.show_page("rig")
    captured = []
    window.canvas.ruler_menu.connect(lambda position: captured.append(position))
    window.canvas.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 200), QPoint(5, 200)))
    assert captured, "the ruler has its own menu"
    window.close()
