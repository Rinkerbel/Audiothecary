"""Whether two audiobooks are the same book, also if they are other recordings with other names. No window code in here.

"Wizard's First Rule" and "Sword of Truth 01 - Wizard's First Rule (Unabridged)" are, but two volumes of a series never.
"""

import re
import unicodedata
from functools import cached_property

from converter.books.name_parser import take_marks

_WORD = r"(?:books?|bk|vol(?:ume)?s?|parts?|pt|band|teil|deel|boek|tome|libro)"
_NUMBER = r"\d+(?:[.,]\d+)?(?:[-–]\d+(?:[.,]\d+)?)?"
_VOLUME = re.compile(rf"(?:\b{_WORD}[\s._]*#?\s*|#\s*)(?={_NUMBER}\b)", re.IGNORECASE)      # goes away before a number
_SPLIT = re.compile(rf"\s+[-–—]\s+|:\s+|\s*/\s*|,(?=\s*(?:{_WORD}[\s._]*#?\s*|#\s*){_NUMBER}\b)", re.IGNORECASE)
_BRACKETS = re.compile(r"[(\[{]([^()\[\]{}]*)[)\]}]")
_TOKEN = re.compile(rf"{_NUMBER}|[^\W\d_]+")
_NOISE = {"unabridged", "abridged", "audiobook", "audiobooks", "m4b", "m4a", "mp3", "opus", "flac", "aac", "retail"}
_NO_NAMES = {"audio", "book", "output", "full", "track", "file", "chapter", "disc", "cd", "part", "unknown", "title",
             "album"}


def _words(text):
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return tuple(word.replace("–", "-") for word in _TOKEN.findall(re.sub(r"['’`´]", "", _VOLUME.sub(" ", text)))
                 if word not in _NOISE)


def _is_number(word):
    return word[0].isdigit()


def _number(text):
    """"01" and "1.0" are 1, and "1-3" stays."""
    return "-".join(re.sub(r"^0+(?=\d)|\.0+$", "", one.strip().replace(",", ".")) for one in re.split("[-–]", text))


def _people(text):
    """Each of them in words, for a tag such as "A B, C D"."""
    return [words for one in re.split(r"[,;&/]| and ", text) if (words := _words(one)) and len("".join(words)) > 2]


def _series(text):
    words = _words(text)
    words = words[1:] if len(words) > 1 and words[0] in ("the", "a", "an") else words
    return words[:-1] if len(words) > 1 and words[-1] in ("series", "saga", "trilogy", "cycle") else words


def _without(words, phrase):
    """The words without this phrase, or the same ones if it is not in them."""
    size = len(phrase)
    for start in range(len(words) - size + 1):
        if words[start:start + size] == phrase:
            before = words[:start]
            return (before[:-1] if before[-1:] in (("the",), ("a",)) and not before[:-1] else before) + words[start + size:]
    return words


class Facts:
    """What the tags and the name of the file say about a book. stem is the name of the file."""

    def __init__(self, book, stem=None):
        self.author, self.series = _words(book.author), _series(book.series)
        self.part = _number(book.part) if re.fullmatch(_NUMBER, book.part.strip()) else ""
        self.names = [pieces for text in dict.fromkeys((book.title, stem or book.path.stem)) if (pieces := _pieces(text))]
        people = [*_people(book.author), *_people(book.narrator)]
        self.phrases = frozenset(filter(None, [self.series, *people]))
        self.words = frozenset(word for pieces in self.names for piece, _ in pieces for word in piece)
        self.read = {}

    @cached_property
    def own(self):
        """(names, series, part) from what this book says itself."""
        return self.reading(self.phrases, frozenset([self.series] if self.series else ()))

    def reading(self, phrases, series):
        """(names, series, part) once the names of the series and the people are left out."""
        useful = frozenset(phrase for phrase in phrases if self.words.issuperset(phrase))
        key = useful, series & useful
        if key not in self.read:
            found = [_clean(pieces, *key) for pieces in self.names]
            self.read[key] = (
                {name for name, *_ in found if _says_something(name)},
                self.series or next((of for _, of, _ in found if of), ()),
                self.part or next((part for *_, part in found if part), ""))
        return self.read[key]


