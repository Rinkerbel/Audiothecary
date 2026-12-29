"""The speech models: which ones there are, which one is used, and the window for them."""

import threading

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from converter.audio import graphics, heard_right, room, speech, speed
from converter.audio.engine import Book, Cancelled
from converter.books.languages import LANGUAGES
from converter.window import listen_dialog, models_window
from converter.window.models_window import ModelsWindow
from converter.window.tiles import Fact, Tiles
from test_app import wait, window  # noqa: F401
from test_engine import TOOLS
from test_listening import downloaded, listener  # noqa: F401

MODELS = {model.key: model for model in speech.MODELS}
SMALL, MEDIUM, TURBO = MODELS["small-q5_1"], MODELS["medium-q5_0"], MODELS["large-v3-turbo-q5_0"]
PARAKEET = MODELS[speech.QUICK]


@pytest.fixture
def shelf(tmp_path):
    (tmp_path / "speech").mkdir()
    return speech.Shelf(tmp_path / "speech")


def put(shelf, *names):
    for name in names:
        (shelf.folder / name).write_text("model")


# ---------------------------------------------------------------- the files

def test_english_books_get_the_model_for_only_english(shelf):
    put(shelf, SMALL.file_name)
    assert shelf.model(SMALL, "en").name == "ggml-small-q5_1.bin"       # as long as the other one is not there
    put(shelf, SMALL.english_name)
    assert shelf.model(SMALL, "en").name == "ggml-small.en-q5_1.bin"
    assert shelf.model(SMALL, "nl") == shelf.model(SMALL, "") == shelf.model(SMALL)
    english, dutch = speech.Local(shelf, SMALL, "en"), speech.Local(shelf, SMALL, "nl")
    assert (english.timed, dutch.timed) == ("small.en", "small") and english.name != dutch.name
    shelf.remove(SMALL)
    assert not list(shelf.folder.iterdir())


def test_what_comes_along_with_a_model(shelf, monkeypatch):
    got = []

    def fetch(download, target, stopped, progress):
        got.append(target.name)
        target.write_text("model")
    monkeypatch.setattr(speech, "fetch", fetch)
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "x")
    shelf.get(SMALL)
    assert got == [SMALL.file_name, SMALL.english_name, speech._SILERO] and not shelf.missing(SMALL)
    # Who has the normal one from an earlier version can go on without the other one, or get it.
    (shelf.folder / SMALL.english_name).unlink()
    assert not shelf.needed(SMALL) and [name for _, name in shelf.extras(SMALL)] == [SMALL.english_name]
    shelf.get(SMALL)
    assert got[3:] == [SMALL.english_name]


def test_windows_gets_every_program_once(shelf, monkeypatch):
    monkeypatch.setattr(speech.sys, "platform", "win32")
    assert [name for _, name in shelf.missing(MEDIUM)] == ["program.zip", MEDIUM.file_name, speech._SILERO]
    assert [name for _, name in shelf.missing(MEDIUM, graphics.CUDA)] == [
        "program-gpu.zip", MEDIUM.file_name, speech._SILERO]
    assert [name for _, name in shelf.missing(None, graphics.CUDA)] == ["program-gpu.zip", speech._SILERO]


def test_what_finds_speech_is_in_every_program(shelf, monkeypatch):
    monkeypatch.setattr(speech.sys, "platform", "win32")
    put(shelf, speech._SILERO)
    assert shelf.speech_finder() is None
    program = shelf.folder / "program-gpu" / "Release" / "whisper-vad-speech-segments.exe"
    program.parent.mkdir(parents=True)
    program.with_name("whisper-cli.exe").write_text("program")
    assert [name for _, name in shelf.extras()] == ["program.zip"]      # one that is not complete
    program.write_text("program")
    assert shelf.speech_finder() == (str(program), shelf.folder / speech._SILERO)


def test_the_uncompressed_model_is_only_there_for_who_has_it(shelf):
    assert shelf.models() == speech.MODELS
    put(shelf, "ggml-large-v3-turbo.bin", "ggml-dutch.bin", "ggml-tiny.en-q5_1.bin")
    former, *own = shelf.models()[len(speech.MODELS):]
    assert former is speech.FORMER[0] and [model.key for model in own] == ["dutch", "tiny.en-q5_1"]
    put(shelf, "ggml-tiny-q5_1.bin")
    assert "tiny.en-q5_1" not in [model.key for model in shelf.models()]


def test_names_of_the_files():
    assert [model.english_name for model in speech.MODELS if model.english] == [
        "ggml-tiny.en-q5_1.bin", "ggml-base.en-q5_1.bin", "ggml-small.en-q5_1.bin"]
    for model in speech.MODELS + speech.FORMER:
        assert all(file.address.endswith("/" + name) for file, name in model.downloads)


# ---------------------------------------------------------------- which one

