import json
import math
import random
import struct
import zipfile
import zlib

import pytest

from app.studio import clips as cl, easing, math2d, mesh, project as pj
from app.studio.evaluator import AvatarRuntime
from app.studio.params import Inputs, ParamState, curve_value


def run(runtime, ms, step=16.0, **inputs):
    frame = None
    elapsed = 0.0
    while elapsed < ms:
        frame = runtime.step(step, Inputs(**inputs))
        elapsed += step
    return frame


def png_bytes(w, h):
    raw = b"".join(b"\x00" + b"\xff\x00\x00\xff" * w for _ in range(h))
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


# --- easing / math ---------------------------------------------------------------
def test_easing_endpoints_and_shapes():
    for name in easing.PRESET_NAMES:
        assert easing.ease(name, 1.0) == pytest.approx(1.0, abs=1e-3), name
        if name != "hold":
            assert easing.ease(name, 0.0) == pytest.approx(0.0, abs=1e-3), name
    assert easing.ease("hold", 0.99) == 0.0
    assert easing.ease("linear", 0.3) == pytest.approx(0.3)
    assert easing.ease("in", 0.5) < 0.5 < easing.ease("out", 0.5)
    assert max(easing.ease("outBack", t / 20) for t in range(21)) > 1.0, "back overshoots"
    assert easing.ease([0.25, 0.1, 0.25, 1.0], 0.5) == pytest.approx(easing.ease("ease", 0.5))


def test_local_matrix_puts_pivot_on_position():
    m = math2d.local_matrix(100, 50, 90, 2, 2, 0, 10, 20)
    assert math2d.apply(m, 10, 20) == pytest.approx((100, 50))
    x, y = math2d.apply(m, 11, 20)  # one pixel right of the pivot, rotated 90°, scaled 2
    assert (x, y) == pytest.approx((100, 52))
    inverse = math2d.invert(m)
    assert math2d.apply(inverse, 100, 52) == pytest.approx((11, 20))


# --- project -----------------------------------------------------------------------
def test_normalize_repairs_broken_projects():
    doc = pj.normalize({
        "nodes": [{"id": "a", "parent": "b"}, {"id": "b", "parent": "a"}, {"id": "c", "parent": "missing"}, {"name": "no id"}],
        "machines": [{"id": "m", "states": [{"id": "s1"}], "transitions": [{"id": "t", "from": "s1", "to": "nope"}]}],
        "params": [{"id": "p", "type": "weird", "source": "mars"}],
        "modifiers": [{"id": "x", "type": "unknown"}, {"id": "y", "type": "spring", "node": "a"}],
    })
    parents = {n["id"]: n["parent"] for n in doc["nodes"]}
    assert len(parents) == 3 and parents["c"] is None
    assert None in (parents["a"], parents["b"]), "cycle broken"
    assert doc["machines"][0]["transitions"] == [] and doc["machines"][0]["entry"] == "s1"
    assert doc["params"][0]["type"] == "number" and doc["params"][0]["source"] == "none"
    assert [m["id"] for m in doc["modifiers"]] == ["y"] and doc["modifiers"][0]["stiffness"] == 0.4


def test_ordered_nodes_depth_first():
    doc = pj.normalize({"nodes": [{"id": "hair", "parent": "head"}, {"id": "body"}, {"id": "head", "parent": "body"}, {"id": "bg"}]})
    assert [n["id"] for n in pj.ordered_nodes(doc)] == ["body", "head", "hair", "bg"]


def test_project_storage_roundtrip(env, tmp_path):
    image = tmp_path / "head.png"
    image.write_bytes(png_bytes(40, 30))
    avatar = pj.create(pj.normalize({"name": "Fox"}))
    doc = pj.load(avatar)
    asset = pj.add_asset(avatar, doc, image)
    assert (asset["w"], asset["h"]) == (40, 30)
    doc["nodes"].append({"id": "head", "sprite": asset["id"]})
    pj.save(avatar, doc, snapshot=True)
    loaded = pj.load(avatar)
    assert loaded["nodes"][0]["sprite"] == asset["id"]
    assert pj.asset_path(avatar, loaded, asset["id"]).read_bytes() == image.read_bytes()
    assert len(pj.history(avatar)) == 1
    copy_id = pj.duplicate(avatar)
    assert pj.load(copy_id)["name"] == "Fox"
    pj.delete(copy_id)
    assert pj.load(copy_id) is None
    with pytest.raises(ValueError):
        pj.project_dir("../..")


