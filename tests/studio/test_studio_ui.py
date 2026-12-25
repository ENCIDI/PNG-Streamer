from app.modules import storage_manager as sm


def test_switch_to_advanced_creates_studio_project(application, qt_app, monkeypatch):
    from app.studio import convert, project as pj
    from app.ui.studio import profile_page as images_screen

    class FakeDialog:
        Accepted = 1

        def __init__(self, parent, profile):
            self.avatar_id = convert.create_from_simple(profile, "bouncy")
            self.from_frames = True

        def exec(self):
            return 1

    opened = []
    monkeypatch.setattr(images_screen, "CreateAvatarDialog", FakeDialog)
    monkeypatch.setattr(images_screen.AdvancedMixin, "_open_studio", lambda self: opened.append(self._avatar))
    screen = application.window.screens[2]
    application.window.show_page(2)
    screen._switch_mode("advanced")

    profile = sm.get_profile_by_id(1)
    assert profile["mode"] == "advanced" and pj.load(profile["avatar"]) is not None
    assert profile["images"], "frames kept for switching back"
    assert screen.advanced_page.isVisible() and not screen.simple_page.isVisible()
    launch = application.window.screens[0]
    assert launch.previews.currentWidget() is launch.live_view

    screen._switch_mode("simple")
    assert sm.get_profile_by_id(1)["mode"] == "simple"
    assert sm.get_profile_by_id(1)["avatar"] == profile["avatar"], "project kept for later"


def test_api_param_change_reaches_ui(application, qt_app):
    from fastapi.testclient import TestClient

    from app.modules import web_manager as wm
    from app.studio import convert, project as pj
    from app.studio.service import service

    avatar = convert.create_from_simple(sm.get_profile_by_id(1), "classic")
    doc = pj.load(avatar)
    doc["params"].append({"id": "hat", "name": "Hat", "type": "bool"})
    pj.save(avatar, doc)
    profile = sm.get_profile_by_id(1)
    profile.update(mode="advanced", avatar=avatar, bindings={"hat": {"show_in_launch": True}})
    sm.update_profile(profile)
    application.state.profiles_changed.emit()
    service._tick(16)
    launch = application.window.screens[0]
    assert [b.text() for _, b in launch.param_buttons] == ["Hat"]

    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=("127.0.0.1", 5000))
    assert client.post("/api/param/hat").json()["ok"]
    assert client.get("/api/param/nope").status_code == 404
    application.state._poll()
    assert launch.param_buttons[0][1].isChecked()
    assert client.get("/api/state").json()["params"]["hat"] is True


def test_studio_window_opens_and_edits(application, qt_app):
    from app.studio import convert, project as pj
    from app.ui.studio import window as studio

    avatar = convert.create_from_simple(sm.get_profile_by_id(1), "bouncy")
    window = studio.open_studio(avatar, application.state)
    assert studio.open_studio(None) is window, "one Studio per app"
    qt_app.processEvents()
    assert window.page == "rig" and window.scene_id == avatar
    controller = window.controller
    for page in ("media", "animate", "logic", "test", "rig"):
        window.show_page(page)
        qt_app.processEvents()
        assert controller.mode == studio.PAGE_MODES[page]
        assert window.viewer_box.parent() is not None
    window.document.select("node", "avatar")
    controller.edit_props("avatar", {"x": 10.0}, merge="t")
    assert window.document.get(("nodes", "avatar", "x")) == 10.0, "rig mode edits the rest pose"
    window.show_page("animate")
    window.document.select("clip", "hop", focus=False)
    controller.set_playhead(100)
    assert controller.auto_key is False, "auto-key starts off, like in other editors"
    controller.edit_props("avatar", {"rotation": 5.0})
    assert not any(t["prop"] == "rotation" for t in pj.find(window.document.doc["clips"], "hop")["tracks"])
    assert window.document.get(("nodes", "avatar", "rotation")) == 0.0, "Animation never edits the rig"
    assert controller.key_state("avatar", "rotation") == "pending" and controller.current_value("avatar", "rotation") == 5.0
    controller.set_playhead(0)
    assert not controller.pending, "moving the playhead drops an unrecorded change"
    controller.set_playhead(100)
    window.auto_key_button.setChecked(True)
    controller.edit_props("avatar", {"rotation": 15.0})
    track = next(t for t in pj.find(window.document.doc["clips"], "hop")["tracks"] if t["prop"] == "rotation")
    assert track["keys"] == [{"t": 100, "v": 15.0}], "animate mode keys the playhead"
    window.document.undo_stack.undo()
    assert not any(t["prop"] == "rotation" for t in pj.find(window.document.doc["clips"], "hop")["tracks"])
    for key in ("timeline", "curves", "sequences", "history"):
        window.docks[key].show()
        window.docks[key].raise_()
        qt_app.processEvents()

    window.show_page("rig")
    controller.edit_props("avatar", {"x": 20.0}, merge="u")
    other = pj.duplicate(avatar)
    window.open_scene(other)
    assert pj.load(avatar)["nodes"][0]["x"] == 20.0, "saved when switching scenes"
    assert window.scene_id == other and window.document.avatar_id == other

    window.controller.edit_props("avatar", {"x": 30.0}, merge="v")
    application.quit(confirm=False)
    qt_app.processEvents()
    assert studio.current_window() is None
    assert pj.load(other)["nodes"][0]["x"] == 30.0, "saved on close"
    assert sm.load_settings()["settings"]["studio-last-scene"] == other


def test_studio_tour_walks_every_page(application, qt_app):
    from PySide6.QtCore import QRectF

    from app.ui.studio import tour, window as studio

    sm.update_settings({"studio-tour-done": True, "studio-tour-events-done": True, "studio-tour-widgets-done": True})
    window = studio.open_studio(None, application.state)
    qt_app.processEvents()
    window.start_tour()
    overlay = next(o for o in window.findChildren(tour.TourOverlay) if o.isVisible())
    assert len([o for o in window.findChildren(tour.TourOverlay) if o.isVisible()]) == 1, "one tour at a time"
    assert window.scene_id is not None and overlay is not None
    seen_pages = set()
    for index in range(len(overlay.steps)):
        overlay.go(index)
        qt_app.processEvents()
        page, target, _ = overlay.steps[index]
        seen_pages.add(window.page)
        if target:
            assert overlay.hole is not None, f"step {index} highlights {target}"
        assert overlay.rect().contains(overlay.card.geometry()), f"card of step {index} stays inside the window"
        under = window.childAt(overlay.card.geometry().center())
        assert under is overlay.card or overlay.card.isAncestorOf(under), f"step {index}: a panel covers the card"
        if overlay.hole is not None:
            assert QRectF(window.rect()).contains(overlay.hole), f"step {index}: the ring is cut by the window edge"
            if target != "viewer":
                assert not overlay.hole.intersects(QRectF(overlay.card.geometry())), f"step {index}: card over {target}"
    assert seen_pages == set(studio.PAGES)
    overlay.go(len(overlay.steps))
    qt_app.processEvents()
    assert sm.load_settings()["settings"]["studio-tour-done"] is True
    window.close()
    qt_app.processEvents()