def test_the_recommended_model():
    built_in = graphics.Card("vulkan", "Intel", built_in=True)
    assert speech.recommended() is speech.recommended(built_in) is speech.recommended(languages=["", "nl"]) is PARAKEET
    assert speech.recommended(languages=["en", "ja"]) is speech.recommended(built_in, languages=["ja"]) is SMALL
    assert speech.recommended(graphics.CUDA) is speech.recommended(graphics.CUDA, 8 << 30) is TURBO
    assert speech.recommended(graphics.CUDA, 1 << 30) is PARAKEET
    assert speech.quicker(TURBO, ["nl"]) is PARAKEET and not speech.quicker(TURBO, ["ja"]) and not speech.quicker(PARAKEET)


def test_parakeet_makes_fewer_mistakes_than_small():
    """That is why it is recommended without a graphics card."""
    for language, wrong in heard_right._PARAKEET.items():
        assert wrong < (heard_right.wrong("small", language, True) or 100), language


def test_the_model_that_is_used(shelf, monkeypatch):
    kept = {}
    monkeypatch.setattr(listen_dialog, "_saved", lambda name, usual="": kept.get(name, usual))
    assert listen_dialog.chosen_model(shelf) is None
    put(shelf, MEDIUM.file_name, TURBO.file_name)
    assert listen_dialog.chosen_model(shelf) is TURBO
    put(shelf, PARAKEET.file_name)
    assert listen_dialog.chosen_model(shelf) is PARAKEET and listen_dialog.chosen_model(shelf, languages=["ja"]) is TURBO
    (shelf.folder / PARAKEET.file_name).unlink()
    put(shelf, SMALL.file_name)
    assert listen_dialog.chosen_model(shelf) is SMALL and listen_dialog.chosen_model(shelf, graphics.CUDA) is TURBO
    kept["model"] = MEDIUM.key
    assert listen_dialog.chosen_model(shelf) is MEDIUM


def test_how_well_they_hear():
    for language in heard_right._WRONG:
        assert any(speech.language_of(code) == language for code in LANGUAGES), language
        known = [heard_right.wrong(model.size, language) for model in speech.MODELS if not model.is_parakeet]
        assert len(known) == 6 and known[0] > known[2] > known[4]
    assert heard_right.wrong("small", "en") == 6.1 and heard_right.wrong("small", "en", True) == 5.3
    assert heard_right.wrong("small", "nl", True) == 16.4 and heard_right.wrong("small", "la") is None
    assert heard_right.wrong("", "en") is None
    assert heard_right.wrong("large-v3", "ja") == heard_right.wrong("large-v3-turbo", "ja")


# ---------------------------------------------------------------- the window

@pytest.fixture
def models(listener, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "x")
    monkeypatch.setattr(speech.Local, "hear", lambda *_: [])
    monkeypatch.setattr(speech.Shelf, "never_complete", False)
    listener.tools = None               # no test of the speed
    dialog = ModelsWindow(listener)
    dialog.show()
    yield dialog
    dialog.work.stop()
    if dialog.isVisible():
        dialog.done(0)


def pick(dialog, key):
    dialog.rows[dialog.keys.index(key)].click()


def test_the_window_with_the_models(models):
    assert models.model is PARAKEET and models.keys == list(MODELS)
    assert [row.model.key for row in models.rows if row.star.isVisibleTo(row)] == [PARAKEET.key]
    assert models.about.text().startswith("Recommended") and models.use.text() == "Download 397 MB"
    pick(models, SMALL.key)
    assert models.use.text() == "Download 363 MB"
    assert models.remove.isHidden() and models.total.text().startswith("No models yet.")
    QTest.keyClick(models.rows[2], Qt.Key_Down)
    assert models.model is MEDIUM and models.name.text() == "Whisper Medium" and models.star.isHidden()
    pick(models, TURBO.key)
    assert "large-v2" in models.remark.text() and models.stated.isVisible()
    assert "7 of 100" not in models.rows[2].wrong.value.text()


def places(models):
    """Where everything is, by its name."""
    parts = {name: getattr(models, name) for name in "here stated languages source remark".split()}
    parts.update((row.model.key, row) for row in models.rows)
    parts.update((f"tile {number}", tile) for number, tile in enumerate(models.stated.tiles))
    return {"window": models.size(), **{name: (part.mapTo(models, part.rect().topLeft()), part.size()) for name, part in parts.items()}}


def test_nothing_moves_after_it_opens(listener, monkeypatch):  # noqa: F811
    """The size of the memory is found out in the background, which takes a moment on a busy computer."""
    wait(lambda: not listener.looking.busy)
    listener.rooms.clear()
    dialog = ModelsWindow(listener)
    dialog.show()
    opened = places(dialog)
    QTest.qWait(1)
    assert places(dialog) == opened
    bars = [tile.bar.isVisible() for tile in dialog.here.tiles]
    listener.rooms[None] = room.Room(32 * room.GB, 20 * room.GB)
    listener.refreshed.emit()
    QTest.qWait(1)
    assert [tile.bar.isVisible() for tile in dialog.here.tiles] != bars and places(dialog) == opened
    dialog.done(0)


