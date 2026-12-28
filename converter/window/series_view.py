"""The second view of the list of books: larger rows in groups, by series or something else.

It shows the same rows as the table and selects them there, so everything else only has to know the table.
"""

import math

from PySide6.QtCore import QEvent, QItemSelectionModel, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QFont, QFontMetrics, QKeySequence, QPainter, QPalette
from PySide6.QtWidgets import QAbstractScrollArea, QMenu, QToolTip

from converter.audio import durations, engine
from converter.books.fields import as_listed
from converter.window import look
from converter.window.look import faint, halves, paint_icon, paint_lines, paint_text
from converter.window.table import EMPTY, RED, ROW_BRUSHES, ROW_COLORS, by_date, by_number, natural, sizes
from converter.window.widgets import PADDING, StayingMenu, wrap

ARROW = 20      # pixels in front of the name of a group
TALLEST = 1.6   # how high a cover can be, as a part of its width. Most covers of paper books are lower


def _amount(number):
    return not number, number


def _title(row):
    return " ".join((row.book.title or row.book.path.stem).split())


def _one(text):
    """The name of a group, on one line. None at all if it is empty."""
    return list(filter(None, [" ".join(text.split())]))


# What the books can be grouped by: the groups of a book, and the name of the one for books without any.
GROUPS = {
    "Series": (lambda book: _one(book.series), "Not in a series"),
    "Author": (lambda book: _one(book.author), "Unknown author"),
    "Narrator": (lambda book: _one(book.narrator), "Unknown narrator"),
    "Genre": (lambda book: book.genres, "No genre"),        # there can be several, and it is in each of them
    "Nothing": (lambda book: [], ""),
}
# What the groups and the books in them can be sorted by. The first part of a value says that there is none, and
# those are always last. Without a function, it is the order in which the books were added.
GROUP_ORDERS = {
    "Name": lambda name, rows: natural(name),
    "Release date": lambda name, rows: min(by_date(row.book.get("DATE")) for row in rows),
    "Total length": lambda name, rows: _amount(sum(row.book.duration for row in rows)),
    "Total size": lambda name, rows: _amount(sum(row.book.size for row in rows)),
    "Number of books": lambda name, rows: _amount(len(rows)),
    "Order added": None,
}
BOOK_ORDERS = {
    "Series and part": lambda row: (False, natural(row.book.series), by_number(row.book.part), natural(_title(row))),
    "Title": lambda row: natural(_title(row)),
    "Author": lambda row: natural(row.book.author),
    "Release date": lambda row: by_date(row.book.get("DATE")),
    "Length": lambda row: _amount(row.book.duration),
    "Size": lambda row: _amount(row.book.size),
    "Order added": None,
}
ALWAYS = {"title", "author", "narrator", "series", "part", "chapters", "length", "size", "new size", "status",
          "cover", "files"}      # every row has these already, so they cannot be chosen

# What else can be shown: the icon, and how many letters there is room for at most. "" is a tag that somebody added.
DETAILS = {
    "date": ("date", 12), "publisher": ("publisher", 30), "genre": ("genre", 32), "language": ("language", 14),
    "codec": ("codec", 8), "codec profile": ("settings", 10), "bitrate": ("bitrate", 10), "sample rate": ("sample rate", 10),
    "channels": ("channels", 11), "channel layout": ("channel layout", 12), "container": ("container", 14),
    "isbn": ("number", 18), "asin": ("number", 14), "": ("tag", 28), "file name": ("file", 60), "folder": ("folder", 60),
    "description": ("text", 60)}
ABOUT = "date", "publisher"         # below the names, and shown at first. The others are in a second column
# What belongs together begins on a line of its own there, if any of it is shown.
TOGETHER = (("genre", "language"),
            ("codec", "codec profile", "bitrate", "sample rate", "channels", "channel layout", "container"),
            ("isbn", "asin"), ("",), ("file name", "folder"), ("description",))
AMOUNTS = {"bitrate", "sample rate"}        # these end on one line, so that they can be compared
ICON, GAP = 18, 16                          # pixels for the icon of a detail, and between two of them
LONG = "description"        # gets more than one line, and all the room that the names do not need
LINES = 2                   # that it can always have. It gets more if the row is that high anyway
LEAST, MOST = 34, 0.55      # letters that the names keep beside the other details, and how much of the room those get at most