def _wait_for(condition, timeout_ms=2000):
    import time

    from PySide6.QtTest import QTest

    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if condition():
            return True
        QTest.qWait(20)
    return condition()


def _key_button(window, prop):
    from app.ui.studio.inspector import KeyButton

    holder = window.inspector.widget()
    return next((b for b in holder.findChildren(KeyButton) if b.prop == prop), None) if holder else None


def _studio(application, qt_app, template="bouncy"):
    from app.studio import convert
    from app.ui.studio import window as studio

    sm.update_settings({"studio-tour-done": True, "studio-tour-events-done": True, "studio-tour-widgets-done": True})
    avatar = convert.create_from_simple(sm.get_profile_by_id(1), template)
    window = studio.open_studio(avatar, application.state)
    window.resize(1500, 900)
    window.show()
    qt_app.processEvents()
    return window


def test_studio_keys_by_button_and_inspector(application, qt_app):
    from PySide6.QtTest import QTest
    from PySide6.QtCore import Qt
    from app.studio import project as pj
    window = _studio(application, qt_app)
    window.show_page("animate")
    doc = window.document
    doc.select("clip", "hop", focus=False)
    doc.select("node", "avatar")
    controller = window.controller
    controller.set_playhead(200)
    qt_app.processEvents()

    QTest.keyClick(window, Qt.Key_I)
    tracks = {t["prop"]: t for t in pj.find(doc.doc["clips"], "hop")["tracks"]}
    assert all(any(k["t"] == 200 for k in tracks[p]["keys"]) for p in ("x", "rotation", "scale_x"))
    assert controller.key_state("avatar", "rotation") == "key"

    assert _wait_for(lambda: _key_button(window, "rotation") is not None and _key_button(window, "rotation").state == "key")
    _key_button(window, "rotation").click()
    assert controller.key_state("avatar", "rotation") == "none"
    assert _wait_for(lambda: _key_button(window, "rotation").state == "none")
    _key_button(window, "rotation").click()
    assert controller.key_state("avatar", "rotation") == "key"

    window.auto_key_button.setChecked(False)
    controller.set_playhead(250)
    controller.edit_props("avatar", {"rotation": 12.0, "opacity": 0.5})
    rotation = next(t for t in pj.find(doc.doc["clips"], "hop")["tracks"] if t["prop"] == "rotation")
    assert any(k["t"] == 250 and k["v"] == 12.0 for k in rotation["keys"])
    assert doc.get(("nodes", "avatar", "opacity")) == 1.0
    assert controller.key_state("avatar", "opacity") == "pending"
    controller.toggle_key("avatar", "opacity")
    opacity = next(t for t in pj.find(doc.doc["clips"], "hop")["tracks"] if t["prop"] == "opacity")
    assert any(k["t"] == 250 and k["v"] == 0.5 for k in opacity["keys"]) and not controller.pending
    window.auto_key_button.setChecked(True)

    doc.select("keys", {("avatar", "rotation", 250.0)})
    qt_app.processEvents()
    window.inspector._set_key_value(30.0)
    window.inspector._set_key_time(300)
    window.inspector._set_key_ease("hold")
    rotation = next(t for t in pj.find(doc.doc["clips"], "hop")["tracks"] if t["prop"] == "rotation")
    key = next(k for k in rotation["keys"] if k["t"] == 300)
    assert key["v"] == 30.0 and key["ease"] == "hold"
    assert doc.selected("keys") == {("avatar", "rotation", 300)}

    controller.set_playhead(0)
    controller.jump_key(1)
    assert controller.playhead > 0
    window.close()
    qt_app.processEvents()


def test_studio_mesh_points_edit(application, qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    window = _studio(application, qt_app, "classic")
    window.show_page("rig")
    doc = window.document
    doc.select("node", "avatar")
    window._set_tool("mesh")
    qt_app.processEvents()
    window.inspector._toggle_mesh("avatar", True)
    qt_app.processEvents()
    assert not doc.selection.get("shape"), "a new mesh edits the base: the picture itself"
    base = ("nodes", "avatar", "mesh", "base")
    canvas = window.canvas
    canvas.mesh_mode = "points"
    qt_app.processEvents()
    points = canvas.mesh.widget_points()
    assert len(points) == 25

    start = points[12].toPoint()
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(canvas, start + QPoint(30, 0))
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, start + QPoint(30, 0))
    offsets = doc.get(base)
    assert offsets[12][0] > 5 and offsets[11] == [0.0, 0.0], "only the dragged point moves"
    doc.undo_stack.undo()
    assert doc.get(base)[12] == [0.0, 0.0], "a drag is one undo step"
    qt_app.processEvents()

    points = canvas.mesh.widget_points()
    middle = ((points[0] + points[1]) / 2).toPoint()
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, middle)
    QTest.mouseMove(canvas, middle + QPoint(0, -20))
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, middle + QPoint(0, -20))
    offsets = doc.get(base)
    assert offsets[0][1] < -5 and offsets[1][1] < -5 and offsets[2] == [0.0, 0.0]

    canvas.mesh.selection = set()
    points = canvas.mesh.widget_points()
    corner_a = (points[6] - QPoint(7, 7)).toPoint()
    corner_b = (points[8] + QPoint(4, 4)).toPoint()
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, corner_a + QPoint(-2, -2))
    QTest.mouseMove(canvas, corner_b)
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, corner_b)
    assert canvas.mesh.selection == {6, 7, 8}
    canvas.mesh.softness = 1000.0
    canvas.mesh.nudge(10, 0)
    offsets = doc.get(base)
    assert offsets[7][0] > 0 and 0 < offsets[2][0] < offsets[7][0], "softness pulls the neighbours less"
    canvas.mesh.softness = 0.0
    canvas.mesh.reset_selected()
    offsets = doc.get(base)
    assert offsets[7] == [0.0, 0.0]
    QTest.keyClick(canvas, Qt.Key_A, Qt.ControlModifier)
    assert len(canvas.mesh.selection) == 25
    window.close()
    qt_app.processEvents()


