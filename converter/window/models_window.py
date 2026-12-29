"""The window with the speech models and the programs that run them: what each of them can do, and what is on this computer.
It is the only place that downloads and deletes them."""

import html
from dataclasses import replace

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
    QPushButton, QRadioButton, QSizePolicy, QStyle, QVBoxLayout, QWidget,
)

from converter import journal
from converter.audio import graphics, heard_right, room, speech, speed, word_lists
from converter.books.languages import LANGUAGES
from converter.window import look
from converter.window.theme import follow
from converter.window.tiles import FULL, SOFT, Bar, Fact, Tiles
from converter.window.widgets import MessageBox, settle, wrap
from converter.window.work import Message, Work

PARAKEET_SOURCE = "https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3"
SOURCE = "https://github.com/openai/whisper#available-models-and-languages"


DOWNLOAD = 0.9      # of the bar. The rest is for the test after it
WORKS, READ = 0.05, 0.1     # of the test, when it is known that the program works, and how quickly it finds pauses


def _name_of(language):
    return next(next(word for word in names.split() if len(word) > 3).capitalize()
                for code, names in LANGUAGES.items() if speech.language_of(code) == language)


def _label(text="", small=False, bold=False, wraps=False):
    label = QLabel(text, wordWrap=wraps, textFormat=Qt.PlainText)
    font = label.font()
    font.setBold(bold)
    if small:
        font.setPointSizeF(font.pointSizeF() * 0.92)
        label.setForegroundRole(QPalette.PlaceholderText)
    label.setFont(font)
    return label


class _Star(QLabel):
    """A whole one for the recommended model, and half of one for the one that is also good and much quicker."""

    def __init__(self, kind="", tip=""):
        super().__init__()
        self.kind = ""
        self.setFixedWidth(18)
        follow(self, self._colour)
        if kind:
            self.show_kind(kind, tip)

    def _colour(self):
        if self.kind:
            self.setPixmap(look.icon(self.kind, look.tone(self.palette(), "odd")).pixmap(16, 16))

    def show_kind(self, kind, tip):
        self.kind = kind
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self._colour()
        if self.parent() or not kind:       # without a parent, it would be a window of its own for a moment
            self.setVisible(bool(kind))


class _Meter(QWidget):
    """A name with a value, and a bar below them."""

    def __init__(self, name):
        super().__init__()
        self.value, self.bar = _label(small=True), Bar()
        # For the longest text that there can be, so that all rows are alike.
        self.setFixedWidth(max(142, self.value.fontMetrics().horizontalAdvance("This book  maybe 10 h 55 min")))
        self.value.setForegroundRole(QPalette.Text)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setVerticalSpacing(3)
        layout.addWidget(_label(name, small=True), 0, 0)
        layout.addWidget(self.value, 0, 1, Qt.AlignRight)
        layout.addWidget(self.bar, 1, 0, 1, 2)

    def show_value(self, text, share, kind=FULL):
        self.value.setText(text)
        self.bar.show_parts(((kind, 0, share),) if share else ())