def _pieces(text):
    """[(words, whether it was in brackets)] of a title or the name of a file."""
    text = take_marks(text.replace("’", "'"), {})
    inside = [(words, True) for one in _BRACKETS.findall(text) if any(map(_is_number, words := _words(one)))]
    return [*((words, False) for one in _SPLIT.split(_BRACKETS.sub(" ", text)) if (words := _words(one))), *inside]


def _says_something(name):
    return len("".join(name)) > 2 and not all(word in _NO_NAMES or _is_number(word) and len(word) < 3 for word in name)


def _clean(pieces, phrases, series):
    """(what is left as the name, the series, the part)."""
    left, of, part = [], (), ""
    for words, bracket in pieces:
        whole, mine = words, False
        for phrase in sorted(phrases, key=len, reverse=True):
            if (shorter := _without(words, phrase)) != words:
                words = shorter
                if phrase in series:
                    of, mine = phrase, True
        left.append((words, whole, bracket, mine))
    name = []
    for place, (words, whole, bracket, mine) in enumerate(left):
        others = any(w and not all(map(_is_number, w)) and not b for w, _, b, _ in left[:place] + left[place + 1:])
        after = any(w and not all(map(_is_number, w)) and not b for w, _, b, _ in left[place + 1:])
        number = next((word for word in (words[-1:] + words[:1]) if _is_number(word)), "")
        if not words:
            continue
        if len(words) == 1 and number:
            if mine or of or after:
                part = part or _number(number)      # Series 1, or 01 - Title
            else:
                name.append(_number(number))        # Title, Vol. 1
        elif mine and number or place == 0 and re.match(r"0\d", words[0]):
            part = part or _number(number)
            name += words[:-1] if words[-1] == number else words[1:]
        elif number and _is_number(words[-1]) and (after or bracket) and others:
            of, part = of or _series(" ".join(words[:-1])), part or _number(number)     # a series that no tag names
        elif not bracket:
            name += words
    if not name and not part and any(mine for *_, mine in left):
        name = list(of)         # the first volume is often called like the series
    return tuple(_number(word) if _is_number(word) else word for word in name), of, part


def same_person(one, other):
    """Also with initials, another order, or some of several names. Nobody is like everybody."""
    if not one or not other or one == other:
        return True
    few, many = sorted((one, other), key=len)
    left, full = list(many), 0
    for word in sorted(few, key=len, reverse=True):
        like = next((w for w in left if w == word), None) or next(
            (w for w in left if w[0] == word[0] and 1 in (len(w), len(word))), None)
        if like is None:
            return False
        full += like == word and len(word) > 1
        left.remove(like)
    return full > 0


def difference(one, other):
    """Why these Facts are of two books, or an empty text if they are of the same one."""
    if not same_person(one.author, other.author):
        return "the authors are different"
    phrases, series = one.phrases | other.phrases, frozenset(filter(None, (one.series, other.series)))
    names, of, part = one.reading(phrases, series)
    their_names, theirs, their_part = other.reading(phrases, series)
    if part and their_part and part != their_part and (not of or not theirs or of == theirs):
        return f"the parts are {part} and {their_part}"
    if of and of == theirs and part and part == their_part:
        return ""
    both = names & their_names
    if (part or their_part) != "1" and bool(part) != bool(their_part):
        both -= {of, theirs}        # every volume can be called like its series
    if both:
        return ""
    shown = [" / ".join(sorted(map(" ".join, some))) or "nothing useful" for some in (names, their_names)]
    return f"the names are “{shown[0]}” and “{shown[1]}”"
