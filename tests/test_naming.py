"""Names of folders and files that are made from tags."""

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from converter.audio import engine
from converter.audio.engine import AacSettings, Book, OpusSettings, find_books, plan_targets
from converter.books import naming, renaming
from converter.books.made import MadeStore
from converter.books.naming import OutputFolder, file_name

FULL = {"title": "The Tale", "author": "Ann B", "series": "Saga", "part": "2", "DATE": "2020-05-01", "narrator": "Bob"}


def book(path="x.m4b", **tags):
    made = Book(Path(path))
    for name, text in tags.items():
        made.set(name, text)
    return made


def name(pattern, **tags):
    return file_name(pattern, book(**tags), Path("C:/a"))


@pytest.mark.parametrize("pattern, without, result", [
    ("{series} {part} - {title}", (), "Saga 02 - The Tale"),
    ("{series} {part} - {title}", ("part",), "Saga - The Tale"),
    ("{series} {part} - {title}", ("series",), "The Tale"),         # a part means nothing without its series
    ("{part} - {title}", ("series",), "02 - The Tale"),
    ("{part} - {title}", ("part",), "The Tale"),
    ("{part}. {title}", ("part",), "The Tale"),
    ("{title} ({year})", (), "The Tale (2020)"),
    ("{title} ({year})", ("DATE",), "The Tale"),
    ("{title} [{series}, {part}] {{narrator}}", (), "The Tale [Saga, 02] {Bob}"),
    ("{title} [{series}, {part}] {{narrator}}", ("part", "narrator"), "The Tale [Saga]"),
    ("{title} [({series}, {part})]", ("series",), "The Tale"),
    ("{title} (Book {part})", ("part",), "The Tale"),
    ("Book {part} - {title}", ("part",), "The Tale"),
    ("{series} #{part} - {title}", ("part",), "Saga - The Tale"),
    ("{series} Vol. {part} - {title}", ("part",), "Saga - The Tale"),
    ("{title}, read by {narrator}", ("narrator",), "The Tale"),
    ("{author} - {series} - {title}", ("series",), "Ann B - The Tale"),
    ("{author}_{series}_{title}", ("author",), "Saga_The Tale"),
    ("{Title} - Sci-Fi (audiobook)", (), "The Tale - Sci-Fi (audiobook)")])
def test_nothing_is_left_of_what_a_book_lacks(pattern, without, result):
    assert name(pattern, **{key: text for key, text in FULL.items() if key not in without}) == result


@pytest.mark.parametrize("pattern, part, result", [
    ("{part}", "2", "02"), ("{part}", "1.5", "01.5"), ("{part}", "12", "12"), ("{part}", "007", "07"), ("{part}", "100", "100"),
    ("{part}", "Prologue", "Prologue"), ("{part}", "1-3", "1-3"), ("{part:0}", "2", "2"), ("{part:0}", "02", "2"),
    ("{Part:1}", "2", "02"), ("{part:2}", "2.5", "002.5"), ("{part:2}", "1234", "1234"), ("{part:1}", "", "Tale"),
    ("{part:1}", "2", "02"), ("{part:1}", "10", "10"), ("{part:2}", "2", "002"), ("{Part:3}", "1.5", "0001.5")])
def test_zeros_in_front_of_a_part(pattern, part, result):
    assert name(pattern + " - {title}", part=part, title="Tale") == (f"{result} - Tale" if part else "Tale")


def test_a_series_decides_how_many_zeros():
    def digits(*parts, series="Saga"):
        return naming.Digits((series, part, part) for part in parts)

    def made(digits, part="2", series="saga"):
        return file_name("{part}", book(series=series, part=part), Path("C:/a"), digits=digits)
    assert made(digits("1", "99")) == "02" and made(digits("1", "100")) == "002" and made(digits("1", "100.5"), "1.5") == "001.5"
    assert made(digits("1", "100"), series="Other") == "02"
    assert made(digits(*(f"1.{number}" for number in range(100)))) == "002"       # a hundred books
    assert made(digits(*["1"] * 100)) == "02"               # the same one, from the list and the library
    folder = OutputFolder(str(Path("C:/a/{series}/{part:0} {part}").absolute()), digits("100"))
    assert folder.of(book(series="Saga", part="2")).name == "2 002"


