import json
import os
import sys

import pytest

from app.modules import fileio


def test_write_and_read_roundtrip(tmp_path):
    path = tmp_path / "sub" / "a.json"
    fileio.write_json_atomic(path, {"name": "тест", "n": [1, 2]})
    assert fileio.read_json(path) == {"name": "тест", "n": [1, 2]}
    assert "тест" in path.read_text(encoding="utf-8")
    assert [p.name for p in path.parent.iterdir()] == ["a.json"]


def test_ensure_ascii_and_indent(tmp_path):
    path = tmp_path / "a.json"
    fileio.write_json_atomic(path, {"k": "я"}, indent=1, ensure_ascii=True)
    assert "\\u044f" in path.read_text(encoding="utf-8")
    assert path.read_text(encoding="utf-8").startswith('{\n "k"')


def test_failed_serialization_keeps_old_file(tmp_path):
    path = tmp_path / "a.json"
    fileio.write_json_atomic(path, {"ok": 1})
    with pytest.raises(TypeError):
        fileio.write_json_atomic(path, {"bad": object()})
    assert fileio.read_json(path) == {"ok": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_failed_replace_removes_the_temp_file(tmp_path, monkeypatch):
    path = tmp_path / "a.json"
    fileio.write_json_atomic(path, {"ok": 1})

    def broken(src, dst):
        raise OSError("disk")

    monkeypatch.setattr(fileio.os, "replace", broken)
    with pytest.raises(OSError):
        fileio.write_json_atomic(path, {"ok": 2})
    assert fileio.read_json(path) == {"ok": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_replace_is_retried_when_locked(tmp_path, monkeypatch):
    path = tmp_path / "a.json"
    real = os.replace
    calls = []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("locked")
        real(src, dst)

    monkeypatch.setattr(fileio.os, "replace", flaky)
    monkeypatch.setattr(fileio.time, "sleep", lambda s: None)
    fileio.write_json_atomic(path, {"ok": 1})
    assert len(calls) == 3
    assert fileio.read_json(path) == {"ok": 1}


def test_replace_gives_up_after_the_retries(tmp_path, monkeypatch):
    def locked(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(fileio.os, "replace", locked)
    monkeypatch.setattr(fileio.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        fileio.write_json_atomic(tmp_path / "a.json", {})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_mode_is_applied_on_posix(tmp_path):
    path = tmp_path / "secret.json"
    fileio.write_json_atomic(path, {"t": "x"}, mode=0o600)
    assert path.stat().st_mode & 0o777 == 0o600


def test_mode_is_ignored_on_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(fileio.sys, "platform", "win32")
    calls = []
    monkeypatch.setattr(fileio.os, "chmod", lambda *a: calls.append(a))
    fileio.write_json_atomic(tmp_path / "a.json", {}, mode=0o600)
    assert calls == []


def test_fsync_can_be_skipped(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(fileio.os, "fsync", lambda fd: calls.append(fd))
    fileio.write_json_atomic(tmp_path / "a.json", {}, fsync=False)
    assert calls == []
    fileio.write_json_atomic(tmp_path / "a.json", {})
    assert len(calls) == 1


def test_read_json_defaults(tmp_path):
    assert fileio.read_json(tmp_path / "none.json") is None
    assert fileio.read_json(tmp_path / "none.json", []) == []
    broken = tmp_path / "b.json"
    broken.write_text("{oops", encoding="utf-8")
    assert fileio.read_json(broken, {"d": 1}) == {"d": 1}


def test_merge_defaults_nested_and_copies():
    defaults = {"a": 1, "b": {"c": 2, "d": [1]}}
    stored = {"b": {"c": 5, "e": 9}, "x": [1]}
    merged = fileio.merge_defaults(defaults, stored)
    assert merged == {"a": 1, "b": {"c": 5, "d": [1], "e": 9}, "x": [1]}
    merged["b"]["d"].append(2)
    merged["x"].append(2)
    assert defaults["b"]["d"] == [1] and stored["x"] == [1]


def test_merge_defaults_wrong_types():
    assert fileio.merge_defaults({"a": {"b": 1}}, {"a": 5}) == {"a": 5}
    assert fileio.merge_defaults({"a": 1}, "text") == "text"
    assert fileio.merge_defaults({"a": 1}, None) is None
    assert fileio.merge_defaults(1, {"z": 1}) == {"z": 1}
    assert fileio.merge_defaults({"a": 1}, {}) == {"a": 1}
