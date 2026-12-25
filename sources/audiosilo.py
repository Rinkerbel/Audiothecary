# SPDX-License-Identifier: GPL-3.0-or-later
"""AudioSilo Meta (https://meta.audiosilo.app) is an open database of audiobooks."""

import re

from lookup import ChapterList, Found, Source, filled, plain

ADDRESS = "https://meta.audiosilo.app"
API = ADDRESS + "/api/v1/works/"
COVERS = "https://m.media-amazon.com"
WORKS = 4           # that are looked at, because only their own page has the recordings
LANGUAGES = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "nl": "Dutch",
             "ja": "Japanese", "pt": "Portuguese", "sv": "Swedish", "da": "Danish", "no": "Norwegian",
             "fi": "Finnish", "pl": "Polish", "ru": "Russian", "zh": "Chinese", "hi": "Hindi", "ko": "Korean"}


def _names(people):
    return ", ".join(dict.fromkeys(person["name"] for person in people or [] if person.get("name")))


class AudioSilo(Source):
    name = "AudioSilo"
    version = 4
    needs = 1
    update_url = ("https://raw.githubusercontent.com/Rinkerbel/Audiothecary/main/"
                  "sources/audiosilo.py")
    about = "An open database of audiobooks, with chapters"
    icon = "https://meta.audiosilo.app/apple-touch-icon.png"
    gives = ("title", "author", "narrator", "series", "part", "GENRE", "DATE", "PUBLISHER", "LANGUAGE", "ASIN",
             "ISBN", "DESCRIPTION", "SUBTITLE", "cover")
    hosts = (ADDRESS, COVERS)
    pause = 0.3
    exact = ()
    by_people = False
    has_chapters = True

    def search(self, way, region, web):
        data = web.json(API + "search", q=way.text, limit=10) or {}
        found = []
        for work in [w for w in data.get("results") or [] if w.get("id") and w.get("kind", "work") == "work"][:WORKS]:
            found += self._recordings(web.json(API + work["id"]) or {})
        return found

    def _recordings(self, work):
        series = (work.get("series") or [{}])[0]
        genres = [genre.replace("-", " ").title() for genre in work.get("genres") or []]
        for recording in work.get("recordings") or []:
            asins = {entry.get("region"): entry.get("asin") for entry in recording.get("asin") or []}
            cover = recording.get("cover_url") or work.get("cover_url") or ""
            language = recording.get("language") or work.get("language") or ""
            yield Found(
                key=f"{work.get('id')}/recordings/{recording.get('id')}", address=f"{API}{work.get('id')}",
                minutes=int(recording.get("runtime_min") or 0),
                abridged=recording.get("abridgement") == "abridged",
                cover=cover if cover.startswith(COVERS) else "",
                values=filled({
                    "title": work.get("title"), "SUBTITLE": work.get("subtitle"),
                    "author": _names(work.get("authors")), "narrator": _names(recording.get("narrators")),
                    "series": series.get("name"), "part": series.get("position"),
                    "GENRE": "; ".join(genres), "DATE": recording.get("release_date"),
                    "PUBLISHER": recording.get("publisher"), "LANGUAGE": LANGUAGES.get(language, language),
                    "ASIN": asins.get("us") or next(iter(asins.values()), ""),
                    "ISBN": next(iter(recording.get("isbn") or []), ""),
                    "DESCRIPTION": plain(work.get("description") or "")}))

    def chapters(self, found, web):
        if not re.fullmatch(r"[\w.-]+/recordings/[\w.-]+", found.key):
            return None
        chapters = (web.json(f"{API}{found.key}/chapters") or {}).get("chapters") or []
        if not chapters:
            return None
        result = ChapterList([(chapter.get("start_ms") or 0) / 1000 for chapter in chapters],
                             [str(chapter.get("title") or "") for chapter in chapters])
        result.length = result.starts[-1] + (chapters[-1].get("length_ms") or 0) / 1000
        return result


source = AudioSilo()
