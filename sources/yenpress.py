# SPDX-License-Identifier: GPL-3.0-or-later
"""Yen Press (https://yenpress.com), for the audiobooks of Yen Audio."""

import html
import re
from dataclasses import replace

from lookup import Found, LookupFailed, Source, between, filled, iso_date, one_line, volume

SITE = "https://yenpress.com"
SEARCH = "https://enterprise-search.yenpress.com"
PICTURES = "https://images.yenpress.com"


class YenPress(Source):
    name = "Yen Press"
    version = 5
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/Audiothecary/main/"
                  "sources/yenpress.py")
    about = "The audiobooks of Yen Audio. No lengths or chapter names."
    icon = "https://yenpress.com/images/favicon.png"
    gives = ("title", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "ISBN",
             "DESCRIPTION", "cover")
    hosts = (SITE, SEARCH, PICTURES)
    by_people = False
    has_details = True
    secret = r"search-[a-z0-9]{20,}"        # every page has the key of the search in it

    def search(self, way, region, web):
        # The site gives every visitor this key for its search.
        key = re.search(r"search-[a-z0-9]{20,}", web.page(SITE + "/search", keep=False) or "")
        if not key:
            raise LookupFailed("The search of Yen Press has changed, so it cannot be used.")
        answer = web.post(
            SEARCH + "/api/as/v1/engines/yenpress/search.json",
            {"query": way.text, "filters": {"all": [{"type": "books-audio"}]}, "precision": 2,
             "search_fields": {"isbn": {"weight": 10}, "title": {"weight": 5}},
             "page": {"size": 10, "current": 1}},
            {"Authorization": f"Bearer {key[0]}"}) or {}
        books = [{name: str(value.get("raw") or "") for name, value in book.items()
                  if isinstance(value, dict)} for book in answer.get("results") or []]
        return [self._found(book) for book in books]

    def _found(self, book):
        title = one_line(book.get("title"))
        # The lines of a description are broken in the middle of sentences.
        parts = re.split(r"\n\s*\n", book.get("description", ""))
        return Found(
            key=book.get("isbn", ""), address=SITE + book.get("url", ""),
            cover=book.get("image", ""), thumbnail=book.get("image", ""),
            values=filled({"title": title, "part": volume(title), "ISBN": book.get("isbn"),
                           "DESCRIPTION": "\n\n".join(map(one_line, parts))}))

    def details(self, found, web):
        page = web.page(found.address)
        if not page:
            return found

        def about(label):
            return one_line(between(between(page, f">{label}</span>", "</div>"), ">", "</p>"))

        def people(label):
            names = re.findall(rf">{label}:\s*<span>(.*?)</span>", page, re.DOTALL)
            return ", ".join(dict.fromkeys(map(one_line, names)))

        # The menu of the site has links to all genres too, but with another class.
        genres = re.findall(r'href="/genres\?[^"]*" class="white-label">(.*?)</a>', page,
                            re.DOTALL)
        # The addresses of the pictures are signed, so take the largest one that the page has.
        covers = [html.unescape(address) for address in re.findall(
            rf'"({re.escape(PICTURES)}/imgs/{re.escape(found.key)}\.[^"]+)"', page)]
        width = lambda address: int((re.search(r"[?&]w=(\d+)", address) or [0, 0])[1])
        return replace(found, cover=max(covers, key=width, default=found.cover), values={
            **found.values, **filled({
                "author": people("Author"), "narrator": people("Read by"),
                "series": about("Series").removesuffix("(audio)"),
                "GENRE": "; ".join(dict.fromkeys(filter(None, map(one_line, genres)))),
                "DATE": iso_date(about("Release Date")), "PUBLISHER": about("Imprint")})})


source = YenPress()
