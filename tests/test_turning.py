"""The icon of a book that is worked on turns, and only takes time while somebody can see it."""

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.window import frames
from converter.window.frames import Turning
from test_app import wait, window     # noqa: F401  (a fixture)
from test_engine import cover         # noqa: F401  (a fixture)
from test_series_view import make


@pytest.fixture(params=["table", "series"])
def busy(request, window, monkeypatch):  # noqa: F811
    """A window with three books, of which the first two are converted, one of them selected."""
    monkeypatch.setattr(frames, "is_calm", lambda: False)
    monkeypatch.setattr("converter.window.look.is_calm", lambda: False)
    window.resize(1400, 900)     # the letters are wide without a screen, so the buttons need room
    window.model.add(make("A", status="Converting, 10%"), make("B", status="Checking"), make("C", status="Waiting"))
    window._refresh()
    if request.param == "series":
        window.as_series.click()
    window.table.selectRow(0)
    window.view = window.table if request.param == "table" else window.series
    QApplication.processEvents()
    return window


def picture(window):  # noqa: F811
    return window.view.viewport().grab().toImage()


def test_it_turns_without_painting_the_rows(busy, monkeypatch):
    turning, view = busy.table.turning, busy.view.viewport()
    wait(lambda: len(turning.places.get(view, ())) == 2)
    assert turning.frames.isActive() and busy.width() == 1400
    monkeypatch.setattr(Turning, "angle", classmethod(lambda _: 0))
    whole, seen, painted = picture(busy), [], []
    paint = turning.draw
    turning.draw = lambda *given: (seen.append(given[3]), paint(*given))
    monkeypatch.setattr("converter.window.look.paint_status", lambda *_: painted.append(1))
    monkeypatch.setattr(Turning, "angle", classmethod(lambda _: 90))
    seen.clear()
    QTest.qWait(150)            # the view can still arrange itself
    painted.clear()
    seen.clear()
    wait(lambda: len(seen) >= 6)
    assert not painted and set(seen) == {90}
    assert picture(busy) != whole


def test_the_small_picture_is_the_same_as_the_whole_one(busy, monkeypatch):
    """Such as the colour behind it, which is another one in a selected row."""
    monkeypatch.setattr(Turning, "angle", classmethod(lambda _: 40))
    busy.view.viewport().update()
    turning, view = busy.table.turning, busy.view.viewport()
    wait(lambda: len(turning.places.get(view, ())) == 2)
    whole = view.grab().toImage()
    QTest.qWait(60)
    shown = busy.backingStore().paintDevice() if busy.backingStore() else None
    if shown is None:
        pytest.skip("There is nothing to compare with")
    sharp, corner = whole.devicePixelRatio(), view.mapTo(busy, view.rect().topLeft())
    for rect, _, _ in turning.places[view].values():
        for x in range(rect.toAlignedRect().left(), rect.toAlignedRect().right()):
            for y in range(rect.toAlignedRect().top(), rect.toAlignedRect().bottom()):
                one = whole.pixelColor(int(x * sharp), int(y * sharp))
                other = shown.pixelColor(int((x + corner.x()) * sharp), int((y + corner.y()) * sharp))
                assert max(abs(a - b) for a, b in zip(one.getRgb(), other.getRgb())) <= 2, (x, y)


def test_the_timer_stops(busy):
    turning, view = busy.table.turning, busy.view.viewport()
    wait(turning.frames.isActive)
    busy.hide()
    wait(lambda: not turning.frames.isActive())
    busy.show()
    wait(turning.frames.isActive)
    for row, status in zip(busy.rows, ("Done", "Failed")):
        row.status = status
    busy.model.dataChanged.emit(busy.model.index(0, 0), busy.model.index(2, busy.model.columnCount() - 1))
    wait(lambda: not turning.frames.isActive())
    assert not turning.places.get(view)


def test_scrolling(busy):
    turning, view = busy.table.turning, busy.view.viewport()
    busy.model.add(*[make(f"D{n}", status="Waiting") for n in range(40)])
    wait(lambda: len(turning.places.get(view, ())) == 2 and busy.view.verticalScrollBar().maximum())
    before = set(turning.places[view])
    busy.view.verticalScrollBar().setValue(1)
    QApplication.processEvents()
    assert set(turning.places[view]) != before
    busy.view.verticalScrollBar().setValue(busy.view.verticalScrollBar().maximum())
    wait(lambda: not turning.frames.isActive())


def test_without_animations(busy, monkeypatch):
    turned = picture(busy)
    for name in ("converter.window.frames.is_calm", "converter.window.look.is_calm"):
        monkeypatch.setattr(name, lambda: True)
    QApplication.sendEvent(busy, QEvent(QEvent.WindowStateChange))
    busy.view.viewport().update()
    wait(lambda: not busy.table.turning.frames.isActive())
    assert picture(busy) != turned
