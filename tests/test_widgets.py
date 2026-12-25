import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.modules import storage_manager as sm
from app.modules.events.actions import actions
from app.modules.events.event import make_event, make_user
from app.modules.widgets import runtime, store

LOCAL = ("127.0.0.1", 5000)
LOCAL_HOST = {"host": "127.0.0.1:8642"}


@pytest.fixture
def data(env, monkeypatch):
    sm.init_storage()
    widgets = runtime.Widgets()
    monkeypatch.setattr(runtime, "widgets", widgets)
    yield widgets
    widgets.stop()


def test_new_alert_and_normalizing(data):
    widget = store.new_widget("Donation", "alert")
    assert widget["id"].startswith("w") and len(widget["elements"]) == 3
    loaded = store.load(widget["id"])
    assert loaded == widget and store.list_widgets()[0]["id"] == widget["id"]
    odd = store.normalize({"size": ["x", 99999], "elements": [{"type": "text", "size": "big", "align": "middle"},
                                                               {"type": "video"}, "junk"],
                           "clip": {"duration": "x", "loop": "bogus"}})
    assert odd["size"] == [1920, 4320] and len(odd["elements"]) == 1
    assert odd["elements"][0]["align"] == "center" and odd["elements"][0]["size"] == 48
    assert odd["clip"]["duration"] == 3000 and odd["clip"]["loop"] == "once"
    with pytest.raises(ValueError):
        store.folder("../evil")


def test_templates_variants_and_progress(data):
    widget = store.normalize({"kind": "alert", "fields": {"goal": 1000, "current": 250}, "elements": [
        {"id": "t", "type": "text", "template": "{name} gave {amount} {currency}"},
        {"id": "p", "type": "progress", "value": "{fields.current}", "max": "{fields.goal}"},
    ], "variants": [{"when": {"field": "amount", "op": ">=", "value": "1000"}, "override": {"t": {"color": "#FF0000"}}}]},
        "wtest")
    small = {e["id"]: e for e in runtime.resolve(widget, {"name": "Ann", "amount": 500, "currency": "RUB"})}
    big = {e["id"]: e for e in runtime.resolve(widget, {"name": "Bob", "amount": 5000, "currency": "RUB"})}
    assert small["t"]["text"] == "Ann gave 500 RUB" and small["t"]["color"] == "#FFFFFF"
    assert big["t"]["color"] == "#FF0000"
    assert small["p"]["fraction"] == 0.25


def test_variant_text_format_round_trip():
    from app.ui.studio import widgets_editor as editor

    text = "amount >= 1000: t.color=#FF0000; t.size=72\ntext contains hi: img.asset=wave.gif"
    variants = editor.parse_variants(text)
    assert variants[0] == {"when": {"field": "amount", "op": ">=", "value": "1000"},
                           "override": {"t": {"color": "#FF0000", "size": 72.0}}}
    assert editor.parse_variants(editor.format_variants(variants)) == variants
    assert editor.parse_fields("goal=1000\nlabel=Hi there\nbad") == {"goal": 1000, "label": "Hi there"}


def test_alerts_queue_and_reach_every_copy(data, monkeypatch):
    widgets = data
    widget = store.new_widget("A", "alert")
    widget["clip"]["duration"] = 300
    widget["gap"] = 0
    widget["queue"] = 2
    store.save(widget)
    first, second = [], []
    widgets.attach(widget["id"], first.append)
    widgets.attach(widget["id"], second.append)
    assert first[0]["type"] == "widget" and first[0]["assets"] == f"/w/{widget['id']}/assets/"
    for name in ("one", "two", "three", "four"):
        widgets.show(widget["id"], {"name": name, "amount": 1, "currency": ""})
    deadline = time.time() + 4
    while time.time() < deadline and len([m for m in first if m["type"] == "show"]) < 3:
        time.sleep(0.05)
    shown = [m for m in first if m["type"] == "show"]
    names = [m["elements"][1]["text"] for m in shown]
    assert names[0] == "one" and len(shown) == 3, "one plays, two wait, the fourth does not fit"
    assert [m["id"] for m in shown] == [m["id"] for m in second if m["type"] == "show"]
    assert not widgets.show("nope", {})