def test_nothing_moves_from_one_model_to_the_next(models):
    downloaded(models.listener, SMALL.key)          # only this one has a link for a test
    models.listener.choose_model(SMALL)
    seen = []
    for row in models.rows:
        row.click()
        QTest.qWait(1)
        seen.append(places(models))
        assert seen[-1] == seen[0], row.model
    models.work.start(lambda stopped, _: stopped.wait(30), lambda *_: None)
    models.show_model()
    models._tell("Testing")
    QTest.qWait(1)
    assert models.bar.isVisible() and models.note.isVisible() and places(models) == seen[-1]


@pytest.mark.parametrize("pixels", [10, 24])
def test_texts_do_not_overlap_with_a_wide_font(request, pixels):
    font = QApplication.font()
    before = QFont(font)
    font.setPixelSize(pixels)
    QApplication.setFont(font)
    try:
        dialog = request.getfixturevalue("models")
        QTest.qWait(1)
        assert dialog.width() >= 980
        for row in dialog.rows:
            assert row.width() >= row.minimumSizeHint().width()
            assert row.wrong.geometry().right() < row.time.geometry().left()
            assert row.rect().contains(row.time.geometry())
    finally:
        QApplication.setFont(before)


@pytest.mark.parametrize("pixels", [10, 24])
def test_texts_do_not_overlap_with_a_wide_font(request, pixels):
    font = QApplication.font()
    before = QFont(font)
    font.setPixelSize(pixels)
    QApplication.setFont(font)
    try:
        dialog = request.getfixturevalue("models")
        QTest.qWait(1)
        assert dialog.width() >= 980
        for row in dialog.rows:
            assert row.width() >= row.minimumSizeHint().width()
            assert row.wrong.geometry().right() < row.time.geometry().left()
            assert row.rect().contains(row.time.geometry())
    finally:
        QApplication.setFont(before)


def test_languages_are_ranked_down_the_columns(models):
    pick(models, TURBO.key)
    cells = [cell for cell in models.languages.cells if cell[0].isVisible()]
    shares = [int(value.text()) for _, _, value in cells]
    assert len(cells) in (12, 24) and shares == sorted(shares)
    left = [cell[0].x() for cell in cells]
    assert left == sorted(left) and len(set(left)) == 3


@pytest.mark.parametrize("code, language, said", [("nld", "nl", "16 of 100"), ("", "en", "5 of 100"),
                                                  ("eng", "en", "5 of 100"), ("lat", "en", "5 of 100")])
def test_the_numbers_are_for_the_language_of_the_book(listener, code, language, said):  # noqa: F811
    listener.language.setCurrentIndex(max(0, listener.language.findData(speech.language_of(code))))
    dialog = ModelsWindow(listener)
    assert dialog.language == language and dialog.rows[2].wrong.value.text() == said
    bold = [name.text() for name, _, _ in dialog.languages.cells if name.font().bold()]
    assert bold == ["Dutch" if language == "nl" else "English"]


def test_download_use_and_delete(models, monkeypatch):
    listener, folder = models.listener, models.shelf.folder  # noqa: F811

    def get(shelf, model, stopped, progress, card, own=False):
        folder.mkdir(exist_ok=True)
        progress(0.5)
        put(shelf, *(name for _, name in model.downloads))
    monkeypatch.setattr(speech.Shelf, "get", get)
    pick(models, MEDIUM.key)
    models.use.click()
    assert models.close_button.text() == "Stop" and not models.rows[0].isEnabled()
    wait(lambda: not models.work.busy)
    assert models.use.text() == "Use this model" and models.remove.isVisible() and models.total.text().startswith("1 model,")
    assert listener.local_model.currentData() is MEDIUM         # because it is the only one
    pick(models, SMALL.key)
    models.use.click()
    wait(lambda: not models.work.busy)
    assert listener.local_model.currentData() is MEDIUM and listener.local_model.count() == 2
    models.use.click()
    assert not models.isVisible() and listener.local_model.currentData() is SMALL
    again = ModelsWindow(listener)
    assert again.model is SMALL
    monkeypatch.setattr(models_window.MessageBox, "question", lambda *_: QMessageBox.Yes)
    again.remove.click()
    assert not models.shelf.model(SMALL) and listener.local_model.currentData() is MEDIUM
    assert again.use.text().startswith("Download")


def test_stop_and_a_failed_download(models, monkeypatch):
    began, answers = threading.Event(), []

    def get(shelf, model, stopped, *_, **__):
        began.set()
        if answers:
            raise answers.pop()
        while not stopped():
            pass
        raise Cancelled()
    monkeypatch.setattr(speech.Shelf, "get", get)
    models.use.click()
    began.wait(5)
    models.close_button.click()
    assert models.isVisible() and models.note.text() == "Stopped." and models.use.isEnabled()
    answers.append(speech.SpeechFailed("There is not enough space."))
    models.use.click()
    wait(lambda: not models.work.busy)
    assert models.note.text() == "There is not enough space." and models.use.text().startswith("Download")


