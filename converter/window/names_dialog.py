"""The window that changes many chapter names at once, in several ways together."""

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea, QSizePolicy, QSpinBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QVBoxLayout, QWidget,
)

from converter.audio import chapter_names
from converter.books import settings
from converter.window.widgets import OkCancel, WholeRows, line_up, wrap

AS_IT_IS = "Leave as it is"


class ChangeNames(QDialog):
    """names() has all names of the book afterwards. Only those of rows are changed.

    All changes are in view and are made from top to bottom. One that is empty or 0 does nothing.
    """

    def __init__(self, names, rows=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Change titles")
        self.before = list(names)
        self.rows = sorted(rows) if rows else list(range(len(names)))
        self.after = list(names)
        self.parts = QVBoxLayout()
        self.parts.setSpacing(4)
        self._move_part()
        self._replace_part()
        self._cut_part()
        self._case_part()
        self._number_part()
        self.parts.addStretch()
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
        about = ("All chapters are changed. Select some in the list first to change only those."
                 if len(self.rows) == len(names) else f"Only the {len(self.rows)} selected chapters are changed.")
        inside = QWidget()
        inside.setLayout(self.parts)
        self.parts.setContentsMargins(0, 0, 8, 0)
        scroll = QScrollArea(widgetResizable=True)      # for a low screen
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        scroll.setFixedWidth(max(330, inside.minimumSizeHint().width() + 20))
        right = QVBoxLayout()
        right.addWidget(self.table, 1)
        right.addWidget(self.note)
        halves = QHBoxLayout()
        halves.setSpacing(14)
        halves.addWidget(scroll)
        halves.addLayout(right, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(about))
        layout.addLayout(halves, 1)
        layout.addWidget(self.box)
        self.resize(960, 640)
        settings.keep_size(self, "change_names_together")
        self.old.setFocus()
        self.refresh()

    # ---- what can be changed

    def _part(self, title, *rows):
        """A group of fields below a title. Rows are (caption, widget, tooltip)."""
        heading = QLabel(f"<b>{title}</b>")
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 10)
        form.setVerticalSpacing(5)
        for caption, widget, *tip in rows:
            label = QLabel(caption)
            label.setMinimumWidth(105)
            form.addRow(label, widget) if caption else form.addRow(widget)
            for one in (label, widget):
                one.setToolTip(wrap(tip[0] if tip else ""))
            for signal in ("editTextChanged", "textChanged", "toggled", "valueChanged", "currentIndexChanged"):
                if hasattr(widget, signal):
                    getattr(widget, signal).connect(self.refresh)
            if isinstance(widget, QSpinBox):
                widget.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.parts.addWidget(heading)
        self.parts.addLayout(form)

    def _move_part(self):
        self.step = QSpinBox(minimum=-999, maximum=999)
        self._part("Move titles", ("Chapters down:", self.step,
                                  "Gives every title to a later chapter, or to an earlier one with a number below 0. "
                                  "The times stay."))

    def _replace_part(self):
        self.old, self.new = QLineEdit(), QLineEdit()
        self.match_case, self.expression = QCheckBox("Match upper and lower case"), QCheckBox("Regular expression")
        counter = ("${} counts the titles in which something is found: 1, 2, 3. "
                   "${start=10,increment=5,padding=3} gives 010, 015, 020.")
        self._part("Find and replace", ("Find:", self.old), ("Replace with:", self.new, counter), ("", self.match_case),
                   ("", self.expression, "In Replace with, $1 is what the first group between ( and ) found, and $0 "
                                         "or $& all that was found. $$ is a $."))
        self.new.setPlaceholderText("${} is a counter")

    def _cut_part(self):
        self.from_start, self.from_end = QSpinBox(maximum=500), QSpinBox(maximum=500)
        self._part("Remove characters", ("From the start:", self.from_start), ("From the end:", self.from_end))

    def _case_part(self):
        self.case = QComboBox()
        self.case.addItems([AS_IT_IS, *chapter_names.CASES])
        self._part("Upper and lower case", ("Write as:", self.case))

    def _number_part(self):
        self.shift = QSpinBox(minimum=-9999, maximum=9999)
        self.numbered = QCheckBox("Number the chapters")
        self.pattern = QComboBox(editable=True)
        self.pattern.addItems(["Chapter {n}", "Chapter {n}: {title}", "{n}. {title}"])
        self.style_of = QComboBox()
        self.style_of.addItems(chapter_names.NUMBERS)
        self.first = QSpinBox(maximum=9999, value=1)
        self.begin, self.end, self.skip = QComboBox(), QComboBox(), QLineEdit()
        for box in (self.begin, self.end):
            for row in self.rows:
                box.addItem(f"{row + 1}. {self.before[row]}", row)
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(12)
            box.setMaxVisibleItems(20)
        self.end.setCurrentIndex(self.end.count() - 1)
        self.skip.setPlaceholderText("Such as 3, 7-9")
        self._part("Numbers",
                   ("Add to numbers:", self.shift, "Adds this to the first number in every title. With 1, Chapter 4 becomes "
                                                   "Chapter 5. With -1, it becomes Chapter 3."),
                   ("", self.numbered),
                   ("Pattern:", self.pattern, "{n} is the number, and {title} the title after the changes above."),
                   ("Written as:", self.style_of),
                   ("First number:", self.first),
                   ("From chapter:", self.begin, "The chapters before this one keep their titles, such as an introduction."),
                   ("To chapter:", self.end, "The chapters after this one keep their titles, such as an afterword."),
                   ("Skip chapters:", self.skip, "The numbers of chapters in between that keep their titles, such as an "
                                                 "interlude. The next chapter gets the number that they would have had."))
        self.needs_number = (self.pattern, self.style_of, self.first, self.begin, self.end, self.skip)

    # ---- what comes out of it

    def _changed(self, names):
        names = chapter_names.move(names, self.step.value())
        names = chapter_names.replace_text(names, self.old.text(), self.new.text(), self.match_case.isChecked(),
                                           self.expression.isChecked())
        names = chapter_names.cut(names, self.from_start.value(), self.from_end.value())
        names = chapter_names.change_case(names, self.case.currentText())
        names = chapter_names.shift_numbers(names, self.shift.value())
        if self.numbered.isChecked():
            first, last = self.begin.currentData(), self.end.currentData()
            if first > last:
                raise chapter_names.Unusable("The chapter to begin with is after the last one.")
            left_out = chapter_names.chapters_in(self.skip.text())
            keep = {place for place, row in enumerate(self.rows) if not first <= row <= last or row + 1 in left_out}
            names = chapter_names.number_all(names, self.pattern.currentText(), self.first.value(),
                                             self.style_of.currentText(), keep)
        return names

    def refresh(self, *_):
        if not hasattr(self, "box"):
            return
        for widget in self.needs_number:
            widget.setEnabled(self.numbered.isChecked())
        old, problem = [self.before[row] for row in self.rows], ""
        try:
            new = self._changed(old)
        except chapter_names.Unusable as error:
            new, problem = old, str(error)
        except re.error as error:
            new, problem = old, f"This expression cannot be used: {error}"
        new = [name if name == before else " ".join(name.split()) for name, before in zip(new, old)]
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
        self.note.setText(problem or f"{changed} of {len(old)} titles change.")
        self.box.button(OkCancel.Ok).setEnabled(bool(changed))

    def names(self):
        return self.after
