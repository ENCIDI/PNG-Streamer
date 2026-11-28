"""Editing operations on a StudioDocument. Each public function is one undo step."""
import copy
import math
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.studio import clips as cl, math2d, project as pj
from app.studio.evaluator import AvatarRuntime, rest_pose
from app.ui.studio.document import StudioDocument

KeyRef = Tuple[str, str, float]  # (node, prop, time)
KEY_EPSILON = 0.5  # ms


# --- nodes ---------------------------------------------------------------------
def rest_frames(doc: Dict[str, Any]) -> Dict[str, math2d.Matrix]:
    runtime = AvatarRuntime({**doc, "machines": [], "sequences": [], "modifiers": []})
    return runtime.step(0)["frames"]


def add_node(document: StudioDocument, asset_id: Optional[str], parent: Optional[str] = None,
             at: Optional[Tuple[float, float]] = None, name: str = "") -> str:
    doc = document.doc
    asset = pj.find(doc["assets"], asset_id) if asset_id else None
    node_id = document.new_id("node")
    x, y = at if at else (doc["canvas"]["w"] / 2, doc["canvas"]["h"] / 2)
    if parent:
        frame = rest_frames(doc).get(parent, math2d.IDENTITY)
        x, y = math2d.apply(math2d.invert(frame), x, y)
    node = {
        **copy.deepcopy(pj.NODE_DEFAULTS),
        "id": node_id,
        "name": name or (asset["file"].rsplit(".", 1)[0] if asset else "group"),
        "parent": parent,
        "sprite": asset_id,
        "pivot": [asset["w"] / 2, asset["h"] / 2] if asset else [0.0, 0.0],
        "x": round(x, 2),
        "y": round(y, 2),
    }
    document.insert(("nodes",), node, text="add layer")
    document.select("node", node_id)
    return node_id


def node_subtree(doc: Dict[str, Any], node_id: str) -> List[str]:
    result = [node_id]
    for node in pj.ordered_nodes(doc):
        if node["parent"] in result and node["id"] not in result:
            result.append(node["id"])
    return result


def delete_node(document: StudioDocument, node_id: str) -> None:
    doc = document.doc
    removed = set(node_subtree(doc, node_id))
    with document.edit("delete layer"):
        for nid in [n["id"] for n in doc["nodes"] if n["id"] in removed]:
            document.remove(("nodes",), nid)
        for clip in doc["clips"]:
            for index in reversed(range(len(clip["tracks"]))):
                if clip["tracks"][index]["node"] in removed:
                    document.remove(("clips", clip["id"], "tracks"), index)
        for modifier in [m for m in doc["modifiers"] if m.get("node") in removed]:
            document.remove(("modifiers",), modifier["id"])
        for machine in doc["machines"]:
            if machine.get("mask"):
                kept = [n for n in machine["mask"] if n not in removed]
                if kept != machine["mask"]:
                    document.set(("machines", machine["id"], "mask"), kept or None)
    document.select("node", None)


def duplicate_node(document: StudioDocument, node_id: str) -> Optional[str]:
    doc = document.doc
    subtree = node_subtree(doc, node_id)
    mapping: Dict[str, str] = {}
    existing = pj.all_ids(doc)
    for nid in subtree:
        mapping[nid] = pj.new_id("node", existing + list(mapping.values()))
    with document.edit("duplicate layer"):
        for node in pj.ordered_nodes(doc):
            if node["id"] not in mapping:
                continue
            copy_node = copy.deepcopy(node)
            copy_node["id"] = mapping[node["id"]]
            copy_node["parent"] = mapping.get(node["parent"], node["parent"])
            if node["id"] == node_id:
                copy_node["name"] = f"{node['name']} copy"
                copy_node["x"] = float(node["x"]) + 20
                copy_node["y"] = float(node["y"]) + 20
            document.insert(("nodes",), copy_node)
    document.select("node", mapping[node_id])
    return mapping[node_id]