def test_files_that_change_while_it_is_open(models):
    downloaded(models.listener, "dutch", SMALL.key)
    models.event(QEvent(QEvent.WindowActivate))
    assert models.keys[-1] == "dutch" and models.rows[2].state.text() == "✓ Downloaded"
    pick(models, "dutch")
    assert models.remove.isHidden() and models.languages.isHidden() and models.stated.isHidden()
    assert "yourself" in models.about.text() and models.use.text() == "Use this model"
    (models.shelf.folder / "ggml-dutch.bin").unlink()
    models.event(QEvent(QEvent.WindowActivate))
    assert "dutch" not in models.keys and models.listener.local_model.count() == 1


def test_a_card_with_little_memory(listener, monkeypatch):  # noqa: F811
    monkeypatch.setattr(room, "card_memory", lambda card: room.Room(1 << 30, 1 << 30))
    listener.show_cards([graphics.CUDA])
    assert "Large v3 turbo" in listener.local_model.currentText()
    wait(lambda: listener.rooms.get(graphics.CUDA))
    assert "Parakeet" in listener.local_model.currentText()


def test_which_books_are_english(listener, tmp_path):  # noqa: F811
    from converter.window.listen_books import ListenToBooks
    dutch, english = Book(tmp_path / "a.wav", duration=100), Book(tmp_path / "b.wav", duration=100)
    dutch.track_language, english.track_language = "nld", "eng"
    dialog = ListenToBooks([dutch, english], None)
    assert dialog.languages() == ["nl", "en"]
    dialog.language.setCurrentIndex(dialog.language.findData("nl"))
    assert dialog.languages() == ["nl"]


def test_a_guess_follows_what_was_measured(listener, monkeypatch):  # noqa: F811
    monkeypatch.setattr(speed, "cores", lambda: 4)
    monkeypatch.setattr(speed, "processors", lambda: 4)
    before = listener.speed(MEDIUM)[0].each
    listen_dialog._save("pace_small-q5_1", "1 0.5")
    usual, slow, measured = listener.speed(MEDIUM)
    assert usual.each == pytest.approx(4 / 3) != before and slow.each == pytest.approx(8 / 3) and not measured
    monkeypatch.setattr(speed, "processors", lambda: 8)     # two for each core, which helps the large models more
    assert listener.speed(MEDIUM)[0].each == pytest.approx(4 / 3 / 1.2)
    listener.show_cards([graphics.CUDA])
    monkeypatch.setattr(graphics, "power", lambda card: 85)     # a strong card
    assert listener.speed(TURBO)[0].each < listener.speed(SMALL)[0].each < listener.speed(MEDIUM)[0].each


def test_the_programs(models, monkeypatch):
    """Those for the graphics card and the processor are downloaded, chosen and deleted here."""
    listener, got = models.listener, []  # noqa: F811
    models.done(0)
    monkeypatch.undo()
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(listen_dialog, "folder", models.shelf.folder)
    monkeypatch.setattr(room, "card_memory", lambda card: None)
    monkeypatch.setattr(models_window.MessageBox, "question", lambda *_: QMessageBox.Yes)
    monkeypatch.setattr(graphics, "vulkan_problem", lambda: "")
    listener.show_cards([graphics.CUDA])

    def get(shelf, model, stopped, progress, card, own=False):
        got.append((model, card))
        program = shelf.folder / ("program-gpu" if card else "program") / "whisper-cli.exe"
        program.parent.mkdir(parents=True)
        program.write_text("program")
    monkeypatch.setattr(speech.Shelf, "get", get)
    dialog = ModelsWindow(listener)
    dialog.show()
    card, processor = dialog.programs
    assert card.choice.text() == "CUDA" and card.about.text() == "NVIDIA graphics card and its driver are suitable" and processor.choice.text() == "Processor"
    assert card.choice.isChecked() and card.state.text() == "✓ Suitable, 671 MB" and card.button.text() == "Download"
    processor.button.click()
    wait(lambda: not dialog.work.busy)
    assert got == [(None, None)] and processor.state.text().startswith("✓ Downloaded") and processor.button.text() == "Delete"
    assert listener.card is graphics.CUDA           # a download chooses nothing
    processor.choice.click()
    assert listener.card is None and dialog.model.key == TURBO.key
    processor.button.click()
    assert processor.button.text() == "Download" and not dialog.shelf.program()
    dialog.done(0)