# --- params --------------------------------------------------------------------------
def test_curve_and_smoothing():
    assert curve_value([[0, 0], [0.2, 0], [1, 1]], 0.1) == 0
    assert curve_value([[0, 0], [0.2, 0], [1, 1]], 0.6) == pytest.approx(0.5)
    state = ParamState([pj.normalize({"params": [{"id": "v", "source": "mic.volume", "smooth": {"attack_ms": 100, "release_ms": 0}}]})["params"][0]])
    state.update(Inputs(volume=100), 0, 16)
    assert 0 < state.values["v"] < 1, "attack smooths the rise"
    for i in range(100):
        state.update(Inputs(volume=100), i * 16, 16)
    assert state.values["v"] == pytest.approx(1.0, abs=1e-3)
    state.update(Inputs(volume=0), 2000, 16)
    assert state.values["v"] == 0.0, "no release smoothing"


def test_triggers_from_voice_and_blink_and_timeout():
    params = pj.normalize({"params": [
        {"id": "start", "type": "trigger", "source": "mic.start", "threshold": 0.2},
        {"id": "end", "type": "trigger", "source": "mic.end", "threshold": 0.2},
        {"id": "blink", "type": "trigger", "source": "blink", "blink": {"min_ms": 100, "max_ms": 100}},
    ]})["params"]
    state = ParamState(params, random.Random(1))
    state.update(Inputs(volume=50), 0, 16)
    assert state.is_set("start") and not state.is_set("end")
    state.consume("start")
    state.update(Inputs(volume=60), 16, 16)
    assert not state.is_set("start"), "only on the edge"
    state.update(Inputs(volume=0), 32, 16)
    assert state.is_set("end")
    state.update(Inputs(), 140, 16)
    assert state.is_set("blink")
    state.update(Inputs(), 1500, 16)
    assert not state.is_set("end"), "unconsumed triggers expire"


def test_manual_params_and_toggle():
    params = pj.normalize({"params": [
        {"id": "hat", "type": "bool"}, {"id": "mood", "type": "number", "min": -1, "max": 1}, {"id": "wave", "type": "trigger"},
    ]})["params"]
    state = ParamState(params)
    assert state.fire("hat", 0) and state.values["hat"] is True
    assert state.fire("hat", 0) and state.values["hat"] is False
    assert state.set("mood", 5, 0) and state.values["mood"] == 1
    assert state.normalized("mood") == 1.0
    assert state.set("hat", "on", 0) and state.values["hat"] is True
    assert state.fire("wave", 0) and state.is_set("wave")
    assert not state.fire("mood", 0) and not state.set("missing", 1, 0)


# --- clips -------------------------------------------------------------------------------
CLIP = {
    "id": "c", "duration": 1000, "loop": "loop",
    "tracks": [
        {"node": "n", "prop": "x", "keys": [{"t": 0, "v": 0, "ease": "linear"}, {"t": 1000, "v": 100}]},
        {"node": "n", "prop": "sprite", "keys": [{"t": 0, "v": "a"}, {"t": 500, "v": "b"}]},
    ],
    "markers": [{"t": 250, "name": "hit"}],
}


def test_clip_sampling_and_loop_modes():
    assert cl.sample(CLIP, 250) == {"n": {"x": 25.0, "sprite": "a"}}
    assert cl.sample(CLIP, 600)["n"]["sprite"] == "b"
    assert cl.local_time(CLIP, 1250) == 250
    assert cl.local_time({**CLIP, "loop": "once"}, 1250) == 1000
    assert cl.local_time({**CLIP, "loop": "pingpong"}, 1250) == 750
    assert cl.markers_crossed(CLIP, 200, 300)[0]["name"] == "hit"
    assert cl.markers_crossed(CLIP, 300, 1260)[0]["name"] == "hit", "found again after wrapping"
    assert cl.markers_crossed(CLIP, 300, 400) == []


def test_pose_blend_crossfades_sprites():
    blended = cl.blend({"n": {"x": 0, "sprite": "a"}}, {"n": {"x": 100, "sprite": "b"}}, 0.25)
    assert blended["n"]["x"] == 25 and blended["n"]["sprite"] == "a"
    assert blended["n"]["_sprite_from"] == "a" and blended["n"]["_sprite_w"] == 0.25


