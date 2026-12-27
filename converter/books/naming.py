"""Makes the names of folders and files from the tags of a book, such as {author} / {series} {part} - {title}.

No window code in here. The other way round, from names to tags, is in name_parser.py.
"""

import re
import sys
from pathlib import Path

from converter.books import name_parser

# The name in {…}, and what it is called in a list. They mean the same as in name_parser.py.
PLACES = {"author": "Author", "series": "Series", "part": "Part", "title": "Title", "year": "Year",
          "narrator": "Narrator", "genre": "Genre", "publisher": "Publisher", "asin": "ASIN", "isbn": "ISBN"}
# Without a series, the first one only leaves the title.
# A part gets zeros in front of it, so that names sort well: as many as its series needs, or as many as a part of one digit
# gets here. Part 10 is as long as 01, so it has one less.
_PART = re.compile(r"part:\d", re.ASCII)
PARTS = "{part:0} gives 1, {part:1} gives 01, {part:2} gives 001"
FILE_NAMES = ["{series} {part} - {title}", "{title}", "{author} - {title}", "{author} - {series} {part} - {title}",
              "{part} - {title}"]
# For the output folder. A book without a series or a part gets nothing for it, so its folder is right below the author.
FOLDERS = {"A folder for each book": "{author}/{series}/{part} - {title}",
           "A folder for each series": "{author}/{series}", "A folder for each author": "{author}"}
UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_PLACE = re.compile(r"\{(\w+(?::[^{}]*)?)\}")       # the second part is only for {part:1}
_NUMBER = re.compile(r"0*([0-9]+)([.,][0-9]+)?")
_DEVICE = re.compile(r"(con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3])\s*(\..*)?", re.IGNORECASE)
_MOST, _LEAST, _BYTES = 80, 20, 200     # letters in a level, where making it shorter ends, and what Linux can hold
_LONGEST = 259                          # letters in a whole path that every program in Windows can open
_ROOM = len(" (converting) (99).chapters.part")     # what the app itself puts behind a name for a while

# While a level is put together, each value is one letter that nobody writes, so that nothing in a value is taken for
# a bracket or dash of the pattern.
_EMPTY, _FIRST = "\ue000", 0xE001
_VALUE = re.compile("[\ue001-\uf8ff]")
_GROUP = re.compile(r"[(\[{]([^()\[\]{}]*)[)\]}]")
_BETWEEN = re.compile(r"(\s*[-\u2013\u2014,;:_|+&]\s*)")
_NOTHING = re.compile(rf"(?:\b{name_parser._WORD}[\s._#]*|#\s*)?{_EMPTY}", re.IGNORECASE)     # also the word in "Book {part}"


def _is_place(name):
    return name.casefold() in PLACES or bool(_PART.fullmatch(name.casefold()))


def has_places(text):
    return any(map(_is_place, _PLACE.findall(text)))


def unknown(text):
    """What stands in {…} and is no placeholder. It stays as it is."""
    return [f"{{{name}}}" for name in _PLACE.findall(text) if not _is_place(name)]


def about_unknown(text):
    """What is wrong with the first of them, or an empty text."""
    if not (wrong := unknown(text)):
        return ""
    if old := re.fullmatch(r"\{part:(00+)\}", wrong[0], re.IGNORECASE):     # as it was once written
        return f"{wrong[0]} is not known. Write {{part:{len(old[1]) - 1}}} for a part such as {'1'.zfill(len(old[1]))}."
    zeros = " The number of zeros goes behind a part, such as {part:1} for 01." if ":" in wrong[0] else ""
    return f"{wrong[0]} is not known.{zeros}"


class Digits:
    """How many digits the parts of a series get: two, or three if it has a part of 100 or a hundred books. The same for all
    of its books. known has (series, part, title) of every book that counts."""

    def __init__(self, known=()):
        self.most, books = {}, {}
        for series, part, title in known:
            key = self._key(series)
            books.setdefault(key, set()).add((part, title.casefold()))
            self.most[key] = max(self.most.get(key, 2), self._of(part))
        for key, there in books.items():
            self.most[key] = max(self.most[key], len(str(len(there))))

    @staticmethod
    def _key(series):
        return " ".join(series.casefold().split())

    @staticmethod
    def _of(part):
        match = _NUMBER.fullmatch(part.strip())
        return len(match[1]) if match else 0

    def __call__(self, book):
        return max(2, self.most.get(self._key(book.series), 0), self._of(book.part)) if book.series else max(2, self._of(book.part))


