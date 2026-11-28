import json

from app import paths
from app.modules import storage_manager as sm

REAL_DEFAULTS_DIR = paths.DEFAULTS_DIR


def test_schema_4_moves_bindings_from_scenes_to_profiles(env):
    from app.studio import project as pj

    paths.DATA_DIR.mkdir(parents=True, exist_ok=True)
    scene = pj.avatars_dir() / "fox1"
    scene.mkdir(parents=True)
    (scene / "avatar.json").write_text(json.dumps({"name": "Fox", "params": [
        {"id": "voice_start", "type": "trigger", "source": "mic.start", "threshold": 0.25},
        {"id": "angry", "type": "trigger", "hotkey": "Ctrl+1", "show_in_launch": True},
    ]}), encoding="utf-8")
    (paths.DATA_DIR / "settings.json").write_text(json.dumps({"schema-version": 3, "settings": {}}), encoding="utf-8")
    (paths.DATA_DIR / "profiles.json").write_text(json.dumps({"profiles": [
        {"id": 1, "name": "Fox", "mode": "advanced", "avatar": "fox1", "images": []},
    ]}), encoding="utf-8")

    sm.init_storage()
    profile = sm.get_profile_by_id(1)
    assert profile["bindings"]["voice_start"]["threshold"] == 0.25
    assert profile["bindings"]["angry"]["hotkey"] == "Ctrl+1" and profile["bindings"]["angry"]["show_in_launch"]
    assert profile["output"]["anchor"] == "bottom"
    stored = json.loads((scene / "avatar.json").read_text(encoding="utf-8"))
    assert [set(p) & {"threshold", "hotkey", "show_in_launch"} for p in stored["params"]] == [set(), set()]
    assert stored["params"][0]["source"] == "mic.start", "the suggested source stays in the scene"


def test_bindings_store_only_what_the_profile_changed():
    from app.studio import bindings as bd

    profile = sm.normalize_image_profile({"id": 1, "mode": "advanced", "avatar": "x",
                                          "bindings": {"go": {"threshold": 0.4}, "bad": "x"}})
    assert profile["bindings"] == {"go": {"threshold": 0.4}}
    param = {"id": "go", "type": "trigger", "source": "mic.start"}
    bound = bd.binding_for(profile, param)
    assert bound["source"] == "mic.start", "the scene's suggestion still applies"
    assert bound["threshold"] == 0.4 and bound["hotkey"] == ""
