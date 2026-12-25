"""Prepare: all steps for many books in one go."""

import shutil
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from test_app import drop, wait, window  # noqa: F401  (window is a fixture)
from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixtures)
from test_many_books import picture
from test_more_sites import TALE, Site
from converter.audio.engine import ConversionError
from converter.audio.pauses import Pause
from converter.books import kept_pauses
from converter.online import combine, lookup
from converter.window import prepare_dialog
from converter.window.check_dialog import CheckDialog
from converter.window.fill_dialog import FillDialog
from converter.window.prepare_dialog import COVERS, LOOKUP, NAMES, LookupRules, PrepareDialog
from converter.window.widgets import picture_info


class Shop(Site):
    """Has every part of the Tales, but is not sure about the third one."""

    def search(self, way, region, web):
        return [lookup.Found(f"{part}{who}", minutes=600, cover=f"https://x.test/{part}.jpg",
                             values={"title": f"Tales {part}", "author": "A Writer", "narrator": who, "PUBLISHER": "Pod"})
                for part in "123" if f"tales {part}" in str(way).casefold()
                for who in (["R Eader", "S Omeone"] if part == "3" else ["R Eader"])]


@pytest.fixture
def three(window, m4b, tmp_path, monkeypatch):  # noqa: F811
    for part in "123":
        shutil.copy(m4b, tmp_path / f"A Writer - Tales {part}.m4b")
    drop(window, *sorted(tmp_path.glob("A Writer*.m4b")))
    rows = sorted(window.rows, key=lambda row: row.book.path.name)
    for row, part in zip(rows, "123"):
        book = row.book
        for name in list(book.tags):
            book.tags.pop(name)
        book.set("title", f"Tales {part}")
        book.duration = 600 * 60
        book.set_cover(b"")
        book.set_chapters([(0, "Start"), (100, "Second"), (200, "Third")])
    window._edited(rows)
    window.store.remove("Prepare/steps")
    monkeypatch.setattr(lookup, "download_cover", lambda *_: picture(2000, 2000, "JPEG"))
    monkeypatch.setattr(kept_pauses, "of", lambda book, tools, progress: [
        Pause(98, 101), Pause(150, 150.4), Pause(197, 201), Pause(300, 300.5)])
    window.lookup.sources, window.lookup.source = {"Shop": Shop("Shop")}, "Shop"
    window.lookup.rules, window.lookup.taste = {}, combine.Taste()
    return rows


def start(dialog):
    dialog.start_button.click() if dialog.start_button.isVisibleTo(dialog) else None
    wait(lambda: not dialog.work.busy)
    return dialog.result()


def test_everything_in_one_go(window, three, monkeypatch):  # noqa: F811
    files, before = [digest(row.book.path) for row in three], [dict(row.book.tags) for row in three]
    seen = {}
    steps = len(window.history.done)
    monkeypatch.setattr(PrepareDialog, "exec", start)
    monkeypatch.setattr(CheckDialog, "exec", lambda self: seen.update(dialog=self))
    window.table.clearSelection()
    window.prepare_button.click()
    one, _, unclear = (row.book for row in three)
    assert [row.book.author for row in three] == ["A Writer"] * 3           # from the names of the files
    assert one.narrator == "R Eader" and one.get("PUBLISHER") == "Pod" and not unclear.narrator
    assert picture_info(one.new_cover).startswith("1500 × 1500") and not unclear.has_cover
    assert all(row.book.chapters[1][0] != 100 for row in three)
    remarks = [(book, remark.field) for book, remark in seen["dialog"].more]
    assert remarks == [(unclear, "online")]
    assert "no clear match" in seen["dialog"].more[0][1].text
    said = [label.text() for label in seen["dialog"].findChildren(QLabel) if "Undo takes" in label.text()][0].splitlines()
    assert said[0] == "Fill in from files: 3 of 3 books got something: author (3)."
    assert said[1] == "Look up online: 2 of 3 books got something from Shop: narrator (2), publisher (2), cover (2)."
    assert said[2].startswith("Convert or shrink covers: 2 covers, ") and " became " in said[2]
    assert said[3] == "Snap chapters to pauses: 6 chapters moved in 3 books." and len(said) == 5
    # One step, and nothing in the files.
    assert len(window.history.done) == steps + 1
    window.undo()
    assert [row.book.tags for row in three] == before and one.chapters[1][0] == 100 and not one.has_cover
    assert [digest(row.book.path) for row in three] == files


