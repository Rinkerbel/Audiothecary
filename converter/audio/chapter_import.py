"""Reads chapters, or only their names, from an e-book, a cue sheet or a list. No window code in here."""

import csv
import html
import io
import json
import posixpath
import re
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

# Another copy of the book is also a file with chapters, but ffprobe reads those.
KINDS = (".epub", ".cue", ".csv", ".tsv", ".txt", ".json")
MOST_BYTES, MOST = 20_000_000, 5_000
FIRST = 40          # words of a chapter that are kept
# What an e-book lists that is hardly ever read aloud.
_NOT_READ = re.compile(
    r"(?:front |back )?cover(?: page| image)?|(?:half[ -]?)?title(?: page)?|copyright.*|(?:table of )?contents(?: page)?|"
    r"toc|(?:colou?r )?(?:inserts?|gallery|galleries|illustrations?)|(?:colou?r|character) (?:pages?|illustrations?)|"
    r"newsletter.*|(?:yen|j-novel|seven seas).*newsletter.*|also by.*|books? by.*|other (?:books|titles|series).*|"
    r"about the (?:author|publisher|illustrator|translator).*|landmarks|index|bibliography|imprint|"
    r"titelseite|impressum|inhalt(?:sverzeichnis)?|umschlag|landkarte|maps?", re.IGNORECASE)


class CannotRead(Exception):
    """The message can be shown to the user."""


@dataclass
class Found:
    names: list
    starts: list = field(default_factory=list)      # in seconds, or empty if there are only names
    left_out: list = field(default_factory=list)    # entries of an e-book that are probably not read
    openings: list = field(default_factory=list)    # the first words of each chapter of an e-book, or empty


def read(path):
    kind = path.suffix.lower()
    if kind not in KINDS:
        raise CannotRead(f"{path.name} is not a kind of file with chapters that the app knows.")
    try:
        if kind == ".epub":
            found = _epub(path)
        else:
            if path.stat().st_size > MOST_BYTES:
                raise CannotRead(f"{path.name} is too large.")
            found = {".cue": _cue, ".json": _json}.get(kind, _list)(_text(path.read_bytes()))
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError, TypeError, AttributeError,
            RuntimeError, NotImplementedError, csv.Error) as error:
        raise CannotRead(f"{path.name} could not be read. {error}") from None
    if not found.names:
        raise CannotRead(f"There are no chapters in {path.name}.")
    if len(found.names) > MOST:
        raise CannotRead(f"There are too many chapters in {path.name}.")
    found.names = [" ".join(name.split()) for name in found.names]
    if found.starts:
        order = sorted(zip(found.starts, found.names), key=lambda chapter: chapter[0])
        found.starts, found.names = [start for start, _ in order], [name for _, name in order]
    return found


def _text(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def seconds(text):
    """1:02:03.45, 62:03 or 90.5, or None."""
    match = re.fullmatch(r"(?:(?:(\d+):)?(\d+):)?(\d+(?:[.,]\d*)?)", text.strip())
    if not match:
        return None
    return int(match[1] or 0) * 3600 + int(match[2] or 0) * 60 + float(match[3].replace(",", "."))


# ---------------------------------------------------------------- lists

def _cue(text):
    names, starts, name = [], [], ""
    in_track = False
    for line in text.splitlines():
        line = line.strip()
        if re.match(r"TRACK\s", line, re.IGNORECASE):
            in_track, name = True, ""
        elif in_track and (match := re.match(r'TITLE\s+(?:"(.*)"|(.*))$', line, re.IGNORECASE)):
            name = match[1] if match[1] is not None else match[2]
        elif in_track and (match := re.match(r"INDEX\s+0*1\s+(\d+):(\d+):(\d+)", line, re.IGNORECASE)):
            minutes, second, frames = map(int, match.groups())
            names.append(name)
            starts.append(minutes * 60 + second + frames / 75)
    if len(re.findall(r"(?im)^\s*FILE\s", text)) > 1:
        return Found(names)         # the times begin again in every file
    return Found(names, starts)


def _json(text):
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("chapters") or []
    names, starts = [], []
    for chapter in data:
        if isinstance(chapter, str):
            names.append(chapter)
            continue
        names.append(str(chapter.get("title") or chapter.get("name")
                         or (chapter.get("tags") or {}).get("title") or ""))
        for key, unit in (("startOffsetMs", 1000), ("start_ms", 1000), ("startMs", 1000), ("start_time", 1),
                          ("startTime", 1), ("start", 1)):
            if chapter.get(key) is not None:
                value = seconds(str(chapter[key]))
                if value is not None:
                    starts.append(value / unit)
                break
    return Found(names, starts if len(starts) == len(names) else [])


def _list(text):
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return Found([])
    # A name, or a time with a name, on every line: "0:12:30 The second chapter".
    timed = [re.match(r"\s*[\[(]?((?:\d+:)?\d+:\d\d(?:[.,]\d+)?)[\])]?(?:\s*[-–—|,;:]\s*|\s+)(.*)", line)
             for line in lines]
    if all(timed) and not any(re.search(r"[,;\t]\s*\"?\d+:\d\d", match[2]) for match in timed):
        return Found([match[2].strip().strip('"') for match in timed], [seconds(match[1]) for match in timed])
    for between in "\t;,":
        rows = [[cell.strip() for cell in row]
                for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=between)]
        if min(map(len, rows)) < 2:
            continue
        body = rows if any(seconds(cell) is not None for cell in rows[0]) else rows[1:]
        columns = range(min(map(len, rows)))
        times = [c for c in columns if body and all(seconds(row[c]) is not None for row in body)]
        # A column with only the numbers of the chapters is no time.
        times = [c for c in times if [seconds(row[c]) for row in body] not in (
            list(range(len(body))), list(range(1, len(body) + 1)))] or times
        texts = [c for c in columns if c not in times]
        if times and texts:
            name = max(texts, key=lambda c: sum(len(row[c]) for row in body))
            starts = [seconds(row[times[0]]) for row in body]
            title = rows[0][times[0]].casefold() if body is not rows else ""
            if re.search(r"\bms\b|milli", title.replace("_", " ")):
                starts = [start / 1000 for start in starts]
            return Found([row[name] for row in body], starts)
    return Found(lines)


