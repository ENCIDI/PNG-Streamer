"""Lists, text tools and the for-each loop of the event canvas (registered into nodes.TYPES)."""
import random
import re
from typing import Any, Dict, List

from app.modules.events import nodes as core

MAX_TEXT = 4000
MAX_PATTERN = 200
LIST_OPS = ("length", "item", "first", "last", "random", "contains", "index_of", "sum")
EDIT_OPS = ("add", "remove", "remove_at", "sort", "reverse", "unique", "shuffle", "take")
TEXT_OPS = ("length", "upper", "lower", "trim", "replace", "contains", "starts", "ends", "substring", "repeat",
            "format", "regex_match", "regex_get")
NEEDS_B = ("replace", "contains", "starts", "ends", "substring", "repeat", "format", "regex_match", "regex_get")
NEEDS_C = ("replace", "substring", "format")
LIST_NEEDS_ITEM = ("contains", "index_of")
EDIT_NEEDS_ITEM = ("add", "remove")
EDIT_NEEDS_INDEX = ("remove_at", "take")


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(as_text(v) for v in value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def to_list(value: Any) -> List[Any]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return list(value)
    if isinstance(value, str):
        return [line for line in (part.strip() for part in value.splitlines()) if line]
    return [value]


def _wired_or_prop(ctx, node, name: str) -> Any:
    value = ctx.value(node, name)
    return node["props"].get(name) if value is None else value


def _make(ctx, node) -> List[Any]:
    items = to_list(node["props"].get("lines"))
    for name in ("a", "b", "c", "d"):
        value = ctx.value(node, name)
        if value is not None:
            items += value if isinstance(value, list) else [value]
    return items


def _separator(raw: Any) -> str:
    return str(raw if raw is not None else "").replace("\\n", "\n").replace("\\t", "\t")


def _split(ctx, node) -> List[str]:
    text = as_text(_wired_or_prop(ctx, node, "text"))[:MAX_TEXT]
    separator = _separator(node["props"].get("separator"))
    parts = text.split(separator) if separator else text.split()
    return [p for p in (part.strip() for part in parts) if p]


def _join(ctx, node) -> str:
    return _separator(node["props"].get("separator")).join(as_text(i) for i in to_list(ctx.value(node, "list")))


def _numbers(items: List[Any]) -> List[float]:
    result = []
    for item in items:
        try:
            result.append(float(item))
        except (TypeError, ValueError):
            return []
    return result


def _index(ctx, node) -> int:
    return int(core._number(_wired_or_prop(ctx, node, "index")))


def _list_op(ctx, node) -> Any:
    items = to_list(ctx.value(node, "list"))
    op = node["props"].get("op") or "length"
    if op == "length":
        return len(items)
    if op == "first":
        return items[0] if items else None
    if op == "last":
        return items[-1] if items else None
    if op == "random":
        return random.choice(items) if items else None
    if op == "item":
        index = _index(ctx, node)
        return items[index - 1] if 1 <= index <= len(items) else None
    if op == "sum":
        return core._whole(sum(_numbers(items)))
    wanted = as_text(_wired_or_prop(ctx, node, "item"))
    positions = [i for i, item in enumerate(items) if core._same(item, wanted)]
    if op == "contains":
        return bool(positions)
    return positions[0] + 1 if positions else 0


def _edit(ctx, node) -> List[Any]:
    items = to_list(ctx.value(node, "list"))
    op = node["props"].get("op") or "add"
    if op in EDIT_NEEDS_ITEM:
        given = ctx.value(node, "item")
        wanted = node["props"].get("item") if given is None else given
        if op == "add":
            return (items + wanted) if isinstance(wanted, list) else items + [wanted]
        text = as_text(wanted)
        return [item for item in items if not core._same(item, text)]
    if op == "remove_at":
        index = _index(ctx, node)
        return [item for i, item in enumerate(items) if i != index - 1]
    if op == "take":
        return items[:max(0, _index(ctx, node))]
    if op == "reverse":
        return items[::-1]
    if op == "shuffle":
        random.shuffle(items)
        return items
    if op == "unique":
        seen, result = set(), []
        for item in items:
            key = as_text(item).casefold()
            if key not in seen:
                seen.add(key)
                result.append(item)
        return result
    numbers = _numbers(items)
    return [core._whole(n) for n in sorted(numbers)] if numbers else sorted(items, key=lambda i: as_text(i).casefold())


def _digits(number: float, decimals: int, glue: str) -> str:
    text = f"{abs(number):.{max(0, min(decimals, 10))}f}"
    whole, _, fraction = text.partition(".")
    if glue:
        whole = re.sub(r"(?<=\d)(?=(\d{3})+$)", glue, whole)
    return ("-" if number < 0 and float(text) != 0 else "") + whole + ("." + fraction if fraction else "")


def _pattern(raw: str):
    if len(raw) > MAX_PATTERN:
        return None
    try:
        return re.compile(raw, re.IGNORECASE)
    except re.error:
        return None


def _text_op(ctx, node) -> Any:
    props = node["props"]
    op = props.get("op") or "length"
    a = as_text(_wired_or_prop(ctx, node, "a"))[:MAX_TEXT]
    b = as_text(_wired_or_prop(ctx, node, "b"))
    c = as_text(_wired_or_prop(ctx, node, "c"))
    if op == "length":
        return len(a)
    if op == "upper":
        return a.upper()
    if op == "lower":
        return a.lower()
    if op == "trim":
        return a.strip()
    if op == "replace":
        return a.replace(b, c) if b else a
    if op == "contains":
        return b.casefold() in a.casefold()
    if op == "starts":
        return a.casefold().startswith(b.casefold())
    if op == "ends":
        return a.casefold().endswith(b.casefold())
    if op == "substring":
        start = max(1, int(core._number(b))) - 1
        return a[start:start + max(0, int(core._number(c)))] if c.strip() else a[start:]
    if op == "repeat":
        return a * max(0, min(int(core._number(b)), 50))
    if op == "format":
        return _digits(core._number(a), int(core._number(b)), c)
    pattern = _pattern(b)
    if pattern is None:
        return False if op == "regex_match" else ""
    found = pattern.search(a)
    if op == "regex_match":
        return found is not None
    if found is None:
        return ""
    return found.group(1) if pattern.groups else found.group(0)


def _foreach(ctx, node, port):
    items = to_list(ctx.value(node, "list"))[:core.MAX_LOOP]
    for index, item in enumerate(items):
        ctx.set_out(node, "item", item)
        ctx.set_out(node, "index", index + 1)
        ctx.follow(node, "body")
        if ctx.broken:
            ctx.broken = False
            break
        if ctx.halted or ctx.finished:
            break
    return ["done"]


def _choice(selector: str, default: str, choices) -> Dict[str, Any]:
    return core._prop(selector, "choice", default, choices=tuple(choices))


def register_all() -> None:
    core.data_node("data.list_make", [(n, "any") for n in ("a", "b", "c", "d")], [("list", "list")],
                   [core._prop("lines", "text", "")], _make)
    core.data_node("data.split", [("text", "text")], [("list", "list")],
                   [core._prop("separator", "text", ",")], _split)
    core.data_node("data.join", [("list", "list")], [("text", "text")],
                   [core._prop("separator", "text", ", ")], _join)
    core.data_node("data.list_op", [("list", "list"), ("item", "any"), ("index", "number")], [("result", "any")],
                   [_choice("op", "length", LIST_OPS), core._prop("item", "text", "", when={"op": LIST_NEEDS_ITEM}),
                    core._prop("index", "number", 1, when={"op": ("item",)})], _list_op)
    core.data_node("data.list_edit", [("list", "list"), ("item", "any"), ("index", "number")], [("list", "list")],
                   [_choice("op", "add", EDIT_OPS), core._prop("item", "text", "", when={"op": EDIT_NEEDS_ITEM}),
                    core._prop("index", "number", 1, when={"op": EDIT_NEEDS_INDEX})], _edit)
    core.data_node("data.text_op", [("a", "any"), ("b", "any"), ("c", "any")], [("result", "any")],
                   [_choice("op", "length", TEXT_OPS), core._prop("a", "text", ""),
                    core._prop("b", "text", "", when={"op": NEEDS_B}),
                    core._prop("c", "text", "", when={"op": NEEDS_C})], _text_op)
    core.flow("flow.foreach", core.EXEC_IN + [("list", "list")],
              [("body", "exec"), ("done", "exec"), ("item", "any"), ("index", "number")], [], _foreach)


def hidden_inputs(kind: str, props: Dict[str, Any]) -> List[str]:
    """Inputs the chosen operation does not use: they are not shown, so nothing can be wired to them."""
    op = props.get("op")
    if kind == "data.text_op":
        return ([] if op in NEEDS_B else ["b"]) + ([] if op in NEEDS_C else ["c"])
    if kind == "data.list_op":
        return ([] if op in LIST_NEEDS_ITEM else ["item"]) + ([] if op == "item" else ["index"])
    if kind == "data.list_edit":
        return ([] if op in EDIT_NEEDS_ITEM else ["item"]) + ([] if op in EDIT_NEEDS_INDEX else ["index"])
    if kind == "data.math":
        return [] if op == "clamp" else ["c"]
    return []

