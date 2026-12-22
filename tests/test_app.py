"""Uses the real window, without a screen."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication

from test_engine import TOOLS, cover, digest, m4b  # noqa: F401  (fixtures)
import app
import engine
from engine import OpusSettings


@pytest.fixture
def window(tmp_path):
    qt = QApplication.instance() or QApplication([])
    window = app.Window(QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat))
    window.show()
    yield window
    window.closing.set()
    window.stop.set()
    wait(lambda: not window.running)
    window.deleteLater()
    qt.processEvents()


def wait(ready, seconds=60):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "took too long"
        QApplication.processEvents()
        time.sleep(0.01)


def drop(window, *paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    window.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
    wait(lambda: not window.reading)


def test_drop_a_folder_and_convert(window, m4b):
    before = digest(m4b)
    folder = m4b.parent
    drop(window, folder)
    assert [r.book.path for r in window.rows] == [m4b]
    assert window.output.text() == str(folder / "Converted")
    assert window.table.item(0, 2).text() == "Spice and Wolf"
    assert "J. Michael Tatum" in window.details.text() and not window.cover.pixmap().isNull()

    window.start_button.click()
    wait(lambda: not window.running)
    assert window.rows[0].status == "Done", window.rows[0].detail
    assert engine.read_book(folder / "Converted" / m4b.name, TOOLS).codec == "opus"
    assert digest(m4b) == before

    drop(window, folder)    # neither the same book nor the converted one is added
    assert len(window.rows) == 1
    window.start_button.click()
    assert window.rows[0].status == "Already converted" and not window.running


def test_stop(window, m4b):
    drop(window, m4b)
    window.start_button.click()
    window.start_button.click()
    wait(lambda: not window.running)
    assert window.rows[0].status == "Stopped"
    assert not list((m4b.parent / "Converted").glob("*")) and window.start_button.isEnabled()


def test_output_in_the_folder_of_the_original(window, m4b):
    before = digest(m4b)
    drop(window, m4b)
    window.output.setText(str(m4b.parent))
    window.replace.setChecked(True)
    window.start_button.click()
    assert window.rows[0].status == "Not converted" and digest(m4b) == before


def test_settings_window_gives_back_what_it_was_given(window):
    settings = OpusSettings("opus", "voip", 12000, 48, "constrained", 5, 40, 5, True, True)
    assert app.OpusDialog(settings, True).settings() == settings
    assert app.OpusDialog(OpusSettings(), True).settings() == OpusSettings()


def test_without_ffmpeg(window, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    window._find_ffmpeg()
    assert not window.warning_bar.isHidden() and not window.add_files.isEnabled()
