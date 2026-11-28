"""Group C of the Studio rework. C0: Rig builds the avatar, Animation only animates it
(Spine's Setup / Animate split)."""
from PySide6.QtWidgets import QLabel, QPushButton

from app.studio import project as pj
from app.ui import i18n
from conftest import open_scene, pump


def _animate(application, qt_app, clip="hop"):
    window = open_scene(application, qt_app)
    window.show_page("animate")
    window.document.select("clip", clip, focus=False)
    window.document.select("node", "avatar")
    window.controller.set_playhead(100)
    pump(qt_app)
    return window


def test_animation_never_changes_the_rest_pose(application, qt_app):
    window = _animate(application, qt_app)
    doc, controller = window.document, window.controller
    rest = doc.get(("nodes", "avatar", "opacity"))
    controller.edit_props("avatar", {"opacity": 0.3})
    assert doc.get(("nodes", "avatar", "opacity")) == rest
    assert controller.current_value("avatar", "opacity") == 0.3, "shown in the viewer and the inspector"
    item = next(i for i in controller.frame["items"] if i["node"] == "avatar")
    assert abs(item["o"] - 0.3) < 1e-6, "the viewer draws the unrecorded value"
    assert window.statusBar().currentMessage() == i18n.t("keys.pending_status")
    controller.set_playhead(200)
    assert not controller.pending and controller.current_value("avatar", "opacity") == rest
    assert window.statusBar().currentMessage() == ""

    # moving several layers at once follows the same rule
    controller.edit_many({"avatar": {"rotation": 7.0}})
    assert doc.get(("nodes", "avatar", "rotation")) == 0.0 and controller.is_pending("avatar", "rotation")
    window.show_page("rig")
    assert not controller.pending, "leaving Animation drops unrecorded changes"


def test_unrecorded_changes_are_keyed_by_i_and_by_the_orange_diamond(application, qt_app):
    window = _animate(application, qt_app)
    controller = window.controller
    controller.edit_props("avatar", {"opacity": 0.4, "rotation": 9.0})
    window._key_selected()  # the I key
    clip = pj.find(window.document.doc["clips"], "hop")
    tracks = {t["prop"]: t for t in clip["tracks"] if t["node"] == "avatar"}
    assert any(k["t"] == 100 and k["v"] == 0.4 for k in tracks["opacity"]["keys"])
    assert any(k["t"] == 100 and k["v"] == 9.0 for k in tracks["rotation"]["keys"])
    assert not controller.pending

    controller.edit_props("avatar", {"tint_amount": 0.6})
    assert controller.key_state("avatar", "tint_amount") == "pending"
    controller.toggle_key("avatar", "tint_amount")
    assert controller.key_state("avatar", "tint_amount") == "key"


def test_animation_shows_only_animatable_properties(application, qt_app):
    window = _animate(application, qt_app)
    pump(qt_app)
    holder = window.inspector.widget()
    texts = {label.text() for label in holder.findChildren(QLabel)}
    assert i18n.t("studio.pivot_share") not in texts and i18n.t("studio.blend") not in texts and i18n.t("studio.name") not in texts
    assert i18n.t("studio.rig_settings_hint") in texts
    to_rig = next(b for b in holder.findChildren(QPushButton) if b.text().strip() == i18n.t("studio.edit_in_rig"))
    to_rig.click()
    pump(qt_app)
    assert window.page == "rig"
    holder = window.inspector.widget()
    texts = {label.text() for label in holder.findChildren(QLabel)}
    assert i18n.t("studio.pivot_share") in texts
    assert window.hierarchy.props_bar.isVisible(), "blending and opacity sit above the layers on Rig"


def test_animation_cannot_change_how_the_avatar_is_built(application, qt_app):
    window = _animate(application, qt_app)
    doc = window.document
    for name in ("import_layers", "add_group", "layer_top", "layer_up", "tool_pivot", "tool_mesh"):
        assert not window.actions_[name].isEnabled(), name
    assert not window.hierarchy.tool_bar.isVisible()
    window.set_tool("pivot")
    assert window.tool != "pivot"
    count = len(doc.doc["nodes"])
    window._edit_layers("duplicate")
    window._edit_layers("delete")
    assert len(doc.doc["nodes"]) == count
    window.show_page("rig")
    pump(qt_app)
    assert window.hierarchy.tool_bar.isVisible() and window.actions_["tool_pivot"].isEnabled()


# --- C13-15: the viewer --------------------------------------------------------------------------
def _rig(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    window.document.select("node", "avatar")
    pump(qt_app)
    window.canvas.fit()
    return window


def test_viewer_draws_transparency_as_a_checkerboard(application, qt_app):
    from PySide6.QtGui import QImage

    window = _rig(application, qt_app)
    canvas = window.canvas
    image = QImage(canvas.size(), QImage.Format_ARGB32)
    canvas.render(image)
    doc = window.document.doc
    # a see-through corner of the canvas: two neighbouring cells differ
    corner = canvas.to_widget(2, 2)
    a = image.pixelColor(int(corner.x()) + 2, int(corner.y()) + 2)
    b = image.pixelColor(int(corner.x()) + 2 + 8, int(corner.y()) + 2)
    assert a != b, "checkerboard cells alternate"
    assert doc


def test_rulers_toggle_and_show_canvas_pixels(application, qt_app):
    window = _rig(application, qt_app)
    canvas = window.canvas
    assert canvas.rulers and window.actions_["rulers"].isChecked()
    left_with = canvas.offset.x()
    window.actions_["rulers"].setChecked(False)
    assert not canvas.rulers
    assert canvas.offset.x() < left_with, "without rulers the fitted canvas moves into their place"
    window.actions_["rulers"].setChecked(True)
    from app.modules import storage_manager as sm

    assert sm.load_settings()["settings"]["studio-rulers"] is True


def test_eight_handles_edges_scale_one_axis_and_corners_rotate_outside(application, qt_app):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest

    window = _rig(application, qt_app)
    canvas, controller = window.canvas, window.controller
    node = pj.find(window.document.doc["nodes"], "avatar")
    outline = canvas._outline(node)
    handles = canvas._handles(outline)
    assert len(handles) == 8
    for index, handle in enumerate(handles):
        assert canvas._hit_handle(handle, "avatar") == ("scale", index)

    # the right edge's middle: width only
    start = handles[5].toPoint()
    sx, sy = controller.current_value("avatar", "scale_x"), controller.current_value("avatar", "scale_y")
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(canvas, start + QPoint(40, 0))
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, start + QPoint(40, 0))
    assert controller.current_value("avatar", "scale_x") != sx
    assert controller.current_value("avatar", "scale_y") == sy

    # just outside the top-right corner: rotate
    outline = canvas._outline(pj.find(window.document.doc["nodes"], "avatar"))
    corner = outline[1]
    outside = corner + QPointF(12, -12)
    assert canvas._hit_handle(outside, "avatar") == ("rotate", None)
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, outside.toPoint())
    QTest.mouseMove(canvas, (outside + QPointF(0, 60)).toPoint())
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, (outside + QPointF(0, 60)).toPoint())
    assert abs(controller.current_value("avatar", "rotation")) > 1
