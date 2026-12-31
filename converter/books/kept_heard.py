"""Keeps every piece that speech recognition heard while it looks for chapters, so that nothing has to be heard twice if the
app or the computer stops halfway.

Every book has a small file of its own in the data folder. It only saves time, so it can be deleted. One more file has the
searches that were not finished, because the list of books shows those and cannot read a large file for every book.
"""

import json
import os
import threading
import time
from dataclasses import astuple, dataclass, replace

from converter.audio.listening import Spot
from converter.audio.pauses import Pause
from converter.audio.speech import Heard
from converter.books.transcripts import file_name

VERSION = 1         # for when speech recognition gets other settings, so that it hears something else
DAYS = 60           # after which nobody goes on with it
folder = None       # the app says where. Without one, nothing is kept
VOICELESS = "voiceless"     # the stretches without speech, among the names of what listened
LANGUAGE = "language"       # and the language that was worked out, or "" if that did not work
GAPS = "gaps"       # and where each of them listened again because words were missing, as {name: {(start, end)}}
NOT_FINISHED = "not finished.txt"       # no .json, because that is what the files of the books are


@dataclass(frozen=True)
class Stopped:
    """A search for the chapters of a book that did not get to its end."""
    model: str              # what listened last, as the user knows it
    engines: tuple          # the names of all that listened, as in memory. The last one is that model
    found: int | None = None        # how many chapters there were until then, or None if nobody could count them

    def __str__(self):
        found = "" if self.found is None else (f" It found {self.found or 'no'} chapter{'' if self.found == 1 else 's'} until then.")
        return f"The search with {self.model} was not finished.{found}"


_lock = threading.Lock()    # the search tells it from its own thread
_searches = {}              # {folder: {name of the file of a book: (size, duration, Stopped)}}


def _all_stopped():
    if folder not in _searches:
        found = {}
        try:
            for name, (size, duration, model, engines, count) in json.loads(
                    (folder / NOT_FINISHED).read_text(encoding="utf-8")).items():
                if (folder / name).exists():        # without it, there is nothing to go on with
                    found[name] = size, duration, Stopped(str(model), tuple(engines), count)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        _searches[folder] = found
    return _searches[folder]


def stopped(book):
    """The Stopped of a book, or None if the last search was finished or there was none."""
    if folder is None or book.path is None:
        return None
    with _lock:
        if not (every := _all_stopped()):       # the usual case, and the list asks for every book
            return None
        size, duration, found = every.get(file_name(book), (None, 0, None))
    return found if size == book.size and abs(duration - book.duration) <= 0.01 else None


def _keep_stopped(book, found):
    if folder is None or book.path is None:
        return
    with _lock:
        every, name = _all_stopped(), file_name(book)
        if found is None and name not in every:
            return
        every.pop(name, None)
        if found:
            every[name] = book.size, book.duration, found
        try:
            folder.mkdir(parents=True, exist_ok=True)
            new = folder / "not finished.tmp"
            new.write_text(json.dumps({name: [size, duration, *astuple(one)] for name, (size, duration, one) in every.items()},
                                      ensure_ascii=False), encoding="utf-8")
            os.replace(new, folder / NOT_FINISHED)
        except OSError:
            pass            # it is only shown until the app closes


def begins(book, model, engine, goes_on=True, keeps=True):
    """A search counts as not finished from its start, because nothing can tell it when the computer goes off. Gives the names
    of the other engines whose pieces it goes on with: with another model only if goes_on. Without keeps, it only gives those,
    for a look at what there is."""
    before = stopped(book)
    # The same model under another name has another language now, so what it heard before is not to be trusted.
    if before and (engine != before.engines[-1] if before.model == model else not goes_on):
        before = None
    others = tuple(name for name in before.engines if name != engine) if before else ()
    if keeps:
        _keep_stopped(book, Stopped(model, (*others, engine), before.found if before else None))
    return others


def counted(book, chapters):
    """How many chapters the search had until it was stopped."""
    if before := stopped(book):
        _keep_stopped(book, replace(before, found=chapters))


def finished(book):
    _keep_stopped(book, None)


def load(book, memory):
    """Adds what was heard in this book before to memory, which is {name of what listened: {Spot: text}}."""
    if folder is None or book.path is None:
        return
    try:
        kept = json.loads((folder / file_name(book)).read_text(encoding="utf-8"))
        # With another size it is another file, and files that are joined in another way have another length.
        if kept["version"] != VERSION or kept["size"] != book.size or abs(kept["duration"] - book.duration) > 0.01:
            return
        found = {name: {Spot(*spot): Heard.of(text, words and [tuple(word) for word in words]) for spot, text, words in pieces}
                 for name, pieces in kept["heard"].items()}
        language = kept.get(LANGUAGE)
        parts = [Pause(*part) for part in kept[VOICELESS]] if kept.get(VOICELESS) else None
        gaps = {name: {tuple(gap) for gap in some} for name, some in (kept.get(GAPS) or {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return
    for name, pieces in found.items():
        memory[name] = {**pieces, **memory.get(name, {})}
    for name, some in gaps.items():
        memory.setdefault(GAPS, {}).setdefault(name, set()).update(some)
    if isinstance(language, str):
        memory.setdefault(LANGUAGE, language)
    if parts:
        memory.setdefault(VOICELESS, parts)


def save(book, memory):
    if folder is None or book.path is None:
        return
    heard = {name: [[[spot.listen, spot.mark, spot.length], str(text), getattr(text, "words", None)]
                    for spot, text in pieces.items()] for name, pieces in memory.items() if name not in (VOICELESS, LANGUAGE, GAPS)}
    kept = {"version": VERSION, "book": str(book.path), "size": book.size, "duration": book.duration, "heard": heard,
            LANGUAGE: memory.get(LANGUAGE), GAPS: {name: sorted(some) for name, some in memory.get(GAPS, {}).items() if some},
            VOICELESS: [[part.start, part.end] for part in memory.get(VOICELESS) or ()]}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / file_name(book)
        new = file.with_suffix(".tmp")
        new.write_text(json.dumps(kept, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(new, file)
    except OSError:
        pass            # it only has to be heard again


def swap(book, memory, pieces=({}, None)):
    """Keeps these pieces instead of what was heard in this book. Without them, the next search hears all of it again. Gives what
    there was, in memory and in the file, as (memory, Stopped or None), which can be given here to have it back."""
    load(book, memory)
    before = memory, stopped(book)
    memory, search = pieces
    if memory:
        save(book, memory)
    elif folder is not None and book.path is not None:
        try:
            (folder / file_name(book)).unlink(missing_ok=True)
        except OSError:
            pass            # it is in use
    _keep_stopped(book, search)
    return before


def clean_up():
    """Removes those that nobody needed for a long time."""
    try:
        for file in folder.glob("*") if folder else ():
            if file.suffix in (".json", ".tmp") and time.time() - file.stat().st_mtime > DAYS * 86400:
                file.unlink()
    except OSError:
        pass            # one is in use. The next start does it
