"""Parakeet, the speech model that has a program of its own."""

import io
import stat
import sys
import zipfile

import pytest
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from converter.audio import graphics, heard_right, speech
from converter.audio.listening import Spot
from converter.window import app
from converter.window.models_window import ModelsWindow
from test_app import window  # noqa: F401
from test_listening import TOOLS, fake, listener, needs_scripts, recording  # noqa: F401

PARAKEET = next(model for model in speech.MODELS if model.is_parakeet)
SMALL = next(model for model in speech.MODELS if model.key == speech.USUAL)
SAID = """Processing file: 0.wav
Output written to: 0.wav.txt
Segment 0: [0 -> 841] "Prologue. I"
Tokens [6]:
  [ 0] id= 1758 frame=  3 dur_idx= 2 dur_val= 2 p=0.9941 plog=-0.0059 t0=  24 t1=  40 word_start=true "▁Pro"
  [ 1] id= 5921 frame=  8 dur_idx= 2 dur_val= 2 p=0.9979 plog=-0.0021 t0=  64 t1=  80 word_start=false "logue"
  [ 2] id= 7883 frame= 18 dur_idx= 4 dur_val= 4 p=0.3831 plog=-0.9595 t0= 128 t1= 128 word_start=false "."
  [ 3] id=  380 frame= 69 dur_idx= 4 dur_val= 4 p=0.9978 plog=-0.0022 t0= 552 t1= 584 word_start=true "▁I"
  [ 4] id=  381 frame= 75 dur_idx= 4 dur_val= 4 p=0.9978 plog=-0.0022 t0= 600 t1= 610 word_start=true "▁"
  [ 5] id=  382 frame= 77 dur_idx= 4 dur_val= 4 p=0.9978 plog=-0.0022 t0= 616 t1= 620 word_start=false "7"

Processing file: 1.wav
Segments (0):
"""


def test_the_times_of_the_words():
    assert speech._tokens_of(SAID.encode()) == [[(0.24, 0.4, "Prologue."), (5.52, 5.84, "I"), (6.16, 6.2, "7")], []]


@pytest.fixture
def parakeet(tmp_path, fake, monkeypatch):  # noqa: F811
    """Next to the made-up whisper-cli, a parakeet-cli that hears nothing in the second piece."""
    program = tmp_path / "bin" / "parakeet-cli"
    program.write_text(f"""#!{sys.executable}
import sys
given = sys.argv[1:]
print(given, file=open({str(tmp_path / 'asked')!r}, "a"))
names = [given[n + 1] for n, word in enumerate(given) if word == "-f"]
for name in names:
    open(name + ".txt", "w").write("" if name.endswith("1.wav") else "Prologue. I 7\\n")
sys.stderr.buffer.write({SAID!r}.encode())
""")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    whisper = str(tmp_path / "bin" / "whisper-cli")
    monkeypatch.setattr(speech.shutil, "which", lambda name: str(program) if name == speech.PARAKEET else whisper)
    (fake.folder / PARAKEET.file_name).write_text("model")
    return fake


@needs_scripts
def test_whisper_listens_where_it_hears_nothing(tmp_path, parakeet):
    engine, book = speech.on_this_computer(parakeet, PARAKEET, "en"), recording(tmp_path / "a.wav", [40])
    told = []
    engine.tell_heard = lambda spot, text: told.append((spot.mark, text.strip()))
    one, two = engine.hear(book, [Spot(0, 0), Spot(20, 20)], TOOLS)
    assert one.strip() == "Prologue. I 7" and [word for *_, word in one.words] == ["Prologue.", "I", "7"]
    assert two.strip() == "8 seconds" and told[-1] == (20, "8 seconds")
    first, second = (tmp_path / "asked").read_text().splitlines()
    assert "'-ps'" in first and "'-ng'" in first and "'-l'" not in first and first.count("'-f'") == 2
    assert second.count("'-f'") == 1
    for model in speech.MODELS:
        if not model.is_parakeet:
            parakeet.remove(model)
    assert not speech.on_this_computer(parakeet, PARAKEET, "en").hear(book, [Spot(20, 20), Spot(0, 0)], TOOLS)[1].strip()