# --- machine + runtime -----------------------------------------------------------------
def make_avatar(**extra):
    doc = {
        "canvas": {"w": 200, "h": 200},
        "assets": [{"id": "a", "file": "a.png", "w": 20, "h": 20}, {"id": "b", "file": "b.png", "w": 20, "h": 20}],
        "nodes": [{"id": "body", "sprite": "a", "pivot": [10, 10], "x": 100, "y": 100},
                  {"id": "hat", "parent": "body", "sprite": "b", "pivot": [10, 10], "x": 0, "y": -20}],
        "params": [{"id": "angry", "type": "trigger"}, {"id": "calm", "type": "trigger"}, {"id": "level", "type": "number"}],
        "clips": [
            {"id": "idle", "duration": 1000, "tracks": [{"node": "body", "prop": "x", "keys": [{"t": 0, "v": 100}]}]},
            {"id": "shake", "duration": 400, "loop": "once",
             "tracks": [{"node": "body", "prop": "x", "keys": [{"t": 0, "v": 140}]},
                        {"node": "body", "prop": "sprite", "keys": [{"t": 0, "v": "b"}]}],
             "markers": [{"t": 200, "name": "mid"}]},
        ],
        "machines": [{
            "id": "emotions", "entry": "idle",
            "states": [{"id": "idle", "clip": "idle"}, {"id": "angry", "clip": "shake"}],
            "transitions": [
                {"id": "go", "from": "*", "to": "angry", "trigger": "angry", "duration": 100, "curve": "linear"},
                {"id": "back", "from": "angry", "to": "idle", "exit": {"mode": "end"}, "duration": 0},
            ],
        }],
    }
    doc.update(extra)
    return AvatarRuntime(pj.normalize(doc), seed=1)


def item(frame, node, asset=None):
    found = [i for i in frame["items"] if i["node"] == node and (asset is None or i["asset"] == asset)]
    return found[-1] if found else None


def test_hierarchy_render_list():
    runtime = make_avatar()
    frame = runtime.step(16)
    body, hat = item(frame, "body"), item(frame, "hat")
    assert body["m"][4:] == [90, 90], "pivot (10,10) placed at (100,100)"
    assert hat["m"][4:] == [90, 70], "child offset from its parent's pivot"
    assert [i["node"] for i in frame["items"]] == ["body", "hat"]


def test_trigger_transition_blends_then_returns_on_end():
    runtime = make_avatar()
    run(runtime, 100)
    assert runtime.fire("angry")
    runtime.step(16)  # the transition starts on this frame
    frame = runtime.step(50)
    body = item(frame, "body")
    assert 100 < body["m"][4] + 10 < 140, "halfway through a 100 ms blend"
    assert item(frame, "body", "a") is not None and item(frame, "body", "b") is not None, "sprites crossfade"
    assert runtime.debug()["machines"]["emotions"]["transition"]["id"] == "go"
    run(runtime, 120)
    assert item(runtime.step(16), "body")["m"][4] == 130
    run(runtime, 400)
    assert runtime.debug()["machines"]["emotions"]["state"] == "idle", "once clip ended -> back"
    assert not runtime.params.is_set("angry"), "trigger consumed"


def test_exit_modes_marker_and_time_and_priority():
    runtime = make_avatar()
    machine = runtime.doc["machines"][0]
    machine["transitions"] = [
        {**pj.TRANSITION_DEFAULTS, "id": "go", "from": "idle", "to": "angry", "trigger": "angry", "duration": 0},
        {**pj.TRANSITION_DEFAULTS, "id": "marker", "from": "angry", "to": "idle", "exit": {"mode": "marker", "marker": "mid"}, "duration": 0},
    ]
    runtime.load(runtime.doc)
    runtime.fire("angry")
    run(runtime, 150)
    assert runtime.debug()["machines"]["emotions"]["state"] == "angry"
    run(runtime, 80)
    assert runtime.debug()["machines"]["emotions"]["state"] == "idle", "left at the marker"

    machine["transitions"] = [
        {**pj.TRANSITION_DEFAULTS, "id": "low", "from": "*", "to": "angry", "trigger": "angry", "duration": 0, "priority": 0},
        {**pj.TRANSITION_DEFAULTS, "id": "timed", "from": "angry", "to": "idle", "exit": {"mode": "time", "time": 300}, "duration": 0},
    ]
    runtime.load(runtime.doc)
    runtime.fire("angry")
    run(runtime, 200)
    assert runtime.debug()["machines"]["emotions"]["state"] == "angry"
    run(runtime, 120)
    assert runtime.debug()["machines"]["emotions"]["state"] == "idle"


