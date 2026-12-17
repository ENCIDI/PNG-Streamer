"""The node types of the event canvas.

A node type has a category, input and output ports and properties. Ports are
"exec" (the order things happen in) or data ("any", "text", "number", "bool",
"user"). Triggers start a run when a matching event arrives; flow nodes choose
where it goes on; data nodes compute values on demand; action nodes do things
through the action registry. Plugins can add their own types with register()."""
import random
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

CATEGORIES = ("trigger", "flow", "data", "action")

Port = Tuple[str, str]


class NodeType:
    def __init__(self, kind: str, category: str, inputs: List[Port] = (), outputs: List[Port] = (),
                 props: List[Dict[str, Any]] = (), event: Optional[Tuple[str, ...]] = None,
                 match: Optional[Callable] = None, run: Optional[Callable] = None, compute: Optional[Callable] = None,
                 title: str = "", plugin: str = "") -> None:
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


def compatible(out_type: str, in_type: str) -> bool:
    if out_type == "exec" or in_type == "exec":
        return out_type == in_type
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


def _key_match(props, event, state) -> bool:
    data = event.get("data") or {}
    if event.get("source") != "keyboard":
        return False
    mode = props.get("mode") or "key"
    if mode == "any":
        return True
    if mode == "random":
        return data.get("key") == state.get("current")
    return str(data.get("key", "")).casefold() == str(props.get("key") or "").strip().casefold()


def _amount_match(props, event, state) -> bool:
    return _at_least(props, event) and _who(props, event)


def _sub_match(props, event, state) -> bool:
    if (event.get("data") or {}).get("gifted") and not props.get("gifted"):
        return False
    return _at_least(props, event)


def _stream_match(props, event, state) -> bool:
    return (props.get("when") or "online") == event.get("type", "").split(".")[-1]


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
        [_prop("reward", "text", "")], _reward_match)
trigger("trigger.donation", ("donation",), USER_OUT + [("amount", "number"), ("currency", "text"), ("text", "text")],
        [_prop("minimum", "number", 0)], lambda p, e, s: _at_least(p, e))
trigger("trigger.twitch_other", ("hype_train.begin", "hype_train.end", "poll.begin", "poll.end",
                                 "prediction.begin", "prediction.end"), [("exec", "exec"), ("text", "text"),
                                                                         ("amount", "number")],
        [_prop("what", "choice", "hype_train.begin", choices=("hype_train.begin", "hype_train.end", "poll.begin",
                                                              "poll.end", "prediction.begin", "prediction.end"))],
        _twitch_other_match)
trigger("trigger.stream", ("stream.online", "stream.offline"), [("exec", "exec")],
        [_prop("when", "choice", "online", choices=("online", "offline"))], _stream_match)
trigger("trigger.key", ("key.down",), [("exec", "exec"), ("key", "text")],
        [_prop("mode", "choice", "key", choices=("key", "any", "random")), _prop("key", "text", "F9"),
         _prop("pool", "choice", "letters", choices=("letters", "digits", "function", "custom")),
         _prop("custom", "text", "Q W E R"),
         _prop("change", "choice", "press", choices=("press", "time")), _prop("seconds", "number", 10)],
        _key_match)
trigger("trigger.api", ("api.event",), [("exec", "exec"), ("data", "any")], [_prop("name", "text", "my-event")],
        _name_match)
trigger("trigger.custom", (), [("exec", "exec"), ("data", "any")], [_prop("name", "text", "my-event")],
        _custom_match)
trigger("trigger.timer", ("timer",), [("exec", "exec")],
        [_prop("seconds", "number", 60), _prop("jitter", "number", 0)])
