from typing import Dict

from app import features
from app.ui import i18n

_KEYS = ("live", "stopped", "reactions", "toggles", "sliders", "avatar", "sound", "chat", "controls", "sequence",
         "reaction", "toggle", "simple_hint", "awake", "tap_awake", "offline", "failed", "denied", "page", "mic", "fullscreen",
         "exit_fullscreen", "avatar_live")


def panel_strings() -> Dict[str, str]:
    keys = _KEYS + ("no_params",) if features.STUDIO else _KEYS
    return {key: i18n.t(f"panel.{key}") for key in keys}


def panel_denied() -> str:
    text = panel_strings()["denied"]
    return (
        "<!doctype html><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<body style='background:#0D0E12;color:#E8EAF0;font:16px system-ui;display:grid;place-items:center;"
        f"height:100vh;margin:0;padding:24px;text-align:center'><p>{text}</p></body>"
    )
