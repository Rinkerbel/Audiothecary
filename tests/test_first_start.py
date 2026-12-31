"""The welcome page of the first start, which can set up listening."""

import contextlib
import time
import wave
from pathlib import Path

import pytest
from PySide6.QtCore import QLocale, QSettings
from PySide6.QtWidgets import QApplication

from converter.audio import graphics, pauses, room, speech, speed
from converter.audio.engine import Book, Cancelled, find_tools
from converter.books import data_folder, settings
from converter.window import app, first_start

TOOLS = find_tools()


def put(folder, files):
    for name, data in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "user").mkdir()
    return tmp_path / "user"


@pytest.mark.parametrize("writable", [True, False])
def test_only_the_first_start(folder, monkeypatch, writable):
    """The settings have another name where the app may not write next to itself."""
    monkeypatch.delenv("AUDIOTHECARY_DATA", raising=False)
    monkeypatch.delenv("VOICE_CONVERTER_DATA", raising=False)
    place, user = folder / "app", folder / "user/other.ini"
    place.mkdir()
    if not writable:
        (place / data_folder.NAME).touch()            # a file, so there can be no such folder
    store, _ = app.open_store(place, QSettings(str(user), QSettings.IniFormat))
    assert (Path(store.fileName()) == user) != writable
    assert data_folder.is_new(store.fileName())
    store.setValue("x", 1)
    store.sync()
    assert not data_folder.is_new(store.fileName())


def test_not_with_a_folder_that_a_script_chose(folder, monkeypatch):
    monkeypatch.setenv("AUDIOTHECARY_DATA", str(folder))
    assert not data_folder.is_new(folder / "settings.ini")


CARD = graphics.Card("vulkan", "NVIDIA GeForce RTX 4090")


@pytest.fixture
def setup(folder, monkeypatch):
    """Makes the window, for a computer with these cards. Nothing is really downloaded."""
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "store", None)        # the window sets it
    monkeypatch.setattr(room, "card_memory", lambda card: room.Room(24 * room.GB))
    monkeypatch.setattr(speech.Shelf, "can_download", lambda *_: True)
    # Not one that is installed on this computer.
    monkeypatch.setattr(speech.Shelf, "program", lambda shelf, card=None, name=speech.WHISPER: "x" if (
        shelf.folder / f"program {card and card.kind}").exists() else "")

    def get(shelf, model, stopped, progress, card):
        put(shelf.folder, {model.file_name: b"model", f"program {card and card.kind}": b""})
        progress(1)
    monkeypatch.setattr(speech.Shelf, "get", get)
    monkeypatch.setattr(speech, "try_program", lambda *_: "")
    monkeypatch.setattr(speed, "sample_book", lambda *_: contextlib.nullcontext(Book(Path("sample.wav"), duration=66)))
    monkeypatch.setattr(speed, "test", lambda *_: speed.Speed(1, 2))
    made = []

    def make(*cards, listening=True):
        monkeypatch.setattr(graphics, "cards", lambda: list(cards))
        window = first_start.FirstStart(QSettings(str(folder / "settings.ini"), QSettings.IniFormat), "x", TOOLS)
        window.listen.setChecked(listening)
        made.append(window)
        window.show()
        until(lambda: not window.looking.busy)
        return window
    yield make
    for window in made:
        window.stop.set()
        until(lambda: not window.work.busy)
        window.deleteLater()


def until(ready):
    end = time.monotonic() + 20
    while not ready():
        assert time.monotonic() < end
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.mark.parametrize("cards, language, name, saved", [
    ((CARD,), "en_US", "Large", "pace_vulkan_nvidia-geforce-rtx-4090_large-v3-turbo-q5_0"),
    ((), "nl_NL", "Parakeet", "pace_parakeet-tdt-0.6b-v3-q4_k"), ((), "ja_JP", "Small", "pace_small-q5_1")])