def test_an_unknown_form_of_a_part():
    for wrong in ("{part:x}", "{part:00}", "{part:000}", "{part:10}", "{part:-1}", "{part:}", "{title:00}"):
        assert naming.problem(wrong + "{title}").startswith(f"{wrong} is not known.")
    assert not naming.problem("{part:1} - {title}") and "cannot have :" in naming.problem("{title}: {part:1}")
    assert naming.problem("{part:000} - {title}") == "{part:000} is not known. Write {part:2} for a part such as 001."


def test_a_converted_file_keeps_its_name_when_the_series_grows(tmp_path):
    made = MadeStore(tmp_path)
    one = book(tmp_path / "a.m4b", title="Tale", series="Saga", part="2")
    (tmp_path / "a.m4b").touch()

    def target(*parts):
        digits = naming.Digits(("Saga", part, part) for part in parts)
        return plan_targets([one], tmp_path / "out", OpusSettings(), made=made,
                            name_of=lambda *given: file_name("{series} {part} - {title}", *given, digits))[0]
    first = target("2")
    assert first.name == "Saga 02 - Tale.m4b"
    first.parent.mkdir()
    first.touch()
    made.remember(one, first)
    made.give_name(first)
    assert target("2", "100") == first
    plan, = renaming.plan([renaming.Item(one, first)], "{series} {part} - {title}", {first.parent: [first.name]},
                          naming.Digits([("Saga", "100", "x")]))
    assert plan.path.name == "Saga 002 - Tale.m4b"


def test_a_value_is_taken_as_it_is():
    """Its own brackets and dashes are no part of the pattern, and neither is a placeholder in it."""
    assert name("{title} - {series}", title="A - (B) [", series="") == "A - (B) ["
    assert name("{title} ({author})", title="{author} #", author="x{title}") == "{author} # (x{title})"
    assert name("{title}", title="What: is/this? <1|2>*") == "What is this 1 2"
    assert name("{title}", title="\ue000\ue001 a\x00b") == "a b"


@pytest.mark.parametrize("text, result", [
    ("CON", "CON_"), ("nul.txt", "nul_.txt"), ("Com1", "Com1_"), ("Console", "Console"), ("..\\..", ""), ("../../x", "x"),
    ("...", ""), (" a. . ", "a"), (".hidden", "hidden"), ("x" * 500, "x" * 80), ("\u6f22" * 500, "\u6f22" * 66)])
def test_names_that_a_system_does_not_take(tmp_path, text, result):
    folder = OutputFolder(str(tmp_path / "{author}")).of(book(author=text))
    assert folder == (tmp_path / result if result else tmp_path)


def test_folders(tmp_path):
    place = OutputFolder(str(tmp_path / "{author}" / "{series}" / "{part} - {title}"))
    assert place.root == tmp_path and place.of(book(**FULL)) == tmp_path / "Ann B" / "Saga" / "02 - The Tale"
    assert place.of(book(title="T", author="A")) == tmp_path / "A" / "T"       # no level without a name
    assert place.of(book("the file.mp3")) == tmp_path / "the file"              # as the list shows a book without a title
    for bad in ("..", "..\\..", "/", "C:\\", "..", ". .", "\\\\server\\x"):
        found = OutputFolder(str(tmp_path / "{author}" / ".." / "{title}")).of(book(title=bad, author=bad))
        assert found == tmp_path or tmp_path in found.parents and ".." not in found.parts
    assert OutputFolder(str(tmp_path / "{who}")).of(book()) == tmp_path / "{who}"
    assert naming.unknown("{who} {title}") == ["{who}"] and not naming.has_places("{who}")
    assert not OutputFolder("{author}").root.is_absolute()


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows has a limit for the whole path")
def test_long_paths():
    root = "C:\\" + "r" * 100
    long = book(author="a" * 300, series="s" * 300, title="t" * 300)
    folder = OutputFolder(root + "\\{author}\\{series}").of(long, "n" * 40 + ".m4b")
    assert len(str(folder)) + 1 + 44 + naming._ROOM <= 260 and len(folder.parts) == 4
    made = file_name("{title}", long, Path("C:\\" + "r" * 180), ".m4b")
    assert 20 <= len(made) and 184 + len(made) + 4 + naming._ROOM <= 260


def test_a_pattern_that_cannot_be_used():
    assert naming.problem("{titel}") == "{titel} is not known."
    assert "needs a placeholder" in naming.problem("Book") and "/" in naming.problem("{author}/{title}")
    assert not any(map(naming.problem, naming.FILE_NAMES))


