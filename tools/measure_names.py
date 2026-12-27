"""Measures how well the app reads tags from the names of files and folders, without a pattern.

    python tools/measure_names.py [--wrong] [--empty]

It reads two sets of names. The first is tests/file_names.txt, written by hand. The second is made here: the ways in
which programs and people name audiobooks, each with a number of made-up books. For every field that a name has, the
reading is right, empty or wrong. Wrong is the worst, because nobody looks at a field that is filled in. --wrong and
--empty list those names.
"""

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from converter.audio.engine import Book
from converter.books import name_parser

FIELDS = {"title": "title", "author": "author", "narrator": "narrator", "series": "series", "part": "part", "year": "DATE",
          "genre": "GENRE", "publisher": "PUBLISHER", "asin": "ASIN", "isbn": "ISBN"}
ROOT_FOLDER = Path("/books")


def book_of(name):
    """The Book for a name as file_names.txt writes it: dropped folder > folders/file, with a / at the end for a folder
    of files."""
    outside, _, inside = name.rpartition(" > ") if " > " in name else ("", "", name)
    outside, inside = outside.strip(), inside.strip()
    several = inside.endswith("/")
    parts = inside.strip("/").split("/")
    folders = Path(*parts[:-1]) if several or len(parts) > 1 else Path()
    if several:
        folders = Path(*parts)
        book = Book(ROOT_FOLDER / outside / folders / "01.joined", folders)
        book.files = [Book(ROOT_FOLDER / outside / folders / f"{number:02}.mp3", folders) for number in (1, 2)]
        return book
    return Book(ROOT_FOLDER / outside / folders / f"{parts[-1]}.m4b", folders)


def written(path=ROOT / "tests" / "file_names.txt"):
    """[(name, {field: (the right values, whether it may stay empty)}, whether it is read well)] of the file."""
    found = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, _, wanted = line.partition("  =>  ")
        fields = {}
        for one in wanted.split(" ; "):
            key, _, text = one.partition("=")
            fields[FIELDS[key.strip(" ?")]] = [value.strip() for value in text.split(" | ")], key.strip().endswith("?")
        found.append((re.sub(r"\s+>\s+", " > ", name.lstrip("! ").strip()), fields, not line.startswith("!")))
    return found


def _bare(name, text):
    text = " ".join(text.casefold().split())
    return re.sub(r"^0+(?=\d)", "", text) if name == "part" else text


def judge(wanted, read):
    """Field: "right", "empty" or "wrong", for every field that is wanted or read."""
    found = {}
    for name in {*wanted, *read}:
        values, may_be_empty = wanted.get(name, ([], True))
        if not read.get(name):
            found[name] = "right" if may_be_empty else "empty"
        else:
            found[name] = "right" if _bare(name, read[name]) in (_bare(name, value) for value in values) else "wrong"
    return found


# ---------------------------------------------------------------- made names

# author, series, part, title, year, narrator. All made up, each with something that is hard to read.
BOOKS = [("Maren Holt", "The Harbour Lanterns", "1", "Low Water", "1994", "Josef Lind"),
         ("Tobias Wren", "Ember Road", "2", "A Quiet Kind of Storm", "2011", "Ann Lee"),
         ("Ilse van der Meer", "Saltmarsh", "10", "Nine Bells", "2019", "Cliff Kirk"),
         ("J. R. Halloway", "The Clockmaker's Apprentice", "3", "1887", "2003", "Dara O'Neill"),
         ("Kugo Tanemura", "Reborn as a Lighthouse Keeper", "12", "The 7th Lamp", "2021", "Pim de Vries"),
         ("Zorath", "Gate of Ash", "0.5", "Before the Gate", "2016", "Hanne Sørensen"),
         ("Ann Lee & Bo Kim", "Tales", "4", "Salt & Iron", "2008", "R. C. Marsh"),
         ("Sam Ortega", "Room 9", "2", "Station Twelve", "1999", "Lena Brandt"),
         ("Penny Marsh", "Penny Marsh Investigates", "7", "Ash-Wednesday", "2014", "Tom Okoye"),
         ("Hanne Sørensen", "Tidewater", "21", "The Long Way Home, Again", "2023", "Maren Holt")]

