"""The speech models: which ones there are, which one is used, and the window for them."""

import threading

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from converter.audio import graphics, heard_right, room, speech
from converter.audio.engine import Book, Cancelled
from converter.books.languages import LANGUAGES
from converter.window import listen_dialog, models_window
from converter.window.models_window import ModelsWindow
from test_app import wait, window  # noqa: F401
from test_listening import downloaded, listener  # noqa: F401

MODELS = {model.key: model for model in speech.MODELS}
SMALL, MEDIUM, TURBO = MODELS["small-q5_1"], MODELS["medium-q5_0"], MODELS["large-v3-turbo-q5_0"]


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
    assert speech.recommended() is speech.recommended(built_in) is SMALL
    assert speech.recommended(graphics.CUDA) is speech.recommended(graphics.CUDA, 8 << 30) is TURBO
    assert speech.recommended(graphics.CUDA, 1 << 30) is SMALL


def test_the_model_that_is_used(shelf, monkeypatch):
    kept = {}
    monkeypatch.setattr(listen_dialog, "_saved", lambda name, usual="": kept.get(name, usual))
    assert listen_dialog.chosen_model(shelf) is None
    put(shelf, MEDIUM.file_name, TURBO.file_name)
    assert listen_dialog.chosen_model(shelf) is TURBO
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
    assert models.model is SMALL and models.keys == list(MODELS)
    assert [row.model.key for row in models.rows if row.star.isVisibleTo(row)] == [SMALL.key]
    assert models.about.text().startswith("Recommended") and models.use.text() == "Download 363 MB"
    assert models.remove.isHidden() and models.total.text().startswith("No models yet.")
    QTest.keyClick(models.rows[2], Qt.Key_Down)
    assert models.model is MEDIUM and models.name.text() == "Whisper Medium" and models.star.isHidden()
    pick(models, TURBO.key)
    assert "large-v2" in models.source.text() and models.stated.isVisible()
    assert "7 of 100" not in models.rows[2].wrong.value.text()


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

    def get(shelf, model, stopped, progress, card):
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

    def get(shelf, model, stopped, *_):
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
    assert "Large turbo" in listener.local_model.currentText()
    wait(lambda: listener.rooms.get(graphics.CUDA))
    assert "Small" in listener.local_model.currentText()


def test_which_books_are_english(listener, tmp_path):  # noqa: F811
    from converter.window.listen_books import ListenToBooks
    dutch, english = Book(tmp_path / "a.wav", duration=100), Book(tmp_path / "b.wav", duration=100)
    dutch.track_language, english.track_language = "nld", "eng"
    dialog = ListenToBooks([dutch, english], None)
    assert dialog.languages() == ["nl", "en"]
    dialog.language.setCurrentIndex(dialog.language.findData("nl"))
    assert dialog.languages() == ["nl"]


def test_a_guess_follows_what_was_measured(listener):  # noqa: F811
    before = listener.speed(MEDIUM)[0].each
    listen_dialog._save("pace_small-q5_1", "1 0.5")
    usual, slow, measured = listener.speed(MEDIUM)
    assert usual.each == pytest.approx(1.5) != before and slow.each == pytest.approx(3) and not measured
    listener.show_cards([graphics.CUDA])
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

    def get(shelf, model, stopped, progress, card):
        got.append((model, card))
        program = shelf.folder / ("program-gpu" if card else "program") / "whisper-cli.exe"
        program.parent.mkdir(parents=True)
        program.write_text("program")
    monkeypatch.setattr(speech.Shelf, "get", get)
    dialog = ModelsWindow(listener)
    dialog.show()
    card, processor = dialog.programs
    assert card.choice.text() == "CUDA" and "NVIDIA" in card.about.text() and processor.choice.text() == "Processor"
    assert card.choice.isChecked() and card.state.text() == "671 MB" and card.button.text() == "Download"
    processor.button.click()
    wait(lambda: not dialog.work.busy)
    assert got == [(None, None)] and processor.state.text().startswith("✓ Downloaded") and processor.button.text() == "Delete"
    assert listener.card is graphics.CUDA           # a download chooses nothing
    processor.choice.click()
    assert listener.card is None and dialog.model.key == TURBO.key
    processor.button.click()
    assert processor.button.text() == "Download" and not dialog.shelf.program()
    dialog.done(0)


def test_the_rest_of_a_model_from_an_earlier_version(models):
    downloaded(models.listener, SMALL.key)
    models.event(QEvent(QEvent.WindowActivate))
    assert models.rest.isVisible() and models.rest.text() == "Download the English version, 181 MB"
    put(models.shelf, SMALL.english_name)
    models.refresh()
    assert models.rest.isHidden()


def test_names_of_cards_are_only_there_to_tell_them_apart(listener, monkeypatch):  # noqa: F811
    first, second = graphics.Card("vulkan", "Radeon", 1), graphics.Card("vulkan", "Intel", 0, True)
    monkeypatch.setattr(graphics, "cuda_problem", lambda: "")
    monkeypatch.setattr(graphics, "vulkan_problem", lambda: "")
    for cards, names in (([graphics.CUDA, first], ["CUDA", "Vulkan", "Processor"]),
                         ([first, second], ["Vulkan, Radeon", "Vulkan, Intel", "Processor"])):
        listener.show_cards(cards)
        dialog = ModelsWindow(listener)
        assert [program.choice.text() for program in dialog.programs] == names
        assert all(program.about.text() for program in dialog.programs)
        dialog.done(0)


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
        monkeypatch.setattr(graphics, "nvidia", lambda: ("Card", generation, version))
        assert said in graphics.cuda_problem() and bool(said) == bool(graphics.cuda_problem())
    monkeypatch.setattr(graphics, "nvidia", lambda: None)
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
