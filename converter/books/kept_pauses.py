"""Keeps the pauses of each book, because finding them takes reading the whole of it.

Every book has a small file of its own in the data folder. It only saves time, so it can be deleted.
"""

import json
import os

from converter.audio import pauses
from converter.audio.pauses import Pause
from converter.books.transcripts import file_name

VERSION = 1         # for when pauses are found in another way
folder = None       # the app says where. Without one, nothing is kept


def of(book, tools, progress=lambda share: None):
    """The pauses of the whole book, which is only read if they are not known yet."""
    if (found := load(book)) is None:
        found = pauses.everywhere(book, tools, progress)
        save(book, found)
    return found


def load(book):
    """The pauses of the whole book, or None if they are not known."""
    if folder is None or book.path is None:
        return None
    try:
        kept = json.loads((folder / file_name(book)).read_text(encoding="utf-8"))
        # With another size it is another file, and files that are joined in another way have another length.
        if kept["version"] == VERSION and kept["size"] == book.size and abs(kept["duration"] - book.duration) < 0.01:
            times = [time / 100 for time in kept["pauses"]]
            return [Pause(start, end) for start, end in zip(times[::2], times[1::2])]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def move(old, new):
    """The file of this book has another name now."""
    if folder is not None:
        try:
            os.replace(folder / file_name(old), folder / file_name(new))
        except OSError:
            pass            # they were not looked for yet


def written(old, new):
    """The file of this book got other tags. That gives it another size, but the sound is the same."""
    if new.size != old.size and (found := load(old)) is not None:
        save(new, found)


def save(book, found):
    if folder is None or book.path is None:
        return
    try:
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / file_name(book)
        new = file.with_suffix(".tmp")
        times = [round(time * 100) for pause in found for time in (pause.start, pause.end)]
        new.write_text(json.dumps({"version": VERSION, "book": str(book.path), "size": book.size, "duration": book.duration,
                                   "pauses": times}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(new, file)
    except OSError:
        pass            # they only have to be found again