def delete_nodes(document: StudioDocument, node_ids: Iterable[str]) -> None:
    ids = [n for n in node_ids if pj.find(document.doc["nodes"], n)]
    if not ids:
        return
    with document.edit("delete layers"):
        for node_id in ids:
            if pj.find(document.doc["nodes"], node_id):
                delete_node(document, node_id)
    document.select("node", None)


def copy_nodes(doc: Dict[str, Any], node_ids: Iterable[str]) -> Dict[str, Any]:
    """The layers with their children and modifiers, for the clipboard."""
    wanted: List[str] = []
    for node_id in node_ids:
        for nid in node_subtree(doc, node_id):
            if nid not in wanted:
                wanted.append(nid)
    nodes = [copy.deepcopy(n) for n in pj.ordered_nodes(doc) if n["id"] in wanted]
    modifiers = [copy.deepcopy(m) for m in doc["modifiers"] if m.get("node") in wanted]
    return {"nodes": nodes, "modifiers": modifiers}


def paste_nodes(document: StudioDocument, copied: Dict[str, Any], offset: float = 20.0) -> List[str]:
    """Paste copied layers as new ones (new ids, shifted a little). Images
    the scene does not have (copied from another scene) are skipped."""
    doc = document.doc
    assets = {a["id"] for a in doc["assets"]}
    existing = pj.all_ids(doc)
    mapping: Dict[str, str] = {}
    for node in copied.get("nodes", []):
        mapping[node["id"]] = pj.new_id("node", existing + list(mapping.values()))
    roots = []
    with document.edit("paste layers"):
        for node in copied.get("nodes", []):
            new = copy.deepcopy(node)
            new["id"] = mapping[node["id"]]
            if node["parent"] in mapping:
                new["parent"] = mapping[node["parent"]]
            else:
                new["parent"] = node["parent"] if pj.find(doc["nodes"], node["parent"]) else None
                new["x"] = float(node["x"]) + offset
                new["y"] = float(node["y"]) + offset
                roots.append(new["id"])
            if new.get("sprite") not in assets:
                new["sprite"] = None
            document.insert(("nodes",), new)
        modifier_ids = existing + list(mapping.values())
        for modifier in copied.get("modifiers", []):
            new = copy.deepcopy(modifier)
            new["id"] = pj.new_id(modifier.get("type", "mod"), modifier_ids)
            modifier_ids.append(new["id"])
            new["node"] = mapping.get(modifier.get("node"))
            document.insert(("modifiers",), new)
    document.select_nodes(roots)
    return roots


def reparent(document: StudioDocument, node_id: str, new_parent: Optional[str], index: Optional[int] = None) -> bool:
    """Move a node under another parent (or to the root) without moving it on screen."""
    doc = document.doc
    if new_parent is not None and new_parent in node_subtree(doc, node_id):
        return False
    node = pj.find(doc["nodes"], node_id)
    if node is None:
        return False
    frames = rest_frames(doc)
    world = frames.get(node_id, math2d.IDENTITY)
    parent_frame = frames.get(new_parent, math2d.IDENTITY) if new_parent else math2d.IDENTITY
    local = math2d.multiply(math2d.invert(parent_frame), world)
    x, y = local[4], local[5]
    rotation = math2d.rotation_of(local)
    sx = math.hypot(local[0], local[1])
    det = local[0] * local[3] - local[1] * local[2]
    sy = det / sx if sx else 1.0
    updated = copy.deepcopy(node)
    updated.update(parent=new_parent, x=round(x, 3), y=round(y, 3), rotation=round(rotation, 3),
                   scale=[round(sx, 4), round(sy, 4)])
    current_index = next(i for i, n in enumerate(doc["nodes"]) if n["id"] == node_id)
    with document.edit("move layer"):
        document.remove(("nodes",), current_index)
        target = len(doc["nodes"]) if index is None else max(0, min(index, len(doc["nodes"])))
        document.insert(("nodes",), updated, index=target)
    return True


