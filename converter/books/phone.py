"""Brings audiobooks to a folder that stays: from a phone without a drive letter, and from the folder for temporary files,
where Windows can put what is dropped. No window code in here.

Such a device has no paths, so ffmpeg cannot open its files. Explorer only gives the names of what was dropped, as a "Shell
IDList Array". With those, Windows itself opens each file for reading here. Nothing on the device is ever changed.
"""

import ctypes
import filecmp
import os
import re
import shutil
import struct
import sys
import tempfile
import uuid
from ctypes import POINTER, byref, c_uint32, c_uint64, c_void_p, c_wchar_p
from dataclasses import dataclass
from pathlib import Path

from converter.audio.engine import EXTENSIONS, OUTPUT_FOLDER, Cancelled, real

FORMAT = 'application/x-qt-windows-mime;value="Shell IDList Array"'       # what Qt calls it
VIRTUAL = 'application/x-qt-windows-mime;value="FileGroupDescriptorW"'
CHUNK, SPARE = 1 << 20, 100_000_000         # bytes that are read at once, and that stay free on the disk
PICTURES = {".jpg", ".jpeg", ".png"}        # only those in a folder, which can be the cover of its book
FOLDER, STREAM = 0x20000000, 0x00400000     # SFGAO_: a zip file is both
GONE = "The connection to the device was lost, or it did not answer."


class CannotCopy(Exception):
    """The message can be shown to the user."""


@dataclass
class Found:
    name: str
    subfolder: Path
    size: int           # 0 if the device does not say it
    item: object = None         # on a phone
    path: Path | None = None    # or a file of this computer
    held: bool = False          # whether that is a link which only hold() made

    def chunks(self):
        if self.path:
            with open(self.path, "rb") as file:
                while data := file.read(CHUNK):
                    yield data
            return
        stream, buffer = self.item.bind(_AS_STREAM, _STREAM), ctypes.create_string_buffer(CHUNK)
        while count := stream.read(buffer):
            yield memoryview(buffer)[:count]


def _is_wanted(name, subfolder):
    ending = Path(name).suffix.lower()
    return not name.startswith(".") and (ending in EXTENSIONS or ending in PICTURES and subfolder != Path())


def _guid(text):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


_ITEM, _ENUM = _guid("7E9FB0D3-919F-4307-AB2E-9B1860310C93"), _guid("70629033-E363-4A28-A567-0DB78006E6D7")
_STREAM = _guid("0000000C-0000-0000-C000-000000000046")
_AS_STREAM, _AS_ITEMS = _guid("1CEBB3AB-7C10-499A-A417-92CA16C4CB83"), _guid("94F60519-2850-4924-AA5A-D15E84868039")


def _key(text, number):
    return (ctypes.c_byte * 20).from_buffer_copy(uuid.UUID(text).bytes_le + struct.pack("<I", number))


_SIZE, _FILE_NAME = _key("B725F130-47EF-101A-A5F1-02608C9EEBAC", 12), _key("41CF5AE0-F75A-4806-BD87-59C7D9248EB9", 100)


class _Com:
    """An object of Windows. Its functions only have numbers, which are in the header files of Windows."""

    def __init__(self, pointer):
        self.pointer = pointer

    def call(self, number, *given):
        """The result of a function, which is an error below 0."""
        table = ctypes.cast(self.pointer, POINTER(POINTER(c_void_p))).contents
        kind = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *(type(one) if isinstance(one, ctypes._SimpleCData)
                                                              else c_void_p for one in given))
        return kind(table[number])(self.pointer, *(one if isinstance(one, ctypes._SimpleCData)
                                                   else ctypes.cast(one, c_void_p) for one in given))

    def __del__(self):
        if self.pointer:
            self.call(2)
            self.pointer = None

    def bind(self, handler, kind):
        """What is inside of an item: its bytes or its items."""
        found = c_void_p()
        _check(self.call(3, c_void_p(), handler, kind, ctypes.pointer(found)))
        return _Com(found)

    def text(self, number, first):
        found = c_wchar_p()
        if self.call(number, first, ctypes.pointer(found)) < 0:
            return ""
        text = found.value or ""
        ctypes.windll.ole32.CoTaskMemFree(found)
        return text

    def is_folder(self):
        found = c_uint32()
        _check(self.call(6, c_uint32(FOLDER | STREAM), ctypes.pointer(found)))
        return bool(found.value & FOLDER) and not found.value & STREAM

    def name(self):
        """With its ending, which Explorer can hide."""
        names = [self.text(16, _FILE_NAME), self.text(5, c_uint32(0)), self.text(5, c_uint32(0x80018001))]
        return next((name for name in names if Path(name).suffix.lower() in EXTENSIONS), next(filter(None, names), ""))

    def size(self):
        found = c_uint64()
        return found.value if self.call(18, _SIZE, ctypes.pointer(found)) >= 0 else 0

    def items(self):
        every = self.bind(_AS_ITEMS, _ENUM)
        while True:
            one, count = c_void_p(), c_uint32()
            answer = every.call(3, c_uint32(1), ctypes.pointer(one), ctypes.pointer(count))
            _check(answer)
            if answer or not count.value:
                return
            plain, whole = _Com(one), c_void_p()
            _check(plain.call(0, _ITEM, ctypes.pointer(whole)))
            yield _Com(whole)

    def read(self, buffer):
        count = c_uint32()
        _check(self.call(3, buffer, c_uint32(len(buffer)), ctypes.pointer(count)))
        return count.value


