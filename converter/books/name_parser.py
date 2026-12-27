"""Reads the title, author, series and so on from the name of a file and its folders. No window code."""

import re
from collections import Counter
from dataclasses import dataclass, field

from converter.books import languages
from converter.books.name_words import ARTICLES, BEFORE_A_NAME, COMMON, GIVEN, INSIDE_A_NAME

# What a pattern can hold: the name in {…}, the field that it fills, and what is written there.
PLACES = {"title": "title", "author": "author", "narrator": "narrator", "series": "series", "part": "part",
          "year": "DATE", "genre": "GENRE", "publisher": "PUBLISHER", "asin": "ASIN", "isbn": "ISBN", "skip": ""}
_FIELD = re.compile(rf"\{{({'|'.join(PLACES)})\}}", re.IGNORECASE)
_OLD = re.compile(rf"%({'|'.join(PLACES)})%", re.IGNORECASE)       # how older versions wrote them
_SHAPES = {"part": r"\d+(?:[.,]\d+)?", "year": r"\d{4}", "asin": r"[A-Za-z0-9]{10}", "isbn": r"[\dXx-]{10,17}"}
PATTERNS = ["{author} - {title}", "{author} - {series} {part} - {title}", "{series} {part} - {title}",
            "{series}, Vol. {part}", "{series}, Vol. {part}: {title}", "{series} Vol. {part} - {title}",
            "{author} - {series}, Vol. {part}", "{series} - {part} - {title}", "{series} {part}",
            "{part} - {title}", "{title} - {author}", "{author}/{title}", "{author}/{series}/{title}",
            "{author}/{series}/{part} - {title}"]
_NUMBER = r"(?:\d{1,3}(?:[.,]\d{1,2})?)"
_WORD = r"(?:books?|bk|vol(?:ume)?s?|parts?|pt|band|teil|deel|boek|tome|libro)"


def _simple(text):
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def _tidy(text):
    """A name without underscores, or dots that stand for spaces."""
    if " " not in text:
        text = text.replace("_", " ")
        if len(re.findall(r"[^\W\d]\.(?=\w)", text)) > 1:
            text = re.sub(r"(?<=\w)\.(?=\w)", " ", text)
    else:           # what Windows does not allow in a name: "Vol. 1_ The Tale" and "So What_"
        text = re.sub(r"(?<=\w)_(?= \w)", ":", text)
        text = re.sub(r"(?<=\w)_(?=,|$)", "?", text)
        text = re.sub(r"(?<=\w)_(?=\w)", " ", text)
    return " ".join(text.split()).strip(" -,;")


def levels(book):
    """The folders that were dropped with the book, and its own name, the file last."""
    if book.files:      # the names of the files are those of its parts, so its folder says what it is
        folders = list(book.subfolder.parts)
        return folders or [book.path.parent.name]
    return [*book.subfolder.parts, book.path.stem]


def all_levels(book):
    """The same, with all folders above."""
    path = book.path.parent if book.files else book.path.with_suffix("")
    return [part for part in path.parts if part != path.anchor]


# ---------------------------------------------------------------- with a pattern

def depth(pattern):
    """How many levels a pattern has: the file, and a folder for every / in it."""
    return pattern.strip().strip("/\\").replace("\\", "/").count("/") + 1


def shown(book, pattern="", least=1):
    """The name of a book as a pattern sees it: with the folders that were dropped with it, or as many as the pattern has.
    least is how many levels there are at least."""
    return "/".join(all_levels(book)[-max(depth(pattern), len(levels(book)), least):])


def fitting(books, more=()):
    """(pattern, for how many of these books it fits, what it reads from the first of them), the best one first.

    more are other patterns, which come before the usual ones."""
    usual = [pattern + ending for ending in ("", " [{skip}]") for pattern in PATTERNS]
    usual += ["{author}/" + pattern for pattern in usual if "/" not in pattern and "{author}" not in pattern]
    found, deepest = [], min((len(levels(book)) for book in books), default=1)
    for pattern in dict.fromkeys((*more, *usual)):
        try:
            read = [values for book in books if (values := with_pattern(book, pattern))]
        except ValueError:
            continue
        if read:
            found.append((pattern, len(read), read[0]))
    # Folders that were not dropped hardly ever say something. Of those that fit as often, one that tells more fields apart.
    return sorted(found, key=lambda entry: (depth(entry[0]) > deepest, -entry[1], entry[0] not in more, -len(entry[2])))


def modern(pattern):
    """The same pattern with {title} for %title%, and {part} for {part:1}, which only says something about new names."""
    pattern = re.sub(r"\{part:[0-9]\}", "{part}", pattern, flags=re.IGNORECASE)
    return _OLD.sub(lambda match: f"{{{match[1].casefold()}}}", pattern)


def check(pattern, books):
    """Raises ValueError for a field that does not exist, unless one of the books has just that in its name, as in Tale {Smith}."""
    for name in re.findall(r"\{\w+(?::[^{}]*)?\}|%\w+%", _FIELD.sub(" ", modern(pattern))):
        if not any(name.casefold() in part.casefold() for book in books for part in all_levels(book)):
            raise ValueError(f"{name} is not known.")


def compile_pattern(pattern, alike=False):
    """The expression for a pattern such as {author} - {title}, with a group for every field in it. A / stands for a folder.

    A field can be there more than once. With alike, it only fits if it says the same everywhere. Raises ValueError with what
    is wrong with the pattern.
    """
    pattern = modern(pattern)
    used = [name.casefold() for name in _FIELD.findall(pattern) if name.casefold() != "skip"]
    if not used:
        raise ValueError("The pattern needs a field, such as {title}.")
    if re.search(rf"{_FIELD.pattern}{_FIELD.pattern}", pattern, re.IGNORECASE):
        raise ValueError("There must be something between two fields.")
    text, groups = "", {}
    for number, piece in enumerate(_FIELD.split(pattern.strip().strip("/\\"))):
        if number % 2:          # the name of a field
            name, place = piece.casefold(), number // 2 + 1
            text += rf"(\{groups[name]})" if alike and name in groups else f"({_SHAPES.get(name, '[^/]+?')})"
            if name != "skip":
                groups.setdefault(name, place)
        else:
            text += re.sub(r"(?:\\ )+", r"\\s+", re.escape(piece.replace("\\", "/")))
    return re.compile(text, re.IGNORECASE)


def _bare(text):
    """What counts when two values are compared: not the capitals, signs and spaces, and 02 is 2."""
    return re.sub(r"\b0+(?=\d)", "", _simple(text)) or text.casefold().strip()


def _unwrapped(name, text):
    """{Some One} without its brackets. A title or series can have round and square ones of its own."""
    kinds = r"\{([^{}]+)\}" if name in ("title", "series") else r"\{([^{}]+)\}|\[([^\[\]]+)\]|\(([^()]+)\)"
    match = re.fullmatch(kinds, text.strip())
    return next(filter(None, match.groups())) if match else text


