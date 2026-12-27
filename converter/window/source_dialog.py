"""The window with the lookup sources: what is installed, and whether there is something newer."""

import threading

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QGuiApplication, QPainter, QPainterPath, QPalette, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton,
    QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from converter.online import lookup, sites, source_files
from converter.window import widgets
from converter.window.look import accent, faint, give_icon, icon, tone
from converter.window.theme import follow
from converter.window.widgets import MessageBox, OkCancel, puzzle_icon, wrap
from converter.window.work import Message

ICON = 40               # the side of the picture of a site
NARROWEST = 290         # a card


def news(states):
    """What the user should hear about: not what was deleted or turned off on purpose."""
    return [state.offer for state in states if state.offer and not state.offer.deleted and not state.off]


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
        new, broken = len(news(states)), sum(state.broken and not state.off for state in states)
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
    """The settings of one source, and where its updates come from. values() has what was typed, by the name of the
    option, and address() the address if it is not the usual one."""

    def __init__(self, source, parent=None, state=None):
        """source is None if it could not be loaded, and state is its source_files.State."""
        super().__init__(parent)
        name = source.name if source else state.name or state.file
        self.setWindowTitle(f"Settings of {name}")
        self.edits, self.state, form = {}, state, QFormLayout()
        for option in source.options if source else ():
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
        if self.edits:
            form.addRow(QLabel("The app keeps this as plain text in settings.ini on this computer, and gives it only to "
                               f"{name}.", wordWrap=True))
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        self.updates = None
        if state:
            self._add_updates(form)
        layout.addStretch()
        layout.addWidget(OkCancel(self))
        self.resize(760 if state else 620, self.sizeHint().height())

    def _add_updates(self, form):
        state = self.state
        self.usual = state.usual or state.address
        self.updates = QLineEdit(state.address or state.usual)
        self.updates.setCursorPosition(0)
        self.updates.setPlaceholderText("No address, so there are no updates")
        self.back = QPushButton("Use the usual one")
        self.back.setAutoDefault(False)
        self.back.clicked.connect(lambda: self.updates.setText(self.usual))
        self.updates.textChanged.connect(self._address_changed)
        look = QPushButton("Open in browser")
        look.setAutoDefault(False)
        look.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(sites.place(self.updates.text().strip()).page)))
        self.look = look
        line = QHBoxLayout()
        line.addWidget(self.updates, 1)
        line.addWidget(look)
        line.addWidget(self.back)
        form.addRow("Updates from:", line)
        self.place = QLabel(textFormat=Qt.PlainText, textInteractionFlags=Qt.TextSelectableByMouse)
        self.place.setForegroundRole(QPalette.PlaceholderText)
        form.addRow("", self.place)
        form.addRow(QLabel("The file at this address is a small program that the app runs after you take the update, so "
                           "only use one that you trust.", wordWrap=True))
        form.addRow("File:", QLabel(state.file, textInteractionFlags=Qt.TextSelectableByMouse))
        self._address_changed()

    def _address_changed(self):
        text = self.updates.text().strip()
        place = sites.place(text)
        self.place.setText(place.label if place.origin.startswith(tuple(f"{name}: " for name in sites.NAMES)) else "")
        self.look.setEnabled(place.page.startswith("https://"))
        self.back.setEnabled(text != self.usual)

    def values(self):
        return {name: edit.text().strip() for name, edit in self.edits.items()}

    def address(self):
        text = source_files.update_address(self.updates.text()) if self.updates else ""
        return "" if self.updates and text == self.usual else text

    def accept(self):
        try:
            self.address()
        except ValueError as error:
            MessageBox.warning(self, "Updates", str(error))
            return
        super().accept()


class _Icons(QObject):
    """Loads the pictures of the sites in the background, each once."""

    def __init__(self, parent):
        super().__init__(parent)
        self.ready = Message(self)
        self.pictures = {}      # address: the data, or None for as long as there is none

    def ask(self, address):
        if address in self.pictures:
            return
        self.pictures[address] = None

        def load():
            try:
                data = lookup.site_icon(address)
            except Exception:
                return          # the letter stays
            self.ready.emit(address, data)
        threading.Thread(target=load, daemon=True).start()


