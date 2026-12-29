"""Changes many chapter names at once. No window code in here."""

import re
from dataclasses import dataclass
from functools import lru_cache

from converter.audio import chapter_words

from converter.audio import chapter_words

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


# ---- the numbers that are in the names already

# Chapter 4.5, Chapter 3-4 and Chapter 3 & 4 have more than one number, which cannot be written in another way together.
_MORE = re.compile(r"[.,\-–/]\d|\s*[–&/+-]\s*\d{1,3}\s*(?:[.:,]|$)")
_SENTENCE = re.compile(r"\s+[^\W\d_A-Z]*[a-z]")         # "Chapter one of my life" is a title, "Chapter One of my life" is not
_LETTERS = {"L": 50, "C": 100}      # which can also come after K and B
_BARE = re.compile(r"\s*$|\s*[.:)](?!\d)|\s+[–—-]\s")    # what follows a number without the word


@dataclass(frozen=True)
class _Number:
    start: int
    end: int
    value: int
    beside: str         # what decides whether it is in capitals
    code: str           # the language for a number in words, or empty if there are none

    def written(self, style):
        """None if it cannot be written like that."""
        if style != "One, Two, Three":
            # A Roman number above 399 could not be read again, so there would be no way back.
            return None if style == "I, II, III" and (not self.code or self.value > 399) else NUMBERS[style](self.value)
        if not self.code:
            return None
        text = words(self.value) if self.code == "en" else chapter_words.in_words(self.value, self.code) or str(self.value)
        text = text[0].upper() + text[1:]
        beside = re.sub(r"[\W\d_]", "", self.beside)
        return text.upper() if len(beside) > 1 and beside.isupper() else text


@lru_cache(8)
def _counted(kind, code, version):
    return chapter_words.Counted(kind, chapter_words.in_order(code))


@lru_cache(8)
def _alone(code, version):
    return chapter_words.numbers_alone(code)


def _language(word, kind, code):
    """The one that has this word, first that of the book. Empty if its numbers cannot be written in words."""
    there, word = chapter_words.languages(), chapter_words.folded(word)
    found = next((one for one in chapter_words.in_order(code) if word in map(chapter_words.folded, there[one].has(kind))), "")
    return found if chapter_words.in_words(1, found) else ""


def _after_word(name, kind, code):
    """The number after the word for a chapter or a part, or None."""
    parts, words_of_kind = (_counted(one, code, chapter_words.version) for one in ("part", kind))
    letters = [chapter_words.Said(match.start(), letter.end(), match[0], _LETTERS[letter[1]], place=letter.span(1))
               for match in words_of_kind.word.finditer(name) if (letter := re.compile(r"\s+([LC])(?!\w)").match(name, match.end()))]
    for said in [*words_of_kind.all(name), *letters]:
        before, rest = name[:said.start].strip(), name[said.end:]
        if before and before[-1] not in ".:,;–—-|)" and not ((part := parts.at_start(name)) and part.end >= len(before)):
            continue
        if not said.place or not said.template and _MORE.match(rest):
            continue
        start, end = said.place
        if name[start].islower() and not said.template and _SENTENCE.match(rest):
            continue
        return _Number(start, end, said.number, said.name, "" if said.template else _language(said.name, kind, code))
    return None


def _bare(name, code):
    """The number that a name begins with, or that is all of it."""
    if match := re.match(r"\d{1,3}(?!\w)", name):
        value, end = int(match[0]), match.end()
    elif (match := re.match(r"[IVXLC]{1,15}(?!\w)", name)) and (value := _LETTERS.get(match[0]) or chapter_words.roman(match[0])):
        end = match.end()
    elif read := chapter_words.number_at(name, 0, _alone(code, chapter_words.version)):
        value, end = read
    else:
        return None
    if not value or not _BARE.match(name, end) or _MORE.match(name, end):
        return None
    return _Number(0, end, value, name[end:], code if chapter_words.in_words(1, code) else "en")


def _read(names, read):
    """{place: _Number} of what read() finds in the names. L is only 50 if there is also a 49 or a 51."""
    found = {place: number for place, name in enumerate(names) if (number := read(name))}
    values = {number.value for number in found.values()}
    return {place: number for place, number in found.items() if names[place][number.start:number.end] not in _LETTERS
            or values & {number.value - 1, number.value + 1}}


def _numbers(names, code):
    """{place: _Number} of the names with the number of a chapter."""
    found = _read(names, lambda name: _after_word(name, "chapter", code))
    # Without the word, one number can also be a title, such as Seven. Several that count up are those of chapters.
    bare, last = {}, 0
    others = ["" if place in found else name for place, name in enumerate(names)]
    for place, number in _read(others, lambda name: _bare(name, code)).items():
        if number.value != 1 and number.value <= last:
            bare = {}
            break
        bare[place], last = number, number.value
    if len(bare) > 1:
        found |= bare
    # Part II can stay as it is above Chapter 3, but not if the book only has parts.
    return found or _read(names, lambda name: _after_word(name, "part", code))


def write_numbers(names, style, code="", only=None):
    """The names with the numbers of their chapters in one of NUMBERS. Everything else in them stays, and so do names without such a
    number. code is the language of the book, for those in words. only has the places that can change, if that is not all."""
    names = list(names)
    for place, number in _numbers(names, code).items():
        if (only is None or place in only) and (text := number.written(style)):
            names[place] = names[place][:number.start] + text + names[place][number.end:]
    return names


def number_style(names, code="", only=None):
    """The one of NUMBERS that these numbers of the chapters are written in, an empty text if there are several, and None if there
    are no numbers. From 10 on, 1, 2, 3 and 01, 02, 03 are the same. code and only are as in write_numbers()."""
    found = {place: number for place, number in _numbers(names, code).items() if only is None or place in only}
    if not found:
        return None
    return next((style for style in NUMBERS if all((number.written(style) or "").casefold()
                 == names[place][number.start:number.end].casefold() for place, number in found.items())), "")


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


_HEADING = re.compile(r"(\d{1,3})\s*[.):]\s+(?=\S)")


def same_numbers(names):
    """Names from elsewhere with their numbers written as listening writes them: Chapter Three - The Storm, CHAPTER III. The Storm
    and 03. The Storm all become Chapter 3: The Storm. A number without the word only counts if several follow each other."""
    chapters = chapter_words.Counted("chapter", chapter_words.in_order())
    counts = [int(match[1]) for name in names if (match := _HEADING.match(name))]
    counted = len(counts) > 2 and counts == list(range(counts[0], counts[0] + len(counts)))
    found = []
    for name in names:
        if counted and (match := _HEADING.match(name)):
            name = f"Chapter {name}"
        said = chapters.at_start(name)
        rest = name[said.end:] if said else ""
        # Chapter 4.5 and Chapter 3-4 have another number than was read, and "Chapter one of my life" is a title.
        if said and not re.match(r"[.,\-–]\d|\s*[–-]\s*\d|\s+[^\W\d_A-Z]*[a-z]", rest):
            title = re.sub(r"^[\s:：.,)|–—-]+", "", rest)
            name = said.written() + (f": {title}" if title else "")
        found.append(name)
    return found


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