def _read(book, pattern):
    """Name of a place in the pattern: what the name of this book has there, more than one if they differ."""
    parts, names = all_levels(book)[-depth(pattern):], [name.casefold() for name in _FIELD.findall(modern(pattern))]
    forms = "/".join(parts), "/".join(map(_tidy, parts))
    # A name can often be split in several ways, so the one where everything agrees comes first.
    for expression in (compile_pattern(pattern, True), compile_pattern(pattern)):
        if match := next(filter(None, map(expression.fullmatch, forms)), None):
            found = {}
            for name, text in zip(names, match.groups()):
                values = found.setdefault(name, [])
                if name != "skip" and _bare(text := _tidy(_unwrapped(name, text))) not in map(_bare, values):
                    values.append(text)
            return found
    return {}


def with_pattern(book, pattern):
    """Field: text for a book whose name has this form, or nothing. It does not fit if a field has two values."""
    found = _read(book, pattern)
    if any(len(values) > 1 for values in found.values()):
        return {}
    return _checked({PLACES[name]: values[0] for name, values in found.items() if values})


def clashes(book, pattern):
    """Field: its values, for those that say something else in another place of the name."""
    return {PLACES[name]: values for name, values in _read(book, pattern).items() if len(values) > 1}


def spans(text, pattern, values):
    """[(start, end, field)] of where in a name each value was read. text is what shown gives, and values has what was read
    from it, by field."""
    if pattern:
        tail = "/".join(text.split("/")[-depth(pattern):])
        before = len(text) - len(tail)
        for alike in (True, False):
            if match := compile_pattern(pattern, alike).fullmatch(tail):
                names = [name.casefold() for name in _FIELD.findall(modern(pattern))]
                return [(before + match.start(number), before + match.end(number), PLACES[name])
                        for number, name in enumerate(names, 1) if name != "skip"]
    found = []
    # The longest one first, or a part 1 could be found in a year.
    for name, value in sorted(values.items(), key=lambda entry: -len(entry[1])):
        if name == "part":
            wanted = rf"(?<![\d.,])0*{re.escape(value)}(?![\d]|[.,]\d)"
        else:
            wanted = r"[\W_]*".join(map(re.escape, re.findall(r"[^\W_]+", value)))
        places = [match.span() for match in re.finditer(wanted, text, re.IGNORECASE)] if wanted else []
        for start, end in reversed(places):         # the file says more than its folders
            if all(end <= first or start >= last for first, last, _ in found):
                found.append((start, end, name))
                break
    return sorted(found)


def mark(text, pattern, start, end, name):
    """The pattern with one more field: the part of the name from start to end. text is what shown gives.

    The fields that the pattern already finds in this name stay, unless they are in the same place. The same field can be there
    twice if it says the same. If not, the new place is the right one.
    """
    chosen = text[start:end]
    start += chosen.rfind("/") + 1          # a field is in one level
    chosen = text[start:end]
    start, end = start + len(chosen) - len(chosen.lstrip()), end - len(chosen) + len(chosen.rstrip())
    if start >= end:
        return pattern
    fields = [(start, end, name)]
    if pattern:
        tail = "/".join(text.split("/")[-depth(pattern):])
        before = len(text) - len(tail)
        try:
            match = compile_pattern(pattern).fullmatch(tail)
        except ValueError:
            match = None
        for number, old in enumerate(_FIELD.findall(modern(pattern)) if match else (), 1):
            first, last = (before + place for place in match.span(number))
            same = name != "skip" and old.casefold() == name
            if (last <= start or first >= end) and (not same or _bare(text[first:last]) == _bare(text[start:end])):
                fields.append((first, last, old.casefold()))
    levels, place = [], 0
    for level in text.split("/"):
        inside = sorted(field for field in fields if place <= field[0] < place + len(level) + 1)
        made, done = "", place
        for first, last, field in inside:
            made += f"{text[done:first]}{{{field}}}"
            done = last
        # A folder that says nothing has another name for the next book. Those above the first field do not count.
        if inside:
            levels.append(made + text[done:place + len(level)])
        elif levels:
            levels.append("{skip}")
        place += len(level) + 1
    return "/".join(levels)


# ---------------------------------------------------------------- without one
#
# Nobody names audiobooks in the same way, so a name is read in steps. First everything goes that says for sure what it is,
# such as {Narrator}, [B0…], (2012) and Book 3. What is left are the parts between dashes: who wrote it, the series and the
# title, in an order that the name does not say. The folders above, what looks like the name of a person, and the names of the
# other books tell them apart. A part that could be two things is left out. An empty field is seen and filled in, a wrong one
# goes into the file.

# "Part 2" is not among them: that is more often one of the files of a book than a volume.
_VOLUME_WORD = r"(?:book|bk|vol(?:ume)?|band|bd|deel|boek|buch|tome|libro|livre)"
_NUMBERED = rf"(?:{_VOLUME_WORD}[\s._#]*|(?:#|n[º°]|no\.|nr\.?)\s*|v(?=\d\d\b))"         # also "Tales v03"
_PART = re.compile(rf"({_NUMBERED})?({_NUMBER})\.?", re.IGNORECASE)
_WITH_WORD = re.compile(rf"(.+?)[\s,;:(\[-]+{_NUMBERED}({_NUMBER})[)\]]?", re.IGNORECASE)
_VOLUME = re.compile(rf"(.+?)[\s,(\[-]+({_NUMBERED})({_NUMBER})[)\]]?\s*:\s(.+)", re.IGNORECASE)
# Without a word, a number of three digits is too often the title itself, as in Fahrenheit 451.
_SERIES = re.compile(r"(.+?)[\s,]+(0?\d{1,2}(?:[.,]\d{1,2})?)")
# A shop writes the series behind the title, always with Book: "The Tale: Tales, Book 3". With Vol., the title itself has
# the number, as in "Tales: Nights, Vol. 3".
_SHOP = re.compile(rf"(.+?): ([^:]+?),? (?:book|buch|boek)\s*({_NUMBER})", re.IGNORECASE)
_OF_SERIES = re.compile(rf"{_NUMBERED}({_NUMBER}) (?:of|in|von|van|de) (.+?)(?: series)?", re.IGNORECASE)
_BRACKETED = re.compile(r"(?:\([^()]+\)\s*)+")       # the folder (Some Writer), or (Some Writer)(Another Writer)
_VOLUME_FOLDER = re.compile(rf"{_VOLUME_WORD}[\s._#]*({_NUMBER})(?:\s+[-–—]\s+.+)?", re.IGNORECASE)
_OWN_VOLUME = re.compile(r"\b(?:vol(?:ume)?s?|band|bd|deel|tome)\b", re.IGNORECASE)
_YEAR = r"(?:1[5-9]|20)\d\d"
# What follows a title and is no title of its own: "The Tale - A Novel".
_SUBTITLE = re.compile(r"(?:an?|the|eine?|een|une?) .*\b(?:novel|novella|story|stories|tale|tales|memoir|mystery|thriller|"
                       r"romance|adventure|roman|geschichte|verhaal)", re.IGNORECASE)