@needs_scripts
def test_its_program_is_tried_without_whisper(parakeet):
    parakeet.remove(speech.MODELS[0])
    assert speech.try_program(parakeet, None, TOOLS) == ""


def test_what_is_downloaded(tmp_path, monkeypatch):
    monkeypatch.setattr(speech.sys, "platform", "win32")
    shelf = speech.Shelf(tmp_path)
    names = lambda card=None: [name for _, name in shelf.needed(PARAKEET, card)]        # noqa: E731
    assert names() == ["program.zip", PARAKEET.file_name] and names(graphics.CUDA) == ["program-gpu.zip", PARAKEET.file_name]
    program = tmp_path / "program-gpu" / "Release" / "whisper-cli.exe"
    program.parent.mkdir(parents=True)
    program.write_text("program")
    assert names(graphics.CUDA) == ["parakeet.zip", PARAKEET.file_name] and not shelf.needed(None, graphics.CUDA)
    (tmp_path / PARAKEET.file_name).write_text("model")

    def fetch(download, target, *_):
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as packed:
            for name in ("whisper-cli.exe", "parakeet-cli.exe", "parakeet.dll", "ggml.dll"):
                packed.writestr("Release/" + name, "new")
        target.write_bytes(content.getvalue())
    monkeypatch.setattr(speech, "fetch", fetch)
    monkeypatch.setattr(shelf, "extras", lambda *_: [])
    shelf.get(PARAKEET, card=graphics.CUDA)
    assert sorted(path.name for path in program.parent.iterdir()) == ["parakeet-cli.exe", "parakeet.dll", "whisper-cli.exe"]
    assert program.read_text() == "program" and not names(graphics.CUDA)
    assert shelf.program(graphics.CUDA, speech.PARAKEET)


def test_its_languages():
    assert heard_right.wrong("parakeet", "nl") == 7.5 and heard_right.wrong("parakeet", "ja") is None
    assert heard_right.knows(PARAKEET, "nl") and heard_right.knows(PARAKEET, "") and heard_right.knows(SMALL, "ja")
    assert not heard_right.knows(PARAKEET, "ja") and str(PARAKEET) == "Parakeet v3"


def test_the_window_says_that_it_does_not_know_a_language(listener, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speech.Shelf, "never_complete", False)      # otherwise the window downloads what finds speech
    listener.shelf.folder.mkdir(exist_ok=True)
    (listener.shelf.folder / PARAKEET.file_name).write_text("model")
    listener.where.setCurrentIndex(0)
    listener.choose_model(PARAKEET)
    assert "does not know" not in listener.told()
    listener.language.setCurrentIndex(listener.language.findData("ja"))
    assert "Parakeet v3 does not know the language of this book" in listener.told()
    dialog = ModelsWindow(listener)
    assert dialog.model is PARAKEET and dialog.stated_title.text() == "In general"
    dialog.done(0)


def test_every_row_has_room_for_its_text(listener, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speech.Shelf, "never_complete", False)
    dialog = ModelsWindow(listener)
    dialog.show()
    for row in dialog.rows:
        assert row.height() >= row.sizeHint().height()
    dialog.done(0)


def test_round_buttons_have_the_colours_of_the_app(window):  # noqa: F811
    """Qt gives them others on Windows, and then all of them look chosen in dark mode."""
    try:
        for kind in ("QCheckBox", "QRadioButton"):
            QApplication.setPalette(QPalette(QColor("#0078d4")), kind)
        app.color_boxes()
        for kind in ("QCheckBox", "QRadioButton"):
            assert QApplication.palette(kind).color(QPalette.Base) == QApplication.palette().color(QPalette.Base)
    finally:
        app.color_boxes()
