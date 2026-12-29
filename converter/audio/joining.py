"""Makes one book of several files: which belong together, in what order, with what tags.

How their sound is joined is in engine.py.
"""

import copy
import json
import os
import re
from dataclasses import replace
from pathlib import Path

from converter.audio.engine import OPENING_NAME, Book, _fill_in, from_the_start, is_known_as, real
from converter.books.name_parser import take_marks

# Where the chapters of the book come from.
CHAPTERS = {"files": "Merge the chapters of the files", "each": "One chapter for each file",
            "none": "No chapters"}
_WORD = r"(?:part|track|dis[ck]|cd|file|section|side|teil|deel|titel|partie|piste|parte)"
# "Some Tale - Part 3", "Some Tale (Track 03 of 12)" or "Some Tale 03"
_ENDING = re.compile(rf"(?:[\s,_:;.(\[–-]+{_WORD})?[\s,_:;.#(\[–-]+\d+(?:\s*(?:of|/|von|van|de)\s*\d+)?"
                     r"[\s)\]]*$", re.IGNORECASE)
_NO_NAME = re.compile(rf"[\s\d_.#()\[\]–-]*(?:{_WORD}[\s\d_.#()\[\]–-]*|(?:of|/)[\s\d()\[\]]*)*",
                      re.IGNORECASE)
# "Chapter 5 (continued)" and "Chapter 5, part 2"
_CONTINUED = re.compile(r"[\s,_:;.(\[–-]+(?:continue[ds]|continuation|cont(?:['’]?d)?)[\s.)\]]*$",
                        re.IGNORECASE)
_PART = re.compile(r"[\s,_:;.(\[–-]+(?:part|pt|teil|deel|partie|parte)[\s.]*(\d+)"
                   r"(?:\s*(?:of|/|von|van|de)\s*\d+)?[\s)\]]*$", re.IGNORECASE)
_NUMBERED = re.compile(r".*?\bchapter\s*(\d+)|\D{0,20}?(\d+)", re.IGNORECASE)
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
    """Whether the tags make it worth to wait for the other files of the folder."""
    return bool(book.tag("ALBUM") and place(book) and book.path.suffix.lower() != ".m4b")


def _words(text):
    return re.findall(r"\d+(?:[.,]\d+)?|[^\W\d_]+", re.sub(r"['’`´]", "", text.casefold()))


def _is_volume(word):
    """Longer numbers are years."""
    return bool(re.fullmatch(r"\d{1,3}(?:[.,]\d{1,2})?", word))


def part_of_volume(path):
    """(name, number) of a file such as "Some Tale 2.mp3" in a folder such as "Series 01 - Some Tale", or None.

    The folder has the number of the volume already, so the one of the file can only be its part. In a folder that is only
    called "Some Tale", the same files can be the volumes of a series.
    """
    if path.suffix.lower() == ".m4b" or not (ending := _ENDING.search(path.stem)):
        return None
    name, folder = _words(path.stem[:ending.start()]), _words(take_marks(path.parent.name, {}))
    if name == folder:      # the files have the whole name of the folder
        name = next((name[at + 1:] for at, word in enumerate(name) if _is_volume(word)), [])
    before = folder[:-len(name)] if name and folder[-len(name):] == name else []
    # Two numbers are several volumes, such as "Series 1-3 - Some Tale".
    if not before or not _is_volume(before[-1]) or any(map(_is_volume, before[:-1])):
        return None
    return tuple(name), int(re.search(r"\d+", ending[0])[0])


