"""The words and numbers that announce a chapter in every language, and numbers that were not heard right."""

import pytest

from converter.audio import chapter_words, listening
from converter.audio.chapter_compare import same_name
from converter.audio.listening import find
from converter.audio.pauses import Pause


@pytest.mark.parametrize("text, name, number", [
    ("Chapter two hundred and ten. It was", "Chapter 210", 210), ("Chapter one oh five. It was", "Chapter 105", 105),
    ("Chapter XL. It was", "Chapter 40", 40), ("Third chapter. It was", "Chapter 3", 3),
    ("The twenty-first chapter. It was", "Chapter 21", 21), ("Drittes Kapitel. Es war", "Kapitel 3", 3),
    ("3. Kapitel. Es war", "Kapitel 3", 3), ("Kapitel hunderteinundzwanzig. Es", "Kapitel 121", 121),
    ("Eerste hoofdstuk. Het was", "Hoofdstuk 1", 1), ("Vingt et unième chapitre. Il", "Chapitre 21", 21),
    ("Chapitre premier. Il", "Chapitre 1", 1), ("Chapitre quatre-vingt-dix-neuf. Il", "Chapitre 99", 99),
    ("Capítulo vigésimo primeiro. O", "Capítulo 21", 21), ("Capitolo ventuno. Il", "Capitolo 21", 21),
    ("Rozdział dwudziesty pierwszy. Był", "Rozdział 21", 21), ("Глава двадцать первая. Он", "Глава 21", 21),
    ("Розділ третій. Він", "Розділ 3", 3), ("Kapitola druhá. Byl", "Kapitola 2", 2), ("Kapitel tjugoett. Det", "Kapitel 21", 21),
    ("Kapitel enogtyve. Det", "Kapitel 21", 21), ("Kapittel tjueen. Det", "Kapittel 21", 21),
    ("Luku kaksikymmentäyksi. Se", "Luku 21", 21), ("Birinci Bölüm. Bir", "Bölüm 1", 1), ("Bölüm yirmi bir. Bir", "Bölüm 21", 21),
    ("Huszonegyedik fejezet. Egy", "Fejezet 21", 21), ("Capitolul al treilea. Era", "Capitolul 3", 3),
    ("Κεφάλαιο είκοσι ένα. Ήταν", "Κεφάλαιο 21", 21), ("अध्याय तीन। वह", "अध्याय 3", 3), ("الفصل الثالث. كان", "الفصل 3", 3),
    ("第二十一章 风暴。他", "第21章", 21), ("第3章。", "第3章", 3), ("제12장. 그", "제12장", 12),
    ("Capitulo treinta y dos. Era", "Capitulo 32", 32)])
def test_other_languages(text, name, number):
    found = listening.heading(text)
    assert (found.name, found.number, found.sure) == (name, number, True)


@pytest.mark.parametrize("text", ["The third chapter was long.", "Three chapters. It was", "Son. He said", "Tak. He said",
                                  "Chapter fawn. It was", "Kapitel für Kapitel las er"])
def test_no_chapters(text):
    assert not listening.heading(text)


def test_short_words_only_count_in_the_language_of_the_book():
    assert listening.Words(language="tr").heading("Ek. Bir").name == "Ek"
    assert listening.Words(language="tr").is_ending("Son.") and not listening.Words().is_ending("Son.")
    assert listening.Words(language="sv").heading("Sex. Det var").number == 6 and not listening.heading("Sex. It was")


def test_every_language_can_count():
    """All numbers of a list are read as what they are, and those between the tens are there."""
    for code, language in chapter_words.languages().items():
        chapters = listening.Words(language=code).chapters
        for word in language.has("chapter"):
            if not chapter_words.around(word):
                for name, number in language.numbers.items():
                    found = chapters.search(f"{word} {name}.")
                    assert found and found.number == number, (code, name, number)
                break
        if len(language.numbers) > 200:
            assert set(range(1, 100)) <= set(language.numbers.values()), code


def test_own_words_with_a_number_in_the_middle():
    words = listening.Words(["Canto N", "Brief"])
    assert words.heading("Canto three. The hill").name == "Canto 3" and words.heading("Brief zwölf. Es").number == 12


def listened(said, language=""):
    """What is found if these texts are heard every 400 seconds."""
    pauses, texts, now = [], {}, 0.0
    for text in said:
        pauses.append(Pause(now + 397, now + 400))
        texts[pauses[-1].mark] = text
        now += 400

    def hear(spots, progress):
        return [texts.get(spot.mark, "and he went on.") for spot in spots]
    result = find(pauses, now + 400, hear, language=language)
    return [name for _, name in result.chapters if name != "Opening"], result


def said(*names):
    return [f"{name}. it was dark. And" for name in names]


