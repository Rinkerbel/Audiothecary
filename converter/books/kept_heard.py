"""Keeps every piece that speech recognition heard while it looks for chapters, so that nothing has to be heard twice if the
app or the computer stops halfway.

Every book has a small file of its own in the data folder. It only saves time, so it can be deleted.
"""

import json
import os
import time

from converter.audio.listening import Spot
from converter.audio.pauses import Pause
from converter.audio.speech import Heard
from converter.books.transcripts import file_name

VERSION = 1         # for when speech recognition gets other settings, so that it hears something else
DAYS = 60           # after which nobody goes on with it
folder = None       # the app says where. Without one, nothing is kept
VOICELESS = "voiceless"     # the stretches without speech, among the names of what listened
LANGUAGE = "language"       # and the language that was worked out, or "" if that did not work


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
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return
    for name, pieces in found.items():
        memory[name] = {**pieces, **memory.get(name, {})}
    if isinstance(language, str):
        memory.setdefault(LANGUAGE, language)
    if parts:
        memory.setdefault(VOICELESS, parts)


def save(book, memory):
    if folder is None or book.path is None:
        return
    heard = {name: [[[spot.listen, spot.mark, spot.length], str(text), getattr(text, "words", None)]
                    for spot, text in pieces.items()] for name, pieces in memory.items() if name not in (VOICELESS, LANGUAGE)}
    kept = {"version": VERSION, "book": str(book.path), "size": book.size, "duration": book.duration, "heard": heard,
            LANGUAGE: memory.get(LANGUAGE), VOICELESS: [[part.start, part.end] for part in memory.get(VOICELESS) or ()]}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / file_name(book)
        new = file.with_suffix(".tmp")
        new.write_text(json.dumps(kept, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(new, file)
    except OSError:
        pass            # it only has to be heard again


def clean_up():
    """Removes those that nobody needed for a long time."""
    try:
        for file in folder.glob("*") if folder else ():
            if file.suffix in (".json", ".tmp") and time.time() - file.stat().st_mtime > DAYS * 86400:
                file.unlink()
    except OSError:
        pass            # one is in use. The next start does it