def test_an_installed_program_without_the_card_can_be_replaced(listener, monkeypatch):  # noqa: F811
    """On Linux, the user can have a whisper.cpp that only works with the processor."""
    card, got = graphics.Card("vulkan", "Radeon"), []
    monkeypatch.setattr(speech.sys, "platform", "linux")
    monkeypatch.setattr(speech.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(speech.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(speech, "try_program", lambda _, card, __: "It does not." if card else "")
    monkeypatch.setattr(speech.Shelf, "get", lambda *_, **given: got.append(given))
    monkeypatch.setattr(graphics, "cuda_problem", lambda: "")
    monkeypatch.setattr(graphics, "vulkan_problem", lambda: "")
    downloaded(listener, SMALL.key)
    listener.look_again()
    listener.show_cards([card])
    dialog = ModelsWindow(listener)
    dialog.show()
    wait(lambda: not dialog.trying.busy)
    vulkan, processor = dialog.programs
    assert processor.state.text() == "✓ Works" and processor.button.isHidden()
    assert vulkan.state.text() == "Does not work" and vulkan.button.isVisible() and vulkan.button.text() == "Download"
    vulkan.button.click()
    wait(lambda: not dialog.work.busy)
    assert got == [{"own": True}]
    dialog.done(0)


def test_what_cannot_work_is_no_download(models, monkeypatch):
    listener = models.listener  # noqa: F811
    monkeypatch.setattr(speech.sys, "platform", "win32")
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "")
    monkeypatch.setattr(graphics, "vulkan_problem", lambda: "No card for that.")
    dialog = ModelsWindow(listener)
    vulkan = next(program for program in dialog.programs if program.card and program.card.kind == "vulkan")
    assert vulkan.state.text() == "Cannot work here" and vulkan.about.text() == "No card for that."
    assert vulkan.button.isHidden() and not vulkan.choice.isEnabled()
    dialog.done(0)


def test_the_rest_of_a_model_from_an_earlier_version(models):
    downloaded(models.listener, SMALL.key)
    models.event(QEvent(QEvent.WindowActivate))
    pick(models, SMALL.key)
    assert models.rest.isVisible() and models.rest.text() == "Download the English version, 181 MB"
    put(models.shelf, SMALL.english_name)
    models.refresh()
    assert models.rest.isHidden()


def test_which_card_does_the_work(listener, monkeypatch):  # noqa: F811
    """One line for each kind of program, and a choice only where several cards could do it."""
    first, second = graphics.Card("vulkan", "Radeon", 1), graphics.Card("vulkan", "Intel", 0, True)
    monkeypatch.setattr(graphics, "cuda_problem", lambda: "")
    monkeypatch.setattr(graphics, "vulkan_problem", lambda: "")
    monkeypatch.setattr(listen_dialog, "chosen_card", lambda cards, _: cards[0])
    listener.show_cards([graphics.CUDA, first])
    dialog = ModelsWindow(listener)
    assert not any(program.device.count() for program in dialog.programs)
    dialog.done(0)
    listener.show_cards([graphics.CUDA, first, second])
    dialog = ModelsWindow(listener)
    cuda, vulkan, processor = dialog.programs
    assert [program.choice.text() for program in dialog.programs] == ["CUDA", "Vulkan", "Processor"]
    assert all(program.about.text() for program in dialog.programs) and listener.card is graphics.CUDA
    assert [vulkan.device.itemText(n) for n in range(vulkan.device.count())] == ["Radeon", "Intel"]
    vulkan.device.setCurrentIndex(1)
    vulkan.device.activated.emit(1)         # as a click does
    assert vulkan.choice.isChecked() and listener.card is second and listener.runs_on.currentText() == "Intel (Vulkan)"
    processor.choice.click()
    assert listener.card is None
    vulkan.choice.click()
    assert listener.card is second
    dialog.done(0)
    dialog = ModelsWindow(listener)
    assert dialog.programs[1].card is second
    dialog.done(0)


def test_the_window_keeps_its_size_on_every_card(listener, monkeypatch):  # noqa: F811
    """On the processor, the texts are longer and more models can be without a measurement."""
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "x")
    monkeypatch.setattr(speech.Shelf, "never_complete", False)
    monkeypatch.setattr(speech, "try_program", lambda *_: "")
    monkeypatch.setattr(room, "card_memory", lambda card: room.Room(24 * room.GB, 20 * room.GB))
    listener.book.duration = 36000
    listener.show_cards([graphics.CUDA])
    downloaded(listener, SMALL.key, MEDIUM.key, PARAKEET.key, TURBO.key)
    (listener.shelf.folder / SMALL.english_name).unlink(missing_ok=True)
    listen_dialog._save(listen_dialog.pace_name(TURBO, graphics.CUDA), "1 0.2")
    listener.look_again()
    dialog = ModelsWindow(listener)
    dialog.show()
    QTest.qWait(1)
    seen = {(dialog.width(), dialog.height(), dialog.here.height(), dialog.about.height())}
    for program in reversed(dialog.programs):
        if program.choice.isEnabled():
            program.choice.click()
            for row in dialog.rows:
                row.click()
                QTest.qWait(1)
                seen.add((dialog.width(), dialog.height(), dialog.here.height(), dialog.about.height()))
    assert len(seen) == 1
    dialog.done(0)


def test_the_room_for_facts_is_what_they_need():
    """A tile that needs more than half of the width makes the one beside it narrower, so that its text needs another line."""
    facts = [[Fact("waiting", "Time", "About 10 min", "seldom over 1 h 5 min"), Fact("memory", "Memory", "1 GB")],
             [Fact("waiting", "Time", "1 min"), Fact("memory", "Memory", "1 GB", detail="The processor is busy during that time")]]
    for width in range(360, 640, 4):
        tiles = Tiles()
        tiles.keep_room(facts, width)
        heights = set()
        for some in facts * 2:
            tiles.show_facts(some)
            tiles.setFixedWidth(width)
            tiles.show()
            QTest.qWait(1)
            heights.add(max(tiles.minimumSizeHint().height(), tiles.heightForWidth(width)))
        assert heights == {tiles.grid.rowMinimumHeight(0)}, width
        tiles.close()


