"""Nothing is cut off or covered when the Studio's columns are squeezed: every page,
side columns as narrow as they go and as wide as they go, at the smallest window."""
import pytest
from PySide6.QtCore import Qt

from app.ui import i18n
from clip_check import clipped
from conftest import open_scene, pump


def _squeeze(window, qt_app, wide: bool) -> list:
    docks = [d for d in window.docks.values() if d.isVisible() and not d.isFloating()]
    sides = [d for d in docks if window.dockWidgetArea(d) in (Qt.LeftDockWidgetArea, Qt.RightDockWidgetArea)]
    window.resizeDocks(sides, [5000 if wide else 1] * len(sides), Qt.Horizontal)
    pump(qt_app, 10)
    problems = []
    shown = [w for w in docks + [window.centralWidget()] if w.isVisible() and w.x() >= 0 and w.y() >= 0]
    for index, first in enumerate(shown):
        for second in shown[index + 1:]:
            overlap = first.geometry().intersected(second.geometry())
            if overlap.width() > 2 and overlap.height() > 2:
                problems.append(f"{getattr(first, 'key', 'viewer')} covers {getattr(second, 'key', 'viewer')}")
    for widget in shown:
        problems += [f"{getattr(widget, 'key', 'viewer')}: {p}" for p in clipped(widget)]
    return problems


@pytest.mark.parametrize("language", ["ru", "de"])
@pytest.mark.parametrize("wide", [False, True], ids=["narrow-columns", "wide-columns"])
def test_nothing_is_cut_in_narrow_panels(application, qt_app, language, wide):
    i18n.set_language(language)
    window = open_scene(application, qt_app)
    window.resize(window.minimumSize())
    pump(qt_app)
    doc = window.document
    states = [
        ("rig", lambda: doc.select("node", "avatar")),
        ("rig", lambda: window.set_tool("mesh")),
        ("animate", lambda: (window.set_tool("select"), doc.select("clip", doc.doc["clips"][0]["id"], focus=False),
                             doc.select("node", "avatar"))),
        ("logic", lambda: doc.select("param", doc.doc["params"][0]["id"])),
        ("logic", lambda: doc.select("state", doc.doc["machines"][0]["states"][0]["id"])),
        ("test", lambda: None),
        ("media", lambda: None),
    ]
    problems = []
    for page, prepare in states:
        window.show_page(page)
        prepare()
        pump(qt_app)
        problems += [f"{page}: {p}" for p in _squeeze(window, qt_app, wide)]
    assert not problems, "\n".join(problems)
    window.close()


def test_advanced_profile_card_is_not_stretched(application, qt_app):
    """The scene card is as tall as what it holds, not as the (taller) simple-mode page."""
    from app.modules import storage_manager as sm
    from app.studio import convert
    from app.ui.screens.images import ImagesScreen

    profile = sm.get_profile_by_id(1)
    profile["avatar"] = convert.create_from_simple(profile, "bouncy")
    profile["mode"] = "advanced"
    sm.update_profile(profile)
    window = application.window
    index = next(i for i, s in enumerate(window.screens) if isinstance(s, ImagesScreen))
    window.show_page(index)
    screen = window.screens[index]
    screen.reload()
    pump(qt_app, 20)
    assert screen._mode == "advanced"
    card = screen.studio_card
    assert card.height() <= card.sizeHint().height() + 4, "no empty space under the buttons"
    assert not screen.simple_page.isVisible() and screen.advanced_page.isVisible()
    screen._switch_mode("simple")
    pump(qt_app, 10)
    assert screen.simple_page.isVisible() and not screen.advanced_page.isVisible()
