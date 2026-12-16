"""Interface language (French or English).

The application is written in French; English comes from the catalogue in
``i18n_en.py``. :func:`tr` translates a fixed text, and also a message built by the
engine from a template such as ``"Erreur système : {}"``: the template is recognised,
its variable parts are kept (and translated in turn when they are messages too).
Anything unknown is shown as it is, so a missing entry never breaks the interface.
"""

from __future__ import annotations

import contextlib
import locale
import os
import re
from functools import lru_cache

from trieur.i18n_en import EN

LANGUAGES: dict[str, str] = {"fr": "Français", "en": "English"}

_language = "fr"


def default_language() -> str:
    """French when the system language is French, else English."""
    candidates = [os.environ.get("TRIEUR_LANG", "")]
    if os.name == "nt":
        try:
            import ctypes

            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()  # type: ignore[attr-defined]
            candidates.append("fr" if (lcid & 0x3FF) == 0x0C else "en")
        except (AttributeError, OSError):
            pass
    with contextlib.suppress(ValueError):
        candidates.append(locale.getlocale()[0] or "")
    candidates.append(os.environ.get("LANG", ""))
    for c in candidates:
        if c:
            return "fr" if c.lower().startswith("fr") else "en"
    return "en"


def set_language(lang: str) -> None:
    global _language
    _language = lang if lang in LANGUAGES else "fr"


def language() -> str:
    return _language


@lru_cache(maxsize=1)
def _templates() -> list[tuple[re.Pattern[str], str]]:
    out = []
    for fr, en in EN.items():
        if "{}" in fr:
            parts = [re.escape(p) for p in fr.split("{}")]
            out.append((re.compile("^" + "(.*?)".join(parts) + "$", re.DOTALL), en))
    out.sort(key=lambda t: -len(t[0].pattern))  # most specific first
    return out


def _translate(text: str, depth: int = 0) -> str:
    hit = EN.get(text)
    if hit is not None:
        return hit
    if depth > 3 or not text.strip():
        return text
    for pattern, en in _templates():
        m = pattern.match(text)
        if m:
            return _fill(en, [_translate(g, depth + 1) for g in m.groups()])
    for sep in ("\n", "; ", " — "):
        if sep in text:
            return sep.join(_translate(p, depth + 1) for p in text.split(sep))
    return text


def _fill(template: str, args: list[str]) -> str:
    out = template
    for a in args:
        out = out.replace("{}", a.replace("{}", "{\x01}"), 1)
    return out.replace("{\x01}", "{}")


def tr(text: str) -> str:
    """Text in the interface language (French source text as key)."""
    if _language == "fr" or not text:
        return text
    return _translate(text)
