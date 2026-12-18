import time

import pytest

from app.modules import storage_manager as sm
from app.modules.events import canvas, keys, nodes
from app.modules.events.actions import actions
from app.modules.events.bus import bus
from app.modules.events.event import make_event, make_user


@pytest.fixture
def board(env, monkeypatch):
    sm.init_storage()
    calls = []
    for name in ("avatar.fire", "chat.send", "profile.image", "avatar.set"):
        monkeypatch.setitem(actions._handlers, name, lambda props, event, n=name: calls.append((n, props)) or True)
    monkeypatch.setattr(keys, "configure", lambda nodes_: None)
    engine = canvas.Engine()
    monkeypatch.setattr(canvas, "engine", engine)
    yield engine, calls
    engine.stop()


def node(id_, type_, x=0, y=0, **props):
    return {"id": id_, "type": type_, "x": x, "y": y, "props": props}


def link(a, a_port, b, b_port="exec"):
    return {"from": [a, a_port], "to": [b, b_port]}


def load(engine, nodes_, links=(), groups=()):
    doc = canvas.normalize({"nodes": nodes_, "links": list(links), "groups": list(groups)})
    engine.reload(doc)
    return doc


def say(text, login="viewer", roles=()):
    words = text.split(" ", 1)
    data = {"command": words[0].lower(), "argument": words[1] if len(words) > 1 else ""} if text.startswith("!") else {}
    return make_event("twitch", "chat.command" if data else "chat.message", make_user("1", login, login.title(), roles=roles),
                      text, data=data)


def test_command_cooldown_and_template(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!tomato, !помидор"),
        node("c", "flow.cooldown", seconds=30, scope="user"),
        node("f", "action.avatar_fire", slot=1, param="tomato"),
        node("m", "action.chat", text=""),
        node("txt", "data.text", template="{a}, wait {b} s"),
    ], [link("t", "exec", "c"), link("c", "passed", "f"), link("c", "blocked", "m"),
        {"from": ["t", "name"], "to": ["txt", "a"]}, {"from": ["c", "remaining"], "to": ["txt", "b"]}, {"from": ["txt", "text"], "to": ["m", "text"]}])
    engine.handle(say("!tomato"))
    engine.handle(say("!помидор"))
    engine.handle(say("!tomato", "other"))
    assert [c[0] for c in calls] == ["avatar.fire", "chat.send", "avatar.fire"]
    assert calls[0][1]["param"] == "tomato"
    assert calls[1][1]["text"] == "Viewer, wait 30 s"
    assert engine.log[0]["path"] == ["t", "c", "f"]


def test_two_triggers_of_one_kind_both_run_and_groups_switch_off(board):
    engine, calls = board
    group = {"id": "g", "title": "Off", "rect": [500, -50, 400, 300], "enabled": False}
    load(engine, [node("t1", "trigger.follow"), node("a1", "action.avatar_fire", param="one"),
                  node("t2", "trigger.follow", 600, 0), node("a2", "action.avatar_fire", 700, 0, param="two"),
                  node("t3", "trigger.follow", 0, 300), node("a3", "action.avatar_fire", 100, 300, param="three")],
         [link("t1", "exec", "a1"), link("t2", "exec", "a2"), link("t3", "exec", "a3")], [group])
    engine.doc["nodes"][4]["disabled"] = True
    engine.handle(make_event("twitch", "follow", make_user("1", "fan")))
    assert [c[1]["param"] for c in calls] == ["one"], "group off and node off are both skipped"


def test_flow_nodes(board, monkeypatch):
    engine, calls = board
    load(engine, [
        node("t", "trigger.api", name="go"),
        node("s", "flow.sequence", outputs=3),
        node("k", "flow.counter", every=2),
        node("o", "flow.once"),
        node("cy", "flow.cycle", outputs=2),
        node("a", "action.avatar_fire", param="hit"),
        node("b", "action.avatar_fire", param="first"),
        node("c1", "action.avatar_fire", param="c1"),
        node("c2", "action.avatar_fire", param="c2"),
    ], [link("t", "exec", "s"), link("s", "out1", "k"), link("s", "out2", "o"), link("s", "out3", "cy"),
        link("k", "hit", "a"), link("o", "first", "b"), link("cy", "out1", "c1"), link("cy", "out2", "c2")])
    for _ in range(3):
        engine.handle(make_event("api", "api.event", data={"name": "GO"}))
    assert [c[1]["param"] for c in calls] == ["first", "c1", "hit", "c2", "c1"]
    calls.clear()
    engine.handle(make_event("api", "api.event", data={"name": "other"}))
    assert calls == []


def test_conditions_and_data(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.cheer", minimum=100),
        node("cmp", "data.compare", op=">=", value="500"),
        node("if", "flow.if"),
        node("big", "action.avatar_fire", param="big"),
        node("small", "action.avatar_fire", param="small"),
        node("role", "data.role", role="subs"),
        node("if2", "flow.if"),
        node("sub", "action.avatar_fire", param="sub"),
    ], [link("t", "exec", "if"), {"from": ["t", "amount"], "to": ["cmp", "a"]},
        {"from": ["cmp", "result"], "to": ["if", "condition"]}, link("if", "yes", "big"), link("if", "no", "small"),
        link("big", "exec", "if2"), link("small", "exec", "if2"), {"from": ["t", "user"], "to": ["role", "user"]},
        {"from": ["role", "result"], "to": ["if2", "condition"]}, link("if2", "yes", "sub")])
    cheer = lambda bits, roles=(): make_event("twitch", "cheer", make_user("1", "rich", roles=roles), amount=bits)
    engine.handle(cheer(50))
    engine.handle(cheer(200))
    engine.handle(cheer(1000, ("subs",)))
    assert [c[1]["param"] for c in calls] == ["small", "big", "sub"]


def test_variables_persist_per_user(board):
    engine, calls = board
    load(engine, [node("t", "trigger.chat_command", command="!hug"),
                  node("v", "action.variable", name="hugs", mode="add", value=1, scope="user"),
                  node("read", "data.variable", name="hugs", scope="user"),
                  node("txt", "data.text", template="{a}: {b}"),
                  node("m", "action.chat")],
         [link("t", "exec", "v"), link("v", "exec", "m"), {"from": ["t", "name"], "to": ["txt", "a"]},
          {"from": ["read", "value"], "to": ["txt", "b"]},
          {"from": ["txt", "text"], "to": ["m", "text"]}])
    for login in ("ann", "ann", "bob"):
        engine.handle(say("!hug", login))
    assert [c[1]["text"] for c in calls] == ["Ann: 1", "Ann: 2", "Bob: 1"]
    engine._save_variables()
    assert canvas.Engine().variable("hugs@ann") == 2