_EPISODE = re.compile(r"S\d{1,2}E(\d{1,3})[\s._-]+(\S.*)", re.IGNORECASE)
_FIRST_NUMBER = re.compile(rf"({_NUMBERED})?(\d{{1,3}}(?:\.\d{{1,2}})?)(\.\s+|\)\s*|:\s+|\s+)(\D.*|\d{{4}}\b.*)", re.IGNORECASE)
_ONE_FILE = re.compile(r"(?:pt|cd|dis[ck]|chapter|kapitel|hoofdstuk|chapitre|cap[ií]tulo|track|piste|pista)[\s._]*\d{1,3}(?:\s*(?:of|von|van)\s*\d{1,3})?", re.IGNORECASE)        # of the files of a book
_ONE_HALF = re.compile(r"(?:part|teil)[\s._]*\d{1,3}", re.IGNORECASE)          # a file or a volume, so it stays in the title

_FORMAT = r"m4b|m4a|mp3|flac|aax?|aac|ogg"
_SPEED = r"\d{2,3}\s*k(?:b(?:ps|it|/s)?)?"
_SAID = (r"(?:un)?abridged|audio ?books?|ungekürzte?(?: (?:lesung|ausgabe|fassung))?|hörbuch|luisterboek|onverkort|"
         r"livre audio|audiolibro")
_NOISE = re.compile(rf"(?:{_SAID}|complete|retail|light novel|librivox|opus|{_FORMAT}|{_SPEED}|"
                    r"(?:version|ver\.?|vers[aã]o|versi[oó]n) \d{1,2}|dramati[cs]ed|dramatic reading|"
                    r"\d{2}(?:\.\d)?\s*khz|mono|stereo|chapterized|chaptered|vbr|cbr)"
                    rf"(?:[\s,+&_-]+(?:{_SAID}|{_FORMAT}|opus|{_SPEED}|mono|stereo|vbr|cbr))*", re.IGNORECASE)
# The same at the end of a name without brackets. A format only in capitals, so that not every title that ends in a word
# like that loses it.
# LibriVox ends its names in when the book was made, as year and month, itself, and the kind of file: "_0709_librivox_64kb_mp3".
_LIBRIVOX = re.compile(r"(?:[\s_]+\d{4})?[\s_]+librivox(?:[\s_]+\d{2,3}kb)?(?:[\s_]+mp3)?$", re.IGNORECASE)
_AT_THE_END = re.compile(rf"(?:[\s,._-]+(?:(?i:{_SAID}|{_SPEED}|librivox)|MP3|M4B|M4A|FLAC|AAC))+$")
_READ_BY = re.compile(r"[\s,(\[-]*\b(?:(?:read|narrated|performed|told) by|gelesen von|gesprochen von|voorgelezen door|"
                      r"lu par|narrado por|le[ií]do por)[\s:]+([^()\[\]{}]+?)\s*(?:[)\]]|$| - )", re.IGNORECASE)
_NARRATOR = re.compile(r"(?:narrat(?:ed|or)|read(?:er)?|performed|sprecher|voorlezer)(?:\s+by)?\s*[-:]?\s+(\D+)", re.IGNORECASE)

# Names that are about a file and not about a book, and those of one of several files or discs.
_NO_NAME = re.compile(r"audio ?books?|audio(?: ?(?:file|track))?|book|output|full|track|file|title|album|unknown|untitled|"
                      rf"{_FORMAT}", re.IGNORECASE)
# What stands where the writer would, for a book of many or of nobody that is known.
_NOBODY = re.compile(r"various(?: authors| artists)?|anonymous|anon\.?|unknown(?: author)?|verschiedene|diverse|unbekannt|"
                     r"anoniem|onbekend|varios|an[oó]nimo|divers|anonyme", re.IGNORECASE)
_NUMBER_ONLY = re.compile(r"(?:audio ?(?:books?|file|track)?|track|file|chapter|kapitel|hoofdstuk|chapitre|cap[ií]tulo|"
                          r"piste|pista|cd|dis[ck]|side|part|pt|teil)?"
                          r"[\s._#-]*\d{1,3}", re.IGNORECASE)
# Folders that hold books of all kinds. A folder with only these words says nothing about a book.
_SHELF = frozenset("""audio audiobook audiobooks book books ebooks hörbuch hörbücher luisterboek luisterboeken library
    bibliothek collection media music downloads download downloaded torrents incoming new neu nieuw old folder ordner map my
    the unsorted sorted converted unconverted convert conversion to todo temp tmp misc stuff other various files data backup
    phone sd card sdcard complete completed finished done unread read listened shelf fiction nonfiction non fantasy scifi sci
    fi science thriller thrillers romance mystery horror history biography classics children kids young adult ya litrpg light
    novel novels humor comedy crime english german dutch french spanish adventure anthology biography memoir business
    classics contemporary cozy cyberpunk drama dystopian education erotica essays folklore gothic graphic
    health historical isekai magical realism middle grade military mythology paranormal
    philosophy poetry politics apocalyptic progression psychology religion romantasy satire spy steampunk supernatural
    suspense technology urban western favourites
    favorites series standalone standalones""".split())


_CAMEL = re.compile(r"[^\W\d_A-Z][A-Z].*[^\W\d_A-Z][A-Z]")     # words without spaces, each with a capital: twice or more


def _spaced(text):
    """(the name with spaces, whether it had none): Some.One.-.The.Tale.2001.MP3-ABC and Some_One-The_Tale."""
    if " " not in text and _CAMEL.search(text):       # TheLongTale2_librivox
        text = re.sub(r"(?<=[^\W\d_A-Z])(?=[A-Z])|(?<=[^\W\d_])(?=\d)", " ", text)
    if " " in text:
        return text, False
    if "_" in text:
        loose, text = "_-_" in text, text.replace("_", " ")
    elif len(re.findall(r"[^\W\d]\.(?=[^\W\d])", text)) > 1:
        loose, text = ".-." in text, re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    else:
        return text, False
    text = re.sub(rf"\b((?i:{_FORMAT}))-\w+$", r"\1", " ".join(text.split()))       # who made the file
    text = re.sub(rf"-(?=(?i:{_SAID}|{_FORMAT}|retail|web)\b|{_YEAR}\b)", " ", text)
    # Without spaces around it, a dash can stand between two parts or inside a word. It is the first if a person is beside it.
    if not loose and (match := re.fullmatch(rf"([^-]+\w)-(\w[^-]+?)((?: {_YEAR})?(?: \w+)?)", text)) \
            and (_person(match[1]) or _person(match[2])):
        text = f"{match[1]} - {match[2]}{match[3]}"
    return text, True


