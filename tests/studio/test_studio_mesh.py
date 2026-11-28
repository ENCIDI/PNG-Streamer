"""The mesh: a base deformation that is the picture at rest, own meshes (edit,
trace, draw), shapes, the shape preview and the right-click menu."""
import copy

import numpy as np
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from app.studio import mesh as meshes
from app.ui.studio import edit_ops as ops, menus
from conftest import open_scene, pump


# --- the model -------------------------------------------------------------------------------
def test_old_grid_meshes_load_with_their_shapes():
    old = {"cols": 1, "rows": 1, "shapes": {"smile": [[0, 0], [0, 0], [5, 0], [0, -5]]}}
    mesh = meshes.normalize(old)
    assert mesh["points"] == [[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]]
    assert mesh["shapes"]["smile"][2] == [5.0, 0.0] and mesh["base"] == meshes.zeros(4)
    assert sorted(mesh["hull"]) == [0, 1, 2, 3] and len(mesh["triangles"]) == 2


def test_base_is_always_applied_and_shapes_by_weight():
    mesh = meshes.grid(1, 1)
    mesh["base"][3] = [4.0, 0.0]
    mesh["shapes"]["s"] = [[0, 0], [0, 0], [0, 0], [0, -10]]
    assert meshes.deformed_points(mesh, 20, 20, {})[3] == (24.0, 20.0)
    assert meshes.deformed_points(mesh, 20, 20, {"s": 0.5})[3] == (24.0, 15.0)


def test_triangles_cover_a_concave_outline_exactly():
    outline = [(0, 0), (100, 0), (100, 40), (40, 40), (40, 100), (0, 100)]
    points, hull = meshes.fill_outline(outline, 15, (100, 100))
    tris = meshes.triangulate(points, hull, (100, 100))
    px = [(p[0] * 100, p[1] * 100) for p in points]
    area = sum(abs(meshes._cross(px[a], px[b], px[c])) / 2 for a, b, c in tris)
    assert len(points) > len(outline), "points inside the outline"
    assert abs(area - (100 * 40 + 40 * 60)) < 1e-6, "nothing outside the L, no holes inside"


def test_adding_outside_extends_the_outline_and_deleting_keeps_three():
    mesh = meshes.grid(1, 1)
    bigger, index = meshes.add_point(mesh, (1.5, 0.5), (10, 10))
    assert index in bigger["hull"] and len(bigger["triangles"]) == 3
    assert meshes.delete_points(bigger, [0, 1], (10, 10)) is not None
    assert meshes.delete_points(mesh, [0, 1], (10, 10)) is None, "an outline needs three points"


def test_new_points_keep_the_picture_as_it_is():
    mesh = meshes.grid(1, 1)
    mesh["base"] = [[0, 0], [10, 0], [0, 0], [10, 0]]
    split, index = meshes.split_edge(mesh, 0, 1, 0.5, (20, 20))
    assert split["base"][index] == [5.0, 0.0]
    added, index = meshes.add_point(mesh, (0.5, 0.5), (20, 20))
    assert added["base"][index] == [5.0, 0.0]


def test_tracing_follows_the_visible_part():
    alpha = np.zeros((200, 300), np.uint8)
    yy, xx = np.mgrid[:200, :300]
    alpha[((xx - 150) ** 2 + (yy - 100) ** 2) < 60 ** 2] = 255
    outline = meshes.trace_outline(alpha, margin=4)
    assert outline and meshes.is_simple(outline) and len(outline) <= 48
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    assert 80 <= min(xs) < 92 and 208 < max(xs) <= 220 and 30 <= min(ys) < 42
    assert meshes.trace_outline(np.zeros((50, 50), np.uint8)) is None


def test_render_items_carry_triangles(application, qt_app):
    window = open_scene(application, qt_app, "classic")
    window.show_page("rig")
    doc = window.document
    ops.enable_mesh(doc, "avatar", True)
    pump(qt_app)
    item = next(i for i in window.controller.frame["items"] if i["node"] == "avatar")
    assert len(item["mesh"]["tris"]) == 32 * 3 and len(item["mesh"]["src"]) == len(item["mesh"]["pts"]) == 50
    window.close()