def _check(answer):
    if answer < 0:
        raise CannotCopy(f"{GONE} ({ctypes.FormatError(answer).strip()})")


def _ids(data):
    """The whole ID of everything that was dropped: that of its folder with its own behind it."""
    try:
        count, = struct.unpack_from("<I", data)
        places = struct.unpack_from(f"<{count + 1}I", data, 4) if count < 100_000 else ()
    except struct.error:
        places = ()

    def one(place):
        end = place
        while (size := struct.unpack_from("<H", data, end)[0]):     # each part begins with its size, and 0 is the end
            end += size
        return data[place:end]
    try:
        return [one(places[0]) + one(place) + b"\0\0" for place in places[1:]]
    except struct.error:
        return []


def is_away(data):
    """Whether what was dropped has no path. Windows answers this from the names alone."""
    if sys.platform != "win32" or not (ids := _ids(data)):
        return False
    path = ctypes.create_unicode_buffer(32768)
    return not ctypes.windll.shell32.SHGetPathFromIDListEx(ids[0], path, len(path), 0)


def _clean(name):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().rstrip(". ")
    return f"_{name}" if re.match(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name, re.IGNORECASE) else name or "_"


def _find(item, subfolder, found, go_on):
    go_on()
    name = item.name()
    if item.is_folder():
        if name.lower() != OUTPUT_FOLDER.lower() or subfolder == Path():
            for inside in item.items():
                _find(inside, subfolder / _clean(name), found, go_on)
    elif _is_wanted(name, subfolder):
        found.append(Found(_clean(name), subfolder, item.size(), item))


def _place(folder, name, number):
    path = folder / name
    return path if number == 1 else path.with_name(f"{path.stem} ({number}){path.suffix}")


def why_not(folder):
    """Why no copies can be kept in this folder, or nothing. It is made if it is not there."""
    if _temporary(folder):
        return "That folder is for temporary files, so the books could disappear."
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            return ""
    except OSError as error:
        return f"The app cannot write to {folder}. {error.strerror or error}"


def proposal(places):
    """The first of these folders where copies can be kept, or else the last one."""
    good = (place for place in places if place and os.path.isdir(place) and not why_not(place))
    return next(good, places[-1] if places else "")


