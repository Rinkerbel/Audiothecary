"""Hardcover (https://hardcover.app) knows books of all kinds. It needs a key of your own, which is free."""

import re

from lookup import Found, LookupFailed, Option, Source, filled, plain

ADDRESS = "https://hardcover.app"
API = "https://api.hardcover.app/v1/graphql"
COVERS = "https://assets.hardcover.app"
SEARCH = """query Search($text: String!) {
  search(query: $text, query_type: "Book", per_page: 15, page: 1) { results } }"""
EDITIONS = """query Editions($book: Int!) {
  editions(where: {book_id: {_eq: $book}, reading_format_id: {_eq: 2}}, order_by: {users_count: desc}, limit: 30) {
    id title subtitle asin isbn_13 audio_seconds release_date image { url } language { language } publisher { name }
    contributions { contribution author { name } } } }"""


class Hardcover(Source):
    name = "Hardcover"
    version = 1
    needs = 2
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/voice-converter/main/"
                  "sources/hardcover.py")
    about = "Books of all kinds. Needs your own free key"
    hosts = ("https://api.hardcover.app", COVERS)
    pages = (ADDRESS,)
    options = (Option("key", "API key", True, "Make one with the scope read:catalog. Whoever has it can use "
                                              "your account, as far as its scopes allow.",
                      "https://hardcover.app/account/api"),)
    exact = ("isbn",)
    has_details = True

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
        found = []
        for hit in results.get("hits") or []:
            book = hit.get("document") or {}
            if str(book.get("id") or "").isdigit():
                result = self._found(book)
                if way.exact and way.text in (book.get("isbns") or []):
                    result.values["ISBN"] = way.text
                found.append(result)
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

    def details(self, found, web):
        """With what its audiobook says, because the book itself is about every edition."""
        editions = self._ask(EDITIONS, web, book=int(found.key)).get("editions") or []
        if not editions:
            return found
        seconds = found.minutes * 60
        # The length in the search is that of one of them. Without one, the most common edition is first.
        best = min(editions, key=lambda e: abs((e.get("audio_seconds") or 0) - seconds)) if seconds else editions[0]
        readers = [part["author"]["name"] for part in best.get("contributions") or []
                   if "narrat" in (part.get("contribution") or "").casefold() and (part.get("author") or {}).get("name")]
        values = {**found.values, **filled({
            "narrator": ", ".join(dict.fromkeys(readers)), "ASIN": best.get("asin"), "ISBN": best.get("isbn_13"),
            "PUBLISHER": (best.get("publisher") or {}).get("name"),
            "LANGUAGE": (best.get("language") or {}).get("language"), "DATE": best.get("release_date")})}
        return Found(key=found.key, address=found.address, minutes=round((best.get("audio_seconds") or 0) / 60),
                     cover=self._cover(best.get("image")) or found.cover, values=values)


source = Hardcover()