def test_the_stars(listener, monkeypatch):  # noqa: F811
    listener.show_cards([graphics.CUDA])
    dialog = ModelsWindow(listener)

    def stars():
        return {row.model.key: row.star.kind for row in dialog.rows if row.star.kind}
    assert stars() == {TURBO.key: "star", PARAKEET.key: "half star"}
    listener.language.setCurrentIndex(listener.language.findData("ja"))
    assert stars() == {TURBO.key: "star"}
    listener.runs_on.setCurrentIndex(1)
    assert stars() == {SMALL.key: "star"}
    pick(dialog, SMALL.key)
    assert "does not know the language" in dialog.about.text()
    dialog.done(0)


def test_the_tile_is_as_high_with_a_link(models):
    tiles, heights = Tiles(), set()
    tiles.resize(500, 200)
    tiles.show()
    for link in ((), ("Test speed", lambda: None)):
        tiles.show_facts([Fact("waiting", "Time", "About 4 min", "seldom over 9 min", "A rough guess", ((0, 0, 1),), link=link)])
        QTest.qWait(1)
        heights.add(tiles.tiles[0].sizeHint().height())
    assert len(heights) == 1


def test_learned_times(models, monkeypatch):
    from converter.window import learned
    card = graphics.Card("vulkan", "NVIDIA GeForce RTX 3050")
    monkeypatch.setattr(graphics, "cards", lambda: [card])
    for name, value in ((listen_dialog.pace_name(SMALL, None), "1 1"), (listen_dialog.pace_name(TURBO, card), "1 0.5"),
                        ("pace_vulkan_" + SMALL.key, "0.4"), ("pace_cuda_old-card_" + SMALL.key, "1 2"),
                        ("pace_reading", "8.0"), ("needs_plain", "1.00 1.20")):
        listen_dialog._save(name, value)
    window = learned.LearnedTimes(models.shelf.models(), models)
    rows = {(one.what, one.where): one.value for one in window.known}
    assert set(rows) == {("Whisper Small", "Processor"), ("Whisper Large v3 turbo", "NVIDIA GeForce RTX 3050 (Vulkan)"),
                         ("Whisper Small", "Graphics card (Vulkan)"), ("Whisper Small", "old card (CUDA)"),
                         ("Finding the pauses", "Processor"), (learned.WORK["plain"], "")}
    assert rows["Whisper Small", "Processor"].endswith("for a book of 10 h") and rows[learned.WORK["plain"], ""] == "From the last 2 books"
    row = next(n for n, one in enumerate(window.known) if one.name == "pace_" + SMALL.key)
    window.table.topLevelItem(row).setSelected(True)
    window.forget.click()
    assert window.table.topLevelItem(row).isHidden() and models.listener._measured(SMALL)       # until it closes
    window.undo()
    assert not window.table.topLevelItem(row).isHidden()
    window.table.topLevelItem(row).setSelected(True)
    window.forget.click()
    window.reject()
    assert window.forgotten and not models.listener._measured(SMALL) and listen_dialog._number("pace_reading") == 8
    monkeypatch.setattr(learned.MessageBox, "question", lambda *_: QMessageBox.Yes)
    window = learned.LearnedTimes(models.shelf.models(), models)
    window.forget_all.click()
    window.reject()
    assert not learned.everything(models.shelf.models())


@pytest.mark.parametrize("problem", [None, speech.SpeechFailed("No connection")])
def test_what_finds_speech_comes_by_itself(listener, monkeypatch, problem):  # noqa: F811
    """For who has models from an earlier version. Nobody hears of it if it does not work."""
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "x")
    monkeypatch.setattr(speech.Local, "hear", lambda *_: [])
    listener.tools, got = None, []

    def fetch(download, target, stopped, progress):
        got.append(target.name)
        if problem:
            raise problem
        target.write_text("model")
    monkeypatch.setattr(speech, "fetch", fetch)
    ModelsWindow(listener).done(0)
    assert not got                      # nothing was downloaded yet, so it comes with the first model
    downloaded(listener, SMALL.key)
    (listener.shelf.folder / speech._SILERO).unlink()
    dialog = ModelsWindow(listener)
    wait(lambda: not dialog.work.busy)
    assert got == [speech._SILERO] and dialog.note.isHidden() and not dialog.shelf.model(SMALL, "en").name.count(".en")
    dialog.done(0)
    if not problem:
        again = ModelsWindow(listener)
        assert not again.work.busy
        again.done(0)


# ---------------------------------------------------------------- whether they work