# ---------------------------------------------------------------- where converted books go

def test_targets_in_folders_from_tags(tmp_path):
    made, place = MadeStore(tmp_path / "data"), OutputFolder(str(tmp_path / "Out" / "{author}"))
    one, two = book(tmp_path / "x" / "a.mp3", author="Ann"), book(tmp_path / "y" / "a.mp3", author="Ann")

    def plan(*books, folder_of=place.of, root=place.root, **more):
        return [path.relative_to(tmp_path / "Out").as_posix()
                for path in plan_targets(books, root, OpusSettings(), made=made, folder_of=folder_of, **more)]
    for path in (one.path, two.path):
        path.parent.mkdir()
        path.write_bytes(b"x")
    assert plan(one, two) == ["Ann/a.m4b", "Ann/a (2).m4b"]
    (tmp_path / "Out" / "Ann").mkdir(parents=True)
    (tmp_path / "Out" / "Ann" / "a.m4b").write_bytes(b"x")
    made.remember(one, tmp_path / "Out" / "Ann" / "a.m4b")
    one.set("author", "Another")        # the finished book stays where it is, or it would be there twice
    assert plan(one, two) == ["Ann/a.m4b", "Ann/a (2).m4b"] == plan(one, two, again=True)
    # Without placeholders, only the usual place counts, as before.
    assert plan(one, folder_of=None) == ["a.m4b"]


def test_next_to_the_original(tmp_path):
    made, one = MadeStore(tmp_path / "data"), book(tmp_path / "a.mp3")
    one.path.write_bytes(b"x")

    def target(settings=OpusSettings()):
        return plan_targets([one], "", settings, engine.NEXT_TO, made=made)[0].name
    assert target() == "a (Audiothecary).m4b"
    (tmp_path / "a (Opus).m4b").write_bytes(b"x")       # from an older version, also without its memory
    assert target() == "a (Opus).m4b" and target(AacSettings()) == "a (Audiothecary).m4b"
    made.remember(one, tmp_path / "a (Opus).m4b")
    assert target() == "a (Opus).m4b" and target(AacSettings()) == "a (Audiothecary).m4b"
    (tmp_path / "a (2) (AAC).m4b").write_bytes(b"x")
    made.remember(one, tmp_path / "a (2) (AAC).m4b")
    assert target(AacSettings()) == "a (2) (AAC).m4b"
    (tmp_path / "a (Audiothecary).m4b").write_bytes(b"x")
    assert target() == "a (Audiothecary).m4b"
    assert [path.name for path, _ in find_books([tmp_path])][-1] == "a.mp3"
    assert "a (Audiothecary).m4b" not in [path.name for path, _ in find_books([tmp_path])]


def test_a_converted_file_with_a_name_from_tags(tmp_path):
    made, one = MadeStore(tmp_path / "data"), book(tmp_path / "a.mp3")
    one.path.write_bytes(b"x")
    old, new = tmp_path / "a (Audiothecary).m4b", tmp_path / "Tale (Audiothecary).m4b"
    made.remember(one, old)
    new.write_bytes(b"x")
    made.move(old, new)
    made = MadeStore(tmp_path / "data")
    assert plan_targets([one], "", OpusSettings(), engine.NEXT_TO, made=made) == [new]
    assert [path.name for path, _ in find_books([tmp_path], is_made=made.is_beside)] == ["a.mp3"]
    assert plan_targets([one], tmp_path, OpusSettings(container="opus"), made=made) == [tmp_path / "a.opus"]
    # The original gets another name.
    one.path.rename(tmp_path / "b.mp3")
    made.move(one.path, tmp_path / "b.mp3")
    assert MadeStore(tmp_path / "data").target(book(tmp_path / "b.mp3")) == new
    assert made.is_beside(new) and not made.belongs_to_another(new, book(tmp_path / "b.mp3"))


# ---------------------------------------------------------------- new names for files

def renames(folder, books, pattern="{title}", keeps=""):
    items = [renaming.Item(one, one.path, keeps) for one in books]
    return renaming.plan(items, pattern, renaming.look(items) if items else {})


def make(folder, *names):
    for one in names:
        (folder / one).write_bytes(one.encode())


def files(folder):
    return {path.name: path.read_bytes().decode() for path in folder.iterdir()}