def test_a_misheard_number_between_two_others():
    names, result = listened(said("Chapter 1", "Chapter 2", "Chapter 30", "Chapter 4", "Chapter 5"))
    assert names == [f"Chapter {n}" for n in range(1, 6)] and not result.missing
    [why] = result.doubtful.values()
    assert "“Chapter 30” was heard here" in why


@pytest.mark.parametrize("heard", ["Chapter fawn", "Chapter to", "Chapter", "Chapter too"])
def test_a_number_that_cannot_be_read(heard):
    names, result = listened(said("Chapter 1", heard, "Chapter 3", "Chapter 4"))
    assert names == [f"Chapter {n}" for n in range(1, 5)] and len(result.doubtful) == 1


def test_the_same_number_twice():
    names, result = listened(said("Chapter 1", "Chapter 2", "Chapter 4", "Chapter 4", "Chapter 5"))
    assert names == [f"Chapter {n}" for n in range(1, 6)] and len(result.doubtful) == 1


def test_two_in_a_row_are_read_in_order():
    names, _ = listened(said("Chapter 1", "Chapter fawn", "Chapter 50", "Chapter 4", "Chapter 5", "Chapter 6"))
    assert names == [f"Chapter {n}" for n in range(1, 7)]


def test_it_does_not_guess_if_there_is_a_choice():
    names, result = listened(said("Chapter 1", "Chapter fawn", "Chapter 4", "Chapter 5", "Chapter 6"))
    assert "Chapter 2" not in names and result.missing == [2, 3]


def test_a_last_chapter_without_a_number_is_shown():
    names, result = listened(said("Chapter 1", "Chapter 2", "Chapter 3", "Chapter fawn"))
    assert names[-1] == "Chapter 4" and "guess" in list(result.doubtful.values())[0]


def test_a_misheard_chapter_keeps_its_title():
    texts = said("Chapter 1", "Chapter 2", "Chapter 30", "Chapter 4", "Chapter 5")
    names, _ = listened([text.replace(". it was dark", f". The Road {n}. It was dark") for n, text in enumerate(texts)])
    assert names[2] == "Chapter 3: The Road 2"


def test_a_check_knows_a_number_that_sounds_the_same():
    pauses = [Pause(n * 400 - 3, n * 400) for n in range(1, 5)]
    texts = dict(enumerate(said("Chapter 1", "Chapter to", "Chapter 3", "Chapter for"), 1))
    result = listening.check(pauses, 2000, [(n * 400, f"Chapter {n}") for n in range(1, 5)],
                             lambda spots, progress: [texts[round(spot.mark / 400)] for spot in spots])
    assert not result.doubtful and len(result.right) == 4


@pytest.mark.parametrize("text, name", [
    ("Interlud. Then he", "Interlude"), ("Chaptar 3. Then he", "Chapter 3"), ("Epilouge. Then he", "Epilogue"),
    ("Intermision Two. Then he", "Intermission 2"), ("Final Act. Then he", "Final act")])
def test_a_small_mistake_in_a_usual_word(text, name):
    assert listening.heading(text).name == name


@pytest.mark.parametrize("text", ["Afterward, things were busy.", "Interlud is no word that he knew.", "Pact 3. Then he", "Boot 2. Then he",
                                  "Intermezzi. Then he"])
def test_what_only_looks_like_a_usual_word(text):
    """The last one is nearly Intermezzo, but that is a word of other languages than that of the book."""
    assert not listening.heading(text)


def test_a_mistake_in_the_language_of_the_book():
    assert listening.Words(language="nl").heading("Tussenspell. Het was").name == "Tussenspel"


@pytest.mark.parametrize("text, name", [("Intermission Two. Then he", "Intermission 2"), ("Side story 3. Then he", "Side story 3"),
                                        ("Zweites Zwischenspiel. Es war", "Zwischenspiel 2"), ("Ek 3. It was", "")])
def test_other_titles_can_have_a_number(text, name):
    found = listening.heading(text)
    assert (found.name if found else "") == name and not (found and found.number)       # it does not count along with the chapters


def test_every_language_has_the_same_kinds():
    for code, lists in chapter_words.LISTS.items():
        words = lists["words"]
        assert set(words) <= set(chapter_words.KINDS) and words["chapter"] and words["part"] and words["other"], code
        for kind, line in words.items():
            there = [chapter_words.folded(word) for word in chapter_words.split(line)]
            assert chapter_words.joined(chapter_words.groups(line)) == line and len(there) == len(set(there)), (code, kind)
        assert not {*chapter_words.split(words["part"])} & {*chapter_words.split(words["other"])}, code


@pytest.mark.parametrize("one, two, same", [("Prologue", "Prolog", True), ("Epiloog", "Epilogue", True), ("Prefazione", "Postfazione", False),
                                            ("Interlude 2", "Epilogue 2", False), ("Part 2", "Book 2", True), ("Daniel", "Danielle", False)])
