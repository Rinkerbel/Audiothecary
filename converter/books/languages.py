"""Finds the code for the language in a tag, such as deu for German, Deutsch or de-DE."""

import re

# ISO 639-2 code: the two-letter code, other three-letter codes, and the name in English and itself.
LANGUAGES = {
    "afr": "af afrikaans",
    "ara": "ar arabic العربية",
    "bel": "be belarusian беларуская",
    "ben": "bn bengali bangla বাংলা",
    "bul": "bg bulgarian български",
    "cat": "ca catalan català",
    "ces": "cs cze czech čeština",
    "cym": "cy wel welsh cymraeg",
    "dan": "da danish dansk",
    "deu": "de ger german deutsch",
    "ell": "el gre greek ελληνικά",
    "eng": "en english",
    "epo": "eo esperanto",
    "est": "et estonian eesti",
    "eus": "eu baq basque euskara",
    "fas": "fa per persian farsi فارسی",
    "fin": "fi finnish suomi",
    "fra": "fr fre french français",
    "gle": "ga irish gaeilge",
    "glg": "gl galician galego",
    "heb": "he hebrew עברית",
    "hin": "hi hindi हिन्दी",
    "hrv": "hr croatian hrvatski",
    "hun": "hu hungarian magyar",
    "hye": "hy arm armenian հայերեն",
    "ind": "id indonesian indonesia",
    "isl": "is ice icelandic íslenska",
    "ita": "it italian italiano",
    "jpn": "ja japanese 日本語",
    "kat": "ka geo georgian ქართული",
    "kor": "ko korean 한국어",
    "lat": "la latin latina",
    "lav": "lv latvian latviešu",
    "lit": "lt lithuanian lietuvių",
    "mkd": "mk mac macedonian македонски",
    "msa": "ms may malay melayu",
    "nld": "nl dut dutch nederlands flemish vlaams",
    "nor": "no nob nno nb nn norwegian norsk",
    "pol": "pl polish polski",
    "por": "pt portuguese português",
    "ron": "ro rum romanian română",
    "rus": "ru russian русский",
    "slk": "sk slo slovak slovenčina",
    "slv": "sl slovenian slovenščina",
    "spa": "es spanish español castilian castellano",
    "sqi": "sq alb albanian shqip",
    "srp": "sr serbian српски srpski",
    "swe": "sv swedish svenska",
    "tam": "ta tamil தமிழ்",
    "tha": "th thai ไทย",
    "tur": "tr turkish türkçe",
    "ukr": "uk ukrainian українська",
    "urd": "ur urdu اردو",
    "vie": "vi vietnamese",
    "zho": "zh chi cmn chinese mandarin 中文 汉语 漢語",
}
CODES = {name: code for code, names in LANGUAGES.items() for name in [code, *names.split()]}


def in_words(text):
    """The name of the language if this is only its code, such as English for eng and English (US) for en-US."""
    match = re.fullmatch(r"([a-z]{2,3})(?:[-_]([a-z]{2}))?", text.strip(), re.IGNORECASE)
    if not match or not (code := CODES.get(match[1].casefold())):
        return text
    name = next(name for name in LANGUAGES[code].split() if len(name) > 3).title()     # behind the other codes
    return f"{name} ({match[2].upper()})" if match[2] else name


def language_code(text):
    """The code for the first language in this text, or nothing if it is not known."""
    text = text.casefold().strip()
    first = re.split(r"[,;/\\|]", text)[0].strip()
    # For "English (US)" and "en-US", the first word says it.
    for name in (first, re.split(r"[\s(_-]", first)[0]):
        if name in CODES:
            return CODES[name]
    return ""