def take_marks(text, found):
    """Takes everything out of a name that is easy to know, such as [B0…], {Narrator}, (2012) and Unabridged."""
    text = text.replace("꞉", ":").replace("：", ":")       # what some programs write for a colon, which a name cannot have
    text = _LIBRIVOX.sub("", text)

    def curly(match):
        if _NOISE.fullmatch(match[1].strip()):
            return " "
        if not re.search(r"\d", match[1]):
            person = _NARRATOR.fullmatch(match[1].strip())
            readers.append(_tidy(person[1] if person else match[1]))
            return " "
        return match[0]
    readers = []            # {Some Reader} {Another Reader}
    text = re.sub(r"\{([^{}]+)\}", curly, text)
    if readers:
        found.setdefault("narrator", " & ".join(dict.fromkeys(readers)))
    if match := _READ_BY.search(text):
        found.setdefault("narrator", _tidy(match[1]))
        text = text[:match.start()] + (" - " if match[0].endswith(" - ") else " ") + text[match.end():]

    def inside(match):
        mark = match[1].strip()
        if re.fullmatch(r"(?:ASIN[\s.:_-]*)?(B0[0-9A-Z]{8})", mark):
            found.setdefault("ASIN", mark[-10:])
        elif re.fullmatch(r"(?:ISBN[\s.:_-]*)?97[89][\d-]{10,14}", mark):
            found.setdefault("ISBN", re.sub(r"\D", "", mark)[-13:])
        elif re.fullmatch(_YEAR, mark):
            found.setdefault("DATE", mark)
        elif person := _NARRATOR.fullmatch(mark):
            found.setdefault("narrator", _tidy(person[1]))
        elif not (_NOISE.fullmatch(mark) or re.fullmatch(r"\d{1,2}(?: of \d{1,2})?", mark) and match[0][0] == "("
                  or _ONE_FILE.fullmatch(mark) or _is_language(mark)):
            return match[0]
        return " "
    text = re.sub(r"[(\[]([^()\[\]]+)[)\]]", inside, text)
    before = None
    while text != before:       # at the end: who made the file, such as [PZG], and what kind of file it is
        before = text
        text = _AT_THE_END.sub("", re.sub(r"(?<=\S)\s*\[[^\[\]\d]+\]\s*$|(?<=\S)\s*\[[^\W\d]{2,8}\}?$", "", text).rstrip(" -,"))
    return _tidy(text)


def _is_language(mark):
    """[ENG] and (German). A short one only in capitals, because words such as "may" are codes of languages too."""
    return mark.casefold() in languages.CODES and (len(mark) > 3 or mark.isupper())


def _series_in(text):
    """(series, part) of "The Tale, Book 3" or "The Tale #3"."""
    match = _WITH_WORD.fullmatch(text)
    return (_tidy(match[1]), match[2]) if match else None


def _one_person(name):
    words = name.split()
    if not 2 <= len(words) <= 5 or re.search(r"\d|'s\b|’s\b|[:;!?]", name) or words[0].casefold() in ARTICLES:
        return 0
    plain = [word.strip(".,").casefold() for word in words]
    names = [word for word, bare in zip(words, plain) if not (word.islower() and bare in INSIDE_A_NAME)]
    if name.islower() and plain[0] in GIVEN and plain[-1] not in COMMON:
        return 2            # a name that is all in small letters
    if len(names) < 2 or not all(word[0].isupper() for word in names):
        return 0
    if plain[0] in GIVEN or plain[0] in BEFORE_A_NAME and plain[-1] not in COMMON \
            or any(re.fullmatch(r"(?:[A-Z]\.)+|[A-Z]", word) for word in names[:-1]) and plain[-1] not in COMMON:
        return 2
    return int(not any(word.strip(".,").casefold() in COMMON for word in names))


def _person(text):
    """How much a text looks like the name of a person, or of several: 2 with a first name or initials, 1 if it only could be
    one, and 0 if not."""
    found = []
    for name in re.split(r"\s*(?:&|;|\band\b|\bund\b)\s*", text.strip()):
        if match := re.fullmatch(r"([^,]+), ([^,]+)", name):
            last, first = match[1].split(), match[2].split()
            if len(last) > 1 and len(first) > 1:        # two people
                found += [_one_person(match[1]), _one_person(match[2])]
            else:                                       # Last, First
                found.append(_one_person(f"{match[2]} {match[1]}"))
        elif "," in name:
            found += [_one_person(one.strip()) for one in name.split(",")]
        else:
            found.append(_one_person(name))
    return min(found, default=0)


def _turned(text):
    """Maren Holt for "Holt, Maren", simple."""
    last, comma, first = text.partition(",")
    return _simple(f"{first} {last}" if comma else text)


def _one_slip(one, other):
    """Whether two texts differ by one letter that is wrong, missing or too many, or by two that changed places. Not by a
    digit: "Tales 2" and "Tales 3" are two things."""
    if abs(len(one) - len(other)) > 1 or one == other:
        return False
    if len(one) > len(other):
        one, other = other, one
    place = next((number for number, (a, b) in enumerate(zip(one, other)) if a != b), len(one))
    if one[place:place + 1].isdigit() or other[place].isdigit():
        return False
    if len(one) < len(other):
        return one[place:] == other[place + 1:]
    return one[place + 1:] == other[place + 1:] or (one[place:place + 2] == other[place:place + 2][::-1]
                                                    and one[place + 2:] == other[place + 2:])


class _Names:
    """Names that are known, to ask whether a text is one of them. Texts are compared as _simple makes them, so "J.R. Holt" is
    "J. R. Holt", and one slip of the keyboard in a long name is still that name."""
    SHORTEST = 8        # with fewer letters, one that differs is too often another name: Tales and Tiles

    def __init__(self, keys):
        self.keys = frozenset(keys)
        self.by_length, self.asked = {}, {}
        for key in self.keys:
            self.by_length.setdefault(len(key), []).append(key)

    def __contains__(self, key):
        if key in self.keys:
            return True
        if len(key) < self.SHORTEST:
            return False
        if key not in self.asked:
            self.asked[key] = any(_one_slip(key, other) for length in (len(key) - 1, len(key), len(key) + 1)
                                  if length >= self.SHORTEST for other in self.by_length.get(length, ()))
        return self.asked[key]


def _without_article(key):
    first, _, rest = key.partition(" ")
    return rest if rest and first in ARTICLES else key


class _Who:
    """How much a text looks like a person, as _person says, with the people and the series that are known: from the tags
    of the books, from the names of the other books, and from the library. A series that is known is no person.

    "Holt, Maren" is "Maren Holt" too, and "The Tales" is "Tales".
    """

    def __init__(self, people=(), series=()):
        self.people = _Names(people)
        self.all_series = _Names({_without_article(key) for key in series} - self.people.keys)

    def __call__(self, text):
        if _simple(text) in self.people or "," in text and _turned(text) in self.people:
            return 3
        return 0 if self.series(text) else _person(text)

    def series(self, text):
        return _without_article(_simple(text)) in self.all_series

    def knowing(self, people):
        return _Who(self.people.keys | people, self.all_series.keys)


def _keys(names, turn=False):
    """The names as _Who compares them."""
    found = {_simple(name) for name in names} | ({_turned(name) for name in names} if turn else set())
    return found - {""}


def _says_nothing(text):
    cleaned = take_marks(_spaced(text)[0], {})
    return not cleaned or bool(_NO_NAME.fullmatch(cleaned) or _NUMBER_ONLY.fullmatch(cleaned))


def _is_shelf(text):
    return all(word in _SHELF for word in re.findall(r"[^\W\d_]+", text.casefold()))


BY = 2      # where the writer is in "The Tale by Some Writer", next to 0 and 1 for the first and the second of two parts


