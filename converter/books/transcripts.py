"""Keeps what was heard in each book, so that no piece has to be transcribed twice.

Every book has a small file of its own in the data folder. It only saves time, so it can be deleted.
"""

import hashlib
import json
import os

from converter.audio.transcript import Transcript, apart, said_once, spoken, without_music
from converter.books.edits import EditStore

VERSION = 3         # files with 2 are read too, see EARLY. Older ones only have estimated times
EARLY = 0.04        # seconds that most words in files with 2 are too early, except for the first one after a pause
folder = None       # the app says where. Without one, nothing is kept


def file_name(book):
    return hashlib.sha256(EditStore.key(book).encode()).hexdigest()[:32] + ".json"


def _file(book):
    return folder / file_name(book)


def load(book):
    """The Transcript of a book, which is empty if nothing was heard yet."""
    if folder is not None and book.path is not None:
        try:
            kept = json.loads(_file(book).read_text(encoding="utf-8"))
            if kept.get("version") in (2, VERSION) and kept["size"] == book.size:  # with another size it is another file
                heard = Transcript.from_list(kept["heard"])
                if kept["version"] == 2:
                    for run in heard.runs:
                        times = [time for time, _ in run.words]
                        run.words = [(round(time + EARLY, 2) if 0 < time - before < 0.6 else time, word)
                                     for before, (time, word) in zip([-9, *times], run.words)]
                from converter.books import kept_pauses     # which needs file_name from here
                pauses = kept_pauses.load(book)
                for run in heard.runs:          # files with 2 can still have music in them
                    run.words = without_music(spoken(run.words), run.start, run.end, pauses)
                    run.words = said_once(apart(run.words), pauses)     # and words at the same moment, or Prologue four times
                return heard
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return Transcript()


def move(old, new):
    """The file of this book has another name now."""
    if folder is not None:
        try:
            os.replace(_file(old), _file(new))
        except OSError:
            pass            # nothing was heard yet


def written(old, new):
    """The file of this book got other tags. That gives it another size, but the sound is the same."""
    if new.size != old.size and (heard := load(old)).runs:
        save(new, heard)


def save(book, transcript):
    if folder is None or book.path is None:
        return
    file = _file(book)
    try:
        if not transcript.runs:
            file.unlink(missing_ok=True)
            return
        folder.mkdir(parents=True, exist_ok=True)
        new = file.with_suffix(".tmp")
        new.write_text(json.dumps({"version": VERSION, "book": str(book.path), "size": book.size,
                                   "heard": transcript.as_list()}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(new, file)
    except OSError:
        pass            # it only has to be heard again


def keep(book, memory, pauses=()):
    """Add what finding chapters by listening heard. Gives the Transcript."""
    transcript = load(book)
    if transcript.add_heard(memory, pauses):
        save(book, transcript)
    return transcript
