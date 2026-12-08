"""Explicit UI language selection, independent of operating system and data formats."""

from functools import lru_cache

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QSettings, QTranslator

LANGUAGES = {
    "en": "English",
    "zh_CN": "简体中文",
    "zh_TW": "繁體中文",
    "ru": "Русский",
    "ja": "日本語",
}
LANGUAGE_KEY = "ui/language"
_language = "en"
_translator: QTranslator | None = None


def current_language() -> str:
    return _language


def preferred_language(settings: QSettings) -> str:
    value = str(settings.value(LANGUAGE_KEY, "en"))
    return value if value in LANGUAGES else "en"


@lru_cache(maxsize=1)
def _catalog() -> dict[str, tuple[str, str, str, str]]:
    from jv_curve_analyzer.translations import about, application, box, measurements

    return {**application.MESSAGES, **about.MESSAGES, **measurements.MESSAGES, **box.MESSAGES}


def translate_for(language: str, source: str) -> str:
    if language == "en" or language not in LANGUAGES:
        return source
    values = _catalog().get(source)
    if values is None:
        return source
    return values[tuple(LANGUAGES).index(language) - 1]


def tr(source: str) -> str:
    return translate_for(_language, source)


def install_language(app: QCoreApplication, language: str) -> None:
    """Load the application catalog and Qt's matching standard button translations."""
    global _language, _translator
    if _translator is not None:
        app.removeTranslator(_translator)
        _translator = None
    _language = language if language in LANGUAGES else "en"
    if _language != "en":
        translator = QTranslator()
        if translator.load(
            f"qtbase_{_language}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        ) and app.installTranslator(translator):
            _translator = translator
