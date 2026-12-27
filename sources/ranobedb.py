# SPDX-License-Identifier: GPL-3.0-or-later
"""RanobeDB (https://ranobedb.org) knows light novels, also as audiobooks. Its data is under the ODbL."""

import re

from lookup import Found, Source, filled, plain, volume

ADDRESS = "https://ranobedb.org"
API = ADDRESS + "/api/v0/"
COVERS = "https://images.ranobedb.org"
LANGUAGES = {"en": "English", "ja": "Japanese", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian",
             "pt": "Portuguese", "ko": "Korean", "zh-Hans": "Chinese", "zh-Hant": "Chinese"}
_JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def _person(person, language):
    """A name as books in this language write it: Kugane Maruyama and not Maruyama Kugane."""
    name, romaji = person.get("name") or "", person.get("romaji") or ""
    if language == "ja" or not romaji:
        return name
    words = romaji.split()
    return f"{words[1]} {words[0]}" if len(words) == 2 and _JAPANESE.search(name) else romaji


def _people(editions, role, language):
    """Those of the edition in this language, or else of the original one."""
    order = sorted(editions, key=lambda edition: edition.get("lang") != language)
    for edition in order:
        names = [_person(person, language) for person in edition.get("staff") or []
                 if person.get("role_type") == role]
        if names and (role != "narrator" or edition.get("lang") == language):
            return ", ".join(dict.fromkeys(names))
    return ""


class RanobeDB(Source):
    name = "RanobeDB"
    version = 6
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/Audiothecary/main/"
                  "sources/ranobedb.py")
    about = ("Light novels, with their narrators and series. The data is from RanobeDB, under the Open Database License "
             "(ODbL)")
    icon = "https://ranobedb.org/favicon.png"
    gives = ("title", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "LANGUAGE", "ISBN",
             "DESCRIPTION", "cover")
    hosts = (ADDRESS, COVERS)
    exact = ()
    by_people = False
    has_details = True

    def search(self, way, region, web):
        data = web.json(API + "releases", q=way.text, rf="audio", limit=20) or {}
        return [self._found(release) for release in data.get("releases") or [] if release.get("id")]

    def _found(self, release, book=None):
        book, language = book or {}, release.get("lang") or ""
        title, editions = release.get("title") or "", book.get("editions") or []
        series = book.get("series") or {}
        picture = (release.get("image") or book.get("image") or {}).get("filename") or ""
        # An imprint such as Yen Audio is what Audible and the other sites call the publisher of an audiobook.
        publishers = sorted(release.get("publishers") or [], key=lambda p: p.get("publisher_type") != "imprint")
        # The genres first, then what the site calls tags.
        genres = [tag["name"] for tag in series.get("tags") or []
                  if tag.get("name") and tag.get("ttype") == "genre"]
        return Found(
            key=str(release["id"]), address=f"{ADDRESS}/release/{release['id']}",
            cover=f"{COVERS}/{picture}" if re.fullmatch(r"[\w.-]+", picture) else "",
            values=filled({
                "title": title, "author": _people(editions, "author", language),
                "narrator": _people(editions, "narrator", language),
                "series": series.get("title"), "part": volume(title) if series else "",
                "GENRE": "; ".join(genre.title() for genre in genres),
                "DATE": release.get("release_date_parsed"),
                "PUBLISHER": publishers[0].get("name") if publishers else "",
                "LANGUAGE": LANGUAGES.get(language, language), "ISBN": release.get("isbn13"),
                "DESCRIPTION": plain(book.get("description") or "")}))

    def details(self, found, web):
        release = (web.json(f"{API}release/{found.key}") or {}).get("release")
        if not release:
            return found
        books = release.get("books") or []
        book = (web.json(f"{API}book/{books[0]['id']}") or {}).get("book") if books else None
        full = self._found(release, book)
        full.cover = full.cover or found.cover
        return full


source = RanobeDB()
