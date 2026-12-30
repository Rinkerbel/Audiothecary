"""The window with the words and numbers that announce a chapter, for every language."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from converter.audio import chapter_words, listening
from converter.audio.chapter_words import COUNTED, KINDS, LISTS, ORDERS
from converter.books import settings
from converter.window.look import give_icon, icon_label
from converter.window.widgets import MessageBox, OkCancel, WholeRows, line_up, wrap
from converter.window.word_tags import TagBox
from converter.window.word_texts import texts

TIPS = {"chapter": "These have a number that counts up, so the app knows if one is missing.",
        "part": "Of a book in parts. They only count with a number, such as Part 2, but not along with the chapters.",
        "other": "Titles of chapters without a number. If the reader says one, as in Interlude 2, that is fine too.",
        "the_end": "What is said after the last chapter. Behind it, the app does not look for more of them."}
ISSUES = "https://github.com/Rinkerbel/Audiothecary/issues"
MISTAKES = ("Interlude is also found if Interlud was heard, so you do not have to add every spelling. Only words of fewer than five "
            "letters must be right, because one other letter often makes another word of them.")


class Line(QWidget):
    """A line with words that can go back to what it was."""

    changed = Signal()

    def __init__(self, usual, name, add):
        """add is what the place to type in says."""
        super().__init__()
        self.usual, self.edit, self.back = usual, TagBox(usual, name, add), QToolButton(autoRaise=True)
        give_icon(self.back, "undo")
        self.back.setAccessibleName(f"Restore the default: {name}")
        self.back.setToolTip(wrap(f"Restore the default: {usual or 'nothing'}"))
        keep = self.back.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.back.setSizePolicy(keep)
        self.back.clicked.connect(lambda: self.edit.setText(self.usual))
        self.edit.changed.connect(self._look)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.back, 0, Qt.AlignTop)

    def _look(self):
        self.back.setVisible(self.edit.text().strip() != self.usual)
        self.changed.emit()

    def set(self, text):
        self.edit.setText(text)
        self._look()

    def text(self):
        return self.edit.text().strip()


class WordsDialog(QDialog):
    """Nothing is saved before OK. known are {code: name} of the languages that can be added, and code is that of the book."""

    def __init__(self, known, code="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Words that announce a chapter")
        self.known, self.lists = known, {code: chapter_words.lists_of(code) for code in chapter_words.languages()}
        self.code = None
        self.language = QComboBox()
        self.language.setAccessibleName("Language")
        self.add = self._button("Add a language…", self.add_language)
        self.reset = self._button("", self.start_again)
        top = QHBoxLayout()
        for part, stretch in ((self.language, 1), (self.add, 0), (self.reset, 0)):
            top.addWidget(part, stretch)
        about, self.why = QHBoxLayout(), icon_label("question", "About spelling")
        self.hint = QLabel()
        about.addWidget(self.hint)
        about.addWidget(self.why)
        about.addStretch()
        self.untested = QLabel(wordWrap=True, openExternalLinks=True)
        self.form = QFormLayout(fieldGrowthPolicy=QFormLayout.AllNonFixedFieldsGrow)
        self.lines = {}
        inside = QWidget()
        inside.setLayout(self.form)
        self.form.setContentsMargins(0, 0, 8, 0)
        self.scroll = QScrollArea(widgetResizable=True)     # for a low screen
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        self.scroll.setWidget(inside)
        self.numbers = QTableWidget(len(COUNTED), 2)
        self.numbers.setVerticalHeaderLabels(list(map(str, COUNTED)))
        self.numbers.verticalHeader().setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.numbers.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.numbers.setItemDelegate(WholeRows(self.numbers))
        self.numbers.setToolTip(wrap("If a number can be said in two ways, put a / between them. The app makes the numbers in "
                                     "between, such as twenty-one."))
        line_up(self.numbers)
        self.numbers.itemChanged.connect(self.refresh)
        right = QVBoxLayout()
        self.above_numbers = QLabel()
        right.addWidget(self.above_numbers)
        right.addWidget(self.numbers, 1)
        halves = QHBoxLayout()
        halves.setSpacing(14)
        halves.addWidget(self.scroll, 3)
        halves.addLayout(right, 2)
        self.sentence, self.found = QLineEdit(), QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.sentence.setAccessibleName("Try it")
        self.sentence.textChanged.connect(self.try_it)
        self.found.setMinimumHeight(self.found.fontMetrics().height() * 2)
        self.found.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        trying = QGridLayout()
        trying.addWidget(QLabel("Try it:"), 0, 0)
        trying.addWidget(self.sentence, 0, 1)
        trying.addWidget(self.found, 1, 1)
        trying.setColumnStretch(1, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(about)
        layout.addWidget(self.untested)
        layout.addLayout(halves, 1)
        layout.addLayout(trying)
        layout.addWidget(OkCancel(self))
        self.resize(1000, 760)
        settings.keep_size(self, "chapter_words")
        self._fill_languages(code if code in self.lists else "en")
        self.language.currentIndexChanged.connect(lambda _: self.show_language(self.language.currentData()))
        self.lines["chapter"].edit.setFocus()

    @staticmethod
    def _button(text, action):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: action())
        return button

    def _fill_languages(self, code):
        self.language.blockSignals(True)
        self.language.clear()
        for other, lists in sorted(self.lists.items(), key=lambda item: item[1]["name"]):
            self.language.addItem(lists["name"], other)
        self.language.setCurrentIndex(self.language.findData(code))
        self.language.blockSignals(False)
        self.show_language(code)

    def show_language(self, code):
        self._keep()
        self.code, lists, usual = None, self.lists[code], LISTS.get(code, {})
        said, english = texts(code), texts("en")
        self.hint.setText(said["hint"])
        self.why.setToolTip(wrap("\n\n".join([said["mistakes"], *([] if said == english else [english["mistakes"]]), MISTAKES])))
        self.untested.setText(said["untested"].replace("<a>", f'<a href="{ISSUES}">'))
        self.untested.setVisible(code in LISTS and code != "en")
        self.above_numbers.setText(f"<b>{said['numbers']}</b>")
        # In English too, for who only knows this language a little.
        for label, name in ((self.hint, "hint"), (self.untested, "untested"), (self.above_numbers, "numbers")):
            label.setToolTip(wrap("" if said == english else english[name].replace("<a>", "").replace("</a>", "")))
        while self.form.rowCount():
            self.form.removeRow(0)
        self.order = QComboBox()
        for key in ORDERS:
            self.order.addItem(said[key], key)
        self.order.setCurrentIndex(self.order.findData(lists["order"]))
        self.order.currentIndexChanged.connect(self.refresh)
        self.order.setToolTip(wrap("In some languages the number is in the middle of the word, as in the Japanese 第3章. Then write "
                                   "an N in the word where the number goes: 第N章."))
        for kind in TIPS:
            name = said[kind]
            line = self.lines[kind] = Line(usual.get("words", {}).get(kind, ""), name, said["add"])
            line.set(lists["words"].get(kind, ""))
            line.changed.connect(self.refresh)
            self.form.addRow(f"{name}:", line)
            for part in (self.form.labelForField(line), line.edit):
                part.setToolTip(wrap(TIPS[kind] if said == english else f"{KINDS[kind]}: {TIPS[kind]}"))
            if kind == "part":
                # As wide as the other fields, which have a button beside them.
                room, back = QWidget(), line.back.sizeHint().width()
                beside = QHBoxLayout(room)
                beside.setContentsMargins(0, 0, back + max(0, line.layout().spacing()), 0)
                beside.addWidget(self.order)
                self.form.addRow(f"{said['number']}:", room)
        self.numbers.blockSignals(True)
        for column, key in enumerate(("numbers", "ordinals")):
            parts = [part.strip() for part in lists[key].split(",")]
            for row in range(len(COUNTED)):
                self.numbers.setItem(row, column, QTableWidgetItem(parts[row] if row < len(parts) else ""))
        self.numbers.blockSignals(False)
        self.numbers.setHorizontalHeaderLabels([
            f"“{three.split('/')[0]}”" if (three := self.numbers.item(2, column).text()) else usual_one
            for column, usual_one in enumerate(("“three”", "“third”"))])
        words = chapter_words.split(lists["words"].get("chapter", "")) or [""]
        example = words[0].replace("N", "3") if chapter_words.around(words[0]) else f"{words[0]} 3"
        self.sentence.setPlaceholderText(f"What the reader says, such as: {example}.")
        self.code = code
        self.refresh()

    def _keep(self):
        """What the fields have now, for the language that is shown."""
        if self.code is None:
            return

        def column(number):
            return ", ".join((self.numbers.item(row, number).text().replace(",", "/").strip()
                              for row in range(len(COUNTED)))).rstrip(", ")
        self.lists[self.code] = {
            "name": self.lists[self.code]["name"], "order": self.order.currentData(), "numbers": column(0), "ordinals": column(1),
            "words": {**self.lists[self.code]["words"], **{kind: line.text() for kind, line in self.lines.items()}}}

    def _changed(self, code):
        """Whether this language is not as it came with the app."""
        now, usual = self.lists[code], LISTS.get(code)
        return usual is None or any(now[key] != usual[key] for key in ("order", "numbers", "ordinals")) or any(
            line != usual["words"].get(kind, "") for kind, line in now["words"].items())

    def refresh(self):
        if self.code is None:
            return
        self._keep()
        own = self.code not in LISTS
        self.reset.setText("Remove this language" if own else "Restore defaults")
        self.reset.setToolTip("" if own else wrap("All words and numbers of this language as they came with the app. Nothing is "
                                                  "saved before you press OK."))
        self.reset.setEnabled(self._changed(self.code))
        self.try_it()

    def try_it(self):
        text = self.sentence.text().strip()
        if not text:
            self.found.setText("")
            return
        some = {code: self.lists[code] for code in ("en", self.code)}
        words = listening.Words(language=self.code, there=chapter_words.built(some))
        # As if the reader is silent after it, because then all that follows the number is the title.
        head = words.heading(f"{text if text[-1] in chapter_words.END else text + '.'} {listening.SILENT} Then")
        if head:
            name, _, title = head.name.partition(": ")
            told = [f"This is {name}" + (f", with the title “{title}”." if title else ".")]
            if not head.sure:
                told.append("Only a number was found, so the app marks it as not sure.")
        elif words.is_ending(text + "."):
            told = ["This is the end of the book."]
        else:
            told = ["This does not begin a chapter."]
        self.found.setText(" ".join(told))

    def start_again(self):
        code, self.code = self.code, None
        if code in LISTS:
            self.lists[code] = {"numbers": "", "ordinals": "", **LISTS[code], "words": dict(LISTS[code]["words"])}
            self.show_language(code)
        else:
            del self.lists[code]
            self._fill_languages("en")

    def add_language(self):
        there = {name: code for code, name in self.known.items() if code not in self.lists}
        name, chosen = QInputDialog.getItem(self, "Add a language", "Languages that the chosen model knows and that have no "
                                            "words yet:", sorted(there), 0, False)
        if chosen and name in there:
            self.add_code(there[name], name)

    def add_code(self, code, name):
        self._keep()
        self.lists[code] = {"name": name, "order": "both", "numbers": "", "ordinals": "", "words": {}}
        self._fill_languages(code)
        self.lines["chapter"].edit.setFocus()

    def accept(self):
        self._keep()
        for code, lists in self.lists.items():
            if not chapter_words.split(lists["words"].get("chapter", "")):
                self.language.setCurrentIndex(self.language.findData(code))
                MessageBox.warning(self, self.windowTitle(), f"{lists['name']} needs a word for “Chapter”.")
                self.lines["chapter"].edit.setFocus()
                return
        try:
            for code in {*self.lists, *chapter_words.changes}:
                lists = self.lists.get(code)
                if lists is None or lists != chapter_words.lists_of(code):
                    chapter_words.change(code, lists)
        except OSError as error:
            MessageBox.warning(self, self.windowTitle(), f"Your words could not be saved. {error}")
            return
        super().accept()