def test_it_keeps_the_ticks_and_never_starts_by_itself(window, three):  # noqa: F811
    books = [row.book for row in three]
    dialog = PrepareDialog(books, window.fields, window.lookup, TOOLS, window)
    assert not dialog.work.busy
    for step in (NAMES, COVERS):
        dialog.ticks[step].click()
    dialog.start()
    wait(lambda: not dialog.work.busy)
    dialog.apply()
    again = PrepareDialog(books, window.fields, window.lookup, TOOLS, window)       # nothing is left to do
    again.start()
    wait(lambda: not again.work.busy)
    again.apply()
    assert again.said.splitlines()[-1] == "Nothing had to change." and "no chapter moved." in again.said
    assert "Look up online: nothing new." in again.said and "Fill in" not in again.said
    # Another selection after a run that was finished.
    again = PrepareDialog(books[1:], window.fields, window.lookup, TOOLS, window)
    again.show()
    QTest.qWait(50)
    assert not again.work.busy and again.start_button.isVisibleTo(again) and not again.ticks[NAMES].isChecked() and again.ticks[LOOKUP].isChecked()
    again.start_button.click()
    assert again.work.busy
    again.stop()
    assert "Nothing was changed" in again.status.text() and again.start_button.isVisibleTo(again)
    # What cannot be done now is ticked again when it can.
    window.lookup.sources = {}
    without = PrepareDialog(books, window.fields, window.lookup, None, window)
    assert not without.work.busy and not without.start_button.isEnabled()
    assert "no sites" in without.notes[LOOKUP].text() and LOOKUP in without.chosen


def test_stopping_changes_nothing(window, three, monkeypatch):  # noqa: F811
    before = [dict(row.book.tags) for row in three]
    slow = Shop("Slow")
    monkeypatch.setattr(slow, "search", lambda way, region, web: web.stopped.wait(20) and [])
    window.lookup.sources, window.lookup.source = {"Slow": slow}, "Slow"
    dialog = PrepareDialog([row.book for row in three], window.fields, window.lookup, TOOLS, window)
    dialog.start()
    wait(lambda: dialog.bars[LOOKUP].text.startswith("0 of"))
    dialog.stop_button.click()
    assert not dialog.work.busy and [row.book.tags for row in three] == before


def test_one_bad_book_does_not_stop_the_others(window, three, monkeypatch):  # noqa: F811
    books = [row.book for row in three]

    def broken(book, tools, progress):
        if book.path == books[0].path:
            raise ConversionError("Broken")
        return [Pause(150, 150.4), Pause(300, 300.5)]
    monkeypatch.setattr(kept_pauses, "of", broken)
    monkeypatch.setattr(lookup, "download_cover", lambda *_: 1 / 0)
    dialog = PrepareDialog(books, window.fields, window.lookup, TOOLS, window)
    dialog.start()
    wait(lambda: not dialog.work.busy)
    dialog.apply()
    said = [(books.index(book), remark.text) for book, remark in dialog.remarks]
    assert any(number == 0 and "Broken" in text for number, text in said)
    assert any(number == 0 and "cover that was found" in text for number, text in said)
    assert books[0].narrator == books[1].narrator == "R Eader"
    assert [start for start, _ in books[1].chapters] == [0, 100, 200] and any(
        number == 1 and "not snapped" in text for number, text in said)


def test_remarks_go_away_when_the_book_was_changed(window, three):  # noqa: F811
    books = [row.book for row in three]
    remark = prepare_dialog.Remark("lookup", "Nothing was found.", "online")
    dialog = CheckDialog(books, [], (), window, [(books[0], remark), (books[2], remark)], "Done", books[:1])
    assert dialog.found == [(books[0], remark)] and dialog.open.text() == "Look up…"
    asked = []
    dialog.edit.connect(lambda chosen, field: asked.append((chosen, field)))
    dialog.open_books()
    assert asked == [([books[0]], "online")] and dialog.found
    dialog.edit.connect(lambda chosen, field: chosen[0].set("narrator", "New"))
    dialog.open_books()
    assert not dialog.found


def test_the_rules_are_those_of_the_lookup(window, three):  # noqa: F811
    books, online = [row.book for row in three], window.lookup
    online.sources = {"Shop": Shop("Shop"), "Other": Site("Other", (600, TALE))}
    dialog = PrepareDialog(books, window.fields, online, TOOLS, window)
    rules = LookupRules(dialog.places, dialog.source, dialog.fields, online, dialog)
    rules.place.setCurrentText("Other")
    rules.place.activated.emit(rules.place.currentIndex())
    row = rules.table.names.index("title")
    rules.table.when[row].setCurrentIndex(rules.table.when[row].findData("always"))
    rules.table.when[row].activated.emit(0)
    assert online.rules == {"title": "always"} and online.source == "Other" and "Title" in rules.note.text()
    dialog._show_notes()
    assert dialog.notes[LOOKUP].text() == "Other. Replaces what is there: Title."