@dataclass
class _Piece:
    """One of the parts of a name between dashes."""
    kind: str           # "text", "part", "year" or "series", and "" once it is used up
    text: str
    series: str = ""    # of a series, and of a text that ends in a number, as in "Tales 2 - One"
    part: str = ""
    worded: bool = False        # a part with a word, as in Book 2


@dataclass
class _Level:
    """What the name of a file or a folder says."""
    found: dict = field(default_factory=dict)
    pieces: list = field(default_factory=list)
    behind: str = ""        # "Part 2", which goes behind the title
    writer_at: int = -1     # of two parts, the one that surely is who wrote it: 0 or 1. BY for "The Tale by Some Writer".

    @property
    def names(self):
        """What could be the title, as the other levels of the path are compared with. A year can be one too."""
        texts = [piece for piece in self.pieces if piece.kind in ("text", "series", "year")]
        # "The Tale 01" is "The Tale" if nothing else is there.
        return [piece.text for piece in texts] + [piece.series for piece in texts if piece.kind == "text" and piece.series
                                                  and len(texts) == 1]

    @property
    def has_number(self):
        return "part" in self.found or any(piece.kind in ("part", "series") or piece.series for piece in self.pieces)

    @property
    def series(self):
        """The series that it names beyond doubt, simple."""
        texts = [piece for piece in self.pieces if piece.kind in ("text", "year")]
        named = [self.found.get("series", ""), *(piece.series for piece in self.pieces if piece.kind == "series"),
                 *(piece.series for piece in texts[:-1])]       # "Tales 2 - The Tale"
        return {_simple(name) for name in named if name}

    @property
    def could_be_series(self):
        """The series of a name that is nothing but "Tales 5", simple."""
        texts = [piece for piece in self.pieces if piece.kind in ("text", "year", "series", "part")]
        return {_simple(piece.series) for piece in texts if piece.kind == "text" and piece.series and len(texts) == 1}

    @property
    def is_plain(self):
        """Nothing but a title."""
        return not self.found and [piece.kind for piece in self.pieces] == ["text"]

    @property
    def is_about_a_book(self):
        """With a part, a year or a narrator, as programs name the folder of a book."""
        kinds = [piece.kind for piece in self.pieces]
        return len(kinds) > 1 and bool({"text", "year"} & set(kinds)) and (
            bool({"narrator", "ASIN", "ISBN", "DATE", "part", "series"} & set(self.found))
            or "part" in kinds or "series" in kinds or kinds[0] == "year")


def _without_brackets(piece, found, who):
    """A part of a name without "(Tales, Book 3)" and "[Tales 3]" at its end, or "[Tales 03]" at its start."""
    while True:
        if match := re.fullmatch(r"(.+?)\s*([(\[])([^()\[\]]+)[)\]]", piece):
            inside = match[3].strip()
            if both := _series_in(inside):
                found.setdefault("series", both[0])
                found.setdefault("part", both[1])
            elif (number := _PART.fullmatch(inside)) and number[1]:
                found.setdefault("part", number[2])
            elif (both := _SERIES.fullmatch(inside)) and not _ONE_HALF.fullmatch(inside):       # not "(Part 2)"
                found.setdefault("series", _tidy(both[1]))
                found.setdefault("part", both[2])
            elif who.series(inside):
                found.setdefault("series", inside)
            elif match[2] == "(" and who(inside):      # who wrote it or who reads it: the name does not say which
                if who(inside) == 3:
                    found.setdefault("author", inside)
            else:
                return piece
            piece = match[1]
        elif (match := re.fullmatch(r"\[([^\[\]]+)\]\s*(.+)", piece)) and (
                both := _series_in(match[1]) or (number := _SERIES.fullmatch(match[1])) and (_tidy(number[1]), number[2])):
            found.setdefault("series", both[0])
            found.setdefault("part", both[1])
            piece = match[2]
        elif (match := re.fullmatch(r"\[([^\[\]]+)\]\s*(.+)", piece)) and who(match[1]):
            if who(match[1]) >= 2:      # [Some Writer] The Tale. Without a first name it can be who made the file as well.
                found.setdefault("author", match[1].strip())
            piece = match[2]
        else:
            return piece


def _read_level(text, who, in_order=False):
    """The _Level for one name. in_order says that a number in front is the part for sure."""
    level = _Level()
    text, spaced = _spaced(text)
    text = take_marks(text, level.found)
    if spaced and (match := re.fullmatch(rf"(.+\w)\s+({_YEAR})", text)):       # the year behind such a name is when it came out
        text = match[1]
        level.found.setdefault("DATE", match[2])
    for piece in filter(None, re.split(r"\s+[-–—]\s+(?![^()]*\))", text)):         # not at a dash inside brackets
        piece = re.sub(r"^[(\[]([^()\[\]]+)[)\]]$", r"\1", piece.strip()).strip()
        if _ONE_FILE.fullmatch(piece):
            continue
        if _ONE_HALF.fullmatch(piece) and level.pieces:
            level.behind = piece
            continue
        if re.fullmatch(_YEAR, piece):
            level.pieces.append(_Piece("year", piece))
            continue
        if match := _PART.fullmatch(piece):
            level.pieces.append(_Piece("part", piece, part=match[2], worded=bool(match[1])))
            continue
        if match := _OF_SERIES.fullmatch(piece):        # Book 3 of Tales
            level.pieces.append(_Piece("series", piece, _tidy(match[2]), match[1]))
            continue
        piece = _without_brackets(piece, level.found, who)
        if not any(one.kind in ("text", "part", "series") for one in level.pieces):
            # A number in front is the part: "03. The Tale", "Volume 3. The Tale" and "S01E03 The Tale". Without a dot or a zero
            # it is more often the title, as in "3 Body Problem".
            if match := _EPISODE.fullmatch(piece):
                level.pieces.append(_Piece("part", match[1], part=match[1], worded=True))
                piece = match[2]
            elif (match := _FIRST_NUMBER.fullmatch(piece)) and (
                    match[3].strip() if match[1] else
                    match[2].startswith("0") or match[3].strip() in (".", ")") or in_order and len(match[2]) < 3):
                level.pieces.append(_Piece("part", match[2], part=match[2], worded=bool(match[1])))
                piece = match[4]
        if match := _SHOP.fullmatch(piece):
            level.pieces += [_Piece("text", match[1]), _Piece("series", piece, _tidy(match[2]), match[3])]
        elif (match := _VOLUME.fullmatch(piece)) and not _OWN_VOLUME.search(match[2]):     # Tales, Book 3: The Tale
            level.pieces += [_Piece("series", match[1], _tidy(match[1]), match[3]), _Piece("text", match[4])]
        elif match := _VOLUME.fullmatch(piece):
            level.pieces.append(_Piece("series", piece, _tidy(match[1]), match[3]))
        elif match := _WITH_WORD.fullmatch(piece):
            level.pieces.append(_Piece("series", piece, _tidy(match[1]), match[2]))
        elif match := _SERIES.fullmatch(piece):
            level.pieces.append(_Piece("text", piece, _tidy(match[1]), match[2]))
        else:
            level.pieces.append(_Piece("text", piece))
    return level