def test_the_recommended_model(setup, monkeypatch, cards, language, name, saved):
    """Parakeet does not know every language, so that of the computer counts as long as there are no books."""
    monkeypatch.setattr(first_start.QLocale, "system", lambda: QLocale(language))
    window = setup(*cards)
    assert name in window.about.text() and window.go.text().startswith("Download ") and window.go.text()[9:] in window.about.text()
    assert not window.shelf.model(window.model)         # nothing before the click
    window.go.click()
    until(lambda: not window.work.busy)
    assert window.shelf.model(window.model) and speed.Speed.of(window.store.value(f"Speech/{saved}")) == speed.Speed(1, 2)
    assert window.about.text() == "This is set up."
    assert "takes about" in window.note.text() and window.go.text() == "Start" and not window.result()
    window.go.click()
    assert window.result()


def test_nothing_is_downloaded_unless_it_is_ticked(setup):
    window = setup(listening=False)
    window.go.click()
    assert window.result() and not window.shelf.folder.exists()


def test_a_card_that_does_not_work(setup, monkeypatch):
    monkeypatch.setattr(speech, "try_program", lambda shelf, card, tools: "It stopped." if card else "")
    window = setup(CARD)
    large = window.model
    window.go.click()
    until(lambda: not window.work.busy)
    assert "It stopped." in window.note.text() and not window.shelf.model(large)
    assert window.card is None and window.model != large and window.go.text().startswith("Download ")
    assert window.store.value("Speech/runs_on") == "Processor"
    window.go.click()
    until(lambda: not window.work.busy)
    assert "works on the processor" in window.note.text()


def test_skip_before_the_download(setup):
    window = setup(listening=False)
    assert not window.skip.isVisible()                  # Start does the same then
    window.listen.setChecked(True)
    window.skip.click()
    assert window.result() and not window.shelf.folder.exists()


@pytest.mark.parametrize("how", ["skip", "close"])
def test_skip_during_the_download(setup, monkeypatch, how):
    def get(shelf, model, stopped, progress, card):
        while not stopped():
            time.sleep(0.005)
        raise Cancelled()
    monkeypatch.setattr(speech.Shelf, "get", get)
    window = setup()
    window.go.click()
    window.skip.click() if how == "skip" else window.close()
    # The main window can download the same files, so it has to wait.
    assert window.work.busy and window.isVisible() and not window.result() and not window.skip.isEnabled()
    until(lambda: not window.work.busy)
    assert window.result() and not window.isVisible()


def test_a_test_that_fails_keeps_the_model(setup, monkeypatch):
    def fails(*_):
        raise speech.SpeechFailed("No internet.")
    monkeypatch.setattr(speed, "sample_book", fails)
    window = setup()
    window.go.click()
    until(lambda: not window.work.busy)
    assert "works" in window.note.text() and "No internet." in window.note.text() and window.shelf.model(window.model)


def test_with_models_there_is_nothing_to_download(setup, folder):
    put(folder / "speech", {"ggml-small-q5_1.bin": b"model", "program None": b""})
    window = setup(listening=False)
    assert window.listen.isChecked() and not window.listen.isEnabled()
    assert window.go.text() == "Start" and not window.skip.isVisible()
    window.go.click()
    assert window.result()


def test_it_is_above_the_main_window(setup, folder, monkeypatch):
    checked = []
    monkeypatch.setattr(app.Window, "check_sources", lambda *_: checked.append(1))
    window = app.Window(QSettings(str(folder / "settings.ini"), QSettings.IniFormat))
    window.show()
    first = app.welcome(window)
    assert first.parent() is window and window.isVisible() and QApplication.activeModalWidget() is first and not checked
    first.said.append("It is quick.")
    until(lambda: not first.looking.busy)
    first.go.click()
    assert not first.isVisible() and window.isVisible() and QApplication.activeModalWidget() is None
    assert checked and "It is quick." in window.log.toPlainText()
    window.close()


def test_the_sound_for_the_test(tmp_path, monkeypatch):
    def fetch(download, target, stopped):
        with wave.open(str(target), "wb") as file:
            file.setparams((1, 2, 16000, 0, "NONE", ""))
            file.writeframes(bytes(range(256)) * 1250)       # 10 seconds
    monkeypatch.setattr(speech, "fetch", fetch)
    shelf = speech.Shelf(tmp_path)
    with speed.sample_book(shelf) as book:
        sound = pauses.sound(book, 15, 25, TOOLS, 16000)
        assert book.duration == 60 and len(sound) == 160000
    assert not list(tmp_path.iterdir())