def in_lines(groups, width):
    """(line, left, width) for each width in these groups. Every group begins on a new line, and goes on below that if it
    does not fit."""
    found, line = [], 0
    for group in filter(None, groups):
        left = 0
        for wide in group:
            wide = min(wide, width)
            if left and left + wide > width:
                line, left = line + 1, 0
            found.append((line, left, wide))
            left += wide + GAP
        line += 1
    return found


def hours(seconds):
    return durations.minutes(round(seconds / 60))


def small_font(font):
    font = QFont(font)
    font.setPointSizeF(font.pointSizeF() * 0.95)
    return font


def in_order(items, value, down):
    """Sorted by this value. Those without one stay last, also from high to low."""
    if not value:
        return items[::-1] if down else list(items)
    valued = [(value(item), item) for item in items]
    there = sorted((pair for pair in valued if not pair[0][0]), key=lambda pair: pair[0], reverse=down)
    return [item for _, item in there] + [item for key, item in valued if key[0]]


def groups(rows, by="Series", order="Name", down=False, books="Series and part", books_down=False):
    """(name, rows) for every group. The books that belong to none are last, with an empty name."""
    found, value = {}, GROUPS[by][0]
    for row in in_order(rows, BOOK_ORDERS[books], books_down):
        for name in value(row.book) or [""]:
            found.setdefault(name.casefold(), []).append(row)
    alone, value_of = found.pop("", []), GROUP_ORDERS[order]
    names = {}      # as in the book that was added first, and in that order
    for row in rows:
        for name in value(row.book):
            names.setdefault(name.casefold(), name)
    result = [(name, found[key]) for key, name in names.items()]
    return in_order(result, value_of and (lambda group: value_of(*group)), down) + ([("", alone)] if alone else [])


