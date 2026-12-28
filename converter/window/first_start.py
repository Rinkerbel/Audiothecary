"""The window of the first start: it welcomes the user, and can set up finding chapters by listening."""

import threading
from pathlib import Path

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from converter.audio import engine, graphics, room, speech, speed
from converter.books import settings
from converter.window import listen_dialog
from converter.window.look import working
from converter.window.work import Message, Work

DOWNLOAD = 0.9      # of the bar. The rest is for the test after it
PAGE = "https://github.com/Rinkerbel/Audiothecary"
LONG_BOOK = 10      # hours, for an example of how long it takes


def _text(text="", bold=False, larger=1.0):
    label = QLabel(text, wordWrap=True, textFormat=Qt.PlainText)
    font = label.font()
    font.setBold(bold)
    font.setPointSizeF(font.pointSizeF() * larger)
    label.setFont(font)
    return label


class FirstStart(QDialog):
    """Before the main window, because that reads the list and the settings only once. Closing it starts the app too. said has
    lines for the log."""
    WIDTH = 560

    def __init__(self, store, title, tools=None):
        super().__init__()
        self.setWindowTitle(title)
        self.store, self.folder, self.said = store, Path(store.fileName()).parent, []
        settings.store = store          # for what the test finds out
        self.shelf = speech.Shelf(self.folder / "speech")
        self.work, self.looking, self.stop = Work(self), Work(self), threading.Event()
        self.card = self.model = None
        self.skipping = self.set_up = False
        try:
            self.tools = tools or engine.find_tools()
        except engine.ConversionError:      # the main window says so
            self.tools = None

        self.listen = QCheckBox("Set up finding chapters by listening")
        font = self.listen.font()
        font.setBold(True)
        self.listen.setFont(font)
        self.listen.toggled.connect(self._refresh)
        self.about = _text("Looking at this computer…")
        self.about.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.about.setMinimumHeight(3 * self.about.fontMetrics().lineSpacing())     # nothing moves when it is known
        self.models = self._part(self.listen, _text(
            "The app can listen to a book on this computer, without sending it anywhere, and find where its chapters start."),
            self.about)

        self.bar, self.note = QProgressBar(maximum=1000), _text()
        self.bar.setTextVisible(False)
        policy = self.bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.bar.setSizePolicy(policy)
        self.bar.hide()
        self.note.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.note.setMinimumHeight(3 * self.note.fontMetrics().lineSpacing())
        self.go, self.skip = self._button("Start", self._go), self._button("Skip", self.reject)
        self.go.setDefault(True)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(self.skip)
        bottom.addWidget(self.go)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.addWidget(_text(f"Welcome to {title}", bold=True, larger=1.4))
        colour = working(self.palette()).name()
        self.read = QLabel(f'The <a href="{PAGE}#readme" style="color: {colour}">readme</a> shows what the app can do, and the '
                           f'<a href="{PAGE}/wiki" style="color: {colour}">wiki</a> explains how everything works.',
                           openExternalLinks=True, wordWrap=True,
                           textInteractionFlags=Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        layout.addWidget(self.read)
        layout.addWidget(self.models)
        layout.addWidget(self.bar)
        layout.addWidget(self.note)
        layout.addStretch()
        layout.addLayout(bottom)
        self.work.share.connect(lambda number, share: self.bar.setValue(round(share * 1000)))
        self.doing = Message(self)
        self.doing.connect(self._tell)
        self._look()
        self.setFixedWidth(self.WIDTH)
        self.resize(self.WIDTH, self.minimumHeight())

    @staticmethod
    def _button(text, action):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: action())
        return button

    @staticmethod
    def _part(*things):
        part = QFrame(objectName="part")
        part.setStyleSheet("#part { background: palette(base); border: 1px solid palette(midlight); border-radius: 6px; }")
        layout = QVBoxLayout(part)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        for thing in things:
            layout.addWidget(thing)
        return part

    # ---- what is shown

    def _look(self):
        """Which model fits this computer. The driver of a graphics card can take a moment to answer."""
        def job(*_):
            card = listen_dialog.chosen_card(graphics.cards(), self.shelf)
            if self.shelf.must_install(None, card):     # such as CUDA on Linux
                card = None
            there = room.card_memory(card) if card else None
            return card, there and there.total

        def then(found, _):
            card, memory = found or (None, None)
            self._use(card, memory)
        self.looking.start(job, then)
        self._refresh()

    def _use(self, card, memory=None):
        self.card, self.model = card, speech.recommended(card, memory, [QLocale.system().name()[:2]])
        self._refresh()

    @property
    def _has_models(self):
        """Whether it can listen already, after the download or in a folder that was copied from elsewhere."""
        return any(self.shelf.model(model) and self.shelf.program(self.card, model.program) for model in self.shelf.models())

    @property
    def _size(self):
        return room.text(sum(download.size for download, _ in self.shelf.missing(self.model, self.card)))

    def _refresh(self):
        busy = self.work.busy
        ready = bool(self.model and self.tools and not self.shelf.must_install(self.model, self.card))
        offered = ready and not self._has_models
        if offered:
            where = f"your {self.card.name}" if self.card else "this computer"
            self.about.setText(f"This downloads {self.model} and its program, {self._size}. That is recommended for {where}. "
                               "Then it tests how quick it is. You can also do that later, or choose another model, in the "
                               "window for finding chapters.")
        elif self.model:
            self.about.setText("This is set up." if self.set_up else
                               "There is a model already, so nothing has to be downloaded." if self._has_models else
                               "The app has no download for this computer. The wiki says how to install whisper.cpp yourself.")
        if self._has_models:
            self.listen.setChecked(True)        # grey, because it is done
        self.listen.setEnabled(offered and not busy)
        download = offered and self.listen.isChecked()
        self.go.setText(f"Download {self._size}" if download else "Start")
        self.go.setEnabled(not busy and (not self.listen.isChecked() or not self.looking.busy))
        self.go.setVisible(not busy)
        self.skip.setVisible(busy or download)
        self.skip.setEnabled(not self.skipping)
        self.bar.setVisible(busy)
        self._grow()

    def _tell(self, text):
        self.note.setText(text)
        self._grow()

    def _grow(self):
        """Qt does not make a window higher for a text that needs more lines."""
        self.setMinimumHeight(max(self.minimumHeight(), self.layout().totalHeightForWidth(self.WIDTH)))

    # ---- what it does

    def _run(self, job, then):
        """job(stopped, tell) in the background. It always comes to an end before anything else can start, because the app must
        not open its data while something still writes there. then(answer) follows, unless it was skipped or failed."""
        self.stop = threading.Event()
        stopped = self.stop

        def work(_, tell):
            try:
                return [job(stopped, tell)]
            except engine.Cancelled:
                return []

        def ended(answer, problem):
            if problem:
                self._tell(str(problem))
            elif answer:
                then(answer[0])
            if self.skipping:
                self.accept()
            else:
                self._refresh()
        self.bar.setValue(0)
        self.work.start(work, ended)
        self._refresh()

    def _go(self):
        if self.listen.isEnabled() and self.listen.isChecked():
            self._download()
        else:
            self.accept()

    def _download(self):
        model, card = self.model, self.card
        where = card.name if card else "the processor"

        def job(stopped, tell):
            tools = self.tools.until(stopped)
            self.shelf.get(model, stopped.is_set, lambda share: tell(share * DOWNLOAD), card)
            self.doing.emit(f"Testing whether it works on {where}")
            if problem := speech.try_program(self.shelf, card, tools):
                return problem, None, ""
            self.doing.emit(f"Testing how quick {model} is on {where}")
            usual = listen_dialog.measured(model, card) or speed.Speed(0, speed.guess(model, card))
            try:
                with speed.sample_book(self.shelf, stopped.is_set) as book:
                    one = speech.on_this_computer(self.shelf, model, "en", card)
                    one.helper = None       # as in models_window.py
                    found = speed.test(one, book, tools, lambda share: tell(DOWNLOAD + (1 - DOWNLOAD) * share),
                                       speed.test_seconds(usual))
            except engine.Cancelled:
                raise
            except (engine.ConversionError, OSError) as error:
                return "", None, f"Its speed could not be tested. {error}"
            if card and one.used_card is False:
                return f"It does not use {where}.", None, ""
            return "", found, ""

        def then(answer):
            problem, found, wrong = answer
            listen_dialog.keep_works(self.shelf, card, not problem)
            self.said.append(f"{model} on {where}: {problem or wrong or f'{found.each:.2f} s for a place'}")
            if problem and card:
                listen_dialog._save("runs_on", listen_dialog.card_name(None))
                self._tell(f"The program does not work with {where}, so the processor has to do it. {problem}")
                self._use(None)
                if self.model != model:
                    self.shelf.remove(model)    # it is too slow without the card
                return
            if problem:
                self._tell(f"The program does not work on this computer. {problem}")
                return
            self.set_up = True
            if found:
                listen_dialog._save(listen_dialog.pace_name(model, card), str(found))
                long = speed.how_long(LONG_BOOK * 3600).replace(" ", "\N{NO-BREAK SPACE}")
                took = speed.how_long(speed.for_hours(LONG_BOOK, found, speed.guess_reading()))
                self._tell(f"✓ {model} works on {where}. Finding the chapters of a book of {long} takes about {took}.")
            else:
                self._tell(f"✓ {model} works on {where}. {wrong}")
        self._tell(f"Downloading {model}")
        self._run(job, then)

    def reject(self):
        """Starts the app without the rest. While something goes on, that has to come to its end first."""
        if not self.work.busy:
            self.accept()
            return
        self.skipping = True
        self.stop.set()
        self._refresh()
