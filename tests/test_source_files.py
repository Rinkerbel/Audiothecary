"""Tests for the files of the lookup sources. They use a server on this computer, never GitHub."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

import lookup
import source_files
import sources
from source_files import INDEX, WRITTEN, sha256
from sources import audnexus, yenpress

OWN = Path(sources.__file__).parent
THREE = ["Audnexus", "Yen Press", "Seven Seas"]
YEN = "yenpress.py"


def made(version, name="Yen Press", needs=1, extra=""):
    return (f"from lookup import Source\nclass A(Source):\n    name = {name!r}\n"
            f"    version = {version}\n    needs = {needs}\n    hosts = ['https://x.test']\n"
            f"{extra}\nsource = A()\n").encode()


@pytest.fixture
def offer(tmp_path):
    def offer(data, name=YEN):
        offer.log.clear()
        return source_files.offer(offer.folder, name, data, sha256(data), offer.log.append)
    offer.folder, offer.log = tmp_path / "sources", []
    return offer


def test_offering_files(offer):
    file, log = offer.folder / YEN, offer.log
    assert offer(made(2)) and file.read_bytes() == made(2)
    assert "Saved the lookup source Yen Press, version 2" in log[0]
    assert not offer(made(2)) and not log
    found = sources.load(offer.folder, log.append)
    assert list(found) == THREE and not log
    assert found["Yen Press"].version == 2 and found["Audnexus"] is audnexus.source
    assert not offer(made(1)) and not log                       # an older app
    assert offer(made(3)) and log == ["Updated the lookup source Yen Press to version 3"]
    assert file.read_bytes() == made(3) and len(list(offer.folder.iterdir())) == 2
    assert not offer(made(4, needs=lookup.INTERFACE + 1)) and "newer version of the app" in log[0]


def test_changed_and_deleted_files_stay_so(offer):
    file, log = offer.folder / YEN, offer.log
    offer(made(3))
    changed = made(3) + b"# mine\n"
    file.write_bytes(changed)
    assert not offer(made(3)) and not log
    assert not offer(made(4)) and "version 4" in log[0] and "is kept" in log[0]
    assert file.read_bytes() == changed
    sources.load(offer.folder, log.append)
    assert "Added the lookup source Yen Press" in log[-1]
    file.unlink()
    assert not offer(made(5)) and not file.exists() and not log
    assert list(sources.load(offer.folder)) == ["Audnexus", "Seven Seas"]
    (offer.folder / WRITTEN).write_text(json.dumps({name: "" for name in source_files.FILES}))
    assert sources.load(offer.folder) == {}


def test_a_lost_or_damaged_record(offer):
    offer(made(5))
    (offer.folder / WRITTEN).write_text("[1")
    assert not offer(made(6)) and "is kept" in offer.log[0]
    assert not offer(made(5)) and offer(made(6))                # the same file is known again


def test_wrong_files_are_refused(tmp_path):
    for name, expected in ((YEN, "0" * 64), ("../yenpress.py", sha256(made(5))),
                           ("__init__.py", sha256(made(5))), ("a.exe", sha256(made(5)))):
        with pytest.raises(ValueError):
            source_files.offer(tmp_path / "sources", name, made(5), expected)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("data", [made(9, extra="1 / 0"), made(9, needs=lookup.INTERFACE + 1)])
def test_the_app_has_its_own_when_a_file_fails(tmp_path, data):
    (tmp_path / YEN).write_bytes(data)
    log = []
    assert sources.load(tmp_path, log.append)["Yen Press"] is yenpress.source
    assert "inside the app is used instead" in log[0]


def test_the_packed_app_writes_its_sources(tmp_path, monkeypatch):
    folder, log = tmp_path / "sources", []
    source_files.offer_own(folder, log.append)
    assert not folder.exists() and not log                      # not packed
    packed = tmp_path / "packed" / "source-files"
    packed.mkdir(parents=True)
    for file in source_files.FILES:
        (packed / file).write_bytes((OWN / file).read_bytes())
    monkeypatch.setattr(sys, "_MEIPASS", str(packed.parent), raising=False)
    source_files.offer_own(folder, log.append)
    assert len(log) == 3 and {f.name for f in folder.glob("*.py")} == set(source_files.FILES)
    log.clear()
    (folder / "mine.py").write_text(
        "from sources.sevenseas import SevenSeas\nclass Mine(SevenSeas):\n    name = 'Mine'\n"
        "source = Mine()")
    found = sources.load(folder, log.append)
    assert list(found) == [*THREE, "Mine"] and len(log) == 1
    assert found["Audnexus"] is not audnexus.source
    (tmp_path / "file").write_text("")
    log.clear()
    source_files.offer_own(tmp_path / "file", log.append)
    assert len(log) == 3 and "cannot be saved" in log[0]
    assert list(sources.load(tmp_path / "file")) == THREE


@pytest.fixture
def github(monkeypatch):
    """files has what the server knows, and asked the requests that came in."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            running.asked.append((self.path, dict(self.headers)))
            data = running.files.get(self.path.removeprefix("/main/"))
            if isinstance(data, str):
                self.send_response(302)
                self.send_header("Location", data)
            else:
                self.send_response(404 if data is None else 200)
            self.end_headers()
            self.wfile.write(data if isinstance(data, bytes) else b"")

        def log_message(self, *_):
            pass

    def put(name, data, **other):
        running.index[name] = {"version": source_files.number(data, "version"), "needs": 1,
                               "sha256": sha256(data), **other}
        running.files.update({name: data, INDEX: json.dumps(running.index).encode()})

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    running.asked, running.files, running.index, running.put = [], {}, {}, put
    monkeypatch.setattr(source_files, "PLACE", f"http://127.0.0.1:{running.server_port}/main/")
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield running
    running.shutdown()
    running.server_close()