def test_overlay_fields_and_actions(data):
    widgets = data
    widget = store.normalize({"name": "Goal", "kind": "overlay", "fields": {"goal": 100, "current": 0},
                              "elements": [{"id": "p", "type": "progress"}]}, "wgoal")
    store.save(widget)
    seen = []
    widgets.attach("wgoal", seen.append)
    assert actions.run("widget.set", {"widget": "wgoal", "field": "current", "value": 30, "mode": "add"})
    assert actions.run("widget.set", {"widget": "wgoal", "field": "current", "value": 20, "mode": "add"})
    assert store.load("wgoal")["fields"]["current"] == 50
    assert seen[-1]["type"] == "update" and seen[-1]["elements"][0]["fraction"] == 0.5
    alert = store.new_widget("Alert", "alert")
    event = make_event("twitch", "cheer", make_user(name="Rich"), "hi", amount=300, currency="bits")
    assert actions.run("widget.show", {"widget": alert["id"]}, event)
    assert widgets.queued(alert["id"]) <= 1


def test_assets_export_and_safe_import(data, tmp_path):
    widget = store.new_widget("Pack", "alert")
    picture = tmp_path / "cat pic.png"
    picture.write_bytes(b"\x89PNG fake")
    assert store.import_asset(widget["id"], picture) == "cat_pic.png"
    assert store.import_asset(widget["id"], tmp_path / "nothing.exe") is None
    assert store.asset_path(widget["id"], "../widget.json") is None
    pack = store.export(widget["id"], tmp_path / "out")
    assert pack.suffix == ".pgw"
    copied = store.import_pack(pack)
    assert copied["id"] != widget["id"] and store.assets(copied["id"]) == ["cat_pic.png"]
    evil = tmp_path / "evil.pgw"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("widget.json", json.dumps({"name": "evil"}))
        z.writestr("assets/../../escape.png", b"x")
        z.writestr("assets/run.exe", b"x")
    imported = store.import_pack(evil)
    assert imported is not None and store.assets(imported["id"]) == []
    assert not (sm.paths.DATA_DIR / "escape.png").exists()


def test_web_routes(data):
    from app.modules import web_manager as wm

    widget = store.new_widget("Web", "alert")
    client = TestClient(wm._APP, base_url="http://127.0.0.1:8642", client=LOCAL)
    page = client.get(f"/w/{widget['id']}")
    assert page.status_code == 200 and "/ws" in page.text
    assert client.get("/w/missing").status_code == 404
    assert client.get("/w/..%2Fx").status_code == 404
    assert client.get(f"/w/{widget['id']}/assets/none.png").status_code == 404
    with client.websocket_connect(f"/w/{widget['id']}/ws", headers=LOCAL_HOST) as ws:
        first = ws.receive_json()
        assert first["type"] == "widget" and first["widget"]["kind"] == "alert"
    assert client.get(f"/api/widget/{widget['id']}?name=Ann&amount=5").json()["ok"]
    assert client.get("/api/widget/nope").status_code == 404
    widget["slug"] = "web-alert"
    store.save(widget)
    assert client.get("/w/web-alert").status_code == 200 and client.get("/w/Web-Alert").status_code == 200
    with client.websocket_connect("/w/web-alert/ws", headers=LOCAL_HOST) as ws:
        assert ws.receive_json()["widget"]["id"] == widget["id"]
    assert client.get("/api/widget/web-alert?name=Ann").json()["ok"]


def test_qt_drawing_matches_the_layout(qt_app):
    from app.ui.studio import widget_render

    widget = store.normalize({"size": [200, 100], "elements": [
        {"id": "s", "type": "shape", "x": 10, "y": 10, "w": 80, "h": 40, "fill": "#FF0000", "fill_opacity": 100,
         "radius": 0},
        {"id": "p", "type": "progress", "x": 0, "y": 80, "w": 200, "h": 20, "radius": 0, "fill": "#00FF00",
         "back": "#0000FF"}]}, "wdraw")
    elements = runtime.resolve(widget, {})
    elements[1]["fraction"] = 0.5
    image = widget_render.render(widget, elements)
    assert image.pixelColor(50, 30).name() == "#ff0000"
    assert image.pixelColor(5, 5).alpha() == 0
    assert image.pixelColor(50, 90).name() == "#00ff00" and image.pixelColor(150, 90).name() == "#0000ff"


def _browser():
    import os
    import shutil

    for candidate in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(candidate):
            return candidate
    return shutil.which("chromium") or shutil.which("google-chrome") or shutil.which("chromium-browser")


