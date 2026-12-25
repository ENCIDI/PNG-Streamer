import io
import json
import zipfile
from pathlib import Path

import pytest

from app.modules import avatar_pack, safe_zip, storage_manager as sm
from app.modules.widgets import store


def _zip(path: Path, files: dict) -> Path:
    with zipfile.ZipFile(path, "w") as pack:
        for name, data in files.items():
            pack.writestr(name, data)
    return path


class LyingZip(zipfile.ZipFile):
    def open(self, name, *args, **kwargs):
        text = name.filename if isinstance(name, zipfile.ZipInfo) else name
        if text.endswith(".bin") or text.endswith(".png"):
            return io.BytesIO(b"x" * 5000)
        return super().open(name, *args, **kwargs)


def _symlink(path: Path, name: str, target: str) -> Path:
    with zipfile.ZipFile(path, "w") as pack:
        info = zipfile.ZipInfo(name)
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        pack.writestr(info, target)
    return path


@pytest.mark.parametrize("name", ["/etc/passwd", "../x", "a/../../x", "C:/x", "C:\\x", "a\\..\\x", "\\\\host\\share"])
def test_bad_names_are_refused(tmp_path, name):
    archive = _zip(tmp_path / "a.zip", {name: "x"})
    with zipfile.ZipFile(archive) as pack, pytest.raises(safe_zip.UnsafeArchive):
        safe_zip.extract(pack, tmp_path / "out", 10, 100, 100)


def test_symlink_is_refused(tmp_path):
    archive = _symlink(tmp_path / "a.zip", "link", "/etc/passwd")
    with zipfile.ZipFile(archive) as pack, pytest.raises(safe_zip.UnsafeArchive):
        safe_zip.validate(pack, 10)


def test_too_many_files(tmp_path):
    archive = _zip(tmp_path / "a.zip", {f"f{i}": "x" for i in range(5)})
    with zipfile.ZipFile(archive) as pack, pytest.raises(safe_zip.ArchiveTooLarge):
        safe_zip.validate(pack, 4)


def test_declared_size_is_checked(tmp_path):
    archive = _zip(tmp_path / "a.zip", {"f": "x" * 100})
    with zipfile.ZipFile(archive) as pack:
        with pytest.raises(safe_zip.ArchiveTooLarge):
            safe_zip.validate(pack, 10, max_member=50)
        with pytest.raises(safe_zip.ArchiveTooLarge):
            safe_zip.validate(pack, 10, max_total=50)


def test_actual_bytes_are_limited_when_the_header_lies(tmp_path):
    archive = _zip(tmp_path / "a.zip", {"f.bin": "x" * 10})
    with LyingZip(archive) as pack:
        assert pack.getinfo("f.bin").file_size == 10
        safe_zip.validate(pack, 10, max_total=100, max_member=100)
        with pytest.raises(safe_zip.ArchiveTooLarge):
            safe_zip.read_member(pack, "f.bin", 100)
        with pytest.raises(safe_zip.ArchiveTooLarge):
            safe_zip.extract(pack, tmp_path / "out", 10, 100, 100)
    assert not (tmp_path / "out" / "f.bin").exists()


def test_extract_keeps_files_inside_and_strips_prefix(tmp_path):
    archive = _zip(tmp_path / "a.zip", {"inner/a.txt": "1", "inner/sub/b.txt": "2", "other/c.txt": "3"})
    with zipfile.ZipFile(archive) as pack:
        written = safe_zip.extract(pack, tmp_path / "out", 10, 100, 100, prefix="inner/")
    assert sorted(p.name for p in written) == ["a.txt", "b.txt"]
    assert (tmp_path / "out" / "sub" / "b.txt").read_text() == "2"
    assert not (tmp_path / "out" / "c.txt").exists()


def test_temp_folder_is_removed_on_error(tmp_path):
    with pytest.raises(RuntimeError):
        with safe_zip.temp_folder(tmp_path, "x") as temp:
            (temp / "f").write_text("x")
            raise RuntimeError
    assert list(tmp_path.iterdir()) == []


def test_temp_folder_is_removed_after_success(tmp_path):
    with safe_zip.temp_folder(tmp_path, "x") as temp:
        (temp / "f").write_text("x")
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def library(env):
    sm.init_storage()
    (sm.paths.IMAGES_DIR / "a.png").write_bytes(b"a")
    return sm.create_profile("Fox", {"images": [{"id": 0, "path-to-image": "a.png", "volume-level": 0}],
                                     "blink-images": []})


@pytest.mark.parametrize("version", ["x", None, [], {}, "1e999"])
def test_avatar_pack_with_a_bad_format_version(tmp_path, version):
    manifest = {"format": avatar_pack.FORMAT, "format-version": version, "kind": "simple", "profile": {}}
    pack = _zip(tmp_path / "bad.pga", {"manifest.json": json.dumps(manifest)})
    with pytest.raises(avatar_pack.PackError):
        avatar_pack.import_pack(pack)


def test_avatar_pack_manifest_must_be_an_object(tmp_path):
    pack = _zip(tmp_path / "bad.pga", {"manifest.json": "[1, 2]"})
    with pytest.raises(avatar_pack.PackError):
        avatar_pack.import_pack(pack)


def test_avatar_pack_limits(tmp_path, monkeypatch):
    manifest = json.dumps({"format": avatar_pack.FORMAT, "format-version": 1, "kind": "simple", "profile": {}})
    many = _zip(tmp_path / "many.pga", {"manifest.json": manifest, **{f"images/{i}.png": "x" for i in range(5)}})
    monkeypatch.setattr(avatar_pack, "MAX_FILES", 3)
    with pytest.raises(avatar_pack.PackError, match="too large"):
        avatar_pack.import_pack(many)
    monkeypatch.setattr(avatar_pack, "MAX_FILES", 100)
    monkeypatch.setattr(avatar_pack, "MAX_MANIFEST_BYTES", 10)
    with pytest.raises(avatar_pack.PackError, match="too large"):
        avatar_pack.import_pack(many)


def test_avatar_pack_refuses_a_symlink(tmp_path):
    manifest = json.dumps({"format": avatar_pack.FORMAT, "format-version": 1, "kind": "simple", "profile": {}})
    link = tmp_path / "link.pga"
    with zipfile.ZipFile(link, "w") as pack:
        pack.writestr("manifest.json", manifest)
        info = zipfile.ZipInfo("images/a.png")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        pack.writestr(info, "/etc/passwd")
    with pytest.raises(avatar_pack.PackError):
        avatar_pack.import_pack(link)


def test_avatar_pack_declared_total_is_limited(library, tmp_path, monkeypatch):
    pack = avatar_pack.export_pack(library, tmp_path / "fox")
    monkeypatch.setattr(avatar_pack, "MAX_TOTAL_BYTES", 5)
    with pytest.raises(avatar_pack.PackError):
        avatar_pack.import_pack(pack)


def test_widget_pack_with_a_lying_header_imports_nothing(env, tmp_path, monkeypatch):
    sm.init_storage()
    archive = _zip(tmp_path / "w.pgw", {"widget.json": json.dumps({"id": "wtest", "name": "W"}),
                                        "assets/a.png": "x" * 10})
    monkeypatch.setattr(store.zipfile, "ZipFile", LyingZip)
    monkeypatch.setattr(store, "MAX_ASSET_BYTES", 100)
    assert store.import_pack(archive, "wtest") is None
    assert not store.assets_dir("wtest").exists() or not list(store.assets_dir("wtest").iterdir())
