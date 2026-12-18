"""The node types of the event canvas.

A node type has a category, input and output ports and properties. Ports are
"exec" (the order things happen in) or data ("any", "text", "number", "bool",
"user"). Triggers start a run when a matching event arrives; flow nodes choose
where it goes on; data nodes compute values on demand; action nodes do things
through the action registry. Plugins can add their own types with register()."""
import math
import random
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.modules.events import keys as keys_module
from app.modules.events import nodes_data, nodes_flow

CATEGORIES = ("trigger", "flow", "data", "action")

Port = Tuple[str, str]


class NodeType:
    def __init__(self, kind: str, category: str, inputs: List[Port] = (), outputs: List[Port] = (),
                 props: List[Dict[str, Any]] = (), event: Optional[Tuple[str, ...]] = None,
                 match: Optional[Callable] = None, run: Optional[Callable] = None, compute: Optional[Callable] = None,
                 title: str = "", plugin: str = "", ported: bool = False) -> None:
        self.kind = kind
        self.category = category
        self.inputs = list(inputs)
        self.outputs = list(outputs)
        self.props = list(props)
        self.event = event
        self.match = match
        self.run = run
        self.compute = compute
        self.title = title
        self.plugin = plugin
        self.ported = ported

    def defaults(self) -> Dict[str, Any]:
        return {p["id"]: p.get("default") for p in self.props}

    def port_type(self, side: str, name: str) -> Optional[str]:
        ports = self.inputs if side == "in" else self.outputs
        return next((t for n, t in ports if n == name), None)


TYPES: Dict[str, NodeType] = {}


def register(node: NodeType) -> None:
    TYPES[node.kind] = node


def unregister_plugin(plugin: str) -> None:
    for kind in [k for k, t in TYPES.items() if t.plugin == plugin]:
        TYPES.pop(kind)


MAX_OUTS = 8


def _cases(props: Dict[str, Any]) -> List[str]:
    return [line.strip() for line in str(props.get("cases") or "").splitlines() if line.strip()][:MAX_OUTS]


def ports_for(node: Dict[str, Any]) -> Tuple[List[Port], List[Port]]:
    """The ports a node shows: the numbered outputs follow the node's own setting."""
    kind = TYPES.get(node["type"])
    if kind is None:
        return [], []
    outputs = list(kind.outputs)
    props = node.get("props") or {}
    count = None
    if node["type"] == "flow.switch":
        count = len(_cases(props))
    elif any(p["id"] == "outputs" for p in kind.props):
        count = max(2, min(MAX_OUTS, int(props.get("outputs") or 2)))
    if count is not None:
        outputs = [p for p in outputs if not (p[0].startswith("out") and p[0][3:].isdigit() and int(p[0][3:]) > count)]
    inputs = list(kind.inputs)
    if node["type"] == "action.avatar" and props.get("mode") != "set":
        inputs = [p for p in inputs if p[0] != "value"]
    hidden = nodes_data.hidden_inputs(node["type"], props)
    if hidden:
        inputs = [p for p in inputs if p[0] not in hidden]
    return inputs, outputs


def port_label(node: Dict[str, Any], name: str) -> Optional[str]:
    if node["type"] == "flow.switch" and name.startswith("out") and name[3:].isdigit():
        cases = _cases(node.get("props") or {})
        index = int(name[3:]) - 1
        return cases[index] if index < len(cases) else None
    return None


def compatible(out_type: str, in_type: str) -> bool:
    if out_type == "exec" or in_type == "exec":
        return out_type == in_type
    if "list" in (out_type, in_type) and "any" not in (out_type, in_type):
        return out_type == in_type or in_type == "text"
    return "any" in (out_type, in_type) or out_type == in_type or in_type == "text" or (
        out_type == "bool" and in_type == "number")


def _prop(id_: str, type_: str, default: Any = None, **extra: Any) -> Dict[str, Any]:
    return {"id": id_, "type": type_, "default": default, **extra}


ROLES = ("all", "subs", "vip", "mods")
USER_OUT: List[Port] = [("exec", "exec"), ("user", "user"), ("name", "text")]