def _wait_health(port, timeout=10.0):
    import urllib.request

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as reply:
                if reply.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise AssertionError("the local server never answered /health")


def _visible_pixels(image):
    return sum(1 for y in range(0, image.height(), 4) for x in range(0, image.width(), 4)
               if image.pixelColor(x, y).alpha() > 0)


def _screenshot(browser, port, tmp_path):
    import subprocess

    from PySide6.QtGui import QImage

    target = tmp_path / "web.png"
    failures = []
    for attempt in (1, 2, 3):
        target.unlink(missing_ok=True)
        done = subprocess.run(
            [browser, "--headless=new", f"--user-data-dir={tmp_path / 'profile'}", "--hide-scrollbars",
             "--force-device-scale-factor=1", "--default-background-color=00000000", "--window-size=600,300",
             f"--virtual-time-budget={3000 * attempt}", "--dump-dom", f"--screenshot={target}",
             f"http://127.0.0.1:{port}/w/wbrowser"], timeout=90, capture_output=True, text=True)
        ready = 'data-ready="1"' in done.stdout
        image = QImage(str(target))
        if done.returncode == 0 and ready and not image.isNull() and _visible_pixels(image) > 0:
            return image
        failures.append(f"try {attempt}: code={done.returncode} ready={ready} "
                        f"stderr={done.stderr[-300:]!r}")
    raise AssertionError("the browser never drew the widget: " + "; ".join(failures))


@pytest.mark.browser
def test_browser_page_looks_like_the_studio(data, qt_app, tmp_path, free_port):
    """The same widget drawn by Qt and by a real browser differs only at antialiased edges."""
    from PySide6.QtGui import QImage

    from app.modules import web_manager as wm
    from app.ui import theme
    from app.ui.studio import widget_render

    browser = _browser()
    if browser is None:
        pytest.skip("no Chromium-based browser here")
    theme.apply(qt_app)
    widget = store.normalize({"name": "cmp", "kind": "overlay", "size": [600, 300], "fields": {"goal": 100, "current": 40},
                              "sample": {"name": "Viewer_42", "amount": 500},
                              "elements": [
        {"id": "s", "type": "shape", "x": 10, "y": 10, "w": 580, "h": 280, "radius": 24, "border_width": 4},
        {"id": "t", "type": "text", "x": 40, "y": 30, "w": 520, "h": 80, "template": "{name} {amount}", "size": 44,
         "stroke_width": 3},
        {"id": "m", "type": "text", "x": 40, "y": 120, "w": 260, "h": 90, "template": "words that wrap onto lines",
         "size": 26, "align": "left", "bold": False, "shadow": False},
        {"id": "p", "type": "progress", "x": 40, "y": 230, "w": 520, "h": 32, "radius": 16}]}, "wbrowser")
    store.save(widget)
    widget_render.render(widget, runtime.resolve(widget, widget["sample"])).save(str(tmp_path / "qt.png"))
    wm.stop_server()
    assert not wm.is_running()
    port = free_port()
    started, reason = wm.start_server("127.0.0.1", port)
    assert started, reason
    try:
        _wait_health(port)
        web = _screenshot(browser, port, tmp_path)
    finally:
        wm.stop_server()
    qt = QImage(str(tmp_path / "qt.png"))
    assert not web.isNull() and web.size() == qt.size()
    differ = total = 0
    for y in range(0, qt.height(), 2):
        for x in range(0, qt.width(), 2):
            a, b = qt.pixelColor(x, y), web.pixelColor(x, y)
            total += 1
            differ += (abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
                       + abs(a.alpha() - b.alpha())) > 120
    assert differ / total < 0.05, f"{100 * differ / total:.1f}% of the pixels differ"


