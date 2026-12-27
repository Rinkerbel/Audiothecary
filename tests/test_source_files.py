"""Tests for the files of the lookup sources. They use a server on this computer, never GitHub."""

import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))

from converter.online import lookup, source_files
from pack_sources import pack
from converter.online.source_files import INDEX, about, install

OWN = Path(__file__).parents[1] / "sources"
YEN = "yenpress.py"


def made(version, name="Yen Press", needs=1, extra="", address=""):
    return (f"from lookup import Source\nclass A(Source):\n    name = {name!r}\n"
            f"    version = {version}\n    needs = {needs}\n    update_url = {address!r}\n"
            f"    hosts = ['https://x.test']\n{extra}\nsource = A()\n").encode()


@pytest.fixture
def folder(tmp_path, own_modules):
    folder = tmp_path / "sources"
    folder.mkdir()
    return folder


def offer(data, file=YEN, old=1):
    return source_files.Offer(file, about(data).name, about(data).version, old, "", data)


def test_reading_a_file_without_running_it():
    text = b"""raise SystemExit
class Other: name = "no"
class Mine(Other):
    name, x = "no", 1
    name = "Mine"
    version = "3"
    needs = 2
    update_url = ("https://x.test/"
                  "mine.py")
source = Mine()
"""
    assert about(text) == source_files.About("Mine", 1, 2, "https://x.test/mine.py")
    for bad in (b"def (", b"\0", b"", b"source = 1", b"source = A()", b"<html>"):
        assert about(bad) == source_files.About()


def test_loading(folder):
    (folder / "base.py").write_bytes(made(2, "Base"))
    (folder / "mine.py").write_text("from sources.base import A\nclass Mine(A):\n    name = 'Mine'\n"
                                    "source = Mine()")
    (folder / "bad.py").write_bytes(made(1, extra="1 / 0"))
    (folder / "newer.py").write_bytes(made(1, needs=lookup.INTERFACE + 1))
    log, problems = [], {}
    found = source_files.load(folder, log.append, problems)
    assert list(found) == ["Base", "Mine"] and found["Base"].version == 2 and len(log) == 4
    assert "ZeroDivisionError" in problems["bad.py"] and "line 8" in problems["bad.py"]
    assert "newer version of the app" in problems["newer.py"]
    assert len(list(folder.iterdir())) == 4                     # nothing else was made
    (folder / "base.py").write_bytes(made(3, "Base"))
    source_files.forget()
    assert source_files.load(folder)["Base"].version == 3
    assert source_files.load(folder / "missing") == {}


def test_installing(folder):
    known, file = {}, folder / YEN
    install(folder, offer(made(1), old=None), known)
    assert file.read_bytes() == made(1) and known[YEN][0] == 1
    file.write_bytes(made(1) + b"# mine")
    install(folder, offer(made(2)), known)
    install(folder, offer(made(3)), known)
    assert file.read_bytes() == made(3) and known[YEN][0] == 3
    assert (folder / (YEN + ".old")).read_bytes() == made(1) + b"# mine"        # still there
    assert (folder / (YEN + ".old2")).read_bytes() == made(2)
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    with pytest.raises(ValueError, match="ZeroDivisionError"):
        install(folder, offer(made(4, extra="1 / 0")), known)
    with pytest.raises(ValueError):
        install(folder, offer(b"1 / 0", "new.py", None), known)
    assert before == {path.name: path.read_bytes() for path in folder.iterdir()}
    assert known[YEN][0] == 3 and source_files.load(folder)["Yen Press"].version == 3