def _who(props: Dict[str, Any], event: Dict[str, Any]) -> bool:
    role = props.get("who") or "all"
    return role == "all" or role in ((event.get("user") or {}).get("roles") or ())


def _at_least(props: Dict[str, Any], event: Dict[str, Any], key: str = "minimum") -> bool:
    try:
        return float(event.get("amount") or 0) >= float(props.get(key) or 0)
    except (TypeError, ValueError):
        return False


def _command_match(props, event, state) -> bool:
    data = event.get("data") or {}
    if data.get("bits"):
        return False
    wanted = [w.strip().lower().lstrip("!") for w in str(props.get("command") or "").replace(",", " ").split()]
    return data.get("command", "").lstrip("!") in wanted and _who(props, event)


def _message_match(props, event, state) -> bool:
    text = (event.get("text") or "").casefold()
    needle = str(props.get("contains") or "").casefold().strip()
    if needle and needle not in text:
        return False
    if props.get("first_only") and not (event.get("data") or {}).get("first"):
        return False
    return _who(props, event)


def _reward_match(props, event, state) -> bool:
    wanted = str(props.get("reward") or "").strip().casefold()
    title = str((event.get("data") or {}).get("reward") or "").casefold()
    return (not wanted or wanted == title) and _who(props, event)


def _name_match(props, event, state) -> bool:
    return str((event.get("data") or {}).get("name") or "").casefold() == str(props.get("name") or "").strip().casefold()


def _custom_match(props, event, state) -> bool:
    return event.get("type") == "custom." + str(props.get("name") or "").strip()


def _marker_match(props, event, state) -> bool:
    data = event.get("data") or {}
    wanted = str(props.get("marker") or "").strip()
    return str(data.get("widget") or "") == str(props.get("widget") or "") and (not wanted or wanted == data.get("marker"))


def _key_match(props, event, state) -> bool:
    data = event.get("data") or {}
    if event.get("source") != "keyboard":
        return False
    mode = props.get("mode") or "key"
    if mode == "any":
        return True
    wanted = state.get("current") if mode == "random" else props.get("key")
    return keys_module.same_key(wanted, data.get("key"), data.get("mods") or "")


def _amount_match(props, event, state) -> bool:
    return _at_least(props, event) and _who(props, event)


def _sub_match(props, event, state) -> bool:
    if (event.get("data") or {}).get("gifted") and not props.get("gifted"):
        return False
    return _at_least(props, event)


def _ban_match(props, event, state) -> bool:
    return (props.get("what") or "any") in ("any", event.get("type"))


def _twitch_other_match(props, event, state) -> bool:
    return event.get("type") == props.get("what")


def _profile_match(props, event, state) -> bool:
    return event.get("type") == ("app.start" if (props.get("when") or "start") == "start" else "profile.changed")


def _event_values(event: Dict[str, Any]) -> Dict[str, Any]:
    user = event.get("user") or {}
    data = event.get("data") or {}
    return {"user": user, "name": user.get("name") or user.get("login") or "", "text": event.get("text") or "",
            "amount": event.get("amount") if event.get("amount") is not None else 0,
            "currency": event.get("currency") or "", "argument": data.get("argument", ""),
            "reward": data.get("reward", ""), "key": data.get("key", ""), "data": data}


def trigger(kind: str, events: Tuple[str, ...], outputs: List[Port], props: List[Dict[str, Any]],
            match: Optional[Callable] = None) -> None:
    register(NodeType(kind, "trigger", outputs=outputs, props=props, event=events,
                      match=match or (lambda p, e, s: True)))


WHO = _prop("who", "choice", "all", choices=ROLES)
trigger("trigger.chat_message", ("chat.message",), USER_OUT + [("text", "text")],
        [_prop("contains", "text", ""), WHO, _prop("first_only", "bool", False)], _message_match)
trigger("trigger.chat_command", ("chat.command",), USER_OUT + [("argument", "text"), ("text", "text")],
        [_prop("command", "text", "!tomato"), WHO], _command_match)
trigger("trigger.follow", ("follow",), USER_OUT, [])
trigger("trigger.sub", ("sub", "resub"), USER_OUT + [("amount", "number"), ("text", "text")],
        [_prop("minimum", "number", 0), _prop("gifted", "bool", False)], _sub_match)