# The name, with / between folders and the dropped folder before " > ". After " :: ", what the title is read as, if not {t},
# with " | " between two that are both right. " ?series" at the end: the series may stay empty.
# With _ in front, the name has underscores for its spaces.
WITH_SERIES = """
Library > {a}/{s}/Vol {p} - {y} - {t} {{{n}}}/{t}
Library > {a}/{s}/{p} - {t}/{t}
Library > {a}/{s}/Book {p} - {t}/Audiobook
Library > {a}/{s}/{p}. {t}/{t}
Library > {a}/{s}/{y} - Book {p} - {t}/{t}
Library > {a}/{s}/{y} - {t} - Volume {p}/{t}
Library > {a}/{s}/{p} - {t}/
Library > {a}/{s}/{t}/{t}
Books > {t} [{id}]/{t}꞉ {s}, Book {p} [{id}]
Books > {a}/{s}/{t} [{id}]/{t} [{id}]
Books > {a}/{s}/{pp}. {t}/{t}
{t}_ {s}, Book {p}
{t}_ {s}, Book {p} (Unabridged)
Plex > {a}/{s}/{y} - {t} [{s} {p}]/{t} ({y}) [{s} {p}]
Plex > {a}/{s}/{y} - {t} [{s} {p}]/{t} ({y}) [{s} {p}] - pt01
{a} - {s} {pp} - {t} ({y}) [{isbn}] {{64Kbps}}
Media > {a}/{s}/{t} ({s} #{p})/{t} ({s} #{p}) (01)
Media > {a}/{s}/{pp} {t} ({y})/{pp} {t}
Media > {a}/{s}/Book {p} - {t}({y})/Book {p} - {t}
Media > {a}/{s}/Book {p} - {t} {{{n}}}/Book {p} - {t} {{{n}}}
Media > {a}/{s}/{p}. {t} (Book {p}) - {y} (Narrated - {n})
Media > {s}/{p} - {t}/{t}
{a} - {s} {pp} - {t}
{a} - {s} #{p} - {t}
{a} - {s} Book {p} - {t}
{a} - {s}, Book {p} - {t}
{a} - {s} - Book {p} - {t}
{a} - {s} - {pp} - {t}
{a} - [{s} {pp}] - {t}
{a} - {t} ({s}, Book {p})
{a} - {t} ({s} #{p})
{a} - {t} [{s} {p}]
{a} - {t} - {s} Book {p}
{a} - {s} - {t} :: {t} | {s} - {t} ?series
{s} {pp} - {t}
{s} - {pp} - {t}
{s} Book {p} - {t}
{s}, Book {p} - {t}
{s} #{p} - {t}
{s} {pp} - {t} - {a}
{t} ({s}, Book {p})
{t} ({s} #{p})
{t} ({s} Book {p})
{t} - {s} Book {p}
{a} - {s} {pp} - {t} (Unabridged)
{a} - {s} {pp} - {t} - read by {n}
{a} - {s} {pp} - {t} ({y}) [M4B]
_{a} - {s} {pp} - {t}
Books > {a}/{s} {pp} - {t}
Books > {a}/{s}/{s} {pp} - {t}
Books > {a}/{s}/{a} - {s} {pp} - {t}
Books > {a} - {s}/{pp} - {t}
Books > {s}/{pp} - {t}
Books > {s}/{s} {pp} - {t}
Books > {a}/{s}/{pp} - {t}
Books > {a}/{s}/{pp} {t}
{s} {pp} - {t}/
Books > {a}/{s}/{s} {pp} - {t}/
{s}, Vol. {p} :: {s}, Vol. {p}
{s}, Vol. {p} (light novel) :: {s}, Vol. {p}
{s}_ Volume {p} :: {s}: Volume {p}
Books > {a}/{s}, Vol. {p} :: {s}, Vol. {p}
Books > {a}/{s}/{s}, Vol. {p} :: {s}, Vol. {p}
{a} - {s}, Vol. {p} :: {s}, Vol. {p}
{a} - {s} {pp} - {t} (ungekürzt)
{s} - Band {p} - {t}
{s} - Deel {p} - {t}
{a} - {s} - Tome {p} - {t}
"""
ALONE = """
Library > {a}/{t}/{t}
Library > {a}/{t} {{{n}}}/Audiobook
Library > {a}/{y} - {t}/{t}
Library > {a}/{t}
Library > {a}/{t}/
Books > {t} [{id}]/{t} [{id}]
{t}
{a} - {t}
{t} - {a}
Books > Audiobook/{a}/{t}/{t}
Plex > {a}/{y} - {t}/{t} ({y})
{a} - {t} ({y}) [{isbn}] {{128Kbps}}
Media > {a}/{t}/{a} - {t}
Media > {a}/{t}({y})/{t}
{t} by {a}
{a} - {t} (Unabridged)
{a} - {t} [Unabridged] [64kbps] [M4B]
{a} - {t} ({y})
{a} - {y} - {t}
{a} - {t} - read by {n}
{a} - {t} (read by {n})
{a} - {t} - Audiobook
_{a} - {t}
{t} (Unabridged)
{t} ({y})
{t} [{id}]
{t} {{{n}}}
Books > {a}/{a} - {t}
Books > {a} - {t}/{t}
Books > {a} - {t}/audiobook
{a} - {t} > {t}
{a} - {t}/
Books > Audiobooks/{a} - {t}
{a} - {t} - gelesen von {n}
{a} - {t} (Hörbuch)
"""
PLACES = {"a": "author", "s": "series", "p": "part", "pp": "part", "t": "title", "y": "DATE", "n": "narrator", "id": "ASIN",
          "isbn": "ISBN"}


