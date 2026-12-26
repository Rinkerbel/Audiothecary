"""What the app forgets by itself after a while, once at every start: only what it can make again or what is in another file.

Tags, chapters, other edits and transcripts always stay, because they cost somebody time.
"""

import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from converter.audio.engine import JOINED, real
from converter.books import kept_heard, kept_pauses
from converter.journal import books, say

LEFT_DAYS = 3           # after which a folder in the one for temporary files is of an app that is gone
COVER_DAYS = 182        # since a converted book was first seen to be off the list


def _key(path):
    """As EditStore.key(), of a path that can have JOINED at its end."""
    plain = path.removesuffix(JOINED)
    return os.path.normcase(real(plain)) + (os.path.normcase(JOINED) if plain != path else "")


def run(folder, edits, library, targets, listed, cover_in, stopped=lambda: False):
    """targets: {original: its converted file}. listed: the EditStore.key() of the books in the list. cover_in(path) gives the
    cover in a file."""
    edits.pictures.release()
    kept_pauses.clean_up()
    kept_heard.clean_up()
    _temporary()
    dropped = _covers(Path(folder) / "off-list.json", edits, library, targets, listed, cover_in, stopped)
    if dropped:
        say(f"Forgot the covers of {books(dropped)} that {'was' if dropped == 1 else 'were'} converted and off the list for "
            "half a year. The converted files have them.")


def _temporary():
    """Folders for sound that a crash left behind. A new one can be of an app that is running."""
    for folder in Path(tempfile.gettempdir()).glob("audiothecary-*"):
        try:
            if folder.is_dir() and not folder.is_symlink() and time.time() - folder.stat().st_mtime > LEFT_DAYS * 86400:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass            # it went away by itself


def _covers(file, edits, library, targets, listed, cover_in, stopped):
    try:
        known = {key: float(since) for key, since in json.loads(file.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        known = {}
    targets = {_key(original): target for original, target in targets.items()}
    # {key: the places in the library}, for all that have a cover
    kept = {key: [] for key, edit in list(edits.edits.items()) if edit["cover"]}
    for place in library.with_covers():
        for key in (_key(place), _key(place + JOINED)):
            if key in targets:
                kept.setdefault(key, []).append(place)
    now, dropped = time.time(), 0
    since = {key: min(known.get(key, now), now) for key in kept if key in targets and key not in listed}
    for key, when in list(since.items()):
        if stopped():
            break
        if now - when < COVER_DAYS * 86400 or not os.path.isfile(targets[key]):     # its drive can be away for now
            continue
        since[key] = now            # if a cover stays, it is not looked at again at every start
        try:
            there = cover_in(targets[key])
        except Exception:
            continue
        dropped += there is not None and _drop(key, kept[key], edits, library, there)
    if since != known:
        file.parent.mkdir(parents=True, exist_ok=True)
        new = file.with_suffix(".tmp")
        new.write_text(json.dumps(since, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(new, file)
    return dropped


def _drop(key, places, edits, library, there):
    """Only a cover that is exactly the one in the converted file. Another one can be a later choice."""
    dropped = False
    if edits.cover(key) == there:
        edits.drop_cover(key)
        dropped = True
    for place in places:
        if library.cover(place) == there:
            library.drop_cover(place)
            dropped = True
    return dropped