trigger("trigger.mic", ("mic",), [("exec", "exec"), ("level", "number")],
        [_prop("slot", "number", 1), _prop("when", "choice", "start", choices=("start", "end", "loud", "silence")),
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
    return [f"out{i + 1}" for i in range(int(node["props"].get("outputs") or 2))]


def _cycle(ctx, node, port):
    count = int(node["props"].get("outputs") or 2)
    store = ctx.state.setdefault("cycles", {})
    index = store.get(node["id"], 0)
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
    counts = ctx.state.setdefault("counters", {})
    if port == "reset":
        counts[node["id"]] = 0
        return []
    count = counts.get(node["id"], 0) + 1
    counts[node["id"]] = count
    ctx.set_out(node, "count", count)
    every = max(1, int(node["props"].get("every") or 1))
    return ["hit" if count % every == 0 else "miss"]


def _window(ctx, node, port):
    times = ctx.state.setdefault("windows", {}).setdefault(node["id"], [])
    now = time.monotonic()
    span = float(node["props"].get("seconds") or 60)
    times[:] = [t for t in times if now - t <= span] + [now]
    ctx.set_out(node, "count", len(times))
    if len(times) >= int(node["props"].get("count") or 1):
        times.clear()
        return ["reached"]
    return ["waiting"]


EXEC_IN: List[Port] = [("exec", "exec")]
flow("flow.if", EXEC_IN + [("condition", "bool")], [("yes", "exec"), ("no", "exec")], [], _if)
flow("flow.cooldown", EXEC_IN, [("passed", "exec"), ("blocked", "exec"), ("remaining", "number")],
     [_prop("seconds", "number", 30), _prop("scope", "choice", "all", choices=("all", "user"))], _cooldown)
flow("flow.chance", EXEC_IN, [("yes", "exec"), ("no", "exec")], [_prop("percent", "number", 50)], _chance)
_OUTS = [(f"out{i}", "exec") for i in range(1, 7)]
flow("flow.random", EXEC_IN, _OUTS, [_prop("outputs", "number", 2, low=2, high=6), _prop("weights", "text", "")],
     _random)
flow("flow.sequence", EXEC_IN, _OUTS, [_prop("outputs", "number", 2, low=2, high=6)], _sequence)
flow("flow.cycle", EXEC_IN, _OUTS, [_prop("outputs", "number", 2, low=2, high=6)], _cycle)
flow("flow.once", EXEC_IN + [("reset", "exec")], [("first", "exec"), ("again", "exec")], [], _once)
flow("flow.wait", EXEC_IN, [("out", "exec")], [_prop("seconds", "number", 1)], _wait)
flow("flow.gate", EXEC_IN + [("open", "exec"), ("close", "exec"), ("toggle", "exec")], [("out", "exec")],
     [_prop("open", "bool", True)], _gate)
flow("flow.counter", EXEC_IN + [("reset", "exec")], [("hit", "exec"), ("miss", "exec"), ("count", "number")],
     [_prop("every", "number", 10)], _counter)
flow("flow.window", EXEC_IN, [("reached", "exec"), ("waiting", "exec"), ("count", "number")],
     [_prop("count", "number", 10), _prop("seconds", "number", 60)], _window)


def data_node(kind: str, inputs: List[Port], outputs: List[Port], props: List[Dict[str, Any]],
              compute: Callable) -> None:
    register(NodeType(kind, "data", inputs=inputs, outputs=outputs, props=props, compute=compute))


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


VARIABLE_TYPES = {
    "number": (_number, ("set", "add", "subtract", "multiply"), 0),
    "text": (lambda value: "" if value is None else str(value), ("set", "append"), ""),
    "bool": (_truthy, ("set", "toggle"), False),
}


def _stored(kind: str, ctx, node) -> Any:
    props = node["props"]
    convert = VARIABLE_TYPES[kind][0]
    return convert(ctx.variable(props.get("name") or "", props.get("scope") or "global",
                                convert(props.get("value"))))


def _read_variable(kind: str):
    def compute(ctx, node):
        value = _stored(kind, ctx, node)
        return _whole(value) if kind == "number" else value
    return compute


def _write_variable(kind: str):
    convert = VARIABLE_TYPES[kind][0]

    def run(ctx, node, port):
        props = node["props"]
        incoming = ctx.value(node, "value")
        operand = convert(incoming if incoming is not None else props.get("value"))
        if kind == "text" and isinstance(operand, str) and "{" in operand:
            operand = fill_template(operand, ctx.values)
        op = props.get("op") or "set"
        current = _stored(kind, ctx, {"props": {**props, "value": VARIABLE_TYPES[kind][2]}})
        if kind == "number":
            result = {"add": current + operand, "subtract": current - operand,
                      "multiply": current * operand}.get(op, operand)
            result = _whole(result)
        elif kind == "text":
            result = current + operand if op == "append" else operand
        else:
            result = (not current) if op == "toggle" else operand
        ctx.set_variable(props.get("name") or "", props.get("scope") or "global", result)
        return ["exec"]
    return run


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
    a, b = _number(ctx.value(node, "a")), ctx.value(node, "b")
    b = _number(node["props"].get("value") if b is None else b)
    op = node["props"].get("op") or "+"
    if op == "/":
        return a / b if b else 0.0
    return {"+": a + b, "-": a - b, "*": a * b, "min": min(a, b), "max": max(a, b)}.get(op, a + b)


def _role(ctx, node):
    user = ctx.value(node, "user") or ctx.event.get("user") or {}
    return (node["props"].get("role") or "subs") in ((user or {}).get("roles") or ())


def _text(ctx, node):
    values = dict(ctx.values)
    for name in ("a", "b", "c"):
        value = ctx.value(node, name)
        if value is not None:
            values[name] = value
    return fill_template(node["props"].get("template") or "", values)


def _variable(ctx, node):
    return ctx.variable(node["props"].get("name") or "", node["props"].get("scope") or "global")


data_node("data.text", [("a", "any"), ("b", "any"), ("c", "any")], [("text", "text")],
          [_prop("template", "text", "{name}: {text}")], _text)
data_node("data.number", [], [("value", "number")], [_prop("value", "number", 0)],
          lambda ctx, node: _number(node["props"].get("value")))
data_node("data.compare", [("a", "any"), ("b", "any")], [("result", "bool")],
          [_prop("op", "choice", "=", choices=("=", "!=", "<", ">", "<=", ">=", "contains", "starts")),
           _prop("value", "text", "")], _compare)
data_node("data.and", [("a", "bool"), ("b", "bool")], [("result", "bool")], [],
          lambda ctx, node: bool(ctx.value(node, "a")) and bool(ctx.value(node, "b")))
data_node("data.or", [("a", "bool"), ("b", "bool")], [("result", "bool")], [],
          lambda ctx, node: bool(ctx.value(node, "a")) or bool(ctx.value(node, "b")))
data_node("data.not", [("a", "bool")], [("result", "bool")], [], lambda ctx, node: not ctx.value(node, "a"))
data_node("data.math", [("a", "number"), ("b", "number")], [("result", "number")],
          [_prop("op", "choice", "+", choices=("+", "-", "*", "/", "min", "max")), _prop("value", "number", 1)], _math)
data_node("data.random", [], [("value", "number")], [_prop("min", "number", 1), _prop("max", "number", 6)],
          lambda ctx, node: random.randint(int(_number(node["props"].get("min"))),
                                           max(int(_number(node["props"].get("min"))),
                                               int(_number(node["props"].get("max"))))))
data_node("data.role", [("user", "user")], [("result", "bool")],
          [_prop("role", "choice", "subs", choices=ROLES[1:] + ("broadcaster",))], _role)
data_node("data.variable", [], [("value", "any")],
          [_prop("name", "text", "count"), _prop("scope", "choice", "global", choices=("global", "user"))], _variable)
_VAR_NAME = _prop("name", "text", "score")
_VAR_SCOPE = _prop("scope", "choice", "global", choices=("global", "user"))
for _kind, (_, _ops, _initial) in VARIABLE_TYPES.items():
    data_node(f"var.{_kind}", [], [("value", _kind)], [_VAR_NAME, _VAR_SCOPE, _prop("value", _kind, _initial)],
              _read_variable(_kind))
data_node("data.pick", [], [("text", "text")], [_prop("lines", "text", "one\ntwo\nthree")],
          lambda ctx, node: random.choice([line for line in str(node["props"].get("lines") or "").splitlines()
                                           if line.strip()] or [""]))


def action(kind: str, name: str, inputs: List[Port], props: List[Dict[str, Any]], plugin: str = "") -> None:
    def run(ctx, node, port, _name=name):
        values = dict(node["props"])
        for port_name, _ in inputs:
            value = ctx.value(node, port_name)
            if value is not None:
                values[port_name] = value
        for key, value in list(values.items()):
            if isinstance(value, str) and "{" in value:
                values[key] = fill_template(value, ctx.values)
        ctx.act(node, _name, values)
        return ["exec"]

    register(NodeType(kind, "action", inputs=EXEC_IN + inputs, outputs=[("exec", "exec")], props=props, run=run,
                      plugin=plugin))


SLOT = _prop("slot", "number", 1, low=1, high=8)
action("action.avatar_fire", "avatar.fire", [], [SLOT, _prop("param", "param", "")])
action("action.avatar_set", "avatar.set", [("value", "number")], [SLOT, _prop("param", "param", ""),
                                                                  _prop("value", "number", 1)])
action("action.avatar_sequence", "avatar.sequence", [], [SLOT, _prop("sequence", "text", "")])
action("action.image_profile", "profile.image", [], [SLOT, _prop("profile", "image_profile", "")])
action("action.sound_profile", "profile.sound", [], [SLOT, _prop("profile", "sound_profile", "")])
action("action.chat", "chat.send", [("text", "text")], [_prop("text", "text", "{name}, thanks!")])
action("action.reward", "reward.settle", [], [_prop("result", "choice", "fulfill", choices=("fulfill", "refund"))])
action("action.publish", "event.publish", [("data", "any")], [_prop("name", "text", "my-event")])
action("action.log", "event.log", [("text", "text")], [_prop("text", "text", "{name}")])
action("action.tts", "tts.say", [("text", "text")], [_prop("text", "text", "{name}: {text}"), _prop("voice", "voice", "")])
action("action.tts_control", "tts.control", [], [_prop("do", "choice", "skip", choices=("skip", "clear", "pause"))])
action("action.widget_show", "widget.show", [("text", "text")], [_prop("widget", "widget", "")])
action("action.widget_set", "widget.set", [("value", "any")],
       [_prop("widget", "widget", ""), _prop("field", "text", "current"),
        _prop("mode", "choice", "add", choices=("set", "add")), _prop("value", "number", 1)])


def _var_run(ctx, node, port):
    props = node["props"]
    value = ctx.value(node, "value")
    if value is None:
        value = props.get("value")
    ctx.set_variable(props.get("name") or "", props.get("scope") or "global", value,
                     add=props.get("mode") == "add")
    return ["exec"]


for _kind, (_, _ops, _initial) in VARIABLE_TYPES.items():
    register(NodeType(f"action.set_{_kind}", "action", inputs=EXEC_IN + [("value", _kind)],
                      outputs=[("exec", "exec")],
                      props=[_VAR_NAME, _prop("op", "choice", "set", choices=_ops), _prop("value", _kind, _initial),
                             _VAR_SCOPE],
                      run=_write_variable(_kind)))


register(NodeType("action.variable", "action", inputs=EXEC_IN + [("value", "any")], outputs=[("exec", "exec")],
                  props=[_prop("name", "text", "count"), _prop("mode", "choice", "add", choices=("set", "add")),
                         _prop("value", "number", 1), _prop("scope", "choice", "global", choices=("global", "user"))],
                  run=_var_run))
