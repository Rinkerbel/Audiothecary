"""The lookup sources: Python files in the folder "sources" of the app, and newer ones for them.

The app comes with those in sources/index.json, and the user can add others. The version and address of a file are read
as text, so that one from elsewhere is only run after the user chose it.
"""

import ast
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import re
import sys
import traceback
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

# The packed app only has the modules of Python that are imported somewhere, so these are for sources.
import base64, csv, datetime, html.parser, unicodedata, xml.etree.ElementTree  # noqa: E401, F401

from converter import ROOT
from converter.online import lookup, sites

NOT_PUBLIC = "Newer lookup sources cannot be looked for, because their address is not public"
PLACE = "https://raw.githubusercontent.com/Rinkerbel/Audiothecary/main/sources/"
INDEX = "index.json"            # the names of the files that come with the app, there and in INCLUDED
INCLUDED = ROOT / "sources"
SCHEMES = ("https",)
NAME = re.compile(r"[a-z][a-z0-9_]{0,60}\.py")
PATIENCE = 20                   # seconds
MOST = 500_000                  # bytes in one file


# ---------------------------------------------------------------- loading

class _Loader(importlib.machinery.SourceFileLoader):
    """Does not keep compiled files in the folder of the user, or use old ones."""

    def get_code(self, name):
        return compile(self.get_data(self.path), self.path, "exec", dont_inherit=True)


class _Finder:
    """Finds sources and sources.name in the folder, also for a source that builds on another one."""
    folder = ROOT / "sources"
    newer = {}          # name of the file: the one that is used instead, see newer()

    @classmethod
    def find_spec(cls, name, path=None, target=None):
        if name == "sources":
            spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
            spec.submodule_search_locations = [str(cls.folder)]
            return spec
        file = name.removeprefix("sources.") + ".py"
        file = cls.newer.get(file, cls.folder / file)
        if name.startswith("sources.") and file.is_file():
            return importlib.util.spec_from_file_location(name, file,
                                                          loader=_Loader(name, str(file)))
        return None


sys.meta_path.insert(0, _Finder)
sys.modules["lookup"] = lookup      # the sources import it by this name, also those that are installed


def forget():
    """Read the files again the next time."""
    for name in [n for n in sys.modules if n == "sources" or n.startswith("sources.")]:
        del sys.modules[name]


def _read(path):
    """The source in a file of the folder. Raises an error if it does not work."""
    if about(path.read_bytes()).needs > lookup.INTERFACE:
        raise ValueError("it needs a newer version of the app")
    source = getattr(importlib.import_module(f"sources.{path.stem}"), "source", None)
    if not isinstance(source, lookup.Source) or not source.name:
        raise TypeError("it needs source = YourSource(), with a name")
    if not source.hosts or not isinstance(source.hosts, (tuple, list)):
        raise TypeError('hosts must be a list such as ["https://example.com"]')
    return source


def included(everything=False):
    """The files that come with the app. With everything, also the others that are next to its code."""
    try:
        names = json.loads((INCLUDED / INDEX).read_text("utf-8"))
    except (OSError, ValueError):
        return []
    return sorted(path for path in INCLUDED.glob("*.py") if everything or path.name in names)


def newer(folder, others, known, log=lambda text: None):
    """Those of the files others, which came with the app, that are used instead of the ones in the folder of the
    user, as {name: path}. Nothing in either folder changes.

    What the user changed, deleted or has in a newer version always counts. known is as in check, and learns which
    files are as their makers wrote them.
    """
    found = {}
    for path in others:
        mine, name = Path(folder) / path.name, path.name
        if not mine.is_file():
            if name in known:
                log(f"The lookup source {name} is not used, because you deleted it")
            else:
                found[name] = path
            continue
        old, new = mine.read_bytes(), path.read_bytes()
        now, seen = about(old), known.get(name, [0, ""])
        if _sha256(old) == _sha256(new):
            known[name] = [now.version, _sha256(new)]
        elif about(new).version > now.version and seen == [now.version, _sha256(old)]:
            found[name] = path
        else:
            log(f"The lookup source {name} is the one in your data folder, because it is newer or was changed")
    return found


def load(folder, log=lambda text: None, problems=None, newer=None, off=()):
    """The sources in the files of a folder, by name. The log says why one is left out.

    problems gets that too, as name of the file: text. newer has files to use instead, see newer(). off has the names of
    the files that the user turned off, which are not even run.
    """
    folder, found = Path(folder).resolve(), {}
    if _Finder.newer != (newer or {}):
        forget()
        _Finder.newer = newer or {}
    if folder != _Finder.folder:
        forget()
        _Finder.folder = folder
    files = {path.name: path for path in folder.glob("*.py")} | _Finder.newer
    for name, path in sorted(files.items()):
        if name in off:
            log(f"The lookup source {name} is turned off")
            continue
        try:
            source = _read(path)
        except (Exception, SystemExit) as error:
            place = traceback.extract_tb(error.__traceback__)
            line = next((f", line {p.lineno}" for p in reversed(place)
                         if p.filename == str(path)), "")
            text = f"{type(error).__name__}: {error}{line}"
            log(f"The lookup source {path.name} cannot be loaded: {text}")
            if problems is not None:
                problems[path.name] = text
        else:
            found[source.name] = source
            log(f"Added the lookup source {source.name}, version {source.version}, from {path.name}")
    return found