def test_loops_stop_and_waits_run_later(board, monkeypatch):
    engine, calls = board
    load(engine, [node("t", "trigger.follow"), node("a", "action.avatar_fire", param="x")],
         [link("t", "exec", "a"), link("a", "exec", "a")])
    engine.handle(make_event("twitch", "follow"))
    assert len(calls) == canvas.MAX_STEPS and engine.log[0]["error"] == "too many steps"
    calls.clear()
    load(engine, [node("t", "trigger.follow"), node("w", "flow.wait", seconds=0.1),
                  node("a", "action.avatar_fire", param="later")], [link("t", "exec", "w"), link("w", "out", "a")])
    engine.handle(make_event("twitch", "follow"))
    assert calls == []
    deadline = time.time() + 3
    while not calls and time.time() < deadline:
        time.sleep(0.05)
    assert [c[1]["param"] for c in calls] == ["later"]


def test_window_and_chance(board, monkeypatch):
    engine, calls = board
    load(engine, [node("t", "trigger.sub"), node("w", "flow.window", count=3, seconds=60),
                  node("a", "action.avatar_fire", param="rain")], [link("t", "exec", "w"), link("w", "reached", "a")])
    for _ in range(7):
        engine.handle(make_event("twitch", "sub", amount=1))
    assert len(calls) == 2


def test_random_key_trigger(board):
    engine, calls = board
    doc = load(engine, [node("t", "trigger.key", mode="random", pool="custom", custom="Q W", change="press"),
                        node("a", "action.avatar_fire", param="hit")], [link("t", "exec", "a")])
    seen = []
    bus.subscribe(seen.append, ["key.random"])
    engine.tick(time.monotonic())
    current = engine.state["keys"]["t"]["current"]
    assert current in ("Q", "W")
    other = "W" if current == "Q" else "Q"
    engine.handle(make_event("keyboard", "key.down", data={"key": other}))
    assert calls == []
    engine.handle(make_event("keyboard", "key.down", data={"key": current}))
    assert len(calls) == 1 and engine.state["keys"]["t"]["current"] == other, "a new key after each hit"
    assert bus.drain() and seen and seen[-1]["data"]["key"] == other
    assert doc["nodes"][0]["props"]["mode"] == "random"


def test_timer_and_mic_triggers(board, monkeypatch):
    from app.modules import slots

    engine, calls = board
    load(engine, [node("t", "trigger.timer", seconds=1), node("a", "action.avatar_fire", param="tick"),
                  node("m", "trigger.mic", slot=1, when="start", level=30),
                  node("b", "action.avatar_fire", param="talk")], [link("t", "exec", "a"), link("m", "exec", "b")])
    level = [0.0]
    monkeypatch.setattr(slots, "volume", lambda slot=1: level[0])
    now = 100.0
    engine.tick(now)
    engine.tick(now + 0.5)
    assert calls == []
    engine.tick(now + 1.1)
    assert [c[1]["param"] for c in calls] == ["tick"]
    level[0] = 60
    engine.tick(now + 1.2)
    engine.tick(now + 1.3)
    assert [c[1]["param"] for c in calls] == ["tick", "talk"], "one start per phrase"


def test_test_button_and_unknown_nodes(board):
    engine, calls = board
    doc = load(engine, [node("t", "trigger.reward", reward="Hat"), node("a", "action.avatar_fire", param="hat"),
                        node("p", "plugin.missing.thing")], [link("t", "exec", "a")])
    run = engine.test("t")
    assert run.event["test"] and [c[1]["param"] for c in calls] == ["hat"]
    assert any(n["type"] == "plugin.missing.thing" for n in doc["nodes"]), "kept although unknown"
    assert canvas.problems(doc) == {"p": ["unknown"]}
    assert canvas.normalize({"nodes": [node("a", "trigger.follow")], "links": [link("a", "exec", "gone")]})["links"] == []


def test_save_reloads_and_keeps_history(board):
    engine, calls = board
    doc = canvas.normalize({"nodes": [node("t", "trigger.follow"), node("a", "action.avatar_fire", param="x")],
                            "links": [link("t", "exec", "a")]})
    canvas.save(doc)
    assert canvas.load() == doc and engine.by_id.keys() == {"t", "a"}
    assert list((sm.paths.DATA_DIR / "events_history").glob("*.json"))


def test_every_node_type_has_texts():
    from app.ui import i18n

    for kind, node_type in nodes.TYPES.items():
        assert i18n.t(f"node.{kind}") != f"node.{kind}", kind
        for name, _ in node_type.inputs + node_type.outputs:
            assert i18n.t(f"port.{name}") != f"port.{name}", (kind, name)
        for prop in node_type.props:
            assert i18n.t(f"prop.{prop['id']}") != f"prop.{prop['id']}", (kind, prop["id"])
            for choice in prop.get("choices") or ():
                assert i18n.t(f"choice.{choice}") != f"choice.{choice}", (kind, choice)


def test_typed_variables_keep_their_kind(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!go"),
        node("n", "data.variable", type="number", name="score", op="add", value=5),
        node("n2", "data.variable", type="number", name="score", op="multiply", value=3),
        node("s", "data.variable", type="text", name="last", op="set", value="ann"),
        node("s2", "data.variable", type="text", name="last", op="append", value="!"),
        node("b", "data.variable", type="bool", name="flag", op="toggle"),
        node("rn", "data.variable", type="number", name="score"),
        node("rs", "data.variable", type="text", name="last", value="none"),
        node("rb", "data.variable", type="bool", name="flag"),
        node("fresh", "data.variable", type="text", name="never", value="start"),
        node("txt", "data.text", template="{a}|{b}|{c}"),
        node("txt2", "data.text", template="{a}"),
        node("m", "action.chat"),
        node("m2", "action.chat"),
    ], [link("t", "exec", "n"), link("n", "exec", "n2"), link("n2", "exec", "s"), link("s", "exec", "s2"),
        link("s2", "exec", "b"), link("b", "exec", "m"), link("m", "exec", "m2"),
        {"from": ["rn", "value"], "to": ["txt", "a"]}, {"from": ["rs", "value"], "to": ["txt", "b"]},
        {"from": ["rb", "value"], "to": ["txt", "c"]}, {"from": ["txt", "text"], "to": ["m", "text"]},
        {"from": ["fresh", "value"], "to": ["txt2", "a"]}, {"from": ["txt2", "text"], "to": ["m2", "text"]}])
    engine.handle(say("!go", "ann"))
    engine.handle(say("!go", "ann"))
    assert [c[1]["text"] for c in calls if c[0] == "chat.send"][::2] == ["15|ann!|True", "60|ann!|False"]
    assert [c[1]["text"] for c in calls if c[0] == "chat.send"][1::2] == ["start", "start"]