trigger("trigger.gift", ("gift",), USER_OUT + [("amount", "number")], [_prop("minimum", "number", 1)],
        lambda p, e, s: _at_least(p, e) and not (e.get("data") or {}).get("part_of_mass"))
trigger("trigger.cheer", ("cheer",), USER_OUT + [("amount", "number"), ("text", "text")],
        [_prop("minimum", "number", 1), WHO], _amount_match)
trigger("trigger.raid", ("raid",), USER_OUT + [("amount", "number")], [_prop("minimum", "number", 0)],
        lambda p, e, s: _at_least(p, e))
trigger("trigger.reward", ("reward",), USER_OUT + [("text", "text"), ("amount", "number")],
        [_prop("reward", "reward", "")], _reward_match)
trigger("trigger.donation", ("donation",), USER_OUT + [("amount", "number"), ("currency", "text"), ("text", "text")],
        [_prop("minimum", "number", 0)], lambda p, e, s: _at_least(p, e))
CHANNEL_EVENTS = ("stream.online", "stream.offline", "hype_train.begin", "hype_train.end", "poll.begin", "poll.end",
                  "prediction.begin", "prediction.end")
trigger("trigger.twitch_other", CHANNEL_EVENTS, [("exec", "exec"), ("text", "text"), ("amount", "number")],
        [_prop("what", "choice", "stream.online", choices=CHANNEL_EVENTS)], _twitch_other_match)
trigger("trigger.ban", ("ban", "timeout"), USER_OUT + [("amount", "number"), ("text", "text")],
        [_prop("what", "choice", "any", choices=("any", "ban", "timeout"))], _ban_match)
trigger("trigger.key", ("key.down",), [("exec", "exec"), ("key", "text")],
        [_prop("mode", "choice", "key", choices=("key", "any", "random")),
         _prop("key", "key", "F9", when={"mode": ("key",)}),
         _prop("pool", "choice", "letters", choices=("letters", "digits", "function", "custom"),
               when={"mode": ("random",)}),
         _prop("custom", "keys", "Q W E R", when={"mode": ("random",), "pool": ("custom",)}),
         _prop("combos", "bool", False, when={"mode": ("random",)}),
         _prop("change", "choice", "press", choices=("press", "time"), when={"mode": ("random",)}),
         _prop("seconds", "number", 10, when={"mode": ("random",), "change": ("time",)})],
        _key_match)
trigger("trigger.api", ("api.event",), [("exec", "exec"), ("data", "any")], [_prop("name", "text", "my-event")],
        _name_match)
trigger("trigger.custom", (), [("exec", "exec"), ("data", "any")], [_prop("name", "event_name", "my-event")],
        _custom_match)
trigger("trigger.widget_marker", ("widget.marker",), USER_OUT + [("text", "text"), ("amount", "number")],
        [_prop("widget", "widget", ""), _prop("marker", "widget_marker", "")], _marker_match)
trigger("trigger.timer", ("timer",), [("exec", "exec")],
        [_prop("seconds", "number", 60), _prop("jitter", "number", 0)])
trigger("trigger.mic", ("mic",), [("exec", "exec"), ("level", "number")],
        [_prop("slot", "slot", 1), _prop("when", "choice", "start", choices=("start", "end", "loud", "silence")),
         _prop("level", "number", 25), _prop("seconds", "number", 10)])
trigger("trigger.app", ("app.start", "profile.changed"), [("exec", "exec")],
        [_prop("when", "choice", "start", choices=("start", "profile"))], _profile_match)
TYPES["trigger.custom"].event = None


def flow(kind: str, inputs: List[Port], outputs: List[Port], props: List[Dict[str, Any]], run: Callable) -> None:
    register(NodeType(kind, "flow", inputs=inputs, outputs=outputs, props=props, run=run))


def _if(ctx, node, port):
    return ["yes" if ctx.value(node, "condition") else "no"]


