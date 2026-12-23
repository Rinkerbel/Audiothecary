"""Asks every lookup source for a book that it is known to have, and says what no longer works.

    python check_sources.py

A site can change without anything changing here, so this is worth doing every week, from a PC at home:
some sites refuse the computers of GitHub and other clouds. For every source it prints one of these:

    works       the search, and what else the source has, gave what it should
    CHANGED     the site answered, but something is missing or the source had an error
    blocked     the site wants to see a person, or could not be reached. That says nothing about the
                source.
    untested    it needs settings, or it knows none of the usual books and has none in BOOKS yet

It takes every file in the folder "sources", so a new source is checked without any change here. One
that is also in BOOKS is checked more thoroughly.

It only fails if a source is CHANGED.
"""

import sys
import traceback
from pathlib import Path

import lookup
import source_files

# name of the file: what to search for, and what the best result must have
BOOKS = {
    "audnexus.py": ("B08G9PRS1K", ["title", "author", "narrator", "DATE", "ASIN", "cover"]),
    "yenpress.py": ("Overlord", ["title", "author", "narrator", "ISBN", "DATE", "cover"]),
    "sevenseas.py": ("Mushoku Tensei", ["title", "author", "narrator", "DATE", "cover"]),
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
    # Not every version of the app has these three.
    if not getattr(source, "is_ready", lambda: True)():
        return "untested", "it needs settings, such as a key of your own"
    region = next(iter(source.regions), "")
    for title, author in WELL_KNOWN:
        if getattr(source, "finds_books", True):
            results = lookup.search(source, lookup.typed(title, source), region, fresh=True)
            if results and (name := lookup.details(source, results[0]).values.get("title")):
                return "works", f"{name} (only a simple check, because it is not in BOOKS)"
        elif lists := source.names(title, author, lookup.Web(source, fresh=True)):
            return "works", f"{len(lists[0].names)} chapter names of {title} (only a simple check)"
    return "untested", "it knows none of the well-known books, so add one to BOOKS in check_sources.py"


def outcome(name, source):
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
    folder, problems = Path(__file__).resolve().parent / "sources", {}
    sources = {Path(sys.modules[type(source).__module__].__file__).name: source
               for source in source_files.load(folder, problems=problems).values()}
    rows = [(name, "CHANGED", f"cannot be loaded: {text}") for name, text in problems.items()]
    rows += [(name, *outcome(name, source)) for name, source in sources.items()]
    for name, result, text in rows:
        print(f"SOURCE {name}: {result} - {text}")
    return any(result == "CHANGED" for _, result, _ in rows)


if __name__ == "__main__":
    sys.exit(main())