def test_conditions_on_numbers():
    runtime = make_avatar()
    machine = runtime.doc["machines"][0]
    machine["transitions"] = [
        {**pj.TRANSITION_DEFAULTS, "id": "hi", "from": "idle", "to": "angry", "conditions": [{"param": "level", "op": ">", "value": 0.5}], "duration": 0},
    ]
    runtime.load(runtime.doc)
    run(runtime, 50)
    assert runtime.debug()["machines"]["emotions"]["state"] == "idle"
    runtime.set_param("level", 0.8)
    run(runtime, 20)
    assert runtime.debug()["machines"]["emotions"]["state"] == "angry"


def test_blend1d_mixes_clips_by_param():
    runtime = make_avatar(
        clips=[
            {"id": "left", "duration": 100, "tracks": [{"node": "body", "prop": "x", "keys": [{"t": 0, "v": 0}]}]},
            {"id": "right", "duration": 100, "tracks": [{"node": "body", "prop": "x", "keys": [{"t": 0, "v": 100}]}]},
        ],
        machines=[{"id": "m", "states": [{"id": "s", "kind": "blend1d",
                                         "blend": {"param": "level", "points": [{"clip": "left", "at": 0}, {"clip": "right", "at": 1}]}}]}],
    )
    runtime.set_param("level", 0.25)
    assert item(runtime.step(16), "body")["m"][4] + 10 == pytest.approx(25)


def test_driven_clip_follows_param_like_simple_frames():
    runtime = make_avatar(
        clips=[{"id": "voice", "duration": 1000, "loop": "once", "driver": "level",
                "tracks": [{"node": "body", "prop": "sprite", "keys": [{"t": 0, "v": "a"}, {"t": 300, "v": "b"}]}]}],
        machines=[{"id": "m", "states": [{"id": "s", "clip": "voice"}]}],
    )
    runtime.set_param("level", 0.2)
    assert item(runtime.step(16), "body")["asset"] == "a"
    runtime.set_param("level", 0.4)
    assert item(runtime.step(16), "body")["asset"] == "b"


def test_layers_masks_and_additive():
    runtime = make_avatar(
        clips=[
            {"id": "move", "duration": 100, "tracks": [{"node": "body", "prop": "x", "keys": [{"t": 0, "v": 150}]},
                                                       {"node": "hat", "prop": "y", "keys": [{"t": 0, "v": -50}]}]},
            {"id": "nudge", "duration": 100, "tracks": [{"node": "body", "prop": "x", "keys": [{"t": 0, "v": 110}]}]},
        ],
        machines=[
            {"id": "base", "mask": ["body"], "states": [{"id": "s", "clip": "move"}]},
            {"id": "add", "mode": "additive", "states": [{"id": "s", "clip": "nudge"}]},
        ],
    )
    frame = runtime.step(16)
    assert item(frame, "body")["m"][4] + 10 == pytest.approx(160), "override 150 + additive (110 - rest 100)"
    assert item(frame, "hat")["m"][5] == pytest.approx(item(frame, "body")["m"][5] - 20), "masked out: hat keeps rest y"


def test_markers_fire_triggers_and_sequences():
    runtime = make_avatar(
        params=[{"id": "angry", "type": "trigger"}, {"id": "raid", "type": "trigger"}, {"id": "boom", "type": "trigger"}],
        sequences=[{"id": "seq", "name": "Raid", "trigger": "raid", "length": 500,
                    "tracks": [{"items": [{"clip": "shake", "start": 100, "length": 300, "fade_in": 100}]}],
                    "markers": [{"t": 450, "name": "end", "fire": "boom"}]}],
    )
    runtime.fire("raid")
    frame = run(runtime, 160)
    assert 100 < item(frame, "body")["m"][4] + 10 < 140, "sequence fading in"
    frame = run(runtime, 160)
    assert item(frame, "body")["m"][4] + 10 == pytest.approx(140)
    run(runtime, 140)
    assert runtime.params.is_set("boom"), "sequence marker fired"
    run(runtime, 100)
    assert runtime.sequences == []
    assert runtime.play_sequence("raid") and not runtime.play_sequence("nope")


