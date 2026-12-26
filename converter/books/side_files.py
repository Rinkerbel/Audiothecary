"""Reads what other programs keep next to a book: metadata.json, OPF, desc.txt, reader.txt and a cover. And what this app
exported.

No window code in here.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree

from converter.audio import engine
from converter.books import library
from converter.online.lookup import one_line, plain

MOST_BYTES = 5_000_000
TEXTS = {"desc.txt": "DESCRIPTION", "description.txt": "DESCRIPTION", "reader.txt": "narrator",
         "narrator.txt": "narrator"}
PICTURES = [name + ending for name in ("cover", "folder", "front") for ending in (".jpg", ".jpeg", ".png")]


# What an exported file can say, besides a cover and chapters.
FIELDS = ("title", "SUBTITLE", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "LANGUAGE", "ASIN", "ISBN",
          "DESCRIPTION")


@dataclass
class CoverInside:
    """A cover that is in an exported file, to be used like a Path."""
    name: str
    data: bytes

    def read_bytes(self):
        return self.data


@dataclass
class Beside:
    values: dict = field(default_factory=dict)      # field: (text, name of the file)
    cover: Path | CoverInside | None = None
    chapters: list = field(default_factory=list)    # (start, name)
    chapters_from: str = ""
    problems: list = field(default_factory=list)


def _text(path):
    if path.stat().st_size > MOST_BYTES:
        raise ValueError("The file is too large.")
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _several(values):
    """Names or genres as one text, such as the app keeps them."""
    if isinstance(values, str):
        values = [values]
    names = [one_line(value.get("name", "") if isinstance(value, dict) else str(value)) for value in values or []]
    return list(dict.fromkeys(name for name in names if name))


def _series(text):
    """("The Tale", "3") of "The Tale #3"."""
    match = re.fullmatch(r"(.+?)\s*#\s*(\S+)", text.strip())
    return (match[1], match[2]) if match else (text.strip(), "")


def _json(text):
    """The metadata.json of Audiobookshelf. Its older versions kept everything under "metadata"."""
    data = json.loads(text)
    if not isinstance(data, dict):
        return {}, []
    about = {**data, **data["metadata"]} if isinstance(data.get("metadata"), dict) else data
    get = lambda name: one_line(str(about.get(name) or ""))
    series = about.get("series") or []
    series = series if isinstance(series, list) else [series]
    name, part = "", ""
    if series:
        first = series[0]
        name, part = ((str(first.get("name") or ""), str(first.get("sequence") or ""))
                      if isinstance(first, dict) else _series(str(first)))
    values = {"title": get("title"), "SUBTITLE": get("subtitle"),
              "author": ", ".join(_several(about.get("authors") or about.get("author"))),
              "narrator": ", ".join(_several(about.get("narrators") or about.get("narrator"))),
              "series": one_line(name), "part": one_line(part),
              "GENRE": engine.SEPARATOR.join(_several(about.get("genres"))),
              "DATE": get("publishedDate") or get("publishedYear"), "PUBLISHER": get("publisher"),
              "LANGUAGE": get("language"), "ASIN": get("asin"), "ISBN": get("isbn"),
              "DESCRIPTION": plain(str(about.get("description") or ""))}
    chapters = []
    for chapter in data.get("chapters") or []:
        if not isinstance(chapter, dict) or not isinstance(chapter.get("start"), (int, float)):
            return values, []
        chapters.append((float(chapter["start"]), one_line(str(chapter.get("title") or ""))))
    return values, chapters


def _opf(text):
    """The metadata.opf of calibre and others."""
    top = ElementTree.fromstring(text.encode("utf-8") if re.match(r"\s*<\?xml", text) else text)
    values, people, genres = {}, {"aut": [], "nrt": []}, []
    refined = {}
    for item in top.iter():
        if item.tag.rpartition("}")[2] == "meta" and item.get("refines"):
            refined.setdefault(item.get("refines").lstrip("#"), {})[item.get("property")] = item.text or ""
    for item in top.iter():
        name, text = item.tag.rpartition("}")[2], (item.text or "").strip()
        attributes = {key.rpartition("}")[2]: value for key, value in item.attrib.items()}
        more = refined.get(attributes.get("id", ""), {})
        if name in ("creator", "contributor"):
            role = attributes.get("role") or more.get("role") or ("aut" if name == "creator" else "")
            if role in people:
                people[role].append(one_line(text))
        elif name == "subject":
            genres.append(one_line(text))
        elif name == "identifier":
            scheme = (attributes.get("scheme") or "").casefold()
            number = re.sub(r"^(?:urn:)?(?:isbn|asin):", "", text, flags=re.IGNORECASE)
            if scheme == "isbn" or re.match(r"(?:urn:)?isbn:", text, re.IGNORECASE):
                values.setdefault("ISBN", number)
            elif scheme in ("asin", "audible", "mobi-asin", "amazon") or re.match(r"(?:urn:)?asin:", text, re.IGNORECASE):
                values.setdefault("ASIN", number)
        elif name in ("title", "subtitle", "publisher", "language", "date") and text:
            field_name = {"title": "title"}.get(name, name.upper())
            values.setdefault(field_name, one_line(text)[:10] if name == "date" else one_line(text))
        elif name == "description" and text:
            values.setdefault("DESCRIPTION", plain(text))
        elif name == "meta":
            key = attributes.get("name") or attributes.get("property") or ""
            content = one_line(attributes.get("content") or text)
            if key in ("calibre:series", "belongs-to-collection"):
                values.setdefault("series", content)
                if more.get("group-position"):
                    values.setdefault("part", more["group-position"].strip())
            elif key == "calibre:series_index":
                values.setdefault("part", re.sub(r"\.0+$", "", content))
    if values.get("DATE", "").startswith("0101"):
        del values["DATE"]          # how calibre writes that it has none
    values |= {"author": ", ".join(people["aut"]), "narrator": ", ".join(people["nrt"]),
               "GENRE": engine.SEPARATOR.join(dict.fromkeys(filter(None, genres)))}
    return values, []


def _names(folder):
    try:
        return {file.name.casefold(): file for file in folder.iterdir() if file.is_file()}
    except OSError:
        return {}


def _exported(folder, book, before):
    """(name, Record) of the exported files in the folder of a book and in the one around it that are about this book."""
    for place in (folder, folder.parent):
        if place not in before:
            before[place] = []
            for path in _names(place).values():
                try:
                    if path.suffix.lower() == ".json" and library.is_exported(path):
                        before[place].append((path.name, library.read(path), ""))
                except library.CannotRead as error:
                    before[place].append((path.name, [], str(error)))
                except OSError:
                    pass
        for name, records, problem in before[place]:
            if problem:
                yield name, None, problem
            named = [record for record in records if PureWindowsPath(record.place).name.casefold() == book.originals[0].name.casefold()
                     and library.apart(record, book) <= library.CLOSE]
            for record in (named or [record for record in records if record.fits(book)])[:1]:
                yield name, record, ""


def _take_exported(found, book, before):
    for name, record, problem in _exported(book.originals[0].parent, book, before):
        if problem:
            if problem not in found.problems:
                found.problems.append(problem)
            continue
        known = record.as_book()
        for field_name in FIELDS:
            if text := known.get(field_name).strip():
                found.values.setdefault(field_name, (text, name))
        if len(record.chapters) > 1 and not found.chapters and not library.chapters_do_not_fit(record, book):
            found.chapters, found.chapters_from = [tuple(chapter) for chapter in record.chapters], name
        if record.cover and not found.cover:
            found.cover = CoverInside(name, record.cover)


def read(book, before=None):
    """Everything that is next to this book. Files without its name only count if it is alone there.

    before is a dict for several books in a row, so that a file about all of them is read once.
    """
    folder = book.originals[0].parent
    files, own = _names(folder), {path.name.casefold() for path in book.originals}
    others = [name for name, path in files.items() if path.suffix.lower() in engine.EXTENSIONS and name not in own
              and not engine._made_beside(path, [file.name for file in files.values()])]
    stem = "" if book.files else book.path.stem.casefold()
    wanted = []
    for ending in (".json", ".metadata.json", ".opf"):
        wanted.append((stem + ending if stem else "", None))
    wanted += [(stem + ".txt" if stem else "", "DESCRIPTION")]
    if not others:
        wanted += [("metadata.json", None), ("metadata.opf", None), *TEXTS.items()]
        opf = [name for name in files if name.endswith(".opf")]
        if len(opf) == 1:
            wanted.append((opf[0], None))
    found = Beside()
    before = {} if before is None else before
    _take_exported(found, book, before)
    exported = {name for name, *_ in before.get(folder, ())}
    for name, tag in dict.fromkeys(wanted):
        path = files.get(name)
        if not path or path.name in exported:
            continue
        try:
            text, chapters = _text(path), []
            if tag:
                values = {tag: plain(text) if tag == "DESCRIPTION" else one_line(text)}
            else:
                values, chapters = _opf(text) if name.endswith(".opf") else _json(text)
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError,
                ElementTree.ParseError) as error:
            found.problems.append(f"{path.name} could not be read. {error}")
            continue
        for field_name, value in values.items():
            if value.strip():
                found.values.setdefault(field_name, (value.strip(), path.name))
        if chapters and not found.chapters and not engine.chapter_problem(chapters, book.duration):
            found.chapters, found.chapters_from = chapters, path.name
    pictures = [stem + ending for ending in (".jpg", ".jpeg", ".png")] if stem else []
    pictures += PICTURES if not others else []
    found.cover = found.cover or next((files[name] for name in pictures if name in files), None)
    return found
