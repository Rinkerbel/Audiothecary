"""Makes one book of several files: which belong together, in what order, with what tags.

How their sound is joined is in engine.py.
"""

import copy
import json
import os
import re
from dataclasses import replace
from pathlib import Path

from engine import Book, _fill_in

# Where the chapters of the book come from.
CHAPTERS = {"files": "The chapters that are in the files", "each": "One chapter for each file",
            "none": "No chapters"}
_WORD = r"(?:part|track|dis[ck]|cd|file|section|side|teil|deel|titel|partie|piste|parte)"
# "Some Tale - Part 3", "Some Tale (Track 03 of 12)" or "Some Tale 03"
_ENDING = re.compile(rf"(?:[\s,_:;.(\[–-]+{_WORD})?[\s,_:;.#(\[–-]+\d+(?:\s*(?:of|/|von|van|de)\s*\d+)?"
                     r"[\s)\]]*$", re.IGNORECASE)
_NO_NAME = re.compile(rf"[\s\d_.#()\[\]–-]*(?:{_WORD}[\s\d_.#()\[\]–-]*|(?:of|/)[\s\d()\[\]]*)*",
                      re.IGNORECASE)
_ONE_FILE = {"TRACKNUMBER", "TRACKTOTAL", "TOTALTRACKS", "DISCNUMBER", "DISCTOTAL", "TOTALDISCS", "ISRC"}
PICTURES = ("cover", "folder", "front")
LONGEST = 2.5 * 3600        # a longer file could be a whole book


def natural(path):
    """Sorts 2 before 10."""
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part)
            for part in re.split(r"(\d+)", Path(path).name.casefold()) if part]


def place(book):
    """The disc and track of a file, or None if it has no track."""
    track, disc = (re.match(r"\s*(\d+)", book.tag(name)) for name in ("TRACKNUMBER", "DISCNUMBER"))
    return (int(disc[1]) if disc else 1, int(track[1])) if track else None


def in_order(books, by="track"):
    """By disc and track if that is clear, or else by the names of the files."""
    places = [place(book) for book in books]
    if by == "track" and None not in places and len(set(places)) == len(places):
        return sorted(books, key=place)
    return sorted(books, key=lambda book: (str(book.path.parent).casefold(), natural(book.path)))


# ---------------------------------------------------------------- which files belong together

def belong_together(books):
    """Whether these files of one folder clearly are one book. A series never is."""
    places = [place(book) for book in books]
    if len(books) < 2 or None in places or len(set(places)) != len(places):
        return False
    before = None
    for disc, track in sorted(places):
        if before is None:
            good = disc <= 1 and track <= 1
        elif disc == before[0]:
            good = track == before[1] + 1
        else:
            good = disc == before[0] + 1 and track in (1, before[1] + 1)
        if not good:
            return False
        before = disc, track

    def different(value):
        return len({value(book).casefold() for book in books} - {""}) > 1
    return not (any(book.duration > LONGEST or book.path.suffix.lower() == ".m4b" for book in books)
                or different(lambda book: book.tag("ALBUM"))
                or different(lambda book: book.tag("ALBUMARTIST", "ARTIST"))
                or different(lambda book: " ".join((book.series, book.part)).strip())
                or different(lambda book: book.get("ASIN")) or different(lambda book: book.get("ISBN")))


def may_belong(book):
    """Whether it is worth to wait for the other files of the folder."""
    return bool(book.tag("ALBUM") and place(book) and book.path.suffix.lower() != ".m4b")


class JoinStore:
    """Remembers which files the user joined, and which should stay apart."""

    def __init__(self, folder):
        self.file = Path(folder) / "joined.json"
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            self.joined = [entry for entry in saved["joined"] if entry["files"]]
            self.apart = [list(entry) for entry in saved["apart"]]
        except (OSError, ValueError, KeyError, TypeError):
            self.joined, self.apart = [], []

    @staticmethod
    def _keys(paths):
        return {os.path.normcase(Path(path).resolve()) for path in paths}

    def _forget(self, paths):
        keys = self._keys(paths)
        self.joined = [entry for entry in self.joined if not keys & self._keys(entry["files"])]
        self.apart = [entry for entry in self.apart if not keys & self._keys(entry)]

    def forget(self, book):
        self._forget(book.originals)
        self._save()

    def join(self, book):
        self._forget(book.originals)
        self.joined.append({"files": [str(path.resolve()) for path in book.originals],
                            "chapters": book.chapters_from})
        self._save()

    def separate(self, book):
        self._forget(book.originals)
        self.apart.append([str(path.resolve()) for path in book.originals])
        self._save()

    def _save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps({"joined": self.joined, "apart": self.apart},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)

    def waits(self, book):
        """Whether the other files of the folder have to be known before this one is shown."""
        key = os.path.normcase(book.path.resolve())
        return may_belong(book) or any(key in self._keys(entry["files"]) for entry in self.joined)

    def arrange(self, books):
        """The books in the files of a folder: as the user chose, or else as it is clear."""
        by_key, found = {os.path.normcase(b.path.resolve()): b for b in books}, []
        for entry in self.joined:
            keys = [os.path.normcase(Path(path).resolve()) for path in entry["files"]]
            if all(key in by_key for key in keys):
                found.append(join([by_key.pop(key) for key in keys], entry.get("chapters", "")))
        apart = set().union(*map(self._keys, self.apart))
        groups = {}
        for key, book in by_key.items():
            name = (book.path.parent, book.tag("ALBUM").casefold())
            groups.setdefault(name if may_belong(book) and key not in apart else key, []).append(book)
        for group in groups.values():
            found += [join(in_order(group))] if belong_together(group) else group
        return sorted(found, key=lambda book: natural(book.path))


