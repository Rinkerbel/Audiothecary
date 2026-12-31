"""The window that finds chapters by listening: with what, and what that takes."""

import math
import re
import sys
import threading
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPalette
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QPlainTextEdit,
    QProgressBar, QPushButton, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from converter import journal
from converter.audio import chapter_import, counts, durations, graphics, heard_right, listening, pauses, room, speech, speed, transcript
from converter.audio.chapter_names import heard_title
from converter.audio.engine import audio_language
from converter.books import kept_heard, kept_pauses, settings
from converter.books.languages import LANGUAGES
from converter.window import look, widgets
from converter.window.likely_dialog import LikelyList
from converter.window.live import Live
from converter.window.models_window import ModelsWindow
from converter.window.table import clock
from converter.window.tiles import FULL, GREY, ODD, SOFT, Fact, Tiles
from converter.window.widgets import wrap
from converter.window.words_dialog import WordsDialog
from converter.window.work import Work

QWIDGETSIZE_MAX = (1 << 24) - 1     # Qt has this only in C++
FOR_LANGUAGE = 10       # pieces that decide the language of a book
ABOUT = Qt.UserRole + 1     # what a choice in a list does, for the text below it
ONLY_NAMES = "names"        # what it does with the chapters of a book: True is to check them
PATIENCE = 300      # milliseconds of work before the window changes for it. What was heard before can take less in all
LONG = 2000         # the same before the settings are off if there is nothing to hear, because that is only a flash otherwise
OWN_TITLES = "own"          # or to look for their titles in the whole book
LISTED = "listed"           # or for those of a list that somebody brought along
NOT_BETWEEN = " It does not listen between two of them that follow each other."
WHICH_ONE = "https://github.com/Rinkerbel/Audiothecary/wiki/Finding-chapters-by-listening#which-one-to-choose"
folder = Path("speech")     # the app says where


def _saved(name, usual=""):
    return usual if settings.store is None else settings.store.value(f"Speech/{name}", usual, str)


def _save(name, value):
    if settings.store is not None:
        settings.store.setValue(f"Speech/{name}", value) if value else settings.store.remove(f"Speech/{name}")


def _name(service, kind, model):
    """Under which name something is kept that is different for every model of a service."""
    return f"{service.key}_{kind}_{model.replace('/', ' ')}"


def _number(name):
    return _read_number(_saved(name))


def _read_number(text):
    """Also with a comma. None if it is not a number that can be a price or a limit."""
    try:
        number = float(text.strip().replace(",", "."))
    except ValueError:
        return None
    return number if 0 <= number < 1e6 else None


def card_name(card):
    if not card:
        return "Processor"
    return f"{card.name} ({'CUDA' if card.kind == 'cuda' else 'Vulkan'})"


def _short(card):
    return f"{card.kind}_{re.sub(r'[^a-z0-9]+', '-', card.name.lower())}" if card else "processor"


def pace_name(model, card):
    """Under which name the speed of a model is kept. Every graphics card has its own."""
    return f"pace_{_short(card) + '_' if card else ''}{model.key}"


def measured(model, card):
    """The Speed that was measured on this computer, or None. Earlier versions kept one for each kind of card."""
    before = {"cuda": "pace_gpu_", "vulkan": "pace_vulkan_"}[card.kind] if card else ""
    known = speed.Speed.of(_saved(pace_name(model, card)))
    return known or (speed.Speed.of(_saved(before + model.key)) if before and not card.built_in else None)


def _state_of(shelf, card):
    """The program for a card and its driver, as a text that changes with them. Empty if that cannot be told."""
    try:
        there = Path(shelf.program(card)).stat()
    except OSError:
        return ""
    driver = [found[2] for found in graphics.nvidia_cards()[:1]] if card and card.kind == "cuda" else []
    return " ".join(map(str, [there.st_size, int(there.st_mtime), *driver]))


def surely_works(shelf, card):
    """Whether this program worked before, so that nobody has to try it again."""
    return bool(state := _state_of(shelf, card)) and _saved(f"works_{_short(card)}") == state


def keep_works(shelf, card, works):
    _save(f"works_{_short(card)}", _state_of(shelf, card) if works else "")


def chosen_card(cards, shelf):
    """The choice of the last time, and otherwise the best card that is not a part of the processor. None is the
    processor."""
    saved = _saved("runs_on") or ("Processor" if _saved("gpu") == "no" else "")     # gpu is what older versions saved
    if saved == "Processor":
        return None
    separate = [card for card in cards if not card.built_in]
    # On Linux, the app cannot download the program for CUDA, but the same card also works with Vulkan.
    vulkan = [card for card in separate if card.kind == "vulkan" and (shelf.program_size(card) or not shelf.program(graphics.CUDA))]
    best = separate if sys.platform == "win32" else vulkan + separate
    return next((card for card in cards if card_name(card) == saved), next(iter(best), None))


def chosen_model(shelf, card=None, memory=None, languages=()):
    """The choice of the last time, and otherwise the recommended one or the best that there is. None if there is none."""
    there = {model.key: model for model in shelf.models() if shelf.model(model)}
    usual = speech.recommended(card, memory, languages).key
    # Without a good card, Small is better than the larger ones, which take very long.
    small = () if usual == speech.BETTER else (speech.USUAL,)
    return next((there[key] for key in (_saved("model"), usual, *small, *reversed(there)) if key in there), None)


def saved_engine(book):
    """What turns a piece of this book into text, with the choices of the last time: (engine, its name). None if there
    is nothing that is ready, so that the user has to choose first."""
    language = speech.language_of(audio_language(book))
    service = next((service for service in speech.SERVICES if service.key == _saved("with")), None)
    if service:
        key, model = _saved(service.key + "_key"), _saved(service.key + "_model") or service.model
        try:
            base = service.base or speech.base_of(_saved(service.key + "_address"))
            per_minute = int(_saved(service.key + "_per_minute", str(service.per_minute)))
        except (speech.SpeechFailed, ValueError):
            return None
        if service.base and not key:
            return None
        journal.hide([key])
        return speech.Cloud(service, key, language, model, base, per_minute), f"{model} at {service.name}"
    shelf = speech.Shelf(folder)
    card = chosen_card(graphics.cards(), shelf)
    model = chosen_model(shelf, card, languages=[language])
    if not model or shelf.needed(model, card) or not shelf.program(card, model.program):
        return None
    return speech.on_this_computer(shelf, model, language, card), f"{model} on this computer"


# The model that was chosen for words, by its name. Empty for that of the last search.
FOR_WORDS = "Window/model_for_transcribing_again"


def engine_for_words(book):
    """What transcribes a part of this book: (engine, its name), or None. That is the model that was clicked last in the
    transcript, and otherwise that of the last search."""
    if name := widgets.load(FOR_WORDS, ""):
        if found := next((found for found in ready_engines(book) if found[1] == name), None):
            return found
    return saved_engine(book)


def ready_engines(book):
    """[(engine, its name)] of all that could do it: the choice of the last time, and every downloaded model."""
    found = [saved_engine(book)]
    shelf, language = speech.Shelf(folder), speech.language_of(audio_language(book))
    card = chosen_card(graphics.cards(), shelf)
    found += [(speech.on_this_computer(shelf, model, language, card), f"{model} on this computer")
              for model in shelf.models() if shelf.model(model) and shelf.program(card, model.program)]
    different = {}
    for engine, about in filter(None, found):
        different.setdefault(about, (engine, about))
    return list(different.values())


def minutes(low, high):
    """Two numbers of seconds as a text."""
    low, high = max(1, round(low / 60)), max(1, math.ceil(high / 60))
    if low >= high:
        return durations.minutes(high)
    return f"{low if high < 60 else durations.minutes(low)} to {durations.minutes(high)}"


READING = "Reading the book to find its pauses"
MUSIC = "Looking for music between the chapters"
LEFT_OUT = "Listening again where words were left out"
CUTTING = 0.1       # of the progress bar, for cutting the pieces out of the book before the model can listen


def languages_by_name():
    """{two letters: name in English} of all that speech recognition can be told."""
    return {short: next(word for word in names.split() if len(word) > 3).capitalize()
            for code, names in LANGUAGES.items() if (short := speech.language_of(code))}


class NotKnown(Exception):
    """For what only_known is about: something of this book was not heard yet."""


class _Counted:
    """An engine whose work the forecast gets to know. What was heard before does not come here."""

    def __init__(self, task, engine, other):
        self.task, self.engine, self.other = task, engine, other
        self.name, self.together = engine.name, engine.together

    def hear(self, book, spots, tools, progress=lambda share: None):
        return self.task._hear(self.engine, book, spots, tools, progress, self.other)


