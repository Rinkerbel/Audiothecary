"""Parts that are shown before they are in a window are small windows themselves for a moment, which flashes."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QEvent, QObject, QSettings, Qt
from PySide6.QtWidgets import QApplication, QDialog, QMainWindow, QMenu, QWidget

from converter.audio import graphics
from converter.audio.engine import OpusSettings
from converter.books.renaming import Item
from converter.window import app, curtain, listen_dialog
from converter.window.chapter_editor import ChapterEditor
from converter.window.dialogs import EncoderDialog, TagEditor
from converter.window.join_dialog import JoinDialog
from converter.window.heard_books import Found, HeardBooks
from converter.window.listen_books import ListenToBooks
from converter.window.listen_dialog import ListenDialog
from converter.window.remembered import RememberedBooks
from converter.window.models_window import ModelsWindow
from converter.window.rename_dialog import RenameDialog
from converter.window.rounded import Rounded
from test_app import wait, window  # noqa: F401
from test_lookup import make_book
from test_lookup_dialog import LookupDialog, open_dialog


class Watcher(QObject):
    """Remembers what was shown as a window of its own, although it is only a part of one."""

    def __init__(self):
        super().__init__()
        self.loose = []

    def eventFilter(self, thing, event):
        if event.type() == QEvent.Show and thing.isWidgetType() and thing.isWindow():
            if not isinstance(thing, (QDialog, QMainWindow, QMenu, ChapterEditor)) and thing.windowType() not in (Qt.Popup, Qt.ToolTip):
                self.loose.append(f"{type(thing).__name__} {thing.objectName()}")
        return False


def book(number=1):
    made = make_book(title=f"Book {number}", artist="Somebody")
    made.duration, made.chapters = 3600, [(0, "One"), (900, "Two"), (1800, "Three")]
    return made


WINDOWS = {
    "listen": lambda _: ListenDialog(book(), None, chapters=book().chapters),
    "listen to books": lambda _: ListenToBooks([book(1), book(2)], None),
    "heard books": lambda _: HeardBooks(Found([book(1), book(2)]), None),
    "models": lambda _: ModelsWindow(ListenDialog(book(), None)),
    "chapters": lambda _: ChapterEditor(book()),
    "tags": lambda _: TagEditor([book()]),
    "tags of two": lambda _: TagEditor([book(1), book(2)]),
    "encoder": lambda _: EncoderDialog(OpusSettings()),
    "rename": lambda _: RenameDialog([Item(book(), book().path)], {book().path.parent: [book().path.name]}, ""),
    "join": lambda _: JoinDialog([book(1), replace(book(2), chapters=[])]),
    "remembered": lambda window: RememberedBooks([], window.library, []),
    "lookup": lambda _: open_dialog(book()),
    "lookup of two": lambda _: open_dialog(book(1), book(2))}


@pytest.mark.parametrize("name", ["main", *WINDOWS])
def test_nothing_is_a_window_before_its_time(window, tmp_path, monkeypatch, name):  # noqa: F811
    monkeypatch.setattr(graphics, "cards", list)
    monkeypatch.setattr(listen_dialog, "folder", tmp_path / "speech")
    monkeypatch.setattr(LookupDialog, "_start", lambda *_: None)       # it searches by itself
    watcher = Watcher()
    QApplication.instance().installEventFilter(watcher)
    try:
        if name == "main":
            store = QSettings(str(tmp_path / "other.ini"), QSettings.IniFormat)
            store.setValue("Adding/phone_folder", str(tmp_path))
            opened = app.Window(store)
        else:
            opened = WINDOWS[name](window)
        opened.show()
        QApplication.processEvents()
    finally:
        QApplication.instance().removeEventFilter(watcher)
    assert opened.isVisible() and not watcher.loose
    opened.close()


def test_listening_opens_after_the_book_is_drawn(window, monkeypatch):  # noqa: F811
    drawn, opened = [], []
    monkeypatch.setattr(ChapterEditor, "find_by_listening", lambda _: opened.append(list(drawn)))
    editor = TagEditor([book()], window, start="listen")

    class Drawn(QObject):
        def eventFilter(self, _, event):
            if event.type() == QEvent.Paint:
                drawn.append(True)
            return False
    watcher = Drawn()
    editor.installEventFilter(watcher)
    QApplication.processEvents()
    assert not opened
    editor.show()
    for _ in range(5):
        QApplication.processEvents()
    assert len(opened) == 1 and opened[0]
    editor.repaint()
    QApplication.processEvents()
    assert len(opened) == 1
    editor.close()


def test_a_window_is_hidden_until_it_is_drawn(window):  # noqa: F811
    told, dialog = [], QDialog()
    drawn = []
    hides = curtain.Curtain(lambda handle, hidden: told.append((handle, hidden, bool(drawn))), None)

    class Drawn(QObject):
        def eventFilter(self, _, event):
            if event.type() == QEvent.Paint:
                drawn.append(True)
            return False
    watcher = Drawn()
    hides.add(dialog)
    dialog.installEventFilter(watcher)
    for _ in range(2):          # also the next time
        told.clear()
        drawn.clear()
        dialog.show()
        handle = int(dialog.winId())
        assert told == [(handle, True, False)]
        wait(lambda: len(told) > 1, 5)
        assert told[1:] == [(handle, False, True)] and not hides.hidden
        dialog.hide()
    told.clear()
    dialog.show()
    dialog.hide()               # before it is drawn
    assert [hidden for _, hidden, _ in told] == [True, False]


def test_a_window_that_grows_is_hidden_until_it_is_drawn_in_that_size(window):  # noqa: F811
    told, dialog = [], QDialog()
    dialog.resize(300, 200)
    hides = curtain.Curtain(lambda _, hidden: told.append((hidden, dialog.width())), lambda _: (600, 400))
    hides.add(dialog)
    dialog.show()
    dialog.repaint()
    assert told == [(True, 300)] and hides.hidden
    dialog.resize(600, 400)
    wait(lambda: len(told) > 1, 5)
    assert told[1:] == [(False, 600)]
    dialog.close()


def test_a_window_never_stays_hidden(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(curtain, "LONGEST", 20)
    told, dialog = [], QDialog()
    hides = curtain.Curtain(lambda _, hidden: told.append(hidden), None)
    hides.add(dialog)
    dialog.setUpdatesEnabled(False)     # as if it is not drawn
    dialog.show()
    wait(lambda: len(told) == 2, 5)
    assert told == [True, False]
    dialog.close()


def test_the_style_does_that_for_every_window():
    style = Rounded()
    given = []
    style.curtain.add = given.append
    dialog, part = QDialog(), QWidget()
    style.polish(dialog)
    style.polish(part)
    assert given == [dialog]


def test_the_window_for_listening_opens_in_its_final_size(window, tmp_path, monkeypatch):  # noqa: F811
    """On Wayland, the desktop can confirm the first size after the window has another one, and then it stays squashed."""
    monkeypatch.setattr(graphics, "cards", list)
    monkeypatch.setattr(listen_dialog, "folder", tmp_path / "speech")
    dialog, sizes = ListenDialog(book(), None), []

    class Sizes(QObject):
        def eventFilter(self, _, event):
            if event.type() == QEvent.Resize:
                sizes.append(event.size().toTuple())
            return False
    watcher = Sizes()
    dialog.installEventFilter(watcher)
    dialog.show()
    for _ in range(5):
        QApplication.processEvents()
    assert len(sizes) == 1 and sizes[0] == dialog.layout().totalSizeHint().toTuple()
    dialog.more.click()
    for _ in range(5):
        QApplication.processEvents()
    assert len(sizes) == 2 and sizes[1][1] > sizes[0][1]        # once, and not with every row
    dialog.windowHandle().resize(sizes[0][0], sizes[0][1])      # the desktop insists on the size from before
    wait(lambda: dialog.size().toTuple() == sizes[1], 5)
    dialog.close()