@pytest.fixture
def update(offer):
    def update():
        update.log, update.debug = [], []
        return source_files.update(offer.folder, update.log.append, update.debug.append)
    return update


def test_updating_from_github(offer, github, update):
    offer(made(1))
    github.put(YEN, made(3))
    github.put("other.py", made(1, "Other"))
    assert update() and not update.debug
    assert update.log[0] == "Updated the lookup source Yen Press to version 3" and len(update.log) == 2
    assert list(sources.load(offer.folder)) == [*THREE, "Other"]
    path, headers = github.asked[0]
    assert path == "/main/index.json" and set(headers) <= {"Accept-Encoding", "Host", "User-Agent",
                                                            "Connection"}
    github.asked.clear()
    assert not update() and len(github.asked) == 1 and not update.log       # only the list

    (offer.folder / "other.py").unlink()
    (offer.folder / YEN).write_bytes(made(3) + b"# mine")
    github.put(YEN, made(4))
    assert not update() and "is kept" in update.log[0] and not update.debug
    assert not (offer.folder / "other.py").exists()
    assert (offer.folder / YEN).read_bytes() == made(3) + b"# mine"


def test_updates_that_fail_are_only_for_the_debug_log(offer, github, update, monkeypatch):
    offer(made(1))
    fails = lambda part: (not update() and not update.log and len(update.debug) == 1
                          and part in update.debug[0])
    assert fails("404")
    for index, part in ((b"{", "JSON"), (b"[]", "not a list of files"), (b"\xff", "Unicode"),
                        (b'{"yenpress.py": 1}', "TypeError"), (b'{"yenpress.py": {}}', "KeyError"),
                        (b" " * (source_files.MOST + 1), "too large"),
                        ("http://127.0.0.1:1/index.json", "302")):
        github.files[INDEX] = index
        assert fails(part), update.debug
    github.put(YEN, made(2), sha256="0" * 64)
    assert fails("not the expected file")
    github.index.clear()
    for name in ("../evil.py", "a/b.py", "c:\\x.py", "x.exe", "__init__.py", "https://x.test/a.py"):
        github.index.clear()
        github.put(name, made(2))
        assert fails("not a name")
    assert {f.name for f in offer.folder.iterdir()} == {YEN, WRITTEN}
    assert (offer.folder / YEN).read_bytes() == made(1)
    monkeypatch.setattr(source_files, "PLACE", "http://127.0.0.1:1/")
    assert fails("URLError")


def test_a_source_for_a_newer_app(offer, github, update):
    offer(made(1))
    github.put(YEN, made(2), needs=lookup.INTERFACE + 1)
    assert not update() and "needs a newer version of the app" in update.log[0]
    assert len(github.asked) == 1
    github.put("broken.py", b"1 / 0")                           # the others still work
    github.put(YEN, made(2))
    assert update() and list(sources.load(offer.folder)) == THREE


def test_the_index_fits_the_files(tmp_path):
    """If this fails, raise the version of the source and run: python source_files.py"""
    index = json.loads((OWN / INDEX).read_text("utf-8"))
    assert index == source_files.make_index(OWN) and set(index) >= set(source_files.FILES)
    assert source_files.PLACE.startswith("https://raw.githubusercontent.com/")
    (tmp_path / YEN).write_bytes(made(1))
    source_files.main(tmp_path)
    (tmp_path / YEN).write_bytes(made(1) + b"# changed")
    with pytest.raises(SystemExit, match="raise its version"):
        source_files.main(tmp_path)
    (tmp_path / YEN).write_bytes(made(2))
    source_files.main(tmp_path)
    assert json.loads((tmp_path / INDEX).read_text())[YEN]["version"] == 2
