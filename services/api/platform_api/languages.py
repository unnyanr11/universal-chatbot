"""Small deterministic language policy; no translation or detection service."""

import re
import unicodedata
from collections import Counter

LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "ar": "Arabic",
    "ur": "Urdu",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "it": "Italian",
    "ru": "Russian",
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
}
# A script can be shared by several languages. Do not guess when ambiguous.
SCRIPTS = {
    "DEVANAGARI": ("hi", "mr"),
    "BENGALI": ("bn",),
    "TAMIL": ("ta",),
    "TELUGU": ("te",),
    "ARABIC": ("ar", "ur"),
    "CYRILLIC": ("ru",),
    "HIRAGANA": ("ja",),
    "KATAKANA": ("ja",),
    "CJK": ("zh", "ja"),
    "HANGUL": ("ko",),
}
LATIN_MARKERS = {
    "en": {"what", "where", "when", "which", "how", "the", "does", "please", "your"},
    "es": {"qué", "cuándo", "dónde", "cuánto", "usted", "los", "las", "cómo", "puedo"},
    "fr": {"quelle", "quelles", "quand", "où", "combien", "vous", "est", "les", "merci"},
    "de": {"wann", "wo", "wie", "welche", "wieviel", "ist", "der", "die", "bitte"},
    "pt": {"qual", "quais", "quando", "onde", "quanto", "vocês", "obrigado", "não", "posso"},
    "it": {"quale", "quali", "quando", "dove", "quanto", "vorrei", "grazie", "sono", "posso"},
}


def configured_languages(values):
    result = list(
        dict.fromkeys(
            code
            for value in values
            if isinstance(value, str)
            if (code := value.strip().lower().split("-")[0]) in LANGUAGES
        )
    )
    return result[:10] or ["en"]


def choose_language(text, allowed):
    if len(allowed) == 1:
        return allowed[0]
    scripts = Counter()
    for char in text[:4000]:
        if not char.isalpha():
            continue
        name = unicodedata.name(char, "").split(" ", 1)[0]
        if name in SCRIPTS:
            scripts[name] += 1
    # Kana is strong evidence for Japanese even in a mostly Han sentence.
    if "ja" in allowed and scripts["HIRAGANA"] + scripts["KATAKANA"] >= 2:
        return "ja"
    if scripts:
        script, count = scripts.most_common(1)[0]
        options = [lang for lang in SCRIPTS[script] if lang in allowed]
        if count >= 2 and len(options) == 1:
            return options[0]
        if count >= 2 and options:
            return options[0]
    words = set(re.findall(r"[^\W\d_]+", text.casefold()))
    scores = sorted(
        ((len(words & LATIN_MARKERS.get(lang, set())), lang) for lang in allowed), reverse=True
    )
    if scores[0][0] >= 2 and scores[0][0] > scores[1][0]:
        return scores[0][1]
    return allowed[0]
