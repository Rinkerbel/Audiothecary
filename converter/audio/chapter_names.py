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


def number_all(names, pattern, first=1, style="1, 2, 3", keep=()):
    """{n} in the pattern is the number and {title} the name so far. Those at the places in keep stay as they are and do not
    count, such as an introduction."""
    write, number, found = NUMBERS[style], first - 1, []
    for place, name in enumerate(names):
        if place in keep:
            found.append(name)
            continue
        number += 1
        text = re.sub(r"\{(n|title)\}", lambda m, number=number, name=name: write(number) if m[1] == "n" else name, pattern)
        # Without a title, what would have been before it is not needed either.
        found.append(re.sub(r"[\s:.,–—-]+$", "", text) if not name else text)
    return found


def chapters_in(text):
    """The numbers in a text such as "3, 7-9". Raises Unusable if it is something else."""
    found = set()
    for part in filter(None, re.split(r"[,;\s]+", re.sub(r"\s*[-–]\s*", "-", text.strip()))):
        if not (match := re.fullmatch(r"([0-9]{1,5})(?:-([0-9]{1,5}))?", part)):
            raise Unusable(f"“{part}” is not a chapter to skip. Write their numbers like 3, 7-9.")
        found.update(range(int(match[1]), int(match[2] or match[1]) + 1))
    return found


def shift_numbers(names, by):
    """Adds to the first number in every name, for names that are one chapter off. It stays as wide as it was: 09 becomes 10,
    and 01 becomes 02. Below 0, it stays what it is."""
    def shifted(match):
        new = int(match[0]) + by
        return match[0] if new < 0 else str(new).zfill(len(match[0]) if match[0][0] == "0" else 0)
    return [re.sub(r"[0-9]+", shifted, name, count=1) for name in names] if by else list(names)


class Unusable(ValueError):
    """What was typed cannot be used, and why."""


_COUNTER = re.compile(r"\$\{([^{}]*)\}")
_GROUP = re.compile(r"\$\$|\$&|\\\\|\$\{([^{}]*)\}|[$\\]([0-9]{1,2})")


def _counter(options):
    """The numbers of a counter as in PowerRename: ${}, or with some of ${start=10,increment=5,padding=3}."""
    values = {"start": 1, "increment": 1, "padding": 0}
    for option in filter(None, re.split(r"[,\s]+", options)):
        name, _, value = option.partition("=")
        if name not in values or not re.fullmatch(r"-?[0-9]{1,6}", value) or name == "padding" and not 0 <= int(value) <= 20:
            raise Unusable(f"“{option}” does not belong in a counter. Write it like ${{start=1,increment=1,padding=2}}.")
        values[name] = int(value)
    return lambda count: f"{values['start'] + count * values['increment']:0{values['padding']}}"


def replace_text(names, old, new, match_case=False, pattern=False):
    """${} in new counts the names in which something is found. In a pattern, $1 or \\1 is what its first group found, and $0 or
    $& all that was found, as in other programs.
    Raises re.error or Unusable if something cannot be used."""
    if not old:
        return list(names)
    search = re.compile(old if pattern else re.escape(old), 0 if match_case else re.IGNORECASE)
    counters = {options: _counter(options) for options in _COUNTER.findall(new)}

    def group(match, digits):
        """$12 is group 1 and a 2 if there are not that many groups."""
        for length in range(len(digits), 0, -1):
            if int(digits[:length]) <= search.groups:
                return (match[int(digits[:length])] or "") + digits[length:]
        raise Unusable(f"There is no group {digits[0]}. A group is a part between ( and ). $0 is all that was found.")

    def written(match, count):
        if not pattern:
            return _COUNTER.sub(lambda part: counters[part[1]](count), new)
        return _GROUP.sub(lambda part: group(match, part[2]) if part[2] else counters[part[1]](count) if part[1] is not None
                          else match[0] if part[0] == "$&" else part[0][0], new)
    found, count = [], 0
    for name in names:
        changed, times = search.subn(lambda match, count=count: written(match, count), name)
        found.append(changed)
        count += times > 0
    return found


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


def heard_title(name):
    """The name of a chapter that was heard, in title case. Speech recognition writes capitals in one chapter and not in the
    next. Words with capitals inside, such as NASA and McCoy, stay as they are, unless all of the name is in capitals."""
    head, colon, title = name.partition(": ")
    if not colon:
        head, title = "", name
    old, new = re.split(r"(\s+)", title), re.split(r"(\s+)", _title_case(title))
    if not (title.isupper() and len(title.split()) > 1):
        new = [was if re.search(r"[^\W\d_].*[A-Z]", was) and was.upper() != now else now for was, now in zip(old, new)]
    return head + colon + "".join(new)


def _sentence_case(name):
    return re.sub(r"[^\W\d_]", lambda m: m[0].upper(), name.lower(), count=1)


CASES = {"Title Case": _title_case, "Sentence case": _sentence_case, "UPPER CASE": str.upper,
         "lower case": str.lower}


def change_case(names, case):
    """Names in one of CASES, or as they are."""
    return [CASES[case](name) if case in CASES else name for name in names]


def cut(names, start, end=0):
    """Without so many characters at the start and at the end."""
    return [name[start:max(start, len(name) - end)] for name in names]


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