def test_modifiers_wave_drive_look_and_spring_settles():
    runtime = make_avatar(
        params=[{"id": "mx", "type": "number", "min": 0, "max": 1, "default": 1.0}, {"id": "angry", "type": "trigger"}],
        machines=[],
        modifiers=[
            {"id": "w", "type": "wave", "node": "body", "prop": "rotation", "amplitude": 10, "period_ms": 1000},
            {"id": "d", "type": "drive", "node": "hat", "prop": "x", "param": "mx", "curve": [[0, 0], [1, 30]]},
            {"id": "l", "type": "look", "node": "hat", "param_x": "mx", "range_x": 5, "smooth_ms": 0},
            {"id": "s", "type": "spring", "node": "hat"},
        ],
    )
    frame = run(runtime, 250)
    assert math2d.rotation_of(tuple(item(frame, "body")["m"])) == pytest.approx(10, abs=0.5), "quarter period of the wave"
    runtime.doc["modifiers"] = [m for m in runtime.doc["modifiers"] if m["id"] != "w"]
    runtime.load(runtime.doc)
    for i in range(20):  # shake the body around to excite the spring
        runtime.rest["body"]["x"] = 100 + (30 if i % 2 else -30)
        runtime.step(16)
    runtime.rest["body"]["x"] = 100
    excited = abs(runtime._springs["s"].offset[0])
    run(runtime, 3000)
    assert excited > 0.1 and abs(runtime._springs["s"].offset[0]) < 0.05, "spring swings, then settles"
    hat = item(runtime.step(16), "hat")
    assert hat["m"][4] + 10 == pytest.approx(100 + 30 + 5, abs=0.5), "drive +30, look +5"


def test_hidden_parent_hides_children_and_opacity_multiplies():
    runtime = make_avatar(machines=[])
    runtime.rest["body"]["opacity"] = 0.5
    runtime.rest["hat"]["opacity"] = 0.5
    assert item(runtime.step(16), "hat")["o"] == 0.25
    runtime.rest["body"]["visible"] = False
    assert runtime.step(16)["items"] == []


def test_mesh_shapes_deform_points():
    runtime = make_avatar(machines=[])
    node = runtime.doc["nodes"][0]
    node["mesh"] = {"cols": 1, "rows": 1, "shapes": {"smile": [[0, 0], [0, 0], [5, 0], [0, -5]]}}
    runtime.load(runtime.doc)
    assert item(runtime.step(16), "body")["mesh"]["pts"] == [0, 0, 20, 0, 0, 20, 20, 20]
    runtime.rest["body"]["shape:smile"] = 0.5
    assert item(runtime.step(16), "body")["mesh"]["pts"] == [0, 0, 20, 0, 2.5, 20, 20, 17.5]
    assert len(mesh.triangles(3, 2)) == 12
    old = mesh.normalize({"cols": 1, "rows": 1, "shapes": {"s": [[0, 0], [10, 0], [0, 0], [10, 0]]}})
    resized = mesh.rebuild_grid(old, 2, 1, (20, 20))
    assert resized["shapes"]["s"][1] == [5.0, 0.0], "a denser grid keeps the deformation"


def test_hot_reload_keeps_state_and_values():
    runtime = make_avatar()
    runtime.set_param("level", 0.7)
    runtime.fire("angry")
    run(runtime, 150)
    runtime.load(runtime.doc)
    assert runtime.params.values["level"] == 0.7
    assert runtime.debug()["machines"]["emotions"]["state"] == "angry"


def test_performance_many_nodes():
    import time

    nodes = [{"id": f"n{i}", "parent": f"n{i - 1}" if i % 5 else None, "sprite": "a", "pivot": [10, 10]} for i in range(80)]
    runtime = make_avatar(nodes=nodes, machines=[], modifiers=[{"id": f"s{i}", "type": "spring", "node": f"n{i}"} for i in range(0, 80, 4)])
    start = time.perf_counter()
    for _ in range(120):
        runtime.step(16.6)
    per_frame = (time.perf_counter() - start) / 120
    assert per_frame < 0.008, f"{per_frame * 1000:.2f} ms per frame"