def padded(part, digits):
    """1.5 as 01.5. What is not a number stays as it is."""
    match = _NUMBER.fullmatch(part.strip())
    return match[1].zfill(digits) + (match[2] or "") if match else part


def _value(book, name, digits=Digits()):
    name, _, form = name.partition(":")
    if name == "title":
        text = book.title or book.path.stem         # as the list shows it
    elif name == "year":
        text = "".join(re.findall(r"\d{4}", book.get("DATE"))[:1])
    else:
        text = book.get(name_parser.PLACES[name])
        if name == "part":
            text = padded(text, int(form) + 1 if form else digits(book))
    return " ".join(re.sub("[\ue000-\uf8ff]", "", UNSAFE.sub(" ", text)).split())


def _without_empty(text):
    """The parts between dashes and commas, without those that had nothing but an empty placeholder."""
    if _EMPTY not in text:
        return text
    pieces, whole = _BETWEEN.split(text), ""
    for number in range(0, len(pieces), 2):
        piece = pieces[number]
        if _EMPTY in piece:
            if not _VALUE.search(piece):
                continue
            piece = " ".join(_NOTHING.sub("", piece).split()).strip(" .")
        whole += (pieces[number - 1] if whole else "") + piece
    return whole


def _fill(text, book, digits):
    """One level of a pattern with what this book has. Empty if nothing is left."""
    values, without_series = [], "{series}" in text.casefold() and not _value(book, "series")

    def keep(value):
        values.append(value)
        return chr(_FIRST + len(values) - 1) if value else _EMPTY

    def place(match):
        name = match[1].casefold()
        if not _is_place(name):
            return keep(match[0])
        return keep("" if name.startswith("part") and without_series else _value(book, name, digits))

    def group(match):
        inside = _without_empty(match[1])
        return keep(inside and match[0][0] + inside + match[0][-1])

    before, text = None, _PLACE.sub(place, re.sub("[\ue000-\uf8ff]", "", text))
    while text != before:
        before, text = text, _GROUP.sub(group, text)
    text = _without_empty(text)
    while _VALUE.search(text):
        text = _VALUE.sub(lambda match: values[ord(match[0]) - _FIRST], text)
    return " ".join(text.split())


def _shorter(text, most):
    text = text[:most]
    while len(text.encode("utf-8", "replace")) > _BYTES:
        text = text[:-1]
    return text


def _safe(text, most):
    """A name that every system takes. A name of dots only, which would lead out of the folder, becomes empty."""
    text = _shorter(UNSAFE.sub(" ", text).lstrip(" ."), most).rstrip(" .")
    if match := _DEVICE.fullmatch(text):
        text = f"{match[1]}_{match[2] or ''}"
    return text


class OutputFolder:
    """What the user wrote as the output folder. root is the part before the first placeholder."""

    def __init__(self, text, digits=Digits()):
        self.digits = digits
        parts = Path(text).expanduser().parts
        first = next((number for number, part in enumerate(parts) if has_places(part)), len(parts))
        self.root, self.levels = Path(*parts[:first]), parts[first:]

    def of(self, book, name=""):
        """The folder for a book. name is that of its file, so that the whole path does not get too long."""
        levels = [level for level in (_safe(_fill(text, book, self.digits), _MOST) for text in self.levels) if level]
        if sys.platform == "win32":
            room = _LONGEST - len(str(self.root)) - len(name) - _ROOM - 2
            while (over := len("\\".join(levels)) - room) > 0 and max(map(len, levels), default=0) > _LEAST:
                longest = max(range(len(levels)), key=lambda number: len(levels[number]))
                level = levels[longest]
                levels[longest] = _safe(level, max(_LEAST, len(level) - over)) or level[:_LEAST]
        return self.root.joinpath(*levels)


def problem(pattern):
    """What is wrong with a pattern for the name of a file, or an empty text."""
    if wrong := about_unknown(pattern):
        return wrong
    if not has_places(pattern):
        return "The name needs a placeholder, such as {title}."
    if found := UNSAFE.search(_PLACE.sub("", pattern)):
        return f"The name of a file cannot have {found[0][0]} in it."
    return ""


def file_name(pattern, book, folder, ending="", digits=Digits()):
    """The name for the file of a book, without its ending. That only says how long it is. Empty if its tags give none."""
    if "{title}" in pattern.casefold() and not book.title:
        return ""
    most = 150
    if sys.platform == "win32":
        most = max(_LEAST, min(most, _LONGEST - len(str(folder)) - len(ending) - _ROOM - 1))
    return _safe(_fill(pattern, book, digits), most)
