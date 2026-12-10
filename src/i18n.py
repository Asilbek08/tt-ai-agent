"""Tarjima (gettext), TTMediaBot dagi `Translator` kabi.

Matnlar kodda inglizcha yoziladi (msgid) va `locale/<til>/LC_MESSAGES/bot.mo`
dan tarjima qilinadi. Yangilash va kompilyatsiya: `python tools/locales.py`.

  tr("Playing {}")   — joriy tilga tarjima
  N_("Nothing is playing") — faqat belgilash (tarjima keyin, boshqa joyda)
"""
from __future__ import annotations

import gettext
import threading
from pathlib import Path

DOMAIN = "bot"
LOCALE_DIR = Path(__file__).resolve().parent.parent / "locale"

_lock = threading.Lock()
_cache: dict[str, gettext.NullTranslations] = {}
_language = "en"
_current: gettext.NullTranslations = gettext.NullTranslations()


def N_(message: str) -> str:
    """Tarjima uchun belgilaydi, lekin tarjima qilmaydi."""
    return message


def available() -> list[str]:
    langs = {"en"}
    if LOCALE_DIR.is_dir():
        for d in LOCALE_DIR.iterdir():
            if (d / "LC_MESSAGES" / f"{DOMAIN}.mo").is_file():
                langs.add(d.name)
    return sorted(langs)


def translation(language: str) -> gettext.NullTranslations:
    with _lock:
        t = _cache.get(language)
        if t is None:
            t = gettext.translation(DOMAIN, str(LOCALE_DIR), languages=[language],
                                    fallback=True)
            _cache[language] = t
        return t


def set_language(language: str) -> None:
    global _language, _current
    language = (language or "").strip()
    if language not in available():
        raise LookupError(language)
    _current = translation(language)
    _language = language


def get_language() -> str:
    return _language


def tr(message: str) -> str:
    return _current.gettext(message)


def tr_in(language: str, message: str) -> str:
    """Joriy tildan qat'i nazar berilgan tilga tarjima (masalan AI uchun)."""
    return translation(language).gettext(message)
