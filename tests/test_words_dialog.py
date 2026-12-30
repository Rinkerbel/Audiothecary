"""The window with the words that announce a chapter, and the file that keeps the changes."""

import json

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from converter.audio import chapter_words, listening
from converter.window import look, word_texts, words_dialog
from converter.window.words_dialog import WordsDialog
from test_app import window  # noqa: F401


@pytest.fixture
def file(tmp_path, window):  # noqa: F811
    path = tmp_path / "words" / "chapter words.json"
    assert chapter_words.load(path) == ""
    yield path
    chapter_words.load(tmp_path / "nothing.json")


def test_adding_a_word_and_going_back(file):
    dialog = WordsDialog({}, "de")
    assert dialog.language.currentText() == "German" and dialog.remove.isHidden()
    dialog.lines["chapter"].setText("Kapitel, Abschnitt")
    dialog.accept()
    assert json.loads(file.read_text(encoding="utf-8")) == {"de": {"words": {"chapter": "Abschnitt"}}}
    assert listening.heading("Dritter Abschnitt. Es war").name == "Abschnitt 3"
    dialog = WordsDialog({}, "de")
    assert [(tag.word, tag.own) for tag in dialog.lines["chapter"].tags] == [("Kapitel", False), ("Abschnitt", True)]
    dialog.lines["chapter"].tags[1].button.click()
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
    dialog.lines["chapter"].setText("Stück")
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
    dialog.lines["chapter"].setText("Poglavlje")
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
    dialog.lines["chapter"].setText("Stück")
    dialog.language.setCurrentIndex(dialog.language.findData("nl"))
    assert dialog.lines["chapter"].text() == "Hoofdstuk"
    dialog.language.setCurrentIndex(dialog.language.findData("de"))
    assert dialog.lines["chapter"].text() == "Kapitel, Stück"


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
        assert dialog.order_back.isHidden() and dialog.numbers_back.isHidden(), dialog.language.currentText()
        assert not dialog.share.isEnabled() and not any(tag.own for line in dialog.lines.values() for tag in line.tags)
    dialog.accept()
    assert not chapter_words.changes


def test_adding_and_removing_a_word(file):
    dialog = WordsDialog({}, "en")
    box = dialog.lines["other"]
    dialog.show()
    QTest.keyClicks(box.typing, "Nachspiel")
    QTest.keyClick(box.typing, Qt.Key_Return)
    assert dialog.isVisible() and box.tags[-1].word == "Nachspiel" and box.tags[-1].own and not box.typing.text()
    many = len(box.tags)
    QTest.keyClicks(box.typing, "final ACT, Coda,")        # the first one is there already
    assert [tag.word for tag in box.tags[many:]] == ["Coda"]
    next(tag for tag in box.tags if tag.word == "Nachspiel").button.click()
    QTest.keyClick(box.typing, Qt.Key_Backspace)
    assert box.typing.text() == "Coda" and box.tags[-1].word == "Dramatis personae"
    dialog.accept()                 # what was typed counts without Enter too
    assert listening.heading("Coda. It was").name == "Coda" and not listening.heading("Nachspiel. It was")


def test_every_tag_has_room(file):
    dialog = WordsDialog({}, "ru")
    dialog.show()
    QApplication.processEvents()
    for name, line in dialog.lines.items():
        places = [tag.geometry() for tag in line.tags] + [line.typing.geometry()]
        assert all(line.rect().contains(place) for place in places), name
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
    assert "nummer na de titel" in dialog.form.labelForField(dialog.lines["other"]).toolTip() and "Enter" in dialog.hint.text()
    assert "Hoofdletters" in dialog.why.toolTip() and not dialog.form.labelForField(dialog.lines["chapter"]).toolTip()
    assert dialog.numbers.horizontalHeaderItem(0).text() == "“drie”" and 'href="https' in dialog.untested.text()
    dialog.add_code("hr", "Croatian")
    assert dialog.form.labelForField(dialog.lines["other"]).text() == "Other titles:"
    assert all(word_texts.texts(code)["untested"].count("<a>") == 1 for code in chapter_words.LISTS)
    assert set(word_texts._TEXTS) == set(word_texts._TIPS) == set(chapter_words.LISTS)


def test_a_kind_without_a_line_keeps_its_words(file):
    file.parent.mkdir()
    file.write_text('{"nl": {"words": {"read_by": "voorgedragen door"}}}', encoding="utf-8")
    chapter_words.load(file)
    dialog = WordsDialog({}, "nl")
    assert "read_by" not in dialog.lines
    dialog.lines["part"].setText("Band")
    dialog.accept()
    assert chapter_words.changes["nl"]["words"] == {"read_by": "voorgedragen door", "part": "Band"}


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
    QTest.keyClicks(dialog.lines["ending"].typing, "So ends ...")
    QTest.keyClick(dialog.lines["ending"].typing, Qt.Key_Return)
    assert dialog.lines["ending"].tags[-1].word == "So ends …"
    dialog.sentence.setText("So ends The Long Road")
    assert dialog.found.text() == "This is the end of the book."
    dialog.reject()


def test_the_end_from_before_it_had_sentences(file):
    file.parent.mkdir()
    file.write_text('{"en": {"words": {"the_end": "The end, Curtain"}}}', encoding="utf-8")
    assert chapter_words.load(file) == ""
    words = listening.Words(language="en")
    assert all(words.is_ending(f"{text}.") for text in ("Curtain", "The end", "End of The Long Road"))


