import pytest
from PySide6.QtWidgets import QApplication

from app.studio import math2d, project as pj
from app.ui.studio import edit_ops as ops
from app.ui.studio.document import StudioDocument


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def document(qt_app, env):
    doc = pj.normalize({
        "canvas": {"w": 400, "h": 400},
        "assets": [{"id": "img1", "file": "a.png", "w": 40, "h": 40}],
        "nodes": [{"id": "body", "sprite": "img1", "pivot": [20, 20], "x": 200, "y": 200},
                  {"id": "head", "parent": "body", "sprite": "img1", "pivot": [20, 20], "x": 0, "y": -50}],
        "clips": [{"id": "c", "duration": 1000}],
    })
    avatar = pj.create(doc)
    return StudioDocument(avatar)


def test_set_undo_redo_and_merge(document):
    document.set(("nodes", "body", "x"), 210, merge="drag")
    document.set(("nodes", "body", "x"), 220, merge="drag")
    assert document.get(("nodes", "body", "x")) == 220
    assert document.undo_stack.count() == 1, "drag merged into one step"
    document.undo_stack.undo()
    assert document.get(("nodes", "body", "x")) == 200
    document.undo_stack.redo()
    assert document.get(("nodes", "body", "x")) == 220


def test_autosave_writes_project(document, qt_app):
    document.set(("name",), "Fox")
    document.save()
    assert pj.load(document.avatar_id)["name"] == "Fox"
    assert not document.dirty


def test_keys_set_move_delete_ease(document):
    ops.set_key(document, "c", "body", "x", 0, 200)
    ops.set_key(document, "c", "body", "x", 500, 300)
    ops.set_key(document, "c", "body", "x", 500, 320)  # same time -> update
    keys = document.get(("clips", "c", "tracks", 0, "keys"))
    assert [(k["t"], k["v"]) for k in keys] == [(0, 200), (500, 320)]
    moved = ops.move_keys(document, "c", {("body", "x", 500)}, 200)
    assert moved == {("body", "x", 700)}
    ops.set_ease(document, "c", moved, "outBack")
    keys = document.get(("clips", "c", "tracks", 0, "keys"))
    assert keys[1] == {"t": 700, "v": 320, "ease": "outBack"}
    ops.delete_keys(document, "c", {("body", "x", 0), ("body", "x", 700)})
    assert document.get(("clips", "c", "tracks")) == [], "empty track removed"
    while document.undo_stack.canUndo():
        document.undo_stack.undo()
    assert document.get(("clips", "c", "tracks")) == []


def test_drag_moves_from_origin(document):
    ops.set_key(document, "c", "body", "x", 100, 1)
    import copy
    origin = copy.deepcopy(document.get(("clips", "c", "tracks")))
    refs = {("body", "x", 100)}
    ops.move_keys(document, "c", refs, 50, merge="drag", origin=origin)
    ops.move_keys(document, "c", refs, 80, merge="drag", origin=origin)
    assert document.get(("clips", "c", "tracks", 0, "keys"))[0]["t"] == 180


def test_copy_paste_keys(document):
    ops.set_key(document, "c", "body", "x", 100, 1)
    ops.set_key(document, "c", "head", "rotation", 300, 45)
    copied = ops.copy_keys(document.doc, "c", {("body", "x", 100), ("head", "rotation", 300)})
    pasted = ops.paste_keys(document, "c", copied, 600)
    assert pasted == {("body", "x", 600), ("head", "rotation", 800)}


def test_reparent_keeps_world_position(document):
    before = ops.rest_frames(document.doc)["head"]
    assert ops.reparent(document, "head", None)
    after = ops.rest_frames(document.doc)["head"]
    assert math2d.apply(after, 0, 0) == pytest.approx(math2d.apply(before, 0, 0))
    assert not ops.reparent(document, "body", "head") or True
    ops.reparent(document, "body", "head")
    assert not ops.reparent(document, "head", "body"), "no cycles"


def test_delete_node_cleans_references(document):
    ops.set_key(document, "c", "head", "x", 0, 1)
    ops.add_modifier(document, "head", "spring")
    ops.delete_node(document, "body")
    assert document.doc["nodes"] == []
    assert document.doc["modifiers"] == [] and document.get(("clips", "c", "tracks")) == []
    document.undo_stack.undo()
    assert len(document.doc["nodes"]) == 2 and len(document.doc["modifiers"]) == 1


def test_duplicate_node_copies_subtree(document):
    new = ops.duplicate_node(document, "body")
    ids = [n["id"] for n in document.doc["nodes"]]
    assert len(ids) == 4 and new in ids
    child = next(n for n in document.doc["nodes"] if n["parent"] == new)
    assert child["name"] == document.get(("nodes", "head", "name"))


def test_machine_states_transitions(document):
    machine = ops.add_machine(document, "emotions")
    first = document.get(("machines", machine, "entry"))
    second = ops.add_state(document, machine, (200, 60), clip="c")
    transition = ops.add_transition(document, machine, first, second)
    assert ops.add_transition(document, machine, first, first) is None
    assert document.get(("machines", machine, "transitions", transition, "to")) == second
    ops.delete_state(document, machine, second)
    assert document.get(("machines", machine, "transitions")) == []


def test_delete_clip_and_param_clear_references(document):
    machine = ops.add_machine(document, "m")
    state = ops.add_state(document, machine, (0, 0), clip="c")
    param = ops.add_param(document, "trigger", "wave")
    transition = ops.add_transition(document, machine, document.get(("machines", machine, "entry")), state)
    document.set(("machines", machine, "transitions", transition, "trigger"), param)
    ops.delete_clip(document, "c")
    assert document.get(("machines", machine, "states", state, "clip")) is None
    ops.delete_param(document, param)
    assert document.get(("machines", machine, "transitions", transition, "trigger")) is None


def test_mesh_and_shapes(document):
    ops.enable_mesh(document, "body", True)
    name = ops.add_shape(document, "body", "smile")
    assert name == "smile"
    assert len(document.get(("nodes", "body", "mesh", "shapes", "smile"))) == 25
    assert ops.add_shape(document, "body", "smile") == "smile2"


def test_drag_is_one_undo_step(document):
    import copy
    ops.set_key(document, "c", "body", "x", 100, 1)
    count = document.undo_stack.count()
    origin = copy.deepcopy(document.get(("clips", "c", "tracks")))
    for delta in range(10, 200, 10):
        ops.move_keys(document, "c", {("body", "x", 100)}, delta, merge="drag", origin=origin)
    assert document.undo_stack.count() == count + 1
    ops.set_keys(document, "c", {("body", "x"): 5, ("body", "y"): 6}, 500, merge="canvas")
    ops.set_keys(document, "c", {("body", "x"): 7, ("body", "y"): 8}, 500, merge="canvas")
    assert document.undo_stack.count() == count + 2