def test_clip_is_cleaned_and_baked_like_an_avatar_clip():
    from app.modules.widgets import animate

    widget = store.normalize({"elements": [{"id": "a", "type": "image", "x": 100, "y": 50}], "clip": {
        "duration": 1000, "tracks": [
            {"node": "a", "prop": "x", "keys": [{"t": 1000, "v": 500, "ease": "linear"}, {"t": 0, "v": 100}]},
            {"node": "a", "prop": "color", "keys": [{"t": 0, "v": "#000000"}, {"t": 1000, "v": "#FFFFFF"}]},
            {"node": "a", "prop": "asset", "keys": [{"t": 0, "v": "a.png"}, {"t": 500, "v": "../b.png"}]},
            {"node": "ghost", "prop": "x", "keys": [{"t": 0, "v": 1}]},
            {"node": "a", "prop": "nope", "keys": [{"t": 0, "v": 1}]}],
        "markers": [{"t": 400, "name": "hit"}, {"t": 5, "name": " "}]}}, "wclip")
    clip = widget["clip"]
    assert [t["prop"] for t in clip["tracks"]] == ["x", "color", "asset"]
    assert [k["t"] for k in clip["tracks"][0]["keys"]] == [0, 1000] and clip["markers"] == [{"t": 400.0, "name": "hit"}]
    assert clip["tracks"][2]["keys"][1]["v"] == "b.png"
    assert animate.pose(widget, 500)["a"]["x"] == 300 and animate.pose(widget, 500)["a"]["color"] == "#808080"
    assert animate.pose(widget, 600)["a"]["asset"] == "b.png"
    baked = animate.bake(widget)
    assert baked["frames"] == 61 and baked["props"]["a"]["x"][30] == 300 and baked["props"]["a"]["x"][-1] == 500


def test_random_offsets_and_presets():
    from app.modules.widgets import animate
    import random

    widget = store.normalize({"size": [1000, 500], "elements": [{"id": "a", "type": "image", "x": 100, "y": 50,
                                                                 "w": 80}], "clip": {"duration": 1000}}, "wp")
    assert animate.apply_preset(widget, "a", "fly_across", 0, 1000) and not animate.apply_preset(widget, "a", "nope", 0, 1)
    widget["clip"]["tracks"][0]["random"] = 40
    store.save(widget)
    widget = store.load("wp")
    assert animate.pose(widget, 0)["a"]["x"] == -80 and animate.pose(widget, 1000)["a"]["x"] == 1000
    offsets = animate.offsets_for(widget, random.Random(3))
    assert 0 < abs(offsets[0]) <= 40
    assert animate.pose(widget, 0, offsets)["a"]["x"] == -80 + offsets[0]


def test_parallel_widgets_play_at_once(data):
    widgets = data
    widget = store.new_widget("P", "alert")
    widget["parallel"], widget["queue"], widget["clip"]["duration"] = True, 3, 2000
    store.save(widget)
    seen = []
    widgets.attach(widget["id"], seen.append)
    assert [widgets.show(widget["id"], {"name": n}) for n in "abcd"] == [True, True, True, False]
    assert len([m for m in seen if m["type"] == "show"]) == 3


def test_markers_fire_events_and_own_address_opens_the_widget(data):
    from app.modules.events.bus import bus

    widget = store.new_widget("Tomato", "alert")
    widget["clip"]["duration"] = 400
    widget["clip"]["markers"] = [{"t": 20, "name": "hit"}]
    widget["slug"] = "tomato"
    widget["elements"].append({"id": "pic", "type": "image", "x": 0, "y": 0, "pool": "a.png,../b.png"})
    store.save(widget)
    assert store.load(widget["id"])["slug"] == "tomato" and store.find("tomato") == widget["id"]
    assert store.find(widget["id"]) == widget["id"] and store.find("nope") is None and store.find("../x") is None
    assert store.slug_free("tomato", widget["id"]) and not store.slug_free("tomato", "other") and not store.slug_free("Bad Name!", "x")
    assert store.load(widget["id"])["elements"][-1]["pool"] == "a.png,b.png"
    assert store.duplicate(widget["id"])["slug"] == ""
    seen = []
    unsubscribe = bus.subscribe(seen.append, ("widget.marker",))
    shown = []
    data.attach(widget["id"], shown.append)
    assert data.show("tomato", {"name": "Ann", "amount": 3})
    deadline = time.time() + 3
    while not seen and time.time() < deadline:
        time.sleep(0.02)
    unsubscribe()
    assert seen and seen[0]["data"] == {"widget": widget["id"], "marker": "hit"} and seen[0]["user"]["name"] == "Ann"
    picked = [m for m in shown if m["type"] == "show"][0]["elements"][-1]["asset"]
    assert picked in ("a.png", "b.png")
    from app.modules.events import nodes

    assert nodes._marker_match({"widget": widget["id"], "marker": "hit"}, seen[0], {}) and not nodes._marker_match(
        {"widget": widget["id"], "marker": "other"}, seen[0], {})
