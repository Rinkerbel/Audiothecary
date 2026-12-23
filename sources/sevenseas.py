"""Seven Seas (https://sevenseasentertainment.com), for the audiobooks of its imprint Siren."""

import re
from dataclasses import replace
from difflib import get_close_matches

from lookup import (
    VOLUME, Found, LookupFailed, NeedsPerson, Source, between, filled, iso_date, one_line, volume,
)

SITE = "https://sevenseasentertainment.com"


BOOKS = "/wp-json/wp/v2/audio_books"
SMALL = {"a", "an", "and", "in", "of", "the", "to"}      # words that say little about a book
# What comes before the description in the same part of a page.
FACTS = re.compile(r"\s*(?:Release Date|Length|Narrated by|Produced by|Story|Art by|Written)\b")


def _title(book):
    title = book.get("title")
    title = one_line(title.get("rendered") if isinstance(title, dict) else "")
    return " ".join(title.replace("(Audiobook)", " ").split())


def _isbn(page):
    """The name of the audio sample starts with the ISBN."""
    for number in re.findall(r"/(97[89]\d{10})_[^\"'<>/]*\.mp3", page):
        if sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(number)) % 10 == 0:
            return number
    return ""


def _description(about):
    paragraphs = re.findall(r"<p\b([^>]*)>(.*?)</p>", about, re.DOTALL)
    texts = [one_line(text) for _, text in paragraphs]
    marked = [text for (kind, _), text in zip(paragraphs, texts) if "wp-block-paragraph" in kind]
    if not marked:
        # A row of small squares is between the facts and the description.
        last = max((i for i, text in enumerate(texts) if "\u25aa" in text or FACTS.match(text)),
                   default=-1)
        marked = texts[last + 1:]
    return "\n\n".join(filter(None, marked))


class SevenSeas(Source):
    name = "Seven Seas"
    version = 3
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/voice-converter/main/"
                  "sources/sevenseas.py")
    about = "The audiobooks of Seven Seas. No chapter names."
    hosts = (SITE,)
    exact = ()
    by_people = False
    searching = "The first search reads the list of all its audiobooks."
    has_details = reads_saved = True

    def search(self, way, region, web):
        """Looks in the list of all audiobooks, because the search of the site needs exact words."""
        try:
            found = self._fitting(way.text, self._all(web))
        except NeedsPerson:
            raise
        except LookupFailed:
            found = []
        if found:
            return [self._found(book) for book in found]
        for words in dict.fromkeys(self._words(way)):
            books = web.json(SITE + BOOKS, search=words, per_page=100, orderby="relevance",
                             _fields="link,title") or []
            if books := [book for book in books if isinstance(book, dict)]:
                return [self._found(book) for book in books]
        return []

    @staticmethod
    def _all(web):
        books = []
        for page in range(1, 16):
            query = dict(per_page=100, page=page, orderby="title", order="asc", _fields="link,title")
            try:
                more = web.json(SITE + BOOKS, **query) or []
            except LookupFailed:
                if not books:
                    raise
                more = []       # the site refuses a page after the last one
                web.know(more, SITE + BOOKS, **query)
            books += [book for book in more if isinstance(book, dict)]
            if len(more) < 100:
                break
        return books

    @staticmethod
    def _fitting(text, books):
        """The books with most of these words, also if some are spelled a little differently."""
        def split(text):
            return re.findall(r"\w+", text.casefold().replace("'", "").replace("’", ""))
        words = split(VOLUME.sub(" ", text))
        words = [word for word in words if not word.isdecimal() and word not in SMALL] or words
        titles = [set(split(VOLUME.sub(" ", _title(book)))) - {"audiobook"} for book in books]
        known, whole = set().union(*titles), sum(map(len, words))
        alike = {word: {word, *get_close_matches(word, known, 5, 0.8),
                        *(k for k in known if len(word) > 2 and k.startswith(word))}
                 for word in set(words)}
        return [book for book, title in zip(books, titles)
                if whole and sum(len(w) for w in words if alike[w] & title) >= 0.7 * whole]

    @staticmethod
    def _words(way):
        """The site only finds books with every word exactly as it is written.

        So there must be no punctuation, and "Vol. 1" instead of "Vol. 01".
        """
        volume_too = re.sub(r"\b0+(?=\d)", "", way.text)
        for text in (volume_too, VOLUME.sub(" ", way.text)):
            words = re.findall(r"[^\s,:;()\[\]–—]+", text)
            yield " ".join(w for w in words if len(w) > 1 or w.isdecimal()) or way.text

    def _found(self, book):
        title = _title(book)
        return Found(key=book.get("link") or "", address=book.get("link") or "",
                     values=filled({"title": title, "part": volume(title)}))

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
        narrators = re.search(r"Narrated by:?</(?:b|strong)>:?(.*?)(?:<br|</p>)", about,
                              re.DOTALL)
        series = one_line(re.sub(r".*>", "", between(about, "Series:", "</a>"), flags=re.DOTALL))
        cover = re.search(r'<img[^>]* src="([^"]+)"', between(page, 'id="volume-cover"', "</div>"))
        shops = page.partition('id="single-book-retailers"')[2]
        # The picture of Audible can also lead to Amazon.
        asin = re.search(r"audible\.com/pd/[^\"]*?/([A-Z0-9]{10})\b", page) or re.search(
            r'<a\b[^>]*href="[^"]*amazon\.com/[^"]*?dp/([A-Z0-9]{10})\b[^"]*"[^>]*>\s*'
            r'<img\b[^>]*alt="Audible"', shops)
        title = one_line(between(page, 'class="topper">', "</h2>")).removeprefix("Book").lstrip(" :")
        title = " ".join(title.replace("(Audiobook)", " ").split())
        known = filled({"title": title, "part": volume(title),
                        "DESCRIPTION": _description(about)})
        return replace(
            found, minutes=minutes, cover=cover[1] if cover else "",
            values={**known, **found.values, **filled({
                "author": one_line(creators[0]) if creators else "",
                "narrator": one_line(narrators[1]) if narrators else "",
                "series": re.sub(r"\s*\((?:light novel|audiobook|novel)\)$", "", series,
                                 flags=re.IGNORECASE),
                "DATE": iso_date(one_line(between(about, "Release Date:</b>", "</p>"))),
                "PUBLISHER": "Seven Seas Entertainment", "ASIN": asin[1] if asin else "",
                "ISBN": _isbn(page)})})


source = SevenSeas()
