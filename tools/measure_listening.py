"""Measures how quick the speech models are on this computer, for the first guesses in speech.py and speed.py.

    python tools/measure_listening.py FOLDER_WITH_SPEECH RESULT.json BOOK [BOOK...]

The first book is for the speeds: every model that is there, on the processor and every graphics card, with short and long
pieces, and then with several numbers of threads. After that, it looks for the chapters of all books, to see how much a
book needs and how well the time that is left was foreseen. The books are only read. Nothing is kept but the result.
"""

import json
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QSettings

from converter.audio import engine, graphics, speech, speed
from converter.audio.engine import find_tools, read_book
from converter.audio.listening import CLIP, LONG, Spot, WITH_TITLE
from converter.books import settings
from converter.window import listen_dialog

PLACES = 12
found = {"speeds": [], "threads": [], "books": []}


def save(path):
    Path(path).write_text(json.dumps(found, indent=1))


def told(kind, **what):
    found[kind].append(what)
    print(kind, what, flush=True)


def spots(book, length):
    step = (book.duration - 60) / (PLACES + 1)
    return [Spot(step * (n + 1), step * (n + 1), length) for n in range(PLACES)]


def one(shelf, model, card, book, tools, length):
    """Seconds for one place and for the start, or what went wrong."""
    heard = speech.on_this_computer(shelf, model, "en", card)
    heard.helper = None
    told_at, began = [], time.monotonic()
    heard.tell_heard = lambda *_: told_at.append(time.monotonic() - began)
    try:
        heard.hear(book, spots(book, length), tools)
    except speech.ConversionError as error:
        return {"wrong": str(error)[:200]}
    whole = time.monotonic() - began
    # The app only looks now and then, so what is there at the first look counts as one moment.
    early = [at for at in told_at if at < whole - 0.5]
    at_first = sum(at - early[0] < 0.05 for at in early) if early else 0
    each = (early[-1] - early[0]) / (len(early) - at_first) if len(early) - at_first > 3 else whole / PLACES
    return {"whole": round(whole, 2), "each": round(each, 3), "start": round(max(0, whole - PLACES * each), 2),
            "used_card": heard.used_card}


def several(processes, *given):
    """Seconds for one place if several processes work at the same time."""
    began = time.monotonic()
    with ThreadPoolExecutor(processes) as pool:
        said = [job.result() for job in [pool.submit(one, *given) for _ in range(processes)]]
    whole = time.monotonic() - began
    return {"whole": round(whole, 2), "each": round(whole / PLACES / processes, 3), "wrong": said[0].get("wrong", "")}


def main(folder, result, *paths):
    sys.setswitchinterval(0.001)       # as in the app
    tools, shelf = find_tools(), speech.Shelf(folder)
    data = Path(tempfile.mkdtemp(prefix="measure-"))
    settings.store = QSettings(str(data / "settings.ini"), QSettings.Format.IniFormat)
    listen_dialog.folder = Path(folder)
    books = [read_book(Path(path), tools) for path in paths]
    cards = [None, *graphics.cards()]
    models = [model for model in shelf.models() if model.effort and shelf.model(model)]
    first = books[0]
    for card in cards:
        for model in models:
            for length in (CLIP, WITH_TITLE, LONG):
                told("speeds", card=listen_dialog.card_name(card), model=model.key, length=length,
                     **one(shelf, model, card, first, tools, length))
                save(result)
    usual = speech._threads
    # With several processes at once, each gets a part of the threads.
    for model in models:
        if model.size in ("small", "medium", "parakeet", "large-v3-turbo"):
            for threads in (4, 6, 8, 12, 16, engine.processors() - 1):
                speech._threads = lambda _, threads=threads: str(threads)
                told("threads", model=model.key, threads=threads, **one(shelf, model, None, first, tools, CLIP))
                for processes in (2, 3) if threads in (4, 6) else ():
                    told("threads", model=model.key, threads=threads, processes=processes,
                         **several(processes, shelf, model, None, first, tools, CLIP))
                save(result)
    speech._threads = usual
    card = next((card for card in cards if card), None)
    quick = [model for model in models if model.is_parakeet or model.size == "large-v3-turbo"]
    for model in quick if card else ():
        for book in books:
            known = listen_dialog.measured(model, card)
            task = listen_dialog._Task(shelf, model, None, card, None, [], "same", listen_dialog.pace_name(model, card))
            most = listen_dialog.listening.expected(book.duration)[1]
            task.forecast = speed.Forecast([speed.Plan(book, book.duration, most, speed.shares_of("", "search"), "search")],
                                           speed.Pace(known.seconds(40) / 40 if known else 1, 20 if known else 2), 5)
            began, foreseen = time.monotonic(), []

            def tell(text, share):
                at = time.monotonic() - began
                if not foreseen or at - foreseen[-1][0] >= 5:
                    foreseen.append((round(at, 1), round(task.forecast.left(), 1), text[:40]))
            pauses, answer, problem = task.listen(book, None, {}, tools, tell)
            took = time.monotonic() - began
            work = task.forecast.used.get(None, (0, 0, 0))
            told("books", hours=round(book.duration / 3600, 2), model=model.key, most=most, work=round(work[0], 1),
                 share=round(work[0] / most, 3), seconds=round(took, 1), listening=round(work[2], 1),
                 chapters=len(answer.chapters) if answer else 0, missing=len(answer.missing) if answer else 0,
                 problem=str(problem or "")[:200], foreseen=foreseen)
            task.keep_pace()
            save(result)
    settings.store = None
    print("done")


if __name__ == "__main__":
    main(*sys.argv[1:])