class _Picture(QWidget):
    """The icon of a site, or its first letter."""

    def __init__(self, name):
        super().__init__()
        self.name, self.picture = name, QPixmap()
        self.setFixedSize(ICON, ICON)

    def show_data(self, data):
        picture = QPixmap()
        if data and picture.loadFromData(data):
            self.picture = picture
            self.update()

    def paintEvent(self, _):
        painter, area, shape = QPainter(self), QRectF(self.rect()), QPainterPath()
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape.addRoundedRect(area, 8, 8)
        if not self.picture.isNull():
            painter.setClipPath(shape)
            sharp = self.devicePixelRatioF()
            small = self.picture.scaled(QSize(round(ICON * sharp), round(ICON * sharp)), Qt.KeepAspectRatio,
                                        Qt.SmoothTransformation)
            small.setDevicePixelRatio(sharp)
            size = small.deviceIndependentSize()
            painter.drawPixmap(QRectF((ICON - size.width()) / 2, (ICON - size.height()) / 2, size.width(), size.height()),
                               small, QRectF(small.rect()))
            return
        back = accent()
        back.setAlphaF(0.18)
        painter.fillPath(shape, back)
        font = QFont(self.font())
        font.setPixelSize(ICON // 2)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(self.palette().color(QPalette.Text))
        painter.drawText(area, Qt.AlignCenter, self.name[:1].upper())


class Card(QWidget):
    """One source: what it is, how it is with it, and what can be done."""

    asked = Signal(object)      # its State, for the settings
    turned = Signal(object, bool)       # its State, and whether it is on now
    ticked = Signal()

    def __init__(self, state, source, parent):
        super().__init__(parent)
        self.state = state
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        name = state.name or state.file
        self.picture, self.name = _Picture(name), QLabel(name, textFormat=Qt.PlainText)
        font = self.name.font()
        font.setPointSizeF(font.pointSizeF() * 1.15)
        font.setBold(True)
        self.name.setFont(font)
        self.version = QLabel("Not installed" if state.version is None else f"Version {state.version}")
        self.version.setForegroundRole(QPalette.PlaceholderText)
        self.about = QLabel(state.about or (source.about if source else ""), wordWrap=True, textFormat=Qt.PlainText)
        self.options = QToolButton(autoRaise=True)
        give_icon(self.options, "settings")
        self.options.setToolTip(wrap(f"Settings of {name}"))
        self.options.setAccessibleName(f"Settings of {name}")
        self.options.clicked.connect(lambda: self.asked.emit(self.state))
        self.on = QCheckBox("On", checked=not state.off)
        self.on.setToolTip(wrap(f"Whether lookups ask {name}"))
        self.on.setAccessibleName(f"{name} is on")
        self.on.toggled.connect(lambda on: self.turned.emit(self.state, on))
        if state.version is None:
            self.options.hide()
            self.on.hide()
        # An icon says how it is, and the words beside it say why.
        self.kind, text = self._status(state, source)
        self.sign, self.status = QLabel(), QLabel(" ".join(text.split())[:300], wordWrap=True, textFormat=Qt.PlainText)
        self.status.setToolTip(wrap(state.status))
        self.tick = QCheckBox()
        if state.offer:
            self.tick.setText(f"Update to version {state.offer.version}" if state.version is not None else
                              f"Add version {state.offer.version}")
            self.tick.setChecked(not state.offer.changed and not state.offer.deleted and not state.off)
        else:
            self.tick.hide()
        self.tick.toggled.connect(self.ticked)
        names = QVBoxLayout()
        names.setSpacing(1)
        names.addWidget(self.name)
        names.addWidget(self.version)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self.picture)
        top.addLayout(names, 1)
        top.addWidget(self.on, 0, Qt.AlignTop)
        top.addWidget(self.options, 0, Qt.AlignTop)
        said = QHBoxLayout()
        said.addWidget(self.sign, 0, Qt.AlignTop)
        said.addWidget(self.status, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 10, 10)
        layout.addLayout(top)
        layout.addWidget(self.about)
        layout.addStretch(1)
        layout.addLayout(said)
        layout.addWidget(self.tick)
        follow(self, self._color)

    def paintEvent(self, _):
        painter, palette = QPainter(self), self.palette()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(faint(palette, 0.2))
        painter.setBrush(palette.color(QPalette.Base))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

    @staticmethod
    def _status(state, source):
        if state.off:
            return "about", "Turned off"
        if state.broken:
            return "bad", state.status
        if state.offer:
            return "download", state.status
        if source and not source.is_ready():
            return "attention", "Needs its settings before it can be used"
        if state.status == "Up to date" or state.status.startswith("Came with"):
            return "good", state.status
        return "about", state.status

    def _color(self):
        palette = self.palette()
        tones = {"good": "good", "bad": "bad", "attention": "odd", "download": "odd"}
        color = tone(palette, tones[self.kind]) if self.kind in tones else palette.color(QPalette.PlaceholderText)
        self.sign.setPixmap(icon(self.kind, color).pixmap(18, 18))


