from app.i18n import core
from app.i18n.core import (
    LANGUAGE_NAMES,
    LANGUAGES,
    TRANSLATIONS as _TRANSLATIONS,
    detect_system_language,
    english,
    get_language,
    init_language,
    t,
    use_system_language,
)

_QT_FILES = {"pt": "pt_BR", "zh": "zh_CN"}
_qt_translator = None
_qt_language = None


def set_language(lang: str) -> None:
    core.set_language(lang)
    sync_qt_translator()


def sync_qt_translator() -> None:
    global _qt_translator, _qt_language
    from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

    app = QCoreApplication.instance()
    lang = get_language()
    if app is None or lang == _qt_language:
        return
    if _qt_translator is not None:
        app.removeTranslator(_qt_translator)
        _qt_translator = None
    _qt_language = lang
    if lang == "en":
        return
    translator = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(f"qtbase_{_QT_FILES.get(lang, lang)}", folder):
        app.installTranslator(translator)
        _qt_translator = translator
