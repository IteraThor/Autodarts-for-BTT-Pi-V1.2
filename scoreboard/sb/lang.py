"""Screen language. Every text on screen passes through tr(); English is the source.

German is a placeholder for now: DE is still empty, so Deutsch shows the English texts until the
translations are filled in here, as "English text": "Deutscher Text"."""
from typing import Dict

LANGUAGES = {"en": "English", "de": "Deutsch"}

DE: Dict[str, str] = {
    # TODO: German translations, e.g. "New match": "...",
}

_TABLES = {"de": DE}
current = "en"


def set_language(code: str) -> None:
    global current
    current = code if code in LANGUAGES else "en"


def tr(s: str) -> str:
    if current == "en" or not s:
        return s
    return _TABLES.get(current, {}).get(s, s)
