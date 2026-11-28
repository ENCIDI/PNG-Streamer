import json
import zipfile

import pytest

from app.modules import avatar_pack, logic_manager as lm, storage_manager as sm
from app.studio import packs, project as pj


# --- calibration -------------------------------------------------------------


@pytest.fixture
def library(env):
    sm.init_storage()
    for name in ("a.png", "b.png", "c.png"):
        (sm.paths.IMAGES_DIR / name).write_bytes(name.encode())
    return sm.create_profile(
        "Fox",
        {
            "images": [
                {"id": 0, "path-to-image": "a.png", "volume-level": 0},
                {"id": 1, "path-to-image": "b.png", "volume-level": 40},
            ],
            "blink-images": [{"id": 0, "path-to-image": "c.png"}],
        },
    )


def test_studio_pack_roundtrip(env, tmp_path):
    from app.studio import convert

    sm.init_storage()
    avatar = convert.create_from_simple(sm.get_profile_by_id(1), "classic")
    doc = pj.load(avatar)
    profile = sm.create_profile("Studio Fox", {
        "mode": "advanced", "avatar": avatar,
        "bindings": {"voice_start": {"threshold": 0.3, "hotkey": "Ctrl+1"}},
        "output": {"anchor": "bottom-left", "scale": 0.8, "flip": True},
    })

    pack = avatar_pack.export_pack(profile, tmp_path / "studio")
    with zipfile.ZipFile(pack) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
        packed = json.loads(archive.read("avatar.json"))
    assert manifest["kind"] == "studio" and "avatar.json" in names
    assert all(n.startswith(("assets/", "manifest.json", "avatar.json")) for n in names)
    assert manifest["bindings"]["voice_start"]["threshold"] == 0.3
    assert manifest["bindings"]["voice_start"]["hotkey"] == "", "hotkeys are not exported"
    assert all("threshold" not in p and "hotkey" not in p for p in packed["params"]), "the scene carries only its inputs"

    imported = avatar_pack.import_pack(pack)
    assert imported["mode"] == "advanced" and imported["avatar"] != avatar
    copy = pj.load(imported["avatar"])
    assert [a["file"] for a in copy["assets"]] == [a["file"] for a in doc["assets"]]
    assert all(pj.asset_path(imported["avatar"], copy, a["id"]) for a in copy["assets"])
    assert lm.is_advanced(imported)
    assert imported["bindings"]["voice_start"]["threshold"] == 0.3
    assert imported["output"]["anchor"] == "bottom-left" and imported["output"]["flip"] is True


def test_scene_export_import_without_profile(env, tmp_path):
    from app.studio import convert

    sm.init_storage()
    scene = convert.create_from_simple(sm.get_profile_by_id(1), "bouncy")
    profiles_before = len(sm.list_profiles())
    pack = packs.export_scene(scene, tmp_path / "fox")
    assert pack.suffix == ".pgs"
    copy_id = packs.import_scene(pack)
    assert copy_id != scene and len(sm.list_profiles()) == profiles_before, "a scene, not a profile"
    original, copied = pj.load(scene), pj.load(copy_id)
    assert [a["file"] for a in copied["assets"]] == [a["file"] for a in original["assets"]]
    assert all(pj.asset_path(copy_id, copied, a["id"]) for a in copied["assets"])
    imported = avatar_pack.import_pack(pack)  # the same file in the main window makes a profile
    assert imported["mode"] == "advanced"
