"""Asks the chatbots whose answers the app reads for a well-known book, and says whether that still works.

    python tools/check_chatbots.py
    python tools/check_chatbots.py Lumo only asks this one

A site can change without anything changing here, so this is worth doing now and then. Do it from a computer at home, because some
sites refuse those of clouds. It takes up to two minutes for each chatbot, and opens the window of the page if one is needed.
For every chatbot it prints one of these:

    works       the list was read, and in which way: from a "code" or "pre" block, with the "copy" button, or from the "text"
    CHANGED     there was an answer, but no list of titles could be read from it
    blocked     the page had to be shown to a person, or could not be opened. Look at it: the site can have a check or a
                question about its terms, or it was slow
    not found   the chatbot said that it did not find the chapters. That says nothing about the page

It only fails if a chatbot is CHANGED.
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from converter import journal
from converter.online import ask_names
from converter.window import chat_asker, check_window

BOOK = ("The Wonderful Wizard of Oz", "L. Frank Baum")
FEWEST = 20         # it has 24 chapters
LONGEST = 120       # seconds for one chatbot


def outcome(place):
    """What happened, and an explanation."""
    said, told, ended = [], [], QEventLoop()
    journal.write = lambda text, debug: said.append(text)
    asker = chat_asker.make_asker()
    if asker is None:
        return "blocked", "there is no browser here that the app can read"

    def tell(what, value):
        told.append((what, value))
        if what != "shown":
            ended.quit()
    asker.told.connect(tell)
    address, asked = ask_names.browser_address(place, *BOOK)
    asker.ask(place, address, "" if asked else ask_names.for_browser(*BOOK))
    QTimer.singleShot(LONGEST * 1000, ended.quit)
    ended.exec()
    asker.close()
    what, value = told[-1] if told else ("", "")
    if what == "answer":
        answer = ask_names.from_browser(place, value, pasted=False)
        way = next((text.rpartition("(")[2].rstrip(")") for text in said if text.startswith("Read the answer")), "")
        if not answer or not answer.names:
            return "not found", answer.reason if answer else ""
        shown = ", after the window was shown" if len(told) > 1 else ""
        return ("works" if len(answer.names) >= FEWEST else "CHANGED"), f"{len(answer.names)} titles, way: {way}{shown}"
    if what in ("other", "lost"):
        return "CHANGED", ask_names.without_list(place, value).reason
    return "blocked", {"shown": "the page needs a person", "": "no answer in time"}.get(what, f"{what} {value}".strip())


def main():
    app = QApplication.instance() or QApplication([])       # noqa: F841
    wanted, rows = sys.argv[1:], []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        check_window.folder = Path(folder)
        for place in ask_names.PLACES:
            if place.name in wanted or not wanted:
                rows.append((place.name, *outcome(place)))
                print("CHATBOT {}: {} - {}".format(*rows[-1]), flush=True)
        # The last browser still has files open in the folder for a moment.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        check_window.clear().join()
    return any(result == "CHANGED" for _, result, _ in rows)


if __name__ == "__main__":
    sys.exit(main())
