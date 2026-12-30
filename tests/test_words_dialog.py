"""The window with the words that announce a chapter, and the file that keeps the changes."""

import json

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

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


def test_a_language_of_the_user(file, monkeypatch):
    monkeypatch.setattr(words_dialog.QInputDialog, "getItem", lambda *_: ("Croatian", True))
    told = []
    monkeypatch.setattr(words_dialog.MessageBox, "warning", lambda *said: told.append(said[-1]))
    dialog = WordsDialog({"hr": "Croatian", "de": "German"}, "de")
    dialog.add_language()
    assert dialog.language.currentText() == "Croatian" and not dialog.remove.isHidden()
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
        assert not dialog.share.isEnabled(), dialog.language.currentText()
        assert not any(tag.own for line in dialog.lines.values() for tag in line.tags)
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
    assert "Hoofdletters" in dialog.why.lines[0] and not dialog.form.labelForField(dialog.lines["chapter"]).toolTip()
    assert dialog.numbers.horizontalHeaderItem(0).text() == "“drie”" and 'href="https' in dialog.untested.text()
    dialog.add_code("hr", "Croatian")
    assert dialog.form.labelForField(dialog.lines["other"]).text() == "Other titles:"
    assert all(word_texts.texts(code)["untested"].count("<a>") == 1 for code in chapter_words.LISTS)
    assert set(word_texts._TEXTS) == set(word_texts._TIPS) == set(word_texts._TRYING) == set(chapter_words.LISTS)


def test_a_kind_without_a_line_keeps_its_words(file):
    file.parent.mkdir()
    file.write_text('{"nl": {"words": {"read_by": "voorgedragen door"}}}', encoding="utf-8")
    chapter_words.load(file)
    dialog = WordsDialog({}, "nl")
    assert "read_by" not in dialog.lines
    dialog.lines["part"].setText("Band")
    dialog.accept()
    assert chapter_words.changes["nl"]["words"] == {"read_by": "voorgedragen door", "part": "Band"}


def test_the_numbers_of_the_app_are_fixed(file):
    file.parent.mkdir()
    file.write_text('{"nl": {"numbers": "een, twei", "order": "word first"}}', encoding="utf-8")
    assert chapter_words.load(file) == "" and chapter_words.changes == {"nl": {"order": "word first"}}
    dialog = WordsDialog({"hr": "Croatian"}, "nl")
    assert dialog.numbers.item(1, 0).text() == "twee" and dialog.numbers.editTriggers() == dialog.numbers.EditTrigger.NoEditTriggers
    dialog.language.setCurrentIndex(dialog.language.findData("ja"))
    assert dialog.numbers.isColumnHidden(1) and dialog.numbers.isRowHidden(10) and not dialog.numbers.isRowHidden(9)
    dialog.add_code("hr", "Croatian")
    assert not dialog.numbers.isColumnHidden(1) and not dialog.numbers.isRowHidden(10)
    assert dialog.numbers.editTriggers() != dialog.numbers.EditTrigger.NoEditTriggers


def test_the_place_of_the_number_has_examples(file):
    dialog = WordsDialog({"hr": "Croatian"}, "nl")
    assert [dialog.order.itemText(row) for row in range(dialog.order.count())] == [
        "Voor of na het woord", "Na het woord: “Hoofdstuk drie”", "Voor het woord: “Derde hoofdstuk”"]
    dialog.language.setCurrentIndex(dialog.language.findData("ko"))
    assert dialog.order.currentText().endswith(": 제N장 = “제3장”")
    dialog.add_code("hr", "Croatian")
    assert dialog.order.count() == 4


@pytest.mark.parametrize("code", chapter_words.LISTS)
def test_every_example_is_found(code):
    said = {order: (example.partition(" = ")[2] or example).strip("“”") for order, example in word_texts.examples(code).items()
            if example and (order != "around" or chapter_words.LISTS[code]["order"] == order)}
    assert said
    for order, text in said.items():
        there = chapter_words.built({one: {**chapter_words.lists_of(one), "order": order} for one in {code, "en"}})
        assert listening.Words(language=code, there=there).heading(f"{text}.").number == 3, text


