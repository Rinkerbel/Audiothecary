"""The window that prepares many books in one go: file names, the online lookup, covers and chapters, one after another."""

import copy
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from converter import journal
from converter.audio import chapter_fit, engine
from converter.books import fill, kept_pauses, name_parser, settings
from converter.books.checks import Remark
from converter.books.history import State, Step, change
from converter.online import lookup
from converter.window import cover_options
from converter.window.batch_dialog import AT_ONCE, RulesTable, about_rules, look, offered
from converter.window.check_dialog import ONLINE, SNAP
from converter.window.cover_options import CoverOptions
from converter.window.covers_dialog import USUAL, Found
from converter.window.fill_dialog import FillDialog
from converter.window.lookup_dialog import Choice, all_fields, places
from converter.window.many_books import title_of
from converter.window.progress import ProgressBar
from converter.window.snap_dialog import snapped
from converter.window.widgets import picture_info, wrap
from converter.window.work import Work

NAMES, LOOKUP, COVERS, CHAPTERS = "names", "lookup", "covers", "chapters"
STEPS = {NAMES: "Fill in from files", LOOKUP: "Look up online", COVERS: "Convert or shrink covers",
         CHAPTERS: "Snap chapters to pauses"}
WRITTEN = {"asin": "ASIN", "isbn": "ISBN", "date": "release date"}


@dataclass
class Result:
    """Copies of the books with everything that the steps did, so that the books themselves only change at the end."""
    books: list
    remarks: list = field(default_factory=list)     # (number of the book, Remark)
    problems: dict = field(default_factory=dict)    # name of a site: why it did not answer


@dataclass
class Plan:
    """What to do, as it was chosen when it started."""
    steps: list
    pattern: str
    source: object
    region: str
    fields: list
    rules: dict
    taste: object
    cover: tuple        # the format, the quality and the largest size


def _copy(book):
    """Only what a step changes is new, so the sound is not read again."""
    new = copy.copy(book)
    new.tags, new.unsure = dict(book.tags), dict(book.unsure)
    return new


def run(books, plan, tools, stopped, tell):
    """The Result of all steps. tell(step, how many books are done) says how far it is. Raises Cancelled."""
    result = Result([_copy(book) for book in books])
    for step in plan.steps:
        tell(step, 0)
        {NAMES: _names, LOOKUP: _online, COVERS: _covers, CHAPTERS: _chapters}[step](
            result, plan, tools, stopped, lambda done, step=step: tell(step, done))
    return result


def _go_on(stopped):
    if stopped.is_set():
        raise engine.Cancelled()


def _names(result, plan, tools, stopped, tell):
    offers = [offer for offer in fill.offers(result.books, plan.pattern) if offer.fills]
    numbers = {id(book): number for number, book in enumerate(result.books)}
    for offer in offers:
        _go_on(stopped)
        try:
            failed = fill.apply([offer])
        except ValueError as error:         # chapters that do not fit this book
            failed = [f"{offer.source}: {error}"]
        result.remarks += [(numbers[id(offer.book)], Remark("files", text)) for text in failed]
    tell(len(result.books))


def _online(result, plan, tools, stopped, tell):
    done = []

    def one(number):
        _go_on(stopped)
        book = result.books[number]
        try:
            said = _look_up(book, plan, stopped)
        except lookup.Stopped:
            raise engine.Cancelled() from None
        except Exception as error:      # the other books can still be found
            said = str(error) if isinstance(error, lookup.LookupFailed) else f"{type(error).__name__}: {error}"
        result.problems.update(getattr(plan.source, "problems", None) or {})
        done.append(number)
        tell(len(done))
        return said

    said = [one(0)]         # alone, because it gets lists that all of them need
    with ThreadPoolExecutor(AT_ONCE) as pool:
        said += pool.map(one, range(1, len(result.books)))
    result.remarks += [(number, Remark("lookup", text, ONLINE)) for number, text in enumerate(said) if text]