def test_what_the_driver_says(monkeypatch):
    monkeypatch.setattr(graphics.sys, "platform", "win32")
    monkeypatch.setattr(graphics, "has_nvidia", lambda: True)
    for generation, version, said in (((8, 9), 12000, ""), ((8, 9), 11080, "528.33"), ((5, 0), 12040, ""), ((12, 0), 13000, ""),
                                      ((6, 1), 12020, "551.61"), ((3, 5), 11040, "The Card is too old")):
        monkeypatch.setattr(graphics, "nvidia_cards", lambda: [("Card", generation, version)])
        assert said in graphics.cuda_problem() and bool(said) == bool(graphics.cuda_problem())
    monkeypatch.setattr(graphics, "nvidia_cards", list)
    monkeypatch.setattr(graphics, "vulkan_cards", list)
    assert graphics.cuda_problem() and graphics.cards() == []
    monkeypatch.setattr(graphics, "has_nvidia", lambda: False)
    assert "no NVIDIA card" in graphics.cuda_problem()


@pytest.mark.parametrize("code, messages, card, said", [
    (0, b"whisper_backend_init_gpu: using CUDA0 backend", graphics.CUDA, ""),
    (0, b"loaded CUDA backend\nno GPU found", graphics.CUDA, "does not use the graphics card"),
    (0, b"no GPU found", None, ""), (0xC0000135, b"", None, "Visual C++"), (1, b"error: no", graphics.CUDA, "error: no")])
def test_a_program_is_tried(shelf, monkeypatch, code, messages, card, said):
    commands = []
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "x")
    monkeypatch.setattr(speech, "_execute", lambda command, *_, **__: (commands.append(command), (code, b"", messages))[1])
    assert speech.try_program(shelf, card, None) is None and not commands      # without a model
    put(shelf, SMALL.file_name)
    problem = speech.try_program(shelf, card, None)
    assert said in problem and bool(said) == bool(problem) and ("-ng" in commands[0]) == (card is None)


def test_the_window_says_what_works(listener, monkeypatch):  # noqa: F811
    tried = []
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: "x")
    monkeypatch.setattr(speech.Shelf, "program_size", lambda *_: 5 << 20)
    monkeypatch.setattr(speech.Local, "hear", lambda *_: [])
    monkeypatch.setattr(speech, "try_program", lambda _, card, __: (tried.append(card), "It does not." if card else "")[1])
    monkeypatch.setattr(graphics, "vulkan_problem", lambda: "No card for that.")
    listener.show_cards([graphics.CUDA])
    ModelsWindow(listener).done(0)
    assert not tried                    # nothing to try it with
    downloaded(listener, SMALL.key)
    listener.look_again()
    dialog = ModelsWindow(listener)
    card, vulkan, processor = dialog.programs
    assert processor.state.text() == "Testing…"
    wait(lambda: not dialog.trying.busy)
    assert tried == [graphics.CUDA, None]
    assert card.state.text() == "Does not work, 5 MB" and card.about.text() == "It does not."
    assert processor.state.text() == "✓ Works, 5 MB"
    assert not vulkan.choice.isEnabled() and vulkan.about.text() == "No card for that."
    dialog.done(0)
    again = ModelsWindow(listener)
    assert not again.trying.busy and len(tried) == 2
    again.done(0)


# ---------------------------------------------------------------- the test after a download

@pytest.fixture
def tested(models, monkeypatch):
    """The window with downloads that work at once. Gives what was tested, and what answers for the program."""
    asked, answers = [], {}

    def get(shelf, model, stopped, progress, card, own=False):
        shelf.folder.mkdir(exist_ok=True)
        if model:
            put(shelf, *(name for _, name in model.downloads))
        progress(1)
    monkeypatch.setattr(speech.Shelf, "get", get)
    monkeypatch.setattr(speech, "try_program", lambda _, card, __: answers.get("problem", ""))
    monkeypatch.setattr(speed, "test", lambda engine, *_: (asked.append(engine.model_of), speed.Speed(1, 2))[1])
    models.listener.tools = TOOLS
    models.answers = answers
    return asked


def test_a_download_ends_with_a_test(models, tested, monkeypatch):
    pick(models, SMALL.key)
    models.use.click()
    wait(lambda: not models.work.busy)
    assert tested == [SMALL] and models.listener._measured(SMALL) == speed.Speed(1, 2)
    assert "Measured" in models.listener._time_fact(SMALL).detail and listen_dialog._number("pace_reading")
    assert models.note.isHidden() and models.try_speed.isHidden()
    models.listener.choose_model(SMALL)      # another choice tests nothing
    assert tested == [SMALL]


def test_a_program_is_tested_with_one_model(models, tested):
    downloaded(models.listener, SMALL.key, MEDIUM.key, TURBO.key)
    models.listener.choose_model(MEDIUM)
    models._download(None, models.programs[-1])
    wait(lambda: not models.work.busy)
    assert tested == [MEDIUM] and models.try_speed.text() == "Test speed of 2 models"
    models.try_speed.click()            # the others only if somebody asks for it
    wait(lambda: not models.work.busy)
    assert tested[1:] == [SMALL, TURBO] and models.try_speed.isHidden()


