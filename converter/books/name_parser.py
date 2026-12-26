"""Reads the title, author, series and so on from the name of a file and its folders. No window code."""

import re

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
_PART = re.compile(rf"(?:{_WORD}[\s._#]*|#\s*)?({_NUMBER})\.?", re.IGNORECASE)
_WITH_WORD = re.compile(rf"(.+?)[\s,;:(\[-]+(?:{_WORD}[\s._#]*|#\s*)({_NUMBER})[)\]]?", re.IGNORECASE)
_VOLUME = re.compile(rf"(.+?)[\s,(\[-]+(?:{_WORD}[\s._#]*|#\s*)({_NUMBER})[)\]]?(?:\s*:\s.+)?", re.IGNORECASE)
_SERIES = re.compile(rf"(.+?)[\s,]+({_NUMBER})", re.IGNORECASE)
_NOISE = re.compile(r"(?:(?:un)?abridged|audio ?books?|complete|retail|m4b|m4a|mp3|opus|flac|aax?|"
                    r"\d{2,3}\s*kb(?:ps|/s)?|\d{2}(?:\.\d)?\s*khz|mono|stereo|chapterized|chaptered)"
                    r"(?:[\s,+&-]+(?:(?:un)?abridged|audio ?books?|m4b|mp3|\d{2,3}\s*kb(?:ps|/s)?))*", re.IGNORECASE)
_NO_NAMES = {"audio", "book", "output", "full", "track", "file"}
_READ_BY = re.compile(r"[\s,(\[-]*\b(?:read|narrated|performed|gelesen|voorgelezen) (?:by|von|door)[\s:]+([^()\[\]{}]+?)"
                      r"\s*(?:[)\]]|$| - )", re.IGNORECASE)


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

def take_marks(text, found):
    """Takes everything out of a name that is easy to know, such as [B0…], {Narrator} and (2012)."""
    def person(match):
        if not re.search(r"\d", match[1]):
            found.setdefault("narrator", _tidy(match[1]))
            return " "
        return match[0]
    text = re.sub(r"\{([^{}]+)\}", person, text)
    if match := _READ_BY.search(text):
        found.setdefault("narrator", _tidy(match[1]))
        text = text[:match.start()] + (" - " if match[0].endswith(" - ") else " ") + text[match.end():]

    def inside(match):
        mark = match[1].strip()
        if re.fullmatch(r"(?:ASIN[\s.:_-]*)?(B0[0-9A-Z]{8})", mark):
            found.setdefault("ASIN", mark[-10:])
        elif re.fullmatch(r"(?:ISBN[\s.:_-]*)?97[89][\d-]{10,14}", mark):
            found.setdefault("ISBN", re.sub(r"\D", "", mark)[-13:])
        elif re.fullmatch(r"(?:1[5-9]|20)\d\d", mark):
            found.setdefault("DATE", mark)
        elif not _NOISE.fullmatch(mark):
            return match[0]
        return " "
    text = re.sub(r"[(\[]([^()\[\]]+)[)\]]", inside, text)
    text = re.sub(r"(?<=\S)\s+\[[^\W\d_]+\]\s*$", "", text)        # who made the file, such as [PZG]
    return _tidy(re.sub(r"(?:\s|_)+(?:un)?abridged$", "", text.strip(), flags=re.IGNORECASE))


def _series_in(text):
    """(series, part) of "The Tale, Book 3" or "The Tale #3"."""
    match = _WITH_WORD.fullmatch(text)
    return (_tidy(match[1]), match[2]) if match else None