def _cooldown(ctx, node, port):
    props = node["props"]
    seconds = float(props.get("seconds") or 0)
    scope = props.get("scope") or "all"
    key = node["id"] if scope == "all" else f"{node['id']}:{(ctx.event.get('user') or {}).get('login', '')}"
    last = ctx.state.setdefault("cooldowns", {}).get(key, -1e9)
    left = seconds - (time.monotonic() - last)
    if left > 0:
        ctx.set_out(node, "remaining", round(left))
        return ["blocked"]
    ctx.state["cooldowns"][key] = time.monotonic()
    ctx.set_out(node, "remaining", 0)
    return ["passed"]


def _chance(ctx, node, port):
    return ["yes" if random.uniform(0, 100) < float(node["props"].get("percent") or 0) else "no"]


def _weights(text: Any, count: int) -> List[float]:
    parts = [p for p in re.split(r"[\s,;]+", str(text or "")) if p]
    values = []
    for index in range(count):
        try:
            values.append(max(0.0, float(parts[index])))
        except (IndexError, ValueError):
            values.append(1.0)
    return values if sum(values) > 0 else [1.0] * count


def _random(ctx, node, port):
    count = int(node["props"].get("outputs") or 2)
    weights = _weights(node["props"].get("weights"), count)
    return [f"out{random.choices(range(count), weights)[0] + 1}"]


def _sequence(ctx, node, port):
    count = max(2, min(MAX_OUTS, int(node["props"].get("outputs") or 2)))
    if node["props"].get("mode") != "step":
        return [f"out{i + 1}" for i in range(count)]
    store = ctx.state.setdefault("cycles", {})
    index = store.get(node["id"], 0) % count
    store[node["id"]] = (index + 1) % count
    return [f"out{index + 1}"]


def _once(ctx, node, port):
    done = ctx.state.setdefault("once", set())
    if port == "reset":
        done.discard(node["id"])
        return []
    if node["id"] in done:
        return ["again"]
    done.add(node["id"])
    return ["first"]


def _wait(ctx, node, port):
    ctx.wait(node, "out", float(node["props"].get("seconds") or 0))
    return []


def _gate(ctx, node, port):
    gates = ctx.state.setdefault("gates", {})
    is_open = gates.get(node["id"], bool(node["props"].get("open", True)))
    if port == "open":
        gates[node["id"]] = True
        return []
    if port == "close":
        gates[node["id"]] = False
        return []
    if port == "toggle":
        gates[node["id"]] = not is_open
        return []
    return ["out"] if is_open else []


def _counter(ctx, node, port):
    props = node["props"]
    counts = ctx.state.setdefault("counters", {})
    windows = ctx.state.setdefault("windows", {})
    if port == "reset":
        counts.pop(node["id"], None)
        windows.pop(node["id"], None)
        return []
    every = max(1, int(props.get("every") or 1))
    span = float(props.get("seconds") or 0)
    if span > 0:
        times = windows.setdefault(node["id"], [])
        now = time.monotonic()
        times[:] = [t for t in times if now - t <= span] + [now]
        ctx.set_out(node, "count", len(times))
        if len(times) >= every:
            times.clear()
            return ["hit"]
        return ["miss"]
    count = counts.get(node["id"], 0) + 1
    counts[node["id"]] = count
    ctx.set_out(node, "count", count)
    return ["hit" if count % every == 0 else "miss"]


MAX_LOOP = 500


def _loop(ctx, node, port):
    props = node["props"]
    repeating = props.get("mode") == "while"
    if repeating:
        limit = MAX_LOOP
    else:
        given = ctx.value(node, "count")
        limit = max(0, min(MAX_LOOP, int(_number(props.get("count") if given is None else given))))
    for index in range(limit):
        if repeating and not _truthy(ctx.value(node, "condition")):
            break
        ctx.set_out(node, "index", index)
        ctx.follow(node, "body")
        if ctx.broken:
            ctx.broken = False
            break
        if ctx.halted or ctx.finished:
            break
    return ["done"]


def _break(ctx, node, port):
    ctx.broken = True
    return []


def _same(value: Any, case: str) -> bool:
    try:
        return float(value) == float(case)
    except (TypeError, ValueError):
        return str(value if value is not None else "").strip().casefold() == case.casefold()


def _switch(ctx, node, port):
    value = ctx.value(node, "value")
    for index, case in enumerate(_cases(node["props"])):
        if _same(value, case):
            return [f"out{index + 1}"]
    return ["default"]


