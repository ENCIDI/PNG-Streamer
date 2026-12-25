import locale
import os
import sys

from app import features
from app.i18n import base, events, live, modes, plugins, stream, tts, widgets
from app.modules import storage_manager as sm

_RUSSIAN_SPEAKING_COUNTRIES = {"RU", "BY", "KZ", "KG", "TJ"}

LANGUAGE_NAMES = {
    "en": "English", "ru": "Русский", "uk": "Українська", "es": "Español", "pt": "Português (Brasil)",
    "de": "Deutsch", "fr": "Français", "it": "Italiano", "pl": "Polski", "tr": "Türkçe",
    "ja": "日本語", "ko": "한국어", "zh": "简体中文",
}
LANGUAGES = ("ru", "en")

TRANSLATIONS = base.TRANSLATIONS

TRANSLATIONS["ru"].update(stream.RU)
TRANSLATIONS["en"].update(stream.EN)
TRANSLATIONS["ru"].update(live.RU)
TRANSLATIONS["en"].update(live.EN)
TRANSLATIONS["ru"].update(events.RU)
TRANSLATIONS["en"].update(events.EN)
TRANSLATIONS["ru"].update(tts.RU)
TRANSLATIONS["en"].update(tts.EN)
TRANSLATIONS["ru"].update(widgets.RU)
TRANSLATIONS["en"].update(widgets.EN)
TRANSLATIONS["ru"].update(modes.RU)
TRANSLATIONS["ru"].update(plugins.RU)
TRANSLATIONS["en"].update(modes.EN)
TRANSLATIONS["en"].update(plugins.EN)
if features.STUDIO:
    from app.i18n import studio

    TRANSLATIONS["ru"].update(studio.RU)
    TRANSLATIONS["en"].update(studio.EN)
for _obsolete in [k for k in TRANSLATIONS["ru"] if k.startswith(("animation.", "expressions.")) and k not in (
    "expressions.copy_command", "expressions.command_hint", "expressions.hotkey_placeholder", "expressions.command_copied",
)]:
    TRANSLATIONS["ru"].pop(_obsolete, None)
    TRANSLATIONS["en"].pop(_obsolete, None)


def _load_locales() -> None:
    import json

    from app import paths

    global LANGUAGES
    folders = [paths.RESOURCES_DIR / "assets" / "locales"]
    if features.STUDIO:
        folders.append(paths.RESOURCES_DIR / "studio" / "locales")
    loaded = []
    for code in LANGUAGE_NAMES:
        if code in ("ru", "en"):
            continue
        data = {}
        for folder in folders:
            try:
                part = json.loads((folder / f"{code}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(part, dict):
                data.update(part)
        if data:
            TRANSLATIONS[code] = {**TRANSLATIONS["en"], **{k: str(v) for k, v in data.items() if k in TRANSLATIONS["en"]}}
            loaded.append(code)
    LANGUAGES = tuple(code for code in LANGUAGE_NAMES if code in ("ru", "en") or code in loaded)


_load_locales()


def _detect_unix_locale_name() -> str:
    for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG", "LC_CTYPE"):
        value = os.environ.get(var, "")
        if not value:
            continue
        value = value.split(":")[0].strip()
        if value and value not in ("C", "POSIX"):
            return value
    return locale.getlocale()[0] or ""


def detect_system_language() -> str:
    lang_code = ""
    country_code = ""
    try:
        if sys.platform == "win32":
            import ctypes

            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            locale_name = locale.windows_locale.get(lcid, "")
        else:
            locale_name = _detect_unix_locale_name()
        if locale_name:
            parts = locale_name.replace("-", "_").split("_")
            lang_code = parts[0].lower()
            if len(parts) > 1:
                country_code = parts[1].upper()
    except Exception:
        pass

    if lang_code in LANGUAGES and lang_code != "ru":
        return lang_code
    if lang_code == "ru" or country_code in _RUSSIAN_SPEAKING_COUNTRIES:
        return "ru"
    return "en"


_current_language = None


def init_language() -> str:
    global _current_language
    settings = sm.load_settings().get("settings", {})
    saved = settings.get("language")
    if saved in TRANSLATIONS:
        _current_language = saved
    else:
        _current_language = detect_system_language()
        sm.update_settings({"language": _current_language})
    return _current_language


def use_system_language() -> None:
    """Pick the language without touching settings (used before storage exists)."""
    global _current_language
    _current_language = detect_system_language()


def get_language() -> str:
    if _current_language is None:
        return init_language()
    return _current_language


def set_language(lang: str) -> None:
    global _current_language
    _current_language = lang if lang in TRANSLATIONS else "en"
    sm.update_settings({"language": _current_language})


def english(key: str) -> str:
    return TRANSLATIONS["en"].get(key, key)


def t(key: str, /, **kwargs) -> str:
    table = TRANSLATIONS.get(get_language(), TRANSLATIONS["en"])
    template = table.get(key) or TRANSLATIONS["en"].get(key, key)
    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return TRANSLATIONS["en"].get(key, key).format(**kwargs)
    return template