def parts_of_volume(books):
    """Whether these files with the same name from part_of_volume() are one book, however long they are. It is not if a part
    is missing, or if the tags say that they are several books."""
    if len(books) < 2 or sorted(part_of_volume(book.path)[1] for book in books) != list(range(1, len(books) + 1)):
        return False

    def different(value):
        return len({tuple(_words(value(book))) for book in books} - {()}) > 1
    return not (different(lambda book: _ENDING.sub("", book.tag("ALBUM")))
                or different(lambda book: book.tag("ALBUMARTIST", "ARTIST"))
                or different(lambda book: f"{book.series} {book.part}")
                or different(lambda book: book.get("ASIN")) or different(lambda book: book.get("ISBN")))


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
        for path in [path for entry in self.joined for path in entry["files"]] + sum(self.apart, []):
            is_known_as(path, path)     # they were looked up before, and a drive can be slow or gone

    @staticmethod
    def _keys(paths):
        return {os.path.normcase(real(path)) for path in paths}

    def _forget(self, paths):
        keys = self._keys(paths)
        self.joined = [entry for entry in self.joined if not keys & self._keys(entry["files"])]
        self.apart = [entry for entry in self.apart if not keys & self._keys(entry)]

    def forget(self, book):
        self._forget(book.originals)
        self._save()

    def join(self, book):
        self._forget(book.originals)
        self.joined.append({"files": [str(real(path)) for path in book.originals],
                            "chapters": book.chapters_from})
        self._save()

    def separate(self, book):
        self._forget(book.originals)
        self.apart.append([str(real(path)) for path in book.originals])
        self._save()

    def about(self, paths):
        """What is remembered of these files, for put()."""
        keys = self._keys(paths)
        return ([entry for entry in self.joined if keys & self._keys(entry["files"])],
                [entry for entry in self.apart if keys & self._keys(entry)])

    def put(self, paths, what):
        self._forget(paths)
        self.joined += what[0]
        self.apart += what[1]
        self._save()

    def groups(self):
        """The files of every book that the user joined."""
        return [list(entry["files"]) for entry in self.joined]

    def move(self, places):
        """{path before: path now} of the same files."""
        now = {os.path.normcase(real(old)): str(real(new)) for old, new in places.items()}
        if not any(key in now for paths in [*(entry["files"] for entry in self.joined), *self.apart] for key in self._keys(paths)):
            return
        for paths in [*(entry["files"] for entry in self.joined), *self.apart]:
            paths[:] = [now.get(os.path.normcase(real(path)), path) for path in paths]
        self._save()

    def _save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps({"joined": self.joined, "apart": self.apart},
                                        ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)

    def waits(self, book):
        """Whether the other files of the folder have to be known before this one is shown."""
        key = os.path.normcase(real(book.path))
        return may_belong(book) or bool(part_of_volume(book.path)) or any(
            key in self._keys(entry["files"]) for entry in self.joined)

    def arrange(self, books):
        """The books in the files of a folder: as the user chose, or else as it is clear."""
        by_key, found = {os.path.normcase(real(b.path)): b for b in books}, []
        for entry in self.joined:
            keys = [os.path.normcase(real(path)) for path in entry["files"]]
            if all(key in by_key for key in keys):
                found.append(join([by_key.pop(key) for key in keys], entry.get("chapters", "")))
        apart = set().union(*map(self._keys, self.apart))
        groups, volumes = {}, {}
        for key, book in by_key.items():
            name = (book.path.parent, book.tag("ALBUM").casefold())
            groups.setdefault(name if may_belong(book) and key not in apart else key, []).append(book)
        for group in groups.values():
            if belong_together(group):
                found.append(join(in_order(group)))
                continue
            for book in group:
                key = os.path.normcase(real(book.path))
                part = part_of_volume(book.path) if key not in apart else None
                volumes.setdefault((book.path.parent, part[0]) if part else key, []).append(book)
        for group in volumes.values():
            # The names say the order here, because tracks can start again in every file.
            found += [join(in_order(group, "name"))] if parts_of_volume(group) else group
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
    if all(part_of_volume(file.path) for file in files):
        return _ENDING.sub("", files[0].path.stem).strip()      # the folder has the series and its number too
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
    if with_chapters(files):
        return "files"
    return "none" if all(_NO_NAME.fullmatch(name) for name in names) else "each"


def _own_chapters(file):
    """Without the opening that is not in the file itself: in a book of several files, that belongs to the chapter before it."""
    chapters = file.chapters[1:] if file.has_opening and file.chapters[:1] == [(0, OPENING_NAME)] else file.chapters
    return [(max(0, at), text) for at, text in chapters if at < file.duration or not file.duration]


def with_chapters(files):
    """How many of the files have chapters of their own."""
    return sum(bool(_own_chapters(file)) for file in files)


def _goes_on(last, first):
    """How the first chapter of a file continues the last one before it, and the name for both.

    "said" is Chapter 5 (continued), "part" is Chapter 5, part 2, and "same" is the same name.
    """
    last, first = " ".join(last.split()), " ".join(first.split())
    if last and last.casefold() == first.casefold():
        return "same", last
    before, now = _CONTINUED.sub("", last), _CONTINUED.sub("", first)
    if now and now != first and now.casefold() == before.casefold():
        return "said", before
    old, new = _PART.search(before), _PART.search(now)
    name = before[:old.start()] if old else before
    if new and name and name.casefold() == now[:new.start()].casefold() and (
            int(new[1]) == (int(old[1]) if old else 1) + 1):
        return "part", name
    return "", ""


def _number(name):
    match = _NUMBERED.match(name)
    return int(match[1] or match[2]) if match else None


