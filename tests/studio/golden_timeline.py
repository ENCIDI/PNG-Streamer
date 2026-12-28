import copy

from PySide6.QtCore import QPoint, QPointF

from app.ui.studio import menus
from app.ui.widgets import dialogs
from golden_util import canon, digest
from conftest import open_scene, pump


def structure(menu):
    result = []
    for action in menu.actions():
        if action.isSeparator():
            result.append("-")
            continue
        shortcut = action.shortcut().toString()
        entry = [action.text(), action.isEnabled(), action.isCheckable(), action.isChecked(), shortcut,
                 not action.icon().isNull()]
        if action.menu() is not None:
            entry.append(structure(action.menu()))
        result.append(entry)
    return result


def leaves(menu):
    found = []
    for action in menu.actions():
        if action.menu() is not None:
            found.extend(leaves(action.menu()))
        elif not action.isSeparator() and action.isEnabled():
            found.append(action)
    return found


def state(window, view):
    document = window.document
    return digest([document.doc, document.selection, sorted(view.folded), window.controller.work_area,
                   window.controller.playhead, len(view.clipboard), view.ms_per_px])


def scenarios(view, window):
    from app.ui.studio.timeline import MARKERS_H, NAMES_W, RULER_H

    clip = window.controller.clip()
    lines = view.lines()
    group = next(i for i, line in enumerate(lines) if line["kind"] == "group")
    track_row = next(i for i, line in enumerate(lines) if line["kind"] == "track")
    track = lines[track_row]["track"]
    key = track["keys"][0]
    key_point = QPointF(view.x_of(key["t"]), view.row_y(track_row) + 6)
    marker_y = RULER_H + MARKERS_H / 2
    out = {}
    out["ruler"] = (QPointF(view.x_of(200), 5), {})
    out["ruler_tiny"] = (QPointF(view.x_of(10), 5), {})
    out["ruler_work"] = (QPointF(view.x_of(900), 5), {"work": (100.0, 400.0)})
    out["marker_empty"] = (QPointF(view.x_of(300), marker_y), {})
    out["marker_hit"] = (QPointF(view.x_of(300), marker_y), {"marker": 300})
    out["marker_fired"] = (QPointF(view.x_of(300), marker_y), {"marker": 300, "fire": True})
    out["group"] = (QPointF(20, view.row_y(group) + 6), {})
    out["group_folded"] = (QPointF(20, view.row_y(group) + 6), {"fold": lines[group]["node"]})
    out["track_name"] = (QPointF(20, view.row_y(track_row) + 6), {})
    out["key"] = (key_point, {})
    out["key_selected"] = (key_point, {"keys": {(track["node"], track["prop"], key["t"])}})
    out["key_clipboard"] = (key_point, {"clip_board": True})
    out["row_empty"] = (QPointF(NAMES_W + 400, view.row_y(track_row) + 6), {})
    out["row_empty_node"] = (QPointF(NAMES_W + 400, view.row_y(track_row) + 6), {"node": track["node"], "clip_board": True})
    out["below"] = (QPointF(NAMES_W + 50, view.height() - 3), {})
    out["below_node"] = (QPointF(NAMES_W + 50, view.height() - 3), {"node": track["node"], "clip_board": True})
    out["below_frames"] = (QPointF(NAMES_W + 50, view.height() - 3), {"frames": True})
    out["names_blank"] = (QPointF(20, view.height() - 3), {})
    out["clip_end"] = (QPointF(view.x_of(clip["duration"] + 500), 5), {})
    return out


def prepare(window, view, extra):
    document = window.document
    if "marker" in extra:
        marker = {"t": extra["marker"], "name": "hit", "fire": None}
        if extra.get("fire"):
            trigger = next((p["id"] for p in document.doc["params"] if p["type"] == "trigger"), None)
            marker["fire"] = trigger
        document.doc["clips"][0]["markers"] = [marker]
    if "work" in extra:
        window.controller.work_area = extra["work"]
    if "fold" in extra:
        view.folded = {extra["fold"]}
    if "keys" in extra:
        document.selection["keys"] = set(extra["keys"])
    if extra.get("clip_board"):
        view.clipboard = [{"node": "avatar", "prop": "x", "t": 0, "value": 1}]
    if "node" in extra:
        document.selection["node"] = extra["node"]
    if extra.get("frames"):
        from app.ui.studio import cliptime

        cliptime.set_unit("frames")


def run(application, qt_app, monkeypatch):
    shown = []
    monkeypatch.setattr(menus, "popup", lambda menu, position: shown.append(menu))
    monkeypatch.setattr(dialogs, "prompt_text", lambda *a, **k: "named")
    results = {}
    window = open_scene(application, qt_app)
    window.show_page("animate")
    window.document.select("clip", "hop", focus=False)
    window.document.select("node", "avatar")
    pump(qt_app)
    view = window.timeline.view
    names = list(scenarios(view, window))
    from app.ui.studio import cliptime

    for name in names:
        cliptime.set_unit("ms")
        window.document.doc["clips"][0]["markers"] = []
        view.folded = set()
        view.clipboard = []
        window.controller.work_area = None
        window.document.select("node", "avatar")
        window.document.selection["keys"] = set()
        pump(qt_app)
        point, extra = scenarios(view, window)[name]
        prepare(window, view, extra)
        base_doc = copy.deepcopy(window.document.doc)
        base_sel = copy.deepcopy(window.document.selection)
        base_folded, base_clip = set(view.folded), list(view.clipboard)
        base_work, base_scale = window.controller.work_area, view.ms_per_px
        shown.clear()
        view._context(point, QPoint())
        results[name + "|menu"] = [structure(shown[-1]) if shown else None]
        if not shown:
            continue
        menu = shown[-1]
        for index, action in enumerate(leaves(menu)):
            action.trigger()
            pump(qt_app, 2)
            results["%s|act%d|%s" % (name, index, action.text())] = state(window, view)
            window.document.doc = copy.deepcopy(base_doc)
            window.document.selection = copy.deepcopy(base_sel)
            view.folded, view.clipboard = set(base_folded), list(base_clip)
            window.controller.work_area, view.ms_per_px = base_work, base_scale
            window.controller.playhead = 0.0
    cliptime.set_unit("ms")
    window.close()
    return results
