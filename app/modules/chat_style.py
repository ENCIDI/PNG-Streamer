"""How the Twitch chat overlay looks, read from the settings in one place: the OBS
page (chat.html), its live style updates and the preview in the app all use
style() so they can never disagree."""
import re
from typing import Any, Dict

FONTS = ("Inter", "Segoe UI", "Arial", "Verdana", "Trebuchet MS", "Georgia", "Comic Sans MS", "Consolas", "Impact")
DIRECTIONS = ("up", "down")          # newest at the bottom (the list grows up) / newest at the top
ALIGNS = ("left", "right")
ANIMATIONS = ("slide", "fade", "none")

DEFAULTS: Dict[str, Any] = {
    "chat-max": 12,
    "chat-fade-seconds": 45,
    "chat-font-size": 20,
    "chat-font-family": "Inter",
    "chat-text-color": "#FFFFFF",
    "chat-bg-color": "#0D0E12",
    "chat-bg-opacity": 72,
    "chat-radius": 12,
    "chat-shadow": True,
    "chat-name-colors": True,
    "chat-emote-size": 150,
    "chat-direction": "up",
    "chat-align": "left",
    "chat-full-width": False,
    "chat-animation": "slide",
}
# The look, without what decides which messages are shown: "Reset" puts these back.
APPEARANCE_KEYS = tuple(k for k in DEFAULTS if k not in ("chat-max", "chat-fade-seconds"))

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _int(settings: Dict[str, Any], key: str, low: int, high: int) -> int:
    try:
        value = int(settings.get(key, DEFAULTS[key]))
    except (TypeError, ValueError):
        value = DEFAULTS[key]
    return max(low, min(high, value))


def _color(settings: Dict[str, Any], key: str) -> str:
    value = str(settings.get(key) or "")
    return value.upper() if _HEX.match(value) else DEFAULTS[key]


def _choice(settings: Dict[str, Any], key: str, options) -> str:
    value = settings.get(key)
    return value if value in options else DEFAULTS[key]


def _bool(settings: Dict[str, Any], key: str) -> bool:
    value = settings.get(key, DEFAULTS[key])
    return DEFAULTS[key] if value is None else bool(value)


def style(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Every overlay setting, checked and with its default when missing or broken."""
    family = str(settings.get("chat-font-family") or DEFAULTS["chat-font-family"]).strip()
    return {
        "max": _int(settings, "chat-max", 1, 50),
        "fade": _int(settings, "chat-fade-seconds", 0, 3600),
        "font": _int(settings, "chat-font-size", 10, 72),
        "family": family if family in FONTS else DEFAULTS["chat-font-family"],
        "text": _color(settings, "chat-text-color"),
        "bg_color": _color(settings, "chat-bg-color"),
        "bg": _int(settings, "chat-bg-opacity", 0, 100) / 100,
        "radius": _int(settings, "chat-radius", 0, 30),
        "shadow": _bool(settings, "chat-shadow"),
        "name_colors": _bool(settings, "chat-name-colors"),
        "emote": _int(settings, "chat-emote-size", 100, 300) / 100,
        "direction": _choice(settings, "chat-direction", DIRECTIONS),
        "align": _choice(settings, "chat-align", ALIGNS),
        "full_width": _bool(settings, "chat-full-width"),
        "animation": _choice(settings, "chat-animation", ANIMATIONS),
    }


def rgba(hex_color: str, alpha: float) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r}, {g}, {b}, {alpha:.2f})"


_LINK = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|ru|tv|gg|io|me|ly|be|co|xyz|app|link)\b(?:/\S*)?",
                   re.IGNORECASE)


def has_link(text: str) -> bool:
    return bool(_LINK.search(text or ""))