def _settle(level, who, author="", series="", title="", shared=(), order=-1):
    """Says what each part of a name is, and puts it into level.found.

    author and series are what the folders above say, title is the part that another level of the path has too, and shared
    are the parts that other books have as well. order is where the other books have who wrote them, of two parts: 0 or 1.
    """
    found, pieces = level.found, level.pieces

    def like(text, other):
        return bool(text and other) and _simple(text) == _simple(other)

    def split(piece):
        """Tales 2, as a series and its part."""
        found.setdefault("series", piece.series)
        found.setdefault("part", piece.part)
        piece.kind = ""

    # A year is when the book came out where programs put that: in front, behind the part, or last. If not, it is the title,
    # and also if nothing else could be the title: not who wrote it, and not "Tales 3" with something behind it.
    for place, piece in enumerate(pieces):
        if piece.kind != "year":
            continue
        before, after = pieces[:place], pieces[place + 1:]
        texts = [one for one in before if one.kind in ("text", "series")]
        titles = [one for number, one in enumerate(pieces) if one is not piece and (
            one.kind == "year" or one.kind == "text" and not like(one.text, author) and who(one.text) < 2
            and not (one.series and pieces[number + 1:]))]
        if like(piece.text, title) or not titles:
            is_date = False
        elif after:
            is_date = not before or before[-1].kind == "part" or len(pieces) > 2
        elif not texts or before[-1].kind == "part" or before[-1].series:
            is_date = False         # Tales 3 - 1887
        else:
            is_date = len(texts) > 1 or not (who(texts[0].text) or like(texts[0].text, author))
        if is_date and "DATE" not in found:
            found["DATE"], piece.kind = piece.text, ""
        else:
            piece.kind = "text"
    for place, piece in enumerate(pieces):
        if piece.kind != "part":
            continue
        found.setdefault("part", piece.part)
        before = [one for one in pieces[:place] if one.kind == "text"]
        after = [one for one in pieces[place + 1:] if one.kind == "text"]
        # "Tales - 3 - The Tale": what is before the number is the series. The only part before it can be the writer too.
        if before and after and pieces[place - 1].kind == "text" and "series" not in found \
                and not any(one.kind == "series" for one in pieces):
            last = before[-1]
            if len(before) > 1 or not who(last.text) and not like(last.text, author):
                found["series"], last.kind = last.text, ""
            elif who(last.text) < 3 and not like(last.text, author):
                last.kind = ""
    texts = [piece for piece in pieces if piece.kind == "text"]
    for piece in texts:
        if _NOBODY.fullmatch(piece.text) and len(texts) > 1:
            piece.kind = ""             # Various - Tales
    texts = [piece for piece in texts if piece.kind == "text"]
    for piece in texts:
        # A series that is known. Often its first book is called the same, so it is only the series if the name has
        # another title, or a number behind it, and says nothing else about a series.
        if "series" in found or "part" in found or any(one.kind == "series" for one in pieces) \
                or like(piece.text, title) or like(piece.series, title):
            break
        others = [one for one in texts if one is not piece and who(one.text) < 2 and not like(one.text, author)
                  and not _SUBTITLE.fullmatch(one.text) and not re.match(r"(?i)books?\s+\d", one.text)]
        if who.series(piece.text) and others:
            found["series"], piece.kind = piece.text, ""        # Tales - The Tale
        elif piece.series and who.series(piece.series):
            piece.kind = "series"                               # "Tales 5" is its part 5, and no title with a number in it
    named = [piece for piece in pieces if piece.kind == "series"]
    for piece in named:
        found.setdefault("series", piece.series)
        found.setdefault("part", piece.part)
    texts = [piece for piece in pieces if piece.kind == "text"]
    series_first = bool(named and texts) and pieces.index(named[0]) < pieces.index(texts[0])
    name = writer = None

    known = next((piece for piece in texts if like(piece.text, title) or like(piece.series, title)), None)
    if known is not None:
        # Another level of the path has the title on its own, so the rest is who wrote it and the series.
        name, place = title if like(piece_series := known.series, title) and not like(known.text, title) else known.text, \
            texts.index(known)
        if piece_series and name == title and not like(known.text, title):
            found.setdefault("part", known.part)
        for number, piece in enumerate(texts):
            if piece is known:
                continue
            if piece.series and number < place and "series" not in found and "part" not in found:
                split(piece)
            elif writer is None and (like(piece.text, author) or who(piece.text)):
                writer = piece.text
            elif number == place - 1 and len(texts) == 3 and "series" not in found and (writer or author):
                found["series"] = piece.text
    else:
        if len(texts) > 1 and texts[0].series and "series" not in found and "part" not in found and not (
                len(texts) == 2 and (like(texts[1].text, author) or who(texts[1].text) >= 2)):
            split(texts.pop(0))         # Tales 2 - The Tale
            series_first = True
        elif len(texts) > 2 and texts[1].series and "series" not in found and "part" not in found:
            writer = texts.pop(0).text          # Some Writer - Tales 2 - The Tale
            split(texts.pop(0))
        if writer:
            name = " - ".join(piece.text for piece in texts)
        elif len(texts) == 1:
            only = texts[0]
            behind = bool(named) and pieces.index(named[0]) > pieces.index(only)
            if behind and (like(only.text, author) or who(only.text) >= 2
                           or (who(only.text) or " " not in only.text) and _OWN_VOLUME.search(named[0].text)):
                writer, name = only.text, named[0].text         # Some Writer - Tales, Vol. 3
            elif named and not behind and (like(only.text, author) or who(only.text) >= 2 or order == 1 and who(only.text)):
                writer, name = only.text, named[0].text         # Tales, Vol. 3 - Some Writer
            elif only.series and "part" in found and not like(only.part, found["part"]):
                name = only.series              # the number at the end is that of a file: Book 2 - The Tale 01
            else:
                name = only.text
                if like(only.series, series):       # "Tales 5" in the folder Tales
                    found.setdefault("part", only.part)
        elif len(texts) == 2:
            one, other = texts
            first, second = who(one.text), who(other.text)
            between = pieces.index(other) - pieces.index(one) > 1 and not series_first
            if like(one.text, author) or first == 3:
                writer, name = one.text, other.text
                if other.series and other.part.startswith("0") and "part" not in found:
                    split(other)        # Some Writer - Tales 04: a zero in front is how parts are counted, and titles are not
            elif like(other.text, author) or second == 3:
                name, writer = one.text, other.text
            elif like(one.text, series) or like(one.text, found.get("series", "")):
                name = other.text
            elif series_first:              # Tales 2 - The Tale - Some Writer
                if (second and second >= first or " " not in other.text) and not author:
                    name, writer = one.text, other.text
                else:
                    name = f"{one.text} - {other.text}"
            elif between:                   # Some Writer - Tales 2 - The Tale, and seldom the other way round
                if second > first:
                    name, writer = one.text, other.text
                else:
                    writer, name = one.text, other.text
            elif other.series and other.part.startswith("0") and not first and not second and "part" not in found:
                name = one.text         # The Tale - Tales 04: a zero in front is how parts are counted
                split(other)
            elif author or _SUBTITLE.fullmatch(other.text):
                # the folder says who wrote it, or the second part is "A Novel": this is a title with more to it
                name = f"{one.text} - {other.text}"
            elif (_simple(one.text) in shared) != (_simple(other.text) in shared) and (
                    second <= first if _simple(one.text) in shared else first <= second):
                # What other books have too is not the title, unless the other part looks more like a person: then two
                # books are called the same. Without the looks of a name, it can be the series as well.
                if _simple(one.text) in shared:        # behind it "Tales 2" and "Tales 3": that is the series, so this is not
                    name, writer = other.text, one.text if first or other.series else None
                else:
                    name, writer = one.text, other.text if second else None
            elif first >= 2 > second or second >= 2 > first:
                # Only one of them has a first name or initials.
                level.writer_at = int(second > first)
                writer, name = (other.text, one.text) if second > first else (one.text, other.text)
                if first > second and other.series and other.part.startswith("0") and "part" not in found:
                    split(other)
            elif order in (0, 1) and (who(texts[order].text) or " " not in texts[order].text):
                # Both could be a person, or neither is one for sure. The names next to this one are made in the same way.
                writer, name = texts[order].text, texts[1 - order].text
            elif first > second:            # it only could be a person, and the other could not
                writer, name = one.text, other.text
                if other.series and other.part.startswith("0") and "part" not in found:
                    split(other)
            elif second > first:
                name, writer = one.text, other.text
            elif first or second or " " not in one.text + other.text:
                # Both could be a person, as in "Jane Eyre - Charlotte Brontë", or both are one word.
                name = f"{one.text} - {other.text}"
            elif " " not in one.text:
                # One word in front is a writer with one name or the series. It is left out, unless the series is known.
                name, writer = other.text, one.text if "series" in found else None
            elif " " not in other.text:
                name = one.text
            else:
                name = f"{one.text} - {other.text}"
        elif len(texts) > 2:
            first, last = texts[0], texts[-1]
            if like(first.text, author) or who(first.text) or " " not in first.text and len(texts) == 3 and not author:
                writer, texts = first.text, texts[1:]
                if len(texts) == 2 and "series" not in found and _simple(texts[0].text) in shared:
                    # Some Writer - Tales - The Tale, if other books have Tales there too. If not, it is as often a title
                    # with more to it.
                    found["series"] = texts.pop(0).text
            elif like(last.text, author) or who(last.text) >= 2:
                writer, texts = last.text, texts[:-1]
            name = " - ".join(piece.text for piece in texts)
    if name is None and named:
        name = named[0].text        # "Tales, Vol. 3" is the title too
    # "The Tale by Some Writer". A writer with one name, or one that does not look like a person, counts if other books next
    # to this one are named like that.
    if name and not writer and (match := re.fullmatch(r"(.+?) by ([^()]+?)\s*(,? part \d+)?", name, re.IGNORECASE)) \
            and (who(match[2]) or order == BY and re.fullmatch(r"(?:[^\W\d_a-z][\w.'’-]*,?\s*|(?:de|van|von|der|la|le|du|of|the)\s+){1,6}", match[2] + " ")):
        name, writer = match[1] + (match[3] or ""), match[2]
        if who(match[2]) >= 2:
            level.writer_at = BY
    if writer:
        found.setdefault("author", writer)
    if name:
        found["title"] = _tidy(f"{name} - {level.behind}" if level.behind else name)


