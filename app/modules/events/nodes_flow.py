"""Functions, error handling, stopping and waiting for an event (registered into nodes.TYPES)."""
from typing import Any, Dict, List

from app.modules.events import nodes as core

STOP_SCOPES = ("this", "waiting", "all")
WAIT_KINDS = ("custom", "chat")
ARGS = ("a", "b", "c")


def _call(ctx, node, port):
    name = str(node["props"].get("name") or "")
    start = ctx.find_function(name)
    if start is None:
        ctx.error = ctx.error or "no function " + name
        return ["exec"]
    ctx.set_out(node, "result", None)
    given = {arg: ctx.value(node, arg) for arg in ARGS}
    ctx.set_out(node, "result", ctx.call(start, {k: v for k, v in given.items() if v is not None}))
    return ["exec"]


def _return(ctx, node, port):
    ctx.returned = ctx.value(node, "value")
    ctx.finished = True
    return []


def _try(ctx, node, port):
    earlier, ctx.error = ctx.error, ""
    ctx.follow(node, "body")
    failed, message = bool(ctx.error), ctx.error
    ctx.error = earlier
    ctx.set_out(node, "message", message)
    if failed and not ctx.halted:
        ctx.follow(node, "error")
    return ["done"]


def _stop(ctx, node, port):
    scope = node["props"].get("scope") or "this"
    if scope == "this":
        ctx.finished = True
    else:
        ctx.engine.cancel_waiting(None if scope == "all" else ctx.trigger["id"])
    return []


def _wait_event(ctx, node, port):
    props = node["props"]
    ctx.engine.await_event(ctx, node, str(props.get("kind") or "custom"), str(props.get("name") or ""),
                           bool(props.get("same_viewer", True)), core._number(props.get("seconds")))
    return []


def _pass(ctx, node, port):
    return ["exec"]


def register_all() -> None:
    core.data_node("data.reroute", [("value", "any")], [("value", "any")], [], lambda ctx, node: ctx.value(node, "value"))
    core.flow("flow.reroute", core.EXEC_IN, [("exec", "exec")], [], _pass)
    core.register(core.NodeType(
        "function.define", "flow", outputs=[("exec", "exec")] + [(a, "any") for a in ARGS],
        props=[core._prop("name", "text", "my-function")]))
    core.register(core.NodeType(
        "function.call", "flow", inputs=core.EXEC_IN + [(a, "any") for a in ARGS],
        outputs=[("exec", "exec"), ("result", "any")], props=[core._prop("name", "function", "")], run=_call))
    core.flow("function.return", core.EXEC_IN + [("value", "any")], [], [], _return)
    core.flow("flow.try", core.EXEC_IN, [("body", "exec"), ("error", "exec"), ("done", "exec"), ("message", "text")],
              [], _try)
    core.flow("flow.stop", core.EXEC_IN, [], [core._prop("scope", "choice", "this", choices=STOP_SCOPES)], _stop)
    core.flow("flow.wait_event", core.EXEC_IN, [("received", "exec"), ("timeout", "exec"), ("text", "text")],
              [core._prop("kind", "choice", "custom", choices=WAIT_KINDS),
               core._prop("name", "event_name", "my-event", when={"kind": ("custom",)}),
               core._prop("same_viewer", "bool", True, when={"kind": ("chat",)}),
               core._prop("seconds", "number", 30)], _wait_event)


def function_names(doc: Dict[str, Any]) -> List[str]:
    return [str(n["props"].get("name") or "") for n in doc["nodes"] if n["type"] == "function.define"]
