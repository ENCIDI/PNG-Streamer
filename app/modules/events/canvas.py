"""The event canvas: one board for the whole app (data/events.json) and the engine
that runs it.

When an event arrives, every enabled trigger node that matches it starts a run:
the run follows exec wires from node to node; data inputs are computed when a node
needs them. Groups on the board can be switched off as a whole. A run stops after
MAX_STEPS steps; waits are timers, at most MAX_WAITS at a time."""
import collections
import copy
import json
import random
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from app import paths
from app.modules import logging_manager as logm
from app.modules.fileio import write_json_atomic
from app.modules.numbers import clamp, finite
from app.modules.events import nodes, nodes_flow
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.events.event import brief, make_event

_LOGGER = logm.get_logger(__name__)

FORMAT = 1
MAX_STEPS = 1000
MAX_WAITS = 100
MAX_DATA_DEPTH = 50
MAX_CALL_DEPTH = 8
MAX_SEEN = 300
HISTORY_KEEP = 30
HISTORY_EVERY = 60.0


def nodes_data_text(value: Any) -> str:
    text = nodes.nodes_data.as_text(value)
    return text if len(text) <= 40 else text[:39] + "…"


def _file():
    return paths.DATA_DIR / "events.json"


def _variables_file():
    return paths.DATA_DIR / "events_variables.json"


def _history_dir():
    return paths.DATA_DIR / "events_history"


def empty() -> Dict[str, Any]:
    return {"format": FORMAT, "view": {"x": 0, "y": 0, "zoom": 1.0}, "nodes": [], "links": [], "groups": [],
            "notes": []}


def normalize(doc: Any) -> Dict[str, Any]:
    """Unknown node types (a removed plugin) are kept, so nothing on the board is lost."""
    result = empty()
    if not isinstance(doc, dict):
        return result
    view = doc.get("view") if isinstance(doc.get("view"), dict) else {}
    result["view"] = {"x": finite(view.get("x"), 0.0), "y": finite(view.get("y"), 0.0),
                      "zoom": clamp(view.get("zoom") or 1, 0.1, 4.0, 1.0)}
    seen: Set[str] = set()
    renamed: Dict[str, Dict[str, Dict[str, str]]] = {}
    for raw in doc.get("nodes") or []:
        node = _normalize_node(raw, seen, renamed)
        if node is not None:
            result["nodes"].append(node)
    for raw in doc.get("links") or []:
        link = _normalize_link(raw, seen, renamed)
        if link is not None:
            result["links"].append(link)
    for key, build in (("groups", _normalize_group), ("notes", _normalize_note)):
        for raw in doc.get(key) or []:
            item = build(raw)
            if item is not None:
                result[key].append(item)
    return result


