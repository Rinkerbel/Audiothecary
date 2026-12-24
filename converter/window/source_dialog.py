"""The window with the lookup sources: what is installed, and whether there is something newer."""

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout,
)

from converter.online import sites
from converter.window import widgets
from converter.window.theme import follow
from converter.window.widgets import MessageBox, OkCancel, Ticks, puzzle_icon, wrap

COLUMNS = ["", "Source", "Version", "File", "Updates from", "", "Status"]
STATUS = len(COLUMNS) - 1
SETTINGS = STATUS - 1


def news(states):
    """What the user should hear about: not what was deleted on purpose."""
    return [state.offer for state in states if state.offer and not state.offer.deleted]


def open_sources(folder, parent):
    try:
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    except OSError as error:
        MessageBox.warning(parent, "Lookup sources", f"The folder cannot be made: {error}")


class SourcesButton(QToolButton):
    """A piece of a puzzle, with a dot and another colour if there is something to see."""

    def __init__(self):
        super().__init__(autoRaise=True)
        self.setIconSize(QSize(20, 20))
        self.setToolTip(wrap("Plugins"))
        self.setAccessibleName("Plugins")
        self.color = ""
        follow(self, self._paint)
        self.show_states([])

    def show_states(self, states):
        new, broken = len(news(states)), sum(state.broken for state in states)
        self.color = "#d64545" if broken else "#d9822b" if new else ""
        lines = []
        if new:
            lines.append(f"{new} update{'s' if new > 1 else ''}")
        if broken:
            lines.append(f"{broken} cannot be loaded")
        self.setAccessibleDescription(", ".join(lines))
        self._paint()

    def _paint(self):
        quiet = self.palette().color(QPalette.PlaceholderText)
        color = QColor(self.color) if self.color else quiet
        self.setIcon(puzzle_icon(color, color if self.color else None))


class OptionsDialog(QDialog):
    """The settings of one source. values() has what was typed, by the name of the option."""

    def __init__(self, source, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Settings of {source.name}")
        self.edits, form = {}, QFormLayout()
        for option in source.options:
            edit = self.edits[option.name] = QLineEdit(source.option(option.name))
            line = QHBoxLayout()
            line.addWidget(edit, 1)
            if option.secret:
                edit.setEchoMode(QLineEdit.Password)
                show = QCheckBox("Show")
                show.toggled.connect(lambda on, e=edit: e.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
                line.addWidget(show)
            if option.address.startswith("https://"):
                get = QPushButton("Get one…")
                get.setAutoDefault(False)
                get.setToolTip(wrap(option.address))
                get.clicked.connect(lambda _=False, a=option.address: QDesktopServices.openUrl(QUrl(a)))
                line.addWidget(get)
            form.addRow(option.label + ":", line)
            if option.help:
                form.addRow(QLabel(option.help, wordWrap=True))
        note = QLabel("The app keeps this as plain text in settings.ini on this computer, and gives it only to "
                      f"{source.name}.", wordWrap=True)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addStretch()
        layout.addWidget(OkCancel(self))
        self.resize(520, self.sizeHint().height())

    def values(self):
        return {name: edit.text().strip() for name, edit in self.edits.items()}


class SourcesDialog(QDialog):
    """With asking, it came by itself because there is something new.

    sources() gives the loaded ones by name, and asks_options is told about one whose settings are wanted.
    """

    asks_options = Signal(object)

    def __init__(self, parent=None, asking=False, sources=dict):
        super().__init__(parent)
        self.setWindowTitle("Lookup sources")
        self.states, self.sources = [], sources
        title = QLabel("Updates for lookup sources")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        self.note = QLabel("The files in the folder “sources” are small programs, so only take "
                           "them from places you trust.", wordWrap=True)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setShowGrid(False)
        header = self.table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setMinimumSectionSize(28)
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 28)
        self.table.setItemDelegateForColumn(0, Ticks(self.table))
        self.table.itemChanged.connect(self._refresh)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_menu)
        self.remark = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.again, self.update_button = QPushButton("Check again"), QPushButton("Update selected")
        self.open_folder = QPushButton("Open sources folder")
        close = QPushButton("Not now" if asking else "Close")
        close.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.again)
        buttons.addWidget(self.open_folder)
        buttons.addStretch()
        buttons.addWidget(self.update_button)
        buttons.addWidget(close)
        for button in (self.again, self.open_folder, self.update_button, close):
            button.setAutoDefault(False)
        layout = QVBoxLayout(self)
        if asking:
            layout.addWidget(title)
        layout.addWidget(self.note)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.remark)
        layout.addLayout(buttons)
        self.resize(940, 330)

    def _open_menu(self, point):
        row = self.table.rowAt(point.y())
        if row >= 0 and (menu := self.address_menu(self.states[row].address)):
            widgets.open_menu(menu, self.table.viewport().mapToGlobal(point))

    def address_menu(self, address):
        """What can be done with an address, or None without one."""
        page = sites.place(address).page
        if not address:
            return None
        menu = QMenu(self)
        opened = menu.addAction("Open in browser", lambda: QDesktopServices.openUrl(QUrl(page)))
        opened.setEnabled(page.startswith("https://"))
        menu.addAction("Copy address", lambda: QGuiApplication.clipboard().setText(address))
        return menu

    def show_checking(self):
        self.again.setEnabled(False)
        self.update_button.setEnabled(False)
        self.remark.setText("Checking…")
        self.remark.show()

    def show_states(self, states, remark=""):
        self.states = states
        self.table.blockSignals(True)
        self.table.setRowCount(len(states))
        for row, state in enumerate(states):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsEnabled)
            if state.offer:
                tick.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
                ticked = not state.offer.changed and not state.offer.deleted
                tick.setCheckState(Qt.Checked if ticked else Qt.Unchecked)
            self.table.setItem(row, 0, tick)
            version = "" if state.version is None else str(state.version)
            for column, (text, tip) in enumerate((
                    (state.name or state.file, state.name), (version, ""), (state.file, state.file),
                    (sites.place(state.address).label, state.address), ("", ""), (state.status, state.status)), 1):
                item = QTableWidgetItem(" ".join(text.split())[:300])
                item.setToolTip(wrap(tip) if tip else "")
                item.setFlags(Qt.ItemIsEnabled)
                self.table.setItem(row, column, item)
            source = None if state.broken else self.sources().get(state.name)
            if source is not None and source.options:
                button = QPushButton("Settings…")
                button.setAutoDefault(False)
                button.clicked.connect(lambda _=False, s=source: self.asks_options.emit(s))
                self.table.setCellWidget(row, SETTINGS, button)
            else:
                self.table.removeCellWidget(row, SETTINGS)
        self.table.blockSignals(False)
        for column in range(1, STATUS):
            self.table.resizeColumnToContents(column)
            if column == SETTINGS:
                asks = any(self.table.cellWidget(row, column) for row in range(len(states)))
                self.table.setColumnHidden(column, not asks)
            self.table.setColumnWidth(column, min(330 if column == STATUS - 2 else 230, self.table.columnWidth(column) + 12))
        self.remark.setText(remark or ("" if states else "There are no sources yet. Put their files "
                                       "in the folder and choose Check again."))
        self.remark.setVisible(bool(self.remark.text()))
        self.again.setEnabled(True)
        self._refresh()

    def _refresh(self):
        self.update_button.setEnabled(bool(self.chosen()))

    def chosen(self):
        return [state.offer for row, state in enumerate(self.states)
                if state.offer and self.table.item(row, 0).checkState() == Qt.Checked]