def test_typed_variables_are_separate_per_user_and_coerced(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!add"),
        node("w", "data.variable", type="number", name="hugs", op="add", value=1, scope="user"),
        node("r", "data.variable", type="number", name="hugs", scope="user"),
        node("txt", "data.text", template="{a}"),
        node("m", "action.chat"),
    ], [link("t", "exec", "w"), link("w", "exec", "m"), {"from": ["r", "value"], "to": ["txt", "a"]},
        {"from": ["txt", "text"], "to": ["m", "text"]}])
    for login in ("ann", "bob", "ann"):
        engine.handle(say("!add", login))
    assert [c[1]["text"] for c in calls] == ["1", "1", "2"]
    engine.set_variable("count", "not a number")
    load(engine, [node("r", "data.variable", type="number", name="count", value=7), node("txt", "data.text", template="{a}"),
                  node("t", "trigger.follow"), node("m", "action.chat")],
         [link("t", "exec", "m"), {"from": ["r", "value"], "to": ["txt", "a"]}, {"from": ["txt", "text"], "to": ["m", "text"]}])
    calls.clear()
    engine.handle(make_event("twitch", "follow", make_user("1", "ann", "Ann")))
    assert calls[0][1]["text"] == "0"


def test_one_variable_node_writes_and_reads_and_is_typed(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!go"),
        node("w", "data.variable", name="best", type="number", op="add", value=2, scope="user"),
        node("flag", "data.variable", name="flag", type="bool", op="toggle"),
        node("txt", "data.text", template="{a}/{b}"),
        node("m", "action.chat"),
    ], [link("t", "exec", "w"), link("w", "exec", "flag"), link("flag", "exec", "m"),
        {"from": ["w", "value"], "to": ["txt", "a"]}, {"from": ["flag", "value"], "to": ["txt", "b"]},
        {"from": ["txt", "text"], "to": ["m", "text"]}])
    for login in ("ann", "ann", "bob"):
        engine.handle(say("!go", login))
    assert [c[1]["text"] for c in calls] == ["2/True", "4/False", "2/True"]
    assert engine.variable("best@ann") == 4 and engine.variable("best@bob") == 2


def test_wrong_operation_for_the_type_falls_back_to_set(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!go"),
        node("w", "data.variable", name="word", type="text", op="multiply", value="hi"),
        node("r", "data.variable", name="word", type="text"),
        node("m", "action.chat"),
    ], [link("t", "exec", "w"), link("w", "exec", "m"), {"from": ["r", "value"], "to": ["m", "text"]}])
    engine.handle(say("!go"))
    assert calls[0][1]["text"] == "hi"


def test_old_variable_nodes_become_the_universal_one():
    doc = canvas.normalize({"nodes": [
        {"id": "a", "type": "action.variable", "props": {"name": "n", "mode": "add", "value": 3, "scope": "user"}},
        {"id": "b", "type": "var.text", "props": {"name": "s", "value": "x"}},
        {"id": "c", "type": "action.set_bool", "props": {"name": "f", "op": "toggle"}},
        {"id": "d", "type": "data.variable", "props": {"name": "n"}}], "links": []})
    kinds = {n["id"]: (n["type"], n["props"]["type"], n["props"].get("op")) for n in doc["nodes"]}
    assert kinds == {"a": ("data.variable", "number", "add"), "b": ("data.variable", "text", "set"),
                     "c": ("data.variable", "bool", "toggle"), "d": ("data.variable", "number", "set")}
    assert doc["nodes"][0]["props"]["scope"] == "user"


def _chat_texts(calls):
    return [c[1]["text"] for c in calls if c[0] == "chat.send"]


def _follow(engine):
    engine.handle(make_event("twitch", "follow", make_user("1", "ann", "Ann")))


def test_loop_repeats_the_body_and_hands_out_the_index(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.follow"),
        node("l", "flow.loop", mode="count", count=3),
        node("txt", "data.text", template="i={a}"),
        node("m", "action.chat"),
        node("end", "action.chat", text="done"),
    ], [link("t", "exec", "l"), link("l", "body", "m"), link("l", "done", "end"),
        {"from": ["l", "index"], "to": ["txt", "a"]}, {"from": ["txt", "text"], "to": ["m", "text"]}])
    _follow(engine)
    assert _chat_texts(calls) == ["i=0", "i=1", "i=2", "done"]


def test_while_loop_rechecks_its_condition_and_break_leaves_it(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.follow"),
        node("l", "flow.loop", mode="while"),
        node("w", "data.variable", name="n", type="number", op="add", value=1),
        node("cmp", "data.compare", op="<", value="4"),
        node("r", "data.variable", name="n", type="number"),
        node("txt", "data.text", template="{a}"),
        node("m", "action.chat"),
    ], [link("t", "exec", "l"), link("l", "body", "w"), link("w", "exec", "m"),
        {"from": ["r", "value"], "to": ["cmp", "a"]}, {"from": ["cmp", "result"], "to": ["l", "condition"]},
        {"from": ["w", "value"], "to": ["txt", "a"]}, {"from": ["txt", "text"], "to": ["m", "text"]}])
    _follow(engine)
    assert _chat_texts(calls) == ["1", "2", "3", "4"]
    calls.clear()
    load(engine, [node("t", "trigger.follow"), node("l", "flow.loop", mode="count", count=50),
                  node("m", "action.chat", text="x"), node("b", "flow.break"), node("after", "action.chat", text="end")],
         [link("t", "exec", "l"), link("l", "body", "m"), link("m", "exec", "b"), link("l", "done", "after")])
    _follow(engine)
    assert _chat_texts(calls) == ["x", "end"]