def _normalize_node(raw: Any, seen: Set[str], renamed: Dict[str, Dict[str, Dict[str, str]]]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("type") or raw["id"] in seen:
        return None
    seen.add(raw["id"])
    raw, renames = nodes.upgrade(raw)
    if renames:
        renamed[raw["id"]] = renames
    kind = nodes.TYPES.get(raw["type"])
    props = dict(kind.defaults()) if kind else {}
    if isinstance(raw.get("props"), dict):
        props.update(raw["props"])
    return {"id": str(raw["id"]), "type": str(raw["type"]), "x": finite(raw.get("x"), 0.0),
            "y": finite(raw.get("y"), 0.0), "props": props, "disabled": bool(raw.get("disabled", False))}


def _normalize_link(raw: Any, seen: Set[str], renamed: Dict[str, Dict[str, Dict[str, str]]]) -> Optional[Dict[str, Any]]:
    try:
        (a, a_port), (b, b_port) = raw["from"], raw["to"]
    except (KeyError, TypeError, ValueError):
        return None
    a_port = renamed.get(a, {}).get("out", {}).get(a_port, a_port)
    b_port = renamed.get(b, {}).get("in", {}).get(b_port, b_port)
    if a in seen and b in seen:
        return {"from": [str(a), str(a_port)], "to": [str(b), str(b_port)]}
    return None


def _normalize_rect(raw: Dict[str, Any]) -> Dict[str, Any]:
    rect = raw.get("rect") if isinstance(raw.get("rect"), list) and len(raw["rect"]) == 4 else [0, 0, 300, 200]
    return {"id": str(raw["id"]), "rect": [finite(v, 0.0) for v in rect]}


def _normalize_group(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    item = _normalize_rect(raw)
    item.update(title=str(raw.get("title") or ""), color=str(raw.get("color") or "#5AC8FA"),
                enabled=bool(raw.get("enabled", True)),
                fill=clamp(raw.get("fill"), 0, 60, 8, integer=True), border=clamp(raw.get("border"), 0, 6, 1, integer=True),
                radius=clamp(raw.get("radius"), 0, 40, 12, integer=True))
    return item


def _normalize_note(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or not raw.get("id"):
        return None
    item = _normalize_rect(raw)
    item["text"] = str(raw.get("text") or "")
    return item


def load() -> Dict[str, Any]:
    try:
        return normalize(json.loads(_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return empty()


def save(doc: Dict[str, Any]) -> None:
    write_json_atomic(_file(), doc, indent=1)
    _snapshot(doc)
    engine.reload(doc)


_last_snapshot: Dict[str, float] = {}


def _snapshot(doc: Dict[str, Any]) -> None:
    now = time.time()
    folder = _history_dir()
    if now - _last_snapshot.get(str(folder), 0.0) < HISTORY_EVERY:
        return
    _last_snapshot[str(folder)] = now
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(doc, ensure_ascii=False),
                                                                        encoding="utf-8")
        for old in sorted(folder.glob("*.json"))[:-HISTORY_KEEP]:
            old.unlink()
    except OSError:
        _LOGGER.exception("Event canvas history failed")


def group_of(doc: Dict[str, Any], node: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The innermost (smallest) group whose frame holds the node's position."""
    holding = [g for g in doc["groups"]
               if g["rect"][0] <= node["x"] <= g["rect"][0] + g["rect"][2]
               and g["rect"][1] <= node["y"] <= g["rect"][1] + g["rect"][3]]
    return min(holding, key=lambda g: g["rect"][2] * g["rect"][3]) if holding else None


def active(doc: Dict[str, Any], node: Dict[str, Any]) -> bool:
    if node.get("disabled"):
        return False
    holding = [g for g in doc["groups"]
               if g["rect"][0] <= node["x"] <= g["rect"][0] + g["rect"][2]
               and g["rect"][1] <= node["y"] <= g["rect"][1] + g["rect"][3]]
    return all(g["enabled"] for g in holding)


def _reaches(doc: Dict[str, Any], start: str, goal: str) -> bool:
    """Whether data wires lead from one node to another (exec wires may loop, data wires may not)."""
    follows: Dict[str, List[str]] = collections.defaultdict(list)
    by_id = {n["id"]: n for n in doc["nodes"]}
    for link in doc["links"]:
        source = by_id.get(link["from"][0])
        kind = nodes.TYPES.get(source["type"]) if source else None
        if kind is not None and kind.port_type("out", link["from"][1]) not in (None, "exec"):
            follows[link["from"][0]].append(link["to"][0])
    seen, stack = set(), [start]
    while stack:
        current = stack.pop()
        if current == goal:
            return True
        if current not in seen:
            seen.add(current)
            stack.extend(follows[current])
    return False


def connect_error(doc: Dict[str, Any], out_node: str, out_port: str, in_node: str, in_port: str) -> Optional[str]:
    """Why a wire may not be drawn (None when it may): the one rule book for the editor, paste and the checks."""
    by_id = {n["id"]: n for n in doc["nodes"]}
    a, b = by_id.get(out_node), by_id.get(in_node)
    if a is None or b is None:
        return "missing"
    if a["id"] == b["id"]:
        return "self"
    if nodes.TYPES.get(a["type"]) is None or nodes.TYPES.get(b["type"]) is None:
        return "unknown"
    out_type = next((t for n, t in nodes.ports_for(a)[1] if n == out_port), None)
    in_type = next((t for n, t in nodes.ports_for(b)[0] if n == in_port), None)
    if out_type is None or in_type is None:
        return "port"
    if (out_type == "exec") != (in_type == "exec"):
        return "exec"
    if not nodes.compatible(out_type, in_type):
        return "type"
    if out_type != "exec" and _reaches(doc, in_node, out_node):
        return "cycle"
    return None


def problems(doc: Dict[str, Any]) -> Dict[str, List[str]]:
    """node id -> what is wrong with it (shown on the board)."""
    found: Dict[str, List[str]] = collections.defaultdict(list)
    by_id = {n["id"]: n for n in doc["nodes"]}
    defined = collections.Counter(nodes_flow.function_names(doc))
    for node in doc["nodes"]:
        if node["type"] not in nodes.TYPES:
            found[node["id"]].append("unknown")
        elif node["type"] == "function.call" and not defined[str(node["props"].get("name") or "")]:
            found[node["id"]].append("function")
        elif node["type"] == "function.define" and defined[str(node["props"].get("name") or "")] > 1:
            found[node["id"]].append("duplicate")
    for link in doc["links"]:
        a, b = by_id.get(link["from"][0]), by_id.get(link["to"][0])
        ta, tb = nodes.TYPES.get(a["type"]) if a else None, nodes.TYPES.get(b["type"]) if b else None
        if ta and tb:
            out_type, in_type = ta.port_type("out", link["from"][1]), tb.port_type("in", link["to"][1])
            if out_type is None or in_type is None or not nodes.compatible(out_type, in_type):
                found[b["id"]].append("wire")
            elif out_type != "exec" and a["id"] != b["id"] and _reaches(doc, b["id"], a["id"]):
                found[b["id"]].append("cycle")
    return dict(found)


class Run:
    """One run of the board, started by one event at one trigger node."""

    def __init__(self, engine: "Engine", doc: Dict[str, Any], event: Dict[str, Any], trigger: Dict[str, Any]) -> None:
        self.engine = engine
        self.doc = doc
        self.event = event
        self.trigger = trigger
        self.state = engine.state
        self.values = nodes._event_values(event)
        self.outs: Dict[Tuple[str, str], Any] = {}
        self.locals: Dict[str, Any] = {}
        self.seen: Dict[str, str] = {}
        self.finished = False
        self.returned: Any = None
        self.depth = 0
        self.steps = 0
        self.path: List[str] = []
        self.error = ""
        self.broken = False
        self._by_id = engine.by_id
        self._links_in = engine.links_in
        self._links_out = engine.links_out

    @property
    def halted(self) -> bool:
        return self.steps > MAX_STEPS

    def set_out(self, node: Dict[str, Any], port: str, value: Any) -> None:
        self.outs[(node["id"], port)] = value
        self._note(node["id"], port, value)

    def _note(self, node_id: str, port: str, value: Any) -> None:
        """What travelled out of a port, kept short for the board to show on the wire after the run."""
        if len(self.seen) < MAX_SEEN:
            self.seen[f"{node_id}|{port}"] = nodes_data_text(value)

    def value(self, node: Dict[str, Any], port: str, depth: int = 0) -> Any:
        link = self._links_in.get((node["id"], port))
        if link is None or depth > MAX_DATA_DEPTH:
            return None
        source = self._by_id.get(link[0])
        if source is None:
            return None
        key = (source["id"], link[1])
        if key in self.outs:
            return self.outs[key]
        kind = nodes.TYPES.get(source["type"])
        if kind is None:
            return None
        if source["id"] == self.trigger["id"] or kind.category == "trigger":
            result = self.values.get(link[1], self.values.get("data", {}).get(link[1]))
            self._note(source["id"], link[1], result)
            return result
        if kind.compute is not None:
            try:
                if kind.ported:
                    result = kind.compute(_Scoped(self, depth + 1), source, link[1])
                else:
                    result = kind.compute(_Scoped(self, depth + 1), source)
            except Exception:
                _LOGGER.exception("Event node %s failed", source["type"])
                return None
            self._note(source["id"], link[1], result)
            return result
        return None

    def act(self, node: Dict[str, Any], name: str, props: Dict[str, Any]) -> None:
        if name == "event.log":
            self.engine.note(str(props.get("text", "")))
            return
        if not actions.run(name, props, self.event):
            self.error = self.error or f"{node['type']}"

    def variable(self, name: str, scope: str, default: Any = 0) -> Any:
        if scope == "run":
            return self.locals.get(name, default)
        return self.engine.variable(self._var_key(name, scope), default)

    def set_variable(self, name: str, scope: str, value: Any, add: bool = False) -> None:
        if scope == "run":
            self.locals[name] = value
            return
        self.engine.set_variable(self._var_key(name, scope), value, add)

    def _var_key(self, name: str, scope: str) -> str:
        if scope == "user":
            return f"{name}@{(self.event.get('user') or {}).get('login', '')}"
        return name

    def wait(self, node: Dict[str, Any], port: str, seconds: float) -> None:
        self.engine.schedule(self, node, port, seconds)

    def find_function(self, name: str) -> Optional[Dict[str, Any]]:
        return next((n for n in self.doc["nodes"] if n["type"] == "function.define"
                     and str(n["props"].get("name") or "") == name and active(self.doc, n)), None)

    def call(self, start: Dict[str, Any], args: Dict[str, Any]) -> Any:
        """Runs a function to its end (or its return) and hands back what it returned."""
        if self.depth >= MAX_CALL_DEPTH:
            self.error = self.error or "functions call each other too deep"
            return None
        child = Run(self.engine, self.doc, self.event, start)
        child.depth, child.steps = self.depth + 1, self.steps
        child.values = {**self.values, **args}
        child.path = [start["id"]]
        child.follow(start, "exec")
        self.steps = child.steps
        self.path.extend(child.path)
        self.error = self.error or child.error
        return child.returned

    def follow(self, node: Dict[str, Any], port: str) -> None:
        """Runs everything wired after this output, depth first, without recursion
        (a wiring loop must not overflow the stack before MAX_STEPS stops it)."""
        stack = list(reversed(self._links_out.get((node["id"], port), [])))
        while stack:
            node_id, in_port = stack.pop()
            ports = self._step(node_id, in_port)
            if ports is None or self.broken or self.finished:
                return
            current = self._by_id[node_id]
            targets: List[Tuple[str, str]] = []
            for out in ports:
                targets += self._links_out.get((current["id"], out), [])
            stack.extend(reversed(targets))

    def execute(self, node_id: str, port: str) -> None:
        ports = self._step(node_id, port)
        node = self._by_id.get(node_id)
        for out in ports or []:
            self.follow(node, out)

    def _step(self, node_id: str, port: str) -> Optional[List[str]]:
        """Runs one node; [] when it leads nowhere, None when the run has to stop."""
        node = self._by_id.get(node_id)
        if node is None or not active(self.doc, node) or self.finished:
            return []
        self.steps += 1
        if self.steps > MAX_STEPS:
            if not self.error:
                self.error = "too many steps"
                _LOGGER.warning("Event run stopped after %d steps", MAX_STEPS)
            return None
        kind = nodes.TYPES.get(node["type"])
        if kind is None or kind.run is None:
            return []
        self.path.append(node_id)
        try:
            return list(kind.run(self, node, port) or [])
        except Exception:
            _LOGGER.exception("Event node %s failed", node["type"])
            self.error = self.error or node["type"]
            return []


class _Scoped:
    """What a data node sees: the run, one level deeper (stops wiring loops)."""

    def __init__(self, run: Run, depth: int) -> None:
        self._run = run
        self._depth = depth
        self.values = run.values
        self.event = run.event

    def value(self, node: Dict[str, Any], port: str) -> Any:
        return self._run.value(node, port, self._depth)

    def variable(self, name: str, scope: str, default: Any = 0) -> Any:
        return self._run.variable(name, scope, default)


class Engine:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.doc = empty()
        self.by_id: Dict[str, Dict[str, Any]] = {}
        self.links_in: Dict[Tuple[str, str], Tuple[str, str]] = {}
        self.links_out: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
        self.state: Dict[str, Any] = {}
        self.log: Deque[Dict[str, Any]] = collections.deque(maxlen=200)
        self._variables: Optional[Dict[str, Any]] = None
        self._waits = 0
        self._pending: List[Dict[str, Any]] = []
        self._listeners: List[Callable[[], None]] = []
        self._unsubscribe: Optional[Callable[[], None]] = None
        self._ticker: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._timers: Dict[str, float] = {}
        self._mic: Dict[str, Dict[str, Any]] = {}
        self.revision = 0

    def on_change(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _changed(self) -> None:
        self.revision += 1
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                _LOGGER.exception("Event canvas listener failed")

    def start(self) -> None:
        self.reload(load())
        if self._unsubscribe is None:
            self._unsubscribe = bus.subscribe(self.handle)
        self._stop.clear()
        if self._ticker is None or not self._ticker.is_alive():
            self._ticker = threading.Thread(target=self._tick_loop, name="event-canvas", daemon=True)
            self._ticker.start()

    def stop(self) -> None:
        self._stop.set()
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._ticker is not None:
            self._ticker.join(2.0)
            self._ticker = None
        from app.modules.events import keys

        keys.stop()
        self._save_variables()

    def reload(self, doc: Dict[str, Any]) -> None:
        with self._lock:
            self.doc = copy.deepcopy(doc)
            self.by_id = {n["id"]: n for n in self.doc["nodes"]}
            self.links_in = {(l["to"][0], l["to"][1]): (l["from"][0], l["from"][1]) for l in self.doc["links"]}
            self.links_out = collections.defaultdict(list)
            for link in self.doc["links"]:
                self.links_out[(link["from"][0], link["from"][1])].append((link["to"][0], link["to"][1]))
            known = set(self.by_id)
            self._timers = {k: v for k, v in self._timers.items() if k in known}
            self._mic = {k: v for k, v in self._mic.items() if k in known}
        from app.modules.events import keys

        keys.configure([n for n in self.doc["nodes"] if n["type"] == "trigger.key" and active(self.doc, n)])

    def await_event(self, run: Run, node: Dict[str, Any], kind: str, name: str, same_viewer: bool,
                    seconds: float) -> None:
        with self._lock:
            if self._waits >= MAX_WAITS:
                run.error = run.error or "too many waits"
                return
            self._waits += 1
            entry = {"run": run, "node": node, "kind": kind, "name": name, "trigger": run.trigger["id"],
                     "viewer": (run.event.get("user") or {}).get("login", "") if same_viewer else None}

            def timed_out() -> None:
                with self._lock:
                    if entry in self._pending:
                        self._pending.remove(entry)
                        self._resume(entry, "timeout", None)

            entry["timer"] = threading.Timer(max(0.0, min(seconds, 24 * 3600)), timed_out)
            entry["timer"].daemon = True
            self._pending.append(entry)
            entry["timer"].start()

    def cancel_waiting(self, trigger_id: Optional[str]) -> None:
        with self._lock:
            for entry in [e for e in self._pending if trigger_id is None or e["trigger"] == trigger_id]:
                entry["timer"].cancel()
                self._pending.remove(entry)
                self._waits -= 1

    def _resume(self, entry: Dict[str, Any], port: str, event: Optional[Dict[str, Any]]) -> None:
        self._waits -= 1
        run, node = entry["run"], entry["node"]
        if self.by_id.get(node["id"]) is None:
            return
        run.doc, run.steps, run.broken, run.finished = self.doc, 0, False, False
        run.path = [node["id"]]
        run.set_out(node, "text", (event or {}).get("text") or "")
        run.follow(node, port)
        self._record(run)

    def _wake(self, event: Dict[str, Any]) -> None:
        for entry in [e for e in self._pending if "kind" in e]:
            if entry["kind"] == "custom":
                hit = event.get("type") == "custom." + entry["name"]
            else:
                hit = event.get("type") in ("chat.message", "chat.command") and (
                    entry["viewer"] is None or (event.get("user") or {}).get("login") == entry["viewer"])
            if hit:
                entry["timer"].cancel()
                self._pending.remove(entry)
                self._resume(entry, "received", event)

    def handle(self, event: Dict[str, Any]) -> None:
        with self._lock:
            self._wake(event)
            doc = self.doc
            for node in doc["nodes"]:
                kind = nodes.TYPES.get(node["type"])
                if kind is None or kind.category != "trigger" or not active(doc, node):
                    continue
                if kind.event is not None and event.get("type") not in kind.event:
                    continue
                if kind.event is None and not str(event.get("type", "")).startswith("custom."):
                    continue
                if node["type"] in ("trigger.timer", "trigger.mic"):
                    continue
                state = self.state.setdefault("keys", {}).get(node["id"], {})
                try:
                    if not kind.match(node["props"], event, state):
                        continue
                except Exception:
                    _LOGGER.exception("Event trigger %s failed", node["type"])
                    continue
                self.start_run(node, event)

    def start_run(self, node: Dict[str, Any], event: Dict[str, Any]) -> Run:
        with self._lock:
            run = Run(self, self.doc, event, node)
            run.path.append(node["id"])
            if node["type"] == "trigger.key":
                from app.modules.events import keys

                keys.pressed(node, self.state)
            run.follow(node, "exec")
            self._record(run)
            return run

    def _record(self, run: Run) -> None:
        self.log.appendleft({"time": time.time(), "trigger": run.trigger["id"], "type": run.trigger["type"],
                             "event": brief(run.event), "path": list(run.path), "error": run.error,
                             "test": bool(run.event.get("test")), "values": dict(run.seen)})
        self._changed()

    def note(self, text: str) -> None:
        self.log.appendleft({"time": time.time(), "trigger": "", "type": "log", "event": text[:200], "path": [],
                             "error": "", "test": False})
        self._changed()

    def schedule(self, run: Run, node: Dict[str, Any], port: str, seconds: float) -> None:
        with self._lock:
            if self._waits >= MAX_WAITS:
                run.error = run.error or "too many waits"
                return
            self._waits += 1

        entry: Dict[str, Any] = {"trigger": run.trigger["id"]}

        def later() -> None:
            with self._lock:
                if entry not in self._pending:
                    return
                self._pending.remove(entry)
                self._waits -= 1
                if self.by_id.get(node["id"]) is None:
                    return
                run.doc, run.steps, run.broken, run.finished = self.doc, 0, False, False
                run.path = [node["id"]]
                run.follow(node, port)
                self._record(run)

        timer = threading.Timer(max(0.0, min(seconds, 24 * 3600)), later)
        timer.daemon = True
        entry["timer"] = timer
        with self._lock:
            self._pending.append(entry)
        timer.start()

    def test(self, node_id: str) -> Optional[Run]:
        """Fire one trigger with a made-up event (actions that touch Twitch stay quiet)."""
        node = self.by_id.get(node_id)
        kind = nodes.TYPES.get(node["type"]) if node else None
        if kind is None or kind.category != "trigger":
            return None
        props = node["props"]
        event_type = (kind.event or ("custom.test",))[0]
        if node["type"] == "trigger.custom":
            event_type = "custom." + str(props.get("name") or "")
        data = {"command": str(props.get("command") or "!test").split()[0] if props.get("command") else "",
                "argument": "test", "name": props.get("name", ""), "reward": props.get("reward", ""),
                "key": self.state.get("keys", {}).get(node_id, {}).get("current") or props.get("key", "")}
        from app.modules.events.event import make_user

        event = make_event("test", event_type, make_user("0", "tester", "Tester", roles=("subs", "vip", "mods")),
                           "test message", amount=max(1.0, float(props.get("minimum") or 0) or 100), data=data,
                           test=True)
        return self.start_run(node, event)

    def variable(self, key: str, default: Any = 0) -> Any:
        with self._lock:
            return self._load_variables().get(key, default)

    def set_variable(self, key: str, value: Any, add: bool = False) -> None:
        with self._lock:
            values = self._load_variables()
            if add:
                try:
                    value = float(values.get(key, 0) or 0) + float(value or 0)
                    value = int(value) if value.is_integer() else value
                except (TypeError, ValueError):
                    pass
            values[key] = value
            self._dirty_variables = True

    def _load_variables(self) -> Dict[str, Any]:
        if self._variables is None:
            try:
                data = json.loads(_variables_file().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            self._variables = data if isinstance(data, dict) else {}
        return self._variables

    def _save_variables(self) -> None:
        with self._lock:
            if not getattr(self, "_dirty_variables", False) or self._variables is None:
                return
            self._dirty_variables = False
            data = dict(self._variables)
        try:
            path = _variables_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            _LOGGER.exception("Saving event variables failed")

    def _tick_loop(self) -> None:
        last_save = time.monotonic()
        while not self._stop.wait(1 / 30):
            try:
                self.tick(time.monotonic())
            except Exception:
                _LOGGER.exception("Event canvas tick failed")
            if time.monotonic() - last_save > 5:
                last_save = time.monotonic()
                self._save_variables()

    def tick(self, now: float) -> None:
        """Timers, the random key that changes over time, and microphone triggers."""
        with self._lock:
            doc = self.doc
            for node in doc["nodes"]:
                if not active(doc, node):
                    continue
                if node["type"] == "trigger.timer":
                    self._tick_timer(node, now)
                elif node["type"] == "trigger.mic":
                    self._tick_mic(node, now)
                elif node["type"] == "trigger.key":
                    from app.modules.events import keys

                    keys.tick(node, self.state, now)

    def _tick_timer(self, node: Dict[str, Any], now: float) -> None:
        props = node["props"]
        period = max(1.0, float(props.get("seconds") or 60))
        jitter = max(0.0, float(props.get("jitter") or 0))
        due = self._timers.get(node["id"])
        if due is None:
            self._timers[node["id"]] = now + period + random.uniform(-jitter, jitter)
            return
        if now >= due:
            self._timers[node["id"]] = now + period + random.uniform(-jitter, jitter)
            self.start_run(node, make_event("timer", "timer", data={"node": node["id"]}))

    def _tick_mic(self, node: Dict[str, Any], now: float) -> None:
        from app.modules import slots

        props = node["props"]
        try:
            level = slots.volume(int(props.get("slot") or 1))
        except Exception:
            return
        threshold = float(props.get("level") or 25)
        state = self._mic.setdefault(node["id"], {"speaking": False, "since": now, "loud": False, "quiet_since": now,
                                                  "fired_silence": False})
        when = props.get("when") or "start"
        speaking = level >= threshold
        fire = False
        if speaking:
            state["quiet_since"] = now
            state["fired_silence"] = False
        if when in ("start", "end"):
            if speaking and not state["speaking"]:
                state["speaking"] = True
                fire = when == "start"
            elif not speaking and state["speaking"] and now - state["quiet_since"] > 0.4:
                state["speaking"] = False
                fire = when == "end"
        elif when == "loud":
            fire = speaking and not state["loud"]
            state["loud"] = speaking
        elif when == "silence":
            if not speaking and not state["fired_silence"] and now - state["quiet_since"] >= float(props.get("seconds") or 10):
                state["fired_silence"] = True
                fire = True
        if fire:
            self.start_run(node, make_event("mic", "mic", amount=round(level, 1), data={"slot": props.get("slot")}))


engine = Engine()