def _folder_name(text, who):
    """What the name of a folder above a book says: without its marks, "S01 " and "(Some Reader)"."""
    if _LIBRIVOX.search(text):          # the book once more, in short
        return ""
    text = re.sub(r"^S\d{1,2}\s+(?=\S)", "", take_marks(text, {}), flags=re.IGNORECASE)
    if (match := re.fullmatch(r"(.+?)\s*\(([^()]+)\)", text)) and who(match[2]):
        text = match[1]
    return "" if _is_shelf(text) else text


def _from_folders(folders, levels, who):
    """(who wrote the book, its series, whether the first is beyond doubt) as the folders above it say.

    Author/Series/Book is how nearly every program keeps audiobooks. levels are those of the book itself.
    """
    for place, folder in enumerate(folders):
        # A folder in brackets is who wrote all that is in it, and the one below it the series: (Some Writer)/Tales.
        if _BRACKETED.fullmatch(folder):
            below = _folder_name(folders[place + 1], who) if place + 1 < len(folders) else ""
            return " & ".join(re.findall(r"\(([^()]+)\)", folder)), below, True
    names = [name for name in (_folder_name(folder, who) for folder in folders) if name]
    said = set().union(*(level.series for level in levels))
    numbered = any(level.has_number for level in levels)
    if len(names) > 1:
        first, second = names[-2:]
        if said and _simple(second) not in said:        # the name of the book has another series, so this is none
            return (second, "", False) if who(second) else (first if who(first) else "", "", False)
        if not numbered and who(second) and not who(first):
            return second, "", who(second) > 1          # Shelf/Some Writer/The Tale
        return first, second, True
    if names:
        both = re.split(r"\s+[-–—]\s+", names[0])
        if len(both) == 2 and (who(both[0]) or numbered and not said and " " not in both[0]):       # Some Writer - Tales
            return both[0], both[1] if numbered and not said else "", who(both[0]) > 1
        looks = who(names[0])
        if _simple(names[0]) in said:
            return "", "", False
        if who.series(names[0]) and not said:
            return "", names[0], False
        loose = set().union(*(level.could_be_series for level in levels))
        if loose:           # above "Tales 5", the folder Tales says that this is its part 5, and another one who wrote it
            return ("", names[0], False) if _simple(names[0]) in loose else (names[0] if looks else "", "", looks > 1)
        if said or looks == 3 or looks and not numbered:     # above "Tales 3 - The Tale", a folder is who wrote it
            return names[0], "", looks > 1
        # Above "03 - The Tale", a folder is the series. If it looks like a name, it can be Some Writer or Harry Potter.
        return "", names[0] if numbered and not said and not looks else "", False
    return "", "", False