def _look_up(book, plan, stopped):
    """Fills in what is clear. Gives what somebody has to look at, or an empty text."""
    answer = look(plan.source, book, plan.region, stopped)
    if answer is None:
        return f"{plan.source.name} found nothing."
    offer = offered(answer, book, [one.name for one in plan.fields], plan.rules, plan.taste)
    if not offer:
        return ""
    if not answer.clear:
        about = ", ".join(filter(None, map(answer.result.values.get, ("title", "author", "narrator"))))
        return (f"There is no clear match on {plan.source.name}. The best one is {lookup.score(answer.result, book):.0%}: "
                f"{about}.")
    cover, said = None, ""
    if offer.pictured:
        try:
            cover = lookup.download_cover(plan.source, offer.pictured, stopped)
        except lookup.Stopped:
            raise
        except Exception as error:
            journal.say(f"The cover for {title_of(book)} could not be loaded: {error}")
        if not picture_info(cover):
            cover, said = None, "The cover that was found could not be loaded."
    for name, text in offer.values.items():
        book.set(name, text)
    if cover:
        book.set_cover(cover)
    if offer.chapters:
        names = offer.chapters
        try:
            Choice(chapters=names.names, starts=names.starts or None).use_chapters(book)
        except ValueError as error:
            said = f"{said} The chapters that were found do not fit. {error}".strip()
    return said


def _covers(result, plan, tools, stopped, tell):
    tools = tools.until(stopped)
    for number, book in enumerate(result.books):
        _go_on(stopped)
        try:
            old = engine.read_cover(book, tools)
            if old and not QImage.fromData(old).isNull():
                new = cover_options.convert(old, *plan.cover)
                if new != old and Found(None, len(old), new, cover_options.can_stay(old)).worth_it:
                    book.set_cover(new)
        except engine.Cancelled:
            raise
        except Exception as error:      # a broken file must not keep the others from being read
            result.remarks.append((number, Remark("covers", f"The cover could not be read. {error}", "cover")))
        tell(number + 1)


def _chapters(result, plan, tools, stopped, tell):
    tools = tools.until(stopped)
    for number, book in enumerate(result.books):
        _go_on(stopped)
        if len(book.chapters) > 1:
            try:
                pauses = kept_pauses.of(book, tools, lambda share: tell(number + share))
                new, moved, _, remark, good = snapped(book, pauses)
                if not good or remark and not moved:
                    result.remarks.append((number, Remark("snapping", f"The chapters were not snapped to pauses. {remark}",
                                                          SNAP)))
                elif moved:
                    book.set_chapters(new.chapters)
                    book.unsure = dict(new.doubts)
                else:           # they were right already, also those that came from a site
                    book.unsure = {start: why for start, old in book.doubts.items()
                                   if (why := chapter_fit.without_these(old))}
            except (engine.ConversionError, OSError, ValueError) as error:
                result.remarks.append((number, Remark("snapping", f"The pauses could not be found. {error}", SNAP)))
        tell(number + 1)


