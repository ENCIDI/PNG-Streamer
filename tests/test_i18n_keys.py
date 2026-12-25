from pathlib import Path

from app import i18n

ROOT = Path(__file__).resolve().parent.parent
SUFFIXES = {".py", ".js", ".html", ".json", ".css"}

DYNAMIC_PREFIXES = (
    "avatar.mode",
    "bind.curve_",
    "bind.hint_",
    "chat_sample.",
    "chat_ui.status_",
    "choice.",
    "events.",
    "grid.kind_",
    "keys.button_",
    "keys.ease_",
    "layout.color_",
    "lesson.",
    "mesh.mode_",
    "node.",
    "output.anchor_",
    "panel.",
    "plugins.origin_",
    "plugins.status_",
    "port.",
    "prop.",
    "rewards.",
    "studio.blend_",
    "studio.exit_",
    "studio.kind_",
    "studio.loop_",
    "studio.mod_",
    "studio.mode_",
    "studio.page_",
    "studio.prop_",
    "studio.source_",
    "studio.spring_",
    "studio.type_",
    "tool.",
    "tour.",
    "tts.usage_",
    "undo.",
    "widgets.add_",
    "widgets.align_",
    "widgets.color_",
    "widgets.element_",
    "widgets.fit_",
    "widgets.loop_",
    "widgets.mode",
    "widgets.preset_",
    "widgets.prop_",
)


def source_text() -> str:
    parts = []
    for path in [*(ROOT / "app").rglob("*"), *(ROOT / "tests").rglob("*")]:
        if path.suffix not in SUFFIXES or not path.is_file():
            continue
        relative = path.relative_to(ROOT).parts
        if "i18n" in relative or "locales" in relative or "__pycache__" in relative:
            continue
        if path.name in ("test_i18n_keys.py", "language_check.py"):
            continue
        try:
            parts.append(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    return "\n".join(parts)


def test_every_english_key_is_referenced():
    text = source_text()
    unreferenced = [
        key for key in sorted(i18n.TRANSLATIONS["en"])
        if not key.startswith(DYNAMIC_PREFIXES)
        and f'"{key}"' not in text and f"'{key}'" not in text and f"t:{key}" not in text
    ]
    assert not unreferenced, unreferenced
