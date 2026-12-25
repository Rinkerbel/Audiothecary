"""Hardcover (https://hardcover.app) knows books of all kinds. It needs a key of your own, which is free."""

import re

from lookup import Found, LookupFailed, Option, Source, filled, plain

ADDRESS = "https://hardcover.app"
API = "https://api.hardcover.app/v1/graphql"
COVERS = "https://assets.hardcover.app"
SEARCH = """query Search($text: String!) {
  search(query: $text, query_type: "Book", per_page: 15, page: 1) { results } }"""
# 2 are audiobooks. The most common ones come first.
EDITIONS = """query Editions($books: [Int!]!) {
  editions(where: {book_id: {_in: $books}, reading_format_id: {_eq: 2}}, order_by: {users_count: desc}, limit: 100) {
    id book_id title subtitle asin isbn_13 audio_seconds release_date edition_format edition_information image { url }
    language { language } publisher { name } contributions { contribution author { name } } } }"""


class Hardcover(Source):
    name = "Hardcover"
    version = 2
    needs = 2
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/voice-converter/main/"
                  "sources/hardcover.py")
    about = "Books of all kinds, with every audiobook edition. Needs your own free key"
    icon = "https://assets.hardcover.app/static/logos/hardcover-logo.jpeg"
    hosts = ("https://api.hardcover.app", COVERS)
    pages = (ADDRESS,)
    options = (Option("key", "API key", True, "Make one with the scope read:catalog. Whoever has it can use "
                                              "your account, as far as its scopes allow.",
                      "https://hardcover.app/account/api"),)
    exact = ("isbn",)

    def is_ready(self):
        return bool(self.option("key"))

    def _ask(self, query, web, **values):
        key = re.sub(r"(?i)^bearer\s+", "", self.option("key"))
        if not key:
            raise LookupFailed("Hardcover needs your own key. Put it in with Settings… under Plugins.")
        if not re.fullmatch(r"[\x21-\x7e]+", key):
            raise LookupFailed("The key for Hardcover has characters in it that no key has.")
        data = web.post(API, {"query": query, "variables": values}, {"Authorization": f"Bearer {key}"}) or {}
        if data.get("errors"):
            first = data["errors"][0]
            raise LookupFailed(f"Hardcover did not accept the search: {str(first.get('message') or first)[:200]}")
        return data.get("data") or {}

    def search(self, way, region, web):
        results = (self._ask(SEARCH, web, text=way.text).get("search") or {}).get("results") or {}
        books = [hit.get("document") or {} for hit in results.get("hits") or []]
        books = {int(book["id"]): book for book in books if str(book.get("id") or "").isdigit()}
        editions = self._ask(EDITIONS, web, books=list(books)).get("editions") or [] if books else []
        found = []
        for number, book in books.items():
            general, seen = self._found(book), set()
            if way.exact and way.text in (book.get("isbns") or []):
                general.values["ISBN"] = way.text
            theirs = [self._edition(general, one) for one in editions if one.get("book_id") == number]
            if way.exact and any(one.values.get("ISBN") == way.text for one in theirs):
                theirs = [one for one in theirs if one.values.get("ISBN") == way.text]
            for one in theirs:          # the same one is sometimes there twice
                facts = (one.minutes, *sorted(one.values.items()))
                if facts not in seen:
                    seen.add(facts)
                    found.append(one)
            if not theirs:              # without an audiobook, the book itself is better than nothing
                found.append(general)
        return found

    def _found(self, book):
        series = book.get("featured_series") or {}
        name = (series.get("series") or {}).get("name") or next(iter(book.get("series_names") or []), "")
        part = book.get("featured_series_position") or series.get("position")
        if isinstance(part, float) and part.is_integer():
            part = int(part)
        return Found(
            key=str(book["id"]), address=f"{ADDRESS}/books/{book.get('slug') or ''}",
            minutes=round((book.get("audio_seconds") or 0) / 60), cover=self._cover(book.get("image")),
            values=filled({
                "title": book.get("title"), "SUBTITLE": book.get("subtitle"),
                "author": ", ".join(book.get("author_names") or []), "series": name, "part": part,
                "GENRE": "; ".join((book.get("genres") or [])[:5]), "DATE": book.get("release_date"),
                "DESCRIPTION": plain(book.get("description") or "")}))

    @staticmethod
    def _cover(image):
        address = (image or {}).get("url") or ""
        return address if address.startswith(COVERS + "/") else ""

    def _edition(self, book, edition):
        """One audiobook of a book, with what only the book has."""
        readers = [part["author"]["name"] for part in edition.get("contributions") or []
                   if "narrat" in (part.get("contribution") or "").casefold() and (part.get("author") or {}).get("name")]
        publisher, date = (edition.get("publisher") or {}).get("name"), edition.get("release_date")
        # These belong to an edition, so those of the book would be wrong.
        shared = {name: text for name, text in book.values.items() if name not in ("ISBN", "DATE")}
        values = {**shared, **filled({
            "title": edition.get("title"), "SUBTITLE": edition.get("subtitle"),
            "narrator": ", ".join(dict.fromkeys(readers)), "ASIN": edition.get("asin"), "ISBN": edition.get("isbn_13"),
            "PUBLISHER": publisher, "LANGUAGE": (edition.get("language") or {}).get("language"), "DATE": date})}
        found = Found(key=f"{book.key}/{edition.get('id')}", address=book.address,
                      minutes=round((edition.get("audio_seconds") or 0) / 60),
                      cover=self._cover(edition.get("image")) or book.cover, values=values)
        # Only newer versions of the app show this, and older ones do not mind.
        found.edition = ", ".join(filter(None, [
            edition.get("edition_format"), edition.get("edition_information"), publisher, str(date or "")[:4]]))
        return found


source = Hardcover()