class PrepareDialog(QDialog):
    """apply() changes the books, after the work came to its end. Until then nothing has changed.

    The ticks are remembered, and then it starts by itself.
    """

    told = Signal(int, str, float)          # the number of the work, a step and how many books are done

    def __init__(self, books, fields, online, tools, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Prepare {journal.books(len(books))}")
        self.books, self.fields, self.online, self.tools = list(books), all_fields(fields), online, tools
        self.places, self.result_of, self.remarks, self.said = places(online), None, [], ""
        self.work = Work(self)
        self.told.connect(self._told)
        try:
            chosen = json.loads(settings.store.value("Prepare/steps", "", str)) if settings.store is not None else None
            chosen = {*chosen} & {*STEPS} if isinstance(chosen, list) else None
        except (ValueError, TypeError):
            chosen = None
        ready = {NAMES: "", LOOKUP: "" if self.places else "There are no sites to look books up at yet.",
                 COVERS: "" if tools else "This needs ffmpeg.", CHAPTERS: "" if tools else "This needs ffmpeg."}
        self.chosen = {*STEPS} if chosen is None else chosen       # also those that cannot be done now
        self.ticks, self.notes, self.buttons = {}, {}, {}
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(16)
        for row, (step, label) in enumerate(STEPS.items()):
            tick, note = QCheckBox(label), QLabel()
            note.setTextFormat(Qt.PlainText)
            tick.setEnabled(not ready[step])
            tick.setChecked(not ready[step] and step in self.chosen)
            tick.clicked.connect(lambda on, step=step: self._choose(step, on))
            self.ticks[step], self.notes[step] = tick, note
            grid.addWidget(tick, row, 0)
            grid.addWidget(note, row, 1)
        self.not_ready = ready
        last = name_parser.modern(settings.store.value("Prepare/pattern", "", str)) if settings.store is not None else ""
        self.pattern = last if self._fits_all(last) else ""      # one of another series would read nonsense
        for step, action in ((NAMES, self.change_names), (LOOKUP, self.change_lookup), (COVERS, self.change_covers)):
            button = self.buttons[step] = QPushButton("Change…")
            button.setAccessibleName(f"Change: {STEPS[step]}")
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, action=action: action())
        for row, step in enumerate(STEPS):
            if step in self.buttons:
                self.buttons[step].setEnabled(not ready[step])
                grid.addWidget(self.buttons[step], row, 2, Qt.AlignRight)
        about = QLabel("Every book gets the ticked steps, in this order. Only what is sure is used. Afterwards you see what "
                       "still needs a look. Undo takes all of it back at once, and the original files stay as they are.",
                       wordWrap=True)
        self.bar, self.status = ProgressBar(10), QLabel(wordWrap=True)
        self.start_button, self.stop_button, self.close_button = (QPushButton(text) for text in ("Start", "Stop", "Cancel"))
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self.start)
        self.stop_button.clicked.connect(self.stop)
        self.close_button.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        for button in (self.start_button, self.stop_button, self.close_button):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(about)
        layout.addSpacing(6)
        layout.addLayout(grid)
        layout.addStretch()
        layout.addWidget(self.bar)
        layout.addLayout(bottom)
        self.resize(760, 300)
        settings.keep_size(self, "prepare")
        self._running(False)
        if chosen and self._steps():
            self.start()

    # ---- what to do

    def _steps(self):
        return [step for step, tick in self.ticks.items() if tick.isChecked()]

    def _choose(self, step, on):
        (self.chosen.add if on else self.chosen.discard)(step)
        self.start_button.setEnabled(bool(self._steps()))

    @property
    def source(self):
        return self.places.get(self.online.source) or next(iter(self.places.values()), None)

    def _cover_text(self):
        kind, quality, longest = CoverOptions(False, False, USUAL).choice()
        size = f"At most {longest} pixels" if longest else "The same size"
        return size + {cover_options.JPEG: f", JPEG {quality}%", cover_options.PNG: ", PNG"}.get(kind, "")

    def _show_notes(self, *_):
        """What every step will do, with the settings that it has now."""
        notes = {NAMES: f"{self.pattern or 'Automatic'}. Only empty fields are filled.",
                 LOOKUP: f"{self.source.name}. {about_rules(self.online.rules, self.fields)}" if self.source else "",
                 COVERS: f"{self._cover_text()}.", CHAPTERS: "Not where a chapter would move far."}
        for step, note in self.notes.items():
            note.setText(self.not_ready[step] or notes[step])

    def _fits_all(self, pattern):
        try:
            return bool(pattern) and all(name_parser.with_pattern(book, pattern) for book in self.books)
        except ValueError:
            return False

    def change_names(self):
        dialog = FillDialog(self.books, self, True, self.pattern)
        if dialog.exec():
            self.pattern = dialog.read_as
        self._show_notes()

    def change_lookup(self):
        dialog = LookupRules(self.places, self.source, self.fields, self.online, self)
        dialog.exec()
        self._show_notes()

    def change_covers(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(STEPS[COVERS])
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(CoverOptions(False, False, USUAL))
        layout.addWidget(box)
        dialog.exec()
        self._show_notes()

    # ---- the work

    def _running(self, on):
        for step, tick in self.ticks.items():
            tick.setEnabled(not on and not self.not_ready[step])
            if step in self.buttons:
                self.buttons[step].setEnabled(not on and not self.not_ready[step])
        self.bar.setVisible(on)
        self.stop_button.setVisible(on)
        self.start_button.setVisible(not on)
        self.start_button.setEnabled(bool(self._steps()))
        if not on:
            self._show_notes()

    def start(self):
        steps, source = self._steps(), self.source
        if not steps:
            return
        if settings.store is not None:
            settings.store.setValue("Prepare/steps", json.dumps([step for step in STEPS if step in self.chosen]))
            settings.store.setValue("Prepare/pattern", self.pattern)
        region = getattr(source, "regions", None) or {}
        plan = Plan(steps, self.pattern, source,
                    self.online.region if self.online.region in region else next(iter(region), ""),
                    self.fields, dict(self.online.rules), copy.deepcopy(self.online.taste),
                    CoverOptions(False, False, USUAL).choice())
        self.before = [State.of(book) for book in self.books]
        self.progress = dict.fromkeys(steps, 0)
        for step in STEPS:
            self.notes[step].setText("Waits" if step in steps else "")
        self._running(True)
        self.status.setText("")
        number, tools = self.work.number + 1, self.tools

        def job(stopped, _):
            def tell(step, done):
                if not stopped.is_set():
                    try:
                        self.told.emit(number, step, done)
                    except RuntimeError:
                        pass            # the window is gone
            return run(self.books, plan, tools, stopped, tell)
        journal.say(f"Preparing {journal.books(len(self.books))}: {', '.join(STEPS[step] for step in steps)}")
        self.work.start(job, self._finished)

    def _told(self, number, step, done):
        if number != self.work.number or not self.work.busy:
            return
        count = len(self.books)
        self.progress[step] = max(done, self.progress[step])       # several books are looked up at the same time
        self.notes[step].setText("Done" if self.progress[step] >= count else f"{int(self.progress[step])} of {count}")
        self.bar.show_parts([(part, count) for part in self.progress.values()])

    def _finished(self, result, problem):
        if problem:
            journal.say(f"Preparing failed: {type(problem).__name__}: {problem}")
            self._running(False)
            self.status.setText(f"It did not work, so nothing was changed. {problem}")
            return
        self.result_of = result
        self.accept()

    def stop(self):
        self.work.stop()
        self._running(False)
        self.status.setText("Stopped. Nothing was changed.")

    def apply(self):
        """Gives the numbers of the books that are different now. remarks and said are about what was done."""
        counted, changed = Counter(), []
        for number, (book, before, new) in enumerate(zip(self.books, self.before, self.result_of.books)):
            now = State.of(new)
            if now != before:
                change(book, before, now)
                changed.append(number)
                counted.update(Step([(None, before, now)]).fields())
        self.remarks = [(self.books[number], remark) for number, remark in self.result_of.remarks]
        what = ", ".join(f"{WRITTEN.get(name, name)} ({count})" for name, count in counted.items())
        self.said = (f"{len(changed)} of {journal.books(len(self.books))} changed: {what}. Undo takes all of it back at once."
                     if changed else "Nothing had to change.")
        if self.result_of.problems:
            self.said += "\nNot every site answered each time. " + " ".join(self.result_of.problems.values())
        journal.say(self.said)
        for book, remark in self.remarks:
            journal.say(f"  {title_of(book)}: {remark.text}", True)
        return changed

    def done(self, result):
        self.work.stop()
        super().done(result)


class LookupRules(QDialog):
    """Which site is asked, and what may be used of it. The same as in the lookup itself, so it changes online at once."""

    def __init__(self, places, source, fields, online, parent=None):
        super().__init__(parent)
        self.setWindowTitle(STEPS[LOOKUP])
        self.places, self.fields, self.online, self.table = places, fields, online, None
        self.place = QComboBox()
        self.place.setAccessibleName("Site")
        for name, one in places.items():
            self.place.addItem(name)
            self.place.setItemData(self.place.count() - 1, wrap(one.about), Qt.ToolTipRole)
        self.place.setCurrentText(source.name)
        self.place.activated.connect(self._other_place)
        self.note = QLabel(wordWrap=True)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        layout = self.inside = QVBoxLayout(self)
        layout.addWidget(self.place)
        layout.addWidget(self.note)
        layout.addWidget(box)
        self.resize(430, 680)
        self._show_table()

    def _other_place(self):
        self.online.source = self.place.currentText()
        self._show_table()

    def _show_table(self):
        if self.table:
            self.inside.removeWidget(self.table)
            self.table.deleteLater()
        self.table = RulesTable(self.fields, self.online.rules, self.online.taste,
                                getattr(self.places[self.place.currentText()], "sources", {}))
        self.table.changed.connect(self._show_note)
        self.inside.insertWidget(1, self.table, 1)
        self._show_note()

    def _show_note(self):
        self.note.setText(about_rules(self.online.rules, self.fields))