# --- convert / ora -----------------------------------------------------------------------
def test_classic_from_simple_profile_matches_simple_behaviour(env):
    from app.modules import storage_manager as sm
    from app.studio import convert

    sm.init_storage()
    profile = sm.get_profile_by_id(1)
    avatar = convert.create_from_simple(profile, "bouncy")
    runtime = AvatarRuntime(pj.load(avatar), seed=1)
    assets = {a["id"]: a["file"] for a in runtime.doc["assets"]}
    assert assets[item(runtime.step(16, Inputs(volume=10)), "avatar")["asset"]] == "image3.png"
    frame = run(runtime, 100, volume=50)
    assert assets[item(frame, "avatar")["asset"]] == "image2.png"
    assert runtime.debug()["machines"]["motion_layer"]["state"] in ("hop_state", "rest")


def _make_ora(path, layers, size=(100, 100)):
    stack = "".join(layers)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "image/openraster")
        archive.writestr("stack.xml", f'<image w="{size[0]}" h="{size[1]}"><stack>{stack}</stack></image>')
        for i in range(10):
            archive.writestr(f"data/{i}.png", png_bytes(10, 10))


def test_ora_import_builds_hierarchy_and_auto_rig(env, tmp_path):
    from app.modules import storage_manager as sm
    from app.studio import ora

    sm.init_storage()
    source = tmp_path / "fox.ora"
    _make_ora(source, [
        '<layer src="data/0.png" name="Hair" x="45" y="0"/>',
        '<stack name="Head" x="0" y="0">'
        '<stack name="Mouth"><layer src="data/1.png" name="open" x="40" y="60"/><layer src="data/2.png" name="closed" x="40" y="60"/></stack>'
        '<stack name="Eyes"><layer src="data/3.png" name="closed" x="40" y="30"/><layer src="data/4.png" name="open" x="40" y="30"/></stack>'
        '<layer src="data/5.png" name="face" x="30" y="20"/>'
        '</stack>',
        '<layer src="data/6.png" name="body" x="40" y="80"/>',
        '<layer src="../evil.png" name="evil"/>',
    ])
    avatar = ora.import_ora(source)
    doc = pj.load(avatar)
    names = [n["name"] for n in pj.ordered_nodes(doc)]
    assert names[0] == "body", "bottom-most layer first"
    head = next(n for n in doc["nodes"] if n["name"] == "Head")
    face = next(n for n in doc["nodes"] if n["name"] == "face")
    runtime = AvatarRuntime(doc, seed=1)
    frame = runtime.step(16)
    world = frame["world"][face["id"]]
    assert math2d.apply(world, 0, 0) == pytest.approx((30, 20)), "layer lands where it was drawn"
    assert face["parent"] == head["id"]
    assert {m["id"] for m in doc["machines"]} == {"mouth_layer", "eyes_layer"}
    assert any(m["type"] == "spring" for m in doc["modifiers"])
    mouth = next(n for n in doc["nodes"] if n["name"] == "Mouth")
    mouth_open = next(n for n in doc["nodes"] if n["name"] == "open" and n["parent"] == mouth["id"])
    assert item(runtime.step(16, Inputs(volume=0)), mouth_open["id"]) is None
    assert item(run(runtime, 50, volume=90), mouth_open["id"]) is not None
    assert not (sm.paths.DATA_DIR.parent / "evil.png").exists()


def test_ora_rejects_garbage(env, tmp_path):
    from app.studio import ora

    bad = tmp_path / "bad.ora"
    bad.write_text("x")
    with pytest.raises(ora.OraError):
        ora.import_ora(bad)


def test_imagesize_formats(tmp_path):
    from app.modules import imagesize

    png = tmp_path / "a.png"
    png.write_bytes(png_bytes(7, 3))
    gif = tmp_path / "a.gif"
    gif.write_bytes(b"GIF89a" + struct.pack("<HH", 12, 9) + b"\x00" * 10)
    assert imagesize.image_size(png) == (7, 3)
    assert imagesize.image_size(gif) == (12, 9)
    assert imagesize.image_size(tmp_path / "missing.png") is None