class _Row(QAbstractButton):
    """One model. The arrow keys go to the others."""

    def __init__(self, model, wrong):
        super().__init__(checkable=True)
        self.model = model
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setAccessibleName(model.title)
        self.star, self.state = _Star(), _label(small=True)
        self.wrong, self.time = _Meter(wrong), _Meter("This book")
        first = QHBoxLayout()
        first.addWidget(_label(model.title, bold=True))
        first.addWidget(self.star)
        first.addStretch()
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addLayout(first)
        text.addWidget(self.state)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(14)
        layout.addLayout(text, 1)
        layout.addWidget(self.wrong)
        layout.addWidget(self.time)
        for part in self.findChildren(QWidget):
            part.setAttribute(Qt.WA_TransparentForMouseEvents, part is not self.star)

    def keyPressEvent(self, event):
        step = {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(event.key())
        if step is None:
            super().keyPressEvent(event)
        elif other := self.group().button(self.group().id(self) + step):
            other.setFocus()
            other.click()

    def sizeHint(self):
        return self.layout().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize()

    def paintEvent(self, _):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        chosen = self.isChecked()
        thick = 2 if chosen else 1
        painter.setPen(QPen(look.working(palette) if chosen or self.hasFocus() else palette.color(QPalette.Midlight), thick))
        painter.setBrush(palette.color(QPalette.Base))
        inside = self.rect().toRectF().adjusted(thick / 2, thick / 2, -thick / 2, -thick / 2)
        painter.drawRoundedRect(inside, 6, 6)


class _Program(QWidget):
    """One way to run the models: a graphics card or the processor, with the program that it needs."""
    KINDS = {"cuda": ("CUDA", "Only for NVIDIA cards, from the GTX 750 and the 900 series on"),
             "vulkan": ("Vulkan", "For cards of every brand, if their driver has Vulkan 1.2"),
             None: ("Processor", "Works without a graphics card, but is slower")}

    def __init__(self, cards, problem=""):
        """cards are those that it works with, of which one does the work, or [None] for the processor. With a problem, it cannot
        work on this computer."""
        super().__init__()
        self.cards, self.problem = cards, problem
        name, about = self.KINDS[cards[0] and cards[0].kind]
        about = problem or about
        self.usual = about
        self.device = QComboBox(accessibleName=f"Graphics card for {name}")
        for card in cards if len(cards) > 1 else ():
            self.device.addItem(card.name, card)
        self.about = _label(about, small=True, wraps=True)
        self.choice, self.state, self.button = QRadioButton(name), _label(small=True), QPushButton()
        self.button.setAutoDefault(False)
        self.choice.setAccessibleDescription(about)
        self.choice.setEnabled(not problem)
        inset = (self.choice.style().pixelMetric(QStyle.PM_ExclusiveIndicatorWidth)
                 + self.choice.style().pixelMetric(QStyle.PM_RadioButtonLabelSpacing))
        below = QHBoxLayout()
        below.setContentsMargins(inset, 0, 0, 0)
        below.addWidget(self.about)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(self.choice)
        text.addLayout(below)
        first = QHBoxLayout()
        first.setSpacing(10)
        first.addLayout(text, 1)
        first.addWidget(self.state)
        first.addWidget(self.button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(first)
        if self.device.count():
            line = QHBoxLayout()
            line.setContentsMargins(inset, 0, 0, 0)
            line.addWidget(_label("Graphics card:", small=True))
            line.addWidget(self.device)
            line.addStretch()
            layout.addLayout(line)

    @property
    def card(self):
        """The one that does the work if this is chosen."""
        return self.device.currentData() if self.device.count() else self.cards[0]

    def show_card(self, card):
        if card in self.cards and self.device.count():
            self.device.setCurrentIndex(self.cards.index(card))

    def keep_room(self):
        """What is found out later must not move anything."""
        self.state.setMinimumWidth(self.state.fontMetrics().horizontalAdvance("✓ Downloaded, 999 MB"))
        self.state.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        policy = self.button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.button.setSizePolicy(policy)


class _Languages(QFrame):
    """How many words a model got wrong in the language of the book and in others, the best ones first."""
    COLUMNS = 3

    def __init__(self):
        super().__init__(objectName="languages")
        rows = 8 if self.screen().availableGeometry().height() >= 780 else 4        # the window has to fit on a laptop
        self.setStyleSheet("#languages { background: palette(base); border: 1px solid palette(midlight); border-radius: 6px; }")
        self.grid, self.cells = QGridLayout(self), []
        self.grid.setContentsMargins(12, 8, 12, 10)
        self.grid.setVerticalSpacing(2)
        self.grid.setHorizontalSpacing(8)
        self.title = _label(small=True)
        self.grid.addWidget(self.title, 0, 0, 1, 3 * self.COLUMNS)
        for place in range(self.COLUMNS * rows):
            cell = _label(small=True), Bar(), _label(small=True)
            for part, label in enumerate(cell):
                # Down the first column and then the next one, as in a list.
                self.grid.addWidget(label, 1 + place % rows, part + 3 * (place // rows))
            for label in (cell[0], cell[2]):
                label.setForegroundRole(QPalette.Text)
            cell[0].setContentsMargins(12 if place >= rows else 0, 0, 0, 0)
            cell[2].setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.cells.append(cell)
        for column in range(self.COLUMNS):
            self.grid.setColumnStretch(1 + 3 * column, 1)

    def show_model(self, model, language):
        known = heard_right.known(model.size, bool(model.english))
        # The language of the book, then those in which the app knows the words for chapters, then others.
        shown = [other for other in dict.fromkeys((language, *word_lists.LISTS, *known)) if other in known][:len(self.cells)]
        shown.sort(key=known.get)
        most = max(20, *known.values()) if known else 20
        for number, cell in enumerate(self.cells):
            for part in cell:
                part.setVisible(number < len(shown))
            if number >= len(shown):
                continue
            (name, bar, value), other = cell, shown[number]
            name.setText(_name_of(other))
            value.setText(f"{known[other]:.0f}")
            bar.show_parts(((FULL if other == language else SOFT, 0, known[other] / most),))
            for part in (name, value):
                font = part.font()
                font.setBold(other == language)
                part.setFont(font)
        signs = any(other in heard_right.SIGNS for other in shown)
        self.title.setText(f"Words {'or signs ' if signs else ''}wrong of 100, when people read sentences aloud")
        self.setVisible(bool(shown))


class ModelsWindow(QDialog):
    """Belongs to the window for listening, which knows the book, the graphics card and what is chosen."""


    def __init__(self, listener):
        super().__init__(listener)
        self.setWindowTitle("Speech models")
        self.listener, self.shelf, self.work = listener, listener.shelf, Work(self)
        from converter.window import listen_dialog     # which needs this module itself
        self.listening = listen_dialog
        self.trying, self.tried = Work(self), listener.tried        # {card: what is wrong with its program, or empty}
        spoken = next(iter(listener.languages()), "")
        self.language = spoken if heard_right.wrong("small", spoken) is not None else "en"
        self.problem, self.rows, self.keys = "", [], None
        self.group = QButtonGroup(self)
        self.group.idToggled.connect(lambda _, on: on and self.show_model())
        self.list = QVBoxLayout()
        self.list.setSpacing(6)
        left_side, right_side = QWidget(), QWidget()
        for side in (left_side, right_side):    # what the texts would like must not move the border between them
            side.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            side.setMinimumWidth(450)
        left = QVBoxLayout(left_side)
        left.setContentsMargins(0, 0, 0, 0)
        left.addLayout(self.list)
        hint = QHBoxLayout()
        hint.setSpacing(6)
        star, _, tip = listen_dialog.stars(None, None)[0]
        hint.addWidget(_Star(star, tip))
        hint.addWidget(_label(tip, small=True))
        hint.addStretch()
        left.addLayout(hint)
        left.addStretch()
        left.addWidget(_label("Runs on", bold=True))
        self.programs, cards = [], QButtonGroup(self)
        kinds = {}
        for place in range(listener.runs_on.count()):
            card = listener.runs_on.itemData(place)
            kinds.setdefault(card and card.kind, []).append(card)
        for card, problem in ((graphics.CUDA, graphics.cuda_problem()), (graphics.Card("vulkan", ""), graphics.vulkan_problem())):
            if problem and card.kind not in kinds:
                self.programs.append(_Program([card], problem))
        for some in kinds.values():
            program = _Program(some)
            cards.addButton(program.choice)
            program.show_card(listener.card)
            program.choice.setChecked(listener.card in some)
            program.choice.toggled.connect(lambda on, program=program: on and self._run_on(program))
            program.device.activated.connect(lambda _, program=program: self._run_on(program))
            self.programs.append(program)
        for program in self.programs:
            program.keep_room()
        self.programs.sort(key=lambda program: ["cuda", "vulkan", None].index(program.card and program.card.kind))
        for program in self.programs:
            program.button.clicked.connect(lambda _, program=program: self._get_or_remove(program))
            left.addWidget(program)

        self.name, self.star, self.about = _label(bold=True), _Star(), _label(wraps=True)
        self.about.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        font = self.name.font()
        font.setPointSizeF(font.pointSizeF() * 1.3)
        self.name.setFont(font)
        self.here, self.stated, self.languages = Tiles(), Tiles(), _Languages()
        self.source, self.remark = _label(small=True), _label(wraps=True, small=True)
        self.remark.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.source.setTextFormat(Qt.RichText)
        self.source.setOpenExternalLinks(True)
        follow(self.source, self._show_source)
        title = QHBoxLayout()
        title.addWidget(self.name)
        title.addWidget(self.star)
        title.addStretch()
        right = QVBoxLayout(right_side)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(8)
        right.addLayout(title)
        right.addWidget(self.about)
        self.learned = self._button("Learned times…", self._show_learned)
        self.learned.setToolTip(wrap("What the app measured on this computer to tell how long listening takes, to look at it and "
                                     "to forget some of it"))
        heading = QHBoxLayout()
        heading.addWidget(_label("On this computer", bold=True))
        heading.addStretch()
        heading.addWidget(self.learned)
        right.addLayout(heading)
        right.addWidget(self.here)
        self.stated_title = _label("What OpenAI says", bold=True)
        for part in (self.stated_title, self.stated, self.languages, self.source, self.remark):
            right.addWidget(part)
        right.addStretch()
        self.total, self.bar, self.note = _label(small=True), QProgressBar(maximum=1000), QLabel(wordWrap=True)
        self.note.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        # Its place is always free, so that nothing moves when something starts.
        doing = QWidget()
        inside = QVBoxLayout(doing)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(4)
        inside.addWidget(self.bar)
        inside.addWidget(self.note)
        inside.addStretch()
        doing.setMinimumHeight(self.bar.sizeHint().height() + 4 + self.note.fontMetrics().lineSpacing())
        right.addWidget(doing)
        both = QHBoxLayout()
        both.setSpacing(16)
        both.addWidget(left_side, 10)
        both.addWidget(right_side, 11)

        self.share = Message(self)
        self.share.connect(lambda share: self.bar.setValue(round(share * 1000)))
        self.doing = Message(self)
        self.doing.connect(self._tell)
        self.measuring = False      # whether what is downloaded is being tested
        self.one_tested = Message(self)
        self.one_tested.connect(self._keep_speed)
        self.try_speed = self._button("Test speed", self._test_unknown)
        self.try_speed.setToolTip(wrap("Listens to a few places of this book with every downloaded model that was not measured yet "
                                       "on what is chosen under Runs on."))
        self.open = self._button("Open folder", self._open_folder)
        self.remove = self._button("Delete download", self._remove)
        self.use, self.close_button = self._button("", self._use), self._button("Close", self.reject)
        self.rest = self._button("", lambda: self._download(self.model))
        bottom = QHBoxLayout()
        bottom.addWidget(self.total)
        bottom.addWidget(self.open)
        bottom.addStretch()
        for button in (self.try_speed, self.remove, self.rest, self.use, self.close_button):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(both, 1)
        layout.addLayout(bottom)
        listener.refreshed.connect(self.refresh)
        self.refresh()
        # With a wide font, the texts of a row would overlap in that. The right side grows along.
        needed = max([450, *(row.minimumSizeHint().width() for row in self.rows)])
        left_side.setMinimumWidth(needed)
        width = max(980 * needed // 450, self._widest_buttons())
        self.resize(width, self.sizeHint().height())
        # These say how wide the texts are. The one inside does not go along by itself, as long as the window is hidden.
        layout.activate()
        right.activate()
        self._keep_room()
        settle(self)
        # The height that a layout wants does not count texts that need more lines, and then the rows would get too little.
        self.resize(width, max(self.sizeHint().height(), layout.totalHeightForWidth(width)))
        if self.shelf.never_complete:
            self._download(None)

    @staticmethod
    def _button(text, action):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: action())
        return button

    def _show_source(self):
        colour = look.working(self.palette()).name()
        parakeet = self.rows and self.model.is_parakeet
        self.source.setText("Clear recordings usually do better. "
                            f'<a href="{html.escape(PARAKEET_SOURCE if parakeet else SOURCE)}" style="color: {colour}">More about the models</a>')

    @staticmethod
    def _remark(model):
        """What to know about the numbers for the languages."""
        return {"large-v3-turbo": "OpenAI gives no numbers for turbo. These are of large-v2, which hears about as well.",
                "large-v3": "The numbers for Chinese, Japanese, Korean and Thai are those of large-v2."}.get(model.size, "")

    @property
    def model(self):
        return self.rows[self.group.checkedId()].model

    def refresh(self):
        """Everything again, with other rows if the user added or deleted files."""
        models = self.shelf.models()
        keys = [model.key for model in models]
        if keys != self.keys:
            chosen = self.model.key if self.rows else self.listener.local_model.currentData().key
            self._make_rows(models)
            self.keys = keys
            self.rows[keys.index(chosen) if chosen in keys else 0].setChecked(True)
        times = [self.listener._time(row.model) for row in self.rows]
        longest = max((usual for usual, *_ in times), default=0) or 1
        most = max(heard_right.wrong(model.size, self.language, bool(model.english)) or 0 for model in models)
        for row, (usual, _, about) in zip(self.rows, times):
            model, there = row.model, self.shelf.model(row.model)
            row.star.show_kind(*self._star_of(model))
            row.state.setText("Your own file" if not model.file else "✓ Downloaded" if there else
                              room.text(model.download_size))
            wrong = heard_right.wrong(model.size, self.language, bool(model.english))
            row.wrong.show_value(("Not known" if heard_right.knows(model, self.language) else "Not this language") if wrong is None else f"{wrong:.0f} of 100", (wrong or 0) / most)
            measured = about.startswith("Measured")
            row.time.show_value(("" if measured else "maybe ") + speed.how_long(usual) if usual else "Not known",
                                usual / longest, FULL if measured else SOFT)
        self._keep_room()

    def _star_of(self, model):
        """(icon, what it says), empty for most models."""
        return next(((star, tip) for star, one, tip in self.listening.stars(self.listener.recommended(), self.listener.quicker())
                     if one == model), ("", ""))

    def _keep_room(self):
        """Every part gets the height that it needs for the model with the most to say. Otherwise all that is below it would
        jump up and down from one model to the next."""
        models, width = [row.model for row in self.rows], self.about.width()
        # The size of the memory is found out in the background, and its bar must not move anything when it comes.
        usual = room.Room(64 * room.GB, 64 * room.GB)
        abouts, facts = set(), []
        for _ in self._on_every_card():
            abouts.update(map(self._about, models))
            facts += [self._facts_here(model, usual) for model in models]
        for label, texts in ((self.about, abouts), (self.remark, set(map(self._remark, models)))):
            height = 0
            for text in texts:
                label.setText(text)
                height = max(height, label.heightForWidth(width))
            label.setMinimumHeight(height)
        self.here.keep_room(facts, width)
        self.stated.keep_room([self._facts_stated(model) for model in models if model.parameters], width)
        self.show_model()

    def _on_every_card(self):
        """Goes through all that the models can run on, because another choice must not make the window larger. Nobody hears of
        it, and in the end the choice is what it was."""
        runs_on = self.listener.runs_on
        chosen, before = runs_on.currentIndex(), runs_on.blockSignals(True)
        try:
            for place in range(runs_on.count()):
                runs_on.setCurrentIndex(place)
                yield
        finally:
            runs_on.setCurrentIndex(chosen)
            runs_on.blockSignals(before)

    def _widest_buttons(self):
        """How wide the lowest line is with every button that a model can need there."""
        models = self.shelf.models()
        self.total.setText(f"{len(models)} models, 9.9 GB. 9999 GB free on the disk.")
        self.try_speed.setText(f"Test speed of {len(models)} models")
        self.use.setText("Use this model")
        parts = [self.total, self.open, self.try_speed, self.remove, self.use, self.close_button]
        if any(name == model.english_name for model in models if self.shelf.model(model) for _, name in self.shelf.extras(model)):
            self.rest.setText("Download the English version, 999 MB")
            parts.append(self.rest)
        margins = self.layout().contentsMargins()
        width = sum(part.sizeHint().width() for part in parts) + (len(parts) + 1) * self.layout().spacing()
        self.show_model()
        return width + margins.left() + margins.right()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._keep_room()

    def _make_rows(self, models):
        for row in self.rows:
            self.group.removeButton(row)
            self.list.removeWidget(row)
            row.hide()
            row.deleteLater()
        wrong = "Signs wrong" if self.language in heard_right.SIGNS else "Words wrong"
        self.rows = [_Row(model, wrong) for model in models]
        for number, row in enumerate(self.rows):
            self.group.addButton(row, number)
            self.list.addWidget(row)

    def _about(self, model):
        return self._reason(model) if model.key == self.listener.recommended().key else (
            model.about or "A file that you put in the folder yourself.")

    def _facts_here(self, model, guess=None):
        """How long it takes on this computer, and the memory. guess is for a memory whose size is not known yet."""
        listener = self.listener
        memory = listener._memory_fact(model, guess=guess)
        if listener.card and memory.detail == listener.card.name:
            memory = replace(memory, detail="")
        time = listener._time_fact(model)
        if time.link:
            time = replace(time, link=(time.link[0], self._test_selected))
        return [time, memory]

    @staticmethod
    def _facts_stated(model):
        """What is the same on every computer."""
        large = speech.MODELS[-1]
        return [
            Fact("start", "Speed", "3 times as quick", "as Large turbo", "Measured with this app on an RTX 4090")
            if model.is_parakeet else
            Fact("start", "Speed", "The slowest" if model.quickness == 1 else f"{model.quickness} times as quick",
                 "" if model.quickness == 1 else "as Large", "In English, on a graphics card for servers",
                 ((FULL, 0, model.quickness / 10),)),
            Fact("about", "Size of the model", f"{model.parameters} million", "parameters",
                 f"Whisper Large has {large.parameters} million" if model.is_parakeet else f"Large has {large.parameters} million",
                 ((FULL, 0, model.parameters / large.parameters),))]

    def show_model(self):
        """What there is to know about the selected one, and what can be done with it."""
        if self.keys is None:
            return
        model, listener, busy = self.model, self.listener, self.work.busy
        there = self.shelf.model(model)
        self.name.setText(str(model))
        self.star.show_kind(*self._star_of(model))
        self.about.setText(self._about(model))
        self.here.show_facts(self._facts_here(model))
        self.stated_title.setText("In general" if model.is_parakeet else "What OpenAI says")
        if model.parameters:
            self.stated.show_facts(self._facts_stated(model))
        for part in (self.stated_title, self.stated, self.source, self.remark):
            part.setVisible(bool(model.parameters))
        self._show_source()
        self.remark.setText(self._remark(model))
        self.languages.show_model(model, self.language)

        ours = [other for other in self.shelf.models() if self.shelf.model(other)]
        free = room.disk(self.shelf.folder)
        self.total.setText((f"{len(ours)} model{'' if len(ours) == 1 else 's'}, "
                            f"{room.text(sum(map(self.shelf.size, ours)))}. " if ours else "No models yet. ")
                           + (f"{free.free / room.GB:.0f} GB free on the disk." if free else ""))
        must_install = self.shelf.must_install(model, listener.card)
        size = room.text(sum(download.size for download, _ in self.shelf.missing(model, listener.card)))
        self.remove.setVisible(bool(there and model.file) and not busy)
        # A model from an earlier version came without this.
        english = [file for file, name in self.shelf.extras(model) if name == model.english_name]
        self.rest.setVisible(bool(there and english) and not busy)
        self.rest.setText(f"Download the English version, {room.text(sum(file.size for file in english))}")
        self.rest.setToolTip(wrap("It hears English books better."))
        self.use.setVisible(not busy)
        self.use.setText("Use this model" if there else f"Download {size}")
        unknown = self._unknown()
        self.try_speed.setVisible(bool(unknown) and not busy)
        self.try_speed.setText(f"Test speed of {len(unknown)} models" if len(unknown) > 1 else "Test speed")
        self.learned.setEnabled(not busy)
        self.use.setEnabled(bool(there) or not must_install)
        self.use.setToolTip(wrap("" if there else "Install whisper.cpp first." if must_install else
                                 f"With the program for: {self._chosen_program().choice.text()}"
                                 if self.shelf.needed(None, listener.card) else ""))
        self._show_programs()
        self.close_button.setText("Stop" if busy else "Close")
        self.bar.setVisible(busy)
        self.note.setText(self.problem)
        self.note.setVisible(bool(self.problem))
        for part in (*self.rows, *self.programs):
            part.setEnabled(not busy)

    def _run_on(self, program):
        """The program with the graphics card that is chosen for it."""
        program.choice.setChecked(True)
        runs_on = self.listener.runs_on
        runs_on.setCurrentIndex(next(place for place in range(runs_on.count()) if runs_on.itemData(place) == program.card))

    def _show_learned(self):
        from converter.window.learned import LearnedTimes      # which needs the window for listening
        window = LearnedTimes(self.shelf.models(), self)
        window.exec()
        if window.forgotten:
            self._changed()

    def _tell(self, text):
        """What it is doing now."""
        if self.work.busy:
            self.problem = text
            self.note.setText(text)
            self.note.show()

    def _chosen_program(self):
        return next(program for program in self.programs if program.card == self.listener.card)

    def _show_programs(self):
        """whisper.cpp for every card. On Linux, the user can also have installed it."""
        self._try_programs()
        for program in self.programs:
            there, own = bool(self.shelf.program(program.card)), self._is_downloaded(program)
            problem = self.tried.get(program.card) if there else None
            testing = there and self.trying.busy and problem is None and not program.problem
            # One that the user installed can be made without the part for this card.
            download = 0 if there and (own or not problem) else sum(
                file.size for file, _ in self.shelf.needed(None, program.card, own=True))
            size = self.shelf.program_size(program.card) if own else download
            can_get = there or bool(size)
            how = ("Testing…" if testing else "Does not work" if problem or program.problem else "✓ Works" if problem == "" else
                   "✓ Downloaded" if own else "✓ Installed")
            program.state.setText(f"{how}{f', {room.text(size)}' if own and not testing else ''}" if there else
                                  "Cannot work here" if program.problem else
                                  f"{'✓ Suitable, ' if program.card else ''}{room.text(size)}" if can_get else
                                  "Install whisper.cpp first")
            # Before the download, the driver tells whether it can work. Only a try tells whether it does.
            program.about.setText(problem or (f"{program.card.name} and its driver are suitable" if program.card and not there
                                              and can_get and not program.problem else program.usual))
            program.button.setText("Delete" if there and own else "Download")
            program.button.setAccessibleName(f"{program.button.text()} the program for {program.choice.text()}")
            program.button.setVisible(bool(size) and not testing and (there or not program.problem))

    def _is_downloaded(self, program):
        """Not if the user installed it, or if nothing is there."""
        return self.shelf.program_size(program.card) > 0

    def _try_programs(self):
        """Every program that is there works for a second, because only that shows whether the card really does it."""
        if self.trying.busy or self.work.busy or not self.listener.tools or not self.listener.on_disk:
            return
        for program in self.programs:
            if program.card not in self.tried and not program.problem and self.listening.surely_works(self.shelf, program.card):
                self.tried[program.card] = ""
        cards = [program.card for program in self.programs
                 if not program.problem and program.card not in self.tried and self.shelf.program(program.card)]
        if not cards:
            return

        def job(stopped, _):
            return {card: speech.try_program(self.shelf, card, self.listener.tools.until(stopped)) for card in cards}

        def then(found, problem):
            self.tried.update(dict.fromkeys(cards, str(problem)) if problem else found)
            for card in cards:
                self._tried(card, self.tried.get(card))
            self._show_programs()
        self.trying.start(job, then)

    def _tried(self, card, wrong):
        """Keeps what came of a test of the program."""
        if wrong is None:           # there was nothing to try it with
            return
        self.tried[card] = wrong
        self.listening.keep_works(self.shelf, card, not wrong)
        if wrong:
            journal.say(f"The speech program for {card.name if card else 'the processor'} does not work: {wrong}")

    def _reason(self, model):
        if self.listener.card and model.key == speech.BETTER:
            return ("Recommended, because your graphics card is quick enough for it. Only Large makes fewer mistakes, and "
                    "that takes much longer.")
        if model.is_parakeet:
            return ("Recommended, because on this computer it is several times as quick as Small, and it makes fewer mistakes. "
                    "Now and then it writes a title wrong. Where it hears nothing, a model of Whisper listens again, if you have "
                    "one.")
        return ("Recommended, because it hears most chapters and does not take too long on this computer. Parakeet is quicker, "
                "but it does not know the language.")

    # ---- what the buttons do

    def _use(self):
        if self.shelf.model(self.model):
            self.listener.choose_model(self.model)
            self.accept()
        else:
            self._download(self.model)

    def _download(self, model, program=None):
        """A model with all that it needs, or only a program. Without both, it is what finds speech after music, which the
        user did not ask for, so nothing is said if that does not work."""
        card = program.card if program else self.listener.card
        what = f"the program for: {program.choice.text()}" if program else str(model or "what finds speech after music")
        none_before = not self.listener.on_disk
        # Only one model, because all of them can take minutes on a processor. The button tests the others.
        chosen = self.listener.local_model.currentData()
        others = [] if self.listening.measured(chosen, card) else [chosen]
        journal.say(f"Downloading {what}")

        def job(stopped, progress):
            if model or program:
                tell = self._teller(stopped)
                self.shelf.get(model, stopped.is_set, lambda share: tell(share * DOWNLOAD), card,
                               own=bool(program))
                return measure(stopped, tell) if can_test else None
            self.shelf.complete(stopped.is_set, self._teller(stopped))
            return None

        def then(answer, problem):
            journal.say(f"The download failed: {problem}" if problem else "The download is complete")
            self.problem = str(problem or "") if model or program else ""
            if answer:
                self._keep_test(card, answer)
            self._changed(model if none_before else None)
        measure = self._measurer(card, [model] if model else others)
        can_test = self._can_test
        self.trying.stop()
        self.tried.clear()
        self.problem = f"Downloading {what}"
        self.bar.setValue(0)
        self.work.start(job, then)
        self.show_model()

    # ---- the test after a download

    @property
    def _can_test(self):
        return bool(self.listener.tools) and self.listener.book.duration > 30

    def _measurer(self, card, models):
        """measure(stopped, tell) for a thread: whether the program works, and how quick these models are with it. It gives
        (what is wrong with the program or None, the time to find pauses or None, what else went wrong). Every speed is kept at
        once, so what was measured stays if somebody stops the rest."""
        listener, reads = self.listener, not self.listener._reading()[1]
        where = card.name if card else "the processor"
        expected = [speed.test_seconds(listener.speed(model)[0]) for model in models]

        def measure(stopped, tell):
            self.measuring = True
            tools, wrong = listener.tools.until(stopped), ""

            def say(text):
                if not stopped.is_set():
                    self.doing.emit(text)
            say(f"Testing whether it works on {where}")
            problem = speech.try_program(self.shelf, card, tools)
            if problem:
                return problem, None, wrong
            tell(DOWNLOAD + (1 - DOWNLOAD) * WORKS)
            reading = speed.test_reading(listener.book, tools) if reads else None
            for number, model in enumerate(models):
                if not self.shelf.model(model) or not self.shelf.program(card, model.program):
                    continue

                def tell_one(share, number=number):
                    tell(DOWNLOAD + (1 - DOWNLOAD) * (READ + (1 - READ) * (number + share) / len(models)))
                tell_one(0)
                say(f"Testing how quick {model} is on {where}" + (f", {number + 1} of {len(models)}" if len(models) > 1 else ""))
                engine = speech.on_this_computer(self.shelf, model, "en", card)
                engine.helper = None        # what another model hears again is not its speed
                try:
                    found = speed.test(engine, listener.book, tools, tell_one, expected[number])
                except speech.Cancelled:
                    raise
                except (speech.ConversionError, OSError) as error:
                    wrong = f"{model} could not be tested on {where}. {error}"
                    continue
                if card and engine.used_card is False:
                    wrong = f"{model} did not use {where}."
                else:
                    self.one_tested.emit(card, model, found)
            return problem, reading, wrong
        return measure

    def _keep_speed(self, card, model, one):
        self.listening._save(self.listening.pace_name(model, card), str(one))
        journal.say(f"{model} on {card.name if card else 'the processor'}: {one.start:.1f} s to start, {one.each:.2f} s for a place")

    def _keep_test(self, card, answer):
        problem, reading, wrong = answer
        self._tried(card, problem)
        if reading:
            self.listening._save("pace_reading", f"{reading:.1f}")
        self.problem = (f"The program does not work on this computer, so choose something else under Runs on. {problem}" if problem
                        else wrong)

    def _unknown(self):
        """The models that are there and were not measured on what is chosen."""
        return [model for model in self.shelf.models() if not self.listener._measured(model) and self.listener.can_test(model)]

    def _test_unknown(self):
        self._test(self._unknown())

    def _test_selected(self):
        self._test([self.model])

    def test_and_close(self):
        """Only the chosen model, for who comes from the other window."""
        if not self.work.busy:
            self._test([self.model], self.accept)

    def _test(self, models, done=lambda: None):
        card = self.listener.card
        measure = self._measurer(card, models)

        def then(answer, problem):
            self.problem = str(problem or "")
            if answer:
                self._keep_test(card, answer)
            self._changed()
            if not self.problem:
                done()
        self.trying.stop()
        self.bar.setValue(0)
        tell_share = lambda stopped: lambda share: self._teller(stopped)((share - DOWNLOAD) / (1 - DOWNLOAD))
        self.work.start(lambda stopped, _: measure(stopped, tell_share(stopped)), then)
        self.show_model()

    def _teller(self, stopped):
        def tell(share):
            if not stopped.is_set():
                self.share.emit(share)
        return tell

    def _changed(self, model=None):
        """Lets the other window see it, which then refreshes this one."""
        self.measuring = False
        self.listener.choose_model(model or self.listener.local_model.currentData())

    def _remove(self):
        model = self.model
        if MessageBox.question(self, "Delete download", f"Delete the download of {model}?",
                               QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.problem = ""
        try:
            self.shelf.remove(model)
            journal.say(f"Deleted the speech model {model}")
        except OSError as error:
            self.problem = f"It could not be deleted: {error}"
        self._changed()

    def _get_or_remove(self, program):
        name = program.choice.text()
        if not (self.shelf.program(program.card) and self._is_downloaded(program)):
            self._download(None, program)
            return
        if MessageBox.question(self, "Delete download", f"Delete the program for: {name}?",
                               QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.problem = ""
        try:
            self.shelf.remove_program(program.card)
            self.tried.pop(program.card, None)
            journal.say(f"Deleted the speech program for: {name}")
        except OSError as error:
            self.problem = f"It could not be deleted: {error}"
        self._changed()

    def _open_folder(self):
        self.shelf.folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.shelf.folder)))

    def event(self, event):
        if event.type() == QEvent.WindowActivate and not self.work.busy:
            self.listener.look_again()
            self.refresh()
        return super().event(event)

    def reject(self):
        """The button stops a download first, and closes the window the next time."""
        if not self.work.busy:
            super().reject()
            return
        self.work.stop()
        journal.say("Stopped the test of the speed" if self.measuring else "Stopped the download")
        self.problem = "The test was stopped. What was measured is kept." if self.measuring else "Stopped."
        self._changed()

    def done(self, result):
        self.listener.refreshed.disconnect(self.refresh)
        self.trying.stop()
        super().done(result)