EXEC_IN: List[Port] = [("exec", "exec")]
flow("flow.if", EXEC_IN + [("condition", "bool")], [("yes", "exec"), ("no", "exec")], [], _if)
flow("flow.cooldown", EXEC_IN, [("passed", "exec"), ("blocked", "exec"), ("remaining", "number")],
     [_prop("seconds", "number", 30), _prop("scope", "choice", "all", choices=("all", "user"))], _cooldown)
flow("flow.chance", EXEC_IN, [("yes", "exec"), ("no", "exec")], [_prop("percent", "number", 50)], _chance)
_OUTS = [(f"out{i}", "exec") for i in range(1, MAX_OUTS + 1)]
_COUNT = _prop("outputs", "number", 2, low=2, high=MAX_OUTS)
flow("flow.random", EXEC_IN, _OUTS, [_COUNT, _prop("weights", "text", "")], _random)
flow("flow.sequence", EXEC_IN, _OUTS, [_COUNT, _prop("mode", "choice", "all", choices=("all", "step"))], _sequence)
flow("flow.switch", EXEC_IN + [("value", "any")], _OUTS + [("default", "exec")],
     [_prop("cases", "text", "one\ntwo\nthree")], _switch)
flow("flow.loop", EXEC_IN + [("condition", "bool"), ("count", "number")],
     [("body", "exec"), ("done", "exec"), ("index", "number")],
     [_prop("mode", "choice", "count", choices=("count", "while")),
      _prop("count", "number", 3, low=0, high=MAX_LOOP, when={"mode": ("count",)})], _loop)
flow("flow.break", EXEC_IN, [], [], _break)
flow("flow.once", EXEC_IN + [("reset", "exec")], [("first", "exec"), ("again", "exec")], [], _once)
flow("flow.wait", EXEC_IN, [("out", "exec")], [_prop("seconds", "number", 1)], _wait)
flow("flow.gate", EXEC_IN + [("open", "exec"), ("close", "exec"), ("toggle", "exec")], [("out", "exec")],
     [_prop("open", "bool", True)], _gate)
flow("flow.counter", EXEC_IN + [("reset", "exec")], [("hit", "exec"), ("miss", "exec"), ("count", "number")],
     [_prop("every", "number", 10), _prop("seconds", "number", 0)], _counter)


def data_node(kind: str, inputs: List[Port], outputs: List[Port], props: List[Dict[str, Any]],
              compute: Callable, ported: bool = False) -> None:
    register(NodeType(kind, "data", inputs=inputs, outputs=outputs, props=props, compute=compute, ported=ported))


_FIELD = re.compile(r"\{([a-z_]+(?:\.[a-z_]+)?)\}")


def fill_template(template: str, values: Dict[str, Any]) -> str:
    def one(match):
        path = match.group(1).split(".")
        value: Any = values
        for part in path:
            value = value.get(part) if isinstance(value, dict) else None
        if value is None:
            return match.group(0)
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, list):
            return nodes_data.as_text(value)
        return str(value)

    return _FIELD.sub(one, str(template or ""))