# ---------------------------------------------------------------- newer files

@dataclass
class About:
    """What a file says about its source."""
    name: str = ""
    version: int = 1
    needs: int = 1
    update_url: str = ""
    about: str = ""
    icon: str = ""


@dataclass
class Offer:
    """A file that the user can take."""
    file: str
    name: str
    version: int
    old: int | None     # the version that is there now, or None if there is none
    address: str
    data: bytes
    changed: bool = False       # whether the user changed the file that is there
    deleted: bool = False       # whether the user deleted it


@dataclass
class State:
    """How it is with one file."""
    file: str
    name: str
    version: int | None         # None: not installed
    address: str = ""
    status: str = ""
    broken: bool = False
    offer: Offer | None = None
    usual: str = ""             # the address in the file itself, also if the user chose another one
    about: str = ""             # both as the file says it
    icon: str = ""
    off: bool = False           # whether the user turned it off


def about(data):
    """Read an About from the text of a file, without running it."""
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError):
        return About()
    classes = {part.name: part for part in tree.body if isinstance(part, ast.ClassDef)}
    chosen = next((classes.get(getattr(part.value.func, "id", "")) for part in tree.body
                   if isinstance(part, ast.Assign) and isinstance(part.value, ast.Call)
                   and any(getattr(t, "id", "") == "source" for t in part.targets)), None)
    found = About()
    for part in chosen.body if chosen else []:
        if isinstance(part, ast.Assign) and isinstance(part.value, ast.Constant):
            for target in part.targets:
                name, value = getattr(target, "id", ""), part.value.value
                if name in ("name", "version", "needs", "update_url", "about", "icon") and (
                        type(value) is type(getattr(found, name))):
                    setattr(found, name, value)
    return found


def _sha256(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def update_address(text):
    """The address for updates that the user typed. An empty text is the usual one. Raises ValueError if it cannot be."""
    text = text.strip()
    page = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/(?:blob|raw)/(.+)", text)
    text = f"https://raw.githubusercontent.com/{page[1]}/{page[2]}" if page else text       # not the page that shows it
    if text:
        try:
            _check(text)
        except ValueError:
            raise ValueError("The address has to start with https:// and lead to the file itself.") from None
    return text


def _check(address):
    parts = urlsplit(address)
    if parts.scheme not in SCHEMES or not parts.hostname:
        raise ValueError("Update address is not an https address")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, address):
        _check(urljoin(request.full_url, address))
        return super().redirect_request(request, file, code, message, headers, address)


def _get(address):
    _check(address)
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=lookup._security()), _Redirects)
    request = urllib.request.Request(address, headers={"User-Agent": lookup.AGENT})
    with opener.open(request, timeout=PATIENCE) as answer:
        data = answer.read(MOST + 1)
    if len(data) > MOST:
        raise ValueError("Answer is not a source file, it is too large")
    return data


def _problem(error):
    """Why there is no answer, in a few words."""
    if isinstance(error, urllib.error.HTTPError):
        return f"Update address not reachable (error {error.code})"
    if isinstance(error, OSError):
        late = isinstance(getattr(error, "reason", error), TimeoutError)
        return f"Update address not reachable ({'took too long' if late else 'no connection'})"
    return str(error)


def _look(state, old, known, deleted, debug):
    """Ask the address of a file and complete its state. old is the data that is there, or None."""
    now, said = about(old or b""), []
    seen = known.get(state.file, [0, ""])
    try:
        data = _get(state.address)
        new = about(data)
        if not new.name:
            raise ValueError("Answer is not a source file")
    except Exception as error:
        debug(f"Did not look for a newer {state.file}: {type(error).__name__}: {error}")
        return _problem(error)
    state.name, state.about, state.icon = state.name or new.name, state.about or new.about, state.icon or new.icon
    if old and new.version == now.version:
        seen = known[state.file] = [new.version, _sha256(data)]
    changed = bool(old) and _is_changed(seen, now, old)
    if old and new.version <= now.version:
        return "You changed this file" if changed else "Up to date"
    if new.needs > lookup.INTERFACE:
        return f"Version {new.version} needs a newer version of this app"
    state.offer = Offer(state.file, new.name, new.version, state.version, state.address, data,
                        changed, deleted)
    said.append("You changed this file, version" if changed else "Version" if old else
                "Not installed, version")
    said.append(f"{new.version} available")
    later = sites.place(new.update_url).origin
    if old and later and state.usual in ("", state.address) and later.lower() != sites.place(state.address).origin.lower():
        said.append(f"(later updates will come from {later})")
    return " ".join(said)


