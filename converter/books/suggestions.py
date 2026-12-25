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
        for value in book.genres if name == "GENRE" else book.get(name).split(engine.SEPARATOR):
            if value.strip():
                used[value.strip()] += 1
    ours = sorted(used, key=lambda value: (-used[value], value.casefold()))
    seen = {value.casefold() for value in ours}
    return ours + [value for value in COMMON.get(name, []) if value.casefold() not in seen]


def number(part):
    """The number of a volume, or None. Only of plain ones, because nobody can say what follows 1-3."""
    match = re.fullmatch(r"\d+(?:\.\d+)?", part.strip())
    return float(match[0]) if match else None


def _last_number(part):
    """What a volume is sorted by: its number, or the last one of several such as 1-3. None without one."""
    numbers = re.findall(r"\d+(?:\.\d+)?", part)
    return float(numbers[-1]) if numbers else None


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
        """The same form as described() gives, the newest first."""
        return [{name: str(text) for name, text in volume.items()}
                for volume in reversed(self.series.values())]


def described(book):
    return {"title": book.title, "part": book.part, **{name: book.get(name) for name in FROM_VOLUME}}


def _series_of(book, names):
    """The key of the series that this book belongs to. Without one, its title or a folder has to name it."""
    if book.series.strip():
        return simple(book.series)
    title, folders = f" {simple(book.title)} ", {simple(name) for name in book.path.parent.parts[-3:]}
    return max((name for name in names if f" {name} " in title or name in folders), default="",
               key=lambda name: (f" {name} " in title, len(name)))


def previous(book, volumes, remembered=()):
    """The last volume before this book in its series, or None. volumes are the other books, from described().

    Without a number, the book is taken for a new one, so it is the last volume that is known.
    """
    known = [volume for volume in (*volumes, *remembered) if simple(volume.get("series", ""))
             and (volume.get("title"), volume.get("part")) != (book.title, book.part)]
    series = _series_of(book, {simple(volume["series"]) for volume in known})
    ours = number(book.part or lookup.volume(book.title))
    found = [(_last_number(volume.get("part", "")), volume) for volume in known if simple(volume["series"]) == series]
    if ours is not None:
        found = [(theirs, volume) for theirs, volume in found if theirs is not None and theirs < ours]
    return max(found, key=lambda pair: -1 if pair[0] is None else pair[0], default=(0, None))[1]


def continued(volume, present, volumes=()):
    """Field: text for the empty fields of a book. present has what its fields have now.

    A number that another one of the volumes has already is not offered.
    """
    found = {name: volume.get(name, "") for name in FROM_VOLUME
             if volume.get(name) and not present.get(name, "").strip()}
    same = not present.get("series", "").strip() or simple(present["series"]) == simple(volume["series"])
    part = lookup.volume(present.get("title", "")) or next_part(volume.get("part", ""))
    taken = {number(other["part"]) for other in volumes if simple(other["series"]) == simple(volume["series"])}
    if same and part and number(part) not in taken and not present.get("part", "").strip():
        found["part"] = part
    return found