def _number(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off", "нет")
    return bool(value)


def _whole(value: float) -> Any:
    return int(value) if float(value).is_integer() else value


VARIABLE_KINDS = {
    "number": (_number, ("set", "add", "subtract", "multiply"), 0),
    "text": (lambda value: "" if value is None else str(value), ("set", "append"), ""),
    "bool": (_truthy, ("set", "toggle"), False),
    "list": (nodes_data.to_list, ("set", "append", "remove", "clear"), []),
}
VARIABLE_OPS = ("set", "add", "subtract", "multiply", "append", "toggle", "remove", "clear")
LEGACY_VARIABLES = {"var.number": "number", "var.text": "text", "var.bool": "bool", "action.set_number": "number",
                    "action.set_text": "text", "action.set_bool": "bool", "action.variable": "number"}
LEGACY_SIMPLE = {
    "data.and": ("data.logic", {"op": "and"}), "data.or": ("data.logic", {"op": "or"}),
    "data.not": ("data.logic", {"op": "not"}), "data.role": ("data.viewer", {}),
    "flow.cycle": ("flow.sequence", {"mode": "step"}),
    "action.avatar_fire": ("action.avatar", {"mode": "fire"}), "action.avatar_set": ("action.avatar", {"mode": "set"}),
    "action.avatar_sequence": ("action.avatar", {"mode": "sequence"}),
    "action.image_profile": ("action.profile", {"kind": "image"}),
    "action.sound_profile": ("action.profile", {"kind": "sound"}),
    "action.tts": ("action.speech", {"do": "say"}),
    "action.widget_show": ("action.widget", {"do": "show"}), "action.widget_set": ("action.widget", {"do": "set"}),
}


def variable_kind(props: Dict[str, Any]) -> str:
    kind = props.get("type")
    return kind if kind in VARIABLE_KINDS else "number"


def upgrade(raw: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Dict[str, str]]]:
    """Older boards had separate nodes for what are now modes of one node; this turns them into the new ones and
    says which ports changed names, so the wires follow."""
    kind = raw.get("type")
    props = dict(raw.get("props") or {})
    renames: Dict[str, Dict[str, str]] = {}
    if kind in LEGACY_VARIABLES:
        props["type"] = LEGACY_VARIABLES[kind]
        if kind == "action.variable":
            props["op"] = props.pop("mode", "add")
        new = "data.variable"
    elif kind in LEGACY_SIMPLE:
        new, patch = LEGACY_SIMPLE[kind]
        props.update(patch)
    elif kind == "data.number":
        new, props = "data.variable", {"type": "number", "name": "", "value": props.get("value", 0)}
    elif kind == "data.random":
        new, props = "data.math", {"op": "random", "a": props.get("min", 1), "value": props.get("max", 6)}
        renames = {"out": {"value": "result"}}
    elif kind == "flow.window":
        new, props = "flow.counter", {"every": props.get("count", 10), "seconds": props.get("seconds", 60)}
        renames = {"out": {"reached": "hit", "waiting": "miss"}}
    elif kind == "action.tts_control":
        new, props = "action.speech", {"do": props.get("do", "skip")}
    elif kind == "trigger.stream":
        new, props = "trigger.twitch_other", {"what": "stream." + str(props.get("when") or "online")}
    else:
        return raw, renames
    return {**raw, "type": new, "props": props}, renames


def _stored(ctx, node) -> Any:
    props = node["props"]
    convert = VARIABLE_KINDS[variable_kind(props)][0]
    return convert(ctx.variable(props.get("name") or "", props.get("scope") or "global",
                                convert(props.get("value"))))


def _read_variable(ctx, node):
    value = _stored(ctx, node)
    return _whole(value) if variable_kind(node["props"]) == "number" else value


def _write_variable(ctx, node, port):
    props = node["props"]
    kind = variable_kind(props)
    convert, ops, initial = VARIABLE_KINDS[kind]
    incoming = ctx.value(node, "value")
    operand = convert(incoming if incoming is not None else props.get("value"))
    op = props.get("op") if props.get("op") in ops else "set"
    current = convert(ctx.variable(props.get("name") or "", props.get("scope") or "global", initial))
    if kind == "number":
        result = _whole({"add": current + operand, "subtract": current - operand,
                         "multiply": current * operand}.get(op, operand))
    elif kind == "text":
        result = current + operand if op == "append" else operand
    elif kind == "list":
        if op == "append":
            result = current + operand
        elif op == "remove":
            result = [i for i in current if not any(_same(i, nodes_data.as_text(o)) for o in operand)]
        else:
            result = [] if op == "clear" else operand
    else:
        result = (not current) if op == "toggle" else operand
    ctx.set_variable(props.get("name") or "", props.get("scope") or "global", result)
    return ["exec"]


