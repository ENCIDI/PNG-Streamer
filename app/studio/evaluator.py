"""Evaluates an avatar project frame by frame.

params -> state machine layers -> sequences -> modifiers -> world transforms
(+ springs, mesh deformation) -> render list. Renderers (Qt, browser) only
draw the render list."""
import hashlib
import math
from typing import Any, Dict, List, Optional, Tuple

from app.studio import clips as cl, math2d, mesh as meshes
from app.studio.machine import MachineRuntime
from app.studio.params import Inputs, ParamState, curve_value
from app.studio.project import SHAPE_PREFIX, find, normalize, ordered_nodes

Pose = cl.Pose
PHYSICS_STEP_MS = 1000.0 / 120.0


def rest_pose(node: Dict[str, Any]) -> Dict[str, Any]:
    pose = {
        "x": float(node["x"]),
        "y": float(node["y"]),
        "rotation": float(node["rotation"]),
        "scale_x": float(node["scale"][0]),
        "scale_y": float(node["scale"][1]),
        "skew": float(node["skew"]),
        "opacity": float(node["opacity"]),
        "tint_amount": float((node.get("tint") or {}).get("amount", 0.0)),
        "shake": float(node.get("shake", 0.0) or 0.0),
        "sprite": node["sprite"],
        "visible": bool(node["visible"]),
        "z": int(node["z"]),
    }
    for name in ((node.get("mesh") or {}).get("shapes") or {}):
        pose[SHAPE_PREFIX + name] = 0.0
    return pose


def _seed(text: str) -> float:
    return int(hashlib.md5(text.encode("utf-8")).hexdigest()[:6], 16) / 0xFFFFFF * 100.0


def smooth_noise(t: float, seed: float) -> float:
    return math.sin(t * 2.1 + seed) * 0.5 + math.sin(t * 3.7 + seed * 1.3) * 0.3 + math.sin(t * 6.3 + seed * 0.7) * 0.2


def _hex_to_rgb(color: str) -> Tuple[int, int, int]:
    text = str(color or "#ffffff").lstrip("#")
    try:
        return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)
    except (ValueError, IndexError):
        return 255, 255, 255


class _Spring:
    def __init__(self) -> None:
        self.offset = [0.0, 0.0]  # rotation mode uses [angle, 0]
        self.velocity = [0.0, 0.0]
        self.last_anchor: Optional[Tuple[float, float]] = None
        self.last_speed = (0.0, 0.0)
        self.pending = 0.0


class SequencePlayback:
    def __init__(self, sequence: Dict[str, Any]):
        self.sequence = sequence
        self.elapsed = 0.0
        self.previous = 0.0