class SeriesView(QAbstractScrollArea):
    opened = Signal()       # a double click
    changed = Signal()      # the order, what is shown or what is collapsed

    def __init__(self, table):
        super().__init__()
        self.table, self.groups, self.places = table, [], []
        # A book can be in several groups, so its place is the name of the group and the row. tops are their heights.
        self.anchor = self.current = None
        self.tops = {}
        self.height_of_row = self.height_of_name = self.height_of_cover = 0
        self.by, self.order, self.down = "Series", "Name", False
        self.books, self.books_down = "Series and part", False
        self.extra, self.closed = list(ABOUT), set()
        self.wide = {}          # see _measure
        self.details = []       # (column, icon, top, left, width) in a row, see _place_details
        self.names_width = self.names_need = self.taller = 0
        self.lines = 1          # of a description
        self.setFocusPolicy(Qt.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.viewport().setBackgroundRole(QPalette.Base)
        self.viewport().setAutoFillBackground(True)
        look.soften_selection(self)
        # Many changes at once, as while converting, are only looked at once.
        self.soon = QTimer(self, singleShot=True, interval=0)
        self.soon.timeout.connect(self.arrange)
        model = table.books
        for changed in (model.rowsInserted, model.modelReset):
            changed.connect(lambda *_: self.isVisible() and self.soon.start())
        model.dataChanged.connect(self._books_changed)
        table.selectionModel().selectionChanged.connect(lambda *_: self.viewport().update())

    def _books_changed(self, first, last, *_):
        """While books are converted, only their status changes, many times a second. That is not a reason to look at the
        whole library again."""
        if not self.isVisible():
            return
        columns = self.table.books.columns[first.column():last.column() + 1]
        if any(column.key != "status" for column in columns):
            self.soon.start()
            return
        changed, scrolled = set(self.table.books.rows[first.row():last.row() + 1]), self.verticalScrollBar().value()
        left = self._columns(self.viewport().width())[2]
        for top, height, row, group in self.places:
            if group and not changed.isdisjoint(group[1]):      # a collapsed one says how its books are doing
                self.viewport().update(0, top - scrolled, self.viewport().width(), height)
            elif row in changed:
                self.viewport().update(left, top - scrolled, self.viewport().width() - left, height)

    # ---- what can be chosen

    def state(self):
        return {"by": self.by, "order": self.order, "down": self.down, "books": self.books,
                "books_down": self.books_down, "extra": self.extra, "chosen": True, "closed": sorted(self.closed)}

    def restore(self, state):
        """Anything that is missing or wrong stays as usual."""
        if not isinstance(state, dict):
            return
        for name, choices in (("by", GROUPS), ("order", GROUP_ORDERS), ("books", BOOK_ORDERS)):
            if state.get(name) in choices:
                setattr(self, name, state[name])
        self.down, self.books_down = state.get("down") is True, state.get("books_down") is True
        extra, closed = ([x for x in found if isinstance(x, str)] if isinstance(found := state.get(name), list) else []
                         for name in ("extra", "closed"))
        # Without "chosen", an empty list is only the default of an older version.
        self.extra, self.closed = extra if extra or state.get("chosen") is True else list(ABOUT), set(closed)

    def _change(self, **values):
        for name, value in values.items():
            setattr(self, name, value)
        self.arrange()
        self.changed.emit()

    def menu(self):
        """The groups, the order, what each book shows, and all groups at once."""
        menu = QMenu(self)
        self._choices(menu.addMenu("Group by"), GROUPS, "by")
        sort = menu.addMenu("Sort groups by")
        self._choices(sort, GROUP_ORDERS, "order", "down")
        sort.menuAction().setEnabled(self.by != "Nothing")
        self._choices(menu.addMenu("Sort books by"), BOOK_ORDERS, "books", "books_down")
        show = StayingMenu("Show for each book", menu)
        menu.addMenu(show)
        for column in self._offered():
            action = show.addAction(column.label.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(column.key in self.extra)
            action.toggled.connect(lambda on, key=column.key: self._change(
                extra=[other for other in self.extra if other != key] + [key] * on))
        menu.addSeparator()
        names = {self._key(name) for name, _ in self.groups} if self.by != "Nothing" else set()
        menu.addAction("Collapse all", lambda: self._change(closed=self.closed | names)).setEnabled(
            bool(names - self.closed))
        menu.addAction("Expand all", lambda: self._change(closed=set())).setEnabled(bool(names & self.closed))
        return menu

    def _choices(self, menu, choices, name, down=None):
        """One of these, and the direction if down is the name for that."""
        def add(choices, chosen, change):
            one = QActionGroup(menu)
            for choice in choices:
                action = menu.addAction(choice, lambda choice=choice: change(choice))
                action.setCheckable(True)
                action.setChecked(choice == chosen)
                one.addAction(action)
        add(choices, getattr(self, name), lambda choice: self._change(**{name: choice}))
        if down:
            menu.addSeparator()
            ways = "Ascending", "Descending"
            add(ways, ways[getattr(self, down)], lambda way: self._change(**{down: way == ways[1]}))

    def _key(self, name):
        """What a collapsed group is remembered by."""
        return f"{self.by}: {name.casefold()}"

    def fold(self, name, closed=None):
        """Collapse or expand a group, or the other of the two."""
        if self.by == "Nothing":
            return
        key = self._key(name)
        closed = key not in self.closed if closed is None else closed
        self._change(closed=self.closed | {key} if closed else self.closed - {key})

    def is_folded(self, row):
        """Whether it is only in collapsed groups."""
        return all(self._key(name) in self.closed for name in GROUPS[self.by][0](row.book) or [""])

    def _offered(self):
        """What can be shown besides that, in the fixed order."""
        keys = list(DETAILS)
        return sorted((column for column in self.table.books.columns if column.key not in ALWAYS), key=lambda column: (
            keys.index(column.key if column.key in DETAILS else ""), column.label.casefold()))

    @staticmethod
    def detail(column, row):
        """The text of a detail. A bare number needs the name of what it is."""
        text = " ".join(as_listed(column.edits, column.text(row)).split())
        if text and column.key == "channels":
            return f"{text} channel{'' if text == '1' else 's'}"
        return f"{column.label} {text}" if text and column.key not in DETAILS and text.isdigit() else text

    def _measure(self):
        """{key of a column: (column, width)} of what is shown: what the longest text of all books needs, so that it is the same for each of them.
        What no book has gets no place."""
        font = small_font(self.font())
        metrics, letter = QFontMetrics(font), self.fontMetrics().horizontalAdvance("0")
        self.wide = {}
        for column in self._offered():
            if column.key in self.extra:
                texts = {self.detail(column, row)[:600 if column.key == LONG else 100] for row in self.table.books.rows}
                if longest := max(map(metrics.horizontalAdvance, texts), default=0):
                    most = longest + 2 if column.key == LONG else DETAILS.get(column.key, DETAILS[""])[1] * letter
                    self.wide[column.key] = column, ICON + min(longest + 2, most)

        self.names_need = max(map(self._need_of_names, self.table.books.rows), default=0) if LONG in self.wide else 0

    def _need_of_names(self, row):
        """How wide the title and the names of a book are, about as _paint_title and _paint_people do it."""
        bold, book = QFont(self.font()), row.book
        bold.setBold(True)
        part = book.part + "  " if book.part and self.by == "Series" else ""
        title = QFontMetrics(bold).horizontalAdvance(part + _title(row)) + (90 if book.files else 0)
        small = QFontMetrics(small_font(self.font()))
        return max(title, sum(small.horizontalAdvance(name) + 35 for _, name in self._people(book))) + 4

    def _people(self, book):
        """(icon, name) for the line below the title. What the heading says is left out. Without a heading for the series,
        that is there too."""
        series = f"{book.series} {book.part}".strip() if book.series else ""
        return [(kind, name) for kind, name in (("author", book.author), ("narrator", book.narrator), ("series", series))
                if name and kind != self.by.casefold()]

    def _place_details(self):
        """Where each detail is in a row: the same place in every one, also if a book does not have it.

        The release date and the publisher are below the names. The others are beside that, or below it if there is no room.
        All of them end before the length, the size and the status.
        """
        letter, line = self.fontMetrics().horizontalAdvance("0"), self.fontMetrics().height() + 1
        end = next(x for x in self._columns(self.viewport().width()) if x is not None)
        room = max(60, end - self._left() - 12)
        kinds = {key: key if key in DETAILS else "" for key in self.wide}
        about = [key for key in self.wide if kinds[key] in ABOUT]
        others = [[key for kind in kinds_ for key in self.wide if kinds[key] == kind] for kinds_ in TOGETHER]
        needed = [[self.wide[key][1] for key in group] for group in others]
        others, beside = sum(others, []), []
        self.names_width = room
        apart = 24      # besides the 12 above, or the second column would look like one with the length
        widest = min(room * MOST, room - LEAST * letter - 2 * GAP - apart)
        if LONG in others:
            names = max(LEAST * letter, self.names_need, sum(self.wide[key][1] + GAP for key in about))
            widest = max(widest, room - names - 2 * GAP - apart)
        if others and widest >= min(26 * letter, max(sum(needed, []))):
            beside = in_lines(needed, widest)
            self.names_width = room - max(left + wide for _, left, wide in beside) - 2 * GAP - apart
        first = (self.height_of_cover + 14) / 2 + line + 1      # the line below the two with the names, see halves
        places = [(key, first + number * line, left, wide) for key, (number, left, wide) in zip(
            about, in_lines([[self.wide[key][1] for key in about]], self.names_width))]
        below = max((top + line for _, top, *_ in places), default=first)
        top, start = (first - 2 * line, self.names_width + 2 * GAP) if beside else (below, 0)
        places += [(key, top + number * line, start + left, wide)
                   for key, (number, left, wide) in zip(others, beside or in_lines(needed, room))]
        self.details = [(self.wide[key][0], DETAILS[kinds[key]][0], *place) for key, *place in places]
        bottom, self.lines = max((top + line for _, top, *_ in places), default=0), 1
        for key, top, _, wide in places:
            if key == LONG:         # the last one, so there is nothing below it
                free = int((max(bottom, first + line * bool(about)) - top) / line)
                # Lines end between words, so they hold a bit less than their width.
                needed = math.ceil(1.1 * (self.wide[key][1] - ICON) / max(1, wide - ICON)) if self.wide[key][1] > wide else 1
                self.lines = min(max(LINES, free), needed)
                bottom = max(bottom, top + self.lines * line)
        self.taller = max(0, round(bottom + 8 - self.height_of_cover - 15))

    def _left(self):
        """Where the texts of a book begin."""
        return PADDING + 2 + self.height_of_cover + 12

    # ---- where everything is

    def arrange(self, measure=True):
        """Work out the groups, and where each row and each name of a group is."""
        if measure:
            self._measure()
        self.groups = self._groups()
        line = self.fontMetrics().height()
        self.height_of_cover, self.height_of_name = max(60, 2 * line + 22) - 15, line + 16
        self._place_details()
        self.height_of_row = self.height_of_cover + 15 + self.taller
        y, self.places, self.tops = 0, [], {}
        for name, rows in self.groups:
            if self.by != "Nothing":
                self.places.append((y, self.height_of_name, None, (name, rows)))
                y += self.height_of_name
            for row in rows if self._key(name) not in self.closed else ():
                self.places.append((y, self.height_of_row, row, None))
                self.tops[y] = name, row
                y += self.height_of_row
        if self.current not in self._spots():
            self.current = self.anchor = None
        room = self.viewport().height()
        self.verticalScrollBar().setRange(0, max(0, y - room))
        self.verticalScrollBar().setPageStep(room)
        self.verticalScrollBar().setSingleStep(self.height_of_row // 2)
        self.viewport().update()

    def ordered_rows(self):
        """All rows from top to bottom, as they are in this view, and each of them once."""
        return list(dict.fromkeys(row for _, rows in self._groups() for row in rows))

    def _groups(self):
        return groups(self.table.books.rows, self.by, self.order, self.down, self.books, self.books_down)

    def _spots(self):
        """(name of the group, row) from top to bottom, also in collapsed groups."""
        return [(name, row) for name, rows in self.groups for row in rows]

    def _open_spots(self):
        return [spot for spot in self._spots() if self._key(spot[0]) not in self.closed]

    def _open_rows(self):
        """Those that are not in a collapsed group."""
        return [row for _, row in self._open_spots()]

    def _spot_of(self, row):
        """Of the places where a book is, the one that was used last, or else the first one that is not collapsed."""
        spots = self._open_spots() + self._spots()
        return self.current if self.current in spots and self.current[1] is row else next(
            spot for spot in spots if spot[1] is row)

    def _spot_at(self, y):
        """The same for a height of the view where a row is."""
        y += self.verticalScrollBar().value()
        return next(spot for top, spot in self.tops.items() if top <= y < top + self.height_of_row)

    def place_at(self, y):
        """(row, group) at this height of the view. One of them is None, or both."""
        y += self.verticalScrollBar().value()
        return next(((row, group) for top, height, row, group in self.places if top <= y < top + height),
                    (None, None))

    def rect_of(self, row):
        spot, height = self._spot_of(row), self.height_of_row
        top = next(top for top, other in self.tops.items() if other == spot)
        return QRect(0, top - self.verticalScrollBar().value(), self.viewport().width(), height)

    def show_row(self, row):
        """Scroll until the whole row can be seen, with the name of its group if it is the first one."""
        if self.soon.isActive() or not self.places:
            self.arrange()
        name, _ = self._spot_of(row)
        if self._key(name) in self.closed:
            self.fold(name, False)
        rect, bar = self.rect_of(row), self.verticalScrollBar()
        first = (name, row) in [(other, rows[0]) for other, rows in self.groups]
        top = rect.top() - (self.height_of_name if first and self.by != "Nothing" else 0)
        if top < 0:
            bar.setValue(bar.value() + top)
        elif rect.bottom() >= self.viewport().height():
            bar.setValue(bar.value() + rect.bottom() + 1 - self.viewport().height())

    # ---- selecting

    def _select(self, rows, how=QItemSelectionModel.ClearAndSelect):
        self.table.selectionModel().select(self.table.selection_of(rows), how | QItemSelectionModel.Rows)

    def _go_to(self, spot, extend=False):
        """Select this row, or everything from the last one that was chosen up to it."""
        spots = self._open_spots()
        if extend and self.anchor in spots:
            first, last = sorted((spots.index(self.anchor), spots.index(spot)))
            self._select(list(dict.fromkeys(row for _, row in spots[first:last + 1])))
        else:
            self.anchor = spot
            self._select([spot[1]])
        self.current = spot
        self.show_row(spot[1])

    def mousePressEvent(self, event):
        row, group = self.place_at(event.position().y())
        keys, selected = event.modifiers(), self.table.selected_rows()
        if event.button() == Qt.RightButton:
            if row and row not in selected:
                self._go_to(self._spot_at(event.position().y()))
            elif group:
                self._select(group[1])
        elif event.button() != Qt.LeftButton:
            return
        elif group and event.position().x() < PADDING + ARROW:
            self.fold(group[0])
        elif group:         # the name of a series stands for all of its books
            self._select(group[1], QItemSelectionModel.Select if keys & Qt.ControlModifier
                         else QItemSelectionModel.ClearAndSelect)
        elif not row:
            self.table.clearSelection()
        elif keys & Qt.ControlModifier:
            self._select([row], QItemSelectionModel.Toggle)
            self.anchor = self.current = self._spot_at(event.position().y())
        else:
            self._go_to(self._spot_at(event.position().y()), bool(keys & Qt.ShiftModifier))

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        row, group = self.place_at(event.position().y())
        if row:
            self.opened.emit()
        elif group:
            self.fold(group[0])

    def keyPressEvent(self, event):
        spots, key = self._open_spots(), event.key()
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self._select(self.ordered_rows())
            return
        selected = self.table.selected_rows()
        current = self.current or (self._spot_of(selected[0]) if selected else None)
        if key in (Qt.Key_Left, Qt.Key_Right) and current:
            self.fold(current[0], key == Qt.Key_Left)
            return
        page = max(1, self.viewport().height() // max(1, self.height_of_row) - 1)
        steps = {Qt.Key_Up: -1, Qt.Key_Down: 1, Qt.Key_PageUp: -page, Qt.Key_PageDown: page,
                 Qt.Key_Home: -len(spots), Qt.Key_End: len(spots)}
        if key not in steps or not spots:
            super().keyPressEvent(event)
            return
        if current and current not in spots:       # in a collapsed group, so go on from there
            every = self._spots()
            before = len(set(every[:every.index(current)]) & set(spots))
            place = before - (steps[key] > 0) + steps[key]
        else:
            place = spots.index(current) + steps[key] if current else 0
        place = min(max(place, 0), len(spots) - 1)
        self._go_to(spots[place], bool(event.modifiers() & Qt.ShiftModifier))

    # ---- painting

    def _columns(self, width):
        """Where the length, the size and the status begin. In a narrow view, the first two are left out."""
        letters = self.fontMetrics().horizontalAdvance("0")
        # The longest step, such as Finding quiet moments, fits beside its icon.
        longest = max(map(self.fontMetrics().horizontalAdvance, engine.STAGES)) + 26 + PADDING + 4
        status = width - max(150, 18 * letters, longest)
        size = status - max(166, 21 * letters)
        length = size - max(100, 12 * letters)
        return (length if length >= 260 else None), (size if size >= 260 else None), status

    def paintEvent(self, event):
        if self.table.turning.paint(self.viewport(), event):
            return
        painter, view = QPainter(self.viewport()), self.viewport().rect()
        if not self.places:
            painter.setPen(self.palette().placeholderText().color())
            painter.drawText(view, Qt.AlignCenter, EMPTY)
            return
        small = small_font(self.font())
        scrolled, selected = self.verticalScrollBar().value(), set(self.table.selected_rows())
        for top, height, row, group in self.places:
            rect = QRect(0, top - scrolled, view.width(), height)
            if not rect.intersects(event.rect()):
                continue
            if group:
                self._paint_name(painter, rect, *group, small, selected)
            else:
                self._paint_row(painter, rect, row, row in selected, small)

    def _paint_name(self, painter, rect, name, rows, small, selected):
        palette, closed = self.palette(), self._key(name) in self.closed
        name = name or GROUPS[self.by][1]
        painter.fillRect(rect, faint(palette, 0.06))
        if closed:
            if any(row in selected for row in rows):
                painter.fillRect(rect, palette.brush(QPalette.Active, QPalette.Highlight))
                painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), look.accent())
            painter.fillRect(QRect(rect.left(), rect.bottom(), rect.width(), 1), faint(palette, 0.1))
        paint_icon(painter, "closed" if closed else "open",
                   QRectF(rect.left() + PADDING, rect.center().y() - 6, 14, 14), faint(palette, 0.68))
        bold = QFont(self.font())
        bold.setBold(True)
        count = f"{len(rows)} book{'' if len(rows) == 1 else 's'}, {hours(sum(r.book.duration for r in rows))}"
        painter.setFont(small)
        room = painter.fontMetrics().horizontalAdvance(count)
        place = QRectF(rect).adjusted(PADDING + ARROW, 0, -PADDING, 0)
        text, tone = self.summary(rows) if closed else ("", "")
        if text:
            status = self._columns(rect.width())[2]
            paint_text(painter, QRectF(status, rect.top(), rect.width() - status - PADDING, rect.height()), text,
                       look.tone(palette, tone) if tone else faint(palette, 0.68), small)
            place.setRight(status - 10)
        painter.setFont(bold)
        wide = min(painter.fontMetrics().horizontalAdvance(name) + 1, max(60, place.width() - room - 14))
        paint_text(painter, QRectF(place.left(), place.top(), wide, place.height()), name,
                   palette.color(QPalette.Active, QPalette.Text), bold)
        paint_text(painter, place.adjusted(wide + 14, 0, 0, 0), count, faint(palette, 0.68), small)

    @staticmethod
    def summary(rows):
        """How a collapsed series is doing, and the colour for that."""
        icons = [look.status_icon(row) for row in rows]
        bad, good = icons.count("bad"), icons.count("good")
        if bad:
            return f"{bad} failed", "bad"
        if "busy" in icons:
            return "Converting", ""
        if good == len(rows):
            return "Done", "good"
        return (f"{good} of {len(rows)} done", "") if good else ("", "")

    def _paint_row(self, painter, rect, row, selected, small):
        palette, book = self.palette(), row.book
        # Only icons are weaker. The title stands out by its weight.
        strong, weak = palette.color(QPalette.Active, QPalette.Text), faint(palette, 0.68)
        if selected:
            group = QPalette.Active if self.isActiveWindow() else QPalette.Inactive
            painter.fillRect(rect, palette.brush(group, QPalette.Highlight))
        if row.status in ROW_BRUSHES:
            painter.fillRect(rect, ROW_BRUSHES[row.status])
        if selected:
            painter.fillRect(QRect(rect.left(), rect.top(), 3, rect.height()), look.accent())
        painter.fillRect(QRect(rect.left(), rect.bottom(), rect.width(), 1), faint(palette, 0.1))

        side = self.height_of_cover
        high = min(side + self.taller, side * TALLEST)      # a tall cover also has the room beside the lines below the names
        whole, rect = rect, rect.adjusted(0, 0, 0, -self.taller)        # the names stay at the top, beside the cover
        top = rect.top() + (rect.height() - 1 - side) / 2
        self.table.thumbs.paint(painter, QRectF(rect.left() + PADDING + 2, top, side, high), book, palette)
        length, size, status = self._columns(rect.width())
        end = next(x for x in (length, size, status) if x is not None)
        left = rect.left() + self._left()
        painter.setFont(self.font())
        room = QRectF(left, rect.top(), min(end - left - 12, self.names_width), rect.height())
        first, second = halves(room, painter.fontMetrics())
        self._paint_details(painter, whole, row, strong, weak, small)
        painter.setFont(self.font())
        self._paint_title(painter, first, row, strong, weak, small)
        self._paint_people(painter, second, book, strong, weak, small)
        if length is not None:
            painter.setFont(self.font())
            upper, lower = halves(QRectF(length, rect.top(), size - length - 10, rect.height()), painter.fontMetrics())
            paint_text(painter, upper, hours(book.duration) if book.duration else "", strong, self.font())
            count = len(book.chapters)
            paint_text(painter, lower, f"{count} chapter{'' if count == 1 else 's'}" if count else "No chapters",
                       strong if count else look.tone(palette, "odd"), small)
        if size is not None:
            painter.setFont(self.font())
            look.paint_size(painter, QRectF(size, rect.top(), status - size - 22, rect.height()), sizes(row), row,
                            palette, self.font(), small)
        painter.setFont(self.font())
        ground = palette.color(QPalette.Active if self.isActiveWindow() else QPalette.Inactive,
                               QPalette.Highlight if selected else QPalette.Base)
        look.paint_status(painter, QRectF(status, rect.top(), rect.width() - status - PADDING, rect.height()), row,
                          palette, self.font(), small,
                          lambda place, color: self.table.turning.seen(self.viewport(), place, color, ground))

    def _spots_of_details(self, rect):
        """(column, icon, its place) in the row that is there."""
        line = self.fontMetrics().height() + 1
        for column, icon, top, left, wide in self.details:
            high = line * self.lines if column.key == LONG else line
            yield column, icon, QRectF(rect.left() + self._left() + left, rect.top() + top, wide, high)

    def _paint_details(self, painter, rect, row, strong, weak, small):
        for column, icon, place in self._spots_of_details(rect):
            if text := self.detail(column, row):
                lines = self.lines if column.key == LONG else 1
                paint_icon(painter, icon, QRectF(place.left(), place.top() + place.height() / lines / 2 - 6.5, 13, 13), weak)
                room = place.adjusted(ICON, 0, 0, 0)
                if lines > 1:
                    paint_lines(painter, room, text, strong, small, lines)
                else:
                    paint_text(painter, room, text, strong, small, Qt.AlignRight if column.key in AMOUNTS else Qt.AlignLeft)

    def _paint_title(self, painter, rect, row, strong, weak, small):
        """The part, the title, and the number of files of a joined book."""
        book, bold = row.book, QFont(self.font())
        bold.setBold(True)
        bold.setItalic(not book.title)      # then it is the name of the file
        painter.setFont(bold)
        if book.part and self.by == "Series":
            wide = painter.fontMetrics().horizontalAdvance(book.part + "  ")
            paint_text(painter, QRectF(rect.left(), rect.top(), min(wide, rect.width() / 3), rect.height()),
                       book.part, strong, bold)
            rect = rect.adjusted(min(wide, rect.width() / 3), 0, 0, 0)
        files, taken = f"{len(book.files)} files" if book.files else "", 0
        if files:
            painter.setFont(small)
            taken = painter.fontMetrics().horizontalAdvance(files) + 28
            painter.setFont(bold)
        title = _title(row)
        wide = min(painter.fontMetrics().horizontalAdvance(title) + 1, rect.width() - (taken + 8 if taken else 0))
        paint_text(painter, QRectF(rect.left(), rect.top(), wide, rect.height()), title, strong, bold)
        if files:
            box = QRectF(rect.left() + wide + 8, rect.top(), taken, rect.height())
            painter.setPen(Qt.NoPen)
            painter.setBrush(faint(self.palette(), 0.1))
            painter.setRenderHint(QPainter.Antialiasing)
            painter.drawRoundedRect(box, 4, 4)
            paint_icon(painter, "files", QRectF(box.left() + 5, box.center().y() - 6.5, 13, 13), weak)
            paint_text(painter, box.adjusted(22, 0, 0, 0), files, strong, small)

    @staticmethod
    def _most(wanted, width):
        """How wide each text can be, if only the longest ones are shortened. In front of each is an icon."""
        room = width - 34 * len(wanted) + 16
        for number, wide in enumerate(sorted(wanted)):
            left = len(wanted) - number
            if wide * left > room:
                return room / left
            room -= wide
        return max(wanted, default=0)

    def _paint_people(self, painter, rect, book, strong, weak, small):
        painter.setFont(small)
        people = self._people(book)
        wanted = [painter.fontMetrics().horizontalAdvance(name) + 1 for _, name in people]
        # Without room for all of them, the first ones matter most.
        while len(wanted) > 1 and self._most(wanted, rect.width()) < min(50, max(wanted)):
            wanted.pop()
        most = self._most(wanted, rect.width())
        if most < min(10, max(wanted, default=0)):      # a name can also be one letter
            return
        for (kind, name), wide in zip(people, wanted):
            wide = min(wide, most)
            paint_icon(painter, kind, QRectF(rect.left(), rect.center().y() - 7, 14, 14), weak)
            paint_text(painter, QRectF(rect.left() + 18, rect.top(), wide, rect.height()), name, strong, small)
            rect = rect.adjusted(wide + 34, 0, 0, 0)

    # ---- events

    def tooltip(self, point):
        """Why a book failed or needs attention, or a title that may not fit."""
        row, _ = self.place_at(point.y())
        if not row:
            return ""
        for column, _, place in self._spots_of_details(self.rect_of(row)):
            if place.contains(QPointF(point)):
                text = as_listed(column.edits, column.text(row)).strip()
                return wrap(f"{column.label}: {text}") if text else ""
        if point.x() >= self._columns(self.viewport().width())[2]:
            tells = ROW_COLORS.get(row.status) == RED or row.running or look.needs_attention(row)
            return wrap(look.status_tip(row)) if tells else ""
        bold = QFont(self.font())
        bold.setBold(True)
        end = next(x for x in self._columns(self.viewport().width()) if x is not None)
        room = min(end - self._left(), self.names_width) - 60 - (90 if row.book.files else 0)
        title = _title(row)
        return wrap(title) if QFontMetrics(bold).horizontalAdvance(title) > room else ""

    def viewportEvent(self, event):
        if event.type() == QEvent.ToolTip:
            QToolTip.showText(event.globalPos(), self.tooltip(event.pos()), self.viewport())
            return True
        return super().viewportEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange(measure=False)

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange:
            look.soften_selection(self)
        elif event.type() == QEvent.FontChange:
            self.arrange()