def test_titles_that_are_the_same(one, two, same):
    assert same_name(one, two) == same


@pytest.mark.parametrize("text, over", [
    ("End of The Long Road, Book Two, by A. Writer.", True), ("This has been an Example Audio production of The Long Road, volume 2, written", True),
    ("You've been listening to The Long Road.", True), ("We hope you've enjoyed this audiobook.", True), ("Example Audio hopes you have enjoyed this program.", True),
    ("Text copyright 2008 by A. Writer.", True), ("Recorded at Example Studios in Utrecht.", True), ("*music* The end.", True),
    ("End of part two.", False), ("The end of the road was near.", False), ("End of the road? He ran", False),
    ("This has been a long day.", False), ("The end was near.", False)])
def test_what_is_said_when_the_story_is_over(text, over):
    assert listening.Words(language="en").is_ending(text) == over


@pytest.mark.parametrize("code, text", [("nl", "Einde van De Lange Weg."), ("fr", "Vous avez écouté Le Long Chemin."), ("", "Ende."),
                                        ("de", "Sie hörten Der lange Weg von A. Autor."), ("zh", "本书由某某朗读。"), ("ko", "지금까지 먼 길을 들으셨습니다.")])
def test_the_end_in_other_languages(code, text):
    assert listening.Words(language=code).is_ending(text)


@pytest.mark.parametrize("code", [code for code in chapter_words.LISTS if code in chapter_words._MADE])
def test_every_number_is_there_and_read_right(code):
    language = chapter_words.languages()[code]
    lists = chapter_words.LISTS[code]
    assert all(len(lists[key].split(", ")) == len(chapter_words.COUNTED) for key in ("numbers", "ordinals"))
    firsts = {language.numbers[name] for name in language.firsts}
    assert set(range(1, 100)) <= firsts
    word = lists["words"]["chapter"].split("/")[0]
    words = listening.Words(language=code)
    assert [words.heading(f"{word} {chapter_words.in_words(number, code)}.").number for number in range(1, 100)] == [*range(1, 100)]


@pytest.mark.parametrize("code, text, number", [
    ("fr", "Chapitre septante et un.", 71), ("fr", "Nonante-neuvième chapitre.", 99), ("es", "Primer capítulo.", 1),
    ("es", "Capítulo decimotercero.", 13), ("cs", "Kapitola třicátá první.", 31), ("el", "Κεφάλαιο εικοστό πρώτο.", 21),
    ("ar", "الفصل الحادي والعشرون.", 21), ("ar", "الفصل الثاني عشر.", 12), ("hi", "अध्याय पंद्रह.", 15), ("hi", "प्रथम अध्याय.", 1),
    ("ro", "Capitolul al doisprezecelea.", 12), ("ro", "Capitolul al douăzeci și unulea.", 21), ("hi", "अध्याय सैंतीस.", 37), ("it", "Ventitreesimo capitolo.", 23),
    ("da", "Andet kapitel.", 2), ("no", "Åttende kapittel.", 8), ("no", "Attende kapittel.", 18), ("no", "Kapittel atte.", 8),
    ("uk", "Розділ пʼять.", 5)])
def test_numbers_of_other_languages(code, text, number):
    assert listening.Words(language=code).heading(text).number == number


@pytest.mark.parametrize("text, over", [
    ("Example Audio hope you enjoyed this program.", True), ("Example Audio hopes you've enjoyed this audiobook.", True),
    ("We hope youve enjoyed this book.", True), ("This concluds The Long Road.", True), ("You have been listning to The Long Road.", True),
    ("This has been an Example productoin.", True), ("This concludet The Long Road.", True), ("This contains the meeting.", False),
    ("End of chaptar two.", False)])
def test_small_mistakes_in_what_ends_a_book(text, over):
    assert all(listening.Words(language=code).is_ending(text) == over for code in ("en", "nl", ""))


@pytest.mark.parametrize("text", ["Prolog. It was", "Epilog. It was", "Acknowledgments. I want"])
def test_other_spellings_need_no_place_in_the_list(text):
    assert all(listening.Words(language=code).heading(text) for code in ("en", "ja", ""))


@pytest.mark.parametrize("kinds, alone", [(("part",), False), (("other",), True), (("part", "other"), True)])
def test_a_word_in_two_lines(kinds, alone):
    lists = chapter_words.lists_of("en")
    lists["words"] = lists["words"] | {kind: f"{lists['words'][kind]}, Canto" for kind in kinds}
    words = listening.Words(language="en", there=chapter_words.built({"en": lists}))
    assert words.heading("Canto 2. The Lake.").name == "Canto 2" and bool(words.heading("Canto. It was")) == alone
