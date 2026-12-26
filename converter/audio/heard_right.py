"""How well Whisper hears every language, in the tests of OpenAI itself. No window code in here."""

# How many of 100 words were wrong in sentences that people read aloud (FLEURS), for tiny, base, small, medium, large-v2 and
# large-v3. The first five are from table D.2.4 of https://arxiv.org/abs/2212.04356, the last one from the figure in
# https://github.com/openai/whisper. That one is None for languages where the figure counts letters or signs.
_WRONG = {
    "af": (91.2, 81.5, 61.1, 44.9, 36.7, 32.4), "ar": (63.4, 48.8, 30.6, 20.4, 16.0, 9.6),
    "be": (94.0, 91.3, 75.1, 60.4, 45.4, 42.5), "bg": (81.0, 65.1, 37.3, 21.4, 14.6, 12.5),
    "ca": (42.8, 29.0, 16.2, 9.6, 7.3, 4.8), "cs": (82.8, 66.0, 37.6, 21.3, 13.3, 10.1),
    "cy": (101.3, 85.3, 59.3, 40.8, 33.0, 28.6), "da": (82.0, 57.6, 32.8, 19.5, 13.8, 12.0),
    "de": (27.8, 17.9, 10.2, 6.5, 4.5, 4.9), "el": (67.4, 53.5, 30.8, 19.0, 12.5, 10.9),
    "en": (12.4, 8.9, 6.1, 4.4, 4.2, 4.1), "es": (15.9, 9.9, 5.6, 3.6, 3.0, 2.8),
    "et": (94.8, 77.9, 51.3, 29.8, 21.9, 18.1), "fa": (101.8, 86.1, 55.8, 41.0, 32.9, 29.4),
    "fi": (59.5, 43.1, 24.0, 13.9, 9.7, 7.7), "fr": (41.4, 28.5, 15.0, 8.7, 8.3, 5.3),
    "gl": (54.8, 47.4, 30.2, 21.2, 15.4, 13.1), "he": (71.6, 61.7, 44.4, 33.1, 27.1, 26.1),
    "hi": (102.3, 101.1, 38.4, 26.8, 21.5, 17.0), "hr": (79.0, 59.1, 33.4, 19.3, 13.4, 10.8),
    "hu": (83.8, 65.0, 38.9, 24.3, 17.0, 12.9), "hy": (118.6, 126.3, 86.6, 60.1, 44.6, 42.2),
    "id": (51.7, 33.1, 16.3, 10.2, 7.1, 6.1), "is": (113.3, 95.5, 72.6, 49.9, 38.2, 30.4),
    "it": (29.8, 17.9, 9.8, 5.2, 4.0, 3.0), "ja": (37.0, 22.8, 12.0, 7.1, 5.3, None),
    "ko": (36.1, 27.8, 19.6, 16.4, 14.3, None), "lt": (98.5, 87.3, 65.6, 41.1, 28.1, 23.7),
    "lv": (91.6, 79.8, 53.2, 32.0, 23.1, 19.4), "mk": (73.3, 59.9, 36.9, 22.0, 16.5, 14.7),
    "ms": (51.2, 35.1, 18.9, 12.2, 8.7, 7.3), "nl": (49.0, 33.0, 16.4, 9.9, 6.7, 5.2),
    "no": (62.0, 44.0, 24.2, 12.9, 9.5, 7.8), "pl": (45.6, 30.8, 14.7, 8.0, 5.4, 4.6),
    "pt": (20.1, 13.0, 7.3, 5.0, 4.3, 4.1), "ro": (74.7, 56.0, 29.8, 20.0, 14.4, 8.2),
    "ru": (31.1, 20.5, 11.4, 7.2, 5.6, 5.0), "sk": (77.2, 60.6, 33.3, 17.3, 11.7, 9.2),
    "sl": (87.2, 74.6, 49.3, 31.9, 23.1, 18.3), "sr": (83.7, 64.3, 42.2, 44.9, 33.9, 11.6),
    "sv": (52.7, 37.4, 20.8, 11.2, 8.5, 7.6), "ta": (99.9, 58.7, 35.2, 23.1, 17.5, 18.3),
    "th": (58.8, 38.2, 21.9, 15.4, 11.5, None), "tr": (42.5, 27.5, 15.9, 10.4, 8.4, 6.7),
    "uk": (51.2, 37.7, 19.3, 11.6, 8.6, 6.4), "ur": (65.2, 52.0, 37.3, 28.2, 22.6, 20.6),
    "vi": (60.0, 40.5, 21.2, 12.7, 10.3, 8.6), "zh": (40.5, 34.1, 20.8, 12.1, 14.7, None)}
# The models for only English, in the same test.
_ONLY_ENGLISH = {"tiny": 10.0, "base": 7.1, "small": 5.3, "medium": 4.5}
# Parakeet in the same test, says NVIDIA at https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3. It knows no other languages.
_PARAKEET = {"bg": 12.6, "hr": 12.5, "cs": 11.0, "da": 18.4, "nl": 7.5, "en": 4.9, "et": 17.7, "fi": 13.2, "fr": 5.2, "de": 5.0,
             "el": 20.7, "hu": 15.7, "it": 3.0, "lv": 22.8, "lt": 20.4, "mt": 20.5, "pl": 7.3, "pt": 4.8, "ro": 12.4, "ru": 5.5,
             "sk": 8.8, "sl": 24.0, "es": 3.5, "sv": 15.1, "uk": 6.8}
_PLACES = {"tiny": 0, "base": 1, "small": 2, "medium": 3, "large-v3-turbo": 4, "large-v3": 5}
SIGNS = ("ja", "th", "zh")          # counted in letters or signs, because there are no spaces between the words


def wrong(size, language, only_english=False):
    """How many of 100 words were wrong for a size such as "small", or None if that is not known. OpenAI says that turbo
    hears about as well as large-v2, and gives no numbers of its own for it."""
    if size == "parakeet":
        return _PARAKEET.get(language)
    if only_english and language == "en" and size in _ONLY_ENGLISH:
        return _ONLY_ENGLISH[size]
    if size not in _PLACES or language not in _WRONG:
        return None
    known = _WRONG[language]
    return known[4] if known[_PLACES[size]] is None else known[_PLACES[size]]


def known(size, only_english=False):
    """{language: how many of 100 words were wrong} for all languages with a number."""
    return {language: share for language in dict.fromkeys((*_WRONG, *_PARAKEET))
            if (share := wrong(size, language, only_english)) is not None}


def knows(model, language):
    """Whether a model can hear this language at all. Whisper always tries."""
    return not model.is_parakeet or not language or language in _PARAKEET