def test_a_loop_that_never_ends_is_cut_short(board):
    engine, calls = board
    load(engine, [node("t", "trigger.follow"), node("l", "flow.loop", mode="while"),
                  node("v", "data.variable", name="yes", type="bool", value=True),
                  node("m", "action.chat", text="x")],
         [link("t", "exec", "l"), link("l", "body", "m"), {"from": ["v", "value"], "to": ["l", "condition"]}])
    _follow(engine)
    assert 0 < len(calls) <= nodes.MAX_LOOP


def test_switch_picks_the_matching_case_by_text_or_number(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!pick"),
        node("s", "flow.switch", cases="red\n2\nBlue"),
        node("a", "action.chat", text="A"), node("b", "action.chat", text="B"),
        node("c", "action.chat", text="C"), node("d", "action.chat", text="other"),
    ], [link("t", "exec", "s"), {"from": ["t", "argument"], "to": ["s", "value"]},
        link("s", "out1", "a"), link("s", "out2", "b"), link("s", "out3", "c"), link("s", "default", "d")])
    for word in ("RED", "2.0", "blue", "green"):
        engine.handle(say(f"!pick {word}"))
    assert _chat_texts(calls) == ["A", "B", "C", "other"]


def test_numbered_outputs_follow_the_node_settings():
    switch = {"id": "s", "type": "flow.switch", "props": {"cases": "a\nb"}}
    assert [p[0] for p in nodes.ports_for(switch)[1]] == ["out1", "out2", "default"]
    assert nodes.port_label(switch, "out2") == "b"
    sequence = {"id": "q", "type": "flow.sequence", "props": {"outputs": 3}}
    assert [p[0] for p in nodes.ports_for(sequence)[1]] == ["out1", "out2", "out3"]


def test_sequence_runs_all_or_steps_and_counter_can_count_in_a_window(board):
    engine, calls = board
    load(engine, [node("t", "trigger.follow"), node("q", "flow.sequence", outputs=2, mode="step"),
                  node("a", "action.chat", text="A"), node("b", "action.chat", text="B")],
         [link("t", "exec", "q"), link("q", "out1", "a"), link("q", "out2", "b")])
    for _ in range(3):
        _follow(engine)
    assert _chat_texts(calls) == ["A", "B", "A"]
    calls.clear()
    load(engine, [node("t", "trigger.follow"), node("c", "flow.counter", every=3, seconds=60),
                  node("m", "action.chat", text="hit")], [link("t", "exec", "c"), link("c", "hit", "m")])
    for _ in range(7):
        _follow(engine)
    assert _chat_texts(calls) == ["hit", "hit"]


def test_logic_math_viewer_and_time_nodes(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!x", who="all"),
        node("a", "data.variable", name="yes", type="bool", value=True),
        node("b", "data.variable", name="no", type="bool", value=False),
        node("xor", "data.logic", op="xor"),
        node("m1", "data.math", op="mod", a=17, value=5),
        node("m2", "data.math", op="round", a=3.14159, value=2),
        node("m3", "data.math", op="random", a=5, value=5),
        node("v", "data.viewer", role="subs"),
        node("clock", "data.time"),
        node("txt", "data.text", template="{a}|{b}|{c}"),
        node("txt2", "data.text", template="{a}|{b}|{c}"),
        node("m", "action.chat"), node("m2c", "action.chat"),
    ], [link("t", "exec", "m"), link("m", "exec", "m2c"),
        {"from": ["a", "value"], "to": ["xor", "a"]}, {"from": ["b", "value"], "to": ["xor", "b"]},
        {"from": ["xor", "result"], "to": ["txt", "a"]}, {"from": ["m1", "result"], "to": ["txt", "b"]},
        {"from": ["m2", "result"], "to": ["txt", "c"]}, {"from": ["txt", "text"], "to": ["m", "text"]},
        {"from": ["t", "user"], "to": ["v", "user"]},
        {"from": ["v", "name"], "to": ["txt2", "a"]}, {"from": ["m3", "result"], "to": ["txt2", "b"]},
        {"from": ["clock", "month"], "to": ["txt2", "c"]}, {"from": ["txt2", "text"], "to": ["m2c", "text"]}])
    engine.handle(say("!x", "ann", roles=("subs",)))
    assert calls[0][1]["text"] == "True|2|3.14"
    first, second, third = calls[1][1]["text"].split("|")
    assert (first, second) == ("Ann", "5") and 1 <= int(third) <= 12


def test_field_reads_nested_data(board):
    engine, calls = board
    load(engine, [node("t", "trigger.api", name="shot"), node("f", "data.field", path="a.1.b"),
                  node("m", "action.chat")],
         [link("t", "exec", "m"), {"from": ["t", "data"], "to": ["f", "data"]},
          {"from": ["f", "value"], "to": ["m", "text"]}])
    engine.handle(make_event("api", "api.event", data={"name": "shot", "a": [0, {"b": "deep"}]}))
    assert _chat_texts(calls) == ["deep"]


def test_merged_nodes_keep_their_wires_when_an_old_board_is_loaded():
    doc = canvas.normalize({"nodes": [
        {"id": "w", "type": "flow.window", "props": {"count": 4, "seconds": 20}},
        {"id": "r", "type": "data.random", "props": {"min": 2, "max": 9}},
        {"id": "n", "type": "data.number", "props": {"value": 7}},
        {"id": "and", "type": "data.and", "props": {}},
        {"id": "cy", "type": "flow.cycle", "props": {"outputs": 3}},
        {"id": "tt", "type": "action.tts_control", "props": {"do": "clear"}},
        {"id": "ws", "type": "action.widget_set", "props": {"widget": "w1", "mode": "set", "value": 3}},
        {"id": "pr", "type": "action.sound_profile", "props": {"slot": 2, "profile": "9"}},
        {"id": "st", "type": "trigger.stream", "props": {"when": "offline"}},
        {"id": "a", "type": "action.avatar_set", "props": {"slot": 1, "param": "p", "value": 2}}],
        "links": [{"from": ["w", "reached"], "to": ["a", "exec"]}, {"from": ["w", "waiting"], "to": ["a", "exec"]},
                  {"from": ["r", "value"], "to": ["a", "value"]}]})
    by_id = {n["id"]: n for n in doc["nodes"]}
    assert by_id["w"]["type"] == "flow.counter" and by_id["w"]["props"]["every"] == 4
    assert by_id["r"]["type"] == "data.math" and by_id["r"]["props"]["op"] == "random"
    assert (by_id["r"]["props"]["a"], by_id["r"]["props"]["value"]) == (2, 9)
    assert by_id["n"]["type"] == "data.variable" and by_id["n"]["props"]["value"] == 7
    assert by_id["and"]["props"]["op"] == "and" and by_id["cy"]["props"]["mode"] == "step"
    assert by_id["tt"]["type"] == "action.speech" and by_id["tt"]["props"]["do"] == "clear"
    assert by_id["ws"]["type"] == "action.widget" and by_id["ws"]["props"]["do"] == "set"
    assert by_id["pr"]["type"] == "action.profile" and by_id["pr"]["props"]["kind"] == "sound"
    assert by_id["st"]["props"]["what"] == "stream.offline"
    assert by_id["a"]["type"] == "action.avatar" and by_id["a"]["props"]["mode"] == "set"
    assert [l["from"] for l in doc["links"]] == [["w", "hit"], ["w", "miss"], ["r", "result"]]
    assert canvas.problems(doc) == {}