def test_side_files_go_along(tmp_path):
    make(tmp_path, "a.m4b", "a.cue", "A.JPG", "a.metadata.json", "a.epub", "a2.cue", "cover.jpg", "a (old).txt", "b.m4b", "b.mp3",
         "b.cue")
    one, two = renames(tmp_path, [book(tmp_path / "a.m4b", title="New"), book(tmp_path / "b.m4b", title="Other")])
    assert {(old.name, new.name) for old, new in one.moves} == {
        ("a.m4b", "New.m4b"), ("a.cue", "New.cue"), ("A.JPG", "New.JPG"), ("a.metadata.json", "New.metadata.json")}
    assert one.path.name == "New.m4b"
    assert [new.name for _, new in two.moves] == ["Other.m4b"]      # the cue can be that of the mp3
    renaming.carry_out(one.moves)
    there = files(tmp_path)
    assert there["New.m4b"] == "a.m4b" and there["New.cue"] == "a.cue" and there["cover.jpg"] == "cover.jpg"
    renaming.carry_out([(new, old) for old, new in one.moves])
    assert all(name == content for name, content in files(tmp_path).items())


@pytest.mark.parametrize("there", ["New.m4b", "NEW.M4B", "new.cue"])
def test_a_name_that_is_taken(tmp_path, there):
    make(tmp_path, "a.m4b", "a.cue", there)
    one, = renames(tmp_path, [book(tmp_path / "a.m4b", title="New")])
    assert not one.moves and one.why.startswith("There is already a file called New.") and one.path.name == "a.m4b"


def test_two_books_that_would_get_the_same_name(tmp_path):
    make(tmp_path, "a.m4b", "b.m4b", "c.m4b", "d.m4b", "Same.m4b")
    titles = {"a": "New", "b": "NEW", "c": "Caf\u00e9", "d": "Cafe\u0301", "Same": "Same"}
    found = renames(tmp_path, [book(tmp_path / f"{stem}.m4b", title=title) for stem, title in titles.items()])
    assert [bool(one.moves) for one in found] == [False] * 5
    assert all(one.why.startswith("Another book would also be called") for one in found[:4]) and not found[4].why
    # In different folders, that is fine.
    for number in "12":
        (tmp_path / number).mkdir()
        make(tmp_path / number, "a.m4b")
    assert all(one.moves for one in renames(tmp_path, [book(tmp_path / n / "a.m4b", title="New") for n in "12"]))


def test_what_keeps_its_name(tmp_path):
    make(tmp_path, "a.m4b", "b (Audiothecary).m4b")
    nothing, dots = renames(tmp_path, [book(tmp_path / "a.m4b"), book(tmp_path / "a.m4b", title="...")])
    assert nothing.why == "It has no title." and dots.why == "Its tags give no name."
    one, = renames(tmp_path, [book(tmp_path / "b (Audiothecary).m4b", title="b")], keeps=" (Audiothecary)")
    assert not one.moves and not one.why


def test_only_upper_and_lower_case(tmp_path):
    make(tmp_path, "tale.m4b", "tale.cue")
    one, = renames(tmp_path, [book(tmp_path / "tale.m4b", title="Tale")])
    renaming.carry_out(one.moves)
    assert sorted(files(tmp_path)) == ["Tale.cue", "Tale.m4b"]


@pytest.mark.parametrize("links", [True, False])
def test_a_file_that_came_in_the_meantime_is_never_replaced(tmp_path, monkeypatch, links):
    if not links:
        monkeypatch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(PermissionError("no links here")))
    for system in ("win32", "linux"):
        monkeypatch.setattr(sys, "platform", system)
        folder = tmp_path / system
        folder.mkdir()
        make(folder, "a.m4b", "a.cue", "a.txt")
        one, = renames(folder, [book(folder / "a.m4b", title="New")])
        make(folder, "New.txt")
        before = files(folder)
        with pytest.raises(FileExistsError):
            renaming.carry_out(one.moves)
        assert files(folder) == before      # and what had its new name already has the old one again
        (folder / "New.txt").unlink()
        (folder / "a.cue").unlink()         # one that is gone is no reason to stop
        assert len(renaming.carry_out(one.moves)) == 2 and sorted(files(folder)) == ["New.m4b", "New.txt"]
        with pytest.raises(OSError):
            renaming.carry_out(one.moves)


