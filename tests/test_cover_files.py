"""Where the covers are kept that were chosen for books."""

from pathlib import Path

from converter.audio import engine
from converter.books.edits import EditStore


def book(name, cover, size=5):
    new = engine.Book(Path(f"C:/books/{name}.mp3"), size=size)
    if cover:
        new.set_cover(cover)
    return new


def pictures(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("cover-*"))


def test_covers_have_a_folder(tmp_path):
    store = EditStore(tmp_path)
    one, two, three = book("1", b"same"), book("2", b"same"), book("3", b"other")
    store.remember([one, two, three])
    assert len(pictures(tmp_path)) == 2 and all(name.startswith("covers/") for name in pictures(tmp_path))
    # It stays as long as any book uses it.
    store.forget(one)
    three.undo_edits()
    store.remember([three])
    assert len(pictures(tmp_path)) == 1
    again = book("2", None)
    EditStore(tmp_path).apply(again)
    assert again.new_cover == b"same"
    store.forget(two)
    assert not pictures(tmp_path)


def test_loose_covers_move_there(tmp_path, monkeypatch):
    store = EditStore(tmp_path)
    store.remember([book("1", b"a"), book("2", b"b")])
    for path in (tmp_path / "covers").iterdir():
        path.rename(tmp_path / path.name)       # as in older versions
    (tmp_path / "cover-mine.jpg").write_bytes(b"x")
    before = (tmp_path / "edits.json").read_bytes()

    with monkeypatch.context() as locked:
        locked.setattr("converter.books.pictures.os.replace", lambda *args: (_ for _ in ()).throw(OSError("in use")))
        store = EditStore(tmp_path)
        assert store.moved == 0
        same = book("1", None)
        store.apply(same)
        assert same.new_cover == b"a"           # it is found where it is
    store = EditStore(tmp_path)
    assert store.moved == 2 and EditStore(tmp_path).moved == 0
    assert (tmp_path / "edits.json").read_bytes() == before
    assert [name.startswith("covers/") for name in pictures(tmp_path)] == [False, True, True]
    same = book("2", None)
    store.apply(same)
    assert same.new_cover == b"b"
    store.remember([book("1", None), book("2", None)])
    assert pictures(tmp_path) == ["cover-mine.jpg"]     # a file of somebody else