def test_speech_modes_pick_the_right_action(board, monkeypatch):
    engine, calls = board
    seen = []
    for name in ("tts.say", "tts.control"):
        monkeypatch.setitem(actions._handlers, name,
                            lambda props, event, n=name: seen.append((n, props.get("do"))) or True)
    load(engine, [node("t", "trigger.follow"), node("a", "action.speech", do="say", text="hi"),
                  node("b", "action.speech", do="clear")], [link("t", "exec", "a"), link("a", "exec", "b")])
    _follow(engine)
    assert seen == [("tts.say", "say"), ("tts.control", "clear")]


def test_ban_event_from_twitch_and_its_trigger(board):
    from app.modules.twitch.eventsub import to_bus

    ban = to_bus("channel.ban", {"user_id": "1", "user_login": "bob", "user_name": "Bob", "is_permanent": True})
    timeout = to_bus("channel.ban", {"user_id": "1", "user_login": "bob", "user_name": "Bob", "reason": "spam",
                                     "banned_at": "2020-07-15T18:15:11.17106713Z",
                                     "ends_at": "2020-07-15T18:25:11.17106713Z", "is_permanent": False})
    assert (ban["type"], ban["amount"]) == ("ban", 0) and (timeout["type"], timeout["amount"]) == ("timeout", 600)
    engine, calls = board
    load(engine, [node("t", "trigger.ban", what="timeout"), node("m", "action.chat", text=""),
                  node("txt", "data.text", template="{a} {b}")],
         [link("t", "exec", "m"), {"from": ["t", "name"], "to": ["txt", "a"]},
          {"from": ["t", "amount"], "to": ["txt", "b"]}, {"from": ["txt", "text"], "to": ["m", "text"]}])
    engine.handle(ban)
    engine.handle(timeout)
    assert _chat_texts(calls) == ["Bob 600"]


def test_node_names_stay_english_in_every_language():
    from app.ui import i18n
    from app.ui.studio.events_editor import node_title

    names = set()
    for code in i18n.LANGUAGES:
        i18n.set_language(code)
        names.add(node_title("flow.loop"))
    i18n.set_language("en")
    assert names == {"Loop"}


def test_key_names_match_between_hook_and_settings():
    from app.modules.events import keys

    assert keys.key_name(0xBA) == ";" and keys.key_name(0xA1) == "Shift" and keys.key_name(0x6B) == "Num+"
    assert keys.canonical("space") == "Space" and keys.canonical("q") == "Q" and keys.canonical("num1") == "Num1"
    assert keys.split_keys("Q, w space , ; Num+ q") == ["Q", "W", "Space", ",", ";", "Num+"]
    assert keys.pool_of({"pool": "custom", "custom": "a  space"}) == ["A", "Space"]
    assert keys.pool_of({"pool": "custom", "custom": ""}) == keys.POOLS["letters"]
    node = {"id": "k", "props": {"mode": "random", "pool": "custom", "custom": "Space Enter"}}
    state = {}
    keys.state_of(node, state)["current"] = "Space"
    assert nodes.TYPES["trigger.key"].match(node["props"], {"source": "keyboard", "data": {"key": "space"}},
                                            state["keys"]["k"])


def _press(key, mods=""):
    return make_event("keyboard", "key.down", data={"key": key, "mods": mods})


def test_key_trigger_matches_the_exact_modifier(board):
    engine, calls = board
    load(engine, [node("plain", "trigger.key", mode="key", key="Q"), node("ctrl", "trigger.key", mode="key", key="Ctrl+Q"),
                  node("alt", "trigger.key", mode="key", key="alt+q"), node("any", "trigger.key", mode="any"),
                  node("a", "action.chat", text="plain"), node("b", "action.chat", text="ctrl"),
                  node("c", "action.chat", text="alt"), node("d", "action.chat", text="any")],
         [link("plain", "exec", "a"), link("ctrl", "exec", "b"), link("alt", "exec", "c"), link("any", "exec", "d")])
    for key, mods in (("Q", ""), ("Q", "Ctrl"), ("Q", "Alt"), ("Q", "Ctrl+Alt"), ("W", "")):
        engine.handle(_press(key, mods))
    assert [c[1]["text"] for c in calls] == ["plain", "any", "ctrl", "any", "alt", "any", "any", "any"]


def test_random_key_can_be_a_combination_only_when_allowed():
    plain = {"pool": "letters", "combos": False}
    assert all("+" not in keys._new_key(plain, None) for _ in range(60))
    mixed = {c for _ in range(200) for c in [keys._new_key({"pool": "letters", "combos": True}, None)]}
    assert any(k.startswith("Ctrl+") for k in mixed) and any(k.startswith("Alt+") for k in mixed)
    assert any("+" not in k for k in mixed)
    fixed = {"pool": "custom", "custom": "Ctrl+Q W", "combos": True}
    seen = {keys._new_key(fixed, None) for _ in range(200)}
    assert "Ctrl+Q" in seen and "Ctrl+Ctrl+Q" not in seen and "Alt+Ctrl+Q" not in seen


