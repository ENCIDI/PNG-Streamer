"""Group D of the Studio rework: layers and the Media page."""
from app.ui import i18n
from conftest import open_scene, pump


def _rig(application, qt_app):
    window = open_scene(application, qt_app)
    window.show_page("rig")
    window.document.select("node", "avatar")
    pump(qt_app)
    return window


def test_layers_show_eye_and_lock_first_and_a_thumbnail(application, qt_app):
    window = _rig(application, qt_app)
    tree = window.hierarchy.tree
    header = tree.header()
    assert [header.logicalIndex(v) for v in range(3)] == [1, 2, 0], "eye, lock, then the name"
    item = window.hierarchy._items["avatar"]
    icon = item.icon(0)
    assert not icon.isNull()
    image = icon.pixmap(24, 24).toImage()
    assert any(image.pixelColor(x, y).alpha() > 0 for x in range(0, 24, 3) for y in range(0, 24, 3)), "the layer's own picture"


def test_blend_and_opacity_above_the_layers(application, qt_app):
    window = _rig(application, qt_app)
    panel, doc = window.hierarchy, window.document
    assert panel.props_bar.isVisible()
    panel.opacity.setValue(40)
    assert doc.get(("nodes", "avatar", "opacity")) == 0.4
    panel.blend.setCurrentIndex(panel.blend.findData("multiply"))
    assert doc.get(("nodes", "avatar", "blend")) == "multiply"
    doc.undo_stack.undo()
    assert doc.get(("nodes", "avatar", "blend")) == "normal"
    assert panel.blend.currentData() == "normal", "the bar follows undo"
    # the inspector does not repeat the blend mode nor a numeric draw order on Rig
    from PySide6.QtWidgets import QLabel

    texts = {label.text() for label in window.inspector.widget().findChildren(QLabel)}
    assert i18n.t("studio.blend") not in texts and i18n.t("studio.z") not in texts
    window.show_page("animate")
    pump(qt_app)
    assert not panel.props_bar.isVisible()


def test_media_scene_info_and_unused_images(application, qt_app):
    from PySide6.QtWidgets import QLabel

    window = open_scene(application, qt_app)
    window.show_page("media")
    pump(qt_app)
    info = window.scene_info
    texts = [label.text() for label in info.findChildren(QLabel) if label.isVisible()]
    assert i18n.t("library.info_canvas") in texts and info.title.text()
    assert info.preview.pixmap() is not None and not info.preview.pixmap().isNull()
    assets = window.assets.list
    texts = [assets.item(i).text() for i in range(assets.count())]
    unused = [t for t in texts if i18n.t("studio.asset_unused") in t]
    used = [t for t in texts if i18n.t("studio.asset_unused") not in t]
    assert used and texts.index(used[0]) < (texts.index(unused[0]) if unused else len(texts)), "used images first"
