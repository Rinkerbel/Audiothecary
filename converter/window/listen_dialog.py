"""The window that finds chapters by listening: with what, and what that takes."""

import math
import time
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from converter.audio import chapter_import, graphics, listening, pauses, speech
from converter.audio.engine import audio_language, processors
from converter.books import settings
from converter.books.languages import LANGUAGES
from converter.window.table import clock
from converter.window.widgets import MessageBox, wrap
from converter.window.work import Work

folder = Path("speech")     # the app says where


def _saved(name, usual=""):
    return usual if settings.store is None else settings.store.value(f"Speech/{name}", usual, str)


def _save(name, value):
    if settings.store is not None:
        settings.store.setValue(f"Speech/{name}", value) if value else settings.store.remove(f"Speech/{name}")


def _megabytes(size):
    return f"{size / (1 << 20):.0f} MB"


def minutes(low, high):
    """Two numbers of seconds as a text."""
    low, high = max(1, round(low / 60)), max(1, math.ceil(high / 60))
    if high >= 90:
        return f"{low / 60:.1f} to {high / 60:.1f} hours".replace(".0 ", " ")
    return f"{low} minute{'s' if low > 1 else ''}" if low == high else f"{low} to {high} minutes"


def time_left(spent, share, shown=False):
    """What is left of this step, going by what it took so far. Nothing if it is too early to say, or almost done.

    shown says whether there is a time already. If not, a step that ends soon does not get one any more.
    """
    if spent < 3 or not 0.05 <= share < 1:
        return ""
    left = spent * (1 - share) / share
    if left < (5 if shown else 15):
        return ""
    seconds, whole = 5 * round(left / 5), round(left / 60)
    if seconds < 60:
        return f"About {seconds} seconds left."
    if whole < 60:
        return f"About {whole} minute{'s' if whole > 1 else ''} left."
    return f"About {whole // 60} h {whole % 60:02} min left."


class _Task:
    """Listens to one book after another with the same settings, outside the window. Without cloud, it does so on this
    computer. The language can be None, for that of each book. missing is how chapters that are missing are looked for:
    empty for not at all, "same" for the same model, or the Model for that."""

    def __init__(self, shelf, model, cloud, card, language, words, missing, pace_name):
        self.shelf, self.model, self.cloud, self.card, self.language = shelf, model, cloud, card, language
        self.words, self.missing, self.pace_name, self.seconds, self.places = words, missing, pace_name, 0, 0

    @property
    def better(self):
        return self.missing if isinstance(self.missing, speech.Model) else None

    def prepare(self, stopped, tell):
        if not self.cloud:
            for model in filter(None, (self.model, self.better)):
                self.shelf.get(model, stopped, lambda share, name=model.key: tell(f"Downloading {name}", share), self.card)

    def _engine(self, book, model):
        language = speech.language_of(audio_language(book)) if self.language is None else self.language
        return self.cloud.with_language(language) if self.cloud else speech.Local(self.shelf, model, language, self.card)

    def listen(self, book, known, memory, tools, tell, names=(), check=()):
        """(pauses, result, problem). The pauses are there even if the listening went wrong. With check, a list of
        (start, name), it only looks whether those are right."""
        engine, found = self._engine(book, self.model), known
        if found is None:
            text = "Reading the book to find its pauses"
            tell(text, 0)
            found = pauses.everywhere(book, tools, lambda share: tell(text, share))

        def hearing(engine):
            remembering = speech.Remembering(engine, memory)

            def hear(spots, progress):
                new, began = sum(spot not in remembering.memory for spot in spots), time.monotonic()
                said = remembering.hear(book, spots, tools, progress)
                if engine is usual and all(spot.length == listening.CLIP for spot in spots):
                    self.seconds += time.monotonic() - began
                    self.places += new
                return said
            return hear

        def voiceless(progress):
            if memory.get("voiceless") is None:
                memory["voiceless"] = speech.voiceless(book, self.shelf, tools, progress)
            return memory["voiceless"]
        usual, thorough = engine, None
        if self.missing:
            thorough = listening.Thorough(hearing(self._engine(book, self.better)) if self.better else None, voiceless)
        try:
            result = (listening.check(found, book.duration, check, hearing(usual), tell, self.words) if check else
                      listening.find(found, book.duration, hearing(usual), tell, self.words, names, thorough))
        except (speech.ConversionError, OSError) as error:
            return found, None, error
        if self.card and engine.used_card is False:
            result.note += " The graphics card could not be used, so the processor did the work."
        return found, result, None

    def keep_pace(self):
        """How long one place takes on this computer, for the next estimate."""
        if not self.cloud and self.places >= 10:
            _save(self.pace_name, f"{self.seconds / self.places:.3f}")


