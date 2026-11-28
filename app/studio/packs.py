"""Studio packs: avatars whose profile uses a scene (.pga, kind "studio") and bare
scenes (.pgs). Same zip format as app/modules/avatar_pack.py:

    manifest.json   {..., "kind": "studio", "name": ..., "bindings": {...}, "output": {...}}
    avatar.json     the scene
    assets/<file>   its images
"""
import copy
import json
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict

from app.modules import storage_manager as sm
from app.modules.avatar_pack import _LOGGER, PackError, _manifest, _members, _open, _unique_name, _with_extension
from app.studio import project as pj

SCENE_EXTENSION = ".pgs"


def export_studio(profile: Dict[str, Any], target: Path) -> None:
    doc = pj.load(profile["avatar"])
    if doc is None:
        raise PackError("avatar project not found")
    bindings = copy.deepcopy(profile.get("bindings") or {})
    for binding in bindings.values():
        binding["hotkey"] = ""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", _manifest("studio", profile.get("name") or doc.get("name") or "avatar",
                                                    bindings=bindings, output=profile.get("output")))
        archive.writestr("avatar.json", json.dumps(doc, ensure_ascii=False, indent=1))
        for asset in doc["assets"]:
            path = pj.asset_path(profile["avatar"], doc, asset["id"])
            if path is not None:
                archive.write(path, f"assets/{path.name}")


def export_scene(scene_id: str, destination: Path) -> Path:
    """Just the scene (from the Studio): no profile settings."""
    doc = pj.load(scene_id)
    if doc is None:
        raise PackError("scene not found")
    destination = _with_extension(destination, SCENE_EXTENSION)
    tmp = destination.with_name(destination.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", _manifest("studio", doc.get("name") or "scene"))
        archive.writestr("avatar.json", json.dumps(doc, ensure_ascii=False, indent=1))
        for asset in doc["assets"]:
            path = pj.asset_path(scene_id, doc, asset["id"])
            if path is not None:
                archive.write(path, f"assets/{path.name}")
    tmp.replace(destination)
    _LOGGER.info("Scene exported: %s", destination)
    return destination


def import_scene(source: Path) -> str:
    """Add the scene of an avatar file to the Studio's library (no profile)."""
    archive, manifest = _open(source)
    with archive:
        if manifest.get("kind") != "studio":
            raise PackError("this avatar file has no Studio scene")
        scene_id, _, _ = _unpack_scene(archive, manifest)
    return scene_id



def import_studio(archive: zipfile.ZipFile, manifest: Dict[str, Any]) -> Dict[str, Any]:
    avatar_id, doc, bindings = _unpack_scene(archive, manifest)
    name = _unique_name(str(manifest.get("name") or doc.get("name") or "avatar"))
    created = sm.create_profile(name, {"mode": "advanced", "avatar": avatar_id, "bindings": bindings,
                                       "output": manifest.get("output")})
    _LOGGER.info("Studio avatar imported -> profile %s (%s)", created["id"], avatar_id)
    return created


def _unpack_scene(archive: zipfile.ZipFile, manifest: Dict[str, Any]):
    try:
        raw = json.loads(archive.read("avatar.json").decode("utf-8"))
        doc = pj.normalize(raw)
    except (KeyError, ValueError) as error:
        raise PackError("avatar.json is missing or broken") from error
    from app.studio.bindings import extract_legacy

    # Packs from 3.1 development builds carry the bindings inside the scene.
    bindings = {**extract_legacy(raw.get("params") if isinstance(raw, dict) else []),
                **(manifest.get("bindings") if isinstance(manifest.get("bindings"), dict) else {})}
    for binding in bindings.values():
        if isinstance(binding, dict):
            binding["hotkey"] = ""
    members = _members(archive, "assets")
    avatar_id = pj.create(pj.normalize({"name": doc.get("name", "")}))
    folder = pj.assets_dir(avatar_id)
    kept = []
    for asset in doc["assets"]:
        name = PurePosixPath(str(asset["file"])).name
        if name not in members or Path(name).suffix.lower() not in pj.ASSET_SUFFIXES:
            continue
        (folder / name).write_bytes(archive.read(members[name]))
        kept.append({**asset, "file": name})
    doc["assets"] = kept
    pj.save(avatar_id, doc, snapshot=True)
    return avatar_id, doc, bindings
