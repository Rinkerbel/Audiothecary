# SPDX-License-Identifier: GPL-3.0-or-later
"""Audnexus (https://audnex.us) knows the audiobooks of Audible's stores."""

import re

from lookup import ChapterList, Found, Source, filled, plain

ADDRESS = "https://api.audnex.us"
COVERS = "https://m.media-amazon.com"


def _names(people):
    """Names in one text, without translators and others, listed like "Name - translator"."""
    names = [str(person.get("name") or "").strip() for person in people or []]
    main = [name for name in names if name and not re.search(r"\s[-–—]\s", name)]
    return ", ".join(dict.fromkeys(main))


class Audnexus(Source):
    name = "Audnexus"
    version = 5
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/Audiothecary/main/"
                  "sources/audnexus.py")
    about = "The audiobooks of Audible, with chapter names"
    gives = ("title", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "LANGUAGE", "ASIN",
             "ISBN", "DESCRIPTION", "SUBTITLE", "COPYRIGHT", "cover")
    hosts = (ADDRESS, COVERS)
    # Every store has its own books, and often another ASIN for the same one.
    regions = {"us": "Audible US", "uk": "Audible UK", "ca": "Audible Canada",
               "au": "Audible Australia", "de": "Audible Germany", "fr": "Audible France",
               "es": "Audible Spain", "it": "Audible Italy", "in": "Audible India",
               "jp": "Audible Japan"}
    pause = 0
    exact = ("asin", "isbn")
    has_chapters = True

    def search(self, way, region, web):
        if way.exact != "asin":
            data = web.json(ADDRESS + "/books/search", q=way.text, region=region) or []
            books = [book for book in data if isinstance(book, dict)]
            for book in books:
                if book.get("asin"):        # it is the same record that /books/ gives
                    web.know(book, f"{ADDRESS}/books/{book['asin']}", region=region)
            return [self._found(book, region) for book in books]
        for place in dict.fromkeys([way.region, region, *self.regions]):
            if place in self.regions:
                if book := web.json(f"{ADDRESS}/books/{way.text}", region=place):
                    return [self._found(book, place)]
        return []

    def page_of(self, found):
        """The data of Audnexus. Audible itself asks for a login and changes the store."""
        if found.region in self.regions and re.fullmatch(r"\w{10}", found.key):
            return f"{ADDRESS}/books/{found.key}?region={found.region}"
        return ""

    def _found(self, book, region):
        series = book.get("seriesPrimary") or {}
        # The genres first, then the finer ones, which are called tags.
        genres = sorted(book.get("genres") or [], key=lambda g: g.get("type") != "genre")
        cover = book.get("image") or ""
        start, dot, kind = cover.rpartition(".")
        return Found(
            key=book.get("asin") or "", region=region,
            minutes=int(book.get("runtimeLengthMin") or 0),
            abridged=book.get("formatType") == "abridged", cover=cover,
            thumbnail=f"{start}._SL160_{dot}{kind}" if cover.startswith(COVERS) else "",
            values=filled({
                "title": book.get("title"), "author": _names(book.get("authors")),
                "narrator": _names(book.get("narrators")), "series": series.get("name"),
                "part": series.get("position"),
                "GENRE": "; ".join(dict.fromkeys(g["name"] for g in genres if g.get("name"))),
                "DATE": (book.get("releaseDate") or "")[:10],
                "PUBLISHER": book.get("publisherName"),
                "LANGUAGE": (book.get("language") or "").title(), "ASIN": book.get("asin"),
                "DESCRIPTION": plain(book.get("summary") or book.get("description")),
                "SUBTITLE": book.get("subtitle"), "ISBN": book.get("isbn"),
                "COPYRIGHT": book.get("copyright")}))

    def chapters(self, found, web):
        data = web.json(f"{ADDRESS}/books/{found.key}/chapters", region=found.region) or {}
        chapters = data.get("chapters") or []
        found = ChapterList([(c.get("startOffsetMs") or 0) / 1000 for c in chapters],
                            [str(c.get("title") or "") for c in chapters],
                            (data.get("brandIntroDurationMs") or 0) / 1000,
                            data.get("isAccurate") is not False)
        found.outro = (data.get("brandOutroDurationMs") or 0) / 1000
        found.length = (data.get("runtimeLengthMs") or 0) / 1000
        return found


source = Audnexus()