class SourcesDialog(QDialog):
    """With asking, it came by itself because there is something new.

    sources() gives the loaded ones by name. asks_options is told the State of one whose settings are wanted, and turned
    that of one that was turned on or off, with which of both.
    """

    asks_options = Signal(object)
    turned = Signal(object, bool)

    def __init__(self, parent=None, asking=False, sources=dict):
        super().__init__(parent)
        self.setWindowTitle("Lookup sources")
        self.states, self.sources, self.cards, self.columns, self.asking = [], sources, [], 0, asking
        self.icons = _Icons(self)
        self.icons.ready.connect(self._show_icon)
        title = QLabel("Updates for lookup sources")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        self.note = QLabel("The files in the folder “sources” are small programs, so only take "
                           "them from places you trust.", wordWrap=True)
        self.room, self.grid_place = QScrollArea(widgetResizable=True), QWidget()
        self.room.setFrameShape(QFrame.NoFrame)
        self.room.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid = QGridLayout(self.grid_place)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(10)
        self.room.setWidget(self.grid_place)
        for thing in (self.room, self.grid_place):      # the colour of the window, and not that of a list
            thing.setAutoFillBackground(False)
            thing.setBackgroundRole(QPalette.Window)
        self.remark = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.again, self.update_button = QPushButton("Check again"), QPushButton("Update selected")
        self.open_folder = QPushButton("Open sources folder")
        close = self.close_button = QPushButton("Not now" if asking else "Close")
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
        layout.addWidget(self.room, 1)
        layout.addWidget(self.remark)
        layout.addLayout(buttons)
        self.resize(960, 560)

    def contextMenuEvent(self, event):
        card = next((card for card in self.cards if card.isAncestorOf(self.childAt(event.pos()))), None)
        if card and (menu := self.address_menu(card.state.address)):
            widgets.open_menu(menu, event.globalPos())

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
        for card in self.cards:
            self.grid.removeWidget(card)
            card.hide()
            card.deleteLater()
        self.states, self.cards = states, []
        loaded = self.sources()
        for state in states:
            card = Card(state, None if state.broken else loaded.get(state.name), self.grid_place)
            card.asked.connect(self.asks_options)
            card.turned.connect(self.turned)
            card.ticked.connect(self._refresh)
            self.cards.append(card)
            if state.icon and not state.off and not self.asking:     # no site is asked without a click
                self.icons.ask(state.icon)
                card.picture.show_data(self.icons.pictures[state.icon])
        self.columns = 0
        self._arrange()
        self.remark.setText(remark or ("" if states else "There are no sources yet. Put their files "
                                       "in the folder and choose Check again."))
        self.remark.setVisible(bool(self.remark.text()))
        self.again.setEnabled(True)
        self._refresh()

    def _show_icon(self, address, data):
        self.icons.pictures[address] = data
        for card in self.cards:
            if card.state.icon == address:
                card.picture.show_data(data)

    def focus(self, state):
        """Stays where the user was, after show_states made new cards."""
        next(card for card in self.cards if card.state is state).on.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        """As many cards beside each other as there is room for."""
        columns = max(1, (self.width() - 30) // NARROWEST)
        if columns == self.columns:
            return
        for column in range(self.grid.columnCount()):
            self.grid.setColumnStretch(column, 0)
        for row in range(self.grid.rowCount()):
            self.grid.setRowStretch(row, 0)
        self.columns = columns
        for number, card in enumerate(self.cards):
            self.grid.addWidget(card, number // columns, number % columns)
            card.show()
        for column in range(columns):
            self.grid.setColumnStretch(column, 1)
        self.grid.setRowStretch(-(-len(self.cards) // columns), 1)     # what is left over is below them

    def _refresh(self):
        self.update_button.setEnabled(bool(self.chosen()))

    def took_some(self):
        """There was an answer to what it came for, so there is nothing left to put off."""
        self.close_button.setText("Close")

    def chosen(self):
        return [card.state.offer for card in self.cards if card.state.offer and card.tick.isChecked()]
