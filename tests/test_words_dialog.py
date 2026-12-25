"""The window with the words that announce a chapter, and the file that keeps the changes."""

import json

import pytest

from converter.audio import chapter_words, listening
from converter.window import words_dialog
from converter.window.words_dialog import WordsDialog
from test_app import window  # noqa: F401


@pytest.fixture
def file(tmp_path, window):  # noqa: F811
    path = tmp_path / "words" / "chapter words.json"
    assert chapter_words.load(path) == ""
    yield path
    chapter_words.load(tmp_path / "nothing.json")


def test_changing_a_word_and_going_back(file):
    dialog = WordsDialog({}, "de")
    assert dialog.language.currentText() == "German" and not dialog.reset.isEnabled()
    dialog.lines["chapter"].edit.setText("Kapitel, Abschnitt")
    dialog.accept()
    assert json.loads(file.read_text(encoding="utf-8")) == {"de": {"words": {"chapter": "Kapitel, Abschnitt"}}}
    assert listening.heading("Dritter Abschnitt. Es war").name == "Abschnitt 3"
    dialog = WordsDialog({}, "de")
    assert dialog.reset.isEnabled() and not dialog.lines["chapter"].back.isHidden()
    dialog.start_again()
    dialog.accept()
    assert json.loads(file.read_text(encoding="utf-8")) == {} and not listening.heading("Dritter Abschnitt. Es war")


def test_trying_it_before_saving(file):
    dialog = WordsDialog({}, "de")
    dialog.sentence.setText("Drittes Kapitel. Der Hafen.")
    assert dialog.found.text() == "This is Kapitel 3, with the title “Der Hafen”."
    dialog.sentence.setText("Drittes Kapitel. Der Weg nach Hause")
    assert "“Der Weg nach Hause”" in dialog.found.text()
    dialog.sentence.setText("Drittes Stück")
    assert "does not begin" in dialog.found.text()
    dialog.lines["chapter"].edit.setText("Stück")
    assert dialog.found.text() == "This is Stück 3."
    dialog.reject()
    assert not file.exists() and not listening.heading("Drittes Stück.")


def test_a_language_of_the_user(file, monkeypatch):
    monkeypatch.setattr(words_dialog.QInputDialog, "getItem", lambda *_: ("Croatian", True))
    told = []
    monkeypatch.setattr(words_dialog.MessageBox, "warning", lambda *said: told.append(said[-1]))
    dialog = WordsDialog({"hr": "Croatian", "de": "German"}, "de")
    dialog.add_language()
    assert dialog.language.currentText() == "Croatian" and dialog.reset.text() == "Remove this language"
    dialog.accept()
    assert "needs a word" in told[0]
    dialog.lines["chapter"].edit.setText("Poglavlje")
    dialog.numbers.item(0, 0).setText("jedan")
    dialog.numbers.item(2, 1).setText("treće")
    dialog.accept()
    assert [listening.heading(text).number for text in ("Poglavlje 12. Bio", "Poglavlje jedan. Bio", "Treće poglavlje. Bio")] == [12, 1, 3]
    assert chapter_words.load(file) == "" and listening.heading("Poglavlje jedan. Bio")
    dialog = WordsDialog({}, "hr")
    dialog.start_again()
    dialog.accept()
    assert "hr" not in chapter_words.languages() and not listening.heading("Poglavlje 12. Bio")


def test_changes_stay_when_another_language_is_shown(file):
    dialog = WordsDialog({}, "de")
    dialog.lines["chapter"].edit.setText("Stück")
    dialog.language.setCurrentIndex(dialog.language.findData("nl"))
    assert dialog.lines["chapter"].text() == "Hoofdstuk"
    dialog.language.setCurrentIndex(dialog.language.findData("de"))
    assert dialog.lines["chapter"].text() == "Stück"


@pytest.mark.parametrize("text, left", [("{", 0), ("[]", 0), ('{"de": 3, "nl": {"words": {"chapter": "Stuk"}}}', 1),
                                        ('{"xx": {"name": "Unknown"}}', 0), ('{"de": {"order": "somewhere"}}', 0)])
def test_a_broken_file_stops_nothing(file, text, left):
    file.parent.mkdir()
    file.write_text(text, encoding="utf-8")
    assert str(file) in chapter_words.load(file) and len(chapter_words.changes) == left
    assert listening.heading("Kapitel drei. Es war").number == 3


def test_opening_every_language_changes_nothing(file):
    dialog = WordsDialog({}, "en")
    for row in range(dialog.language.count()):
        dialog.language.setCurrentIndex(row)
        assert not dialog.reset.isEnabled(), dialog.language.currentText()
    dialog.accept()
    assert not chapter_words.changes