# ---------------------------------------------------------------- e-books

def _name(element):
    return element.tag.rpartition("}")[2]


def _all(element, name):
    return [child for child in element.iter() if _name(child) == name]


def _epub(path):
    with zipfile.ZipFile(path) as book:
        def part(name):
            info = book.getinfo(urllib.parse.unquote(name))
            if info.file_size > MOST_BYTES:
                raise CannotRead(f"{path.name} is too large.")
            return book.read(info)

        container = ElementTree.fromstring(part("META-INF/container.xml"))
        package = _all(container, "rootfile")[0].get("full-path")
        folder = posixpath.dirname(package)
        items = _all(ElementTree.fromstring(part(package)), "item")
        names, base = [], ""
        for item in items:
            place = posixpath.normpath(posixpath.join(folder, item.get("href") or ""))
            if "nav" in (item.get("properties") or "").split():
                names, base = _from_nav(_text(part(place))), place
            elif item.get("media-type") == "application/x-dtbncx+xml" and not names:
                names, base = _from_ncx(ElementTree.fromstring(part(place))), place
            if names and "nav" in (item.get("properties") or "").split():
                break
        entries = [(" ".join(name.split()), link) for name, link in names if name.strip()]
        read = [entry for entry in entries if not _NOT_READ.fullmatch(entry[0])] or entries
        openings = _openings(read[:MOST], lambda link: _text(part(posixpath.normpath(posixpath.join(posixpath.dirname(base), link)))))
    left_out = [name for name, _ in entries if _NOT_READ.fullmatch(name)]
    return Found([name for name, _ in read], left_out=left_out if len(left_out) < len(entries) else [], openings=openings)


def _openings(entries, page):
    """The first words of every chapter, without its name. Empty where they cannot be found, because the names are enough."""
    found, pages = [], {}
    for name, link in entries:
        file, _, mark = link.partition("#")
        try:
            if file and file not in pages:
                pages[file] = re.sub(r"<(head|style|script)\b.*?</\1>", " ", page(file), flags=re.DOTALL | re.IGNORECASE)
            text = pages.get(file, "")
        except (KeyError, OSError, CannotRead, RuntimeError, NotImplementedError, zipfile.BadZipFile):
            text = pages[file] = ""
        if mark and (at := re.search(rf"""<[^>]*\b(?:id|name)\s*=\s*["']{re.escape(urllib.parse.unquote(mark))}["'][^>]*>""", text)):
            text = text[at.end():]
        words = html.unescape(re.sub(r"<[^>]+>", " ", text[:20_000])).split()
        words = [word for word in words if re.search(r"\w", word)]
        plain = [re.sub(r"\W", "", word).casefold() for word in words]
        title = [word for word in (re.sub(r"\W", "", word).casefold() for word in name.split()) if word]
        if title and plain[:len(title)] == title:
            words = words[len(title):]
        found.append(" ".join(words[:FIRST]))
    return found if any(found) else []


def _from_ncx(tree):
    """(name, link) of the table of contents of EPUB 2."""
    found = []
    for point in _all(tree, "navPoint"):
        label = next((child for child in point if _name(child) == "navLabel"), None)
        link = next((child for child in point if _name(child) == "content"), None)
        if label is not None:
            found.append(("".join(label.itertext()), (link.get("src") or "") if link is not None else ""))
    return found


def _from_nav(page):
    """(name, link) of the table of contents of EPUB 3. Read as text, because named characters are no valid XML."""
    for nav in re.findall(r"<(?:\w+:)?nav\b([^>]*)>(.*?)</(?:\w+:)?nav>", page, re.DOTALL | re.IGNORECASE):
        if re.search(r"""type\s*=\s*["'][^"']*\btoc\b""", nav[0]):
            return [(html.unescape(re.sub(r"<[^>]+>", "", entry)),
                     html.unescape(link[1]) if (link := re.search(r"""href\s*=\s*["']([^"']*)""", tag)) else "")
                    for tag, entry in re.findall(r"<(?:a|span)\b([^>]*)>(.*?)</(?:a|span)>\s*(?=</li|<ol)", nav[1],
                                                 re.DOTALL | re.IGNORECASE)]
    return []


def beside(paths):
    """The files with chapters that are next to a book, e-books first."""
    found = []
    for folder in dict.fromkeys(path.parent for path in paths):
        try:
            found += [file for file in folder.iterdir()
                      if file.suffix.lower() in (".epub", ".cue") and file.is_file()]
        except OSError:
            pass
    return sorted(found, key=lambda file: (file.suffix.lower() != ".epub", file.name.casefold()))
