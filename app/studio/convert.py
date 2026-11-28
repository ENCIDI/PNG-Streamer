"""Building projects: from a simple profile ("Classic" template) and the extra
templates layered on top of it."""
import copy
from typing import Any, Dict, List, Optional

from app.modules import logic_manager as lm
from app.studio import project as pj

VOLUME_SCALE = 10.0  # driven clips map volume 0..1 onto 0..1000 ms


def _volume_param() -> List[Dict[str, Any]]:
    return [
        {"id": "volume", "name": "volume", "type": "number", "source": "mic.volume", "min": 0, "max": 1},
        {"id": "voice_start", "name": "voice_start", "type": "trigger", "source": "mic.start"},
    ]


def suggested_bindings(profile: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Bindings that make a scene built from `profile` behave like the profile:
    a phrase starts at the second frame's threshold, blinks keep their timing."""
    frames = lm.sorted_frames(profile)
    threshold = float(frames[1]["volume-level"]) / 100.0 if len(frames) > 1 else 0.1
    result: Dict[str, Dict[str, Any]] = {"voice_start": {"threshold": threshold}}
    min_ms, max_ms, _ = lm.blink_settings(profile)
    if min_ms and max_ms:
        result["blink"] = {"blink": {"min_ms": min_ms, "max_ms": max_ms}}
    return result


def build_classic(profile: Dict[str, Any], asset_for: Dict[str, Dict[str, Any]], name: str) -> Dict[str, Any]:
    """Same behaviour as the simple profile: frames by volume, blink frames, shake."""
    frames = lm.sorted_frames(profile)
    blink_images = {b.get("id"): b.get("path-to-image") for b in profile.get("blink-images", []) if isinstance(b, dict)}
    first = asset_for.get(frames[0]["path-to-image"]) if frames else None
    width = max((a["w"] for a in asset_for.values()), default=1000)
    height = max((a["h"] for a in asset_for.values()), default=1000)
    node = {
        "id": "avatar",
        "name": "avatar",
        "sprite": first["id"] if first else None,
        "pivot": [first["w"] / 2 if first else 0, first["h"] if first else 0],
        "x": width / 2,
        "y": height,
    }
    voice_keys, shake_keys, blink_keys = [], [], []
    for frame in frames:
        asset = asset_for.get(frame["path-to-image"])
        if asset is None:
            continue
        t = float(frame.get("volume-level", 0)) * VOLUME_SCALE
        voice_keys.append({"t": t, "v": asset["id"], "ease": "hold"})
        shake_keys.append({"t": t, "v": float(frame.get("shake-level", 0)) * height / 600.0, "ease": "hold"})
        blink_asset = asset_for.get(blink_images.get(frame.get("id")) or "") or asset
        blink_keys.append({"t": t, "v": blink_asset["id"], "ease": "hold"})
    params = _volume_param()
    clips = [
        {
            "id": "voice",
            "name": "voice",
            "duration": 1000,
            "loop": "once",
            "driver": "volume",
            "tracks": [
                {"node": "avatar", "prop": "sprite", "keys": voice_keys},
                {"node": "avatar", "prop": "shake", "keys": shake_keys},
            ],
        }
    ]
    machines = [
        {
            "id": "voice_layer",
            "name": "voice",
            "entry": "talk",
            "states": [{"id": "talk", "name": "talk", "kind": "clip", "clip": "voice", "pos": [80, 60]}],
        }
    ]
    min_ms, max_ms, duration_ms = lm.blink_settings(profile)
    if min_ms and max_ms and duration_ms and blink_images:
        params.append(
            {"id": "blink", "name": "blink", "type": "trigger", "source": "blink"}
        )
        clips.append(
            {
                "id": "voice_blink",
                "name": "voice (blink)",
                "duration": 1000,
                "loop": "once",
                "driver": "volume",
                "tracks": [{"node": "avatar", "prop": "sprite", "keys": blink_keys}],
            }
        )
        machines.append(
            {
                "id": "blink_layer",
                "name": "blink",
                "entry": "open",
                "states": [
                    {"id": "open", "name": "open", "kind": "empty", "pos": [80, 60]},
                    {"id": "closed", "name": "closed", "kind": "clip", "clip": "voice_blink", "pos": [320, 60]},
                ],
                "transitions": [
                    {"id": "to_closed", "from": "open", "to": "closed", "trigger": "blink", "duration": 0},
                    {
                        "id": "to_open",
                        "from": "closed",
                        "to": "open",
                        "exit": {"mode": "time", "time": duration_ms},
                        "duration": 0,
                    },
                ],
            }
        )
    return pj.normalize(
        {
            "name": name,
            "canvas": {"w": width, "h": height},
            "assets": list({a["id"]: a for a in asset_for.values()}.values()),
            "nodes": [node],
            "params": params,
            "clips": clips,
            "machines": machines,
        }
    )


def add_bounce(doc: Dict[str, Any], node_id: str = "avatar") -> Dict[str, Any]:
    """"Bouncy" template: a hop with squash and stretch on every phrase, idle breathing."""
    doc = copy.deepcopy(doc)
    node = pj.find(doc["nodes"], node_id)
    if node is None:
        return doc
    if not pj.find(doc["params"], "voice_start"):
        doc["params"].append({"id": "voice_start", "name": "voice_start", "type": "trigger", "source": "mic.start"})
    height = doc["canvas"]["h"]
    hop = round(height * 0.05)
    doc["clips"] += [
        {
            "id": "hop",
            "name": "hop",
            "duration": 380,
            "loop": "once",
            "tracks": [
                {"node": node_id, "prop": "y", "keys": [
                    {"t": 0, "v": node["y"], "ease": "outQuint"},
                    {"t": 160, "v": node["y"] - hop, "ease": "inCubic"},
                    {"t": 300, "v": node["y"], "ease": "outBack"},
                    {"t": 380, "v": node["y"]},
                ]},
                {"node": node_id, "prop": "scale_y", "keys": [
                    {"t": 0, "v": 1.0, "ease": "outCubic"},
                    {"t": 120, "v": 1.08, "ease": "inOutSine"},
                    {"t": 300, "v": 0.93, "ease": "outBack"},
                    {"t": 380, "v": 1.0},
                ]},
                {"node": node_id, "prop": "scale_x", "keys": [
                    {"t": 0, "v": 1.0, "ease": "outCubic"},
                    {"t": 120, "v": 0.95, "ease": "inOutSine"},
                    {"t": 300, "v": 1.05, "ease": "outBack"},
                    {"t": 380, "v": 1.0},
                ]},
            ],
            "markers": [],
        },
        {"id": "still", "name": "still", "duration": 1000, "loop": "loop", "tracks": [], "markers": []},
    ]
    doc["machines"].append(
        {
            "id": "motion_layer",
            "name": "motion",
            "mode": "override",
            "entry": "rest",
            "states": [
                {"id": "rest", "name": "rest", "kind": "empty", "pos": [80, 60]},
                {"id": "hop_state", "name": "hop", "kind": "clip", "clip": "hop", "pos": [320, 60]},
            ],
            "transitions": [
                {"id": "start_hop", "from": "*", "to": "hop_state", "trigger": "voice_start", "duration": 0},
                {"id": "end_hop", "from": "hop_state", "to": "rest", "exit": {"mode": "end"}, "duration": 80},
            ],
        }
    )
    doc["modifiers"].append(
        {"id": "breathing", "node": node_id, "type": "wave", "prop": "scale_y", "amplitude": 0.012, "period_ms": 3600}
    )
    return pj.normalize(doc)


TEMPLATES = ("classic", "bouncy")


def create_from_simple(profile: Dict[str, Any], template: str = "classic", name: Optional[str] = None) -> str:
    """Create a project from a simple profile's images; returns the avatar id."""
    avatar_id = pj.create(pj.normalize({"name": name or profile.get("name", "")}))
    doc = pj.load(avatar_id) or pj.normalize({})
    asset_for: Dict[str, Dict[str, Any]] = {}
    for image in lm.referenced_images(profile):
        source = lm.resolve_image_path(image)
        if source is not None:
            asset_for[image] = pj.add_asset(avatar_id, doc, source)
    doc = build_classic(profile, asset_for, name or profile.get("name", ""))
    if template == "bouncy":
        doc = add_bounce(doc)
    pj.save(avatar_id, humanize(doc), snapshot=True)
    return avatar_id


# Templates and the ORA auto-rig build items with short English ids; these
# are the names people see (in the interface language). Ids stay as they are,
# so the API (/api/param/voice_start) and profile bindings keep working.
_HUMAN_NAMES = {
    "ru": {
        "params": {"volume": "Громкость", "voice_start": "Начало фразы", "blink": "Моргание"},
        "clips": {"voice": "Голос", "voice (blink)": "Голос — глаза закрыты", "hop": "Прыжок", "still": "Покой",
                  "mouth": "Рот", "eyes open": "Глаза открыты", "eyes closed": "Глаза закрыты"},
        "machines": {"voice": "Голос", "blink": "Моргание", "motion": "Движение", "mouth": "Рот", "eyes": "Глаза"},
        "states": {"talk": "Говорит", "open": "Открыты", "closed": "Закрыты", "rest": "Покой", "hop": "Прыжок"},
        "nodes": {"avatar": "Аватар"},
    },
    "en": {
        "params": {"volume": "Volume", "voice_start": "Phrase start", "blink": "Blink"},
        "clips": {"voice": "Voice", "voice (blink)": "Voice — eyes closed", "hop": "Hop", "still": "Still",
                  "mouth": "Mouth", "eyes open": "Eyes open", "eyes closed": "Eyes closed"},
        "machines": {"voice": "Voice", "blink": "Blink", "motion": "Motion", "mouth": "Mouth", "eyes": "Eyes"},
        "states": {"talk": "Talking", "open": "Open", "closed": "Closed", "rest": "Rest", "hop": "Hop"},
        "nodes": {"avatar": "Avatar"},
    },
}


def humanize(doc: Dict[str, Any], language: Optional[str] = None) -> Dict[str, Any]:
    """Readable names for the template parts of a scene (only where the name is
    still the technical default, so names the user typed are kept)."""
    if language is None:
        try:
            from app.ui import i18n

            language = i18n.get_language()
        except Exception:
            language = "en"
    names = _HUMAN_NAMES.get(language, _HUMAN_NAMES["en"])
    doc = copy.deepcopy(doc)
    for kind in ("params", "clips", "machines", "nodes"):
        for item in doc.get(kind, []):
            item["name"] = names[kind].get(item.get("name") or item["id"], item.get("name"))
    for machine in doc.get("machines", []):
        for state in machine.get("states", []):
            state["name"] = names["states"].get(state.get("name") or state["id"], state.get("name"))
    return doc