# --- shapes ----------------------------------------------------------------------------------
def test_shape_rename_apply_and_delete_follow_the_keys(application, qt_app):
    window = open_scene(application, qt_app, "classic")
    doc = window.document
    ops.enable_mesh(doc, "avatar", True)
    name = ops.add_shape(doc, "avatar", "smile")
    mesh = copy.deepcopy(doc.get(("nodes", "avatar", "mesh")))  # get() is the live scene
    mesh["shapes"][name][12] = [0.0, -8.0]
    ops.set_mesh(doc, "avatar", mesh)
    clip = doc.doc["clips"][0]["id"]
    ops.set_key(doc, clip, "avatar", "shape:smile", 0, 1.0)
    renamed = ops.rename_shape(doc, "avatar", "smile", "grin")
    assert renamed == "grin" and any(t["prop"] == "shape:grin" for t in doc.get(("clips", clip, "tracks")))
    ops.apply_shape(doc, "avatar", "grin")
    mesh = doc.get(("nodes", "avatar", "mesh"))
    assert mesh["base"][12] == [0.0, -8.0] and "grin" not in mesh["shapes"], "applied: the picture keeps it"
    assert not any(t["prop"] == "shape:grin" for t in doc.get(("clips", clip, "tracks"))), "its keys go too"
    doc.undo_stack.undo()
    assert "grin" in doc.get(("nodes", "avatar", "mesh", "shapes")), "one undo step"
    ops.delete_shape(doc, "avatar", "grin")
    assert not any(t["prop"].startswith("shape:") for t in doc.get(("clips", clip, "tracks")))
    window.close()


# --- the two holes: what is sculpted shows where it should -------------------------------------
def _mesh_scene(application, qt_app):
    window = open_scene(application, qt_app, "classic")
    window.show_page("rig")
    doc = window.document
    doc.select("node", "avatar")
    window.set_tool("mesh")
    window.mesh_actions.toggle(True)
    pump(qt_app)
    return window, doc


def _shown(window, index):
    item = next(i for i in window.controller.frame["items"] if i["node"] == "avatar")
    return item["mesh"]["pts"][index * 2], item["mesh"]["pts"][index * 2 + 1]


def test_base_edits_stay_with_any_tool_and_page(application, qt_app):
    window, doc = _mesh_scene(application, qt_app)
    source = next(i for i in window.controller.frame["items"] if i["node"] == "avatar")["mesh"]["src"][24:26]
    mesh = copy.deepcopy(doc.get(("nodes", "avatar", "mesh")))  # get() is the live scene
    mesh["base"][12] = [15.0, 0.0]
    ops.set_mesh(doc, "avatar", mesh)
    pump(qt_app)
    assert _shown(window, 12)[0] == source[0] + 15
    window.set_tool("select")
    pump(qt_app)
    assert _shown(window, 12)[0] == source[0] + 15, "another tool: the base is still applied"
    window.show_page("animate")
    pump(qt_app)
    assert _shown(window, 12)[0] == source[0] + 15, "Animation shows the base too"
    window.close()


def test_a_shape_is_previewed_only_while_sculpted(application, qt_app):
    window, doc = _mesh_scene(application, qt_app)
    name = ops.add_shape(doc, "avatar", "smile")
    mesh = copy.deepcopy(doc.get(("nodes", "avatar", "mesh")))  # get() is the live scene
    mesh["shapes"][name][12] = [0.0, -20.0]
    ops.set_mesh(doc, "avatar", mesh)
    window.mesh_actions.set_target(name)
    pump(qt_app)
    rest_y = next(i for i in window.controller.frame["items"] if i["node"] == "avatar")["mesh"]["src"][25]
    assert window.controller.preview_shape == ("avatar", name)
    assert _shown(window, 12)[1] == rest_y - 20, "sculpting: the shape at 100 %"
    window.set_tool("select")
    pump(qt_app)
    assert window.controller.preview_shape is None and _shown(window, 12)[1] == rest_y
    window.set_tool("mesh")
    pump(qt_app)
    window.show_page("animate")  # straight from sculpting (the old leak)
    pump(qt_app)
    assert window.controller.preview_shape is None
    assert _shown(window, 12)[1] == rest_y, "Animation shows the shape by its keys only"
    window.close()


# --- editing the mesh on the canvas --------------------------------------------------------------
def test_edit_mode_adds_splits_and_deletes_points(application, qt_app):
    window, doc = _mesh_scene(application, qt_app)
    canvas = window.canvas
    window.mesh_actions.set_mode("edit")
    pump(qt_app)
    count = len(doc.get(("nodes", "avatar", "mesh", "points")))
    points = canvas.mesh.widget_points()
    inside = ((points[6] + points[12]) / 2 + QPointF(3, -4)).toPoint()  # within a cell, off the edges
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, inside)
    assert len(doc.get(("nodes", "avatar", "mesh", "points"))) == count + 1, "a click adds a point"
    pump(qt_app)
    points = canvas.mesh.widget_points()
    edge = ((points[0] + points[1]) / 2).toPoint()
    QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, edge)
    mesh = doc.get(("nodes", "avatar", "mesh"))
    assert len(mesh["points"]) == count + 2 and (count + 1) in mesh["hull"], "an outline edge split: the outline grows"
    pump(qt_app)
    QTest.keyClick(canvas, Qt.Key_Delete)
    assert len(doc.get(("nodes", "avatar", "mesh", "points"))) == count + 1
    assert doc.get(("nodes", "avatar")) is not None, "Delete removes mesh points, never the layer"
    window.close()


