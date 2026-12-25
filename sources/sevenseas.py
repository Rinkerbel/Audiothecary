"""Seven Seas (https://sevenseasentertainment.com), for the audiobooks of its imprint Siren."""

import re
from dataclasses import replace
from difflib import get_close_matches

from lookup import (
    VOLUME, Found, LookupFailed, NeedsPerson, Source, between, filled, iso_date, one_line, plain, volume,
)

SITE = "https://sevenseasentertainment.com"
BOOKS, MEDIA = "/wp-json/wp/v2/audio_books", "/wp-json/wp/v2/media"
FIELDS = "id,link,title,content"
MOST_COVERS = 100       # that the site gives at once
SMALL = {"a", "an", "and", "in", "of", "the", "to"}      # words that say little about a book
# What comes before the description in the same part of a page.
FACTS = re.compile(r"\s*(?:Release Date|Length|Narrated by|Produced by|Story|Art by|Written|Translat|Series)\b[^.:]{0,40}:")
# The ASIN in a link to Audible, such as /pd/Some-Tale-Audiobook/B0DP3CQC6N and /pd/B0CNQ9C66F/?source_code=x.
AUDIBLE = re.compile(r"""href="\s*https?://(?:www\.)?audible\.[a-z.]+/pd/(?:[^"?/]+/)?([A-Z0-9]{10})(?=["/?#\s])""")


def _title(book):
    title = book.get("title")
    title = one_line(title.get("rendered") if isinstance(title, dict) else "")
    return " ".join(title.replace("(Audiobook)", " ").split())


def _text(part):
    """The text of a part of a page, with its paragraphs and lists."""
    part = re.sub(r"(?s)<!--.*?-->|<(script|style|audio|figure)\b.*?</\1>", " ", part)
    if re.search(r"<p\b", part):
        part = re.sub(r"\s+", " ", part)
    else:               # written without paragraphs, so the empty lines in it are what separates them
        part = re.sub(r"(?:&nbsp;|\xa0|[ \t\r])*\n(?:&nbsp;|\xa0|\s)*\n\s*", "<p>", part)
    part = re.sub(r"(?i)\s*<li\b[^>]*>\s*", "\n\u2022 ", part)
    part = re.sub(r"(?i)</?(?:p|ul|ol|div|h\d|blockquote)\b[^>]*>", "\n\n", part.replace("</li>", ""))
    return re.sub(r"\u2022 (?=\n|$)", "", plain(part)).strip()


def _description(about):
    """What comes after the facts about the book, however it is marked up."""
    start, facts = 0, True
    for paragraph in re.finditer(r"(?s)<p\b[^>]*>(.*?)</p>", about):
        text = one_line(paragraph[1])
        facts = facts and (not text or bool(FACTS.match(text)))
        # A row of small squares is between the two, on most pages.
        if facts and text or re.match(r"\u25aa(?:\s*\u25aa)+", text):
            start = paragraph.end()
    # The sample to listen to and what makes room for the shops are in elements of their own.
    return _text(re.split(r"<(?:audio|div)\b", about[start:], maxsplit=1)[0]) if start else ""


class SevenSeas(Source):
    name = "Seven Seas"
    version = 5
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/voice-converter/main/"
                  "sources/sevenseas.py")
    about = "The audiobooks of Seven Seas. No chapter names."
    icon = "https://sevenseasentertainment.com/wp-content/uploads/2017/04/cropped-SS-1-180x180.jpg"
    gives = ("title", "author", "narrator", "series", "part", "DATE", "PUBLISHER", "ASIN", "DESCRIPTION",
             "cover")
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
            return self._with_covers(found, web)
        for words in dict.fromkeys(self._words(way)):
            books = web.json(SITE + BOOKS, search=words, per_page=100, orderby="relevance",
                             _fields=FIELDS) or []
            if books := [book for book in books if isinstance(book, dict)]:
                return self._with_covers(books, web)
        return []

    def _with_covers(self, books, web):
        """The list has no pictures, but one more question gives those of all these books."""
        numbers, covers = {book.get("id"): book for book in books[:MOST_COVERS] if isinstance(book.get("id"), int)}, {}
        try:
            media = web.json(SITE + MEDIA, parent=",".join(map(str, numbers)), media_type="image", per_page=100,
                             _fields="post,source_url") if numbers else []
        except LookupFailed:
            media = []          # the books are more important
        for picture in media or []:
            if isinstance(picture, dict) and not re.search(r"/retailers?-", address := str(picture.get("source_url"))):
                # Some have the one of another volume too. The name of the right one has the same number.
                part = volume(_title(numbers.get(picture.get("post"), {}))).lstrip("0")
                fits = bool(part) and part in [n.lstrip("0") for n in re.findall(r"\d+", address.rpartition("/")[2])]
                covers.setdefault(picture.get("post"), []).append((not fits, address))
        found = [self._found(book) for book in books]
        for book, one in zip(books, found):
            if there := covers.get(book.get("id")):
                one.cover = min(there, key=lambda picture: picture[0])[1]
        return found

    @staticmethod
    def _all(web):
        books = []
        for page in range(1, 16):
            query = dict(per_page=100, page=page, orderby="title", order="asc", _fields=FIELDS)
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
        title, content = _title(book), book.get("content")
        content = content.get("rendered") if isinstance(content, dict) else ""
        return Found(key=book.get("link") or "", address=book.get("link") or "",
                     values=filled({"title": title, "part": volume(title), "DESCRIPTION": _text(content or "")}))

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
        # Some pictures of Audible lead to Amazon, where the same book has another ASIN that Audible does not know.
        asin = AUDIBLE.search(shops)
        title = one_line(between(page, 'class="topper">', "</h2>")).removeprefix("Book").lstrip(" :")
        title = " ".join(title.replace("(Audiobook)", " ").split())
        known = filled({"title": title, "part": volume(title),
                        "DESCRIPTION": _description(about)})
        return replace(
            found, minutes=minutes, cover=cover[1] if cover else found.cover,
            values={**known, **found.values, **filled({
                "author": one_line(creators[0]) if creators else "",
                "narrator": one_line(narrators[1]) if narrators else "",
                "series": re.sub(r"\s*\((?:light novel|audiobook|novel)\)$", "", series,
                                 flags=re.IGNORECASE),
                "DATE": iso_date(one_line(between(about, "Release Date:</b>", "</p>"))),
                "PUBLISHER": "Seven Seas Entertainment", "ASIN": asin[1] if asin else ""})})


source = SevenSeas()