def test_random_combination_is_hit_with_its_modifier(board, monkeypatch):
    engine, calls = board
    nodes_ = [node("t", "trigger.key", mode="random", pool="custom", custom="Z", combos=True, change="time", seconds=999),
              node("m", "action.chat", text="hit")]
    load(engine, nodes_, [link("t", "exec", "m")])
    monkeypatch.setattr(keys, "_new_key", lambda props, previous: "Alt+Z")
    keys.tick(engine.by_id["t"], engine.state, 0.0)
    engine.handle(_press("Z", ""))
    engine.handle(_press("Z", "Ctrl"))
    assert calls == []
    engine.handle(_press("Z", "Alt"))
    assert [c[1]["text"] for c in calls] == ["hit"]


def test_event_data_reaches_text_only_through_wires(board):
    engine, calls = board
    load(engine, [node("t", "trigger.chat_command", command="!hi"), node("m", "action.chat", text="{name} {text}"),
                  node("txt", "data.text", template="{name}|{a}")],
         [link("t", "exec", "m"), {"from": ["t", "name"], "to": ["txt", "a"]}])
    engine.handle(say("!hi", "ann"))
    assert _chat_texts(calls) == ["{name} {text}"]
    assert canvas.nodes.fill_template("{name}|{a}", {"a": "ann"}) == "{name}|ann"


def test_every_graph_template_is_valid_and_wires_its_data():
    from app.ui.studio.events_editor import TEMPLATES

    for name, make in TEMPLATES.items():
        found, links = make()
        doc = canvas.normalize({"nodes": found, "links": links, "groups": []})
        assert len(doc["nodes"]) == len(found) and len(doc["links"]) == len(links), name
        assert all(n["type"] in nodes.TYPES for n in doc["nodes"]), name
        for n in doc["nodes"]:
            text = n["props"].get("text")
            assert not (isinstance(text, str) and "{" in text), name


def test_lists_text_tools_and_foreach(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!go"),
        node("sp", "data.split", separator=","),
        node("each", "flow.foreach"),
        node("up", "data.text_op", op="upper"),
        node("say", "action.chat", text=""),
        node("edit", "data.list_edit", op="add", item="d"),
        node("n", "data.list_op", op="length"),
        node("j", "data.join", separator="+"),
        node("fin", "action.chat", text=""),
        node("txt", "data.text", template="{a}/{b}"),
    ], [link("t", "exec", "each"), {"from": ["t", "argument"], "to": ["sp", "text"]},
        {"from": ["sp", "list"], "to": ["each", "list"]}, link("each", "body", "say"),
        {"from": ["each", "item"], "to": ["up", "a"]}, {"from": ["up", "result"], "to": ["say", "text"]},
        link("each", "done", "fin"), {"from": ["sp", "list"], "to": ["edit", "list"]},
        {"from": ["edit", "list"], "to": ["n", "list"]}, {"from": ["edit", "list"], "to": ["j", "list"]},
        {"from": ["n", "result"], "to": ["txt", "a"]}, {"from": ["j", "text"], "to": ["txt", "b"]},
        {"from": ["txt", "text"], "to": ["fin", "text"]}])
    engine.handle(say("!go a, b ,c"))
    assert [c[1]["text"] for c in calls] == ["A", "B", "C", "4/a+b+c+d"]


def test_text_and_number_operations(board):
    engine, calls = board
    ops = [("replace", {"a": "hello world", "b": "world", "c": "you"}, "hello you"),
           ("substring", {"a": "abcdef", "b": "2", "c": "3"}, "bcd"),
           ("format", {"a": "1234567.891", "b": "2", "c": ","}, "1,234,567.89"),
           ("regex_get", {"a": "order #42 ok", "b": r"#(\d+)", "c": ""}, "42"),
           ("regex_match", {"a": "abc", "b": "[", "c": ""}, False),
           ("contains", {"a": "Hello", "b": "ELL", "c": ""}, True),
           ("trim", {"a": "  x ", "b": "", "c": ""}, "x"), ("length", {"a": "four", "b": "", "c": ""}, 4)]
    for index, (op, props, expected) in enumerate(ops):
        ctx_node = node(f"o{index}", "data.text_op", op=op, **props)
        load(engine, [ctx_node])
        run = canvas.Run(engine, engine.doc, make_event("x", "y"), ctx_node)
        assert run.value({"id": "probe"}, "x") is None
        assert nodes.TYPES["data.text_op"].compute(run, ctx_node) == expected, op
    math_node = node("m", "data.math", op="clamp", a=150, value=10, high=100)
    load(engine, [math_node])
    run = canvas.Run(engine, engine.doc, make_event("x", "y"), math_node)
    assert nodes.TYPES["data.math"].compute(run, math_node) == 100
    math_node["props"].update(op="sqrt", a=81)
    assert nodes.TYPES["data.math"].compute(run, math_node) == 9


def test_list_variable_and_run_scope(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.follow"),
        node("add", "data.variable", name="queue", type="list", op="append", value=["x"], scope="global"),
        node("add2", "data.variable", name="queue", type="list", op="append", value=["y"], scope="global"),
        node("tmp", "data.variable", name="tmp", type="number", op="add", value=5, scope="run"),
    ], [link("t", "exec", "add"), link("add", "exec", "add2"), link("add2", "exec", "tmp")])
    engine.handle(make_event("twitch", "follow", make_user("1", "fan")))
    engine.handle(make_event("twitch", "follow", make_user("2", "fan2")))
    assert engine.variable("queue") == ["x", "y", "x", "y"]
    assert engine.variable("tmp", None) is None
    assert nodes.compatible("list", "list") and nodes.compatible("list", "text") and not nodes.compatible("list", "number")
    assert nodes.compatible("any", "list") and not nodes.compatible("text", "list")


def test_functions_return_values_and_stop_cleanly(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!sq"),
        node("def", "function.define", name="double"),
        node("m", "data.math", op="*", value=2),
        node("ret", "function.return"),
        node("call", "function.call", name="double"),
        node("say", "action.chat", text=""),
        node("miss", "function.call", name="nowhere"),
    ], [link("t", "exec", "call"), link("call", "exec", "say"), {"from": ["t", "argument"], "to": ["call", "a"]},
        {"from": ["call", "result"], "to": ["say", "text"]},
        link("def", "exec", "ret"), {"from": ["def", "a"], "to": ["m", "a"]}, {"from": ["m", "result"], "to": ["ret", "value"]}])
    engine.handle(say("!sq 21"))
    assert [c[1]["text"] for c in calls] == [42]
    assert canvas.problems(engine.doc) == {"miss": ["function"]}
    again = load(engine, [node("d1", "function.define", name="x"), node("d2", "function.define", name="x")])
    assert canvas.problems(again) == {"d1": ["duplicate"], "d2": ["duplicate"]}


