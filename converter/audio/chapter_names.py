"""Changes many chapter names at once, and shows what the Voice player makes of a name. No window code in here."""

import re

_ROMAN = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
          (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]
_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_SMALL = {"a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "nor", "of", "on", "or", "the",
          "to", "with"}


def roman(number):
    text = ""
    for value, letters in _ROMAN:
        text += letters * (number // value)
        number %= value
    return text


def words(number):
    """Up to 999, which is more than the chapters of any book. Beyond that it stays a number."""
    if number < 20:
        return _ONES[number].capitalize()
    if number < 100:
        tens, ones = divmod(number, 10)
        return _TENS[tens - 2].capitalize() + (f"-{_ONES[ones]}" if ones else "")
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        return f"{_ONES[hundreds].capitalize()} hundred" + (f" {words(rest).lower()}" if rest else "")
    return str(number)


NUMBERS = {"1, 2, 3": str, "01, 02, 03": lambda n: f"{n:02}", "One, Two, Three": words, "I, II, III": roman}


def number_all(names, pattern, first=1, style="1, 2, 3"):
    """{n} in the pattern is the number and {title} the name so far."""
    write = NUMBERS[style]
    found = []
    for number, name in enumerate(names, first):
        text = re.sub(r"\{(n|title)\}", lambda m: write(number) if m[1] == "n" else name, pattern)
        # Without a title, what would have been before it is not needed either.
        found.append(re.sub(r"[\s:.,–—-]+$", "", text) if not name else text)
    return found


def replace_text(names, old, new, match_case=False, pattern=False):
    """Raises re.error if the pattern cannot be used."""
    if not old:
        return list(names)
    search = re.compile(old if pattern else re.escape(old), 0 if match_case else re.IGNORECASE)
    if pattern:
        return [search.sub(new, name) for name in names]
    return [search.sub(lambda _: new, name) for name in names]


def _title_case(name):
    parts = re.split(r"(\s+)", name)
    places = [n for n, part in enumerate(parts) if part.strip()]
    for n in places:
        part, bare = parts[n], re.sub(r"\W", "", parts[n]).casefold()
        first = n in (places[0], places[-1]) or re.search(r"[:.!?–—-]$", parts[n - 2])
        if re.fullmatch(r"(?i)(?=\w)(?:X[CL]|L?X{0,3})(?:I[XV]|V?I{0,3})\W*", part) and (
                len(bare) > 1 or part[0] in "IVXL"):
            parts[n] = part.upper()         # a Roman number
            continue
        if bare in _SMALL and not first:
            parts[n] = part.lower()
        else:
            parts[n] = re.sub(r"[^\W\d_]", lambda m: m[0].upper(), part.lower(), count=1)
    return "".join(parts)


def _sentence_case(name):
    return re.sub(r"[^\W\d_]", lambda m: m[0].upper(), name.lower(), count=1)


CASES = {"Title Case": _title_case, "Sentence case": _sentence_case, "UPPER CASE": str.upper,
         "lower case": str.lower}


def change_case(names, case):
    return [CASES[case](name) for name in names]


def cut(names, count, at_end=False):
    """Without so many characters at the start or the end."""
    return [(name[:max(0, len(name) - count)] if at_end else name[count:]) for name in names]


def move(names, step):
    """Every name goes so many chapters down, or up. Those that fall off the end are lost."""
    if step >= 0:
        return ([""] * step + list(names))[:len(names)]
    return list(names[-step:]) + [""] * min(-step, len(names))


# ---------------------------------------------------------------- what Voice shows

# The same rules as in ChapterName.kt of Voice, as of December 2026.
_ENDINGS = re.compile(r"\.(mp3|m4a|m4b|aac|ogg|oga|opus|flac|wav|wma|mka|mp4)$", re.IGNORECASE)
_WORDS = ("chapter|track|part|disc|cd|kapitel|teil|chapitre|partie|capitulo|capítulo|capitolo|parte|"
          "hoofdstuk|rozdział|kapitola|bölüm|глава|часть|розділ")
_GENERIC = re.compile(rf"(?:(?:{_WORDS})[\s._:#-]*(\d*)|(\d+)[\s._:-]*(?:{_WORDS}))", re.IGNORECASE)
_TRACK = re.compile(r"(?:0+(\d+)[\s._:)\]-]+(?![\s._:)\]-])|(\d+)(?:_+|\s*[:)\]-]+\s+))(?!\d)")


def _number(match):
    return next((int(group) for group in match.groups() if group), None)


def in_voice(name, number, count):
    """The name that Voice shows for a chapter, or an empty text if it only shows the number."""
    if count <= 1:
        return ""
    name = _ENDINGS.sub("", name.strip()).strip()
    if not any(c.isalpha() for c in name):
        return ""
    track = _TRACK.match(name)
    if track and _number(track) == number:
        name = name[track.end():]
    generic = _GENERIC.fullmatch(name)
    if not generic or _number(generic) not in (None, number):
        return name
    return ""