class _Task:
    """Listens to one book after another with the same settings, outside the window. Without cloud, it does so on this
    computer. The language can be None, for that of each book. missing is how chapters that are missing are looked for:
    empty for not at all, "same" for the same model, or the Model for that."""

    def __init__(self, shelf, model, cloud, card, language, words, missing, pace_name):
        self.shelf, self.model, self.cloud, self.card, self.language = shelf, model, cloud, card, language
        self.words, self.missing, self.pace_name = words, missing, pace_name
        self.jingle = ""            # "before" or "after", if every chapter has to start there
        self.only_names = False     # whether to listen for the names at the starts that a book has, instead of checking
        self.tell_heard = self.tell_known = speech.Local.tell_heard     # the second one for what was heard before
        self.tell_asked = lambda spots: None    # is called with the pieces that it listens to next, in this order
        self.goes_on = True         # whether it goes on with a search that another model did not finish
        self.only_known = False     # whether it only works out what was heard before, and raises NotKnown if that is not all
        self.others = ()            # the names of the engines whose pieces it uses for this book
        self.locked = listening.Locked()        # of this book
        self.began = None           # the book whose search is not finished yet
        self.keeps_begun = None     # writes that down, as soon as there is something new to do
        self.found = ()             # the pauses of this book, as soon as they are known
        self.pace_names = {None: pace_name}     # and that of the better model
        self.forecast = speed.Forecast()        # which this tells what happens. The window gives a better one
        self.without_card = False   # whether a graphics card was chosen and did not do it
        self.shares = []            # (kind, how much work a book was compared to what is usual), of those that were new

    @property
    def better(self):
        return self.missing if isinstance(self.missing, speech.Model) else None

    @property
    def listener(self):
        """What listens, as the user knows it."""
        return f"{self.cloud.model} at {self.cloud.service.name}" if self.cloud else str(self.model)

    def _engine(self, book, model, language=""):
        language = language or (speech.language_of(audio_language(book)) if self.language is None else self.language)
        engine = self.cloud.with_language(language) if self.cloud else speech.on_this_computer(self.shelf, model, language, self.card)
        engine.tell_heard = self.tell_heard
        return engine

    def _hear(self, engine, book, spots, tools, progress=lambda share: None, other=None):
        """What the engine hears, and the forecast gets to know what that takes. other is the key of another model than the
        usual one."""
        self._needs_new()
        sizes = [speed.work(spot, engine.model_of, self.card) for spot in spots]
        self.forecast.begin("hear", sum(sizes), other)
        self.tell_asked(spots)

        cut = heard = 0

        def show():
            progress(CUTTING * cut + (1 - CUTTING) * heard if cut else heard)      # a site gets its pieces one by one

        def tell_cut(share):
            nonlocal cut
            cut = share
            show()

        def tell(share):
            nonlocal heard
            heard = share
            self.forecast.progress(share)       # without the cutting, or the model would seem quicker than it is
            show()
        engine.tell_cut = tell_cut
        said = engine.hear(book, spots, tools, tell)
        self.forecast.end(-(-len(spots) // speech.TOGETHER))
        self.without_card = self.without_card or bool(self.card) and engine.used_card is False
        return said

    def _needs_new(self):
        if self.only_known:
            raise NotKnown
        if self.keeps_begun:
            self.keeps_begun, keeps = None, self.keeps_begun
            keeps()

    def _worked_out(self, book, engine, found, memory, tools, tell, check):
        """The language of a book that has none, from some pieces of it. A model of Whisper otherwise guesses it again for every
        short piece, and not always the same one."""
        if not isinstance(engine, speech.Local) or isinstance(engine, speech.Parakeet) or engine.language:
            return ""
        if memory.get("language") is None:
            # Those that it listens to anyway, so that this costs no time. The start of the book is often music.
            spots = (listening.start_spots(check, self.only_names) if check else
                     listening.first_spots(found, book.duration, self.locked)[1:])[:FOR_LANGUAGE]
            said = self._hear(engine, book, spots, tools, lambda share: tell("Working out the language", share)) if spots else []
            memory["language"] = language = speech.spoken_language(said)
            name = self._engine(book, self.model, language).name
            memory.setdefault(name, {}).update((spot, text) for spot, text in zip(spots, said)
                                               if not language or text.language == language)
            kept_heard.save(book, memory)
        return memory["language"]

    def listen(self, book, known, memory, tools, tell, names=(), check=(), openings=(), locked=listening.Locked(), own=()):
        """(pauses, result, problem). The pauses are there even if the listening went wrong. With check, a list of
        (start, name), it only looks whether those are right. own are the chapters that the book has now."""
        kept_heard.load(book, memory)
        self.others, self.began, self.found, self.locked = (), None, (), listening.Locked() if check else locked
        self.keeps_begun = None
        for spot, (_, name) in zip(listening.start_spots(self.locked.chapters), self.locked.chapters):  # so that the window has them too
            self.tell_known(spot, name + ".")
        self.forecast.next(book)
        show = tell

        def tell(text, share):
            self.forecast.step(text)
            show(text, share)
        engine, found = self._engine(book, self.model), known or kept_pauses.load(book)
        if found is None:
            self._needs_new()
            text = READING
            tell(text, 0)
            self.forecast.begin("read", book.duration)

            def told(share):
                self.forecast.progress(share)
                tell(text, share)
            found = pauses.everywhere(book, tools, told)
            self.forecast.end()
            kept_pauses.save(book, found)
            # As they are the next time, because a piece is only known again by its exact times.
            found = kept_pauses.load(book) or found
        self.found = found

        try:
            language = self._worked_out(book, engine, found, memory, tools, tell, check)
        except (speech.ConversionError, OSError) as error:
            return found, None, error
        if language:
            engine = self._engine(book, self.model, language)
        if not check:
            begins = partial(kept_heard.begins, book, self.listener, engine.name, self.goes_on)
            self.others, self.began, self.keeps_begun = begins(keeps=False), book, begins

        def work_of(engine, spots):
            return sum(speed.work(spot, engine.engine.model_of, self.card) for spot in spots)

        def hearing(engine, other=None):
            engine = _Counted(self, engine, other)
            # A better model is asked because the others may have heard it wrong.
            remembering = speech.Remembering(engine, memory, lambda: kept_heard.save(book, memory), () if other else self.others,
                                             self.tell_known)

            tried = memory.setdefault(kept_heard.GAPS, {}).setdefault(engine.name, set())

            def in_gaps(parts):
                """What is heard in the gaps of long pieces, or nothing where that was tried before. A gap with only music stays
                one, so every search would listen to it again."""
                new = [part for part in parts if part not in tried]
                said = engine.hear(book, [listening.Spot(start, start, end - start) for start, end in new], tools,
                                   lambda share: show(LEFT_OUT, share)) if new else []
                tried.update(new)
                heard = dict(zip(new, said))
                return [heard.get(part, "") for part in parts]

            def hear(spots, progress):
                known = work_of(engine, [spot for spot in spots if spot in remembering])
                self.forecast.coming(known, work_of(engine, spots) - known, other)
                if any(spot not in remembering for spot in spots):
                    progress(0)         # the model can take long to start, and this says what it is for
                said = remembering.hear(book, spots, tools, progress)
                if self.only_known:
                    return said
                # In long pieces, a model sometimes leaves out sentences.
                long = [number for number, spot in enumerate(spots) if spot.length > listening.WITH_TITLE and spot in remembering.memory]
                before = len(tried)
                texts = transcript.filled(
                    [(said[number], spots[number].listen, spots[number].listen + spots[number].length) for number in long], found, in_gaps)
                for number, text in zip(long, texts):
                    said[number] = remembering.memory[spots[number]] = text
                if len(tried) > before:     # which the next search would have to hear again otherwise
                    kept_heard.save(book, memory)
                return said
            return hear

        def voiceless(progress):
            if memory.get("voiceless") is None:
                if self.shelf.speech_finder():      # without that, nothing ever knows it
                    self._needs_new()
                self.forecast.begin("music", book.duration)

                def told(share):
                    self.forecast.progress(share)
                    progress(share)
                memory["voiceless"] = speech.voiceless(book, self.shelf, tools, told)
                self.forecast.end()
            return memory["voiceless"]
        usual, thorough = engine, None
        if self.missing:
            thorough = listening.Thorough(hearing(self._engine(book, self.better, language), self.better.key) if self.better else None, voiceless)
        about = book.title, book.author
        try:
            result = (listening.names_at(found, book.duration, check, hearing(usual), tell, self.words, engine.language, about)
                      if check and self.only_names else
                      listening.check(found, book.duration, check, hearing(usual), tell, self.words, engine.language, about) if check else
                      listening.find(found, book.duration, hearing(usual), tell, self.words, names, thorough,
                                     engine.language, openings, about, self.locked, own=own))
        except (speech.ConversionError, OSError) as error:
            if not check:
                self.so_far(book, found, memory, names, openings, own)      # which keeps how many chapters there are
            return found, None, error
        if not check and not self.only_known:
            kept_heard.finished(book)
        self.began = None
        if (not check or self.only_names) and engine.language in ("", "en"):         # other languages write titles in another way
            result.chapters = [(start, name if name in names else heard_title(name)) for start, name in result.chapters]
        if self.jingle and result.chapters and not check:
            self._to_jingle(book, result, found, tools, tell)
        if language:
            result.note += f" The language seems to be {languages_by_name().get(language, language)}."
        if self.card and engine.used_card is False:
            result.note += " The graphics card could not be used, so the processor did the work."
        if result.chapters and self.forecast.share()[0]:
            self.shares.append(self.forecast.share())
        return found, result, None

    def so_far(self, book, known, memory, names=(), openings=(), own=()):
        """(pauses, result, None) from only what was heard until it was stopped, without listening."""
        found = known or kept_pauses.load(book)
        if found is None:
            return None, None, None
        language = memory.get("language") or ""

        def heard_by(engine, others=()):
            pieces = {spot: text for name in (*others, engine.name) for spot, text in memory.get(name, {}).items()}
            return lambda spots, progress: [pieces.get(spot, "") for spot in spots]
        engine = self._engine(book, self.model, language)
        better = heard_by(self._engine(book, self.better, language)) if self.better else None
        thorough = listening.Thorough(better, lambda progress: memory.get("voiceless")) if self.missing else None
        result = listening.find(found, book.duration, heard_by(engine, self.others), words=self.words, names=names, thorough=thorough,
                                language=engine.language, openings=openings, about=(book.title, book.author), locked=self.locked,
                                own=own)
        if engine.language in ("", "en"):
            result.chapters = [(start, name if name in names else heard_title(name)) for start, name in result.chapters]
        result.heard, result.places = [(mark, text) for mark, text in result.heard if text], []
        if self.began is book:
            kept_heard.counted(book, len(result.chapters))
        return found, result, None

    def _to_jingle(self, book, result, found, tools, tell):
        """All chapters start before the jingle, or all after it."""
        self._needs_new()
        starts = [start for start, _ in result.chapters if start]
        try:
            parts = speech.voiceless(book, self.shelf, tools, lambda share: tell("Looking for a jingle before the chapters", share),
                                     listening.around_starts(starts, book.duration))
        except (speech.ConversionError, OSError) as error:
            result.note += f" It could not look for a jingle. {error}"
            return
        if parts is None:
            result.note += " It could not look for a jingle, because that needs a model on this computer."
            return
        moved = listening.at_jingle(starts, parts, found, self.jingle == "before")
        new = result.with_starts(moved)
        result.chapters, result.doubtful, result.right, result.made_up = new.chapters, new.doubtful, new.right, new.made_up
        result.note += (f" {len(moved)} start{'s' if len(moved) == 1 else ''} {self.jingle} {'its' if len(moved) == 1 else 'their'} jingle now." if moved else
                        " No start had to move because of a jingle.")

    def keep_pace(self):
        """What this run says about the next ones."""
        for other, (work, starts, seconds) in list(self.forecast.used.items()):
            if not self.cloud and not self.without_card and work >= speed.ENOUGH and (name := self.pace_names.get(other)):
                known = speed.Speed.of(_saved(name)) or speed.Speed(0, max(2 * speed.LEAST, seconds / work))
                _save(name, str(known.after(work, starts, seconds)))
        if self.cloud and self.cloud.pace.a_day:
            _save(_name(self.cloud.service, "a_day", self.cloud.model), str(self.cloud.pace.a_day))
        for kind, share in self.shares:
            _save(f"needs_{kind}", speed.with_share(_saved(f"needs_{kind}"), share))
        read = self.forecast.reading
        if read.work >= 600:
            _save("pace_reading", f"{read.seconds / read.work * 3600:.1f}")


class OwnEars:
    """Stands in the list of what can listen. The tag editor does the rest, see listen_yourself() there."""
    key, name = "ears", "BYOE, free"
    about = ("Bring your own ears: the app finds the pauses and plays what comes after each. You write down the chapter, or "
             "skip it. Chapters that the book already has stay, and it does not stop at those.")


def stars(best, quicker):
    """[(icon, model, what it says)]"""
    return [("star", best, "Recommended for this computer"), ("half star", quicker, "Also good, and much quicker")]


class _Form(QGridLayout):
    """Names, fields and the buttons that belong to some of them. A field without a button goes on to the right edge. Every
    column is always as wide as its widest part, also if that is hidden, so no field changes its length with what is chosen."""
    NAME, FIELD, BUTTON = range(3)

    def __init__(self):
        super().__init__()
        self.rows = {}              # {field: all that is shown and hidden with it}
        self.taken = 0              # the first row that has no button of a row above beside it
        self.next = 0               # Not rowCount(), which also counts the second row of a high button
        self.setColumnStretch(self.FIELD, 1)

    def add(self, name, field, button=None, high=1):
        """high is for how many rows the button is."""
        row, label = self.next, QLabel(name, buddy=field)
        self.next += 1
        self.addWidget(label, row, self.NAME)
        if button:
            self.addWidget(button, row, self.BUTTON, high, 1)
            self.taken = row + high
        self.addWidget(field, row, self.FIELD, 1, 1 if row < self.taken else 2)
        self.rows[field] = [part for part in (label, field, button) if part]
        for column, part in ((self.NAME, label), (self.BUTTON, button)):
            if part:
                self.setColumnMinimumWidth(column, max(self.columnMinimumWidth(column), part.sizeHint().width()))
        if isinstance(field, QComboBox):    # a long entry must not make it wider
            field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            field.setMinimumContentsLength(12)
            field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def add_wide(self, part, first=NAME):
        """Something without a name, from this column to the right edge."""
        self.addWidget(part, self.next, first, 1, 3 - first)
        self.next += 1
        self.rows[part] = [part]

    def show_row(self, field, on):
        for part in self.rows[field]:
            part.setVisible(on)

    def shows(self, field):
        return not field.isHidden()


class _About(QLabel):
    """What the choice in a list does, below that list. It always has room for the longest text of them, so that nothing below it
    moves with another choice."""

    def __init__(self, choices):
        super().__init__(wordWrap=True, alignment=Qt.AlignLeft | Qt.AlignTop)
        self.setForegroundRole(QPalette.PlaceholderText)
        self.choices = choices
        choices.currentIndexChanged.connect(self.show_choice)
        self.show_choice()

    def show_choice(self):
        self.setText(self.choices.currentData(ABOUT) or "")
        self.setMinimumHeight(self.heightForWidth(self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setMinimumHeight(self.heightForWidth(self.width()))

    def heightForWidth(self, width):
        room, flags = QRect(0, 0, width, 9999), int(Qt.AlignLeft | Qt.TextWordWrap)
        return max((self.fontMetrics().boundingRect(room, flags, self.choices.itemData(place, ABOUT) or "").height()
                    for place in range(self.choices.count())), default=0)


class ListenDialog(QDialog):
    """After exec(), result_ has the chapters and pauses those of the whole book. memory is a dict with what was
    heard in this book before, for the next time that this window opens. chapters are those that the book has now, and
    locked the starts of those that are right for sure."""

    stage = Signal(str, float, int)     # the step, its share and which book
    # Which book, where, what was heard, seconds of sound, whether it begins a chapter, and whether it was heard before.
    one_heard = Signal(int, float, str, float, bool, bool)
    asked = Signal(int, list)       # which book, and where it listens next
    FOR_ONE = True              # whether it is about one book, that somebody can listen to
    HAS_LIST = False            # whether there is always something that needs room
    ABOUT_EARS = OwnEars.about
    refreshed = Signal()        # for the window with the models
    insisted = None             # the size that it last asked for again

    def __init__(self, book, tools, known=None, memory=None, parent=None, chapters=(), locked=(), listed=("", ()), untimed=()):
        """listed is a list of titles to look for and what to call it, such as "12 titles from a site". untimed are the titles of the book
        that have no time yet."""
        super().__init__(parent)
        self.setWindowTitle("Find chapters by listening")
        self.book, self.tools, self.pauses = book, tools, known
        self.memory, self.result_ = {} if memory is None else memory, None
        self.shelf, self.work = speech.Shelf(folder), Work(self)
        self.pricing, self.prices = Work(self), {}      # what services themselves say: {key: {model: dollars}}
        self.looking, self.rooms = Work(self), {}       # the memory of every card, and for None that of the computer
        self.chapters, names = list(chapters), [name for _, name in chapters if name.strip()]
        self.locked, self.untimed = set(locked), list(untimed)
        self.tried = {}             # what the window with the models found out about the programs
        self.row = 0                # of the book that it works on
        self.looking_back = Work(self)      # for those chapters
        self.half_way = None        # what shows the chapters that were found until it was stopped
        self.asking = False         # whether the work is only the list of models
        self.forecast = self.task = None    # how long the run takes, and what does it
        self.can_grow = None        # whether the user can make the window larger, or None as long as nobody said
        self.hears = False          # whether it really reads or listens. If everything is known already, there is nothing to see
        self.waits = QTimer(self, singleShot=True, interval=PATIENCE, timeout=self._look_busy)
        self.waits_long = QTimer(self, singleShot=True, interval=LONG, timeout=self._refresh)
        self.stage.connect(self._show_stage)
        self.settings = QWidget()
        self.what = QComboBox()
        about_listed, listed = listed
        self.looks_for = {}         # the titles, for each choice that has its own
        given = [(f"Search the whole book for the {about_listed}", LISTED,
                  "Listens after the long pauses of the whole book for each of these titles, and writes them as they are in the list. "
                  "Chapters can move, be added or go away.")] if listed else []
        if listed:
            self.looks_for[LISTED] = list(listed)
        if len(names) >= listening.FEWEST:
            self.looks_for[OWN_TITLES] = names
        own = [(f"Search the whole book for the {len(names)} titles that it has now", OWN_TITLES,
                "Listens after the long pauses of the whole book, but only for these titles, and ignores the times of now. Chapters can "
                "move any distance, be added or go away. For good titles with very wrong times.")] if OWN_TITLES in self.looks_for else []
        for text, checks, about in (
                *given,
                ("Search the whole book for chapters", False,
                 "Listens after the long pauses of the whole book. Chapters can move, be added or go away. "
                 "For a book without chapters, or with wrong ones."),
                *own,
                (f"Check the {len(chapters)} chapters where they are now", True,
                 f"Only listens at the start of each chapter, and up to {listening.NEAR} seconds around it if the title is not said there. "
                 "Chapters can move, but titles stay, and none are added or go away. For times that are almost right. Much quicker."),
                ("Only listen for the titles", ONLY_NAMES,
                 "Only listens at the start of each chapter, and writes down the title that the reader says. No chapter moves, is added or "
                 "goes away. For chapters without good titles.")):
            if listed and checks in (True, ONLY_NAMES) and len(chapters) < 2:
                continue
            self.what.addItem(text, checks)
            self.what.setItemData(self.what.count() - 1, about, ABOUT)
        self.about_what = _About(self.what)
        self.about_locks = QLabel(wordWrap=True)
        self.about_locks.setForegroundRole(QPalette.PlaceholderText)
        self.which_one = QLabel(f'<a href="{WHICH_ONE}">Which one should I choose?</a>', openExternalLinks=True,
                                textInteractionFlags=Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self.which_one.setToolTip(wrap("Opens a flowchart in the wiki"))
        self.where = QComboBox()
        self.where.addItem("This computer, free", None)
        for service in speech.SERVICES:
            self.where.addItem(service.name + (" (works like OpenAI)" if not service.base else ""), service)
        self.where.addItem(OwnEars.name, OwnEars)
        self.local_model, self.model = QComboBox(), QComboBox(editable=True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.lineEdit().setPlaceholderText("Name of the model")
        self.manage = self._button("Manage…", self.manage_models)
        self.manage.setAccessibleName("Manage the models and what they run on")
        self.get_list = self._button("Get list", self.ask_models)
        self.address = QLineEdit(placeholderText="https://example.com/v1 or http://localhost:8000/v1")
        self.key = QLineEdit(echoMode=QLineEdit.Password)
        self.get_key = self._button("Get one…", lambda: QDesktopServices.openUrl(QUrl(self.service.keys)))
        self.per_minute = QSpinBox(maximum=1000, specialValueText="No limit")
        self.per_minute.setToolTip(wrap("Free accounts often have a limit. If the service still refuses, the app waits as "
                                        "long as it says."))
        self.language = QComboBox()
        self.language.addItem("Find out by itself", "")
        for short, name in sorted(languages_by_name().items(), key=lambda item: item[1]):
            self.language.addItem(name, short)
        self.language.setCurrentIndex(max(0, self.language.findData(speech.language_of(audio_language(book)))))
        self.form = _Form()
        self.form.add("What to do:", self.what)
        self.form.add_wide(self.about_what, _Form.FIELD)
        self.form.add_wide(self.about_locks, _Form.FIELD)
        self.form.add_wide(self.which_one, _Form.FIELD)
        self.form.add("Listen with:", self.where)
        self.form.add("Address:", self.address)
        self.form.add("Model:", self.model, self.get_list)
        self.form.add("Your key:", self.key, self.get_key)
        self.runs_on = QComboBox()
        # The button is as high as both lines, because it is about both.
        self.form.add("Model:", self.local_model, self.manage, 2)
        self.form.add("Runs on:", self.runs_on)
        self.about_stopped = QLabel(wordWrap=True)
        self.form.add_wide(self.about_stopped, _Form.FIELD)
        self.take_over = QCheckBox(checked=True)
        self.take_over.toggled.connect(self._refresh)
        self.form.add_wide(self.take_over, _Form.FIELD)
        self.manage.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.show_cards(graphics.cards())
        self.more = QToolButton(autoRaise=True, toolButtonStyle=Qt.ToolButtonTextBesideIcon)
        self.shows_more = _saved("more") == "yes"
        self.more.clicked.connect(self._switch_more)
        self.form.add_wide(self.more)
        self.edit_words = self._button("Words…", self.change_words, "The words and numbers that announce a chapter in every "
                                       "language. You can change them, and add a language.")
        self.form.add("Language of the book:", self.language, self.edit_words)
        self.words = QLineEdit(_saved("words"), placeholderText="Such as: Letter, Canto, Author's note")
        self.words.setToolTip(wrap("Words that announce a chapter in this book, with commas between them. The app knows "
                                   "chapter, part, prologue, epilogue, afterword and many others already."))
        self.form.add("Also listen for:", self.words)
        self.openings = {}          # {the names of an e-book: the first words of its chapters}
        self.names = QComboBox()
        self._add_names("As the reader says them", [], "Such as “Chapter 5” or “Epilogue”, or “Chapter 5: The Lake” if the reader says that.")
        self._add_names("Use titles from a file… (e-book, list, CSV)", None, "")
        self.names.activated.connect(self._chose_names)
        self.form.add("Chapter titles:", self.names)
        self.about_names = _About(self.names)
        self.form.add_wide(self.about_names, _Form.FIELD)
        self.missing = QComboBox()
        self.form.add("If some are missing:", self.missing)
        self.jingle = QComboBox()
        for name, key in (("Where the reader is heard", ""), ("Always before it", "before"), ("Always after it", "after")):
            self.jingle.addItem(name, key)
        self.jingle.setCurrentIndex(max(0, self.jingle.findData(_saved("jingle"))))
        self.jingle.setToolTip(wrap("For books with music between the chapters. Before it, a chapter begins with its music. After "
                                    "it, it begins when somebody speaks. It is the same for the whole book."))
        self.jingle.currentIndexChanged.connect(self._refresh)
        self.form.add("If there is a jingle, start:", self.jingle)
        self.form.add("Requests a minute:", self.per_minute)
        self.a_day, self.price = QLineEdit(), QLineEdit()
        self.a_day.setToolTip(wrap("Leave it empty for what the app knows. 0 is no limit."))
        self.price.setToolTip(wrap("Dollars. Leave it empty for what the app knows."))
        self.form.add("Requests a day:", self.a_day)
        self.form.add("Price for an hour of sound:", self.price)
        for edit, kind in ((self.a_day, "own_a_day"), (self.price, "own_price")):
            edit.textEdited.connect(lambda text, kind=kind: self._changed_rate(kind, text))
        self.about = Tiles()
        self.about.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # a long remark must not widen the window
        inside = QVBoxLayout(self.settings)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addLayout(self.form)
        inside.addWidget(self.about)
        self.bar, self.note = QProgressBar(maximum=1000), QLabel(wordWrap=True)
        self.heard = QPlainTextEdit(readOnly=True)
        self.heard.hide()
        self.likely = None          # the list of places that may be chapters, if no numbers were heard
        self.live = Live()
        self.one_heard.connect(self._show_said)
        self.asked.connect(self._show_asked)
        self.go, self.cancel = QPushButton(), QPushButton("Cancel")
        self.go.clicked.connect(self.start)
        self.cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.use_likely = self._button("Use these chapters", self._take)
        for button in (self.use_likely, self.go, self.cancel):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        views, says = ((self.heard, 1), (self.live, 1)), ((self.bar, 0), (self.note, 0))
        # Several books have a list that says what happens now, so a line above it would only be in its way.
        for part, grows in ((self.settings, 0), *(says + views if self.FOR_ONE else views + says)):
            layout.addWidget(part, grows)
        layout.addStretch()
        layout.addLayout(buttons)
        self.settings.setMinimumWidth(640)
        self._fill_local(_saved("model"))
        self.where.setCurrentIndex(max(0, next((n for n in range(1, self.where.count())
                                                if self.where.itemData(n).key == _saved("with")), 0)))
        self.where.currentIndexChanged.connect(self._chose)
        self.local_model.currentIndexChanged.connect(self._refresh)
        for change in (self.runs_on.currentIndexChanged, self.what.currentIndexChanged, self.missing.activated):
            change.connect(self._refresh)
        self.per_minute.valueChanged.connect(self._refresh)
        self.language.currentIndexChanged.connect(self._other_language)
        self.words.textChanged.connect(self._refresh)
        for change in (self.key.textChanged, self.model.editTextChanged, self.address.textChanged):
            change.connect(self._refresh)
        self._chose()

    @staticmethod
    def _button(text, action, tip=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setToolTip(wrap(tip))
        button.clicked.connect(lambda: action())
        return button

    def recommended(self):
        there = self.rooms.get(self.card)
        return speech.recommended(self.card, there and there.total, self.languages())

    def quicker(self):
        """The model that is also good and much quicker than the recommended one, or None."""
        return speech.quicker(self.recommended(), self.languages())

    def _other_language(self):
        """Not every model knows it, so another one can be recommended."""
        self._fill_local(self.local_model.currentData().key)
        self._refresh()

    def _fill_local(self, chosen=""):
        """The models that are there, and the recommended one if there is none."""
        self.on_disk, best = self._on_disk(), self.recommended()
        there = [model for model in self.shelf.models() if model.key in self.on_disk]
        self.local_model.blockSignals(True)
        self.local_model.clear()
        for model in there or [best]:
            self.local_model.addItem(str(model) if there else f"{model} (not downloaded yet)", model)
            for star, one, tip in stars(best, self.quicker()):
                if model == one:
                    row = self.local_model.count() - 1
                    self.local_model.setItemIcon(row, look.icon(star, look.tone(self.palette(), "odd")))
                    self.local_model.setItemData(row, tip, Qt.ToolTipRole)
        keys = [self.local_model.itemData(n).key for n in range(self.local_model.count())]
        usual = chosen_model(self.shelf, self.card, languages=self.languages())
        self.local_model.setCurrentIndex(
            next((keys.index(key) for key in (chosen, usual and usual.key) if key in keys), 0))
        self.local_model.blockSignals(False)

    def manage_models(self):
        ModelsWindow(self).exec()

    def change_words(self):
        """The languages that can be added are those that the chosen model knows."""
        model = self.local_model.currentData() if self.is_local else None
        known = {code: name for name, code in ((self.language.itemText(n), self.language.itemData(n))
                                               for n in range(self.language.count())) if code
                 and (model is None or heard_right.knows(model, code))}
        WordsDialog(known, self.language.currentData() or speech.language_of(audio_language(self.book)), self).exec()

    def choose_model(self, model):
        self._fill_local(model.key)
        self._refresh()

    def _on_disk(self):
        return [model.key for model in self.shelf.models() if self.shelf.model(model)]

    def look_again(self):
        """The user can delete models or add own ones in the folder while the window is open."""
        before, there = self.on_disk, self._on_disk()
        if there == before or self.work.busy:
            return
        self._fill_local(self.local_model.currentData().key)
        self._refresh()
        if gone := [key for key in before if key not in there]:
            self._tell(f"No longer in the folder: {', '.join(gone)}.")

    def event(self, event):
        if event.type() == QEvent.WindowActivate:
            self.look_again()
        return super().event(event)

    def _fill_missing(self):
        """The ways to look for missing chapters, of which some need a model that is better than the chosen one."""
        chosen = self.missing.currentData() if self.missing.count() else _saved("missing", "same").replace("no", "")
        chosen, model = getattr(chosen, "key", chosen), self.local_model.currentData()
        self.missing.blockSignals(True)
        self.missing.clear()
        self.missing.addItem("Only say which ones", "")
        self.missing.addItem("Search that whole part of the book", "same")
        for other in speech.MODELS if self.is_local and model.effort else ():
            there = self.shelf.model(other)
            if other.rank > model.rank and there:
                self.missing.addItem(f"Search it with {other}", other)
        keys = [getattr(self.missing.itemData(n), "key", self.missing.itemData(n)) for n in range(self.missing.count())]
        self.missing.setCurrentIndex(keys.index(chosen) if chosen in keys else 1)
        self.missing.blockSignals(False)

    def _about_locks(self):
        if not self.locked:
            return ""
        some = len(self.locked)
        text = ("All chapters are verified and stay as they are, so this can only add others." if some == len(self.chapters) and self.finds else
                f"{some} verified chapter{' stays as it is.' if some == 1 else 's stay as they are.'}")
        return text + (NOT_BETWEEN if self.finds and self._locked_of(self.book).length else "")

    @property
    def can_check(self):
        return len(self.chapters) > 1

    @property
    def checks(self):
        """Whether it only looks if the chapters that there are, are right."""
        what = self.what.currentData()
        return what not in self.looks_for and what

    @property
    def finds(self):
        """Whether it looks for chapters, and not only at those that there are."""
        return not self.checks

    @property
    def titles(self):
        """The titles that it looks for, or an empty list for all that the reader says."""
        if (what := self.what.currentData()) in self.looks_for:
            return self.looks_for[what]
        return self.names.currentData() or [] if self.finds else []

    @property
    def way(self):
        """How it looks for chapters that are missing, as for _Task."""
        return self.missing.currentData() if self.finds else ""

    @property
    def better(self):
        """The other model for the missing chapters, or None."""
        return self.way if isinstance(self.way, speech.Model) else None

    @property
    def must_install(self):
        """Whether the user has to install the program for the chosen model, because the app cannot download it."""
        return self.is_local and self.shelf.must_install(self.local_model.currentData(), self.card)

    def _needed(self):
        """Whether something has to be downloaded first."""
        return self.is_local and bool(self.shelf.needed(self.local_model.currentData(), self.card))

    def _add_names(self, text, names, about, row=None):
        row = self.names.count() if row is None else row
        self.names.insertItem(row, text, names)
        self.names.setItemData(row, about, ABOUT)

    @property
    def keeps_names(self):
        """Whether a name of the book stays if the one that was heard says the same. Not if the user gave other names."""
        return not self.titles

    def _chose_names(self, row):
        """The last entry asks for a file, whose names become an entry of their own."""
        if self.names.itemData(row) is not None:
            return
        self.names.setCurrentIndex(0)
        kinds = " ".join("*" + kind for kind in chapter_import.KINDS)
        path, _ = QFileDialog.getOpenFileName(self, "Chapter titles from a file", str(self.book.originals[0].parent),
                                              f"Files with chapters ({kinds})")
        if path:
            try:
                found = chapter_import.read(Path(path))
                names = [name for name in found.names if name.strip()]
            except chapter_import.CannotRead as error:
                self._tell(str(error))
                return
            if len(names) < listening.FEWEST:
                self._tell(f"{Path(path).name} has too few titles.")
                return
            if len(found.openings) == len(names):
                self.openings[tuple(names)] = found.openings
            self._add_names(f"Look for the {len(names)} titles in {Path(path).name}", names,
                            "Searches the whole book for each of these titles, and writes them as they are in the file."
                            + (" It also knows chapters by their first words." if tuple(names) in self.openings else ""), row)
            self.names.setCurrentIndex(row)

    @property
    def card(self):
        """The graphics card that does the work, or None for the processor."""
        return self.runs_on.currentData()

    def show_cards(self, cards):
        """The choice of the last time, and otherwise the best card that is not a part of the processor."""
        self.runs_on.clear()
        for card in (*cards, None):
            self.runs_on.addItem(card_name(card), card)
        chosen = chosen_card(cards, self.shelf)
        self.runs_on.setCurrentIndex(cards.index(chosen) if chosen else len(cards))

    @property
    def service(self):
        """None for this computer."""
        return self.where.currentData()

    @property
    def by_ear(self):
        return self.service is OwnEars

    @property
    def is_local(self):
        return self.service is None

    def _chose(self):
        """Another service, with what was typed for it the last time."""
        if (service := self.service) and not self.by_ear:
            for edit, name in ((self.key, "key"), (self.address, "address")):
                edit.setText(_saved(f"{service.key}_{name}"))
            try:
                self.per_minute.setValue(int(_saved(service.key + "_per_minute")))
            except ValueError:
                self.per_minute.setValue(service.per_minute)
            self._list_models(sorted(service.prices), _saved(service.key + "_model") or service.model)
            self._ask_prices(service)
        self.note.setText("")
        self._refresh()

    def _ask_prices(self, service):
        """The prices of now, if the service tells them. That needs no key."""
        if service.tells_prices and service.key not in self.prices:
            def then(prices, _):
                if prices:
                    self.prices[service.key] = prices
                    self._refresh()
            self.pricing.start(lambda stopped, _: speech.Cloud(service, "").prices(self.tools.until(stopped)), then)

    def _list_models(self, names, chosen):
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(names)
        self.model.setCurrentIndex(self.model.findText(chosen))
        self.model.setEditText(chosen)
        self.model.blockSignals(False)

    def _keep(self):
        """Remember what was chosen, for the next time."""
        service = self.service
        if self.by_ear:
            _save("with", service.key if service else "")
            return
        chosen = (service.key, self.model.currentText().strip()) if service else ("", self.local_model.currentData().key)
        if chosen != (_saved("with"), _saved(chosen[0] + "_model" if service else "model")):
            widgets.save(FOR_WORDS, "")         # the last choice counts, also for the transcript
        _save("with", service.key if service else "")
        _save("words", self.words.text().strip())
        _save("jingle", self.jingle.currentData())
        chosen = self.missing.currentData()
        _save("missing", getattr(chosen, "key", chosen) or "no")
        if self.runs_on.count() > 1:
            _save("runs_on", self.runs_on.currentText())
        if service is None:
            _save("model", self.local_model.currentData().key)
            return
        _save(service.key + "_key", self.key.text().strip())
        _save(service.key + "_address", self.address.text().strip() if not service.base else "")
        _save(service.key + "_per_minute", str(self.per_minute.value()))
        _save(service.key + "_model", self.model.currentText().strip())

    def _cloud(self):
        """What asks the service. SpeechFailed if the address cannot be right."""
        journal.hide([self.key.text().strip()])
        base = self.service.base or speech.base_of(self.address.text())
        return speech.Cloud(self.service, self.key.text().strip(), self.language.currentData(),
                            self.model.currentText().strip(), base, self.per_minute.value())

    def ask_models(self):
        try:
            cloud = self._cloud()
        except speech.SpeechFailed as problem:
            self._tell(str(problem))
            return
        chosen = self.model.currentText()

        def then(answer, problem):
            names, others = answer or ([], 0)
            self._refresh()
            if problem or not names:
                self._tell(f"{problem or 'It gave no list.'} You can also type the name of the model.")
                return
            self._list_models(names, chosen)
            self._refresh()
            self._tell(f"{len(names)} model{'s' if len(names) > 1 else ''} in the list. "
                       + (f"{others} others were left out, because they do not seem to turn a sound file into text. "
                          "If you know better, type the name." if others else ""))
        self.asking = True
        self.work.start(lambda stopped, _: cloud.models(self.tools.until(stopped)), then)
        self._refresh()
        self._tell("Asking for the list…")

    def _tell(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    # ---- what it takes

    def _measured(self, model):
        return measured(model, self.card)

    def speed(self, model):
        """(usual Speed, the slowest one that is likely, whether that was measured on this computer)"""
        if known := self._measured(model):
            return known, speed.Speed(known.start * 1.2, known.each * 1.2), True
        guess = speed.guess(model, self.card) if model.effort else 1
        # Another model that was tested here makes the guess better, above all one that is about as quick.
        others = [(abs(math.log(speed.guess(other, self.card) / guess)), known.start, known.each / speed.guess(other, self.card))
                  for other in speech.MODELS if model.effort and other.key != model.key and (known := self._measured(other))]
        if others:
            _, start, slower = min(others)
            return speed.Speed(start, guess * slower), speed.Speed(start * 2, 2 * guess * slower), False
        return speed.Speed(2 if self.card else 1, guess), speed.Speed(5 if self.card else 3, 2.5 * guess), False

    STOPPED = "Stopped."
    # While it listens, so that the window does not grow along with what it shows. That wide, the texts below the numbers fit.
    ROOM = QSize(900, 700)

    def _length(self):
        return self.book.duration

    def _to_do(self):
        """[(book, whether its pauses are known, whether only its chapters are checked)] of all that Start would do."""
        return [(self.book, self.pauses is not None, bool(self.checks))]

    def _places(self):
        """How many places it listens to: the fewest and the most, about."""
        few = most = 0
        for book, _, check in self._to_do():
            some = len(self._chapters_of(book))
            one, other = (some, (1 if self.checks == ONLY_NAMES else 5) * some) if check else listening.expected(self._to_search(book))
            few, most = few + one, most + other
        return few, most

    def _chapters_of(self, book):
        return self.chapters

    def _locked_of(self, book):
        return listening.Locked.of(self.chapters, self.locked, self.untimed)

    def _to_search(self, book):
        """Seconds of the book in which chapters can be."""
        return book.duration - self._locked_of(book).length

    def _plans(self):
        """What there is to do for every book, as far as anybody knows before."""
        plans = []
        for book, known, check in self._to_do():
            some = len(self._chapters_of(book))
            if check and self.checks == ONLY_NAMES:
                usual, shares, kind = some * self._work_of(listening.WITH_TITLE), [1], ""
            else:
                kind = "check" if check else "search" if self.way else "plain"
                usual, shares = (some if check else speed.usual_work(self._to_search(book))), speed.shares_of(_saved(f"needs_{kind}"), kind)
            plans.append(speed.Plan(book, 0 if known else book.duration, usual, shares, kind))
        return plans

    def _work_of(self, length):
        return speed.work(listening.Spot(0, 0, length), self.local_model.currentData() if self.is_local else None, self.card)

    def _each(self, model=None):
        """(usual Speed, the slowest one that is likely, where that comes from), or None if nobody knows."""
        if model or self.is_local:
            model = model or self.local_model.currentData()
            usual, slow, measured = self.speed(model)
            if not model.effort and not measured:
                return None
            return usual, slow, "Measured on this computer" if measured else "A rough guess"
        if pace := self.per_minute.value():
            return (each := speed.Speed(0, 60 / pace)), each, f"{pace} requests a minute"
        return None

    def _reading(self):
        """(seconds to find the pauses in an hour of sound, whether that was measured)"""
        known = _number("pace_reading")
        return known or speed.guess_reading(), bool(known)

    def _time(self, model=None):
        """(usual seconds, seconds that few runs go beyond, where that comes from), with 0 for what nobody knows. With a
        model, it is for that one instead of what is chosen. It is for all books together."""
        if not (each := self._each(model)):
            return 0, 0, "Not known yet for your own model" if self.is_local else \
                "Usually a few minutes" if self.service.base else "Not known for this address"
        (usual, slow, about), (reading, measured), low, high = each, self._reading(), 0, 0
        for plan in self._plans():
            low += plan.to_read / 3600 * reading + usual.seconds(speed.usually(plan.usual, plan.shares), speed.SMALL_STEPS)
            high += plan.to_read / 3600 * reading * (1.3 if measured else 3) + slow.seconds(
                speed.seldom_more(plan.usual, plan.shares), speed.SMALL_STEPS)
        return low, high, about

    def _forecast(self):
        """What tells how long the run still takes."""
        each = self._each()
        known = each[0].seconds(speech.TOGETHER) / speech.TOGETHER if each else 2
        sure = bool(each) and each[2] != "A rough guess"
        forecast = speed.Forecast(self._plans(), speed.Pace(known, speed.CERTAIN if sure else 2), self._reading()[0])
        if self.better and self.is_local:
            usual, _, measured = self.speed(self.better)
            forecast.paces[self.better.key] = speed.Pace(usual.seconds(speech.TOGETHER) / speech.TOGETHER,
                                                         speed.CERTAIN if measured else 2)
        return forecast

    def _if_missing(self):
        """(value, more) about how long the search takes for an hour of the book, or None."""
        if not self.way:
            return None
        pieces = 3600 / listening.STEP
        if not self.is_local:
            return f"{pieces:.0f} requests", "more per hour"
        model = self.better or self.local_model.currentData()
        usual, slow, measured = self.speed(model)
        if not model.effort and not measured:
            return None
        work = pieces * speed.work(listening.Spot(0, 0, listening.LONG), model, self.card)
        return minutes(usual.seconds(work), slow.seconds(work)), "more per hour"

    def _time_fact(self, model=None):
        if not self._to_do():
            return Fact("waiting", "Time", "No time", "", "Everything was heard before")
        usual, most, about = self._time(model)
        if not most:
            return Fact("waiting", "Time", about)
        low, high, chosen = speed.how_long(usual), speed.how_long(most, True), model or self.local_model.currentData()
        link = ("Test speed", self.test_speed) if self.is_local and not self._measured(chosen) and self.can_test(chosen) else ()
        return Fact("waiting", "Time", f"About {low}", f"seldom over {high}" if high != low else "", about,
                    ((SOFT, 0, 1), (FULL, 0, usual / most)),
                    "It keeps learning from the books that you listen to, so this gets more exact.", link)

    def can_test(self, model):
        """Whether the speed of a model can be measured now."""
        return bool(self.tools and self.book.duration > 30 and self.shelf.model(model)
                    and self.shelf.program(self.card, model.program))

    def test_speed(self):
        """Of the chosen model, in the window with the models, which closes when it is done."""
        window = ModelsWindow(self)
        window.test_and_close()
        window.exec()

    def _memory_fact(self, *models, guess=None):
        """What the largest of these models uses of the memory of the card, or of the computer. guess is how much there is,
        as long as that is not known."""
        needs = max((model.graphics if self.card else model.memory for model in models if model), default=0) << 20
        there, name = self.rooms.get(self.card, guess), "Graphics memory" if self.card and not self.card.built_in else "Memory"
        where = self.card.name if self.card else "The processor is busy during that time"
        if not needs:
            return Fact("memory", name, "Not known", detail=where)
        value = f"{needs / room.GB:.1f} GB"
        if not there:
            return Fact("memory", name, value, detail=where)
        value = f"{needs / room.GB:.1f} of {there.total / room.GB:.0f} GB"
        if there.free is None:
            return Fact("memory", name, value, "", where, ((FULL, 0, needs / there.total),))
        used = 1 - there.free / there.total
        short = needs > there.free
        return Fact("memory", name, value, f"{there.free / room.GB:.1f} GB free now",
                    "That is too little now. Close other programs first." if short else where,
                    ((GREY, 0, used), (ODD if short else FULL, used, used + needs / there.total)))

    def _facts(self):
        """Everything that is good to know before it starts."""
        yield self._time_fact()
        missing = self._if_missing()
        searching = missing and Fact(
            "search", "If chapters are missing", missing[0], missing[1], "Only for the hours where they should be")
        if self.is_local:
            yield self._memory_fact(self.local_model.currentData(), self.better)
            if not self.must_install and self._needed():
                model = self.local_model.currentData()
                yield Fact("download", "Before you start", "Get the model" if not self.shelf.model(model) else "Get the program",
                           "", f"{model} is not downloaded yet." if not self.shelf.model(model) else
                           f"Nothing is downloaded yet that works with: {card_name(self.card)}.")
            if unknown := self._unknown():
                yield Fact("attention", "Before you start", "Choose another model", "",
                           f"{self.local_model.currentData()} does not know {' and '.join(unknown)}. Another language is also fine, "
                           "if that is the one of the book.")
            if searching:
                yield searching
            yield Fact("private", "Privacy", "Stays here", "", "Nothing leaves this computer")
            if self.must_install:
                yield Fact("attention", "Before you start", "Install whisper.cpp", "",
                           f"The command {self.local_model.currentData().program} has to exist."
                           + (" Or choose something else under Runs on, which the app can download." if self.shelf.can_download() else ""))
            return
        service, model = self.service, self.model.currentText().strip()
        few, most = self._places()
        usual = min(most, max(few, round(sum(speed.usually(plan.usual, plan.shares) for plan in self._plans()))))
        if service.base or _number(_name(service, "own_price", model)) is not None:
            yield self._cost_fact(service, model, usual, most)
        sound, length = most * listening.CLIP, self._length()
        yield Fact("sent", "Privacy", f"{durations.minutes(math.ceil(sound / 60))} of sound", "at most",
                   f"Sent to {service.name if service.base else 'that address'}, without the title",
                   ((FULL, 0, sound / max(1, length)),),
                   "The key is kept as plain text in settings.ini, and given to nobody else.")
        limit, whose = self._limit(service, model)
        if limit:
            whole = max(most, limit)
            yield Fact("check", "Requests", f"{usual} to {most}" if most > usual else str(most), "",
                       f"A free account could do {limit} a day in {speech.CHECKED}" if whose == "free" else
                       f"Your account can do {limit} a day",
                       ((SOFT, 0, min(limit, most) / whole), (FULL, 0, min(limit, usual) / whole),
                        *([(ODD, limit / whole, 1)] if most > limit else [])),
                       "If a book needs more, go on the next day. What was heard is "
                       "kept." if most > limit else "", ("Your limits", service.limits))
        if searching:
            yield searching
        if service.remark:
            yield Fact("about", "Good to know", service.name, "", service.remark)

    @staticmethod
    def _limit(service, model, own=True):
        """(requests a day or 0, who says so: own, told or free). own is what the user typed."""
        for whose, limit in (("own", _number(_name(service, "own_a_day", model)) if own else None),
                             ("told", _number(_name(service, "a_day", model)) or None)):
            if limit is not None:
                return int(limit), whose
        return service.a_day.get(model, 0), "free"

    def _changed_rate(self, kind, text):
        """What the user typed counts at once, and also the next time. Something odd counts as nothing."""
        number = _read_number(text)
        _save(_name(self.service, kind, self.model.currentText().strip()), "" if number is None else f"{number:g}")
        self._show_facts()

    def _show_rates(self):
        """The own numbers for this model, and behind them those that count without."""
        if not (service := self.service):
            return
        model = self.model.currentText().strip()
        limit, whose = self._limit(service, model, own=False)
        per_hour = self.prices.get(service.key, service.prices).get(model)
        for edit, kind, known in (
                (self.a_day, "own_a_day", (f"{limit}, says {service.name}" if whose == "told" else
                                           f"{limit} for a free account") if limit else "No limit known"),
                (self.price, "own_price", "Not known" if per_hour is None else f"{per_hour:.3g}")):
            edit.setPlaceholderText(known)
            if not edit.hasFocus():
                edit.setText(_saved(_name(service, kind, model)))

    def _cost(self):
        """What tells the dollars for a number of places, or None if this computer does the work."""
        if self.is_local:
            return None
        service, model = self.service, self.model.currentText().strip()
        own = _number(_name(service, "own_price", model))
        now = self.prices.get(service.key) if own is None else {model: own}
        return lambda places: service.price(model, places, now)

    def _cost_fact(self, service, model, usual, most):
        now = self.prices.get(service.key)
        when, link = "Price of today" if now else f"Price of {speech.CHECKED}", ("See prices", service.page)
        own = _number(_name(service, "own_price", model))
        if own is not None:
            now, when = {model: own}, "With your own price"
        low, high = (service.price(model, places, now) for places in (usual, most))
        if high is None:
            return Fact("cost", "Cost", "Not known", "", "The app does not know the price of this model", link=link)
        if not high:
            return Fact("cost", "Cost", "Free", "", when, link=link)
        low, high = max(0.01, low), max(0.01, high)
        return Fact("cost", "Cost", f"Up to ${high:.2f}", "" if high == low else f"usually about ${low:.2f}",
                    when + (". Nothing with a free account" if service.a_day.get(model) and own is None else ""),
                    ((SOFT, 0, 1), (FULL, 0, low / high)), link=link)

    def _show_facts(self):
        self.about.show_facts(list(self._facts()))
        if self.is_local and self.card not in self.rooms and not self.looking.busy:
            card = self.card

            def then(found, _):
                self.rooms[card] = found
                if self.on_disk:
                    self._show_facts()
                    self.refreshed.emit()
                else:                   # a card with little memory gets another recommendation
                    self._refresh()
            self.looking.start(lambda *_: room.card_memory(card) if card else room.memory(), then)

    def told(self):
        """The facts as one text."""
        return "\n".join(map(str, self._facts()))

    def _switch_more(self):
        self.shows_more = not self.shows_more
        _save("more", "yes" if self.shows_more else "")
        with self._one_size():
            self._show_more()

    def _show_more(self):
        """The settings that most books do not need. If they are hidden, the button says which of them were changed."""
        shown, own_list = self.shows_more, self.finds and self.what.currentData() not in self.looks_for
        local, deepseek = self.is_local, self.service is not None and self.service.kind == "deepseek"
        for part, wanted in ((self.language, local or not deepseek), (self.words, True), (self.names, own_list),
                             (self.about_names, own_list),
                             (self.missing, self.finds), (self.jingle, self.finds), (self.per_minute, not local), (self.a_day, not local),
                             (self.price, not local)):
            self.form.show_row(part, shown and wanted)
        changed = [self.language.currentText()] if self.language.currentData() else []
        if words := self.words.text().strip():
            changed.append(f"also {words}")
        if self.names.currentIndex() and own_list:
            changed.append("titles from a list")
        if self.finds and self.jingle.currentData():
            changed.append(f"start {self.jingle.currentData()} the jingle")
        if self.better:
            changed.append(f"missing ones with {self.better}")
        self.more.setArrowType(Qt.DownArrow if shown else Qt.RightArrow)
        text = "More options" + (f"  ({', '.join(changed)})" if changed and not shown else "")
        self.more.setText(self.more.fontMetrics().elidedText(text, Qt.ElideRight, self.settings.minimumWidth() - 80))
        self.more.setToolTip(wrap(", ".join(changed)))

    def _can_grow(self, can):
        """Without a text to read, the window is as large as its settings, and grows and shrinks with them."""
        layout = self.layout()
        if can is None or can == (layout.sizeConstraint() != QLayout.SetFixedSize):
            return
        size = self.size()
        if can:
            layout.setSizeConstraint(QLayout.SetMinimumSize)
            self.setMaximumSize(QWIDGETSIZE_MAX, QWIDGETSIZE_MAX)
            self.resize(size.expandedTo(self.ROOM))
        else:
            layout.setSizeConstraint(QLayout.SetFixedSize)

    def setVisible(self, visible):
        """Some texts only know how high they are once the window is shown. It has to open in its final size, because on
        Wayland the desktop can still confirm the first size after the window has grown, and then everything is squashed."""
        if visible and not self.isVisible():
            widgets.settle(self)
        super().setVisible(visible)

    def resizeEvent(self, event):
        """The same can happen when the window grows or shrinks with its settings. It asks once for every size, because a
        desktop that puts windows beside each other may insist on its own."""
        super().resizeEvent(event)
        wanted = self.layout().totalSizeHint()
        if self.layout().sizeConstraint() != QLayout.SetFixedSize or event.size() == wanted:
            self.insisted = None
        elif self.insisted != wanted:
            self.insisted = wanted
            QTimer.singleShot(0, self, self._insist)

    def _insist(self):
        if self.insisted and self.layout().sizeConstraint() == QLayout.SetFixedSize:
            self.resize(self.layout().totalSizeHint())

    @contextmanager
    def _one_size(self):
        """What is shown and hidden in here changes the size of the window once, and not again with every row. All of it is drawn
        at once then: the desktop shows the new size right away, with an empty strip in it for as long as the app is busy with
        something else."""
        layout = self.layout()
        if not layout.isEnabled():      # inside of another one
            yield
            return
        size = self.size()
        layout.setEnabled(False)
        try:
            yield
        finally:
            layout.setEnabled(True)
            self._can_grow(self.can_grow)       # not before, or it would be drawn with everything in its old place
            layout.activate()
            if self.size() != size and self.isVisible():
                self.repaint()

    def _refresh_own_ears(self):
        """There is nothing to choose for them."""
        for field in self.form.rows:
            self.form.show_row(field, field is self.where)
        for part in (self.about, self.bar, self.live, self.use_likely):
            part.hide()
        self.note.setText(self.ABOUT_EARS)
        self.note.show()
        self.cancel.setText("Cancel")
        self.go.setText("Start")
        self.go.setEnabled(True)
        self.can_grow = self.HAS_LIST
        self.refreshed.emit()

    def _refresh(self):
        with self._one_size():
            self._refresh_own_ears() if self.by_ear else self._refresh_settings()

    def _refresh_settings(self):
        if self.work.busy and not self.asking and not self.hears:       # mostly over in a moment, so nothing moves for it
            for part in (self.settings, self.go, self.use_likely):
                part.setEnabled(False)
            self.cancel.setText("Stop")
            return
        self.about.show()
        self.form.show_row(self.where, True)
        self.form.show_row(self.more, True)
        busy, service, local = self.work.busy, self.service, self.is_local
        listening_now = busy and not self.asking and self.hears
        if not self.on_disk and self.local_model.currentData() != self.recommended():
            self._fill_local()
        self._fill_missing()
        for part in (self.what, self.about_what, self.which_one):
            self.form.show_row(part, self.can_check or LISTED in self.looks_for)
        self.about_locks.setText(self._about_locks())
        self.form.show_row(self.about_locks, bool(self.about_locks.text()))
        self.settings.setVisible(not listening_now and not self.likely)
        self.settings.setEnabled(not busy)
        # Several books have it in their list, and after Stop the note says it.
        about = str(next(iter(self._stopped()), "")) if self.FOR_ONE and not self.note.text().startswith(self.STOPPED) else ""
        self.about_stopped.setText(about)
        self.form.show_row(self.about_stopped, bool(about))
        others = self._stopped_with_others()
        self.form.show_row(self.take_over, bool(others))
        if others:
            models = {stopped.model for stopped in others}
            self.take_over.setText(f"Go on where {models.pop() if len(models) == 1 else 'the other models'} stopped"
                                 + ("" if self.FOR_ONE else f", for {len(others)} book{'' if len(others) == 1 else 's'}"))
            self.take_over.setToolTip(wrap("Only listens to what was not heard yet. Without this, the model that is chosen now "
                                         "listens to everything itself."))
        for field in (self.local_model, self.runs_on):
            self.form.show_row(field, local)
        self.form.show_row(self.model, not local and service.kind != "deepseek")
        self.form.show_row(self.address, not local and not service.base)
        self.form.show_row(self.key, not local)
        stopped = self.half_way is not None and self.result_ is not None and bool(self.result_.chapters)
        self.use_likely.setVisible((bool(self.likely) or stopped) and not busy)
        self.use_likely.setEnabled(True)
        if self.likely:
            self.use_likely.setEnabled(not self.likely.problem)
        self._show_more()
        self._show_rates()
        self._show_facts()
        self.bar.setVisible(listening_now and self.FOR_ONE)     # several books have it in their list
        self.live.setVisible(listening_now)
        if not busy or self.asking:
            self.live.end()
        self.note.setVisible(bool(self.note.text()))
        self.go.setVisible(not listening_now)
        self.cancel.setText("Stop" if busy else "Cancel")
        self.go.setText("Listen again…" if self.likely else "Choose what to download…" if not self.must_install and self._needed() else
                        "Go on with the search" if self._goes_on() else "Start")
        if local:
            ready = not self.must_install and bool(self._needed() or not self._unknown())
        else:
            has_key = bool(self.key.text().strip())
            self.get_key.setVisible(bool(service.keys))
            self.key.setPlaceholderText("" if service.base else "Only if it needs one")
            self.get_list.setEnabled(has_key if service.base else bool(self.address.text().strip()))
            ready = self.get_list.isEnabled() and bool(self.model.currentText().strip() or service.kind == "deepseek")
        self.go.setEnabled(ready and not busy)
        self.can_grow = self.HAS_LIST or listening_now or not self.heard.isHidden() or bool(self.likely)
        self.refreshed.emit()

    @property
    def listener(self):
        """What is chosen to listen, as _Task calls it."""
        return (f"{self.model.currentText().strip()} at {self.service.name}" if not self.is_local else
                str(self.local_model.currentData()))

    def _stopped(self):
        """The searches that this one can go on with."""
        return [stopped for book, _, checked in self._to_do() if not checked and (stopped := kept_heard.stopped(book))]

    def _stopped_with_others(self):
        return [stopped for stopped in self._stopped() if stopped.model != self.listener]

    def _goes_on(self):
        stopped = self._stopped()
        return bool(stopped) and (self.take_over.isChecked() or len(self._stopped_with_others()) < len(stopped))

    # ---- listening

    def start(self):
        if self.work.busy:          # a second click, before the button is off
            return
        if self.by_ear:
            self._keep()
            self.accept()
            return
        if self.likely:             # back to the settings
            self._drop_likely()
            self._refresh()
            return
        self.look_again()
        if self._needed():
            self.manage_models()
            return
        if not (task := self._task()):
            return
        known, book, memory, names, own = self.pauses, self.book, self.memory, self.titles, self.chapters
        check, openings = self.chapters if self.checks else (), self.openings.get(tuple(names), ())
        ended = threading.Event()
        self.half_way = None if check else lambda: self._show_so_far(task, ended, names, openings)

        def job(stopped, _):
            tell, tools = self._teller(stopped), self.tools.until(stopped)
            task.tell_heard, task.tell_known = self._hearer(task, stopped), self._hearer(task, stopped, before=True)
            task.tell_asked = self._planner(stopped)
            try:
                return task.listen(book, known, memory, tools, tell, names, check, openings, self._locked_of(book), own)
            finally:
                ended.set()

        def then(answer, problem):
            if answer:
                self.pauses, self.result_, problem = answer
            journal.say(f"Listening failed: {problem}" if problem else
                        f"Listening found {len(self.result_.chapters)} chapters, {len(self.result_.doubtful)} of them "
                        f"not certain, from {len(self.result_.heard)} places")
            task.keep_pace()
            if self.result_ and self.result_.chapters:
                self.accept()
                return
            self.note.setText(str(problem) if problem else self.result_.note)
            if self.result_ and self.result_.places:
                self.note.setText("")       # the list says it
                self._show_likely()
            elif self.result_:
                self.heard.setPlainText("What was heard after the long pauses:\n\n" + "\n".join(
                    f"{clock(start)}  {text or '(nothing)'}" for start, text in self.result_.heard))
            self.heard.setVisible(bool(self.result_) and not self.likely)
            self._fill_local(self.local_model.currentData().key)
            self._refresh()
        self.heard.hide()
        self._drop_likely()
        self._say_start(task, [book], check)
        self._begin(job, then, names, openings, {0: check})

    def _show_so_far(self, task, ended, names, openings):
        """After Stop: the chapters that were found until then can be used."""
        book, known, memory, own = self.book, self.pauses, self.memory, self.chapters

        def job(*_):
            ended.wait(10)          # it still keeps the last pieces that it heard
            return task.so_far(book, known, memory, names, openings, own)

        def then(answer, problem):
            if answer and answer[0]:
                self.pauses, result, _ = answer
                if result.chapters:
                    self.result_ = replace(result, note=f"It was stopped halfway. {result.note}")
                    self.note.setText(f"{self.STOPPED} {counts.chapters(len(result.chapters))} were found until then.")
            self._refresh()
        self.looking_back.start(job, then)

    def _take(self):
        self.take_likely() if self.likely else self.accept()

    def _show_likely(self):
        """The list takes the place of the settings, which can be shown again with the button for another try."""
        self._drop_likely()
        self.likely = LikelyList(self.book, self.result_.places, self.tools, self)
        self.likely.changed.connect(lambda: self.use_likely.setEnabled(not self.likely.problem))
        self.layout().insertWidget(self.layout().indexOf(self.heard), self.likely, 1)

    def _drop_likely(self):
        if self.likely:
            self.likely.stop()
            self.layout().removeWidget(self.likely)
            self.likely.hide()
            self.likely.deleteLater()
            self.likely = None

    def take_likely(self):
        """The ticked places become the chapters."""
        chapters, doubtful = self.likely.chapters(), self.likely.doubtful()
        self.result_ = replace(self.result_, chapters=chapters, doubtful=doubtful, places=[],
                               note=f"{counts.chapters(len(chapters))} were chosen by their pauses.")
        journal.say(f"{len(chapters)} chapters were chosen from places without numbers")
        self.accept()

    def _task(self):
        """What does the listening with the settings of now, or None if something is wrong with them."""
        try:
            cloud = None if self.is_local else self._cloud()
        except speech.SpeechFailed as problem:
            self._tell(str(problem))
            return None
        self._keep()
        self.task = task = self._new_task(cloud)
        self.forecast = task.forecast = self._forecast()
        return task

    def _new_task(self, cloud):
        model = self.local_model.currentData()
        task = _Task(self.shelf, model, cloud, self.card if self.is_local else None, self.language.currentData(),
                     self.words.text().split(","), self.way,
                     pace_name(model, self.card))
        task.jingle = self.jingle.currentData() if self.finds else ""
        task.only_names = self.checks == ONLY_NAMES
        task.goes_on = self.take_over.isChecked()
        if self.better and self.is_local:
            task.pace_names[self.better.key] = pace_name(self.better, self.card)
        return task

    def languages(self):
        """Those of the books, with an empty text for one that is not known."""
        chosen = self.language.currentData()
        return [speech.language_of(audio_language(book)) for book in self._books()] if chosen is None else [chosen]

    def _unknown(self):
        """The names of the languages that the chosen model on this computer cannot hear."""
        names = languages_by_name()
        return sorted({names.get(language, language) for language in self.languages()
                       if not heard_right.knows(self.local_model.currentData(), language)})

    def _books(self):
        return [self.book]

    @staticmethod
    def _say_start(task, books, check=False):
        journal.say(f"Listening to {'check' if check else 'find'} the chapters of "
                    f"{journal.listed([book.title or book.path.stem for book in books])}, with "
                    + task.listener + ("" if task.cloud else f" on {task.card.name if task.card else 'the processor'}"))

    def _teller(self, stopped, row=0):
        def tell(text, share):
            if not stopped.is_set():
                self.stage.emit(text, share, row)
        return tell

    def _hearer(self, task, stopped, row=0, before=False):
        def heard(spot, text):
            if not stopped.is_set():
                # The silence after a title is often all that tells where it ends.
                begins = self.live.begins_chapter(row, spot.mark, listening.with_silences(spot, text, task.found),
                                                  spot.length if listening.searched(spot) else 0)
                self.one_heard.emit(row, spot.mark, text, spot.length, begins, before)
        return heard

    def _planner(self, stopped, row=0):
        def asked(spots):
            if not stopped.is_set():
                self.asked.emit(row, [spot.mark for spot in spots])
        return asked

    def _show_asked(self, row, marks):
        if self.work.busy:
            self._begins_to_hear()
            self.live.plan(row, marks)

    def _show_said(self, row, mark, text, length, is_chapter, before):
        if self.work.busy:
            self.live.said(row, self._name_of(row), mark, text, length, is_chapter, before)

    @staticmethod
    def _name_of(row):
        """Of a book, if there are several."""
        return ""

    def _begin(self, job, then, names=(), openings=(), checked=None):
        """checked has the chapters of each book, as {row: chapters}, if it only listens to those."""
        self.asking, self.hears, self.result_, self.stage_name, self.stage_share = False, False, None, "Starting", 0
        self.looking_back.stop()
        self.bar.setValue(0)
        self.live.begin(self.words.text().split(","), names, self.language.currentData() or "", self.forecast,
                        [book.duration for book in self._books()], self.card if self.is_local else None, self._cost(),
                        openings, checked, self.checks == ONLY_NAMES)
        self.work.start(job, then)
        self.waits.start()
        self.waits_long.start()

    def _begins_to_hear(self):
        if not self.hears:
            self.hears = True
            if not self.waits.isActive():
                self._look_busy()

    def _look_busy(self):
        if self.work.busy and not self.asking and self.hears:
            # The line with the step would make the window grow first. Several books have that in their list.
            with self._one_size() if self.FOR_ONE else nullcontext():
                self._show_step(self.stage_name, self.row, self.stage_share)
                self._refresh()

    def _show_step(self, text, row, share=0):
        """What it does now. Without a time, because that for everything is right above, and in the last step both would say the
        same."""
        self.note.setText(f"{text}…" if text else "")
        self.note.setVisible(bool(text))
        self.bar.setValue(round(share * 1000))

    def _show_stage(self, text, share, row=0):
        """Only real work tells about its steps, and nothing that was heard before."""
        if self.work.busy and not self.asking:
            self.stage_name, self.stage_share = text, share
            self._begins_to_hear()
            if text in (READING, MUSIC):
                self.live.sweep(row, share)
            if not self.waits.isActive():
                self._show_step(text, row, share)

    def reject(self):
        """The button stops the work first, and closes the window the next time."""
        if self.work.busy:
            if not self.asking:
                journal.say(f"Stopped: {self.stage_name or 'listening'}")
                self.task and self.task.keep_pace()     # a part of a book also says how quick the model is
            self.work.stop()
            was_listening = not self.asking
            self.note.setText(self.STOPPED if was_listening else "")
            if was_listening and self.half_way:
                self.half_way()
            self._fill_local(self.local_model.currentData().key)
            self._refresh()
        else:
            super().reject()

    def done(self, result):
        if self.likely:
            self.likely.stop()
        self.live.end()
        self.waits.stop()
        self.waits_long.stop()
        self.looking_back.stop()
        self.looking.stop()
        self.pricing.stop()
        super().done(result)