def guess(book, people=()):
    """Field: text for what the name of a book most likely says. people are names of known authors."""
    known = {_simple(name) for name in people} - {""}
    found = {}
    *folders, name = levels(book)
    if folders and (_NOISE.fullmatch(_tidy(name)) or _simple(name) in _NO_NAMES):
        name = folders.pop()
    pieces = [piece for piece in re.split(r"\s+[-–—]\s+", take_marks(name, found)) if piece]
    pieces = [re.sub(r"^[(\[]([^()\[\]]+)[)\]]$", r"\1", piece) for piece in pieces]
    rest = []
    for piece in pieces:
        if re.fullmatch(r"(?:1[5-9]|20)\d\d", piece) and len(pieces) > 2 and "DATE" not in found:
            found["DATE"] = piece
        elif (match := _PART.fullmatch(piece)) and len(pieces) > 1 and "part" not in found:
            found["part"] = match[1]
            if rest and len(pieces) > 2 and len(rest) == 2:
                found["series"] = rest.pop()        # Author - Series - 3 - Title
        elif len(pieces) > 1 and "series" not in found and (both := _series_in(piece)):
            found["series"], found["part"] = both
        else:
            rest.append(piece)
    if len(rest) == 3 and "series" not in found:
        found["series"] = rest.pop(1)
        if match := _SERIES.fullmatch(found["series"]):
            found["series"], found["part"] = match[1], match[2]
    if len(rest) == 2:
        if _simple(rest[1]) in known and _simple(rest[0]) not in known:
            rest.reverse()
        if ("part" in found and "series" not in found and _PART.fullmatch(pieces[1])
                and _simple(rest[0]) not in known):
            found["series"] = rest.pop(0)           # Series - 3 - Title
        elif "series" not in found and "part" not in found and (match := _SERIES.fullmatch(rest[0])):
            found["series"], found["part"] = match[1], match[2]     # Series 3 - Title
            rest.pop(0)
        else:
            found["author"] = rest.pop(0)
    title = " - ".join(rest)
    if title and "part" not in found and (match := re.fullmatch(r"(\d{1,2}(?:\.\d)?)(?:\.\s+|\)\s*|\s+)(\D.*)", title)) \
            and (match[1].startswith("0") or "." in title[:len(match[1]) + 1] or ")" in title[:len(match[1]) + 1]):
        found["part"], title = match[1], match[2]
    if "author" not in found and (match := re.fullmatch(r"(.+?) by ([^()]+)", title)) \
            and (_simple(match[2]) in known or _looks_like_person(match[2])):
        title, found["author"] = match[1], match[2]
    if title:
        if "series" not in found and (match := re.fullmatch(r"(.+?)\s*[(\[](.+)[)\]]", title)) \
                and (both := _series_in(match[2])):
            title = match[1]                        # Title (Series, Book 3)
            found["series"], found["part"] = both
        elif "series" not in found and "part" not in found and (match := _VOLUME.fullmatch(title)):
            found["series"], found["part"] = _tidy(match[1]), match[2]      # it stays in the title too
        found["title"] = _tidy(title)
    _from_folders([take_marks(folder, {}) for folder in folders], found, known)
    return _checked(found)


def _looks_like_person(text):
    words = text.split()
    return 2 <= len(words) <= 5 and all(word[0].isupper() or word in (
                                            "van", "de", "von", "der", "den", "la", "le", "du", "di", "da", "na", "no")
                                        for word in words) and not re.search(r"\d", text) \
        and words[0] not in ("The", "A", "An", "Der", "Die", "Das", "De", "Het", "Een")


def _from_folders(folders, found, known):
    """Author/Series/Title is how nearly every program keeps audiobooks."""
    same = {_simple(found.get(name, "")) for name in ("title", "author", "series")} - {""}
    folders = [folder for folder in folders if folder]
    while folders and (_simple(folders[-1]) == _simple(found.get("title", ""))
                       or found.get("title") and _simple(found["title"]) in _simple(folders[-1])
                       and len(folders) > 1 and _simple(folders[-1]) not in known):
        folders.pop()
    new = [folder for folder in folders if _simple(folder) not in same]
    if len(folders) >= 2:
        author, series = folders[-2:]
        if _simple(author) in same - {_simple(found.get("author", ""))}:
            return
        found.setdefault("author", author)
        if series in new:
            found.setdefault("series", series)
    elif new and "author" not in found and (_simple(new[0]) in known or _looks_like_person(new[0])):
        found["author"] = new[0]
    elif new and "author" in found and "part" in found:
        found.setdefault("series", new[0])


def _checked(found):
    if "part" in found:
        found["part"] = re.sub(r"^0+(?=\d)", "", found["part"].replace(",", "."))
    return {name: text for name, text in found.items() if name and text}