def test_drawing_an_outline_builds_a_mesh(application, qt_app):
    window, doc = _mesh_scene(application, qt_app)
    window.mesh_actions.toggle(False)
    canvas = window.canvas
    window.mesh_actions.draw()
    pump(qt_app)
    center = QPointF(canvas.width() / 2, canvas.height() / 2)
    for dx, dy in ((-150, -150), (150, -150), (150, 150), (-150, 150)):
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, (center + QPointF(dx, dy)).toPoint())
    assert len(canvas.mesh.drawing) == 4
    QTest.keyClick(canvas, Qt.Key_Return)
    mesh = doc.get(("nodes", "avatar", "mesh"))
    assert canvas.mesh.drawing is None and mesh and len(mesh["hull"]) == 4
    assert len(mesh["points"]) > 4, "points inside the outline"
    window.close()


def test_trace_from_the_picture(application, qt_app):
    window, doc = _mesh_scene(application, qt_app)
    assert window.mesh_actions.trace()
    mesh = doc.get(("nodes", "avatar", "mesh"))
    assert len(mesh["hull"]) >= 6 and meshes.is_simple([mesh["points"][i] for i in mesh["hull"]])
    window.close()


# --- the right-click menu ----------------------------------------------------------------------
def _menu_texts(window, monkeypatch, hit, point=QPointF(10, 10)):
    shown = []
    monkeypatch.setattr(menus, "popup", lambda menu, position: shown.append(menu))
    window.mesh_actions.menu(QPoint(0, 0), (hit, point))
    menu = shown[-1]

    def texts(m):
        result = {}
        for action in m.actions():
            if action.menu() is not None:
                result[action.text()] = texts(action.menu())
            elif action.text():
                result[action.text()] = action
        return result

    return texts(menu)


def test_mesh_menu_offers_what_fits_the_spot(application, qt_app, monkeypatch):
    from app.ui import i18n

    window, doc = _mesh_scene(application, qt_app)
    canvas = window.canvas
    canvas.mesh.selection = {3}
    point_menu = _menu_texts(window, monkeypatch, ("point", 3))
    assert i18n.t("mesh.delete_points") in point_menu and i18n.t("mesh.reset_points") in point_menu
    assert i18n.t("mesh.layer_menu") in point_menu, "the layer's own actions are one step away"
    edge_menu = _menu_texts(window, monkeypatch, ("edge", (0, 1, 0.5)))
    edge_menu[i18n.t("mesh.split_edge")].trigger()
    assert len(doc.get(("nodes", "avatar", "mesh", "points"))) == 26
    empty = _menu_texts(window, monkeypatch, ("mesh", None))
    targets = empty[i18n.t("mesh.target")]
    targets[i18n.t("studio.add_shape") + "…"]  # noqa: B018 - it is offered
    monkeypatch.setattr("app.ui.widgets.dialogs.prompt_text", lambda *a, **k: "blink")
    targets[i18n.t("studio.add_shape") + "…"].trigger()
    assert window.mesh_actions.shape() == "blink"
    with_shape = _menu_texts(window, monkeypatch, ("mesh", None))
    with_shape[i18n.t("mesh.apply_shape")].trigger()
    assert window.mesh_actions.shape() is None and "blink" not in doc.get(("nodes", "avatar", "mesh", "shapes"))
    modes = _menu_texts(window, monkeypatch, ("mesh", None))[i18n.t("mesh.mode")]
    modes[i18n.t("mesh.mode_edit_name")].trigger()
    assert canvas.mesh_mode == "edit"
    window.mesh_actions.toggle(False)
    off = _menu_texts(window, monkeypatch, ("none", None))
    assert i18n.t("mesh.trace") in off and i18n.t("mesh.draw") in off
    window.mesh_actions.draw()
    drawing = _menu_texts(window, monkeypatch, ("drawing", None))
    assert not drawing[i18n.t("mesh.finish_outline")].isEnabled(), "fewer than three points"
    drawing[i18n.t("mesh.cancel_outline")].trigger()
    assert canvas.mesh.drawing is None
    window.close()


def test_layer_actions_in_the_mesh_menu_act_on_the_layer(application, qt_app, monkeypatch):
    from app.ui import i18n

    window, doc = _mesh_scene(application, qt_app)
    window.canvas.mesh.selection = {3}
    layer = _menu_texts(window, monkeypatch, ("point", 3))[i18n.t("mesh.layer_menu")]
    layer[window.actions_["duplicate"].text()].trigger()
    assert len(doc.doc["nodes"]) == 2, "Duplicate copies the layer, not mesh points"
    window.close()