def test_studio_layers_multi_select_copy_delete_drop(application, qt_app, tmp_path):
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent
    from PySide6.QtTest import QTest
    from app.studio import project as pj
    from app.ui.studio.edit_ops import add_node

    window = _studio(application, qt_app, "classic")
    window.show_page("rig")
    doc, canvas = window.document, window.canvas
    asset = doc.doc["assets"][0]["id"]
    second = add_node(doc, asset, at=(100.0, 100.0), name="Second")
    qt_app.processEvents()

    doc.select_nodes(["avatar", second])
    assert doc.selected_nodes() == ["avatar", second]
    before = {n["id"]: (n["x"], n["y"]) for n in doc.doc["nodes"]}
    canvas.setFocus()
    QTest.keyClick(canvas, Qt.Key_Right, Qt.ShiftModifier)
    after = {n["id"]: (n["x"], n["y"]) for n in doc.doc["nodes"]}
    assert after["avatar"][0] == before["avatar"][0] + 10 and after[second][0] == before[second][0] + 10
    assert doc.undo_stack.undo() is None and doc.get(("nodes", second, "x")) == before[second][0], "one undo step"

    QTest.keyClick(canvas, Qt.Key_C, Qt.ControlModifier)
    QTest.keyClick(canvas, Qt.Key_V, Qt.ControlModifier)
    assert len(doc.doc["nodes"]) == 4 and len(doc.selected_nodes()) == 2
    pasted = doc.selected_nodes()
    QTest.keyClick(canvas, Qt.Key_Delete)
    assert len(doc.doc["nodes"]) == 2 and not any(pj.find(doc.doc["nodes"], n) for n in pasted)
    doc.undo_stack.undo()
    assert len(doc.doc["nodes"]) == 4, "Delete is undoable"

    image = tmp_path / "hat.png"
    from PySide6.QtGui import QImage
    picture = QImage(40, 30, QImage.Format_ARGB32)
    picture.fill(Qt.red)
    picture.save(str(image))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(image))])
    drop_at = canvas.to_widget(150, 120)
    event = QDropEvent(QPointF(drop_at), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    canvas.dropEvent(event)
    new = doc.selected_nodes()
    assert len(new) == 1 and doc.get(("nodes", new[0], "x")) == 150.0
    assert any(a["file"] == "hat.png" for a in doc.doc["assets"])
    del QPoint
    window.close()
    qt_app.processEvents()


def test_studio_canvas_snap_onion_and_size(application, qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from app.ui.studio import canvas_dialog

    window = _studio(application, qt_app, "bouncy")
    window.show_page("rig")
    doc, canvas = window.document, window.canvas
    doc.select("node", "avatar")
    qt_app.processEvents()

    w, h = doc.doc["canvas"]["w"], doc.doc["canvas"]["h"]
    window.controller.edit_props("avatar", {"scale_x": 0.3, "scale_y": 0.3, "x": 80.0})
    qt_app.processEvents()
    box = canvas._boxes(["avatar"])
    dx, dy = canvas._snapped(w / 2 - box.center().x() + 2 / canvas.zoom, 0, box, ["avatar"], Qt.NoModifier)
    assert abs(box.center().x() + dx - w / 2) < 0.01 and ("x", w / 2) in canvas._guides
    dx, _ = canvas._snapped(3 / canvas.zoom, 0, box, ["avatar"], Qt.AltModifier)
    assert abs(dx - 3 / canvas.zoom) < 1e-6 and not canvas._guides, "Alt turns snapping off"

    window.show_page("animate")
    doc.select("clip", doc.doc["clips"][2]["id"] if len(doc.doc["clips"]) > 2 else doc.doc["clips"][0]["id"], focus=False)
    window.onion_button.setChecked(True)
    window.controller.set_playhead(150)
    canvas.grab()
    window.show_page("rig")

    x0 = doc.get(("nodes", "avatar", "x"))
    canvas_dialog.resize(doc, w + 200, h, "center")
    assert doc.doc["canvas"]["w"] == w + 200 and doc.get(("nodes", "avatar", "x")) == x0 + 100
    doc.undo_stack.undo()
    assert doc.doc["canvas"]["w"] == w and doc.get(("nodes", "avatar", "x")) == x0, "one undo step"
    del QPoint, QTest
    window.close()
    qt_app.processEvents()


def test_studio_value_graph_drag_and_add(application, qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from app.studio import project as pj
    from app.ui.studio.value_graph import ValueGraph

    window = _studio(application, qt_app, "bouncy")
    window.show_page("animate")
    doc = window.document
    clip = next(c for c in doc.doc["clips"] if c["id"] == "hop")
    doc.select("clip", "hop", focus=False)
    doc.select("node", "avatar")
    window.docks["curves"].raise_()
    qt_app.processEvents()
    graph = window.curves.findChild(ValueGraph)
    graph.resize(900, 300)
    track = next(t for t in clip["tracks"] if t["prop"] == "y")
    key = track["keys"][1]
    rng = graph._range(next(t for t in graph.tracks() if t["prop"] == "y"))
    start = graph.to_widget(float(key["t"]), float(key["v"]), rng).toPoint()
    QTest.mousePress(graph, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(graph, start + QPoint(0, -40))
    QTest.mouseRelease(graph, Qt.LeftButton, Qt.NoModifier, start + QPoint(0, -40))
    moved = next(t for t in pj.find(doc.doc["clips"], "hop")["tracks"] if t["prop"] == "y")["keys"][1]
    assert moved["t"] == key["t"] and moved["v"] > key["v"], "dragging up raises the value"
    doc.undo_stack.undo()
    assert next(t for t in pj.find(doc.doc["clips"], "hop")["tracks"] if t["prop"] == "y")["keys"][1]["v"] == key["v"]

    y_track = next(t for t in graph.tracks() if t["prop"] == "y")
    rng = graph._range(y_track)
    from app.studio import clips as cl
    value = cl.sample_keys(y_track["keys"], 60, False)
    point = graph.to_widget(60, float(value), rng).toPoint()
    before = len(y_track["keys"])
    QTest.mouseDClick(graph, Qt.LeftButton, Qt.NoModifier, point)
    after = next(t for t in pj.find(doc.doc["clips"], "hop")["tracks"] if t["prop"] == "y")["keys"]
    assert len(after) == before + 1
    window.close()
    qt_app.processEvents()


def test_studio_lessons_have_texts_and_advance(application, qt_app):
    from app.i18n import studio as i18n_studio
    from app.ui.studio import edit_ops as ops
    from app.ui.studio.lessons import LESSONS, start_lesson

    for name, steps in LESSONS.items():
        for _, _, key, _ in steps:
            for table in (i18n_studio.RU, i18n_studio.EN):
                assert f"lesson.{key}_title" in table and f"lesson.{key}_text" in table, key
        assert f"lesson.{name}_name" in i18n_studio.RU

    window = _studio(application, qt_app, "bouncy")
    original = window.scene_id
    runner = start_lesson(window, "reaction")
    pj_name_dashes = window.document.doc["name"].count("—")
    assert window.scene_id != original, "lessons work on a copy"
    doc = window.document

    def advance(expected):
        assert _wait_for(lambda: runner.index == expected, 3000), (runner.index, expected)

    param = ops.add_param(doc, "trigger", "Wave")
    advance(1)
    machine = doc.doc["machines"][0]["id"]
    doc.select("machine", machine)
    state = ops.add_state(doc, machine, (300, 200))
    advance(2)
    doc.set(("machines", machine, "states", state, "clip"), doc.doc["clips"][0]["id"])
    advance(3)
    transition = ops.add_transition(doc, machine, "*", state)
    advance(4)
    doc.set(("machines", machine, "transitions", transition, "trigger"), param)
    advance(5)
    assert window.page == "test"
    window.controller.fire(param)
    advance(6)
    second = start_lesson(window, "bounce")
    assert window.lesson_runner is second and runner.ring.isHidden(), "one lesson at a time"
    assert window.document.doc["name"].count("—") == pj_name_dashes, "names do not pile up"
    second.stop()
    window.close()
    qt_app.processEvents()


def test_events_mode_edits_the_board(application, qt_app):
    from PySide6.QtCore import QPointF

    from app.modules.events import canvas
    from app.ui.studio import window as studio

    window = _studio(application, qt_app, "bouncy")
    window.show_page("rig")
    qt_app.processEvents()
    shown = {k for k, d in window.docks.items() if d.isVisible()}
    window.show_mode("events")
    qt_app.processEvents()
    assert window.mode == "events" and not any(d.isVisible() for d in window.docks.values())
    assert not window.actions_["delete"].isEnabled(), "scene shortcuts sleep while the board is open"
    editor = window.mode_editors["events"]
    model, board = editor.model, editor.board
    trigger = model.add_node("trigger.follow", QPointF(0, 0))
    fire = model.add_node("action.avatar", QPointF(300, 0))
    assert model.connect_ports(trigger, "exec", fire, "exec")
    assert not model.connect_ports(trigger, "exec", fire, "value"), "an exec wire cannot go into a data socket"
    board.rebuild()
    assert len(board.wires) == 1 and set(board.node_items) == {trigger, fire}
    model.select([("node", trigger), ("node", fire)])
    board.rebuild()
    board.group_selection()
    assert len(model.doc["groups"]) == 1 and editor.groups.count() == 1
    model.undo()
    assert not model.doc["groups"]
    model.redo()
    editor.groups.item(0).setCheckState(studio.Qt.Unchecked)
    assert model.doc["groups"][0]["enabled"] is False
    model.save_now()
    assert canvas.load()["groups"][0]["enabled"] is False and set(canvas.engine.by_id) >= {trigger, fire}
    model.select([("node", trigger)])
    editor.inspector.refresh()
    assert editor.inspector.test.isVisible() or not editor.inspector.isVisible()
    window.show_page("rig")
    qt_app.processEvents()
    assert window.mode == "avatar" and window.page == "rig"
    assert {k for k, d in window.docks.items() if d.isVisible()} == shown, "the panels come back as they were"
    assert window.actions_["delete"].isEnabled() or window.document is None
    window.close()


def test_widget_timeline_keys_playback_and_preview(application, qt_app):
    from app.ui.studio.widget_timeline import WidgetTimeline, WidgetTimelinePanel

    window = _studio(application, qt_app, "bouncy")
    window.show_mode("widgets")
    qt_app.processEvents()
    editor = window.mode_editors["widgets"]
    editor._new("alert")
    model = editor.model
    assert editor.timeline.timeline is not None and isinstance(editor.timeline, WidgetTimelinePanel)
    model.set_time(0)
    model.set_prop("box", "rotation", 15)
    assert model.has_track("box", "rotation") and model.key_at("box", "rotation")
    model.set_time(1000)
    model.set_prop("box", "rotation", 45)
    assert model.value_at("box", "rotation") == 45
    model.set_time(500)
    assert model.value_at("box", "rotation") == 30
    assert editor.view.items_["box"].pose["rotation"] == 30 and editor.view.items_["box"].transform().m12() != 0
    model.set_prop("box", "x", 700)
    assert model.element("box")["x"] == 700 and not model.has_track("box", "x")
    model.autokey = True
    model.set_prop("box", "x", 720)
    assert model.has_track("box", "x") and model.key_at("box", "x")
    model.autokey = False
    refs = [("box", "rotation", 1000.0)]
    model.select_keys(refs)
    moved = model.move_keys(refs, 500)
    model.set_time(500)
    assert moved == [("box", "rotation", 1500.0)] and abs(model.value_at("box", "rotation") - 25) < 1e-6
    model.set_ease(moved, "hold")
    track = next(t for t in model.clip()["tracks"] if t["prop"] == "rotation")
    assert [k["t"] for k in track["keys"]] == [0.0, 1500.0] and track["keys"][1]["ease"] == "hold"
    model.delete_keys(moved)
    assert [k["t"] for k in next(t for t in model.clip()["tracks"] if t["prop"] == "rotation")["keys"]] == [0.0]
    model.add_marker("hit", 400)
    model.rename_marker(0, "splat")
    assert model.clip()["markers"] == [{"t": 400.0, "name": "splat"}]
    model.set_clip("duration", 1200)
    model.set_clip("loop", "loop")
    model.set_time(1100)
    model.play()
    assert model.playing
    model._last_tick -= 0.3
    model._tick()
    assert 0 <= model.time < 1200 and model.playing
    model.pause()
    timeline = editor.timeline.timeline
    assert isinstance(timeline, WidgetTimeline) and any(r["kind"] == "track" for r in timeline.rows())
    model.undo()
    model.undo()
    window.close()


def test_widgets_mode_builds_a_widget(application, qt_app):
    from app.modules.widgets import store

    window = _studio(application, qt_app, "bouncy")
    window.show_mode("widgets")
    qt_app.processEvents()
    editor = window.mode_editors["widgets"]
    editor._new("alert")
    model = editor.model
    widget_id = model.widget["id"]
    count = len(model.widget["elements"])
    model.add_element("text")
    assert len(model.widget["elements"]) == count + 1 and model.selected
    assert editor.view.items_[model.selected].isSelected()
    model.undo()
    assert len(model.widget["elements"]) == count
    model.redo()
    model.save_now()
    assert len(store.load(widget_id)["elements"]) == count + 1
    assert editor.url.text().endswith(f"/w/{widget_id}")
    window.show_mode("events")
    window.show_mode("avatar")
    assert window.mode == "avatar"
    window.close()


def test_modes_are_separate_programs(application, qt_app):
    from app.modules import storage_manager as sm
    from app.ui import i18n
    from app.ui.studio import window as studio

    window = _studio(application, qt_app, "bouncy")
    window.show_page("rig")
    qt_app.processEvents()
    assert not window.page_bar.isHidden() and window.file_menu.menuAction().isVisible()
    assert window._menu_right.isAncestorOf(window.mode_strip)
    assert window.mode_buttons["avatar"].isChecked()
    assert window.actions_["mode_events"].shortcut().toString() == "Alt+2"
    window.show_mode("events")
    qt_app.processEvents()
    assert window.page_bar.isHidden()
    assert not any(getattr(window, name).menuAction().isVisible() for name in studio.AVATAR_MENUS)
    assert window.status_cursor.isHidden() and window.zoom_box.isHidden()
    assert i18n.t("events.mode") in window.windowTitle()
    assert window.mode_buttons["events"].isChecked() and not window.mode_buttons["avatar"].isChecked()
    assert sm.load_settings()["settings"]["studio_mode"] == "events"
    window.show_mode("avatar")
    qt_app.processEvents()
    assert not window.page_bar.isHidden() and window.file_menu.menuAction().isVisible()
    assert not window.status_cursor.isHidden()
    assert i18n.t("events.mode") not in window.windowTitle()
    window.close()


def test_inspector_follows_the_selection_and_saves_typed_text(application, qt_app):
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QFormLayout

    from app.modules.events import nodes
    from app.ui.studio.events_editor import EventsEditor, node_title

    editor = EventsEditor()
    editor.resize(1100, 700)
    editor.show()
    qt_app.processEvents()
    model, inspector = editor.model, editor.inspector
    first = model.add_node("action.chat", QPointF(0, 0))
    second = model.add_node("trigger.follow", QPointF(400, 0))
    editor.board.rebuild()
    model.select([("node", first)])
    qt_app.processEvents()
    assert inspector.title.text() == node_title("action.chat")
    key = nodes.TYPES["action.chat"].props[0]["id"]
    field = inspector.form.itemAt(0, QFormLayout.FieldRole).widget()
    field.setFocus()
    qt_app.processEvents()
    field.setPlainText("hello chat")
    model.select([("node", second)])
    qt_app.processEvents()
    assert inspector.title.text() == node_title("trigger.follow")
    assert model.node(first)["props"][key] == "hello chat"
    model.select([("node", first)])
    qt_app.processEvents()
    again = inspector.form.itemAt(0, QFormLayout.FieldRole).widget()
    assert again.toPlainText() == "hello chat"
    editor.close()


def test_variable_node_inspector_follows_the_chosen_type(application, qt_app):
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QFormLayout, QLineEdit

    from app.ui import i18n

    from app.ui.studio.events_editor import EventsEditor

    editor = EventsEditor()
    editor.resize(1100, 700)
    editor.show()
    model, inspector = editor.model, editor.inspector
    node_id = model.add_node("data.variable", QPointF(0, 0))
    editor.board.rebuild()
    model.select([("node", node_id)])
    qt_app.processEvents()

    def fields():
        return {inspector.form.itemAt(i, QFormLayout.LabelRole).widget().text(): inspector.form.itemAt(
            i, QFormLayout.FieldRole).widget() for i in range(inspector.form.rowCount())}

    def choices(combo):
        return [combo.itemData(i) for i in range(combo.count())]

    rows = fields()
    assert choices(rows[i18n.t("prop.op")]) == ["set", "add", "subtract", "multiply"]
    assert isinstance(rows[i18n.t("prop.value")], QDoubleSpinBox)
    for kind, ops, widget in (("text", ["set", "append"], QLineEdit), ("bool", ["set", "toggle"], QCheckBox)):
        combo = rows[i18n.t("prop.type")]
        combo.setCurrentIndex(choices(combo).index(kind))
        qt_app.processEvents()
        rows = fields()
        assert model.node(node_id)["props"]["type"] == kind
        assert choices(rows[i18n.t("prop.op")]) == ops
        assert isinstance(rows[i18n.t("prop.value")], widget)
    editor.close()


def test_inspector_hides_fields_that_do_not_apply_and_ports_follow_cases(application, qt_app):
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QFormLayout, QPlainTextEdit

    from app.ui import i18n
    from app.ui.studio.events_editor import EventsEditor, node_title

    editor = EventsEditor()
    editor.resize(1100, 700)
    editor.show()
    model, inspector = editor.model, editor.inspector
    avatar = model.add_node("action.avatar", QPointF(0, 0))
    switch = model.add_node("flow.switch", QPointF(300, 0))
    editor.board.rebuild()

    def labels():
        return [inspector.form.itemAt(i, QFormLayout.LabelRole).widget().text() for i in range(inspector.form.rowCount())]

    model.select([("node", avatar)])
    qt_app.processEvents()
    assert i18n.t("prop.sequence") not in labels() and i18n.t("prop.value") not in labels()
    model.edit(lambda doc: model.node(avatar)["props"].update(mode="sequence"))
    qt_app.processEvents()
    assert i18n.t("prop.sequence") in labels() and i18n.t("prop.param") not in labels()

    model.select([("node", switch)])
    qt_app.processEvents()
    area = inspector.form.itemAt(0, QFormLayout.FieldRole).widget()
    assert isinstance(area, QPlainTextEdit)
    area.setFocus()
    area.setPlainText("a\nb\nc\nd")
    model.select([("node", avatar)])
    qt_app.processEvents()
    editor.board.rebuild()
    item = editor.board.node_items[switch]
    assert [name for name, _ in item.outputs] == ["out1", "out2", "out3", "out4", "default"]
    assert node_title("flow.switch") == "Switch" and node_title("action.avatar") == "Avatar"
    editor.close()


def test_key_capture_waits_for_one_key_and_escape_cancels(application, qt_app):
    import sys

    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtTest import QTest

    from app.ui import i18n
    from app.ui.widgets.key_capture import KeyCapture, KeyList

    capture = KeyCapture()
    capture.show()
    got = []
    capture.captured.connect(got.append)
    capture.set_key("f9")
    assert capture.text() == "F9" and capture.key() == "F9"
    capture.click()
    assert capture.text() == i18n.t("keycap.press")
    QTest.keyClick(capture, Qt.Key_Escape)
    assert got == [] and capture.key() == "F9" and capture.text() == "F9"
    for qt_key, expected in ((Qt.Key_Q, "Q"), (Qt.Key_F2, "F2"), (Qt.Key_Space, "Space"), (Qt.Key_Left, "Left"),
                             (Qt.Key_Semicolon, ";"), (Qt.Key_Return, "Enter")):
        capture.click()
        QTest.keyClick(capture, qt_key)
        assert got[-1] == expected and capture.key() == expected, (qt_key, got)
    if sys.platform == "win32":
        capture.click()
        capture.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_unknown, Qt.NoModifier, 0, 0xDC, 0, ""))
        assert got[-1] == "\\"
    picked = KeyList(["Q"])
    picked.show()
    changes = []
    picked.changed.connect(changes.append)
    picked.add.click()
    QTest.keyClick(picked.add, Qt.Key_W)
    picked.add.click()
    QTest.keyClick(picked.add, Qt.Key_Q)
    assert picked.keys() == ["Q", "W"] and changes == ["Q W"]
    picked.clear.click()
    assert picked.keys() == [] and changes[-1] == ""


def test_inspector_uses_capture_and_pickers_instead_of_typing(application, qt_app):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFormLayout

    from app.ui import i18n
    from app.ui.studio.events_editor import EventsEditor
    from app.ui.widgets.key_capture import KeyCapture, KeyList

    editor = EventsEditor()
    editor.resize(1100, 700)
    editor.show()
    model, inspector = editor.model, editor.inspector

    def fields():
        return {inspector.form.itemAt(i, QFormLayout.LabelRole).widget().text(): inspector.form.itemAt(
            i, QFormLayout.FieldRole).widget() for i in range(inspector.form.rowCount())}

    trigger = model.add_node("trigger.key", QPointF(0, 0))
    editor.board.rebuild()
    model.select([("node", trigger)])
    qt_app.processEvents()
    capture = fields()[i18n.t("prop.key")]
    assert isinstance(capture, KeyCapture) and capture.text() == "F9"
    capture.click()
    QTest.keyClick(capture, Qt.Key_G)
    qt_app.processEvents()
    assert model.node(trigger)["props"]["key"] == "G"
    model.edit(lambda doc: model.node(trigger)["props"].update(mode="random", pool="custom", custom=""))
    qt_app.processEvents()
    chosen = fields()[i18n.t("prop.custom")]
    assert isinstance(chosen, KeyList)
    chosen.add.click()
    QTest.keyClick(chosen.add, Qt.Key_Z)
    qt_app.processEvents()
    assert model.node(trigger)["props"]["custom"] == "Z"

    publish = model.add_node("action.publish", QPointF(0, 200))
    listen = model.add_node("trigger.custom", QPointF(300, 200))
    model.edit(lambda doc: model.node(listen)["props"].update(name="boom"))
    editor.board.rebuild()
    model.select([("node", publish)])
    qt_app.processEvents()
    combo = fields()[i18n.t("prop.name")]
    assert [combo.itemData(i) for i in range(combo.count())] == ["boom"] and combo.isEditable()
    variable_a = model.add_node("data.variable", QPointF(0, 400))
    variable_b = model.add_node("data.variable", QPointF(300, 400))
    model.edit(lambda doc: model.node(variable_a)["props"].update(name="score"))
    model.select([("node", variable_b)])
    qt_app.processEvents()
    combo = fields()[i18n.t("prop.name")]
    assert [combo.itemData(i) for i in range(combo.count())] == ["score"]
    chat = model.add_node("data.text", QPointF(0, 600))
    model.select([("node", chat)])
    qt_app.processEvents()
    holder = fields()[i18n.t("prop.template")]
    from PySide6.QtWidgets import QPlainTextEdit

    edit = holder.findChild(QPlainTextEdit)
    inserter = holder.findChildren(type(combo))[0]
    edit.setPlainText("hi ")
    edit.moveCursor(edit.textCursor().MoveOperation.End)
    inserter.setCurrentIndex(inserter.findData("a"))
    assert [inserter.itemData(i) for i in range(1, inserter.count())] == ["a", "b", "c"]
    assert edit.toPlainText() == "hi {a}" and inserter.currentIndex() == 0
    editor.close()


def test_key_capture_takes_ctrl_and_alt_combinations(application, qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from app.ui.widgets.key_capture import KeyCapture

    capture = KeyCapture()
    capture.show()
    got = []
    capture.captured.connect(got.append)
    capture.click()
    QTest.keyClick(capture, Qt.Key_Q, Qt.ControlModifier)
    capture.click()
    QTest.keyClick(capture, Qt.Key_F5, Qt.AltModifier)
    capture.click()
    QTest.keyClick(capture, Qt.Key_Shift)
    capture.click()
    QTest.keyClick(capture, Qt.Key_Q)
    assert got == ["Ctrl+Q", "Alt+F5", "Shift", "Q"] and capture.key() == "Q"
    capture.click()
    QTest.keyPress(capture, Qt.Key_Control, Qt.ControlModifier)
    assert got[-1] == "Q" and "Ctrl" in capture.text() and capture.key() == "Q"
    QTest.keyRelease(capture, Qt.Key_Control)
    assert got[-1] == "Ctrl" and capture.key() == "Ctrl"
    capture.set_key("alt+x")
    assert capture.key() == "Alt+X" and capture.text() == "Alt+X"
    capture.click()
    QTest.keyClick(capture, Qt.Key_Escape, Qt.ControlModifier)
    assert capture.key() == "Alt+X"


def test_group_has_full_visual_settings(application, qt_app):
    from PySide6.QtCore import QPointF
    from PySide6.QtWidgets import QDoubleSpinBox, QPushButton

    from app.ui import i18n
    from app.ui.studio.events_editor import EventsEditor

    editor = EventsEditor()
    editor.resize(1100, 700)
    editor.show()
    model, inspector = editor.model, editor.inspector
    node_id = model.add_node("action.chat", QPointF(60, 80))
    model.edit(lambda doc: doc["groups"].append({"id": "g1", "title": "G", "color": "#5AC8FA", "enabled": True,
                                                  "rect": [0.0, 0.0, 400.0, 300.0]}))
    model.select([("groups", "g1")])
    qt_app.processEvents()
    group = model.item("groups", "g1")
    assert (group["fill"], group["border"], group["radius"]) == (8, 1, 12)

    def spins():
        return inspector.form_host.findChildren(QDoubleSpinBox)

    values = [s.value() for s in spins()]
    assert values[:3] == [8, 1, 12] and values[3:] == [0, 0, 400, 300]
    fill = spins()[0]
    fill.setValue(40)
    fill.editingFinished.emit()
    qt_app.processEvents()
    assert model.item("groups", "g1")["fill"] == 40
    assert editor.board.frames["g1"].data["fill"] == 40
    width = [s for s in spins() if s.prefix().startswith("W")][0]
    width.setValue(700)
    width.editingFinished.emit()
    qt_app.processEvents()
    assert model.item("groups", "g1")["rect"][2] == 700
    assert editor.board.frames["g1"].size[0] == 700
    left = [s for s in spins() if s.prefix().startswith("X")][0]
    left.setValue(100)
    left.editingFinished.emit()
    qt_app.processEvents()
    assert model.item("groups", "g1")["rect"][0] == 100 and model.node(node_id)["x"] == 160
    fit = [b for b in inspector.form_host.findChildren(QPushButton) if b.text() == i18n.t("events.group_fit")][0]
    fit.click()
    qt_app.processEvents()
    x, y, w, h = model.item("groups", "g1")["rect"]
    assert x <= model.node(node_id)["x"] <= x + w and y < model.node(node_id)["y"] and w < 700
    from app.ui.widgets.common import ColorButton

    picker = inspector.form_host.findChild(ColorButton)
    assert picker.color() == "#5AC8FA"
    picker.set_color("#FF6B6B")
    picker.colorChanged.emit(picker.color())
    qt_app.processEvents()
    assert model.item("groups", "g1")["color"] == "#FF6B6B"
    model.edit(lambda doc: model.item("groups", "g1").update(fill=999, border="x", radius=-5))
    from app.modules.events import canvas

    cleaned = canvas.normalize(model.doc)["groups"][0]
    assert (cleaned["fill"], cleaned["border"], cleaned["radius"]) == (60, 1, 0)
    editor.close()


def test_group_resizes_by_dragging_its_edges(application, qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from app.ui.studio.events_editor import EventsEditor

    editor = EventsEditor()
    editor.resize(1200, 800)
    editor.show()
    model, board = editor.model, editor.board
    model.edit(lambda doc: doc["groups"].append({"id": "g1", "title": "G", "color": "#5AC8FA", "enabled": True,
                                                  "rect": [0.0, 0.0, 400.0, 300.0]}))
    board.resetTransform()
    board.centerOn(200, 150)
    board.frames["g1"].setSelected(True)
    qt_app.processEvents()
    view = board.viewport()

    def drag(point, shift):
        start = board.mapFromScene(*point)
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(view, start + QPoint(*shift))
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, start + QPoint(*shift))
        qt_app.processEvents()
        return model.item("groups", "g1")["rect"]

    assert drag((400, 150), (60, 0)) == [0, 0, 460, 300]
    assert drag((0, 150), (-40, 0)) == [-40, 0, 500, 300]
    assert drag((230, 300), (0, 50)) == [-40, 0, 500, 350]
    assert drag((230, 0), (0, -30)) == [-40, -30, 500, 380]
    assert drag((-40, -30), (20, 20)) == [-20, -10, 480, 360]
    assert drag((-20, 350), (500, 0))[2] == 120
    editor.close()


def test_old_chat_binding_source_is_gone_and_stored_ones_become_manual(application):
    from app.studio import bindings, project as pj

    assert "chat" not in pj.PARAM_SOURCES
    assert all("chat" not in sources for sources in bindings.SOURCES_FOR_TYPE.values())
    stored = bindings.normalize_binding({"source": "chat", "chat": {"event": "command", "command": "!x"}})
    assert stored["source"] == "none" and "chat" not in stored
    assert bindings.is_manual(stored)


def test_mode_tours_highlight_every_part_and_are_translated(application, qt_app):
    import json
    from pathlib import Path

    from PySide6.QtCore import QRectF

    from app.i18n import studio as i18n_studio
    from app.ui.studio import tour, window as studio

    sm.update_settings({"studio-tour-events-done": False, "studio-tour-widgets-done": False})
    window = studio.open_studio(None, application.state)
    for mode, steps in tour.MODE_STEPS.items():
        window.show_mode(mode)
        qt_app.processEvents()
        window.start_tour()
        overlay = next(o for o in window.findChildren(tour.TourOverlay) if o.isVisible())
        assert overlay.steps == steps
        for index, (_, target, key) in enumerate(steps):
            overlay.go(index)
            qt_app.processEvents()
            for table in (i18n_studio.RU, i18n_studio.EN):
                assert f"tour.{key}_title" in table and f"tour.{key}_text" in table, key
            if target:
                assert overlay.hole is not None, f"{mode}: step {key} highlights {target}"
                assert QRectF(window.rect()).contains(overlay.hole)
                if target not in ("board", "view"):
                    assert not overlay.hole.intersects(QRectF(overlay.card.geometry())), f"{mode}: card over {target}"
        overlay.go(len(steps))
        qt_app.processEvents()
        assert sm.load_settings()["settings"][f"studio-tour-{mode}-done"] is True
    needed = [k for k in i18n_studio.EN if k.startswith(("tour.ev_", "tour.wd_", "lesson.graph", "lesson.widget"))]
    for file in Path("app/studio/locales").glob("*.json"):
        table = json.loads(file.read_text(encoding="utf-8"))
        assert all(table.get(k) for k in needed), file.stem
    window.close()


def test_events_and_widgets_lessons_complete_by_doing(application, qt_app):
    import json

    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QGuiApplication

    from app.ui.studio import window as studio
    from app.ui.studio.lessons import LESSON_MODES, LESSONS, start_lesson

    window = studio.open_studio(None, application.state)
    window.show_mode("events")
    window._fill_lessons_menu()
    assert [a.text() for a in window.lessons_menu.actions()] == [i18n_events_name("graph")]
    editor = window.mode_editors["events"]
    runner = start_lesson(window, "graph")
    assert window.mode == "events" and window.lesson_runner is runner and runner.mode == LESSON_MODES["graph"]

    def settle(step):
        for _ in range(3):
            runner._poll()
            qt_app.processEvents()
        assert runner.steps[runner.index][2] == f"graph_{step}", (runner.index, step)

    def advance(step):
        runner.go(step)

    settle(1)
    model = editor.model
    trigger = model.add_node("trigger.chat_command", QPointF(0, 0))
    runner._poll()
    runner.go(runner.index + 1)
    action = model.add_node("action.chat", QPointF(300, 0))
    runner._poll()
    runner.go(runner.index + 1)
    assert runner.steps[runner.index][2] == "graph_3" and not runner.steps[runner.index][3](runner)
    model.connect_ports(trigger, "exec", action, "exec")
    assert runner.steps[runner.index][3](runner)
    runner.go(3)
    assert not runner.steps[3][3](runner)
    model.edit(lambda doc: model.node(trigger)["props"].update(command="!lesson"))
    assert runner.steps[3][3](runner)
    runner.go(4)
    assert not runner.steps[4][3](runner)
    model.select([("node", trigger)])
    qt_app.processEvents()
    editor.inspector.test.click()
    assert runner.steps[4][3](runner)
    runner.go(5)
    assert not runner.steps[5][3](runner)
    model.select([("node", trigger), ("node", action)])
    editor.board.group_selection()
    assert runner.steps[5][3](runner)
    runner.stop()

    window.show_mode("widgets")
    window._fill_lessons_menu()
    assert len(window.lessons_menu.actions()) == 1
    widgets = window.mode_editors["widgets"]
    runner = start_lesson(window, "widget")
    assert not runner.steps[0][3](runner)
    widgets._new("alert")
    assert runner.steps[0][3](runner)
    runner.go(1)
    assert not runner.steps[1][3](runner)
    widgets.model.add_element("text")
    assert runner.steps[1][3](runner)
    runner.go(2)
    assert not runner.steps[2][3](runner)
    element = widgets.model.selected
    widgets.model.edit(lambda w: next(e for e in w["elements"] if e["id"] == element).update(template="hello"))
    assert runner.steps[2][3](runner)
    runner.go(3)
    assert not runner.steps[3][3](runner)
    QGuiApplication.clipboard().setText("http://127.0.0.1:8642/w/x")
    assert runner.steps[3][3](runner)
    window.show_mode("events")
    assert getattr(window, "lesson_runner", None) is None, "leaving the mode ends its lesson"
    assert "graph" in LESSONS and json.dumps(1)
    window.close()


def i18n_events_name(name):
    from app.ui import i18n

    return i18n.t(f"lesson.{name}_name")


def test_group_exports_and_imports_with_its_nodes(application, qt_app):
    from PySide6.QtCore import QPointF

    from app.modules.events import canvas
    from app.ui.studio.events_editor import BoardModel

    model = BoardModel()
    model.doc = canvas.normalize({"nodes": [
        {"id": "a", "type": "trigger.key", "x": 120, "y": 120}, {"id": "b", "type": "flow.if", "x": 400, "y": 140},
        {"id": "out", "type": "action.log", "x": 900, "y": 900}],
        "links": [{"from": ["a", "exec"], "to": ["b", "exec"]}, {"from": ["b", "yes"], "to": ["out", "exec"]}],
        "groups": [{"id": "g", "rect": [100, 100, 500, 300], "title": "Mine"}]})
    text = model.export_group("g")
    assert text is not None and model.export_group("nope") is None
    assert model.import_group("not json", QPointF(0, 0)) is None and model.import_group("{}", QPointF(0, 0)) is None
    before = len(model.doc["nodes"])
    new_id = model.import_group(text, QPointF(2000, 50))
    added = model.doc["nodes"][before:]
    assert len(added) == 2 and {n["type"] for n in added} == {"trigger.key", "flow.if"} and all(n["x"] >= 2000 for n in added)
    assert len(model.doc["links"]) == 3 and model.item("groups", new_id)["title"] == "Mine"
    assert not {n["id"] for n in added} & {"a", "b"}


def test_big_templates_bring_their_widget_and_valid_wires(application, qt_app):
    from PySide6.QtCore import QPointF

    from app.modules.events import canvas
    from app.modules.widgets import store

    window = _studio(application, qt_app, "bouncy")
    window.show_mode("events")
    qt_app.processEvents()
    editor = window.mode_editors["events"]
    for name in ("boss", "auction", "votes"):
        before = len(editor.model.doc["nodes"])
        editor.board.insert_template(name, QPointF(0, 0))
        assert len(editor.model.doc["nodes"]) > before + 20 and store.find(name) == name
    assert canvas.problems(editor.model.doc) == {}
    window.close()


def test_user_templates_save_import_insert_and_carry_their_widget(application, qt_app, tmp_path):
    from PySide6.QtCore import QPointF

    from app.modules.events import canvas, templates
    from app.modules.widgets import examples as widget_examples, store

    window = _studio(application, qt_app, "bouncy")
    window.show_mode("events")
    qt_app.processEvents()
    editor = window.mode_editors["events"]
    editor.board.insert_template("votes", QPointF(0, 0))
    group_id = editor.model.doc["groups"][-1]["id"]
    assert templates.list_user() == []
    template_id = editor.model.save_template(group_id, "My vote")
    assert template_id == "my-vote" and [t["title"] for t in templates.list_user()] == ["My vote"]
    assert editor.model.save_template(group_id, "My vote") == "my-vote-2"
    saved = templates.read(template_id)
    assert set(saved["widgets"]) == {"votes"} and len(saved["nodes"]) > 20

    editor.library.fill("")
    top = [editor.library.topLevelItem(i).text(0) for i in range(editor.library.topLevelItemCount())]
    assert i18n_text("events.my_templates") in top
    own = [editor.library.topLevelItem(i) for i in range(editor.library.topLevelItemCount())
           if editor.library.topLevelItem(i).text(0) == i18n_text("events.my_templates")][0]
    assert own.childCount() == 2 and own.child(0).data(0, 0x0100).startswith("usertemplate:")

    import shutil

    shutil.rmtree(store.folder("votes"))
    assert store.find("votes") is None
    before = len(editor.model.doc["nodes"])
    editor.board.insert_user_template(template_id, QPointF(5000, 0))
    assert len(editor.model.doc["nodes"]) == before + len(saved["nodes"]) and store.find("votes") == "votes"
    assert {p for found in canvas.problems(editor.model.doc).values() for p in found} == {"duplicate"}

    exported = tmp_path / "out.pgg"
    assert templates.export(template_id, exported) and templates.remove("my-vote-2")
    assert editor.import_template_file(str(exported)) == "my-vote-2"
    assert editor.import_template_file(str(tmp_path / "missing.pgg")) is None
    (tmp_path / "bad.pgg").write_text('{"nodes": []}', encoding="utf-8")
    assert editor.import_template_file(str(tmp_path / "bad.pgg")) is None
    assert templates.rename("my-vote-2", "Renamed") and templates.list_user()[0]["title"] == "My vote"
    assert widget_examples.ensure("votes") == "votes"
    window.close()


def i18n_text(key):
    from app.ui import i18n

    return i18n.t(key)


def test_mouse_wheel_tilt_and_side_buttons_do_nothing_on_the_event_board(application, qt_app):
    from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QWheelEvent
    from PySide6.QtWidgets import QApplication

    window = _studio(application, qt_app, "bouncy")
    window.show_mode("events")
    qt_app.processEvents()
    board = window.mode_editors["events"].board
    before = board.transform().m11()
    tilt = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(120, 0), Qt.NoButton, Qt.NoModifier,
                       Qt.NoScrollPhase, False)
    QApplication.sendEvent(board.viewport(), tilt)
    board.wheelEvent(tilt)
    assert board.transform().m11() == before
    for button in (Qt.BackButton, Qt.ForwardButton):
        for kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            press = QMouseEvent(kind, QPointF(50, 50), QPointF(50, 50), button, button, Qt.NoModifier)
            getattr(board, "mousePressEvent" if kind == QEvent.MouseButtonPress else "mouseReleaseEvent")(press)
            assert press.isAccepted()
    assert board.transform().m11() == before
    window.close()
