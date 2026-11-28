"""Group G of the Studio rework: the logic graph."""
from PySide6.QtCore import QPointF

from conftest import open_scene, pump


def _logic(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("logic")
    pump(qt_app, 10)
    return window, window.graph


def test_entry_node_points_at_the_start_state_and_moves_it(application, qt_app):
    window, graph = _logic(application, qt_app)
    view = graph.view
    machine = view.machine()
    assert view.entry_item is not None and view.entry_edge is not None
    view.entry_edge.update_line()
    assert not view.entry_edge._line.isNull(), "an arrow from Entry to the start state"
    other = next(s for s in machine["states"] if s["id"] != machine["entry"]) if len(machine["states"]) > 1 else None
    if other is None:
        from app.ui.studio import edit_ops as ops

        ops.add_state(window.document, machine["id"], (400, 300))
        pump(qt_app)
        machine = view.machine()
        other = next(s for s in machine["states"] if s["id"] != machine["entry"])
    target = view.state_items[other["id"]].sceneBoundingRect().center()
    view.finish_entry(target)
    assert view.machine()["entry"] == other["id"], "dropping Entry's arrow on a state starts there"


def test_logic_layers_list_beside_the_graph(application, qt_app):
    window, graph = _logic(application, qt_app)
    machines = window.document.doc["machines"]
    assert graph.machine_list.count() == len(machines) >= 2
    graph.machine_list.setCurrentRow(1)
    assert window.document.selected("machine") == machines[1]["id"]
    assert not hasattr(graph, "machine_combo")


def test_graph_fits_on_open_and_has_a_minimap(application, qt_app):
    window, graph = _logic(application, qt_app)
    view = graph.view
    graph.view_fit()
    visible = view.mapToScene(view.viewport().rect()).boundingRect()
    for item in view.state_items.values():
        assert visible.contains(item.sceneBoundingRect()), "every state is in view after fitting"
    assert not graph.minimap.isVisible(), "everything fits: no minimap"
    view.scale(3, 3)
    graph.minimap.refresh()
    assert graph.minimap.isVisible(), "zoomed in past the graph: the minimap appears"
    before = view.mapToScene(view.viewport().rect()).boundingRect().center()
    view.scale(2, 2)
    graph.minimap._go(QPointF(graph.minimap.width() - 6, graph.minimap.height() - 6))
    assert view.mapToScene(view.viewport().rect()).boundingRect().center() != before, "the minimap moves the view"


def _mouse(qt_app, view, kind, point, buttons):
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QMouseEvent

    kinds = {"press": QEvent.MouseButtonPress, "move": QEvent.MouseMove, "release": QEvent.MouseButtonRelease}
    local = QPointF(view.mapFromScene(point))
    viewport = view.viewport()
    qt_app.sendEvent(viewport, QMouseEvent(kinds[kind], local, QPointF(viewport.mapToGlobal(QPoint(int(local.x()), int(local.y())))),
                                           Qt.LeftButton, buttons, Qt.NoModifier))


def test_a_state_drags_on_the_first_press_while_another_is_selected(application, qt_app):
    from PySide6.QtCore import Qt

    from app.ui.studio import edit_ops as ops

    window, graph = _logic(application, qt_app)
    view = graph.view
    machine = view.machine()
    if len(machine["states"]) < 2:
        ops.add_state(window.document, machine["id"], (420.0, 260.0))
        pump(qt_app)
        machine = view.machine()
    first, second = machine["states"][0]["id"], machine["states"][1]["id"]
    view.select_state(first)
    pump(qt_app)
    item = view.state_items[second]
    start = item.sceneBoundingRect().center()
    before = item.pos()
    other_before = view.state_items[first].pos()
    _mouse(qt_app, view, "press", start, Qt.LeftButton)
    assert view.state_items[second] is item, "selecting does not rebuild the graph under the mouse"
    for step in (10, 30, 60):
        _mouse(qt_app, view, "move", start + QPointF(step, step / 2), Qt.LeftButton)
    _mouse(qt_app, view, "release", start + QPointF(60, 30), Qt.NoButton)
    pump(qt_app)
    assert window.document.selection.get("state") == second
    saved = pj_state(window, second)["pos"]
    assert abs(saved[0] - (before.x() + 60)) <= 2 and abs(saved[1] - (before.y() + 30)) <= 2, "moved in the same drag"
    assert view.state_items[first].pos() == other_before, "the state selected before stays where it was"
    assert not view.state_items[first].isSelected()
    window.close()


def pj_state(window, state_id):
    machine = window.graph.view.machine()
    return next(s for s in machine["states"] if s["id"] == state_id)


def test_a_click_on_a_transition_opens_its_panel(application, qt_app):
    from PySide6.QtCore import Qt

    from app.ui.studio import edit_ops as ops

    window, graph = _logic(application, qt_app)
    view = graph.view
    machine = view.machine()
    if not machine["transitions"]:
        if len(machine["states"]) < 2:
            ops.add_state(window.document, machine["id"], (420.0, 260.0))
        machine = view.machine()
        ops.add_transition(window.document, machine["id"], machine["states"][0]["id"], machine["states"][1]["id"])
        pump(qt_app)
    dock = window.docks["transition"]
    assert not dock.isVisible(), "the graph alone at first: no timeline under it"
    edge = view.edges[0]
    _mouse(qt_app, view, "press", edge._line.center(), Qt.LeftButton)
    _mouse(qt_app, view, "release", edge._line.center(), Qt.NoButton)
    pump(qt_app)
    assert dock.isVisible() and dock.isFloating(), "its own small window"
    assert dock.content is graph.transition_timeline
    dock.close()
    assert not dock.isVisible(), "the × closes it"
    window.close()


def test_dragging_entry_leaves_the_selected_state_in_place(application, qt_app):
    from PySide6.QtCore import Qt

    window, graph = _logic(application, qt_app)
    view = graph.view
    state = view.machine()["states"][0]["id"]
    center = view.state_items[state].sceneBoundingRect().center()
    _mouse(qt_app, view, "press", center, Qt.LeftButton)
    _mouse(qt_app, view, "release", center, Qt.NoButton)
    pump(qt_app)
    assert view.state_items[state].isSelected()
    before = view.state_items[state].pos()
    grip = view.entry_item.sceneBoundingRect().center() + QPointF(-15, 0)  # not its connector dot
    _mouse(qt_app, view, "press", grip, Qt.LeftButton)
    for step in (10, 30, 60):
        _mouse(qt_app, view, "move", grip + QPointF(0, step), Qt.LeftButton)
    _mouse(qt_app, view, "release", grip + QPointF(0, 60), Qt.NoButton)
    pump(qt_app)
    assert view.state_items[state].pos() == before, "only Entry moves"
    window.close()