def test_recursion_is_capped_and_try_catches_failures(board, monkeypatch):
    engine, calls = board
    load(engine, [
        node("t", "trigger.follow"), node("def", "function.define", name="loop"), node("again", "function.call", name="loop"),
        node("call", "function.call", name="loop"), node("after", "action.chat", text="after"),
    ], [link("t", "exec", "call"), link("call", "exec", "after"), link("def", "exec", "again")])
    engine.handle(make_event("twitch", "follow", make_user("1", "fan")))
    assert [c[1]["text"] for c in calls] == ["after"] and engine.log[0]["error"] == "functions call each other too deep"
    monkeypatch.setitem(actions._handlers, "chat.send", lambda props, event: False)
    load(engine, [node("t", "trigger.follow"), node("try", "flow.try"), node("bad", "action.chat", text="x"),
                  node("fix", "action.log", text="caught"), node("end", "action.log", text="done")],
         [link("t", "exec", "try"), link("try", "body", "bad"), link("try", "error", "fix"), link("try", "done", "end")])
    engine.handle(make_event("twitch", "follow", make_user("1", "fan")))
    assert engine.log[0]["error"] == "" and engine.log[0]["path"] == ["t", "try", "bad", "fix", "end"]


def test_stop_and_waiting_for_an_event(board):
    engine, calls = board
    load(engine, [
        node("t", "trigger.chat_command", command="!ask"), node("w", "flow.wait_event", kind="custom", name="yes", seconds=5),
        node("got", "action.chat", text="got it"), node("late", "action.chat", text="too late"),
        node("p", "trigger.chat_command", command="!yes"), node("pub", "action.publish", name="yes"),
        node("s", "flow.stop", scope="this"), node("never", "action.chat", text="never"),
    ], [link("t", "exec", "w"), link("w", "received", "got"), link("w", "timeout", "late"),
        link("p", "exec", "pub"), link("t", "exec", "s"), link("s", "exec", "never")])
    engine.handle(say("!ask"))
    assert calls == [] and len(engine._pending) == 1
    engine.handle(make_event("test", "custom.yes"))
    assert [c[1]["text"] for c in calls] == ["got it"] and engine._pending == []
    load(engine, [node("t", "trigger.chat_command", command="!ask"),
                  node("w", "flow.wait_event", kind="custom", name="never", seconds=60), node("x", "flow.stop", scope="all")],
         [link("t", "exec", "w")])
    engine.handle(say("!ask"))
    assert len(engine._pending) == 1
    engine.cancel_waiting(None)
    assert engine._pending == [] and engine._waits == 0


def test_a_run_keeps_the_values_that_travelled_on_wires(board):
    engine, calls = board
    load(engine, [node("t", "trigger.chat_command", command="!v"), node("up", "data.text_op", op="upper"),
                  node("say", "action.chat", text="")],
         [link("t", "exec", "say"), {"from": ["t", "argument"], "to": ["up", "a"]},
          {"from": ["up", "result"], "to": ["say", "text"]}])
    engine.handle(say("!v hello"))
    values = engine.log[0]["values"]
    assert values["t|argument"] == "hello" and values["up|result"] == "HELLO"


class FakeTimer:
    pending = []

    def __init__(self, interval, function, args=(), kwargs=None):
        self.function = function
        self.cancelled = False

    def start(self):
        FakeTimer.pending.append(self)

    def cancel(self):
        self.cancelled = True

    @classmethod
    def fire(cls):
        timer = cls.pending.pop(0)
        if not timer.cancelled:
            timer.function()


@pytest.fixture
def big(board, monkeypatch):
    from app.modules.events import examples

    engine, calls = board
    FakeTimer.pending = []
    monkeypatch.setattr(canvas.threading, "Timer", FakeTimer)
    fields = []
    monkeypatch.setitem(actions._handlers, "widget.set", lambda props, event: fields.append(
        (props["widget"], props["field"], props["value"])) or True)

    def put(name):
        nodes_, links_ = examples.BUILDERS[name]()
        doc = canvas.normalize({"nodes": nodes_, "links": links_})
        engine.reload(doc)
        return doc

    return engine, calls, fields, put


def test_big_boards_are_valid_and_their_widgets_exist(big, env):
    from app.modules.events import examples
    from app.modules.widgets import examples as widget_examples, store

    engine, calls, fields, put = big
    for name in examples.BUILDERS:
        doc = put(name)
        assert canvas.problems(doc) == {}, name
        assert len(doc["nodes"]) == len(examples.BUILDERS[name]()[0]) and len(doc["links"]) == len(examples.BUILDERS[name]()[1])
        used = {n["props"]["widget"] for n in doc["nodes"] if n["type"] == "action.widget"}
        assert used == {name}
        assert widget_examples.ensure(name) == name and store.load(name)["kind"] == "overlay"
    assert widget_examples.ensure("votes") == "votes"