def _continued(inside, title):
    """The places in this list of chapters for each file where one goes on in the next file.

    Gives the name of the whole chapter for the number of the file in which it goes on.
    """
    found, restarts, real_parts = {}, False, False
    for chapters in inside:     # parts that are chapters of their own also within a file
        texts = [text for _, text in chapters]
        real_parts |= any(_goes_on(a, b)[0] == "part" for a, b in zip(texts, texts[1:]))
    for number in range(1, len(inside)):
        if not inside[number - 1] or not inside[number]:
            continue
        last, (at, first) = inside[number - 1][-1][1], inside[number][0]
        old, new = _number(last), _number(first)
        if new is not None:         # the numbers start again in every file
            restarts |= old is not None and new < old or new == 1 and number > 1
        how, name = _goes_on(last, first)
        if how and at < 1 and (how == "said" or name.casefold() != title.casefold()):
            found[number] = how, name
    # Names such as "Chapter 1" in every file say nothing.
    all_one = len(found) == len(inside) - 1 and all(len(chapters) == 1 for chapters in inside)
    return {number: name for number, (how, name) in found.items() if how == "said" or not (
        all_one or how == "part" and real_parts
        or how == "same" and restarts and _number(name) is not None)}


def _chapters(files, names, source, title):
    """The chapters of the book, and how many of them go on in the next file."""
    if source != "files":
        starts = [sum(file.duration for file in files[:n]) for n in range(len(files))]
        return (list(zip(starts, names)) if source == "each" else []), 0
    inside = [_own_chapters(file) for file in files]
    goes_on = _continued(inside, title)
    found, start, long = [], 0, set()
    for number, (file, name, chapters) in enumerate(zip(files, names, inside)):
        if chapters:
            # The first one of a file often begins a little later than the file.
            chapters[0] = (0 if chapters[0][0] < 1 else chapters[0][0], chapters[0][1] or name)
        else:
            chapters = [(0, name)]
        if number in goes_on:
            found[-1] = (found[-1][0], goes_on[number])
            long.add(len(found))
            chapters = chapters[1:]
        found += [(start + at, text) for at, text in chapters]
        start += file.duration
    return from_the_start(found), len(long)


def preview(files, source):
    """How many chapters the book would get, and how many of them go on in the next file."""
    title = _title(files, _common_tags(files))
    chapters, goes_on = _chapters(files, file_names(files, title), source, title)
    return len(chapters), goes_on


def _picture_beside(folder):
    try:
        files = {path.name.casefold(): path for path in folder.iterdir() if path.is_file()}
    except OSError:
        return None
    return next((files[name + ending] for name in PICTURES for ending in (".jpg", ".jpeg", ".png")
                 if name + ending in files and files[name + ending].stat().st_size), None)


def _make(files, source, picture=()):
    """picture is the one beside the files and its size, if that is known."""
    tags = _common_tags(files)
    title, names = _title(files, tags), []
    tags["ALBUM"] = [title]
    if len(files) > 1 and "TITLE" in tags:
        tags["TITLE"] = [_ENDING.sub("", tags["TITLE"][0]) or title]
    names = file_names(files, title)
    source = source if source in CHAPTERS else _usual_chapters(files, names)
    if source == "files" and not with_chapters(files):
        source = "each"
    size, seconds = sum(f.size for f in files), sum(f.duration for f in files)
    if not picture:
        beside = None if any(f.has_cover for f in files) else _picture_beside(files[0].path.parent)
        picture = beside, beside.stat().st_size if beside else 0
    beside, beside_size = picture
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
        chapters=_chapters(files, names, source, title)[0], has_cover=bool(covers or beside or any(
            f.has_cover for f in files)),
        file_cover_size=beside_size if beside else covers,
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


def join(books, source="", picture=()):
    """One Book of these, in this order. source is a key of CHAPTERS, or empty for the usual one.

    What was edited in the single files is an edit of the book too.
    """
    originals = []
    for book in books:
        original = replace(book, chapters=list(book.file_chapters), measured=book.measured)
        original.undo_edits()
        originals.append(original)
    joined = _make(originals, source, picture)
    if any(book.is_edited() for book in books):
        edited = _make([copy.copy(book) for book in books], joined.chapters_from, picture)
        joined.tags = edited.tags
        # If the files have none left, it would name one for each file instead.
        joined.chapters = edited.chapters if edited.chapters_from == joined.chapters_from else []
        cover = next((book.new_cover for book in books if book.new_cover is not None), None)
        if cover is not None:
            joined.set_cover(cover)
    return joined
