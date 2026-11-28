"""Group E of the Studio rework: the timeline."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from app.studio import project as pj
from app.ui import i18n
from conftest import open_scene, pump


def _timeline(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("animate")
    window.document.select("clip", "hop", focus=False)
    window.document.select("node", "avatar")
    pump(qt_app)
    return window, window.timeline.view


def test_frames_unit_ruler_time_field_and_frame_steps(application, qt_app):
    from app.ui.studio import cliptime

    window, view = _timeline(application, qt_app)
    panel = window.timeline
    assert cliptime.unit() == "ms" and panel.unit_button.text() == i18n.t("studio.unit_ms")
    panel.time_field.setValue(200)
    assert window.controller.playhead == 200, "the playhead's time can be typed"
    panel._toggle_unit()
    assert cliptime.unit() == "frames" and panel.unit_button.text() == i18n.t("studio.unit_frames")
    assert panel.time_field.value() == 6, "200 ms is frame 6 at 30 fps"
    panel.time_field.setValue(3)
    assert abs(window.controller.playhead - 100) < 0.01
    window._transport("next")
    assert abs(window.controller.playhead - 1000 / 30 * 4) < 0.01, "'.' steps one frame"
    assert view._snap(118, Qt.NoModifier) == cliptime.to_frame(118), "keys snap to frames"
    assert "/" in cliptime.headline(window.document.doc, window.controller.clip(), window.controller.playhead)
    panel._toggle_unit()


def test_key_shape_follows_its_easing(application, qt_app, monkeypatch):
    from app.ui.studio.timeline import TimelineView

    window, view = _timeline(application, qt_app)
    shapes = []
    monkeypatch.setattr(TimelineView, "_paint_key", staticmethod(lambda p, x, y, ease, r: shapes.append(ease)))
    clip = pj.find(window.document.doc["clips"], "hop")
    track = clip["tracks"][0]
    from app.ui.studio import edit_ops as ops

    ops.set_ease(window.document, "hop", [(track["node"], track["prop"], track["keys"][0]["t"])], "hold")
    shapes.clear()
    view.repaint()
    assert "hold" in shapes and any(s not in ("hold",) for s in shapes)


def test_layers_fold_and_each_property_row_has_a_key_toggle(application, qt_app):
    from app.ui.studio.timeline import KEY_COL, NAMES_W

    window, view = _timeline(application, qt_app)
    lines = view.lines()
    assert lines[0]["kind"] == "group" and all(line["kind"] == "track" for line in lines[1:])
    # the ◆ at the end of a row keys that property at the playhead
    window.controller.set_playhead(50)
    row = next(i for i, line in enumerate(lines) if line["kind"] == "track")
    track = lines[row]["track"]
    y = int(view.row_y(row) + 6)
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, QPoint(NAMES_W - KEY_COL // 2 - 2, y))
    assert window.controller.key_state(track["node"], track["prop"]) == "key"
    # the header's triangle folds the layer
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, QPoint(12, int(view.row_y(0) + 6)))
    assert [line["kind"] for line in view.lines()] == ["group"]
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, QPoint(12, int(view.row_y(0) + 6)))
    assert len(view.lines()) == len(lines)


def test_work_area_loops_playback_and_time_zoom(application, qt_app):
    window, view = _timeline(application, qt_app)
    controller = window.controller
    controller.set_playhead(100)
    window.actions_["work_start"].trigger()
    controller.set_playhead(200)
    window.actions_["work_end"].trigger()
    assert controller.work_area == (100.0, 200.0)
    controller.set_playhead(190)
    controller.loop = True
    controller.playing = True
    controller._last -= 0.03  # 30 ms pass
    controller._tick()
    assert 100 <= controller.playhead < 200, "playback wraps inside the work area"
    controller.playing = False
    window.actions_["work_clear"].trigger()
    assert controller.work_area is None

    scale = view._scale()
    view.zoom_time(1 / 1.5)
    assert view._scale() < scale
    window.timeline.view_fit()
    assert abs(view._scale() - scale) < 1e-6