def test_words_of_the_app_stay(file):
    dialog = WordsDialog({}, "en")
    box = dialog.lines["other"]
    box.setText("")
    assert box.text() == chapter_words.LISTS["en"]["words"]["other"] and not any(hasattr(tag, "button") for tag in box.tags)
    QTest.keyClick(box.typing, Qt.Key_Backspace)
    assert not box.typing.text() and box.tags[-1].word == "Dramatis personae"


def test_a_default_that_was_removed_before_is_back(file):
    file.parent.mkdir()
    file.write_text('{"de": {"words": {"chapter": "Abschnitt", "part": "Teil"}}}', encoding="utf-8")
    assert chapter_words.load(file) == ""
    assert chapter_words.changes == {"de": {"words": {"chapter": "Abschnitt"}}}
    assert [listening.heading(text).name for text in ("Kapitel 3. Es war", "Abschnitt 3. Es war")] == ["Kapitel 3", "Abschnitt 3"]


def test_ways_to_say_the_same_are_one_tag(file):
    dialog = WordsDialog({}, "en")
    box = dialog.lines["other"]
    assert box.tags[0].ways == ["Prologue", "Prolog"] and "Prolog<" in box.tags[0].toolTip()
    assert not box.toolTip() and not next(tag for tag in box.tags if tag.word == "Glossary").toolTip()
    QTest.keyClicks(box.typing, "Coda / Prolog/Closing words")        # one of them is there already
    QTest.keyClick(box.typing, Qt.Key_Return)
    assert box.tags[-1].ways == ["Coda", "Closing words"]
    dialog.accept()
    assert [listening.heading(f"{word}. It was").name for word in ("Coda", "Closing words")] == ["Coda", "Closing words"]


def chosen(monkeypatch, path):
    names = []
    for ask in ("getSaveFileName", "getOpenFileName"):
        monkeypatch.setattr(words_dialog.QFileDialog, ask, lambda *said: (names.append(said[2]), (str(path), ""))[1])
    return names


def test_sharing_words(file, tmp_path, monkeypatch):
    names = chosen(monkeypatch, tmp_path / "list.json")
    dialog = WordsDialog({}, "nl")
    dialog.lines["other"].setText("Naspel/Coda, Toegift")
    dialog.numbers.item(1, 0).setText("twee/twei")
    dialog.export_words()
    dialog.reject()
    assert names[0].endswith("audiothecary-wordlist-dutch.json")
    kept = json.loads((tmp_path / "list.json").read_text(encoding="utf-8"))
    assert list(kept) == ["nl"] and kept["nl"]["words"] == {"other": ["Naspel/Coda", "Toegift"]}
    dialog = WordsDialog({}, "en")
    dialog.language.setCurrentIndex(dialog.language.findData("nl"))
    dialog.lines["other"].setText("Uitsmijter, toegift")
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    dialog.import_words()
    assert dialog.language.currentData() == "nl" and not chapter_words.changes
    assert [tag.ways for tag in dialog.lines["other"].tags if tag.own] == [["Uitsmijter"], ["toegift"], ["Naspel", "Coda"]]
    dialog.accept()
    assert chapter_words.changes["nl"]["words"] == {"other": "Uitsmijter, toegift, Naspel/Coda"}
    assert listening.heading("Naspel. Het was") and listening.heading("Hoofdstuk twei. Het was").number == 2


def test_sharing_a_language_of_the_user(file, tmp_path, monkeypatch):
    chosen(monkeypatch, tmp_path / "list.json")
    dialog = WordsDialog({}, "en")
    dialog.add_code("hr", "Croatian")
    assert not dialog.share.isEnabled()
    dialog.lines["chapter"].setText("Poglavlje")
    assert dialog.share.isEnabled()
    dialog.export_words()
    told = []
    monkeypatch.setattr(words_dialog.MessageBox, "information", lambda *said: told.append(said[-1]))
    dialog.import_words()
    assert told
    dialog = WordsDialog({}, "en")
    dialog.import_words()
    assert dialog.language.currentText() == "Croatian" and dialog.lines["chapter"].text() == "Poglavlje" and len(told) == 1


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"nl": 3}', '{"nl": {"words": {"other": 3}}}', '{"../x": {"name": "X"}}',
                                  '{"hr": {"words": {}}}', '{"title": "A book"}', "[" * 100_000])
def test_a_file_that_is_no_word_list(file, tmp_path, monkeypatch, text):
    chosen(monkeypatch, tmp_path / "list.json")
    (tmp_path / "list.json").write_text(text, encoding="utf-8")
    told = []
    monkeypatch.setattr(words_dialog.MessageBox, "warning", lambda *said: told.append(said[-1]))
    dialog = WordsDialog({}, "en")
    dialog.import_words()
    assert "list.json is not a word list" in told[0] and dialog.language.currentText() == "English"


def test_the_question_mark_answers_at_once(file, monkeypatch):
    shown = []
    monkeypatch.setattr(look.QToolTip, "showText", lambda place, text, *_: shown.append(text))
    dialog = WordsDialog({}, "en")
    QApplication.sendEvent(dialog.why, QEvent(QEvent.Enter))
    QApplication.sendEvent(dialog.why, QEvent(QEvent.ToolTip))
    assert len(shown) == 1 and "small mistakes" in shown[0]