def test_the_chat_boss_takes_damage_levels_up_and_remembers_the_best(big):
    engine, calls, fields, put = big
    put("boss")
    engine.handle(say("!hit", "ann"))
    assert [f for f in fields if f[1] == "hp"][-1][2] == 1000 - engine.variable("boss_damage")
    hit = engine.variable("boss_damage")
    assert 10 <= hit <= 30 and engine.variable("top_name") == "Ann" and engine.variable("top_dmg") == hit
    engine.handle(say("!hit", "ann"))
    assert [c for c in calls] == [] and engine.variable("boss_damage") == hit, "cooldown blocks the second hit"
    engine.handle(make_event("twitch", "raid", make_user("2", "bob", "Bob"), amount=40))
    assert engine.variable("boss_damage") == hit + 200 and engine.variable("top_name") == "Bob"
    assert [f for f in fields if f[1] == "phase"][-1][2] == "FRESH"
    engine.handle(make_event("twitch", "cheer", make_user("3", "cat", "Cat"), amount=450))
    assert [f for f in fields if f[1] == "phase"][-1][2] == "WOUNDED"
    engine.handle(make_event("twitch", "cheer", make_user("3", "cat", "Cat"), amount=200))
    assert [f for f in fields if f[1] == "phase"][-1][2] == "ENRAGED"
    engine.handle(make_event("twitch", "sub", make_user("4", "dan", "Dan"), amount=1))
    assert engine.variable("boss_dead") is True and calls[-1][1]["text"] == "Dan defeated the boss!"
    assert [f for f in fields if f[1] == "phase"][-1][2] == "DEFEATED"
    damage_when_dead = engine.variable("boss_damage")
    engine.handle(make_event("twitch", "follow", make_user("5", "eve", "Eve")))
    assert engine.variable("boss_damage") == damage_when_dead, "a defeated boss takes no more hits"
    FakeTimer.fire()
    assert engine.variable("boss_dead") is False and engine.variable("boss_damage") == 0 and engine.variable("boss_level") == 1
    last = {f[1]: f[2] for f in fields}
    assert last["maxhp"] == 1500 and last["hp"] == 1500 and last["level"] == 2 and last["phase"] == "FRESH"
    engine.handle(say("!boss", "zed"))
    assert calls[-1][1]["text"] == "Boss level 2, 1500 HP left"


def test_the_auction_takes_bids_extends_and_sells(big):
    engine, calls, fields, put = big
    put("auction")
    engine.handle(say("!bid 50", "ann"))
    assert calls == [], "no auction is open yet"
    engine.handle(say("!auction Golden Tomato", "boss", roles=("mods",)))
    assert engine.variable("au_open") is True and engine.variable("au_lot") == "Golden Tomato"
    assert [f for f in fields if f[1] == "state"][-1][2] == "OPEN" and calls[-1][1]["text"].startswith("Auction: Golden Tomato")
    engine.handle(say("!auction Another", "viewer"))
    assert engine.variable("au_lot") == "Golden Tomato", "viewers cannot open auctions"
    engine.handle(say("!auction Another", "boss", roles=("mods",)))
    assert calls[-1][1]["text"] == "An auction is already open."
    engine.handle(say("!bid 5", "ann"))
    assert calls[-1][1]["text"] == "Ann, bid at least 10" and engine.variable("au_bid") == 0
    engine.handle(say("!bid 50", "ann"))
    assert engine.variable("au_bid") == 50 and engine.variable("au_leader") == "Ann" and calls[-1][1]["text"] == "Ann bids 50"
    engine.handle(make_event("test", "custom.au-bid"))
    engine.handle(say("!bid 55", "bob"))
    assert calls[-1][1]["text"] == "Bob, bid at least 60"
    engine.handle(say("!bid abc", "bob"))
    assert engine.variable("au_bid") == 50
    engine.handle(say("!bid 120", "bob"))
    assert engine.variable("au_leader") == "Bob" and [f for f in fields if f[1] == "bid"][-1][2] == 120
    assert len(engine._pending) == 1, "every bid restarts the one waiting timer"
    while FakeTimer.pending:
        FakeTimer.fire()
    assert engine.variable("au_open") is False and calls[-1][1]["text"] == "Bob wins Golden Tomato for 120!"
    assert [f for f in fields if f[1] == "state"][-1][2] == "SOLD"
    engine.handle(say("!winners", "ann"))
    assert calls[-1][1]["text"] == "Bob: Golden Tomato (120)"
    engine.handle(say("!auction Empty", "boss", roles=("mods",)))
    while FakeTimer.pending:
        FakeTimer.fire()
    assert calls[-1][1]["text"] == "No bids. The lot is withdrawn." and [f for f in fields if f[1] == "state"][-1][2] == "NO BIDS"


def test_the_vote_counts_once_per_round_and_resets_from_the_panel(big):
    engine, calls, fields, put = big
    put("votes")
    for text, login in (("!yes", "ann"), ("!yes", "ann"), ("!нет", "bob"), ("!no", "bob"), ("!да", "cat")):
        engine.handle(say(text, login))
    last = {f[1]: f[2] for f in fields}
    assert (last["yes"], last["no"], last["total"]) == (2, 1, 3)
    engine.handle(make_event("api", "api.event", data={"name": "votes-reset"}))
    last = {f[1]: f[2] for f in fields}
    assert (last["yes"], last["no"], last["total"]) == (0, 0, 1) and "Vote reset" in calls[-1][1]["text"]
    engine.handle(say("!no", "ann"))
    last = {f[1]: f[2] for f in fields}
    assert (last["yes"], last["no"], last["total"]) == (0, 1, 1), "everyone may vote again after a reset"


def test_a_plain_wait_does_not_break_event_handling(board, monkeypatch):
    engine, calls = board
    FakeTimer.pending = []
    monkeypatch.setattr(canvas.threading, "Timer", FakeTimer)
    load(engine, [node("t", "trigger.follow"), node("w", "flow.wait", seconds=5), node("a", "action.chat", text="later")],
         [link("t", "exec", "w"), link("w", "out", "a")])
    engine.handle(make_event("twitch", "follow", make_user("1", "fan")))
    engine.handle(make_event("twitch", "follow", make_user("2", "fan2")))
    assert len(engine._pending) == 2
    FakeTimer.fire()
    FakeTimer.fire()
    assert [c[1]["text"] for c in calls] == ["later", "later"] and engine._pending == [] and engine._waits == 0


def test_template_files_are_checked_before_they_are_kept(env):
    import json

    from app.modules.events import templates

    sm.init_storage()
    good = {templates.KEY: 1, "group": {"title": "Ünï!", "size": [300, 200]}, "nodes": [node("a", "trigger.follow")],
            "links": []}
    assert templates.add(json.dumps(good)) == "template" or templates.list_user()
    assert templates.parse("not json") is None and templates.parse("{}") is None
    assert templates.parse(json.dumps({**good, "nodes": []})) is None
    assert templates.parse(json.dumps({**good, "group": {"size": [0, 5]}})) is None
    big = {**good, "nodes": [node(f"n{i}", "trigger.follow") for i in range(templates.MAX_NODES + 1)]}
    assert templates.parse(json.dumps(big)) is None
    assert templates.read("../x") is None and not templates.remove("../x")
    evil = {**good, "widgets": {"../evil": "AAAA", "ok": "###"}}
    assert templates.install_widgets(templates.parse(json.dumps(evil))["widgets"]) == []