def _guess(book, who, shared=frozenset(), in_order=False, order=-1):
    """(what the name of a book most likely says, whether who wrote it is beyond doubt, the parts of its name with their place,
    which of two parts surely is who wrote it or -1).

    who is a _Who. order is that place in the names of the other books. in_order says that a number in front of its name is
    its part, because the books next to it have one too."""
    inside = levels(book)
    above = all_levels(book)[:-len(inside)]
    # Only what was dropped is about the books, and not "Downloads" or the name of a user above it. A folder in brackets is
    # the exception: in a collection with (Some Writer)/Tales/Volume 04, each of those can be what was dropped.
    for place in range(len(above) - 1, max(len(above) - 5, -1), -1):
        if _BRACKETED.fullmatch(above[place]):
            inside, above = [*above[place:], *inside], above[:place]
            break
    chain, dropped = list(inside), above[-1] if above else ""
    # A folder from LibriVox has the book, and the files in it are its sections, with short names of their own. Only the
    # one file with the whole book has its title in full, as TheLongTale.
    while chain and (_says_nothing(chain[-1])
                     or _LIBRIVOX.search((chain[-2:-1] or [dropped])[0]) and not _CAMEL.search(chain[-1])):
        chain.pop()
    if not chain:       # a file called "audiobook" in a folder that was dropped: the folder is the book
        if not dropped or _says_nothing(dropped) or _is_shelf(dropped):
            return {}, False, set(), -1
        chain, dropped = [dropped], ""
    texts, title = [chain.pop()], ""
    own = [_read_level(texts[0], who, in_order)]
    while (chain or dropped) and len(own) < 2:
        # The folder of a book often has its name again, with other things around it. Both are read. A folder above that
        # with the same name is the series, whose first book is often called like it.
        while len(chain) > 1 and _is_shelf(chain[-1]) and not re.search(r"\d", chain[-1]):
            chain.pop()         # The Tale/Converted/The Tale
        texts.append(chain[-1] if chain else dropped)
        level = _read_level(texts[-1], who, in_order)
        same, shared_title = _same_title(own[0], level, who)
        if not same and chain and own[0].is_plain and len(own) == 1 and level.is_about_a_book:
            own, texts = [], texts[-1:]     # "Vol 1 - 1994 - The Tale {Some Reader}/tale_full": only the folder is named with care
        elif not same:
            texts.pop()
            break
        own.append(level)
        title = title or shared_title
        if chain:
            chain.pop()
        else:
            dropped = ""
    if len(own) > 1:
        # In the folder of a book, "The Tale - 02" and "The Tale - Part 2" are the second of its files.
        own[0].behind = ""
        while len(own[0].pieces) > 1 and own[0].pieces[-1].kind == "part" and not own[0].pieces[-1].worded:
            own[0].pieces.pop()
    more = {}
    while chain and (match := _VOLUME_FOLDER.fullmatch(take_marks(chain[-1], volume := {}))):
        # "Volume 04 - More {Some Reader}" above "Tales, Vol. 04" is the folder of this book again.
        more = volume | {"part": match[1]} | more
        chain.pop()
    if dropped.startswith("("):         # (Some Writer) can be the folder that was dropped
        chain, dropped = [dropped, *chain], ""
    author, series, sure = _from_folders(chain, own, who)
    if series and not in_order and not any(level.has_number for level in own):
        own = [_read_level(text, who, True) for text in texts]      # in the folder of a series, "12 The Tale" is its part 12
    if not author and not chain and dropped and who(dropped) == 3:
        author = dropped
    found = {}
    for level in own:
        _settle(level, who, author, series, title, shared, order)
        for name, text in level.found.items():
            if name == "title" and found.get("title", "").islower() and not text.islower():
                found["title"] = text
            found.setdefault(name, text)
    for name, text in more.items():
        found.setdefault(name, text)
    if sure and author and (bracketed := any(folder.startswith("(") for folder in chain)):
        found["author"] = author        # the folder (Some Writer) knows it better than a part of the name that looks like one
    sure = sure and "author" not in found or who(found.get("author", "")) > 1
    if author:
        found.setdefault("author", author)
    if series and _simple(series) != _simple(found.get("author", "")):
        found.setdefault("series", series)
    short = found.get("series", "")
    if short.isupper() or re.fullmatch(r"(?:[A-Z][a-z]?){2,6}", short):
        # "SoT 03" in the folder "Sword of Truth": the folder has the series in full
        for folder in (*chain, dropped):
            if len(folder.split()) > 1 and "".join(word[0] for word in folder.split()).casefold() == short.casefold():
                found["series"] = folder
    return _checked(found), sure, {(_simple(text), place) for place, text in enumerate(own[0].names)}, own[0].writer_at


def _same_title(one, other, who):
    """(whether a file and the folder above it are about the same book, the part of both names that is its title).

    "Some Writer - The Tale/The Tale" is, and "Some Writer/Some Writer - The Tale" is not.
    """
    theirs = {_simple(text) for text in other.names}
    both = [text for text in one.names if _simple(text) in theirs]
    numbers = [{(_simple(piece.series), piece.part.lstrip("0")) for piece in level.pieces if piece.kind == "series"}
               for level in (one, other)]
    if not both and numbers[0] & numbers[1]:
        return True, ""         # "Tales v03" in "03 - Tales, Vol. 3"
    if not both:
        return False, ""
    if len(both) > 1 or len(one.names) == len(other.names) == 1:
        return True, both[0] if len(one.names) == 1 else ""         # the same name twice does not say which part is which
    texts = [piece.text for piece in one.pieces if piece.kind in ("text", "year")]
    if len(other.names) == 1 and len(texts) > 1:
        # "Some Writer/Some Writer - The Tale" and "Tales/Tales - The Tale" are no folders of one book.
        first = _simple(texts[0]) == _simple(both[0])
        if who(both[0]) or first and not who(texts[-1]):
            return False, ""
    return True, both[0]


def guess(book, people=(), series=()):
    """Field: text for what the name of a book most likely says. people are names of known authors, series those of known
    series."""
    return _guess(book, _Who(_keys(people, True), _keys(series)))[0]


def _numbered(books):
    """The books that have a number in front of their name or that of their folder, as others in the same place have: then
    "12 The Tale" is part 12, and not a title such as "12 Rules"."""
    places = {}         # folder: the number in front of each name in it
    for book in books:
        path = all_levels(book)
        for depth, name in enumerate(path):
            number = re.match(r"(\d{1,2})\s+\D", name)
            places.setdefault(tuple(path[:depth]), {})[name] = number[1] if number else ""
    ordered = {place for place, names in places.items()
               if len(set(filter(None, names.values()))) > 1 and 2 * len(list(filter(None, names.values()))) >= len(names)}
    found = set()
    for book in books:
        path = all_levels(book)
        if any(tuple(path[:depth]) in ordered and places[tuple(path[:depth])][name] for depth, name in enumerate(path)):
            found.add(id(book))
    return found


def guess_all(books, people=(), series=()):
    """The same for several books at once. They are read together: who is surely the writer of one book is known in the names
    of the others, a part that several names have is not the title, and numbers in front of several names are their parts."""
    who, numbered = _Who(_keys(people, True), _keys(series)), _numbered(books)
    first = [_guess(book, who, in_order=id(book) in numbered) for book in books]
    sure_of = _keys(found["author"] for found, sure, *_ in first if sure and found.get("author")) - who.people.keys
    # People name their books in one way. If the writer is surely in the same place of several names, and nearly never in
    # the other, it is there too in the names that do not say.
    places = Counter(place for *_, place in first if place >= 0)
    order = next((place for place, count in places.items() if count > 1 and count >= 0.8 * sum(places.values())), -1)
    # Who wrote the books or their series is in the same place of every name. What is here in front and there behind is
    # the same title, of a book that is there twice.
    counts = Counter(text for _, _, texts, _ in first for text in texts)
    spread = Counter(text for text, _ in counts)
    shared = {text for (text, _), count in counts.items() if count > 1 and spread[text] == 1}
    if not sure_of and not shared and order < 0:
        return [found for found, *_ in first]
    return [_guess(book, who.knowing(sure_of), shared, id(book) in numbered, order)[0] for book in books]


def _checked(found):
    if "part" in found:
        found["part"] = re.sub(r"^0+(?=\d)", "", found["part"].replace(",", "."))
    return {name: text for name, text in found.items() if name and text}