def test_what_was_measured_stays_after_a_stop(models, tested, monkeypatch):
    downloaded(models.listener, SMALL.key, MEDIUM.key)
    models.listener.choose_model(SMALL)

    def test(engine, _, tools, *__):
        while engine.model_of is MEDIUM:
            tools.go_on()
        return speed.Speed(1, 2)
    monkeypatch.setattr(speed, "test", test)
    models.try_speed.click()
    wait(lambda: models.listener._measured(SMALL))
    models.close_button.click()
    assert models.isVisible() and "is kept" in models.note.text() and not models.listener._measured(MEDIUM)


def test_the_test_of_one_model_shows_how_far_it_is(models, tested, monkeypatch):
    downloaded(models.listener, SMALL.key)
    models.listener.choose_model(SMALL)

    def test(engine, _, tools, tell, expected):
        assert expected >= 1
        tell(0.5)
        while True:
            tools.go_on()
    monkeypatch.setattr(speed, "test", test)
    models.try_speed.click()
    wait(lambda: models.bar.value() == 550)
    assert models.bar.maximum() == 1000 and "how quick" in models.note.text() and models.note.isVisible()
    models.close_button.click()


def test_a_test_from_the_time_that_is_a_guess(models, tested, monkeypatch):
    listener = models.listener  # noqa: F811
    downloaded(listener, SMALL.key, MEDIUM.key)
    listener.choose_model(SMALL)
    monkeypatch.setattr(ModelsWindow, "exec", lambda dialog: wait(lambda: not dialog.work.busy))
    fact = listener._time_fact()
    assert fact.detail == "A rough guess" and fact.link[0] == "Test speed"
    listener.about.tiles[0].link.linkActivated.emit("#")
    assert tested == [SMALL] and not listener._time_fact().link


def test_a_program_that_does_not_work(models, tested):
    models.answers["problem"] = "It stopped."
    pick(models, SMALL.key)
    models.use.click()
    wait(lambda: not models.work.busy)
    assert not tested and "does not work on this computer" in models.note.text() and not models.listener._measured(SMALL)
    assert models.shelf.model(SMALL)        # it can be used with something else


def test_what_works_is_not_tried_at_every_start(listener, monkeypatch):  # noqa: F811
    tried, program = [], listener.shelf.folder / "whisper-cli"
    downloaded(listener, SMALL.key)
    listener.look_again()
    program.write_text("program")
    monkeypatch.setattr(speech.Shelf, "program", lambda *_, **__: str(program))
    monkeypatch.setattr(speech, "try_program", lambda _, card, __: (tried.append(card), "")[1])
    for _ in range(2):
        listener.tried.clear()          # as after a new start of the app
        dialog = ModelsWindow(listener)
        wait(lambda: not dialog.trying.busy)
        assert dialog.programs[-1].state.text() == "✓ Works"
        dialog.done(0)
    assert tried == [None]
    program.write_text("a newer program")
    listener.tried.clear()
    dialog = ModelsWindow(listener)
    wait(lambda: not dialog.trying.busy)
    assert len(tried) == 2
    dialog.done(0)


def test_versions():
    assert [str(model) for model in speech.MODELS] == [
        "Whisper Tiny", "Whisper Base", "Whisper Small", "Whisper Medium", "Parakeet v3", "Whisper Large v3 turbo", "Whisper Large v3"]
    assert speech.FORMER[0].title == "Large v3 turbo, not compressed"


# ---------------------------------------------------------------- several graphics cards

def test_two_cards_with_what_each_can_do(listener, monkeypatch):  # noqa: F811
    dedicated, built_in = "NVIDIA GeForce RTX 4060 Laptop GPU", "Intel(R) Iris(R) Xe Graphics"
    monkeypatch.undo()
    monkeypatch.setattr(graphics.sys, "platform", "win32")
    monkeypatch.setattr(graphics, "has_nvidia", lambda: True)
    monkeypatch.setattr(graphics, "nvidia_cards", lambda: [(dedicated, (8, 9), 13000), ("GeForce GT 710", (3, 5), 13000)])
    monkeypatch.setattr(graphics, "vulkan_cards", lambda: [
        graphics.Card("vulkan", dedicated, 1), graphics.Card("vulkan", built_in, 0, True)])
    cards = graphics.cards()
    assert [listen_dialog.card_name(card) for card in cards] == [
        f"{dedicated} (CUDA)", f"{dedicated} (Vulkan)", f"{built_in} (Vulkan)"]
    assert len({listen_dialog.pace_name(SMALL, card) for card in [*cards, None]}) == 4
    monkeypatch.setattr(graphics, "nvidia_cards", lambda: [(dedicated, (8, 9), 13000)] * 2)
    assert [(card.name, card.place) for card in graphics.cuda_cards()] == [(dedicated, 0), (dedicated, 1)]
    assert [card.name for card in graphics.cards()][:2] == [dedicated, dedicated + " #2"]
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    assert speech._options(graphics.cards()[1])["env"]["CUDA_VISIBLE_DEVICES"] == "1"