@pytest.mark.skipif(sys.platform != "win32", reason="Only Windows keeps the name of an open file")
def test_a_file_that_is_still_read(tmp_path):
    """A virus scanner or the app itself can have a file open that was just written."""
    make(tmp_path, "a.m4b")
    one, = renames(tmp_path, [book(tmp_path / "a.m4b", title="New")])
    held = open(tmp_path / "a.m4b", "rb")
    threading.Timer(0.4, held.close).start()
    renaming.carry_out(one.moves)
    assert files(tmp_path) == {"New.m4b": "a.m4b"}
    with open(tmp_path / "New.m4b", "rb"), pytest.raises(PermissionError) as error:
        renaming.carry_out([(tmp_path / "New.m4b", tmp_path / "a.m4b")])
    assert str(tmp_path) not in renaming.why_not(error.value) and renaming.why_not(error.value).endswith(".")


CUE = 'REM "a.m4b"\r\nPERFORMER "J\u00f6rg"\r\n  FILE "{}" MP4\n  TRACK 01 AUDIO\r\n    TITLE "a.m4b"\r\n'


@pytest.mark.parametrize("coding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_a_cue_names_the_new_file(tmp_path, coding):
    make(tmp_path, "a.m4b", "a.cue", "disc.cue", "other.cue", "a.mp3")
    before = CUE.format("a.m4b").encode(coding)
    (tmp_path / "a.cue").write_bytes(before)
    (tmp_path / "disc.cue").write_bytes(b"FILE a.m4b MP4")       # another name, and without quotes
    others = CUE.format("a.mp3").encode(coding), CUE.format("A.m4b").encode(coding)
    (tmp_path / "other.cue").write_bytes(others[0])
    one, = renames(tmp_path, [book(tmp_path / "a.m4b", title="Caf\u00e9 & \\1")])
    new = one.path.name
    done = renaming.carry_out(one.moves)
    # The .mp3 has the same name, so the .cue keeps its own, but it still names the right file.
    assert (tmp_path / "a.cue").read_bytes() == CUE.format(new).encode(coding)
    assert (tmp_path / "disc.cue").read_bytes().decode() == f"FILE {new} MP4"
    assert (tmp_path / "other.cue").read_bytes() == others[0]
    renaming.carry_out([(new, old) for old, new in done])
    assert (tmp_path / "a.cue").read_bytes() == before and (tmp_path / "disc.cue").read_bytes() == b"FILE a.m4b MP4"
    assert not list(tmp_path.glob("*.part"))


def test_a_cue_that_cannot_be_changed_keeps_everything(tmp_path, monkeypatch):
    make(tmp_path, "a.m4b", "a.cue")
    (tmp_path / "a.cue").write_bytes(CUE.format("a.m4b").encode("cp1252"))
    (tmp_path / "0.cue").write_bytes(b'FILE "a.m4b" MP4')
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    one, = renames(tmp_path, [book(tmp_path / "a.m4b", title="\u6f22")])      # not in the letters of that file
    with pytest.raises(OSError) as error:
        renaming.carry_out(one.moves)
    assert renaming.why_not(error.value) == "Its .cue file cannot hold the new name."
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


def test_a_converted_file_with_a_name_from_tags_is_not_what_replacing_makes(tmp_path):
    make(tmp_path, "a.m4b", "New (Audiothecary).m4b")
    made, one = MadeStore(tmp_path / "data"), book(tmp_path / "a.m4b", title="New")
    made.remember(one, tmp_path / "a (Audiothecary).m4b")
    made.move(tmp_path / "a (Audiothecary).m4b", tmp_path / "New (Audiothecary).m4b")
    plan = lambda where: engine.plan_targets([one], "", engine.OpusSettings(), where, made=made)[0].name
    assert plan(engine.NEXT_TO) == "New (Audiothecary).m4b" and plan(engine.REPLACE) == "a.m4b"


def test_many_names_at_once_in_one_folder(tmp_path):
    """Several books are updated together, and each looks at every .cue there."""
    names = [f"{n}.{ending}" for n in range(30) for ending in ("m4b", "cue")]
    make(tmp_path, *names)
    for n in range(30):
        (tmp_path / f"{n}.cue").write_text(f'FILE "{n}.m4b" MP4')
    plans = renames(tmp_path, [book(tmp_path / f"{n}.m4b", title=f"Tale {n}") for n in range(30)])
    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(lambda one: renaming.carry_out(one.moves), plans))
    assert all((tmp_path / f"Tale {n}.cue").read_text() == f'FILE "Tale {n}.m4b" MP4' for n in range(30))
    assert len(list(tmp_path.iterdir())) == 60