def move_node_order(document: StudioDocument, node_id: str, delta: int) -> None:
    """Swap with the previous/next sibling (draw order)."""
    doc = document.doc
    node = pj.find(doc["nodes"], node_id)
    if node is None:
        return
    siblings = [i for i, n in enumerate(doc["nodes"]) if n["parent"] == node["parent"]]
    position = next(i for i in siblings if doc["nodes"][i]["id"] == node_id)
    rank = siblings.index(position)
    other_rank = rank + delta
    if not 0 <= other_rank < len(siblings):
        return
    other = siblings[other_rank]
    item = copy.deepcopy(node)
    selected = document.selected_nodes()
    with document.edit("reorder layer"):
        document.remove(("nodes",), position)
        document.insert(("nodes",), item, index=other)
    document.select_nodes(selected, node_id)  # reordering keeps the selection


def move_node_to_edge(document: StudioDocument, node_id: str, top: bool) -> None:
    """Bring to front (drawn last among its siblings) or send to back."""
    doc = document.doc
    node = pj.find(doc["nodes"], node_id)
    if node is None:
        return
    siblings = [i for i, n in enumerate(doc["nodes"]) if n["parent"] == node["parent"]]
    position = next(i for i in siblings if doc["nodes"][i]["id"] == node_id)
    target = siblings[-1] if top else siblings[0]
    if target == position:
        return
    item = copy.deepcopy(node)
    selected = document.selected_nodes()
    with document.edit("reorder layer"):
        document.remove(("nodes",), position)
        document.insert(("nodes",), item, index=target)
    document.select_nodes(selected, node_id)


# --- clips and keys -----------------------------------------------------------------
def add_clip(document: StudioDocument, name: str, duration: int = 1000) -> str:
    clip_id = document.new_id("clip")
    document.insert(("clips",), {**copy.deepcopy(pj.CLIP_DEFAULTS), "id": clip_id, "name": name, "duration": duration},
                    text="add clip")
    document.select("clip", clip_id)
    return clip_id


def duplicate_clip(document: StudioDocument, clip_id: str) -> Optional[str]:
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return None
    copy_clip = copy.deepcopy(clip)
    copy_clip["id"] = document.new_id("clip")
    copy_clip["name"] = f"{clip['name']} copy"
    document.insert(("clips",), copy_clip, text="duplicate clip")
    document.select("clip", copy_clip["id"])
    return copy_clip["id"]


def delete_clip(document: StudioDocument, clip_id: str) -> None:
    doc = document.doc
    with document.edit("delete clip"):
        document.remove(("clips",), clip_id)
        for machine in doc["machines"]:
            for state in machine["states"]:
                if state.get("clip") == clip_id:
                    document.set(("machines", machine["id"], "states", state["id"], "clip"), None)
                points = (state.get("blend") or {}).get("points", [])
                kept = [p for p in points if p.get("clip") != clip_id]
                if len(kept) != len(points):
                    document.set(("machines", machine["id"], "states", state["id"], "blend", "points"), kept)
        for sequence in doc["sequences"]:
            for t_index, track in enumerate(sequence["tracks"]):
                kept = [i for i in track["items"] if i.get("clip") != clip_id]
                if len(kept) != len(track["items"]):
                    document.set(("sequences", sequence["id"], "tracks", t_index, "items"), kept)
    document.select("clip", None)


def track_index(clip: Dict[str, Any], node: str, prop: str) -> Optional[int]:
    return next((i for i, t in enumerate(clip["tracks"]) if t["node"] == node and t["prop"] == prop), None)


def value_at(doc: Dict[str, Any], clip: Optional[Dict[str, Any]], node: str, prop: str, t: float) -> Any:
    if clip is not None:
        index = track_index(clip, node, prop)
        if index is not None:
            value = cl.sample_keys(clip["tracks"][index]["keys"], t, cl.is_step(prop))
            if value is not None:
                return value
    node_def = pj.find(doc["nodes"], node)
    return rest_pose(node_def).get(prop, 0.0) if node_def else None