def test_nothing_to_prepare(window, monkeypatch):  # noqa: F811
    assert not window.prepare_button.isEnabled()
    monkeypatch.setattr(PrepareDialog, "exec", lambda self: pytest.fail("There is nothing to prepare"))
    window.prepare()


def test_how_the_names_are_read_can_be_changed(window, three, monkeypatch):  # noqa: F811
    books = [row.book for row in three]
    dialog = PrepareDialog(books, window.fields, window.lookup, TOOLS, window)
    assert dialog.notes[NAMES].text().startswith("Automatic.")

    def mark(self):
        assert self.only_pattern and not self.chosen() and self.box.button(self.box.StandardButton.Ok).isEnabled()
        for text, place in (("A Writer", "narrator"), ("Tales 1", "title")):
            name = self.names[0]
            name.setSelection(name.text().rindex(text), len(text))
            self.put(place)
            self.refresh()
        self.accept()
        return True
    monkeypatch.setattr(FillDialog, "exec", mark)
    dialog.buttons[NAMES].click()
    assert dialog.pattern == "{narrator} - {title}" and dialog.notes[NAMES].text().startswith("{narrator} - {title}. ")
    for step in (LOOKUP, COVERS, prepare_dialog.CHAPTERS):
        dialog.ticks[step].click()
    dialog.start()
    wait(lambda: not dialog.work.busy)
    dialog.apply()
    assert [book.narrator for book in books] == ["A Writer"] * 3 and not books[0].author
    # It is kept for these books, and not for others.
    assert PrepareDialog(books, window.fields, window.lookup, TOOLS, window).pattern == dialog.pattern
    books[0].path = books[0].path.with_name("Other.m4b")
    assert not PrepareDialog(books, window.fields, window.lookup, TOOLS, window).pattern


def test_every_step_says_how_far_it_is(window, three, monkeypatch):  # noqa: F811
    books, clock = [row.book for row in three], [0.0]
    books[2].duration = 6 * books[0].duration
    monkeypatch.setattr(prepare_dialog, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(prepare_dialog.kept_pauses, "load", lambda book: [] if book.path == books[1].path else None)
    seen, begun, waits = [], threading.Event(), threading.Event()

    def slowly(book, tools, progress):
        begun.wait(20)
        clock[0] += 20
        progress(0.5)
        if book.path == books[2].path:
            waits.wait(20)
        return [Pause(150, 150.4)]
    monkeypatch.setattr(kept_pauses, "of", slowly)
    dialog = PrepareDialog(books, window.fields, window.lookup, TOOLS, window)
    for step in (NAMES, LOOKUP, COVERS):
        dialog.ticks[step].click()
    dialog.told.connect(lambda number, step, done, share: seen.append((step, done, round(share, 2))))
    dialog.start()
    bar = dialog.bars[prepare_dialog.CHAPTERS]
    wait(lambda: bar.isVisibleTo(dialog))
    begun.set()
    wait(lambda: (prepare_dialog.CHAPTERS, 2, 0.57) in seen and bar.share() > 0.5)
    # The first is a seventh of the sound that has to be read, and the second was read before.
    assert [entry[1:] for entry in seen] == [(0, 0), (0, 0.07), (1, 0.14), (1, 0.14), (2, 0.14), (2, 0.57)]
    assert bar.isVisibleTo(dialog) and bar.text.startswith("2 of 3 books. About") and "left" in bar.text
    assert not dialog.bars[LOOKUP].isVisibleTo(dialog)
    waits.set()
    wait(lambda: not dialog.work.busy)
    assert bar.text == "Done" and bar.share() == 1


def test_the_sites_to_ask_can_be_chosen(window, three):  # noqa: F811
    books, online = [row.book for row in three], window.lookup
    online.sources = {name: Site(name, (600, TALE)) for name in ("One", "Two", "Three")}
    online.source, online.left_out = "Several sites", set()
    dialog = PrepareDialog(books, window.fields, online, TOOLS, window)
    assert dialog.notes[LOOKUP].text().startswith("Several sites (3 of 3). ")
    rules = LookupRules(dialog.places, dialog.source, dialog.fields, online, dialog)
    rules.which.boxes["Two"].setChecked(False)
    rules.which.menu().aboutToHide.emit()
    assert online.left_out == {"Two"} and "Two" not in rules.table.sites and rules.which.text() == "2 of 3"
    dialog._show_notes()
    assert dialog.notes[LOOKUP].text().startswith("Several sites (2 of 3). ") and set(dialog.source.sources) == {"One", "Three"}
    rules.place.setCurrentText("One")
    rules.place.activated.emit(rules.place.currentIndex())
    assert not rules.which.isVisibleTo(rules)
