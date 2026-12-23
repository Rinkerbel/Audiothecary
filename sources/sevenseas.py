"""Seven Seas (https://sevenseasentertainment.com), for the audiobooks of its imprint Siren."""

import re
from dataclasses import replace

from lookup import Found, Source, between, filled, iso_date, one_line, plain, volume

SITE = "https://sevenseasentertainment.com"


class SevenSeas(Source):
    name = "Seven Seas"
    version = 1
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/voice-converter/main/"
                  "sources/sevenseas.py")
    about = "The audiobooks of Seven Seas. No ISBNs or chapter names."
    hosts = (SITE,)
    exact = ()
    by_people = False
    has_details = reads_saved = True

    def search(self, way, region, web):
        # It looks for every word as it is written, so punctuation would get in the way.
        words = " ".join(re.findall(r"[^\s,:;()\[\]]+", way.text))
        books = web.json(SITE + "/wp-json/wp/v2/audio_books", search=words, per_page=10,
                         _fields="link,title,content") or []
        return [self._found(book) for book in books if isinstance(book, dict)]

    def _found(self, book):
        title = one_line((book.get("title") or {}).get("rendered"))
        title = " ".join(title.replace("(Audiobook)", " ").split())
        return Found(key=book.get("link") or "", address=book.get("link") or "",
                     values=filled({"title": title, "part": volume(title),
                                    "DESCRIPTION": plain((book.get("content") or {})
                                                         .get("rendered"))}))

    def is_page(self, page):
        return 'id="volume-meta"' in page

    def details(self, found, web):
        page = web.page(found.address)
        if not page:
            return found
        about = between(page, 'id="volume-meta"', 'id="single-book-retailers"')
        # The author comes first, then the artists.
        creators = re.findall(r'class="creator">(.*?)</span>', about, re.DOTALL)
        length = re.search(r"Length:</b>\s*(?:(\d+)\s*hrs?)?\s*(?:(\d+)\s*min)?", about)
        minutes = int(length[1] or 0) * 60 + int(length[2] or 0) if length else 0
        narrators = re.search(r"Narrated by:?</strong>:?(.*?)(?:<br|</p>)", about, re.DOTALL)
        series = one_line(re.sub(r".*>", "", between(about, "Series:", "</a>"), flags=re.DOTALL))
        cover = re.search(r'<img[^>]* src="([^"]+)"', between(page, 'id="volume-cover"', "</div>"))
        asin = re.search(r"audible\.com/pd/[^\"]*?/([A-Z0-9]{10})\b", page)
        title = one_line(between(page, 'class="topper">', "</h2>")).removeprefix("Book:")
        title = " ".join(title.replace("(Audiobook)", " ").split())
        text = [one_line(p) for p in re.findall(r'<p class="wp-block-paragraph">(.*?)</p>', about,
                                                re.DOTALL)]
        known = filled({"title": title, "part": volume(title),
                        "DESCRIPTION": "\n\n".join(filter(None, text))})
        return replace(
            found, minutes=minutes, cover=cover[1] if cover else "",
            values={**known, **found.values, **filled({
                "author": one_line(creators[0]) if creators else "",
                "narrator": one_line(narrators[1]) if narrators else "",
                "series": re.sub(r"\s*\((?:light novel|audiobook|novel)\)$", "", series,
                                 flags=re.IGNORECASE),
                "DATE": iso_date(one_line(between(about, "Release Date:</b>", "</p>"))),
                "PUBLISHER": "Seven Seas Entertainment", "ASIN": asin[1] if asin else ""})})


source = SevenSeas()
