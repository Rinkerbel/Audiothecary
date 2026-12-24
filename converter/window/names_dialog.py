"""The window that changes many chapter names at once."""

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHeaderView, QLabel, QLineEdit, QSpinBox,
    QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from converter.audio import chapter_names
from converter.books import settings
from converter.window.widgets import OkCancel, WholeRows, line_up


class ChangeNames(QDialog):
    """names() has all names of the book afterwards. Only those of rows are changed."""

    def __init__(self, names, rows=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change names")
        self.before = list(names)
        self.rows = sorted(rows) if rows else list(range(len(names)))
        self.after, self.good = list(names), True
        self.what, self.pages = QComboBox(), QStackedWidget()
        self._number_page()
        self._replace_page()
        self._case_page()
        self._cut_page()
        self._move_page()
        self.what.currentIndexChanged.connect(self.pages.setCurrentIndex)
        self.what.currentIndexChanged.connect(self.refresh)
        self.table = QTableWidget(len(self.rows), 2)
        self.table.setHorizontalHeaderLabels(["Now", "New"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setItemDelegate(WholeRows(self.table))
        self.table.setVerticalHeaderLabels([str(row + 1) for row in self.rows])
        line_up(self.table)
        self.note = QLabel(wordWrap=True)
        self.box = OkCancel(self)
        about = ("All chapters are changed." if len(self.rows) == len(names)
                 else f"Only the {len(self.rows)} selected chapters are changed.")
        layout = QVBoxLayout(self)
        layout.addWidget(self.what)
        layout.addWidget(self.pages)
        layout.addWidget(QLabel(about))
        layout.addWidget(self.table, 1)
        layout.addWidget(self.note)
        layout.addWidget(self.box)
        self.resize(620, 560)
        settings.keep_size(self, "change_names")
        self.refresh()

    def _page(self, title, *rows):
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, 0, 0, 0)
        for caption, widget in rows:
            form.addRow(caption, widget) if caption else form.addRow(widget)
            for signal in ("textChanged", "toggled", "valueChanged", "currentIndexChanged"):
                if hasattr(widget, signal):
                    getattr(widget, signal).connect(self.refresh)
                    break
        self.what.addItem(title)
        self.pages.addWidget(page)

    def _number_page(self):
        self.pattern = QComboBox(editable=True)
        self.pattern.addItems(["Chapter {n}: {title}", "Chapter {n}", "{n}. {title}", "{title}"])
        self.pattern.editTextChanged.connect(self.refresh)
        self.first, self.style_of = QSpinBox(minimum=0, maximum=9999, value=1), QComboBox()
        self.style_of.addItems(chapter_names.NUMBERS)
        self._page("Number", ("Pattern:", self.pattern), ("First number:", self.first),
                   ("Numbers:", self.style_of),
                   ("", QLabel("{n} is the number and {title} the name that is there now.")))

    def _replace_page(self):
        self.old, self.new = QLineEdit(), QLineEdit()
        self.match_case = QCheckBox("Match upper and lower case")
        self.expression = QCheckBox("Regular expression, with \\1 for the first group")
        self._page("Find and replace", ("Find:", self.old), ("Replace with:", self.new),
                   ("", self.match_case), ("", self.expression))

    def _case_page(self):
        self.case = QComboBox()
        self.case.addItems(chapter_names.CASES)
        self._page("Upper and lower case", ("Write as:", self.case))

    def _cut_page(self):
        self.count, self.place = QSpinBox(minimum=0, maximum=500, value=0), QComboBox()
        self.place.addItems(["At the start", "At the end"])
        self._page("Remove characters", ("How many:", self.count), ("Where:", self.place))

    def _move_page(self):
        self.step = QSpinBox(minimum=-999, maximum=999, value=1)
        self._page("Move names to other chapters", ("Chapters down:", self.step),
                   ("", QLabel("The times stay. A number below 0 moves the names up.")))

    def _change(self, names):
        return (
            lambda: chapter_names.number_all(names, self.pattern.currentText(), self.first.value(),
                                             self.style_of.currentText()),
            lambda: chapter_names.replace_text(names, self.old.text(), self.new.text(),
                                               self.match_case.isChecked(), self.expression.isChecked()),
            lambda: chapter_names.change_case(names, self.case.currentText()),
            lambda: chapter_names.cut(names, self.count.value(), self.place.currentIndex() == 1),
            lambda: chapter_names.move(names, self.step.value()),
        )[self.what.currentIndex()]()

    def refresh(self, *_):
        if not hasattr(self, "box"):
            return
        old, problem = [self.before[row] for row in self.rows], ""
        try:
            new = [" ".join(name.split()) for name in self._change(old)]
        except (re.error, IndexError) as error:
            new, problem = old, f"This expression cannot be used: {error}"
        self.after = list(self.before)
        for number, row in enumerate(self.rows):
            self.after[row] = new[number]
            for column, text in enumerate((old[number], new[number])):
                item = QTableWidgetItem(text)
                font = item.font()
                font.setBold(column == 1 and new[number] != old[number])
                item.setFont(font)
                self.table.setItem(number, column, item)
        changed = sum(a != b for a, b in zip(old, new))
        self.note.setText(problem or f"{changed} of {len(old)} names change.")
        self.box.button(OkCancel.Ok).setEnabled(bool(changed))

    def names(self):
        return self.after
