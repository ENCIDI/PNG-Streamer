"""Group A of the Studio rework: traps that change or hide work."""
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QScrollArea

from app.modules import storage_manager as sm
from app.ui import i18n
from conftest import open_scene, pump


def _node_point(window):
    """A point on the avatar layer in the viewer."""
    canvas = window.canvas
    canvas.fit()
    doc = window.document.doc
    point = canvas.to_widget(doc["canvas"]["w"] * 0.6, doc["canvas"]["h"] * 0.75)
    return QPoint(int(point.x()), int(point.y()))


# --- A1: the viewer edits only on Rig and Animation ---------------------------------------
def test_viewer_is_read_only_outside_rig_and_animation(application, qt_app):
    window = open_scene(application, qt_app)
    doc = window.document
    for page, editable in (("rig", True), ("animate", True), ("media", False), ("logic", False), ("test", False)):
        window.show_page(page)
        pump(qt_app)
        assert window.canvas.editable is editable, page

    window.show_page("test")
    doc.select("node", "avatar")
    pump(qt_app)
    x0 = doc.get(("nodes", "avatar", "x"))
    start = _node_point(window)
    QTest.mousePress(window.canvas, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(window.canvas, start + QPoint(60, 0))
    QTest.mouseRelease(window.canvas, Qt.LeftButton, Qt.NoModifier, start + QPoint(60, 0))
    assert doc.get(("nodes", "avatar", "x")) == x0, "a drag on Test must not move the rig"
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, Qt.Key_Delete)
    QTest.keyClick(window.canvas, Qt.Key_Right)
    assert doc.exists(("nodes", "avatar")) and doc.get(("nodes", "avatar", "x")) == x0
    assert window.canvas._drag is None

    window.show_page("rig")
    pump(qt_app)
    start = _node_point(window)
    QTest.mousePress(window.canvas, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(window.canvas, start + QPoint(40, 0))
    QTest.mouseRelease(window.canvas, Qt.LeftButton, Qt.NoModifier, start + QPoint(40, 0))
    assert doc.get(("nodes", "avatar", "x")) != x0, "Rig still edits"


# --- A2: auto-key is off and keys have one place in the inspector -------------------------
def test_auto_key_starts_off_and_inspector_has_no_extra_key_button(application, qt_app):
    window = open_scene(application, qt_app)
    assert window.controller.auto_key is False and not window.auto_key_button.isChecked()
    window.show_page("animate")
    window.document.select("clip", "hop", focus=False)
    window.document.select("node", "avatar")
    pump(qt_app)
    texts = [b.text().strip() for b in window.inspector.widget().findChildren(QPushButton)]
    assert i18n.t("keys.key_transform") not in texts
    assert window.key_button.isVisible(), "the viewer's Key button (I) stays"


# --- A3: clips driven by an input are shown in % of the input -----------------------------
def test_driven_clip_positions_are_percent_of_the_input(application, qt_app):
    from app.studio import project as pj
    from app.ui.studio import cliptime
    from app.ui.studio.clip_bin import ClipBin

    window = open_scene(application, qt_app)
    doc = window.document
    voice = pj.find(doc.doc["clips"], "voice")
    assert voice["driver"], "the sample's voice clip follows the volume"
    assert cliptime.position(doc.doc, voice, voice["duration"] * 0.3) == "30 %"
    hop = pj.find(doc.doc["clips"], "hop")
    assert cliptime.position(doc.doc, hop, 120) == "120 " + i18n.t("studio.unit_ms")
    volume_name = pj.find(doc.doc["params"], voice["driver"])["name"]
    assert volume_name in cliptime.headline(doc.doc, voice, 0)

    window.show_page("animate")
    bin_ = window.findChild(ClipBin)
    texts = [bin_.list.item(i).text() for i in range(bin_.list.count())]
    assert any(volume_name in text for text in texts), texts

    # the key inspector edits the key's position in % too
    track = next(t for t in voice["tracks"] if t["keys"])
    key = track["keys"][-1]
    doc.select("clip", "voice", focus=False)
    doc.select("keys", {(track["node"], track["prop"], key["t"])})
    pump(qt_app)
    from PySide6.QtWidgets import QDoubleSpinBox

    time_field = next(w for w in window.inspector.widget().findChildren(QDoubleSpinBox) if w.suffix().strip() == "%")
    assert time_field.maximum() == 100
    time_field.setValue(50)
    voice = pj.find(doc.doc["clips"], "voice")
    times = [k["t"] for k in next(t for t in voice["tracks"] if t["node"] == track["node"] and t["prop"] == track["prop"])["keys"]]
    assert round(voice["duration"] / 2) in times


# --- A4: a scene made from frames explains how to get real layers -------------------------
def test_frames_scene_shows_the_layers_notice(application, qt_app):
    from app.studio import project as pj
    from app.ui.studio.hierarchy import frames_only

    window = open_scene(application, qt_app)
    window.show_page("rig")
    pump(qt_app)
    assert frames_only(window.document.doc)
    notice = window.hierarchy.frames_notice
    assert notice.isVisible()
    window.hierarchy.hide_frames_notice()
    assert not notice.isVisible()
    assert window.scene_id in sm.load_settings()["settings"]["studio-frames-tip-hidden"]
    window.hierarchy.rebuild()
    assert not notice.isVisible(), "stays hidden for this scene"

    layered = pj.normalize({"assets": [{"id": "a", "file": "a.png", "w": 10, "h": 10},
                                       {"id": "b", "file": "b.png", "w": 10, "h": 10}],
                            "nodes": [{"id": "head", "sprite": "a"}, {"id": "mouth", "sprite": "b"}]})
    assert not frames_only(layered)


# --- A5: each page's inspector shows what that page edits ---------------------------------
def test_inspector_follows_the_page(application, qt_app):
    window = open_scene(application, qt_app)
    doc = window.document
    window.show_page("rig")
    doc.select("node", "avatar")
    window.show_page("logic")
    pump(qt_app)
    assert doc.focus in ("state", "machine", "transition", "param")
    window.show_page("rig")
    pump(qt_app)
    assert doc.focus == "node" and doc.selected("node") == "avatar"


# --- A6: one microphone level, the simulation only on Test --------------------------------
def test_simulation_only_on_test_and_one_mic_level(application, qt_app):
    from conftest import wait_for

    window = open_scene(application, qt_app)
    params = window.params
    window.show_page("logic")
    pump(qt_app)
    assert not params.sim.isVisible()
    window.show_page("test")
    pump(qt_app)
    assert params.sim.isVisible()
    assert window.controller.live_mic
    assert wait_for(lambda: params.volume.value() == 50), "the slider shows the live microphone (50 in tests)"
    volume_row = params.rows["volume"]
    assert volume_row.source.text() == i18n.t("studio.type_number") + " · " + i18n.t("studio.source_mic_volume")
    start_row = params.rows["voice_start"]
    assert start_row.source.text() == i18n.t("studio.type_trigger"), "no 'Phrase start · Phrase start'"
    scroll = params.findChild(QScrollArea)
    assert scroll.widget().minimumSizeHint().width() <= scroll.viewport().width(), "nothing is cut on the right"
    assert not volume_row.control.isEnabled(), "an input driven by the mic is not dragged by hand"