def is_synchronized(folder):
    """Whether OneDrive uploads what is in this folder."""
    places = filter(None, map(os.environ.get, ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")))
    return any(is_in(folder, place) for place in places)


def _give_name(source, folder, name, only_link):
    """The file gets a name in the folder, but never that of another file. The same file is not kept twice. Gives the path,
    or nothing if only_link and there can be no link."""
    for number in range(1, 10_000):
        target = _place(folder, name, number)
        if target.exists():
            if target.stat().st_size == source.stat().st_size and filecmp.cmp(target, source, shallow=False):
                return target       # it was copied before
            continue
        try:
            os.link(source, target)     # unlike a new name, this never replaces a file
        except FileExistsError:
            continue
        except OSError:                 # another disk, or one without links, such as an SD card
            if only_link:
                return None
            source.rename(target)
        return target
    raise CannotCopy("There is no free name for it.")


def _keep_one(one, folder, tell, go_on):
    """The path of the copy, which only gets its name once it is complete."""
    folder = folder / one.subfolder
    folder.mkdir(parents=True, exist_ok=True)
    if one.path and (target := _give_name(one.path, folder, one.name, True)):
        return target
    part = folder / f"{one.name}.{uuid.uuid4().hex[:8]}.part"
    try:
        done, chunks = 0, one.chunks()
        with open(part, "xb") as file:
            for data in chunks:
                file.write(data)
                done += len(data)
                tell(done)
                go_on()
        if one.size and done != one.size or not done:
            raise CannotCopy(GONE)
        return _give_name(part, folder, one.name, False)
    finally:
        chunks = data = None
        part.unlink(missing_ok=True)


def _quiet(*_):
    pass


def keep(found, folder, tell=_quiet, go_on=_quiet):
    """Brings what was found into the folder, in the same order. Gives the paths, and what went wrong as text.

    go_on() can raise Cancelled, which only removes the unfinished copy. tell(number, count, name, bytes, all bytes) hears
    how far it is.
    """
    paths, name = [], ""
    try:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        disk = os.stat(folder).st_dev
        wanted = sum(one.size for one in found if not one.path or os.stat(one.path).st_dev != disk)
        free = shutil.disk_usage(folder).free
        if wanted and wanted + SPARE > free:
            raise CannotCopy(f"There is not enough space in {folder}: {wanted / 1e9:.1f} GB are needed, and {free / 1e9:.1f} GB "
                             "are free.")
        for number, one in enumerate(found, 1):
            go_on()
            name = one.name
            say = lambda done, number=number, one=one: tell(number, len(found), one.name, done, one.size)
            say(0)
            paths.append(_keep_one(one, folder, say, go_on))
        return paths, ""
    except Cancelled:
        return paths, ""
    except CannotCopy as error:
        return paths, f"{name}: {error}" if name else str(error)
    except OSError as error:            # the disk is full, or the folder cannot be written to
        return paths, f"{name}: {error.strerror or error}" if name else str(error)
    finally:
        release(found)


def copy(data, folder, tell=_quiet, go_on=_quiet):
    """keep() for what was dropped from a phone, in a thread of its own."""
    ole, shell, found = ctypes.windll.ole32, ctypes.windll.shell32, []
    started = ole.CoInitializeEx(None, 2 | 4) >= 0      # one thread, and nothing from the time of Windows 3
    try:
        for number in _ids(data):
            item = c_void_p()
            _check(shell.SHCreateItemFromIDList(number, _ITEM, byref(item)))
            _find(_Com(item), Path(), found, go_on)
        return keep(found, folder, tell, go_on)
    except Cancelled:
        return [], ""
    except CannotCopy as error:
        return [], str(error)
    finally:
        found.clear()
        item = None
        if started:
            ole.CoUninitialize()


# ---------------------------------------------------------------- the folder for temporary files

def temporary_folders():
    """As they are called. The tests replace this, because that is where their files are."""
    if sys.platform != "win32":
        return [tempfile.gettempdir()]
    local = os.environ.get("LOCALAPPDATA")
    return list(filter(None, [tempfile.gettempdir(), os.environ.get("TEMP"), os.environ.get("TMP"),
                              local and os.path.join(local, "Temp")]))


def is_in(path, folder):
    return (os.path.normcase(path) + os.sep).startswith(os.path.normcase(folder).rstrip(os.sep) + os.sep)


def looks_temporary(path):
    """Without asking the disk, so not for the short names of Windows, such as PROGRA~1."""
    return any(is_in(os.path.normpath(path), folder) for folder in temporary_folders())


def _temporary(path):
    """The temporary folder that this file is in."""
    return next((folder for folder in map(real, temporary_folders()) if is_in(real(path), folder)), None)


def hold(paths):
    """(paths elsewhere, Found for the temporary ones, names of those that are gone already)

    The other program can delete its temporary files right after the drop. So each gets a second name at once, in a folder
    beside them, which takes no space and no time. release() removes those again.
    """
    rest, found, gone = [], [], []
    for path in map(Path, paths):
        if not (temporary := _temporary(path)):
            rest.append(str(path))
            continue
        if not path.is_dir():
            hold_file(path, Path(), temporary, found, gone)
            continue
        for folder, subfolders, names in os.walk(path):
            subfolders[:] = sorted(name for name in subfolders if name.lower() != OUTPUT_FOLDER.lower())
            subfolder = path.name / Path(folder).relative_to(path)
            for name in sorted(names):
                if _is_wanted(name, subfolder):
                    hold_file(Path(folder) / name, subfolder, temporary, found, gone)
    return rest, found, gone


def hold_file(path, subfolder, temporary, found, gone):
    try:
        size = path.stat().st_size
    except OSError:
        gone.append(path.name)
        return
    try:
        if not temporary:
            raise OSError("It is not in danger")
        link = Path(temporary) / f"voice-converter-{uuid.uuid4().hex}{path.suffix}"
        os.link(path, link)
        found.append(Found(path.name, subfolder, size, path=link, held=True))
    except OSError:
        found.append(Found(path.name, subfolder, size, path=path))


def release(found):
    for one in found:
        if one.held:
            try:
                one.path.unlink(missing_ok=True)
            except OSError:
                pass            # Windows cleans that folder up


def hold_book(book):
    """Found for the files of a book in the list, and for the picture beside them. Nothing if it is in another place, or
    if one of its files is gone."""
    files = list(book.originals)
    if not any(map(_temporary, files)):
        return []
    subfolder = Path(_clean(book.title or files[0].stem)) if book.files else Path()
    found, gone = [], []
    for path in files + [path for path in [book.cover_file] if path and book.files]:
        hold_file(path, subfolder, _temporary(path), found, gone)
    if any(path.name in gone for path in files):
        release(found)
        return []
    return found