@pytest.fixture
def github(monkeypatch):
    """files has what the server knows, and asked the requests that came in."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            running.asked.append((self.path, dict(self.headers)))
            data = running.files.get(self.path[1:])
            if data == "slow":
                running.wait.wait(5)
            if isinstance(data, str):
                self.send_response(302)
                self.send_header("Location", data)
            else:
                self.send_response(404 if data is None else 200)
            self.end_headers()
            self.wfile.write(data if isinstance(data, bytes) else b"")

        def log_message(self, *_):
            pass

    running = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    running.asked, running.files, running.wait = [], {INDEX: b"[]"}, threading.Event()
    running.address = f"http://127.0.0.1:{running.server_port}/"
    monkeypatch.setattr(source_files, "PLACE", running.address)
    monkeypatch.setattr(source_files, "SCHEMES", ("http",))
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield running
    running.wait.set()
    running.shutdown()
    running.server_close()


@pytest.fixture
def check(folder, github):
    """Checks one file, yenpress.py. The state of it, or of all files."""
    def check(every=False, online=True):
        problems = {}
        source_files.forget()
        source_files.load(folder, problems=problems)
        check.debug = []
        states, check.remark, check.known = source_files.check(
            folder, check.known, problems, online, check.debug.append)
        return states if every else next((s for s in states if s.file == YEN), None)
    check.known = {}
    return check


def test_every_status(folder, github, check, monkeypatch):
    file, mine = folder / YEN, lambda n, **more: made(n, address=github.address + YEN, **more)
    file.write_bytes(made(1))
    assert check().status == "No update address"
    file.write_bytes(mine(1))
    assert check(online=False).status == "Not checked" and not github.asked[1:]
    state = check()
    assert state.status == "Update address not reachable (error 404)" and not state.offer
    assert not state.broken and "404" in check.debug[0]
    github.files[YEN] = b"<html>"
    assert check().status == "Answer is not a source file"
    github.files[YEN] = b" " * (source_files.MOST + 1)
    assert "too large" in check().status
    github.files[YEN] = mine(1)
    state = check()
    assert (state.name, state.version, state.status) == ("Yen Press", 1, "Up to date")
    assert set(github.asked[-1][1]) <= {"Accept-Encoding", "Host", "User-Agent", "Connection"}
    github.files[YEN] = mine(3)
    state = check()
    assert state.status == "Version 3 available" and state.offer.data == mine(3)
    assert state.offer.old == 1 and not state.offer.changed and file.read_bytes() == mine(1)
    file.write_bytes(mine(1).replace(b"\n", b"\r\n"))               # as Git writes it on Windows
    assert not check().offer.changed
    github.files[YEN] = mine(1)
    file.write_bytes(mine(1) + b"# mine")
    assert check().status == check(online=False).status == "You changed this file"
    github.files[YEN] = mine(4)
    state = check()
    assert state.status == "You changed this file, version 4 available" and state.offer.changed
    github.files[YEN] = mine(5, needs=lookup.INTERFACE + 1)
    state = check()
    assert "needs a newer version of this app" in state.status and not state.offer
    file.write_bytes(mine(1, extra="1 / 0"))
    state = check(online=False)
    assert state.broken and state.status.startswith("Cannot be loaded: ZeroDivisionError")
    github.files[YEN] = mine(6)                                     # that can be repaired
    state = check()
    assert state.broken and "version 6 available" in state.status.lower() and state.offer
    github.files[YEN] = made(7, address="http://other.test/yenpress.py")
    assert "later updates will come from other.test" in check().status


def test_addresses_that_do_not_answer(folder, github, check, monkeypatch):
    file = folder / YEN
    file.write_bytes(made(1, address="http://127.0.0.1:1/x.py"))
    assert check().status == "Update address not reachable (no connection)"
    monkeypatch.setattr(source_files, "PATIENCE", 0.3)
    github.files["slow.py"] = "slow"
    file.write_bytes(made(1, address=github.address + "slow.py"))
    assert check().status == "Update address not reachable (took too long)"
    github.files["moved.py"] = "ftp://127.0.0.1/x.py"
    file.write_bytes(made(1, address=github.address + "moved.py"))
    assert "is not an https address" in check().status
    github.files["moved.py"], github.files["there.py"] = github.address + "there.py", made(2)
    assert check().offer.version == 2
    monkeypatch.undo()
    for bad in ("http://x.test/x.py", "file:///c:/x.py", "x.py", "https://"):
        with pytest.raises(ValueError):
            source_files._check(bad)


def test_another_address(folder, github, check):
    """The user can choose where updates come from, also for a file that came with the app."""
    (folder / YEN).write_bytes(made(1, address=github.address + YEN))
    github.files["other.py"] = made(4, address="http://other.test/x.py")
    own = {YEN: github.address + "other.py"}
    states, *_ = source_files.check(folder, {}, {}, addresses=own)
    assert states[0].status == "Version 4 available" and states[0].address == own[YEN]
    assert states[0].usual == github.address + YEN
    states, *_ = source_files.check(folder / "none", {}, {}, newer={YEN: folder / YEN}, addresses=own)
    assert states[0].offer.version == 4
    states, *_ = source_files.check(folder / "none", {}, {}, newer={YEN: folder / YEN}, online=False)
    assert states[0].status.startswith("Came with") and states[0].address == github.address + YEN


def test_a_typed_address():
    assert source_files.update_address("  ") == ""
    assert source_files.update_address(" https://x.test/a.py ") == "https://x.test/a.py"
    assert source_files.update_address("https://github.com/a/b/blob/main/c/d.py") == (
        "https://raw.githubusercontent.com/a/b/main/c/d.py")
    for bad in ("http://x.test/a.py", "a.py", "file:///a.py"):
        with pytest.raises(ValueError):
            source_files.update_address(bad)


def test_default_sources_that_are_not_there(folder, github, check):
    assert check(every=True) == [] and not check.remark
    github.files[INDEX] = json.dumps([YEN]).encode()
    assert check() is None                                          # its file is not there
    github.files[YEN] = made(2)
    state = check()
    assert state.version is None and state.status == "Not installed, version 2 available"
    assert state.name == "Yen Press" and state.offer.old is None and not state.offer.deleted
    install(folder, state.offer, check.known)
    assert check().status == "No update address"
    (folder / YEN).unlink()
    assert check().offer.deleted
    for index in (b"{", b"{}", b"[1]", b'["../evil.py"]', b'["a/b.py"]', b'["x.exe"]', b"\xff",
                  b'["https://x.test/a.py"]', b'["__init__.py"]'):
        github.files[INDEX] = index
        github.asked.clear()
        assert check(every=True) == [] and len(github.asked) == 1
        assert "default sources could not be read" in check.remark and len(check.debug) == 1


def test_an_address_that_is_not_public(folder, github, check):
    """As for a repository that only its owner can see: one line, and nothing else is asked there."""
    del github.files[INDEX]
    for name in (YEN, "other.py"):
        (folder / name).write_bytes(made(1, address=github.address + name))
    (folder / "away.py").write_bytes(made(1, address=github.address.replace("127.0.0.1", "localhost") + "away.py"))
    states = {state.file: state.status for state in check(every=True)}
    assert states[YEN] == states["other.py"] == "Not checked" and "404" in states["away.py"]
    assert len(github.asked) == 2 and check.debug[0] == source_files.NOT_PUBLIC and len(check.debug) == 2
    assert check.remark == source_files.NOT_PUBLIC + "."


def test_the_sources_of_this_repository():
    files = sorted(path.name for path in OWN.glob("*.py"))
    included = json.loads((OWN / INDEX).read_text("utf-8"))
    assert included == [name for name in files if name not in (YEN, "sevenseas.py")] and len(included) == 5
    assert source_files.PLACE.startswith("https://raw.githubusercontent.com/")
    moved = "https://raw.githubusercontent.com/Rinkerbel/audiothecary-extra-sources/main/"
    for file in files:
        found = about((OWN / file).read_bytes())
        assert found.update_url == (source_files.PLACE if file in included else moved) + file and found.name and found.version >= 1
        assert found.needs <= lookup.INTERFACE


def test_the_zip_has_the_other_sources(tmp_path, own_modules):
    with zipfile.ZipFile(pack(tmp_path / "x.zip")) as packed:
        packed.extractall(tmp_path / "sources")
    log = []
    assert list(source_files.load(tmp_path / "sources", log.append)) == [
        "Seven Seas", "Yen Press"], log