# ---------------------------------------------------------------- the book

def _shared(values, unless=""):
    values = set(values)
    return values.pop() if len(values) == 1 else unless


def _common_tags(files):
    """What all files that have a tag agree on, if that is at least half of them."""
    found = {}
    for name in dict.fromkeys(name for file in files for name in file.tags):
        values = [file.tags[name] for file in files if file.tags.get(name)]
        if name not in _ONE_FILE and 2 * len(values) >= len(files) and (
                all(value == values[0] for value in values)):
            found[name] = list(values[0])
    return found


def _title(files, tags):
    """The name of the book, without "Part 3" at its end if that is different in every file."""
    for name in ("ALBUM", "TITLE"):
        texts = [file.tag(name) for file in files]
        if all(texts):
            short = {_ENDING.sub("", text).strip().casefold() for text in texts}
            if name in tags:
                return tags[name][0]
            if len(short) == 1 and "" not in short:
                return _ENDING.sub("", texts[0]).strip()
    return files[0].path.parent.name or files[0].path.stem


def file_names(files, title):
    """What to call the chapter for each file: its title, or else what its file name says."""
    texts = [file.tag("TITLE") for file in files]
    if len(set(texts)) < len(texts) or not all(texts):
        texts = [file.path.stem.replace("_", " ") for file in files]
    names = []
    for text in texts:
        name = re.sub(r"^\d+(?:[\s.)-]+\d+)?[\s.)–-]+(?=\D)", "", text)
        if len(name) > len(title) and name.casefold().startswith(title.casefold()):
            name = name[len(title):]
        elif name.casefold().endswith(" - " + title.casefold()):
            name = name[:-len(title) - 3]
        names.append(" ".join(name.split()).strip(" -–:,") or text)
    return names


def _usual_chapters(files, names):
    if any(file.chapters for file in files):
        return "files"
    return "none" if all(_NO_NAME.fullmatch(name) for name in names) else "each"


def _chapters(files, names, source):
    found, start = [], 0
    for file, name in zip(files, names):
        inside = [(max(0, at), text) for at, text in file.chapters
                  if at < file.duration or not file.duration]
        if source == "each" or source == "files" and not inside:
            found.append((start, name))
        elif source == "files":
            # The first one of a file often begins a little later than the file.
            inside[0] = (0 if inside[0][0] < 1 else inside[0][0], inside[0][1] or name)
            found += [(start + at, text) for at, text in inside]
        start += file.duration
    return found


def _picture_beside(folder):
    try:
        files = {path.name.casefold(): path for path in folder.iterdir() if path.is_file()}
    except OSError:
        return None
    return next((files[name + ending] for name in PICTURES for ending in (".jpg", ".jpeg", ".png")
                 if name + ending in files and files[name + ending].stat().st_size), None)


def _make(files, source):
    tags = _common_tags(files)
    title, names = _title(files, tags), []
    tags["ALBUM"] = [title]
    if len(files) > 1 and "TITLE" in tags:
        tags["TITLE"] = [_ENDING.sub("", tags["TITLE"][0]) or title]
    names = file_names(files, title)
    source = source if source in CHAPTERS else _usual_chapters(files, names)
    if source == "files" and not any(file.chapters for file in files):
        source = "each"
    size, seconds = sum(f.size for f in files), sum(f.duration for f in files)
    beside = None if any(f.has_cover for f in files) else _picture_beside(files[0].path.parent)
    covers = next((f.file_cover_size for f in files if f.has_cover), 0)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title)
    name = " ".join(name.split()).rstrip(". ")[:150] or files[0].path.stem
    book = Book(
        path=files[0].path.parent / f"{name}.joined", subfolder=files[0].subfolder, size=size,
        duration=seconds, codec=_shared((f.codec for f in files), "mixed"),
        bitrate=round(sum(f.bitrate * f.duration for f in files) / seconds) if seconds else 0,
        channels=max(f.channels for f in files),
        channel_layout=_shared(f.channel_layout for f in files),
        sample_rate=max(f.sample_rate for f in files), profile=_shared(f.profile for f in files),
        container=_shared((f.container for f in files), "mixed"),
        track_language=_shared(f.track_language for f in files),
        tags={name: list(values) for name, values in tags.items()}, file_tags=tags,
        chapters=_chapters(files, names, source), has_cover=bool(covers or beside or any(
            f.has_cover for f in files)),
        file_cover_size=beside.stat().st_size if beside else covers,
        files=files, cover_file=beside, chapters_from=source)
    book.file_has_cover = book.has_cover
    _fill_in(book)
    return book


def change(book, files, source):
    """The same book with another order or other chapters. All other edits stay."""
    if files == book.files and source == book.chapters_from:
        return book
    new = _make(files, source)
    new.tags = {name: list(values) for name, values in book.tags.items()}
    if book.new_cover is not None:
        new.set_cover(book.new_cover)
    return new


def join(books, source=""):
    """One Book of these, in this order. source is a key of CHAPTERS, or empty for the usual one.

    What was edited in the single files is an edit of the book too.
    """
    originals = []
    for book in books:
        original = replace(book, chapters=list(book.file_chapters), measured=book.measured)
        original.undo_edits()
        originals.append(original)
    joined = _make(originals, source)
    if any(book.is_edited() for book in books):
        edited = _make([copy.copy(book) for book in books], joined.chapters_from)
        joined.tags = edited.tags
        if len(edited.chapters) == len(joined.chapters):
            joined.chapters = edited.chapters
        cover = next((book.new_cover for book in books if book.new_cover is not None), None)
        if cover is not None:
            joined.set_cover(cover)
    return joined
