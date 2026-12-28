import copy
import hashlib
import json
import math
import os
import random
from pathlib import Path

GOLDEN_DIR = Path(__file__).parent / "golden"
JUNK = (None, 0, -1, 3, 1.5, -2.5, "", "x", "none", "1", [], {}, True, False, math.nan, math.inf, -math.inf,
        [1, 2], [[0, 0], [1, 1]], {"id": "a"}, {"x": 1}, ["a", "b"], 10 ** 12, 0.0)


def canon(value):
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return round(value, 9)
    if isinstance(value, dict):
        return {str(k): canon(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [canon(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((canon(v) for v in value), key=repr)
    return "<" + type(value).__name__ + ">"


def digest(value):
    text = json.dumps(canon(value), sort_keys=True, ensure_ascii=True)
    return hashlib.sha1(text.encode("ascii")).hexdigest()[:16]


def outcome(fn, *args, **kwargs):
    try:
        return ["ok", canon(fn(*args, **kwargs))]
    except Exception as error:
        return ["raise", type(error).__name__]


def paths_of(value, prefix=()):
    yield prefix
    if isinstance(value, dict):
        for key, item in value.items():
            yield from paths_of(item, prefix + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from paths_of(item, prefix + (index,))


def _parent(root, path):
    node = root
    for step in path[:-1]:
        node = node[step]
    return node


def mutate(base, rng, count):
    doc = copy.deepcopy(base)
    for _ in range(count):
        candidates = [p for p in paths_of(doc) if p]
        if not candidates:
            break
        path = rng.choice(candidates)
        parent = _parent(doc, path)
        if isinstance(parent, dict) and rng.random() < 0.3:
            del parent[path[-1]]
        else:
            parent[path[-1]] = copy.deepcopy(rng.choice(JUNK))
    return doc


def fuzz(bases, per_base, seed):
    rng = random.Random(seed)
    cases = []
    for base_index, base in enumerate(bases):
        cases.append(("base%d" % base_index, copy.deepcopy(base)))
        for index in range(per_base):
            cases.append(("m%d_%d" % (base_index, index), mutate(base, rng, 1 + index % 3)))
    return cases


def compare(name, results):
    digests = {key: digest(value) for key, value in results.items()}
    path = GOLDEN_DIR / (name + ".json")
    if os.environ.get("GOLDEN_WRITE") == "1":
        path.write_text(json.dumps(digests, indent=0, sort_keys=True) + "\n", encoding="utf-8")
        return
    expected = json.loads(path.read_text(encoding="utf-8"))
    assert digests.keys() == expected.keys()
    wrong = [k for k in digests if digests[k] != expected[k]]
    assert not wrong, wrong[:10]
