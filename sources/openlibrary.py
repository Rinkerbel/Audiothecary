# SPDX-License-Identifier: GPL-3.0-or-later
"""Open Library (https://openlibrary.org) has the tables of contents of some printed books."""

import re

from lookup import NameList, Source

ADDRESS = "https://openlibrary.org"
PAGES, PER_PAGE = 3, 100        # of the editions of a book
_NOT_READ = re.compile(
    r"(?:front |back )?cover|(?:half[ -]?)?title(?: page)?|copyright.*|(?:table of )?contents|(?:list of )?(?:illustrations|"
    r"maps|figures|tables)|also by.*|(?:other )?books by.*|about the (?:author|publisher).*|index|bibliography|"
    r"accolades|praise.*|dedication|newsletter.*|imprint", re.IGNORECASE)
_ONLY_NUMBER = re.compile(r"(?:(?:chapter|part|kapitel|chapitre|hoofdstuk)\W*)?(?:\d+|[ivxlc]+)?\W*", re.IGNORECASE)


def _seconds(text):
    """The place of an entry, if it is a time such as 00:37:05.000."""
    match = re.fullmatch(r"(\d+):(\d\d):(\d\d(?:\.\d+)?)", str(text or "").strip())
    return int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3]) if match else None


def _name(entry):
    if isinstance(entry, str):
        return entry
    label, title = (" ".join(str(entry.get(part) or "").split()) for part in ("label", "title"))
    if title and label and title.casefold() != label.casefold() and re.search(r"[^\W\dIVXLC]", label):
        return f"{label}: {title}"
    return title or label


class OpenLibrary(Source):
    name = "Open Library"
    version = 4
    needs = 2
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/Audiothecary/main/"
                  "sources/openlibrary.py")
    about = "Chapter names of some printed books"
    icon = "https://openlibrary.org/static/images/openlibrary-128x128.png"
    hosts = (ADDRESS,)
    finds_books = False
    has_names = True

    def names(self, title, author, web):
        # The site only finds a book with every word of the title, and with this author, so then with less.
        writer, short = re.split(r"[;,&]| and ", author)[0].strip(), title.split(":")[0].strip()
        found, works, by = [], [], ""
        for words, by in dict.fromkeys([(title, writer), (short, writer), (title, ""), (short, "")]):
            query = {"title": words, "limit": 2, "fields": "key,title,edition_count,author_name"}
            if by:
                query["author"] = by
            if works := (web.json(ADDRESS + "/search.json", **query) or {}).get("docs") or []:
                break
        for work in works:
            key = work.get("key") or ""
            if not re.fullmatch(r"/works/OL\w+", key):
                continue
            for page in range(min(PAGES, -(-int(work.get("edition_count") or 1) // PER_PAGE))):
                data = web.json(f"{ADDRESS}{key}/editions.json", limit=PER_PAGE, offset=page * PER_PAGE) or {}
                for edition in data.get("entries") or []:
                    found += self._list(edition, work.get("title") or "",
                                        "" if by else ", ".join((work.get("author_name") or [])[:1]))
        # Real names are worth more than numbers, and the same list is often there several times.
        found.sort(key=lambda one: sum(bool(_ONLY_NUMBER.fullmatch(name)) for name in one.names) / len(one.names))
        seen = set()
        return [one for one in found if not (tuple(one.names) in seen or seen.add(tuple(one.names)))]

    @staticmethod
    def _list(edition, title, author=""):
        entries = [entry for entry in edition.get("table_of_contents") or [] if isinstance(entry, (dict, str))]
        pairs = [(_name(entry), _seconds(entry.get("pagenum")) if isinstance(entry, dict) else None)
                 for entry in entries]
        pairs = [(name, start) for name, start in pairs if name and not _NOT_READ.fullmatch(name)]
        if len(pairs) < 3 or any(len(name) > 200 for name, _ in pairs):
            return []
        about = ", ".join(filter(None, [
            edition.get("title") or title, author and f"by {author}", *(edition.get("publishers") or [])[:1], str(edition.get("publish_date") or ""),
            *(language.get("key", "").rpartition("/")[2] for language in (edition.get("languages") or [])[:1])]))
        starts = [start for _, start in pairs]
        return [NameList(about, [name for name, _ in pairs], starts if None not in starts else [])]


source = OpenLibrary()