def made():
    """[(name, wanted)] as written() gives them, for every way of naming with every book."""
    found = []
    for ways in (WITH_SERIES, ALONE):
        for way in filter(None, map(str.strip, ways.splitlines())):
            way, _, title = way.partition(" :: ")
            title, unsure, _ = title.partition(" ?series")
            for number, (author, series, part, name, year, narrator) in enumerate(BOOKS):
                values = {"a": author, "s": series, "p": part, "pp": part.zfill(4 if "." in part else 2), "t": name, "y": year,
                          "n": narrator, "id": f"B0{number}XKQ2M7R", "isbn": f"97812345678{number}7"}
                used = {PLACES[place] for place in re.findall(r"\{(\w+)\}", way.replace("{{", "").replace("}}", ""))}
                wanted = {field: ([values[place]], False) for place, field in PLACES.items() if field in used}
                if title:
                    wanted["title"] = [one.format(**values) for one in title.split(" | ")], False
                if unsure:
                    wanted["series"] = wanted["series"][0], True
                name = way.format(**values)
                found.append((name[1:].replace(" ", "_") if way.startswith("_") else name, wanted))
    return found


def read(name):
    return name_parser.guess(book_of(name))


def measure(cases):
    """(a Counter of (field, result), the names with their fields that are empty or wrong)."""
    counts, lines = Counter(), []
    for name, wanted, *_ in cases:
        got = read(name)
        results = judge(wanted, got)
        counts.update(results.items())
        counts["names", "right" if set(results.values()) <= {"right"} else "wrong" if "wrong" in results.values() else "empty"] += 1
        for field, result in sorted(results.items()):
            if result != "right":
                lines.append((result, name, field, got.get(field, ""), " | ".join(wanted.get(field, ([], 0))[0])))
    return counts, lines


def table(counts):
    rows = [f"{'':10} {'right':>6} {'empty':>6} {'wrong':>6}"]
    for field in ["names", *dict.fromkeys(FIELDS.values())]:
        numbers = [counts[field, result] for result in ("right", "empty", "wrong")]
        if sum(numbers):
            rows.append(f"{field.lower():10} " + " ".join(f"{number:6}" for number in numbers)
                        + f"   {100 * numbers[0] / sum(numbers):5.1f} % right, {100 * numbers[2] / sum(numbers):4.1f} % wrong")
    return "\n".join(rows)


if __name__ == "__main__":
    for heading, cases in (("Written by hand", written()), ("Every way of naming, with every made-up book", made())):
        counts, lines = measure(cases)
        print(f"{heading}: {len(cases)} names\n{table(counts)}\n")
        for result, name, field, got, wanted in lines:
            if f"--{result}" in sys.argv:
                print(f"  {result}  {name}\n         {field}: read “{got}”, is “{wanted}”")
