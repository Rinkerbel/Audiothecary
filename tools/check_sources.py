"""Asks every lookup source for a book that it is known to have, and says what no longer works.

    python tools/check_sources.py
    python tools/check_sources.py ../audiothecary-extra-sources checks the files in that folder instead
    python tools/check_sources.py --ask-key also asks you for keys, such as the one of Hardcover

A key that you type is not saved, and only shown if the hidden line stays empty.

A site can change without anything changing here, so this is worth doing now and then. Do it
from a computer at home, because some sites refuse those of clouds. For every source it prints one of these:

    works       the search, and what else the source has, gave what it should
    CHANGED     the site answered, but something is missing or the source had an error
    blocked     the site wants to see a person, or could not be reached. That says nothing about the
                source.
    untested    it needs settings, or it knows none of the usual books and has none in BOOKS yet

It takes every file in the folder "sources", or in the other one, so a new source is checked without any change here. One
that is also in BOOKS is checked more thoroughly.

It only fails if a source is CHANGED.
"""

import getpass
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from converter.online import lookup, source_files

# name of the file: what to search for, and what the best result must have
BOOKS = {
    "audnexus.py": ("B08G9PRS1K", ["title", "author", "narrator", "DATE", "ASIN", "cover"]),
    "yenpress.py": ("Overlord", ["title", "author", "narrator", "ISBN", "DATE", "cover"]),
    "sevenseas.py": ("Mushoku Tensei", ["title", "author", "narrator", "DATE", "cover"]),
    "ranobedb.py": ("Overlord", ["title", "author", "narrator", "ISBN", "DATE", "cover"]),
    "hardcover.py": ("The Martian", ["title", "author", "narrator", "DATE", "cover"]),
}
# For every other source: one of these must be there. They are of different kinds, because many
# sites only have some.
WELL_KNOWN = [("Project Hail Mary", "Andy Weir"), ("The Hobbit", "J.R.R. Tolkien"),
              ("Overlord", "Kugane Maruyama"), ("Mushoku Tensei", "Rifujin na Magonote")]


def check(source, text, wanted):
    """What happened, and an explanation."""
    region = next(iter(source.regions), "")
    results = lookup.search(source, lookup.typed(text, source), region, fresh=True)
    if not results:
        return "CHANGED", f"found nothing for {text!r}"
    found = lookup.details(source, results[0])
    there = {**found.values, "cover": found.cover}
    problems = [f"no {name}" for name in wanted if not there.get(name)]
    if source.has_chapters:
        chapters = source.chapters(found, lookup.Web(source, fresh=True))
        if not chapters or not chapters.names:
            problems.append("no chapters")
    if problems:
        return "CHANGED", f"{found.values.get('title', text)!r}: " + ", ".join(problems)
    return "works", found.values["title"]


def check_new(source):
    """The same for a source that is not in BOOKS: whether it knows any well-known book."""
    region = next(iter(source.regions), "")
    for title, author in WELL_KNOWN:
        if source.finds_books:
            results = lookup.search(source, lookup.typed(title, source), region, fresh=True)
            if results and (name := lookup.details(source, results[0]).values.get("title")):
                return "works", f"{name} (only a simple check, because it is not in BOOKS)"
        elif lists := source.names(title, author, lookup.Web(source, fresh=True)):
            return "works", f"{len(lists[0].names)} chapter names of {title} (only a simple check)"
    return "untested", "it knows none of the well-known books, so add one to BOOKS in check_sources.py"


def ask_for_keys(source):
    """Not every console can paste into a hidden line, so after an empty one it asks once more in the open."""
    for option in source.options:
        text = getpass.getpass(f"{option.label} for {source.name} (Enter to skip): ").strip()
        if not text:
            text = input("Nothing arrived. Paste it here, where it can be seen, or Enter to skip: ").strip()
        source.set_to[option.name] = text
        print(f"{len(text)} characters arrived." if text else "Skipped.")


def outcome(name, source):
    if not source.is_ready():
        return "untested", "it needs settings, such as a key of your own"
    try:
        return check(source, *BOOKS[name]) if name in BOOKS else check_new(source)
    except lookup.NeedsPerson as error:
        return "blocked", str(error)
    except lookup.LookupFailed as error:
        # These come from the connection. Everything else is about what the site answered.
        away = any(words in str(error) for words in (
            "cannot be reached", "in time", "too many requests", "has a problem at the moment"))
        return "blocked" if away else "CHANGED", str(error)
    except Exception as error:
        traceback.print_exc()
        return "CHANGED", f"{type(error).__name__}: {error}"


def main():
    others = [text for text in sys.argv[1:] if not text.startswith("--")]
    folder, problems = Path(others[0]).resolve() if others else ROOT / "sources", {}
    sources = {Path(sys.modules[type(source).__module__].__file__).name: source
               for source in source_files.load(folder, problems=problems).values()}
    if "--ask-key" in sys.argv[1:]:
        for source in sources.values():
            ask_for_keys(source)
    rows = [(name, "CHANGED", f"cannot be loaded: {text}") for name, text in problems.items()]
    rows += [(name, *outcome(name, source)) for name, source in sources.items()]
    for name, result, text in rows:
        print(f"SOURCE {name}: {result} - {text}")
    return any(result == "CHANGED" for _, result, _ in rows)


if __name__ == "__main__":
    sys.exit(main())
