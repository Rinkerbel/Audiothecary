"""What the app can suggest for a tag: from the other books, from common terms, and from another volume.

No window code in here.
"""

import json
import os
import re
from collections import Counter
from pathlib import Path

from converter.audio import engine
from converter.online import lookup

GENRES = """Adventure|Alternate History|Anthology|Biography & Memoir|Business|Children's|Classics|Comedy|
Contemporary|Cozy Mystery|Crime|Cyberpunk|Dark Fantasy|Drama|Dystopian|Education|Epic Fantasy|Erotica|Essays|
Fairy Tales|Fantasy|Fiction|Folklore|Gothic|Graphic Novel|Hard Science Fiction|Health & Wellness|
Historical Fiction|History|Horror|Humor|Isekai|Language Learning|LGBTQ+|Light Novel|LitRPG|Magical Realism|
Middle Grade|Military|Military Science Fiction|Mystery|Mythology|Nature|Nonfiction|Paranormal|Philosophy|Poetry|
Politics|Post-Apocalyptic|Progression Fantasy|Psychology|Religion & Spirituality|Romance|Romantasy|Satire|
Science|Science Fiction|Self-Help|Short Stories|Slice of Life|Space Opera|Spy|Steampunk|Supernatural|Suspense|
Technology|Thriller|Time Travel|Travel|True Crime|Urban Fantasy|War|Western|Young Adult"""
GENRES = [genre.strip() for genre in GENRES.replace("\n", "").split("|")]
LANGUAGES = ["English", "Dutch", "German", "French", "Spanish", "Italian", "Japanese", "Portuguese", "Swedish",
             "Danish", "Norwegian", "Finnish", "Polish", "Russian", "Chinese", "Korean"]
COMMON = {"GENRE": GENRES, "LANGUAGE": LANGUAGES}
FIELDS = ("author", "narrator", "series", "GENRE", "PUBLISHER", "LANGUAGE")     # that get suggestions
FROM_VOLUME = ("author", "narrator", "series", "GENRE", "PUBLISHER", "LANGUAGE")
MOST_SERIES = 2000


def simple(text):
    return re.sub(r"[\W_]+", " ", text.casefold()).strip()


def values(name, books):
    """Every value for this field: those of the books first, the most used on top, then the common ones."""
    used = Counter()
    for book in books:
        for value in book.get(name).split(engine.SEPARATOR):
            if value.strip():
                used[value.strip()] += 1
    ours = sorted(used, key=lambda value: (-used[value], value.casefold()))
    seen = {value.casefold() for value in ours}
    return ours + [value for value in COMMON.get(name, []) if value.casefold() not in seen]


def number(part):
    """The number of a volume, or None. Only of plain ones, because nobody can say what follows 1-3."""
    match = re.fullmatch(r"\d+(?:\.\d+)?", part.strip())
    return float(match[0]) if match else None


def next_part(part):
    value = number(part)
    return str(int(value) + 1) if value is not None else ""


class Volumes:
    """Remembers the last volume of every series that was converted, for when it is not in the list."""

    def __init__(self, folder):
        self.file = Path(folder) / "series.json"
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            self.series = {key: value for key, value in saved.items() if isinstance(value, dict)}
        except (OSError, ValueError, AttributeError):
            self.series = {}

    def remember(self, book):
        key = simple(book.series)
        if not key:
            return
        before, now = self.series.get(key, {}), number(book.part)
        if before and (number(str(before.get("part", ""))) or 0) > (now or 0):
            return
        self.series.pop(key, None)      # so that the newest is last
        self.series[key] = {"title": book.title, "part": book.part,
                            **{name: book.get(name) for name in FROM_VOLUME}}
        while len(self.series) > MOST_SERIES:
            del self.series[next(iter(self.series))]
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.series, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)

    def all(self):
        """The same form as from_books gives, the newest first."""
        return [{name: str(text) for name, text in volume.items()}
                for volume in reversed(self.series.values())]


def _described(book):
    return {"title": book.title, "part": book.part, **{name: book.get(name) for name in FROM_VOLUME}}


def _score(volume, title, author, series, folder_names):
    """How likely this is the series of the book, 0 for no sign of it."""
    theirs = simple(volume["series"])
    if series:
        return 5 if theirs == simple(series) else 0
    if theirs and re.search(rf"\b{re.escape(theirs)}\b", simple(title)):
        return 4
    if theirs and theirs in folder_names:
        return 3
    same_author = author and simple(author) == simple(volume["author"])
    first = simple(title).split()[:2]
    if len(first) == 2 and first == simple(volume["title"]).split()[:2]:
        return 2 + bool(same_author)
    return 1 if same_author else 0


def volumes(book, books, remembered=()):
    """The last volume of every series that this book could belong to, the most likely one first."""
    latest = {}
    known = [_described(other) for other in books if other is not book and other.series]
    ours = number(book.part)
    for volume in [*known, *remembered]:
        key = simple(volume.get("series", ""))
        if not key or volume.get("title") == book.title and volume.get("part") == book.part:
            continue
        part = number(volume.get("part", ""))
        if ours is not None and part is not None and part > ours and key == simple(book.series):
            continue        # a later one is no previous volume
        if key not in latest or (part or 0) > (number(latest[key]["part"]) or 0):
            latest[key] = volume
    folders = {simple(name) for name in book.path.parent.parts[-3:]}
    scored = [(_score(volume, book.title, book.author, book.series, folders), volume)
              for volume in latest.values()]
    return [volume for score, volume in sorted(scored, key=lambda pair: -pair[0]) if score]


def continued(volume, present):
    """Field: text for the empty fields of a book. present has what its fields have now."""
    found = {name: volume.get(name, "") for name in FROM_VOLUME
             if volume.get(name) and not present.get(name, "").strip()}
    same = not present.get("series", "").strip() or simple(present["series"]) == simple(volume["series"])
    part = lookup.volume(present.get("title", "")) or next_part(volume.get("part", ""))
    if same and part and not present.get("part", "").strip():
        found["part"] = part
    return found
