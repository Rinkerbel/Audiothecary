"""The files of the lookup sources that the packed app keeps next to itself, and newer ones of GitHub.

Run this file to write sources/index.json again after a change to a source.
"""

import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

import lookup

FILES = ["audnexus.py", "yenpress.py", "sevenseas.py"]      # these are also inside the app
WRITTEN = "written.json"        # the sha256 of each file as the app wrote it
INDEX = "index.json"            # name: version, needs and sha256 of the files on GitHub
PLACE = "https://raw.githubusercontent.com/Rinkerbel/voice-converter/main/sources/"
NAME = re.compile(r"[a-z][a-z0-9_]{0,60}\.py")
MOST = 500_000                  # bytes in one file


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def number(data, name):
    """The version or needs of a file, read without running it."""
    found = re.search(rf"^[ \t]+{name}[ \t]*=[ \t]*(\d+)".encode(), data, re.MULTILINE)
    return int(found[1]) if found else 1


def _title(name, data):
    found = re.search(rb"""^[ \t]+name[ \t]*=[ \t]*["']([^"'\r\n]+)["']""", data, re.MULTILINE)
    return found[1].decode("utf-8", errors="replace") if found else name


def written(folder):
    try:
        found = json.loads((Path(folder) / WRITTEN).read_text("utf-8"))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def deleted(folder):
    """The names of the files that the app wrote and the user deleted."""
    return {name for name in written(folder) if not (Path(folder) / name).exists()}


def _write(path, data):
    unfinished = path.with_name(path.name + ".tmp")
    unfinished.write_bytes(data)
    os.replace(unfinished, path)


def _wanted(folder, name, version, needs, log):
    """Whether a file with this version should be put into the folder."""
    path = Path(folder) / name
    if path.exists():
        old = path.read_bytes()
        if version <= number(old, "version"):
            return False
        if written(folder).get(name) != sha256(old):
            log(f"There is a version {version} of the lookup source {name}, but the file in "
                f"{folder} was changed, so it is kept")
            return False
    elif name in written(folder):
        return False            # deleted by the user
    if needs > lookup.INTERFACE:
        log(f"Version {version} of the lookup source {name} needs a newer version of the app")
        return False
    return True


def offer(folder, name, data, expected, log=lambda text: None):
    """Put a file with this sha256 into the folder, if it is newer than the one there.

    Every new file goes through here, wherever it comes from. Gives whether it was put there.
    """
    if not NAME.fullmatch(name) or sha256(data) != expected:
        raise ValueError(f"{name} is not the expected file")
    path, version = Path(folder) / name, number(data, "version")
    wanted = _wanted(folder, name, version, number(data, "needs"), log)
    if wanted:
        updated = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        _write(path, data)
        log(f"Updated the lookup source {_title(name, data)} to version {version}" if updated else
            f"Saved the lookup source {_title(name, data)}, version {version}, in {folder}")
    if wanted or path.exists() and path.read_bytes() == data:
        known = written(folder)
        if known.get(name) != expected:
            _write(path.with_name(WRITTEN), json.dumps({**known, name: expected}, indent=1).encode())
    return wanted


def offer_own(folder, log=lambda text: None):
    """Offer the files that come with the packed app. From the source code there is nothing to do."""
    for name in FILES if hasattr(sys, "_MEIPASS") else []:
        try:
            data = (Path(sys._MEIPASS) / "source-files" / name).read_bytes()
            offer(folder, name, data, sha256(data), log)
        except OSError as error:
            log(f"The lookup source {name} cannot be saved in {folder}, so the one inside the app "
                f"is used: {error}")


class _StayThere(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


def _get(name):
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=lookup._security()), _StayThere)
    request = urllib.request.Request(PLACE + name, headers={"User-Agent": "Mozilla/5.0"})
    with opener.open(request, timeout=20) as answer:
        data = answer.read(MOST + 1)
    if len(data) > MOST:
        raise ValueError(f"{name} is too large")
    return data


def update(folder, log=lambda text: None, debug=lambda text: None):
    """Fetch the files that are newer than those here. Gives whether there was one.

    It is fine if that does not work, so only debug hears about it.
    """
    changed = False
    try:
        index = json.loads(_get(INDEX))
        if not isinstance(index, dict):
            raise ValueError(f"{INDEX} is not a list of files")
    except Exception as error:
        debug(f"Did not look for newer lookup sources: {type(error).__name__}: {error}")
        return False
    for name, about in index.items():
        try:
            if not NAME.fullmatch(name):
                raise ValueError("not a name for a source")
            version, needs, expected = about["version"], about["needs"], about["sha256"]
            if not isinstance(version, int) or not isinstance(needs, int):
                raise ValueError("the version is not a number")
            if _wanted(folder, name, version, needs, log):
                changed = offer(folder, name, _get(name), expected, log) or changed
        except Exception as error:
            debug(f"Did not update the lookup source {name}: {type(error).__name__}: {error}")
    return changed


def make_index(folder):
    """What index.json has to say about the files in a folder."""
    files = {path.name: path.read_bytes().replace(b"\r\n", b"\n")   # as GitHub has them
             for path in sorted(Path(folder).glob("*.py")) if path.name != "__init__.py"}
    return {name: {"version": number(data, "version"), "needs": number(data, "needs"),
                   "sha256": sha256(data)} for name, data in files.items()}


def main(folder=Path(__file__).resolve().parent / "sources"):
    path, new = folder / INDEX, make_index(folder)
    old = json.loads(path.read_text("utf-8")) if path.exists() else {}
    for name, about in new.items():
        before = old.get(name, about)
        if about["sha256"] != before["sha256"] and about["version"] <= before["version"]:
            sys.exit(f"{name} was changed, so first raise its version above {before['version']}")
    path.write_bytes(json.dumps(new, indent=1).encode() + b"\n")


if __name__ == "__main__":
    main()
