"""What the names of the files and the files next to them can fill in for books. No window code."""

import re
from dataclasses import dataclass

from converter.books import name_parser, side_files

COVER, CHAPTERS = "cover", "chapters"       # offers that are no tag
FILE_NAME = "File name"
ORDER = ["title", "SUBTITLE", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "LANGUAGE",
         "ASIN", "ISBN", "DESCRIPTION", COVER, CHAPTERS]


@dataclass
class Offer:
    book: object
    name: str           # the tag or field, or COVER or CHAPTERS
    now: str
    new: str
    source: str         # the name of the file, or FILE_NAME
    value: object = None        # for the cover its path, and for the chapters the list

    @property
    def fills(self):
        """Whether nothing gets lost by it."""
        return not self.now


def same(name, one, other):
    """Whether two texts of a field say the same. Names can have other signs between them."""
    one, other = (" ".join(text.split()).casefold() for text in (one, other))
    if name in ("author", "narrator") and one != other:
        one, other = ([person.strip() for person in re.split(r"[;,&]|\\\\| and ", text) if person.strip()]
                      for text in (one, other))
    return one == other


def guessed(books, known=((), ())):
    """What the names of these books say without a pattern, by the id of the book. Who wrote one of them is known in the
    names of the others. known has (the authors, the series) of other books, as Library.names gives them."""
    people = {name for book in books for name in (book.author,) if name}
    series = {name for book in books for name in (book.series,) if name}
    return {id(book): values
            for book, values in zip(books, name_parser.guess_all(books, people | set(known[0]), series | set(known[1])))}


def offers(books, pattern="", beside=None, by_name=(), read=None, known=((), ())):
    """Everything that differs from what the books have. Without a pattern, the names are guessed.

    beside has what side_files.read gave before, by the id of the book, and read what guessed gave, which is asked with known
    if not. For the fields in by_name, the name of the file counts more than a file next to it. Raises ValueError for a pattern that cannot be used.
    """
    if pattern:
        name_parser.check(pattern, books)
    elif read is None:
        read = guessed(books, known)
    found, before = [], {}
    for book in books:
        side = beside[id(book)] if beside else side_files.read(book, before)
        values = dict(side.values)
        from_name = name_parser.with_pattern(book, pattern) if pattern else read[id(book)]
        for name, text in from_name.items():
            if name in by_name or name not in values:
                values[name] = text, FILE_NAME
        for name in sorted(values, key=ORDER.index):
            text, source = values[name]
            if not same(name, book.get(name), text):
                found.append(Offer(book, name, book.get(name), text, source))
        if side.cover and not book.has_cover:
            found.append(Offer(book, COVER, "", side.cover.name, side.cover.name, side.cover))
        if side.chapters and len(book.chapters) < 2 < len(side.chapters):
            found.append(Offer(book, CHAPTERS, "", f"{len(side.chapters)} chapters", side.chapters_from,
                               side.chapters))
    return found


def apply(chosen):
    """Puts these offers into their books. Gives the covers that could not be read."""
    failed = []
    for offer in chosen:
        if offer.name == COVER:
            try:
                offer.book.set_cover(offer.value.read_bytes())
            except OSError as error:
                failed.append(f"{offer.value.name}: {error}")
        elif offer.name == CHAPTERS:
            offer.book.set_chapters(list(offer.value))
        else:
            offer.book.set(offer.name, offer.new)
    return failed