def put_key(tracks: List[Dict[str, Any]], node: str, prop: str, t: float, value: Any,
            ease: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Pure: tracks with a key set at t (created or updated)."""
    tracks = copy.deepcopy(tracks)
    t = round(float(t))
    track = next((tr for tr in tracks if tr["node"] == node and tr["prop"] == prop), None)
    if track is None:
        key = {"t": t, "v": value}
        if ease is not None:
            key["ease"] = ease
        tracks.append({"node": node, "prop": prop, "keys": [key]})
        return tracks
    existing = next((k for k in track["keys"] if abs(float(k["t"]) - t) <= KEY_EPSILON), None)
    if existing is not None:
        existing["v"] = value
        if ease is not None:
            existing["ease"] = ease
        return tracks
    before = [k for k in track["keys"] if k["t"] < t]
    key = {"t": t, "v": value, "ease": ease if ease is not None else (before[-1].get("ease", "linear") if before else "linear")}
    track["keys"] = sorted(track["keys"] + [key], key=lambda k: k["t"])
    return tracks


def set_keys(document: StudioDocument, clip_id: str, values: Dict[Tuple[str, str], Any], t: float,
             merge: Optional[str] = None) -> None:
    """Key several (node, prop) at once: one undo step, merged while dragging."""
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return
    t = max(0.0, min(float(t), float(clip["duration"])))
    tracks = clip["tracks"]
    for (node, prop), value in values.items():
        tracks = put_key(tracks, node, prop, t, value)
    document.set(("clips", clip_id, "tracks"), tracks, text="key", merge=merge)


def set_key(document: StudioDocument, clip_id: str, node: str, prop: str, t: float, value: Any,
            ease: Optional[Any] = None, merge: Optional[str] = None) -> None:
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return
    t = max(0.0, min(float(t), float(clip["duration"])))
    document.set(("clips", clip_id, "tracks"), put_key(clip["tracks"], node, prop, t, value, ease), text="key", merge=merge)


def _key_matches(key: Dict[str, Any], t: float) -> bool:
    return abs(float(key["t"]) - t) <= KEY_EPSILON


def _selected(track: Dict[str, Any], key: Dict[str, Any], refs: Iterable[KeyRef]) -> bool:
    return any(r[0] == track["node"] and r[1] == track["prop"] and _key_matches(key, r[2]) for r in refs)


def delete_keys(document: StudioDocument, clip_id: str, refs: Iterable[KeyRef]) -> None:
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return
    refs = list(refs)
    tracks = []
    for track in copy.deepcopy(clip["tracks"]):
        track["keys"] = [k for k in track["keys"] if not _selected(track, k, refs)]
        if track["keys"]:
            tracks.append(track)
    document.set(("clips", clip_id, "tracks"), tracks, text="delete keys")
    document.select("keys", set(), focus=False)


def move_keys(document: StudioDocument, clip_id: str, refs: Set[KeyRef], delta: float, merge: Optional[str] = None,
              origin: Optional[List[Dict[str, Any]]] = None) -> Set[KeyRef]:
    """Shift keys in time. `origin` (the clip's tracks at drag start) makes a
    drag idempotent: every call moves from the original positions."""
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return refs
    duration = float(clip["duration"])
    moved: Set[KeyRef] = set()
    tracks = copy.deepcopy(origin if origin is not None else clip["tracks"])
    for track in tracks:
        selected = [k for k in track["keys"] if _selected(track, k, refs)]
        if not selected:
            continue
        others = [k for k in track["keys"] if not any(k is chosen for chosen in selected)]
        for key in selected:
            key["t"] = round(max(0.0, min(duration, float(key["t"]) + delta)))
            moved.add((track["node"], track["prop"], key["t"]))
        others = [k for k in others if not any(_key_matches(k, chosen["t"]) for chosen in selected)]
        track["keys"] = sorted(others + selected, key=lambda k: k["t"])
    document.set(("clips", clip_id, "tracks"), tracks, text="move keys", merge=merge)
    return moved


def set_ease(document: StudioDocument, clip_id: str, refs: Iterable[KeyRef], ease: Any, merge: Optional[str] = None) -> None:
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return
    refs = list(refs)
    tracks = copy.deepcopy(clip["tracks"])
    for track in tracks:
        for key in track["keys"]:
            if _selected(track, key, refs):
                key["ease"] = ease
    document.set(("clips", clip_id, "tracks"), tracks, text="ease", merge=merge)


def copy_keys(doc: Dict[str, Any], clip_id: str, refs: Iterable[KeyRef]) -> List[Dict[str, Any]]:
    clip = pj.find(doc["clips"], clip_id)
    if clip is None:
        return []
    refs = list(refs)
    copied = []
    for track in clip["tracks"]:
        for key in track["keys"]:
            if any(r[0] == track["node"] and r[1] == track["prop"] and _key_matches(key, r[2]) for r in refs):
                copied.append({"node": track["node"], "prop": track["prop"], **copy.deepcopy(key)})
    start = min((k["t"] for k in copied), default=0)
    for key in copied:
        key["t"] -= start
    return copied


def paste_keys(document: StudioDocument, clip_id: str, copied: List[Dict[str, Any]], at: float) -> Set[KeyRef]:
    clip = pj.find(document.doc["clips"], clip_id)
    if clip is None:
        return set()
    pasted: Set[KeyRef] = set()
    tracks = clip["tracks"]
    for key in copied:
        t = min(at + key["t"], float(clip["duration"]))
        tracks = put_key(tracks, key["node"], key["prop"], t, key.get("v"), key.get("ease"))
        pasted.add((key["node"], key["prop"], round(t)))
    document.set(("clips", clip_id, "tracks"), tracks, text="paste keys")
    return pasted


# --- machines ----------------------------------------------------------------------
def add_machine(document: StudioDocument, name: str) -> str:
    machine_id = document.new_id("layer")
    state_id = document.new_id("state")
    machine = {**copy.deepcopy(pj.MACHINE_DEFAULTS), "id": machine_id, "name": name, "entry": state_id,
               "states": [{**copy.deepcopy(pj.STATE_DEFAULTS), "id": state_id, "name": "idle", "kind": "empty", "pos": [60, 60]}]}
    document.insert(("machines",), machine, text="add layer")
    document.select("machine", machine_id)
    return machine_id


def add_state(document: StudioDocument, machine_id: str, pos: Tuple[float, float], clip: Optional[str] = None) -> str:
    state_id = document.new_id("state")
    clip_def = pj.find(document.doc["clips"], clip) if clip else None
    state = {**copy.deepcopy(pj.STATE_DEFAULTS), "id": state_id, "name": clip_def["name"] if clip_def else "state",
             "kind": "clip" if clip else "empty", "clip": clip, "pos": [round(pos[0]), round(pos[1])]}
    document.insert(("machines", machine_id, "states"), state, text="add state")
    document.select("state", state_id)
    return state_id


def delete_state(document: StudioDocument, machine_id: str, state_id: str) -> None:
    machine = pj.find(document.doc["machines"], machine_id)
    if machine is None:
        return
    with document.edit("delete state"):
        for transition in [t for t in machine["transitions"] if state_id in (t["from"], t["to"])]:
            document.remove(("machines", machine_id, "transitions"), transition["id"])
        document.remove(("machines", machine_id, "states"), state_id)
        if machine["entry"] == state_id:
            remaining = [s["id"] for s in machine["states"]]
            document.set(("machines", machine_id, "entry"), remaining[0] if remaining else None)
    document.select("state", None)


def add_transition(document: StudioDocument, machine_id: str, source: str, target: str) -> Optional[str]:
    if source == target:
        return None
    transition_id = document.new_id("tr")
    transition = {**copy.deepcopy(pj.TRANSITION_DEFAULTS), "id": transition_id, "from": source, "to": target}
    document.insert(("machines", machine_id, "transitions"), transition, text="add transition")
    document.select("transition", transition_id)
    return transition_id


# --- params, modifiers, sequences ----------------------------------------------------
def add_param(document: StudioDocument, kind: str = "trigger", name: str = "") -> str:
    param_id = document.new_id("param")
    param = {**copy.deepcopy(pj.PARAM_DEFAULTS), "id": param_id, "name": name or param_id, "type": kind}
    document.insert(("params",), param, text="add parameter")
    document.select("param", param_id)
    return param_id


def delete_param(document: StudioDocument, param_id: str) -> None:
    doc = document.doc
    with document.edit("delete parameter"):
        document.remove(("params",), param_id)
        for machine in doc["machines"]:
            for transition in machine["transitions"]:
                path = ("machines", machine["id"], "transitions", transition["id"])
                if transition.get("trigger") == param_id:
                    document.set((*path, "trigger"), None)
                kept = [c for c in transition.get("conditions", []) if c.get("param") != param_id]
                if len(kept) != len(transition.get("conditions", [])):
                    document.set((*path, "conditions"), kept)
        for clip in doc["clips"]:
            if clip.get("driver") == param_id:
                document.set(("clips", clip["id"], "driver"), None)
    document.select("param", None)


def add_modifier(document: StudioDocument, node_id: str, kind: str) -> str:
    modifier_id = document.new_id(kind)
    modifier = {"id": modifier_id, "node": node_id, "type": kind, "enabled": True,
                **copy.deepcopy(pj.MODIFIER_DEFAULTS[kind])}
    document.insert(("modifiers",), modifier, text="add modifier")
    return modifier_id


def add_sequence(document: StudioDocument, name: str) -> str:
    sequence_id = document.new_id("seq")
    sequence = {**copy.deepcopy(pj.SEQUENCE_DEFAULTS), "id": sequence_id, "name": name, "tracks": [{"items": []}]}
    document.insert(("sequences",), sequence, text="add sequence")
    document.select("sequence", sequence_id)
    return sequence_id


# --- mesh ---------------------------------------------------------------------------
# Edits to the base (rest) deformation go to mesh["base"]; a shape is named. The
# Studio's selection holds the shape being edited, "" / None for the base.
def enable_mesh(document: StudioDocument, node_id: str, enabled: bool, cols: int = 4) -> None:
    """Turn the mesh on (a grid over the picture, nothing deformed yet) or off."""
    from app.studio import mesh as meshes

    document.set(("nodes", node_id, "mesh"), meshes.grid(cols, cols) if enabled else None, text="mesh")


def image_size(doc: Dict[str, Any], node_id: str) -> Tuple[float, float]:
    node = pj.find(doc["nodes"], node_id) or {}
    asset = pj.find(doc["assets"], node.get("sprite")) if node.get("sprite") else None
    return (float(asset["w"]), float(asset["h"])) if asset else (1.0, 1.0)


def set_mesh(document: StudioDocument, node_id: str, mesh: Dict[str, Any], text: str = "edit mesh",
             merge: Optional[str] = None) -> None:
    document.set(("nodes", node_id, "mesh"), mesh, text=text, merge=merge)


def add_shape(document: StudioDocument, node_id: str, name: str) -> str:
    from app.studio import mesh as meshes

    node = pj.find(document.doc["nodes"], node_id)
    mesh = copy.deepcopy(node["mesh"])
    name = _free_shape_name(mesh, name)
    mesh["shapes"][name] = meshes.empty_shape(mesh)
    document.set(("nodes", node_id, "mesh"), mesh, text="add shape")
    return name


def _free_shape_name(mesh: Dict[str, Any], name: str) -> str:
    base, counter = name or "shape", 2
    while name in mesh["shapes"] or not name:
        name = f"{base}{counter}"
        counter += 1
    return name


def _shape_tracks(doc: Dict[str, Any], node_id: str, shape: str):
    """(clip id, track index) of every track that animates the shape's weight."""
    prop = f"{pj.SHAPE_PREFIX}{shape}"
    for clip in doc["clips"]:
        for index, track in enumerate(clip["tracks"]):
            if track.get("node") == node_id and track.get("prop") == prop:
                yield clip["id"], index


def delete_shape(document: StudioDocument, node_id: str, shape: str) -> None:
    """The shape and its keys in every clip."""
    mesh = copy.deepcopy(document.get(("nodes", node_id, "mesh")))
    if not mesh or shape not in mesh["shapes"]:
        return
    del mesh["shapes"][shape]
    with document.edit("delete shape"):
        for clip_id, index in reversed(list(_shape_tracks(document.doc, node_id, shape))):
            document.remove(("clips", clip_id, "tracks"), index)
        document.set(("nodes", node_id, "mesh"), mesh, text="delete shape")


def rename_shape(document: StudioDocument, node_id: str, shape: str, name: str) -> str:
    mesh = copy.deepcopy(document.get(("nodes", node_id, "mesh")))
    name = name.strip()
    if not mesh or shape not in mesh["shapes"] or not name or name == shape:
        return shape
    name = _free_shape_name(mesh, name)
    mesh["shapes"] = {(name if key == shape else key): value for key, value in mesh["shapes"].items()}
    with document.edit("rename shape"):
        for clip_id, index in list(_shape_tracks(document.doc, node_id, shape)):
            document.set(("clips", clip_id, "tracks", index, "prop"), f"{pj.SHAPE_PREFIX}{name}")
        document.set(("nodes", node_id, "mesh"), mesh, text="rename shape")
    return name


def apply_shape(document: StudioDocument, node_id: str, shape: str) -> None:
    """Bake the shape into the base (the picture keeps it at rest) and drop it."""
    from app.studio import mesh as meshes

    mesh = document.get(("nodes", node_id, "mesh"))
    if not mesh or shape not in mesh["shapes"]:
        return
    with document.edit("apply shape"):
        for clip_id, index in reversed(list(_shape_tracks(document.doc, node_id, shape))):
            document.remove(("clips", clip_id, "tracks"), index)
        document.set(("nodes", node_id, "mesh"), meshes.apply_shape(mesh, shape), text="apply shape")


def reset_deformation(document: StudioDocument, node_id: str, shape: Optional[str],
                      indices: Optional[Iterable[int]] = None) -> None:
    """Put the points (all without `indices`) of the base or a shape back in place."""
    mesh = copy.deepcopy(document.get(("nodes", node_id, "mesh")))
    if not mesh:
        return
    layer = mesh["shapes"].get(shape) if shape else mesh["base"]
    if layer is None:
        return
    for index in (range(len(layer)) if indices is None else indices):
        if 0 <= index < len(layer):
            layer[index] = [0.0, 0.0]
    document.set(("nodes", node_id, "mesh"), mesh, text="reset mesh")


def rebuild_mesh(document: StudioDocument, node_id: str, kind: str, density: int,
                 outline: Optional[List[Tuple[float, float]]] = None) -> bool:
    """A new set of points keeping the deformation: "grid" (density × density),
    "outline" (along `outline`, image px, with points inside every 1/density
    of the picture). Returns False when there is nothing to build from."""
    from app.studio import mesh as meshes

    mesh = document.get(("nodes", node_id, "mesh"))
    size = image_size(document.doc, node_id)
    if kind == "grid":
        built = meshes.rebuild_grid(mesh, density, density, size) if mesh else meshes.grid(density, density)
    else:
        if not outline or len(outline) < 3:
            return False
        built = meshes.from_outline(mesh, outline, max(size) / max(density, 1), size)
    document.set(("nodes", node_id, "mesh"), built, text="rebuild mesh")
    return True