def _is_changed(seen, now, data):
    return bool(seen[1]) and seen[0] == now.version and seen[1] != _sha256(data)


def check(folder, known, problems, online=True, debug=lambda text: None, newer=None, addresses=None, off=()):
    """The State of every file in the folder and of the default ones that are not there.

    addresses has those that the user chose for updates, as {name of the file: address}. off is as in load().
    known has the version and sha256 of files as their makers wrote them. Gives the states, a remark
    and the new known. If something does not work, that is in the state, and debug hears about it.
    Nothing is changed.
    """
    states, texts, known, remark, hidden, addresses = [], {}, dict(known), "", set(), addresses or {}

    def add(file, found, usual, status=""):
        own = addresses.get(file, "")
        states.append(State(file, found.name, found.version, own or usual, "" if own else status, about=found.about,
                            icon=found.icon, usual=found.update_url, off=file in off))

    for name, path in sorted((newer or {}).items()):
        texts[name] = path.read_bytes()
        found = about(texts[name])
        add(name, found, found.update_url, "Came with this version of the app")
    for path in sorted(Path(folder).glob("*.py")):
        if path.name in (newer or {}):
            continue
        try:
            data = path.read_bytes()
        except OSError as error:
            states.append(State(path.name, "", 0, status=f"Cannot be read: {error}", broken=True))
            continue
        found = about(data)
        texts[path.name] = data
        known.setdefault(path.name, [found.version, ""])
        add(path.name, found, found.update_url)
        if _is_changed(known[path.name], found, data):
            states[-1].status = "You changed this file"
    there = {state.file for state in states}
    if online:
        try:
            names = json.loads(_get(PLACE + INDEX))
            if not isinstance(names, list) or not all(
                    isinstance(name, str) and NAME.fullmatch(name) for name in names):
                raise ValueError(f"{INDEX} is not a list of files")
            states += [State(name, "", None, PLACE + name) for name in names if name not in there]
        except urllib.error.HTTPError as error:
            if error.code != 404:
                debug(f"Did not look for new lookup sources: {type(error).__name__}: {error}")
                remark = f"The list of default sources could not be read (error {error.code})."
            else:
                remark = NOT_PUBLIC + "."
                debug(NOT_PUBLIC)
                for state in states:        # none of them would be there
                    if (state.address or "").startswith(PLACE):
                        state.status = state.status or "Not checked"
                        hidden.add(state.file)
        except Exception as error:
            debug(f"Did not look for new lookup sources: {type(error).__name__}: {error}")
            why = _problem(error).partition("(")[2] if isinstance(error, OSError) else "wrong answer)"
            remark = f"The list of default sources could not be read ({why}."

    def complete(state):
        if state.address and online and state.file not in hidden and not state.status.startswith("Cannot be read"):
            # known is about the folder of the user. With a file of the app in it, that would look deleted or changed there.
            state.status = _look(state, texts.get(state.file), {} if state.file in (newer or {}) else known,
                                 state.version is None and state.file in known, debug)
        elif not state.status:
            state.status = "Not checked" if state.address else "No update address"
        if state.file in problems:
            state.broken = True
            state.status = f"Cannot be loaded: {problems[state.file]}" + (
                f". {state.status}" if state.offer else "")

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(complete, states))
    return [s for s in states if s.version is not None or s.offer], remark, known


def install(folder, offer, known):
    """Put a file into the folder. The one that was there is kept as name.py.old.

    If the new one does not work, the old one comes back and there is an error.
    """
    path = Path(folder).resolve() / offer.file
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = None
    if path.exists():
        data, number = path.read_bytes(), 1
        kept = path.with_name(path.name + ".old")
        while kept.exists() and kept.read_bytes() != data:
            number += 1
            kept = path.with_name(f"{path.name}.old{number}")
        kept.write_bytes(data)
    unfinished = path.with_name(path.name + ".tmp")
    unfinished.write_bytes(offer.data)
    os.replace(unfinished, path)
    try:
        forget()
        _Finder.folder = path.parent
        _Finder.newer = {name: other for name, other in _Finder.newer.items() if name != path.name}
        _read(path)
    except (Exception, SystemExit) as error:
        if kept:
            os.replace(kept, path)
        else:
            path.unlink()
        raise ValueError(f"{type(error).__name__}: {error}") from None
    finally:
        forget()
    known[offer.file] = [offer.version, _sha256(offer.data)]