def test_three_full_stops_are_a_gap(file):
    dialog = WordsDialog({}, "en")
    QTest.keyClicks(dialog.lines["ending"].typing, "So ends ...")
    QTest.keyClick(dialog.lines["ending"].typing, Qt.Key_Return)
    assert dialog.lines["ending"].tags[-1].word == "So ends …"
    dialog.accept()
    assert listening.Words(language="en").is_ending("So ends The Long Road.")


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
    extra = next(tag for tag in box.tags if tag.word == "Extra chapter")
    assert extra.ways == ["Extra chapter", "Bonus chapter"] and "Bonus chapter<" in extra.toolTip()
    assert not box.toolTip() and not next(tag for tag in box.tags if tag.word == "Glossary").toolTip()
    QTest.keyClicks(box.typing, "Coda / Bonus chapter/Closing words")        # one of them is there already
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
    assert listening.heading("Naspel. Het was")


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


def test_the_question_mark_answers_at_once(file):
    dialog = WordsDialog({}, "en")
    dialog.show()
    QApplication.sendEvent(dialog.why, QEvent(QEvent.Enter))
    bubble = dialog.why.bubble
    assert bubble.isVisible() and dialog.rect().contains(bubble.geometry()) and not dialog.why.toolTip()
    assert [label.text() for label in bubble.findChildren(QLabel)] == [word_texts.texts("en")[name] for name in ("mistakes", "two ways")]
    QApplication.sendEvent(dialog.why, QEvent(QEvent.Leave))
    assert dialog.why.bubble is None and bubble.isHidden()


def lit(dialog):
    return [tag.word for line in dialog.lines.values() for tag in line.tags if tag.lit]


@pytest.mark.parametrize("code, text, told, by", [
    ("de", "Drittes Kapitel. Der Hafen.", "Kapitel 3: Der Hafen", ["Kapitel"]), ("en", "Interlud 2", "Interlude 2", ["Interlude"]),
    ("en", "Bonus chapter", "Bonus chapter", ["Extra chapter"]), ("en", "Part two", "Part 2", ["Part"]),
    ("en", "This has been an Example productoin", "The end", ["This has been … production"]),
    ("en", "Then he left", "Does not begin a chapter", []), ("ja", "第三章", "第3章", ["第N章"]), ("nl", "Chapter 3", "Chapter 3", [])])
def test_trying_a_sentence(file, code, text, told, by):
    dialog = WordsDialog({}, code)
    dialog.sentence.setText(text)
    assert dialog.found.text() == told and lit(dialog) == by
    dialog.sentence.clear()
    assert not lit(dialog)


def test_trying_a_word_before_it_is_saved(file):
    dialog = WordsDialog({}, "de")
    dialog.sentence.setText("Drittes Stück")
    assert not lit(dialog)
    dialog.lines["chapter"].setText("Stück")
    assert dialog.found.text() == "Stück 3" and lit(dialog) == ["Stück"]
    dialog.reject()
    assert not file.exists() and not listening.heading("Drittes Stück.")


def test_every_language_shows_an_example(file):
    dialog = WordsDialog({"hr": "Croatian"}, "en")
    for row in range(dialog.language.count()):
        dialog.language.setCurrentIndex(row)
        assert "3" in dialog.found.text() and not dialog.found.isEnabled() and not lit(dialog), dialog.language.currentText()
    dialog.add_code("hr", "Croatian")
    assert not dialog.found.text()


def test_every_way_is_on_one_line(file):
    dialog = WordsDialog({}, "en")
    tag = next(tag for tag in dialog.lines["ending"].tags if tag.word.startswith("You have been"))
    shown = QLabel(tag.toolTip(), wordWrap=True)      # as Qt shows a tooltip
    line = shown.fontMetrics().lineSpacing()
    assert shown.sizeHint().height() < line * (len(tag.ways) + 1)
    assert shown.sizeHint().width() >= shown.fontMetrics().horizontalAdvance(max(tag.ways, key=len))


def test_nothing_outside_the_round_corners(file):
    dialog = WordsDialog({}, "en")
    dialog.show()
    QApplication.processEvents()
    box = dialog.lines["other"]
    picture = dialog.grab().toImage()
    corner, share = box.mapTo(dialog, box.rect().topLeft()), picture.devicePixelRatio()
    outside, at_corner = (picture.pixelColor(round((corner.x() + by) * share), round((corner.y() + by) * share)) for by in (-2, 0))
    assert outside == at_corner != box.palette().color(QPalette.Base)
