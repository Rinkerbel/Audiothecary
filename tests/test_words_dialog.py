"""The window with the words that announce a chapter, and the file that keeps the changes."""

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import chapter_words, listening
from converter.window import word_texts, words_dialog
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
    assert dialog.language.currentText() == "German" and dialog.lines["chapter"].back.isHidden() and dialog.remove.isHidden()
    dialog.lines["chapter"].edit.setText("Kapitel, Abschnitt")
    dialog.accept()
    assert json.loads(file.read_text(encoding="utf-8")) == {"de": {"words": {"chapter": "Kapitel, Abschnitt"}}}
    assert listening.heading("Dritter Abschnitt. Es war").name == "Abschnitt 3"
    dialog = WordsDialog({}, "de")
    assert not dialog.lines["chapter"].back.isHidden() and dialog.lines["part"].back.isHidden()
    dialog.lines["chapter"].back.click()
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
    assert dialog.language.currentText() == "Croatian" and not dialog.remove.isHidden() and dialog.numbers_back.isHidden()
    dialog.accept()
    assert "needs a word" in told[0]
    dialog.lines["chapter"].edit.setText("Poglavlje")
    dialog.numbers.item(0, 0).setText("jedan")
    dialog.numbers.item(2, 1).setText("treće")
    dialog.accept()
    assert [listening.heading(text).number for text in ("Poglavlje 12. Bio", "Poglavlje jedan. Bio", "Treće poglavlje. Bio")] == [12, 1, 3]
    assert chapter_words.load(file) == "" and listening.heading("Poglavlje jedan. Bio")
    dialog = WordsDialog({}, "hr")
    dialog.remove.click()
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
        backs = [dialog.order_back, dialog.numbers_back, *(line.back for line in dialog.lines.values())]
        assert all(back.isHidden() for back in backs), dialog.language.currentText()
    dialog.accept()
    assert not chapter_words.changes


def test_adding_and_removing_a_word(file):
    dialog = WordsDialog({}, "en")
    box = dialog.lines["other"].edit
    dialog.show()
    QTest.keyClicks(box.typing, "Nachspiel")
    QTest.keyClick(box.typing, Qt.Key_Return)
    assert dialog.isVisible() and box.tags[-1].word == "Nachspiel" and box.tags[-1].own and not box.typing.text()
    many = len(box.tags)
    QTest.keyClicks(box.typing, "final ACT, Coda,")        # the first one is there already
    assert [tag.word for tag in box.tags[many:]] == ["Coda"]
    next(tag for tag in box.tags if tag.word == "Nachspiel").button.click()
    QTest.keyClick(box.typing, Qt.Key_Backspace)
    assert box.typing.text() == "Coda" and box.tags[-1].word == "Cast of characters"
    dialog.accept()                 # what was typed counts without Enter too
    assert listening.heading("Coda. It was").name == "Coda" and not listening.heading("Nachspiel. It was")


def test_every_tag_has_room(file):
    dialog = WordsDialog({}, "ru")
    dialog.show()
    QApplication.processEvents()
    for name, line in dialog.lines.items():
        places = [tag.geometry() for tag in line.edit.tags] + [line.edit.typing.geometry()]
        assert all(line.edit.rect().contains(place) for place in places), name
        assert not any(one.intersects(two) for n, one in enumerate(places) for two in places[:n]), name


def test_only_english_was_tested(file):
    dialog = WordsDialog({}, "en")
    assert dialog.untested.isHidden()
    dialog.language.setCurrentIndex(dialog.language.findData("nl"))
    assert not dialog.untested.isHidden()


def test_words_from_when_every_kind_had_a_line(file):
    file.parent.mkdir()
    file.write_text('{"en": {"words": {"foreword": "Foreword, Preface, Overture", "interlude": "Interlude, Entremets"}}, '
                    '"hr": {"name": "Croatian", "words": {"chapter": "Poglavlje", "epilogue": "Pogovor"}}}', encoding="utf-8")
    assert chapter_words.load(file) == ""
    assert [listening.heading(f"{word}. It was").name for word in ("Overture", "Entremets", "Pogovor", "Epilogue")] == [
        "Overture", "Entremets", "Pogovor", "Epilogue"]
    words = chapter_words.lists_of("en")["words"]["other"].split(", ")
    assert words[-2:] == ["Entremets", "Overture"] and words.count("Preface") == 1


def test_the_list_speaks_the_language_that_it_shows(file):
    dialog = WordsDialog({"hr": "Croatian"}, "nl")
    assert dialog.form.labelForField(dialog.lines["other"]).text() == "Andere titels:"
    assert "Other titles" in dialog.lines["other"].edit.toolTip() and "Enter" in dialog.hint.text()
    assert dialog.numbers.horizontalHeaderItem(0).text() == "“drie”" and 'href="https' in dialog.untested.text()
    dialog.add_code("hr", "Croatian")
    assert dialog.form.labelForField(dialog.lines["other"]).text() == "Other titles:"
    assert all(word_texts.texts(code)["untested"].count("<a>") == 1 for code in chapter_words.LISTS)
    assert set(word_texts._TEXTS) == set(chapter_words.LISTS)


def test_a_kind_without_a_line_keeps_its_words(file):
    file.parent.mkdir()
    file.write_text('{"nl": {"words": {"read_by": "voorgedragen door"}}}', encoding="utf-8")
    chapter_words.load(file)
    dialog = WordsDialog({}, "nl")
    assert "read_by" not in dialog.lines
    dialog.lines["part"].edit.setText("Deel")
    dialog.accept()
    assert chapter_words.changes["nl"]["words"] == {"read_by": "voorgedragen door", "part": "Deel"}


def test_numbers_and_their_place_go_back_too(file):
    dialog = WordsDialog({}, "nl")
    dialog.numbers.item(1, 0).setText("twei")
    dialog.order.setCurrentIndex(dialog.order.findData("word first"))
    assert not dialog.numbers_back.isHidden() and not dialog.order_back.isHidden()
    dialog.numbers_back.click()
    dialog.order_back.click()
    assert dialog.numbers.item(1, 0).text() == "twee" and dialog.numbers_back.isHidden() and dialog.order_back.isHidden()
    dialog.accept()
    assert not chapter_words.changes


def test_three_full_stops_are_a_gap(file):
    dialog = WordsDialog({}, "en")
    QTest.keyClicks(dialog.lines["ending"].edit.typing, "So ends ...")
    QTest.keyClick(dialog.lines["ending"].edit.typing, Qt.Key_Return)
    assert dialog.lines["ending"].edit.tags[-1].word == "So ends …"
    dialog.sentence.setText("So ends The Long Road")
    assert dialog.found.text() == "This is the end of the book."
    dialog.reject()


def test_the_end_from_before_it_had_sentences(file):
    file.parent.mkdir()
    file.write_text('{"en": {"words": {"the_end": "The end, Curtain"}}}', encoding="utf-8")
    assert chapter_words.load(file) == ""
    words = listening.Words(language="en")
    assert all(words.is_ending(f"{text}.") for text in ("Curtain", "The end", "End of The Long Road"))
