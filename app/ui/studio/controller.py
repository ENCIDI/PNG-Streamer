"""Studio state shared by all panels: mode, playhead, playback, simulation and
the frame shown on the canvas.

Modes: "rig" shows the rest pose and edits it; "animate" shows the selected
clip at the playhead and every canvas edit writes a key there; "logic" runs
the whole avatar (machines, sequences, physics) like on stream."""
import copy
import time
from typing import Tuple, Any, Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from app.modules import audio_manager as am
from app.studio import clips as cl, easing, project as pj
from app.studio.evaluator import AvatarRuntime
from app.studio.params import Inputs
from app.ui.studio import edit_ops as ops
from app.ui.studio.document import StudioDocument

FPS = 60
RECORD_SECONDS = 10

# Node fields behind each animatable property in the rest pose.
REST_PATHS = {
    "x": ("x",), "y": ("y",), "rotation": ("rotation",), "skew": ("skew",), "opacity": ("opacity",),
    "shake": ("shake",), "sprite": ("sprite",), "visible": ("visible",), "z": ("z",),
    "scale_x": ("scale", 0), "scale_y": ("scale", 1), "tint_amount": ("tint", "amount"),
}


class StudioController(QObject):
    frame_changed = Signal()
    mode_changed = Signal()
    pending_changed = Signal()  # unrecorded Animation edits appeared or went away
    playhead_changed = Signal()
    playing_changed = Signal()
    simulation_changed = Signal()

    def __init__(self, document: StudioDocument):
        super().__init__()
        self.document = document
        self.mode = "rig"
        self.playhead = 0.0
        self.playing = False
        self.loop = True
        # Auto-key on: every change on the Animation page records a key. Off (the
        # default, like After Effects and Blender): properties already animated
        # in the clip get a key, the rest edit the rig; I / ◆ add keys by hand.
        self.auto_key = False
        self.live_mic = True
        self.sim_volume = 0.0  # 0..100 when the live mic is off
        self.sim_typing = False  # the "typing" button held down
        self.sim_presses = 0     # key presses since the last frame
        self.recording: Optional[List[float]] = None
        self.recorded: List[float] = []
        self._replay_index = 0
        self.frame: Optional[Dict[str, Any]] = None
        self.preview_shape = None
        # Animation never touches the rest pose (that is the Rig page's job, like
        # Spine's Setup mode). A change to a property that has no key in the clip
        # stays here, shown but not recorded, until it is keyed (◆ / I, or Auto-key)
        # or thrown away by moving the playhead, switching clips or leaving the page.
        self.pending: Dict[str, Dict[str, Any]] = {}
        # Work area (After Effects' B / N): playback loops between these two times.
        self.work_area: Optional[Tuple[float, float]] = None
        self.transition_preview: Optional[Dict[str, Any]] = None
        self.debug: Dict[str, Any] = {}
        # Whose controls drive the live preview: a profile that uses this scene
        # (thresholds, blink timing… exactly as on stream) or None for the
        # scene's own default sources.
        self.preview_profile_id: Optional[int] = self._default_profile()
        self._runtime = AvatarRuntime(self._bound_doc())
        self._runtime_revision = document.revision
        self._last = time.perf_counter()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(1000 // FPS)
        document.changed.connect(lambda _: self._sync_runtime())
        document.selection_changed.connect(self._on_selection)
        self._render()  # the rig is visible before anything is edited

    # --- runtime ---------------------------------------------------------------
    @property
    def runtime(self) -> AvatarRuntime:
        return self._runtime

    def profiles_using_scene(self) -> List[Dict[str, Any]]:
        from app.modules import storage_manager as sm

        return [p for p in sm.list_profiles() if p.get("mode") == "advanced" and p.get("avatar") == self.document.avatar_id]

    def _default_profile(self) -> Optional[int]:
        from app.modules import logic_manager as lm

        users = self.profiles_using_scene()
        active = lm.get_active_image_profile() or {}
        if any(p["id"] == active.get("id") for p in users):
            return active["id"]
        return users[0]["id"] if users else None

    def preview_profile(self) -> Optional[Dict[str, Any]]:
        return next((p for p in self.profiles_using_scene() if p["id"] == self.preview_profile_id), None)

    def _bound_doc(self) -> Dict[str, Any]:
        from app.studio.bindings import bind

        return bind(copy.deepcopy(self.document.doc), self.preview_profile())

    def set_preview_profile(self, profile_id: Optional[int]) -> None:
        self.preview_profile_id = profile_id
        self._runtime.load(self._bound_doc())
        self.simulation_changed.emit()

    def _sync_runtime(self) -> None:
        if self._runtime_revision != self.document.revision:
            self._runtime.load(self._bound_doc())
            self._runtime_revision = self.document.revision
        if not self.playing and self.mode != "logic":
            self._render()

    def _on_selection(self) -> None:
        if self.pending and self.document.selected("clip") != self._pending_clip:
            self.discard_pending()
        if self.document.selected("clip") != getattr(self, "_work_clip", None):
            self._work_clip = self.document.selected("clip")
            self.work_area = None  # a work area belongs to one clip
        clip = self.clip()
        if clip is not None and self.playhead > clip["duration"]:
            self.set_playhead(0)
        elif self.mode != "logic":
            self._render()

    def clip(self) -> Optional[Dict[str, Any]]:
        clip_id = self.document.selected("clip")
        return pj.find(self.document.doc["clips"], clip_id) if clip_id else None

    def _volume(self) -> float:
        if self.recording is not None:
            volume = am.get_current_volume()
            self.recording.append(volume)
            if len(self.recording) >= RECORD_SECONDS * FPS:
                self.stop_recording()
            return volume
        if self.recorded and not self.live_mic:
            volume = self.recorded[self._replay_index % len(self.recorded)]
            self._replay_index += 1
            return volume
        return am.get_current_volume() if self.live_mic else self.sim_volume

    @staticmethod
    def _mouse():
        """The cursor relative to its screen, -1..1 — as the stream sees it."""
        from PySide6.QtGui import QCursor, QGuiApplication

        cursor = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        if screen is None:
            return 0.0, 0.0
        geometry = screen.geometry()
        return (max(-1.0, min(1.0, (cursor.x() - geometry.center().x()) / max(geometry.width() / 2, 1))),
                max(-1.0, min(1.0, (cursor.y() - geometry.center().y()) / max(geometry.height() / 2, 1))))

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = (now - self._last) * 1000.0
        self._last = now
        if self.transition_preview is not None and self.mode != "logic":
            self._tick_transition(dt)
            return
        if self.mode == "logic":
            mouse_x, mouse_y = self._mouse()
            presses, self.sim_presses = self.sim_presses, 0
            self.frame = self._runtime.step(dt, Inputs(volume=self._volume(), mouse_x=mouse_x, mouse_y=mouse_y,
                                                       keyboard=self.sim_typing, key_presses=presses))
            self.debug = self._runtime.debug()
            self.frame_changed.emit()
            return
        if self.playing and self.mode == "animate":
            clip = self.clip()
            if clip is None:
                self.set_playing(False)
                return
            duration = float(clip["duration"])
            start, end = self.work_area or (0.0, duration)
            end = min(end, duration)
            position = self.playhead + dt
            if position < start:
                position = start
            if position >= end:
                if self.loop:
                    position = start + (position - start) % max(end - start, 1.0)
                else:
                    position = end
                    self.set_playing(False)
            self.playhead = position
            self.playhead_changed.emit()
            self._render()

    def _render(self) -> None:
        overlay = None
        if self.preview_shape is not None and self.mode == "rig":
            # sculpting a shape on Rig shows it at full strength; never anywhere else
            node_id, shape = self.preview_shape
            overlay = {node_id: {f"{pj.SHAPE_PREFIX}{shape}": 1.0}}
        if self.mode == "animate":
            if self.pending:
                overlay = {**{nid: dict(v) for nid, v in self.pending.items()}, **(overlay or {})}
            self.frame = self._runtime.clip_frame(self.document.selected("clip"), self.playhead, overlay)
        elif overlay:
            self.frame = self._runtime.clip_frame(None, 0.0, overlay)
        else:
            self.frame = self._runtime.rest_frame()
        self.frame_changed.emit()

    def set_preview_shape(self, node_id: Optional[str], shape: Optional[str]) -> None:
        """While sculpting, show the shape at full weight."""
        self.preview_shape = (node_id, shape) if node_id and shape else None
        if self.mode != "logic":
            self._render()

    # --- mode and playback -------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.discard_pending()
        self.transition_preview = None
        self.mode = mode
        self.set_playing(False)
        if mode == "logic":
            self._runtime = AvatarRuntime(self._bound_doc())
            self._runtime_revision = self.document.revision
        self.mode_changed.emit()
        if mode != "logic":
            self._render()

    def set_playhead(self, t: float) -> None:
        clip = self.clip()
        duration = float(clip["duration"]) if clip else 0.0
        playhead = max(0.0, min(float(t), duration))
        if abs(playhead - self.playhead) > 0.5:
            self.discard_pending()  # an unrecorded change belongs to the moment it was made
        self.playhead = playhead
        self.playhead_changed.emit()
        if self.mode == "animate":
            self._render()

    def set_playing(self, playing: bool) -> None:
        if playing and (self.mode != "animate" or self.clip() is None):
            playing = False
        if playing != self.playing:
            self.playing = playing
            self._last = time.perf_counter()
            self.playing_changed.emit()

    def set_work_area(self, start: Optional[float] = None, end: Optional[float] = None) -> None:
        """B sets the start at the playhead, N the end; clear() goes back to the whole clip."""
        clip = self.clip()
        if clip is None:
            return
        duration = float(clip["duration"])
        current_start, current_end = self.work_area or (0.0, duration)
        start = current_start if start is None else start
        end = current_end if end is None else end
        if end <= start:
            start, end = (start, duration) if start < duration else (0.0, end)
        self.work_area = None if (start <= 0.0 and end >= duration) else (start, end)
        self.playhead_changed.emit()

    def clear_work_area(self) -> None:
        self.work_area = None
        self.playhead_changed.emit()

    def toggle_play(self) -> None:
        self.set_playing(not self.playing)

    # --- simulation (logic mode) ---------------------------------------------------------
    def fire(self, key: str) -> None:
        self._runtime.fire(key)

    def set_param(self, key: str, value: Any) -> None:
        self._runtime.set_param(key, value)

    def play_sequence(self, key: str) -> None:
        self._runtime.play_sequence(key)

    def jump_to_state(self, machine_id: str, state_id: str) -> None:
        runtime = self._runtime.machines.get(machine_id)
        if runtime is not None:
            runtime.jump(state_id)

    def set_live_mic(self, live: bool) -> None:
        self.live_mic = live
        if live:
            self.recorded = []
        self.simulation_changed.emit()

    # --- transition preview ------------------------------------------------------------
    PREVIEW_LEAD_MS = 400.0

    def preview_transition(self, machine_id: Optional[str], transition_id: Optional[str]) -> None:
        """Loop "source state -> target state" on the canvas."""
        if machine_id is None or transition_id is None:
            self.transition_preview = None
            self._render()
            return
        self.transition_preview = {"machine": machine_id, "transition": transition_id, "tau": -self.PREVIEW_LEAD_MS}
        self.simulation_changed.emit()

    def _state_pose(self, machine: Dict[str, Any], state_id: Any, t: float) -> Dict[str, Any]:
        state = pj.find(machine["states"], state_id)
        if state is None or state["kind"] == "empty":
            return {}
        clip = self._runtime.clips.get(state.get("clip"))
        if clip is None:
            return {}
        return cl.sample(clip, cl.local_time(clip, max(t, 0.0) * float(state.get("speed", 1.0) or 1.0)))

    def transition_times(self, transition: Dict[str, Any], machine: Dict[str, Any]) -> float:
        """When (in the source clip's time) the transition starts."""
        exit_spec = transition.get("exit") or {}
        state = pj.find(machine["states"], transition["from"]) if transition["from"] != "*" else None
        clip = self._runtime.clips.get(state.get("clip")) if state else None
        mode = exit_spec.get("mode")
        if mode == "time":
            return float(exit_spec.get("time", 0) or 0)
        if mode == "end" and clip:
            return float(clip["duration"])
        if mode == "marker" and clip:
            marker = next((m for m in clip.get("markers", []) if m.get("name") == exit_spec.get("marker")), None)
            return float(marker["t"]) if marker else 0.0
        return 0.0

    def _tick_transition(self, dt: float) -> None:
        preview = self.transition_preview
        machine = pj.find(self.document.doc["machines"], preview["machine"])
        transition = pj.find(machine["transitions"], preview["transition"]) if machine else None
        if transition is None:
            self.transition_preview = None
            return
        duration = float(transition.get("duration", 0) or 0)
        preview["tau"] += dt
        if preview["tau"] > duration + self.PREVIEW_LEAD_MS * 2:
            preview["tau"] = -self.PREVIEW_LEAD_MS
        tau = preview["tau"]
        start = self.transition_times(transition, machine)
        source_pose = self._state_pose(machine, transition["from"], start + tau) if transition["from"] != "*" else {}
        target_pose = self._state_pose(machine, transition["to"], float(transition.get("offset", 0) or 0) + max(tau, 0.0))
        if tau < 0:
            pose = source_pose
        elif duration <= 0 or tau >= duration:
            pose = target_pose
        else:
            weight = easing.ease(transition.get("curve", "linear"), tau / duration)
            pose = cl.blend(source_pose, target_pose, weight, self._runtime.rest)
        self.frame = self._runtime.clip_frame(None, 0.0, pose)
        self.frame_changed.emit()

    def start_recording(self) -> None:
        self.recording = []
        self.simulation_changed.emit()

    def stop_recording(self) -> None:
        if self.recording is not None:
            self.recorded = self.recording
            self.recording = None
            self._replay_index = 0
            self.live_mic = False
            self.simulation_changed.emit()

    # --- editing from the canvas --------------------------------------------------------
    # --- unrecorded edits (Animation) -------------------------------------------------------
    _pending_clip: Optional[str] = None

    def is_pending(self, node_id: str, prop: str) -> bool:
        return prop in self.pending.get(node_id, {})

    def _set_pending(self, node_id: str, values: Dict[str, Any]) -> None:
        if not values:
            return
        self._pending_clip = self.document.selected("clip")
        self.pending.setdefault(node_id, {}).update(values)
        self.pending_changed.emit()
        self._render()

    def discard_pending(self) -> None:
        if not self.pending:
            return
        self.pending = {}
        self.pending_changed.emit()
        if self.mode == "animate":
            self._render()

    def key_pending(self) -> bool:
        """Record every unrecorded change as keys at the playhead."""
        clip = self.clip()
        if not self.pending or clip is None or self.mode != "animate":
            return False
        values = {(nid, prop): value for nid, props in self.pending.items() for prop, value in props.items()}
        self.pending = {}
        ops.set_keys(self.document, clip["id"], values, self.playhead)
        self.pending_changed.emit()
        return True

    def edit_props(self, node_id: str, values: Dict[str, Any], merge: Optional[str] = None) -> None:
        """Rig mode changes the rest pose. Animate mode keys the playhead: properties
        animated in the clip (or all of them with Auto-key) get a key, the others
        become unrecorded changes — never a change of the rest pose."""
        if self.mode == "animate":
            clip = self.clip()
            if clip is None:
                self._set_pending(node_id, values)
                return
            if self.auto_key:
                keyed, rest = values, {}
            else:
                keyed = {p: v for p, v in values.items() if ops.track_index(clip, node_id, p) is not None}
                rest = {p: v for p, v in values.items() if p not in keyed}
            if keyed:
                for prop in keyed:
                    self.pending.get(node_id, {}).pop(prop, None)
                ops.set_keys(self.document, clip["id"], {(node_id, prop): value for prop, value in keyed.items()},
                             self.playhead, merge=merge)
            self._set_pending(node_id, rest)
            return
        node = self.document.get(("nodes", node_id))
        if node is None:
            return
        node = copy.deepcopy(node)
        for prop, value in values.items():
            path = REST_PATHS.get(prop)
            if path is None:
                continue
            target = node
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
        from app.ui.studio.undo_names import layer_change

        self.document.set(("nodes", node_id), node, merge=merge, label=layer_change(self.document.doc, node_id, values))

    def edit_many(self, values: Dict[str, Dict[str, Any]], merge: Optional[str] = None) -> None:
        """Several layers in one step (moving a multi-selection)."""
        if self.mode == "animate":
            for node_id, props in values.items():
                self.edit_props(node_id, props, merge=f"{merge}-{node_id}" if merge else None)
            return
        nodes = copy.deepcopy(self.document.doc["nodes"])
        for node in nodes:
            for prop, value in values.get(node["id"], {}).items():
                path = REST_PATHS.get(prop)
                if path is None:
                    continue
                target = node
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
        self.document.set(("nodes",), nodes, text="move layers", merge=merge)

    def edit_prop(self, node_id: str, prop: str, value: Any, merge: Optional[str] = None) -> None:
        self.edit_props(node_id, {prop: value}, merge)

    # --- keys --------------------------------------------------------------------------
    TRANSFORM_PROPS = ("x", "y", "rotation", "scale_x", "scale_y")

    def key_state(self, node_id: str, prop: str) -> str:
        """"none" (not animated), "animated" (keys elsewhere), "key" (a key here) or
        "pending" (changed but not recorded)."""
        if self.mode == "animate" and self.is_pending(node_id, prop):
            return "pending"
        clip = self.clip() if self.mode == "animate" else None
        index = ops.track_index(clip, node_id, prop) if clip else None
        if index is None:
            return "none"
        keys = clip["tracks"][index]["keys"]
        return "key" if any(abs(k["t"] - self.playhead) <= ops.KEY_EPSILON for k in keys) else "animated"

    def add_keys(self, node_id: str, props) -> bool:
        """Key the current values of `props` at the playhead (the I key), unrecorded
        changes included."""
        clip = self.clip()
        if self.mode != "animate" or clip is None:
            return False
        values = {(node_id, prop): self.current_value(node_id, prop) for prop in props}
        for prop in props:
            self.pending.get(node_id, {}).pop(prop, None)
        if node_id in self.pending and not self.pending[node_id]:
            del self.pending[node_id]
        ops.set_keys(self.document, clip["id"], values, self.playhead)
        self.pending_changed.emit()
        return True

    def toggle_key(self, node_id: str, prop: str) -> None:
        clip = self.clip()
        if self.mode != "animate" or clip is None:
            return
        if self.key_state(node_id, prop) == "pending":
            self.add_keys(node_id, [prop])
        elif self.key_state(node_id, prop) == "key":
            ops.delete_keys(self.document, clip["id"], [(node_id, prop, float(round(self.playhead)))])
        else:
            self.add_keys(node_id, [prop])

    def key_times(self, node_id: Optional[str] = None) -> List[float]:
        clip = self.clip()
        if clip is None:
            return []
        return sorted({float(k["t"]) for t in clip["tracks"] if node_id is None or t["node"] == node_id for k in t["keys"]})

    def jump_key(self, direction: int) -> None:
        """Previous / next key of the selected layer (or of the whole clip)."""
        times = self.key_times(self.document.selected("node")) or self.key_times()
        if direction > 0:
            later = [t for t in times if t > self.playhead + ops.KEY_EPSILON]
            if later:
                self.set_playhead(later[0])
        else:
            earlier = [t for t in times if t < self.playhead - ops.KEY_EPSILON]
            if earlier:
                self.set_playhead(earlier[-1])

    def current_value(self, node_id: str, prop: str) -> Any:
        if self.mode == "animate" and prop in self.pending.get(node_id, {}):
            return self.pending[node_id][prop]
        clip = self.clip() if self.mode == "animate" else None
        return ops.value_at(self.document.doc, clip, node_id, prop, self.playhead)

    def set_pivot(self, node_id: str, pivot: List[float], position: List[float], merge: Optional[str] = None) -> None:
        """Pivot changes are rig edits in every mode (they are not animatable)."""
        node = self.document.get(("nodes", node_id))
        if node is None:
            return
        node = copy.deepcopy(node)
        node["pivot"] = [round(pivot[0], 2), round(pivot[1], 2)]
        node["x"], node["y"] = round(position[0], 2), round(position[1], 2)
        self.document.set(("nodes", node_id), node, text="pivot", merge=merge)