class ListenDialog(QDialog):
    """After exec(), result_ has the chapters and pauses those of the whole book. memory is a dict with what was
    heard in this book before, for the next time that this window opens. chapters are those that the book has now."""

    stage = Signal(str, float)

    def __init__(self, book, tools, known=None, memory=None, parent=None, chapters=()):
        super().__init__(parent)
        self.setWindowTitle("Find chapters by listening")
        self.book, self.tools, self.pauses = book, tools, known
        self.memory, self.result_ = {} if memory is None else memory, None
        self.shelf, self.work = speech.Shelf(folder), Work(self)
        self.chapters, names = list(chapters), [name for _, name in chapters if name.strip()]
        self.asking = False         # whether the work is only the list of models
        self.stage.connect(self._show_stage)
        intro = QLabel("The app listens to a few seconds after every long pause, and makes a chapter where the reader "
                       "says something like “Chapter 5”. If the reader never does that, this finds nothing.",
                       wordWrap=True)
        self.settings = QWidget()
        self.what = QComboBox()
        self.what.addItem("Find the chapters", False)
        self.what.addItem(f"Check the {len(chapters)} chapters that the book has", True)
        self.where = QComboBox()
        self.where.addItem("This computer, free (Whisper)", None)
        for service in speech.SERVICES:
            self.where.addItem(service.name + (" (works like OpenAI)" if not service.base else ""), service)
        self.local_model, self.model = QComboBox(), QComboBox(editable=True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.lineEdit().setPlaceholderText("Name of the model")
        self.remove = self._button("Delete download", self._remove)
        self.get_list = self._button("Get list", self.ask_models, "Asks the service which models it has")
        self.address = QLineEdit(placeholderText="https://example.com/v1 or http://localhost:8000/v1")
        self.key = QLineEdit(echoMode=QLineEdit.Password)
        self.get_key = self._button("Get one…", lambda: QDesktopServices.openUrl(QUrl(self.service.keys)))
        self.per_minute = QSpinBox(maximum=1000, specialValueText="No limit")
        self.per_minute.setToolTip(wrap("Free accounts often have a limit. If the service still refuses, the app waits as "
                                        "long as it says."))
        self.language = QComboBox()
        self.language.addItem("Find out by itself", "")
        for name, short in sorted((next(word for word in names.split() if len(word) > 3).capitalize(),
                                   speech.language_of(code)) for code, names in LANGUAGES.items()):
            if short:
                self.language.addItem(name, short)
        self.language.setCurrentIndex(max(0, self.language.findData(speech.language_of(audio_language(book)))))
        self.form = QFormLayout(fieldGrowthPolicy=QFormLayout.AllNonFixedFieldsGrow)
        self.form.addRow("What to do:", self.what)
        self.form.addRow("Listen with:", self.where)
        self.address_line = self._line("Address:", self.address)
        self.local_line = self._line("Model:", self.local_model, self.remove)
        self.model_line = self._line("Model:", self.model, self.get_list)
        self.key_line = self._line("Your key:", self.key, self.get_key)
        self.form.addRow("Requests a minute:", self.per_minute)
        self.runs_on = QComboBox()
        self.form.addRow("Runs on:", self.runs_on)
        self.show_cards(graphics.cards())
        self.form.addRow("Language of the book:", self.language)
        self.words = QLineEdit(_saved("words"), placeholderText="Such as: Letter, Canto, Author's note")
        self.form.addRow("Also listen for:", self.words)
        self.names = QComboBox()
        self.names.addItem("Only what is heard", [])
        if len(names) >= listening.FEWEST:
            self.names.addItem(f"Those of the {len(names)} chapters that the book has now", list(names))
        self.names.addItem("From a file… (e-book, list, CSV)", None)
        self.names.activated.connect(self._chose_names)
        self.form.addRow("Chapter names:", self.names)
        self.missing = QComboBox()
        self.form.addRow("If some are missing:", self.missing)
        self.about = QLabel(wordWrap=True)
        inside = QVBoxLayout(self.settings)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addLayout(self.form)
        inside.addWidget(self.about)
        self.bar, self.note = QProgressBar(maximum=1000), QLabel(wordWrap=True)
        self.heard = QPlainTextEdit(readOnly=True)
        self.heard.hide()
        self.go, self.cancel = QPushButton(), QPushButton("Cancel")
        self.go.clicked.connect(self.start)
        self.cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        for button in (self.go, self.cancel):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.settings)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        layout.addWidget(self.heard, 1)
        layout.addStretch()
        layout.addLayout(buttons)
        self.resize(600, self.sizeHint().height())
        self._fill_local(_saved("model", speech.USUAL))
        self.where.setCurrentIndex(max(0, next((n for n in range(1, self.where.count())
                                                if self.where.itemData(n).key == _saved("with")), 0)))
        self.where.currentIndexChanged.connect(self._chose)
        self.local_model.currentIndexChanged.connect(self._refresh)
        for change in (self.runs_on.currentIndexChanged, self.what.currentIndexChanged, self.missing.activated):
            change.connect(self._refresh)
        self.per_minute.valueChanged.connect(self._refresh)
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

    def _line(self, caption, *parts):
        """A row of the form that can be hidden."""
        line = QWidget()
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0, 0, 0, 0)
        for number, part in enumerate(parts):
            layout.addWidget(part, not number)
        self.form.addRow(caption, line)
        return line

    def _fill_local(self, chosen):
        self.local_model.blockSignals(True)
        self.local_model.clear()
        for row, model in enumerate(self.shelf.models()):
            there = bool(self.shelf.model(model))
            text = (f"✓  {model.key}  (your own file)" if not model.file else
                    f"✓  Whisper {model.key}  (downloaded, {model.about})" if there else
                    f"Whisper {model.key}  ({_megabytes(model.file.size)} to download, {model.about})")
            self.local_model.addItem(text, model)
            font = self.local_model.font()
            font.setBold(there)
            self.local_model.setItemData(row, font, Qt.FontRole)
        keys = [self.local_model.itemData(n).key for n in range(self.local_model.count())]
        self.local_model.setCurrentIndex(keys.index(chosen if chosen in keys else speech.USUAL))
        self.local_model.blockSignals(False)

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
            if other.effort > model.effort and (there or other.key == speech.BETTER):
                self.missing.addItem(f"Search it with Whisper {other.key}"
                                     + ("" if there else f" ({_megabytes(other.file.size)} to download)"), other)
        keys = [getattr(self.missing.itemData(n), "key", self.missing.itemData(n)) for n in range(self.missing.count())]
        self.missing.setCurrentIndex(keys.index(chosen) if chosen in keys else 1)
        self.missing.blockSignals(False)

    @property
    def can_check(self):
        return len(self.chapters) > 1

    @property
    def checks(self):
        """Whether it only looks if the chapters that there are, are right."""
        return self.what.currentData()

    @property
    def finds(self):
        """Whether it looks for chapters, and not only at those that there are."""
        return not self.checks

    @property
    def way(self):
        """How it looks for chapters that are missing, as for _Task."""
        return self.missing.currentData() if self.finds else ""

    @property
    def better(self):
        """The other model for the missing chapters, or None."""
        return self.way if isinstance(self.way, speech.Model) else None

    def _needed(self):
        """What has to be downloaded first."""
        needed = {}
        for model in filter(None, (self.local_model.currentData(), self.better)) if self.is_local else ():
            needed |= {name: download for download, name in self.shelf.needed(model, self.card)}
        return needed.values()

    def _chose_names(self, row):
        """The last entry asks for a file, whose names become an entry of their own."""
        if self.names.itemData(row) is not None:
            return
        self.names.setCurrentIndex(0)
        kinds = " ".join("*" + kind for kind in chapter_import.KINDS)
        path, _ = QFileDialog.getOpenFileName(self, "Chapter names from a file", str(self.book.originals[0].parent),
                                              f"Files with chapters ({kinds})")
        if path:
            try:
                names = [name for name in chapter_import.read(Path(path)).names if name.strip()]
            except chapter_import.CannotRead as error:
                self._tell(str(error))
                return
            if len(names) < listening.FEWEST:
                self._tell(f"{Path(path).name} has too few names.")
                return
            self.names.insertItem(row, f"The {len(names)} names in {Path(path).name}", names)
            self.names.setCurrentIndex(row)

    @property
    def card(self):
        """The graphics card that does the work, or None for the processor."""
        return self.runs_on.currentData()

    def show_cards(self, cards):
        """The choice of the last time, and otherwise the best card that is not a part of the processor."""
        self.runs_on.clear()
        for card in cards:
            self.runs_on.addItem(f"{card.name} ({'CUDA' if card.kind == 'cuda' else 'Vulkan'})", card)
        self.runs_on.addItem("Processor", None)
        saved = _saved("runs_on") or ("Processor" if _saved("gpu") == "no" else "")     # gpu is from version 1.7-rc2
        best = next((place for place, card in enumerate(cards) if not card.built_in), len(cards))
        self.runs_on.setCurrentIndex(self.runs_on.findText(saved) if self.runs_on.findText(saved) >= 0 else best)

    @property
    def service(self):
        """None for this computer."""
        return self.where.currentData()

    @property
    def is_local(self):
        return self.service is None

    def _chose(self):
        """Another service, with what was typed for it the last time."""
        if service := self.service:
            for edit, name in ((self.key, "key"), (self.address, "address")):
                edit.setText(_saved(f"{service.key}_{name}"))
            try:
                self.per_minute.setValue(int(_saved(service.key + "_per_minute")))
            except ValueError:
                self.per_minute.setValue(service.per_minute)
            self._list_models(sorted(service.prices), _saved(service.key + "_model") or service.model)
        self.note.setText("")
        self._refresh()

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
        _save("with", service.key if service else "")
        _save("words", self.words.text().strip())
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

    def _pace_name(self, model):
        kind = {"cuda": "gpu_", "vulkan": "vulkan_"}[self.card.kind] if self.card else ""
        return f"pace_{kind}{model.key}"

    def pace(self, model):
        """(low, high) seconds for one place, and whether that was measured on this computer."""
        try:
            measured = float(_saved(self._pace_name(model)))
            return measured * 0.8, measured * 1.3, True
        except ValueError:
            if self.card:
                return 0.1, 8 if self.card.built_in else 1.5 if self.card.kind == "cuda" else 3, False
            usual = model.effort * 4 / min(8, processors())
            return usual * 0.7, usual * 3, False

    STOPPED = "Stopped. What was heard so far is kept until you close the tags."
    READS = "Before that, the app reads the whole book once to find its pauses."

    def _what(self):
        return f"This book of {clock(self.book.duration)} has"

    def _places(self):
        return (len(self.chapters), 5 * len(self.chapters)) if self.checks else listening.expected(self.book.duration)

    def _describe_missing(self):
        """How long the search takes for an hour of the book."""
        if not (way := self.way):
            return ""
        pieces = 3600 / listening.STEP
        if self.is_local:
            model = self.better or self.local_model.currentData()
            low, high, _ = self.pace(model)
            twice = 1 if self.card else 2       # a long piece takes longer without a graphics card
            how = f" That takes {minutes(pieces * low * twice, pieces * high * twice)} for every hour of it." \
                if model.effort else ""
        else:
            how = f" That sends all of it to the service, so {pieces:.0f} requests for every hour."
        return ("If chapters are missing, it searches the whole part where they should be"
                + ("" if way == "same" else " with the other model") + f".{how} If it finds none at all, it looks for "
                "music between the chapters. That may download up to 9 MB more.")

    def _describe(self):
        few, most = self._places()
        lines = [f"{self._what()} about {few} to {most} places to listen to."]
        if self.is_local:
            model = self.local_model.currentData()
            if model.effort:
                low, high, measured = self.pace(model)
                lines[0] += (f" With this model that takes {minutes(few * low, most * high)}"
                             + (", going by the last time." if measured else ". That is a guess until you have done "
                                                                             "it once."))
            busy = ("The graphics card does the work" if self.card else "The processor is busy during that time")
            memory = f" and about {model.memory} MB of memory is used" if model.memory else ""
            lines.append("It runs Whisper, the open speech model of OpenAI, with the program whisper.cpp. Nothing leaves "
                         f"this computer. {busy}{memory}.")
            if _must_install(self.shelf):
                lines.append("On Linux, install whisper.cpp yourself first, so that the command "
                             f"{speech.WHISPER} exists.")
        else:
            service, sent = self.service, most * listening.CLIP / 60
            name = service.name if service.base else "that address"
            price = service.price(self.model.currentText().strip(), most)
            if pace := self.per_minute.value():
                lines[0] += f" With {pace} requests a minute that takes {minutes(few / pace * 60, most / pace * 60)}."
            elif service.base:
                lines[0] += " That usually takes a few minutes, also on a slow computer."
            cost = (f"It costs at most about ${max(0.01, price):.2f}." if price is not None else
                    "The app does not know what this model costs." if service.base else "")
            lines.append(f"{cost} {service.remark}".strip())
            lines.append(f"Up to {sent:.0f} minutes of sound in short pieces are sent to {name}, without "
                         "the title. The key is kept as plain text in settings.ini, and given to nobody else.")
        lines.append(self._describe_missing())
        if self.pauses is None:
            lines.append(self.READS)
        return "\n\n".join(line for line in lines if line)

    def _refresh(self):
        busy, service, local = self.work.busy, self.service, self.is_local
        listening_now = busy and not self.asking
        model = self.local_model.currentData()
        self._fill_missing()
        self.form.setRowVisible(self.what, self.what.count() > 1 and self.can_check)
        self.form.setRowVisible(self.names, self.finds)
        self.form.setRowVisible(self.missing, self.finds)
        self.remove.setVisible(bool(model.file and self.shelf.model(model)))
        self.settings.setVisible(not listening_now)
        self.settings.setEnabled(not busy)
        self.form.setRowVisible(self.local_line, local)
        self.form.setRowVisible(self.model_line, not local and service.kind != "deepseek")
        self.form.setRowVisible(self.address_line, not local and not service.base)
        self.form.setRowVisible(self.key_line, not local)
        self.form.setRowVisible(self.per_minute, not local)
        self.form.setRowVisible(self.runs_on, local and self.runs_on.count() > 1)
        self.form.setRowVisible(self.language, local or service.kind != "deepseek")
        self.about.setText(self._describe())
        self.bar.setVisible(listening_now)
        self.note.setVisible(bool(self.note.text()))
        self.go.setVisible(not listening_now)
        self.cancel.setText("Stop" if busy else "Cancel")
        needed = self._needed()
        self.go.setText(f"Download {_megabytes(sum(d.size for d in needed))} and start" if needed else "Start")
        if local:
            ready = not _must_install(self.shelf)
        else:
            has_key = bool(self.key.text().strip())
            self.get_key.setVisible(bool(service.keys))
            self.key.setPlaceholderText("" if service.base else "Only if it needs one")
            self.get_list.setEnabled(has_key if service.base else bool(self.address.text().strip()))
            ready = self.get_list.isEnabled() and bool(self.model.currentText().strip() or service.kind == "deepseek")
        self.go.setEnabled(ready and not busy)

    def _remove(self):
        model = self.local_model.currentData()
        if MessageBox.question(self, "Delete download", f"Delete the download of {model.key}?") == MessageBox.Yes:
            try:
                self.shelf.remove(model)
            except OSError as error:
                self.note.setText(f"It could not be deleted: {error}")
            self._fill_local(model.key)
            self._refresh()

    # ---- listening

    def start(self):
        if not (task := self._task()):
            return
        known, book, memory, names = self.pauses, self.book, self.memory, self.names.currentData() or []
        check = self.chapters if self.checks else ()

        def job(stopped, _):
            tell, tools = self._teller(stopped), self.tools.until(stopped)
            task.prepare(stopped.is_set, tell)
            return task.listen(book, known, memory, tools, tell, names, check)

        def then(answer, problem):
            if answer:
                self.pauses, self.result_, problem = answer
            task.keep_pace()
            if self.result_ and self.result_.chapters:
                self.accept()
                return
            self.note.setText(str(problem) if problem else self.result_.note)
            if self.result_:
                self.heard.setPlainText("What was heard after the long pauses:\n\n" + "\n".join(
                    f"{clock(start)}  {text or '(nothing)'}" for start, text in self.result_.heard))
            self.heard.setVisible(bool(self.result_))
            self._fill_local(self.local_model.currentData().key)
            self._refresh()
        self.heard.hide()
        self._begin(job, then)

    def _task(self):
        """What does the listening with the settings of now, or None if something is wrong with them."""
        try:
            cloud = None if self.is_local else self._cloud()
        except speech.SpeechFailed as problem:
            self._tell(str(problem))
            return None
        self._keep()
        model = self.local_model.currentData()
        return _Task(self.shelf, model, cloud, self.card if self.is_local else None, self.language.currentData(),
                     self.words.text().split(","), self.way,
                     self._pace_name(model))

    def _teller(self, stopped):
        def tell(text, share):
            if not stopped.is_set():
                self.stage.emit(text, share)
        return tell

    def _begin(self, job, then):
        self.asking = False
        self.note.setText("")
        self.stage_name, self.stage_began, self.shows_left = "", 0, False
        self.work.start(job, then)
        self._show_stage("Starting", 0)
        self._refresh()

    def _show_stage(self, text, share):
        if self.work.busy and not self.asking:
            now = time.monotonic()
            if text != self.stage_name:
                self.stage_name, self.stage_began, self.shows_left = text, now, False
            self.bar.setValue(round(share * 1000))
            left = time_left(now - self.stage_began, share, self.shows_left)
            self.shows_left = bool(left)
            self.note.setText(f"{text}…" + (f"  {left}" if left else ""))
            self.note.show()

    def reject(self):
        """The button stops the work first, and closes the window the next time."""
        if self.work.busy:
            self.work.stop()
            self.note.setText("" if self.asking else self.STOPPED)
            self._fill_local(self.local_model.currentData().key)
            self._refresh()
        else:
            super().reject()


def _must_install(shelf):
    """Whether the program is missing and the app cannot download it."""
    return speech.sys.platform != "win32" and not shelf.program()
