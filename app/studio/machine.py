"""One layer of a state machine: plays states, follows transitions, blends."""
from typing import Any, Dict, List, Optional, Tuple

from app.studio import clips as cl, easing
from app.studio.params import ParamState
from app.studio.project import find

Pose = cl.Pose


def _compare(value: float, op: str, target: float) -> bool:
    return {
        ">": value > target,
        ">=": value >= target,
        "<": value < target,
        "<=": value <= target,
        "==": abs(value - target) < 1e-6,
        "!=": abs(value - target) >= 1e-6,
    }.get(op, False)


class _Playing:
    """A state being played: its clip time and the markers it crossed."""

    def __init__(self, state: Dict[str, Any], start: float = 0.0):
        self.state = state
        self.elapsed = start
        self.previous = start

    def advance(self, dt: float) -> None:
        self.previous = self.elapsed
        self.elapsed += dt * float(self.state.get("speed", 1.0) or 0.0)


class MachineRuntime:
    def __init__(self, machine: Dict[str, Any], doc: Dict[str, Any]):
        self.machine = machine
        self.clips = {c["id"]: c for c in doc["clips"]}
        self.current: Optional[_Playing] = None
        self.source: Optional[_Playing] = None  # state we are blending away from
        self.transition: Optional[Dict[str, Any]] = None
        self.transition_elapsed = 0.0
        self.events: List[Dict[str, Any]] = []  # markers crossed this frame
        entry = find(machine["states"], machine.get("entry"))
        if entry is not None:
            self.current = _Playing(entry)

    def reload(self, machine: Dict[str, Any], doc: Dict[str, Any]) -> None:
        """Hot reload: keep playing the same state if it still exists."""
        self.machine = machine
        self.clips = {c["id"]: c for c in doc["clips"]}
        current_id = self.current.state["id"] if self.current else None
        state = find(machine["states"], current_id) or find(machine["states"], machine.get("entry"))
        if state is None:
            self.current = None
        elif self.current is None or self.current.state["id"] != state["id"]:
            self.current = _Playing(state)
        else:
            self.current.state = state
        self.source = None
        self.transition = None

    # --- evaluation ------------------------------------------------------------
    def _state_pose(self, playing: Optional[_Playing], params: ParamState) -> Pose:
        if playing is None:
            return {}
        state = playing.state
        if state["kind"] == "empty":
            return {}
        if state["kind"] == "blend1d":
            return self._blend1d(state, playing.elapsed, params)
        clip = self.clips.get(state.get("clip"))
        if clip is None:
            return {}
        return cl.sample(clip, self._clip_time(clip, playing.elapsed, params))

    def _clip_time(self, clip: Dict[str, Any], elapsed: float, params: ParamState) -> float:
        if clip.get("driver"):
            return cl.driven_time(clip, params.normalized(clip["driver"]))
        return cl.local_time(clip, elapsed)

    def _blend1d(self, state: Dict[str, Any], elapsed: float, params: ParamState) -> Pose:
        spec = state.get("blend") or {}
        points = sorted(
            (p for p in spec.get("points", []) if self.clips.get(p.get("clip"))), key=lambda p: float(p.get("at", 0))
        )
        if not points:
            return {}
        value = params.number(spec.get("param"))
        if value <= float(points[0]["at"]) or len(points) == 1:
            pair: Tuple[Dict[str, Any], Dict[str, Any], float] = (points[0], points[0], 0.0)
        elif value >= float(points[-1]["at"]):
            pair = (points[-1], points[-1], 0.0)
        else:
            left, right = next((a, b) for a, b in zip(points, points[1:]) if float(a["at"]) <= value <= float(b["at"]))
            span = float(right["at"]) - float(left["at"])
            pair = (left, right, 0.0 if span <= 0 else (value - float(left["at"])) / span)
        poses = []
        for point in pair[:2]:
            clip = self.clips[point["clip"]]
            poses.append(cl.sample(clip, self._clip_time(clip, elapsed, params)))
        return cl.blend(poses[0], poses[1], pair[2])

    def _exit_ready(self, transition: Dict[str, Any]) -> bool:
        exit_spec = transition.get("exit") or {}
        mode = exit_spec.get("mode", "any")
        playing = self.current
        if mode == "any" or playing is None:
            return True
        clip = self.clips.get(playing.state.get("clip"))
        if mode == "time":
            return playing.elapsed >= float(exit_spec.get("time", 0) or 0)
        if clip is None:
            return True
        if mode == "end":
            if clip.get("loop") == "once":
                return cl.finished(clip, playing.elapsed)
            return cl.cycles(clip, playing.elapsed) > cl.cycles(clip, playing.previous)
        if mode == "marker":
            name = exit_spec.get("marker")
            return any(m.get("name") == name for m in cl.markers_crossed(clip, playing.previous, playing.elapsed))
        return True

    def _conditions_met(self, transition: Dict[str, Any], params: ParamState) -> bool:
        trigger = transition.get("trigger")
        if trigger and not params.is_set(trigger):
            return False
        for condition in transition.get("conditions", []):
            pid = condition.get("param")
            if pid not in params.defs:
                return False
            try:
                target = float(condition.get("value", 0))
            except (TypeError, ValueError):
                target = 1.0 if condition.get("value") else 0.0
            if not _compare(params.number(pid), condition.get("op", "=="), target):
                return False
        return True

    def _candidates(self) -> List[Dict[str, Any]]:
        current = self.current.state["id"] if self.current else None
        ordered = sorted(
            enumerate(self.machine["transitions"]), key=lambda item: (-int(item[1].get("priority", 0) or 0), item[0])
        )
        result = []
        for _, transition in ordered:
            if transition["from"] == current:
                result.append(transition)
            elif transition["from"] == "*" and transition["to"] != current:
                result.append(transition)
        return result

    def step(self, dt: float, params: ParamState, rest: Pose) -> Pose:
        self.events = []
        if self.current is not None:
            self.current.advance(dt)
            clip = self.clips.get(self.current.state.get("clip"))
            if clip is not None and not clip.get("driver"):
                self.events.extend(cl.markers_crossed(clip, self.current.previous, self.current.elapsed))
        if self.source is not None:
            self.source.advance(dt)
        if self.transition is not None:
            self.transition_elapsed += dt
            if self.transition_elapsed >= float(self.transition.get("duration", 0) or 0):
                self.transition = None
                self.source = None

        can_switch = self.transition is None or bool(self.transition.get("interruptible", True))
        if can_switch:
            for transition in self._candidates():
                if self._conditions_met(transition, params) and self._exit_ready(transition):
                    self._start(transition, params)
                    break

        pose = self._state_pose(self.current, params)
        if self.transition is not None and self.source is not None:
            duration = float(self.transition.get("duration", 0) or 0)
            progress = 1.0 if duration <= 0 else self.transition_elapsed / duration
            weight = easing.ease(self.transition.get("curve", "linear"), progress)
            pose = cl.blend(self._state_pose(self.source, params), pose, weight, rest)
        return pose

    def _start(self, transition: Dict[str, Any], params: ParamState) -> None:
        target = find(self.machine["states"], transition["to"])
        if target is None:
            return
        params.consume(transition.get("trigger"))
        duration = float(transition.get("duration", 0) or 0)
        self.source = self.current if duration > 0 else None
        self.current = _Playing(target, float(transition.get("offset", 0) or 0))
        self.transition = transition if duration > 0 else None
        self.transition_elapsed = 0.0

    # --- debug info for the Studio -------------------------------------------
    def info(self) -> Dict[str, Any]:
        state = self.current.state if self.current else None
        progress = 0.0
        if self.current is not None and state is not None:
            clip = self.clips.get(state.get("clip"))
            if clip is not None:
                progress = cl.local_time(clip, self.current.elapsed) / float(clip["duration"])
        transition = None
        if self.transition is not None:
            duration = float(self.transition.get("duration", 0) or 1)
            transition = {"id": self.transition["id"], "progress": min(self.transition_elapsed / duration, 1.0)}
        return {"state": state["id"] if state else None, "progress": round(progress, 4), "transition": transition}

    def jump(self, state_id: str) -> None:
        state = find(self.machine["states"], state_id)
        if state is not None:
            self.current = _Playing(state)
            self.source = None
            self.transition = None