class AvatarRuntime:
    def __init__(self, doc: Dict[str, Any], seed: Optional[int] = None):
        import random

        self.now = 0.0
        self.params = ParamState([], random.Random(seed))
        self.machines: Dict[str, MachineRuntime] = {}
        self.sequences: List[SequencePlayback] = []
        self._springs: Dict[str, _Spring] = {}
        self._look: Dict[str, Tuple[float, float]] = {}
        self.events: List[Dict[str, Any]] = []
        self.load(doc)

    # --- project -----------------------------------------------------------------
    def load(self, doc: Dict[str, Any]) -> None:
        self.doc = normalize(doc)
        self.nodes = ordered_nodes(self.doc)
        self.node_by_id = {n["id"]: n for n in self.doc["nodes"]}
        self.assets = {a["id"]: a for a in self.doc["assets"]}
        self.clips = {c["id"]: c for c in self.doc["clips"]}
        self.rest: Pose = {n["id"]: rest_pose(n) for n in self.doc["nodes"]}
        self.params.reconfigure(self.doc["params"])
        machines = {}
        for machine in self.doc["machines"]:
            runtime = self.machines.get(machine["id"])
            if runtime is None:
                runtime = MachineRuntime(machine, self.doc)
            else:
                runtime.reload(machine, self.doc)
            machines[machine["id"]] = runtime
        self.machines = machines
        sequence_ids = {s["id"]: s for s in self.doc["sequences"]}
        self.sequences = [p for p in self.sequences if p.sequence["id"] in sequence_ids]
        for playback in self.sequences:
            playback.sequence = sequence_ids[playback.sequence["id"]]
        modifier_ids = {m["id"] for m in self.doc["modifiers"]}
        self._springs = {k: v for k, v in self._springs.items() if k in modifier_ids}

    # --- control -----------------------------------------------------------------
    def fire(self, key: str) -> bool:
        param = self._param(key)
        return bool(param) and self.params.fire(param["id"], self.now)

    def set_param(self, key: str, value: Any) -> bool:
        param = self._param(key)
        return bool(param) and self.params.set(param["id"], value, self.now)

    def _param(self, key: str) -> Optional[Dict[str, Any]]:
        from app.studio.project import find_param

        return find_param(self.doc, key)

    def play_sequence(self, key: str) -> bool:
        text = str(key).strip()
        sequence = find(self.doc["sequences"], text) or next(
            (s for s in self.doc["sequences"] if str(s.get("name", "")).casefold() == text.casefold()), None
        )
        if sequence is None:
            return False
        self.sequences = [p for p in self.sequences if p.sequence["id"] != sequence["id"]]
        self.sequences.append(SequencePlayback(sequence))
        return True

    # --- frame -------------------------------------------------------------------
    def step(self, dt: float, inputs: Optional[Inputs] = None) -> Dict[str, Any]:
        dt = max(0.0, min(dt, 250.0))
        self.now += dt
        self.params.update(inputs or Inputs(), self.now, dt)
        for sequence in self.doc["sequences"]:
            if sequence.get("trigger") and self.params.is_set(sequence["trigger"]):
                self.params.consume(sequence["trigger"])
                self.play_sequence(sequence["id"])

        pose: Pose = {nid: dict(values) for nid, values in self.rest.items()}
        self.events = []
        for machine in self.doc["machines"]:
            runtime = self.machines[machine["id"]]
            layer = runtime.step(dt, self.params, self.rest)
            self.events.extend(runtime.events)
            self._apply_layer(pose, layer, machine)
        self._apply_sequences(pose, dt)
        for event in self.events:
            if event.get("fire"):
                self.params.fire(event["fire"], self.now)
        self._apply_modifiers(pose)
        return self._render(pose, dt)

    def _apply_layer(self, pose: Pose, layer: Pose, machine: Dict[str, Any]) -> None:
        mask = machine.get("mask")
        weight = min(max(float(machine.get("weight", 1.0)), 0.0), 1.0)
        additive = machine.get("mode") == "additive"
        for node_id, values in layer.items():
            if node_id not in pose or (mask and node_id not in mask):
                continue
            target = pose[node_id]
            rest = self.rest[node_id]
            for prop, value in values.items():
                if prop.startswith("_"):
                    target[prop] = value
                    continue
                if cl.is_step(prop):
                    if weight >= 0.5:
                        target[prop] = value
                    continue
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    continue
                if additive:
                    if prop in ("scale_x", "scale_y", "opacity"):
                        base = rest.get(prop, 1.0) or 1.0
                        target[prop] = float(target.get(prop, base)) * (1 + (value / base - 1) * weight)
                    else:
                        target[prop] = float(target.get(prop, 0.0)) + (value - float(rest.get(prop, 0.0))) * weight
                else:
                    current = float(target.get(prop, rest.get(prop, 0.0)) or 0.0)
                    target[prop] = current + (value - current) * weight

    def _apply_sequences(self, pose: Pose, dt: float) -> None:
        alive = []
        for playback in self.sequences:
            sequence = playback.sequence
            playback.previous = playback.elapsed
            playback.elapsed += dt
            t = playback.elapsed
            for marker in sequence.get("markers", []):
                if playback.previous < float(marker.get("t", 0)) <= t:
                    self.events.append(marker)
            for track in sequence.get("tracks", []):
                for item in track.get("items", []):
                    clip = self.clips.get(item.get("clip"))
                    start, length = float(item["start"]), float(item["length"])
                    if clip is None or not (start <= t < start + length):
                        continue
                    local = t - start
                    weight = 1.0
                    if item.get("fade_in"):
                        weight = min(weight, local / float(item["fade_in"]))
                    if item.get("fade_out"):
                        weight = min(weight, (start + length - t) / float(item["fade_out"]))
                    sample = cl.sample(clip, cl.local_time(clip, local * float(item.get("speed", 1.0) or 1.0)))
                    self._apply_layer(pose, sample, {"mode": "override", "weight": max(0.0, min(weight, 1.0))})
            if t < float(sequence.get("length", 0)):
                alive.append(playback)
        self.sequences = alive

    def _scale(self, param: Optional[str]) -> float:
        return self.params.normalized(param) if param else 1.0

    def _apply_modifiers(self, pose: Pose) -> None:
        seconds = self.now / 1000.0
        for modifier in self.doc["modifiers"]:
            node = modifier.get("node")
            if not modifier.get("enabled", True) or node not in pose:
                continue
            values = pose[node]
            kind = modifier["type"]
            if kind == "wave":
                period = max(float(modifier["period_ms"]), 1.0) / 1000.0
                delta = float(modifier["amplitude"]) * math.sin(2 * math.pi * seconds / period + float(modifier["phase"]))
                self._add(values, modifier["prop"], delta * self._scale(modifier.get("param")))
            elif kind == "noise":
                delta = float(modifier["amount"]) * smooth_noise(seconds * float(modifier["frequency"]), _seed(modifier["id"]))
                self._add(values, modifier["prop"], delta * self._scale(modifier.get("param")))
            elif kind == "drive":
                param = modifier.get("param")
                if param in self.params.defs:
                    value = curve_value(modifier.get("curve") or [[0, 0], [1, 1]], self.params.normalized(param))
                    if modifier.get("mode") == "set":
                        values[modifier["prop"]] = value
                    else:
                        self._add(values, modifier["prop"], value)
            elif kind == "look":
                tx = self.params.normalized(modifier.get("param_x")) * 2 - 1 if modifier.get("param_x") else 0.0
                ty = self.params.normalized(modifier.get("param_y")) * 2 - 1 if modifier.get("param_y") else 0.0
                previous = self._look.get(modifier["id"], (tx, ty))
                smooth = float(modifier.get("smooth_ms", 0) or 0)
                factor = 1.0 if smooth <= 0 else 1.0 - math.exp(-PHYSICS_STEP_MS * 2 / smooth)
                current = (previous[0] + (tx - previous[0]) * factor, previous[1] + (ty - previous[1]) * factor)
                self._look[modifier["id"]] = current
                if modifier.get("mode") == "rotate":
                    self._add(values, "rotation", current[0] * float(modifier["range_x"]))
                else:
                    self._add(values, "x", current[0] * float(modifier["range_x"]))
                    self._add(values, "y", current[1] * float(modifier["range_y"]))

    @staticmethod
    def _add(values: Dict[str, Any], prop: str, delta: float) -> None:
        if cl.is_step(prop):
            return
        try:
            values[prop] = float(values.get(prop, 1.0 if prop in ("scale_x", "scale_y", "opacity") else 0.0)) + delta
        except (TypeError, ValueError):
            pass

    # --- world + render ------------------------------------------------------------
    def _spring_modifiers(self) -> Dict[str, Dict[str, Any]]:
        return {
            m["node"]: m
            for m in self.doc["modifiers"]
            if m["type"] == "spring" and m.get("enabled", True) and m.get("node") in self.node_by_id
        }

    def _render(self, pose: Pose, dt: float, physics: bool = True) -> Dict[str, Any]:
        springs = self._spring_modifiers() if physics else {}
        # frames: node space with the origin at the node's pivot (children live
        # here); world: how the node's image is drawn (frame shifted by -pivot).
        frames: Dict[str, math2d.Matrix] = {}
        world: Dict[str, math2d.Matrix] = {}
        visible_world: Dict[str, bool] = {}
        opacity_world: Dict[str, float] = {}
        seconds = self.now / 1000.0
        items: List[Tuple[float, int, Dict[str, Any]]] = []
        for order, node in enumerate(self.nodes):
            nid = node["id"]
            values = pose[nid]
            parent = node["parent"]
            parent_matrix = frames.get(parent, math2d.IDENTITY) if parent else math2d.IDENTITY
            x, y = float(values["x"]), float(values["y"])
            rotation = float(values["rotation"])
            shake = float(values.get("shake", 0.0) or 0.0)
            if shake and physics:
                seed = _seed(nid)
                x += smooth_noise(seconds * 26.0, seed) * shake
                y += smooth_noise(seconds * 31.0, seed + 3.1) * shake
            spring = springs.get(nid)
            if spring is not None:
                anchor = math2d.apply(parent_matrix, x, y)
                dx, dy, dangle = self._step_spring(spring, anchor, dt)
                x += dx
                y += dy
                rotation += dangle
            px, py = node["pivot"]
            frame = math2d.multiply(
                parent_matrix,
                math2d.local_matrix(x, y, rotation, float(values["scale_x"]), float(values["scale_y"]), float(values["skew"]), 0.0, 0.0),
            )
            frames[nid] = frame
            matrix = math2d.multiply(frame, math2d.translate(-float(px), -float(py)))
            world[nid] = matrix
            visible = bool(values["visible"]) and (visible_world.get(parent, True) if parent else True)
            visible_world[nid] = visible
            opacity = max(0.0, min(float(values["opacity"]), 1.0)) * (opacity_world.get(parent, 1.0) if parent else 1.0)
            opacity_world[nid] = opacity
            if not visible or opacity <= 0.001:
                continue
            sprite = values.get("sprite")
            asset = self.assets.get(sprite)
            if asset is None:
                continue
            base = {
                "node": nid,
                "m": math2d.rounded(matrix),
                "o": round(opacity, 4),
                "blend": node["blend"],
            }
            tint_amount = max(0.0, min(float(values.get("tint_amount", 0.0) or 0.0), 1.0))
            if tint_amount > 0:
                base["tint"] = [*_hex_to_rgb((node.get("tint") or {}).get("color")), round(tint_amount, 3)]
            if node.get("mesh"):
                weights = {k[len(SHAPE_PREFIX):]: float(v or 0) for k, v in values.items() if k.startswith(SHAPE_PREFIX)}
                w, h = float(asset["w"]), float(asset["h"])
                points = meshes.deformed_points(node["mesh"], w, h, weights)
                base["mesh"] = {
                    "src": [round(c, 2) for p in meshes.source_points(node["mesh"], w, h) for c in p],
                    "pts": [round(c, 2) for p in points for c in p],
                    "tris": [v for tri in node["mesh"]["triangles"] for v in tri],
                }
            z = int(values.get("z", 0) or 0)
            from_sprite = values.get("_sprite_from")
            if from_sprite and from_sprite in self.assets and from_sprite != sprite:
                under = dict(base, asset=from_sprite, w=self.assets[from_sprite]["w"], h=self.assets[from_sprite]["h"])
                under.pop("mesh", None)
                items.append((z, order * 2, under))
                base["o"] = round(opacity * float(values.get("_sprite_w", 1.0)), 4)
            items.append((z, order * 2 + 1, dict(base, asset=sprite, w=asset["w"], h=asset["h"])))
        items.sort(key=lambda item: (item[0], item[1]))
        return {
            "t": round(self.now, 1),
            "canvas": dict(self.doc["canvas"]),
            "items": [item for _, _, item in items],
            "world": world,
            "frames": frames,
        }

    def _step_spring(self, modifier: Dict[str, Any], anchor: Tuple[float, float], dt: float) -> Tuple[float, float, float]:
        state = self._springs.setdefault(modifier["id"], _Spring())
        if state.last_anchor is None:
            state.last_anchor = anchor
            return 0.0, 0.0, 0.0
        state.pending += dt
        stiffness = 20.0 + float(modifier["stiffness"]) * 300.0
        damping = 2.0 + float(modifier["damping"]) * 30.0
        strength = float(modifier["strength"])
        gravity = float(modifier.get("gravity", 0.0))
        limit = abs(float(modifier.get("limit", 35.0)))
        frame_dt = max(dt, 1e-3) / 1000.0
        speed = ((anchor[0] - state.last_anchor[0]) / frame_dt, (anchor[1] - state.last_anchor[1]) / frame_dt)
        accel = ((speed[0] - state.last_speed[0]) / frame_dt, (speed[1] - state.last_speed[1]) / frame_dt)
        state.last_anchor = anchor
        state.last_speed = speed
        step = PHYSICS_STEP_MS / 1000.0
        while state.pending >= PHYSICS_STEP_MS:
            state.pending -= PHYSICS_STEP_MS
            if modifier["mode"] == "rotation":
                force = -stiffness * state.offset[0] - damping * state.velocity[0] - accel[0] * strength * 0.05
                state.velocity[0] += force * step
                state.offset[0] = max(-limit, min(limit, state.offset[0] + state.velocity[0] * step))
            else:
                for axis in (0, 1):
                    push = -accel[axis] * strength * 0.01 + (gravity if axis == 1 else 0.0)
                    force = -stiffness * state.offset[axis] - damping * state.velocity[axis] + push
                    state.velocity[axis] += force * step
                    state.offset[axis] = max(-limit, min(limit, state.offset[axis] + state.velocity[axis] * step))
        if modifier["mode"] == "rotation":
            return 0.0, 0.0, state.offset[0]
        return state.offset[0], state.offset[1], 0.0

    # --- editor previews -------------------------------------------------------------
    def rest_frame(self) -> Dict[str, Any]:
        """The rig without any animation (Studio "Rig" mode)."""
        pose: Pose = {nid: dict(values) for nid, values in self.rest.items()}
        return self._render(pose, 0.0, physics=False)

    def clip_frame(self, clip_id: Optional[str], t: float, overlay: Optional[Pose] = None) -> Dict[str, Any]:
        """One clip at time t on top of the rest pose (Studio "Animate" mode)."""
        pose: Pose = {nid: dict(values) for nid, values in self.rest.items()}
        clip = self.clips.get(clip_id)
        if clip is not None:
            self._apply_layer(pose, cl.sample(clip, t), {"mode": "override", "weight": 1.0})
        if overlay:
            self._apply_layer(pose, overlay, {"mode": "override", "weight": 1.0})
        return self._render(pose, 0.0, physics=False)

    # --- debug ---------------------------------------------------------------------
    def debug(self) -> Dict[str, Any]:
        return {
            "params": self.params.snapshot(),
            "machines": {mid: runtime.info() for mid, runtime in self.machines.items()},
            "sequences": [{"id": p.sequence["id"], "t": round(p.elapsed, 1)} for p in self.sequences],
        }