def _compare(ctx, node):
    a, b = ctx.value(node, "a"), ctx.value(node, "b")
    if b is None:
        b = node["props"].get("value")
    op = node["props"].get("op") or "="
    if op in ("<", ">", "<=", ">="):
        x, y = _number(a), _number(b)
        return {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
    left, right = str(a if a is not None else "").casefold(), str(b if b is not None else "").casefold()
    if op == "contains":
        return right in left
    if op == "starts":
        return left.startswith(right)
    try:
        same = float(left) == float(right)
    except ValueError:
        same = left == right
    return not same if op == "!=" else same


def _math(ctx, node):
    props = node["props"]
    given = ctx.value(node, "a")
    a = _number(props.get("a") if given is None else given)
    b = ctx.value(node, "b")
    b = _number(props.get("value") if b is None else b)
    op = props.get("op") or "+"
    try:
        if op == "/":
            return a / b if b else 0.0
        if op == "mod":
            return a % b if b else 0.0
        if op == "pow":
            return a ** b
        if op == "round":
            return _whole(round(a, max(0, int(b))))
        if op == "floor":
            return math.floor(a)
        if op == "ceil":
            return math.ceil(a)
        if op == "abs":
            return abs(a)
        if op == "sqrt":
            return _whole(math.sqrt(a)) if a >= 0 else 0
        if op == "sign":
            return (a > 0) - (a < 0)
        if op == "clamp":
            third = ctx.value(node, "c")
            high = _number(props.get("high") if third is None else third)
            return _whole(min(max(a, min(b, high)), max(b, high)))
        if op == "random":
            low, high = int(min(a, b)), int(max(a, b))
            return random.randint(low, high)
        result = {"+": a + b, "-": a - b, "*": a * b, "min": min(a, b), "max": max(a, b)}.get(op, a + b)
    except (OverflowError, ValueError, ZeroDivisionError):
        return 0.0
    return _whole(result) if math.isfinite(result) else 0.0


def _logic(ctx, node):
    a, b = _truthy(ctx.value(node, "a")), _truthy(ctx.value(node, "b"))
    return {"and": a and b, "or": a or b, "xor": a != b, "not": not a}.get(node["props"].get("op") or "and", False)


def _viewer(ctx, node, port):
    user = ctx.value(node, "user") or ctx.event.get("user") or {}
    if port == "result":
        role = node["props"].get("role") or "subs"
        return role == "all" or role in (user.get("roles") or ())
    return user.get(port) or (user.get("login") if port == "name" else "")


def _field(ctx, node):
    value = ctx.value(node, "data")
    if value is None:
        value = (ctx.event.get("data") or {})
    for part in [p for p in str(node["props"].get("path") or "").split(".") if p]:
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _time(ctx, node, port):
    now = time.localtime()
    return {"hour": now.tm_hour, "minute": now.tm_min, "second": now.tm_sec, "weekday": now.tm_wday + 1,
            "day": now.tm_mday, "month": now.tm_mon, "year": now.tm_year, "timestamp": int(time.time())}.get(port, 0)


def _text(ctx, node):
    values: Dict[str, Any] = {}
    for name in ("a", "b", "c"):
        value = ctx.value(node, name)
        if value is not None:
            values[name] = value
    return fill_template(node["props"].get("template") or "", values)


data_node("data.text", [("a", "any"), ("b", "any"), ("c", "any")], [("text", "text")],
          [_prop("template", "text", "{a}: {b}")], _text)
data_node("data.compare", [("a", "any"), ("b", "any")], [("result", "bool")],
          [_prop("op", "choice", "=", choices=("=", "!=", "<", ">", "<=", ">=", "contains", "starts")),
           _prop("value", "text", "")], _compare)
data_node("data.logic", [("a", "bool"), ("b", "bool")], [("result", "bool")],
          [_prop("op", "choice", "and", choices=("and", "or", "xor", "not"))], _logic)
MATH_OPS = ("+", "-", "*", "/", "mod", "pow", "min", "max", "round", "floor", "ceil", "abs", "random", "clamp", "sqrt",
            "sign")
data_node("data.math", [("a", "number"), ("b", "number"), ("c", "number")], [("result", "number")],
          [_prop("op", "choice", "+", choices=MATH_OPS), _prop("a", "number", 0), _prop("value", "number", 1),
           _prop("high", "number", 100, when={"op": ("clamp",)})], _math)
data_node("data.viewer", [("user", "user")], [("result", "bool"), ("name", "text"), ("login", "text"), ("id", "text")],
          [_prop("role", "choice", "subs", choices=ROLES + ("broadcaster",))], _viewer, ported=True)
data_node("data.field", [("data", "any")], [("value", "any")], [_prop("path", "text", "")], _field)
data_node("data.time", [], [(name, "number") for name in ("hour", "minute", "second", "weekday", "day", "month", "year",
                                                           "timestamp")], [], _time, ported=True)
register(NodeType(
    "data.variable", "data", inputs=EXEC_IN + [("value", "any")], outputs=[("exec", "exec"), ("value", "any")],
    props=[_prop("name", "variable", "score"), _prop("type", "choice", "number", choices=tuple(VARIABLE_KINDS)),
           _prop("op", "choice", "set", choices=VARIABLE_OPS, by_type={k: v[1] for k, v in VARIABLE_KINDS.items()}),
           _prop("value", "typed", None), _prop("scope", "choice", "global", choices=("global", "user", "run"))],
    run=_write_variable, compute=_read_variable))
data_node("data.pick", [], [("text", "text")], [_prop("lines", "text", "one\ntwo\nthree")],
          lambda ctx, node: random.choice([line for line in str(node["props"].get("lines") or "").splitlines()
                                           if line.strip()] or [""]))


def _fill(ctx, node, inputs: List[Port]) -> Dict[str, Any]:
    values = dict(node["props"])
    for port_name, _ in inputs:
        value = ctx.value(node, port_name)
        if value is not None:
            values[port_name] = value
    return values


def action(kind: str, name: str, inputs: List[Port], props: List[Dict[str, Any]], plugin: str = "") -> None:
    def run(ctx, node, port, _name=name):
        ctx.act(node, _name, _fill(ctx, node, inputs))
        return ["exec"]

    register(NodeType(kind, "action", inputs=EXEC_IN + inputs, outputs=[("exec", "exec")], props=props, run=run,
                      plugin=plugin))


def action_modes(kind: str, selector: str, handlers: Dict[str, str], inputs: List[Port],
                 props: List[Dict[str, Any]]) -> None:
    """One node for a family of actions: the chosen mode says which one runs."""
    first = next(iter(handlers))

    def run(ctx, node, port):
        name = handlers.get(node["props"].get(selector) or first) or handlers[first]
        ctx.act(node, name, _fill(ctx, node, inputs))
        return ["exec"]

    register(NodeType(kind, "action", inputs=EXEC_IN + inputs, outputs=[("exec", "exec")],
                      props=[_prop(selector, "choice", first, choices=tuple(handlers))] + props, run=run))


SLOT = _prop("slot", "slot", 1)
action_modes("action.avatar", "mode", {"fire": "avatar.fire", "set": "avatar.set", "sequence": "avatar.sequence"},
             [("value", "number")],
             [SLOT, _prop("param", "param", "", when={"mode": ("fire", "set")}),
              _prop("value", "number", 1, when={"mode": ("set",)}),
              _prop("sequence", "sequence", "", when={"mode": ("sequence",)})])
action_modes("action.profile", "kind", {"image": "profile.image", "sound": "profile.sound"}, [],
             [SLOT, _prop("profile", "profile", "")])
action("action.chat", "chat.send", [("text", "text")], [_prop("text", "text", "Thanks!")])
action("action.reward", "reward.settle", [], [_prop("result", "choice", "fulfill", choices=("fulfill", "refund"))])
action("action.publish", "event.publish", [("data", "any")], [_prop("name", "event_name", "my-event")])
action("action.log", "event.log", [("text", "text")], [_prop("text", "text", "Event")])
action_modes("action.speech", "do", {"say": "tts.say", "skip": "tts.control", "clear": "tts.control",
                                     "pause": "tts.control"}, [("text", "text")],
             [_prop("text", "text", "Hello", when={"do": ("say",)}),
              _prop("voice", "voice", "", when={"do": ("say",)})])
action_modes("action.widget", "do", {"show": "widget.show", "set": "widget.set"}, [("text", "text"), ("value", "any")],
             [_prop("widget", "widget", ""), _prop("field", "widget_field", "current", when={"do": ("set",)}),
              _prop("mode", "choice", "add", choices=("set", "add"), when={"do": ("set",)}),
              _prop("value", "number", 1, when={"do": ("set",)})])


nodes_data.register_all()
nodes_flow.register_all()
