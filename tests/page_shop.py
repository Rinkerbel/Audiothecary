"""A made-up site whose books are on pages, for tests of what the app does with pages: some sites want to see a person first, and
the user can save a page. None of the sources that the app comes with reads pages, but others do."""

import re

from converter.online.lookup import Found, Source, between, filled, one_line

SITE = "https://pages.test"


class PageShop(Source):
    name = "Page Shop"
    hosts = (SITE,)
    exact = ("isbn",)
    by_people = False
    has_details = reads_saved = True
    secret = r"search-[a-z0-9]{20,}"

    def search(self, way, region, web):
        return [Found(key=book["link"], address=book["link"], values={"title": book["title"]})
                for book in web.json(SITE + "/books", q=way.text) or []]

    def is_page(self, page):
        return 'id="book"' in page

    def details(self, found, web):
        page = web.page(found.address) or ""
        cover, hours = re.search(r'<img src="([^"]+)"', page), re.search(r"Hours: (\d+)", page)
        return Found(found.key, address=found.address, cover=cover[1] if cover else "", minutes=60 * int(hours[1]) if hours else 0,
                     values={**filled({"title": one_line(between(page, "<h1>", "</h1>"))}), **found.values,
                             "PUBLISHER": "Page House"})


source = PageShop()
