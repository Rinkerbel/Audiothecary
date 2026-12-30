"""The window with the words and numbers that announce a chapter, for every language."""

import re
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSpacerItem, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import chapter_words, listening
from converter.audio.chapter_words import COUNTED, LISTS, ORDERS
from converter.books import settings
from converter.window.look import HelpMark
from converter.window.widgets import MessageBox, OkCancel, WholeRows, line_up, wrap
from converter.window.word_tags import TagBox
from converter.window.word_texts import examples, texts

ROWS = ("chapter", "part", "other", "ending")
ISSUES = "https://github.com/Rinkerbel/Audiothecary/issues"
MOST_BYTES = 1_000_000      # of a word list. A larger file is something else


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
        self.remove = self._button("Remove this language", self.remove_language)
        self.bring, self.share = self._button("Import…", self.import_words), self._button("Export…", self.export_words)
        top = QHBoxLayout()
        for part, stretch in ((self.language, 1), (self.add, 0), (self.remove, 0), (self.bring, 0), (self.share, 0)):
            top.addWidget(part, stretch)
        about, self.why = QHBoxLayout(), HelpMark("About spelling")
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
        self.editing = self.numbers.editTriggers()
        self.numbers.setItemDelegate(WholeRows(self.numbers))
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
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(about)
        layout.addWidget(self.untested)
        layout.addLayout(halves, 1)
        layout.addWidget(OkCancel(self))
        self.resize(1000, 760)
        settings.keep_size(self, "chapter_words")
        self._fill_languages(code if code in self.lists else "en")
        self.language.currentIndexChanged.connect(lambda _: self.show_language(self.language.currentData()))
        self.lines["chapter"].setFocus()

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
        said = texts(code)
        self.hint.setText(said["hint"])
        self.why.tell(said["mistakes"], said["two ways"])
        self.untested.setText(said["untested"].replace("<a>", f'<a href="{ISSUES}">'))
        self.untested.setVisible(code in LISTS and code != "en")
        self.above_numbers.setText(f"<b>{said['numbers']}</b>")
        self.above_numbers.setToolTip(wrap(said["numbers tip"]))
        while self.form.rowCount():
            self.form.removeRow(0)
        self.order = QComboBox()
        for key in ORDERS:
            # In most languages no number is ever inside the word, and with this one nothing would be found.
            if key != "around" or "around" in (usual.get("order", key), lists["order"]):
                example = examples(code).get(key)
                self.order.addItem(f"{said[key]}: {example}" if example else said[key], key)
        self.order.setCurrentIndex(self.order.findData(lists["order"]))
        self.order.currentIndexChanged.connect(self.refresh)
        for kind in ROWS:
            name = said[kind]
            line = self.lines[kind] = TagBox(usual.get("words", {}).get(kind, ""), name, said["add"])
            line.setText(lists["words"].get(kind, ""))
            line.changed.connect(self.refresh)
            self.form.addRow(f"{name}:", line)
            # Not at the field, because it would come up over every tag.
            self.form.labelForField(line).setToolTip(wrap(said.get(f"{kind} tip", "")))
            if kind == "part":
                self.form.addRow(f"{said['number']}:", self.order)
        self.example = next(filter(None, examples(code).values())).rpartition(" = ")[2].strip("“”") if usual else ""
        self.sentence = QLineEdit(placeholderText=self.example)
        self.sentence.textChanged.connect(self.try_it)
        self.found = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        trying = QVBoxLayout()
        trying.addWidget(self.sentence)
        trying.addWidget(self.found)
        name = QLabel(f"{said['try']}:")
        name.setBuddy(self.sentence)
        self.form.addItem(QSpacerItem(0, 8))
        self.form.addRow(name, trying)
        self._fill_numbers(lists)
        self.numbers.setEditTriggers(QTableWidget.NoEditTriggers if usual else self.editing)
        # The app makes all numbers of Chinese, Japanese and Korean out of the first ten.
        for row in range(len(COUNTED)):
            self.numbers.setRowHidden(row, bool(usual) and not self.numbers.item(row, 0).text())
        self.numbers.setColumnHidden(1, bool(usual) and not lists["ordinals"])
        self.numbers.setHorizontalHeaderLabels([
            f"“{three.split('/')[0]}”" if (three := self.numbers.item(2, column).text()) else usual_one
            for column, usual_one in enumerate(("“three”", "“third”"))])
        self.code = code
        self.refresh()

    def _fill_numbers(self, lists):
        self.numbers.blockSignals(True)
        for column, key in enumerate(("numbers", "ordinals")):
            parts = [part.strip() for part in lists.get(key, "").split(",")]
            for row in range(len(COUNTED)):
                self.numbers.setItem(row, column, QTableWidgetItem(parts[row] if row < len(parts) else ""))
        self.numbers.blockSignals(False)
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

    def refresh(self):
        if self.code is None:
            return
        self._keep()
        now, usual = self.lists[self.code], LISTS.get(self.code)
        self.remove.setVisible(usual is None)
        own = chapter_words.different(self.code, now)
        self.share.setEnabled(bool(own.keys() - {"name", *([] if usual else ["order"])}))
        self.try_it()

    def try_it(self):
        """What the app makes of a sentence, and the tag that it knows it by. Without one, what it makes of the example."""
        typed, said = self.sentence.text().strip(), texts(self.code)
        text, tag = typed or self.example, None
        if not text:
            self.found.setText("")
            return
        words = listening.Words(language=self.code, there=chapter_words.built({code: self.lists[code] for code in ("en", self.code)}))
        # As if the reader is silent after it, because then all that follows the number is the title.
        text = text if text[-1] in chapter_words.END else text + "."
        if head := words.heading(f"{text} {listening.SILENT} Then"):
            told = head.name if head.sure else f"{head.name}\n{said['not sure']}"
            tag = self._tag_of(head.name)
        elif words.is_ending(text):
            told = said["ending"]
            tag = next((tag for tag in self.lines["ending"].tags if any(
                re.match(chapter_words.sentences(tag.ways), one, re.IGNORECASE) for one in words.as_ending(text))), None)
        else:
            told = said["nothing"]
        self.found.setText(told)
        self.found.setEnabled(bool(typed))
        for line in self.lines.values():
            line.light(tag if typed else None)

    def _tag_of(self, name):
        """The tag with the word that the name of a chapter begins with. The longest one, because of Auxiliary chapter."""
        def begins(way):
            said = re.escape(chapter_words.folded(way.replace("N", "0") if chapter_words.around(way) else way))
            return re.match(said.replace("0", r"\d+") + r"(?!\w)", chapter_words.folded(name))
        found = [(len(way), tag) for kind in ("chapter", "part", "other") for tag in self.lines[kind].tags
                 for way in tag.ways if begins(way)]
        return max(found, key=lambda one: one[0])[1] if found else None

    def remove_language(self):
        code, self.code = self.code, None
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
        self.lines["chapter"].setFocus()

    def export_words(self):
        self._keep()
        lists = self.lists[self.code]
        name = f"audiothecary-wordlist-{re.sub(r'[^\w]+', '-', lists['name'].lower()).strip('-')}.json"
        path, _ = QFileDialog.getSaveFileName(self, "Export words", str(Path(QStandardPaths.writableLocation(
            QStandardPaths.DocumentsLocation)) / name), "Word lists (*.json)")
        if path:
            try:
                Path(path).write_text(chapter_words.to_share(self.code, lists), encoding="utf-8")
            except OSError as error:
                MessageBox.warning(self, self.windowTitle(), f"Your words could not be saved. {error}")

    def import_words(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import words", QStandardPaths.writableLocation(
            QStandardPaths.DocumentsLocation), "Word lists (*.json)")
        if not path:
            return
        try:
            if Path(path).stat().st_size > MOST_BYTES:
                raise ValueError
            found = chapter_words.shared(Path(path).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            MessageBox.warning(self, self.windowTitle(), f"{Path(path).name} is not a word list that the app can read.")
            return
        self._keep()
        before = {code: chapter_words.different(code, lists) for code, lists in self.lists.items()}
        for code, new in found.items():
            lists = self.lists.setdefault(code, {**chapter_words.lists_of(code), "name": new.get("name", "")})
            lists |= {key: new[key] for key in ("order", "numbers", "ordinals") if key in new}
            for kind, line in new.get("words", {}).items():
                there = lists["words"].get(kind, "")
                lists["words"][kind] = ", ".join(filter(None, [there, chapter_words.added(line, there)]))
        changed = [code for code in found if chapter_words.different(code, self.lists[code]) != before.get(code)]
        self.code = None        # what the fields have is older now
        self._fill_languages(changed[0] if changed else next(iter(found)))
        if not changed:
            MessageBox.information(self, self.windowTitle(), "You have all words of this list already.")

    def accept(self):
        self._keep()
        for code, lists in self.lists.items():
            if not chapter_words.split(lists["words"].get("chapter", "")):
                self.language.setCurrentIndex(self.language.findData(code))
                MessageBox.warning(self, self.windowTitle(), f"{lists['name']} needs a word for “Chapter”.")
                self.lines["chapter"].setFocus()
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
