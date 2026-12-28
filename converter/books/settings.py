"""Reads and writes settings.ini, which is meant to be read by people too.

Every group of settings has its own section, and lists such as the columns have one line for each
entry. Qt writes the file in one go, so it is never half written.
"""

import json
import shutil
from dataclasses import asdict, fields, replace
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication

from converter.audio.engine import AAC_CUTOFFS, BANDWIDTHS, FRAME_LENGTHS, MODES, AacSettings, OpusSettings, is_reserved
from converter.books import name_parser
from converter.books.fields import (
    INFO_KINDS, KINDS, PLAYER_FIELDS, Field, default_columns, default_fields, info_column, is_old_default,
    problem)
from converter.window.table import make_column

store = None        # of the running app, for the windows that remember their size

# Where version 1.3 and older kept things, all in one section.
OLD_NAMES = {
    "output": "Conversion/output_folder", "processes": "Conversion/processes",
    "split": "Conversion/split_books", "detailed_log": "Log/detailed",
    "cover_quality": "Cover/quality",
    "lookup_source": "Lookup/source", "lookup_region": "Lookup/store"}


def load_patterns(store):
    """The patterns for file names that were used last, the newest first."""
    try:
        found = json.loads(store.value("Fill/patterns", "[]", str)) if store is not None else []
        return list(dict.fromkeys(name_parser.modern(text) for text in found if isinstance(text, str)))
    except (ValueError, TypeError):
        return []


def save_pattern(store, pattern, most=5):
    if store is not None:
        store.setValue("Fill/patterns", json.dumps(
            list(dict.fromkeys([name_parser.modern(pattern), *load_patterns(store)]))[:most], ensure_ascii=False))


def load_series_view(store):
    """The order, the details and the collapsed series of the second view."""
    try:
        return json.loads(store.value("Window/series_view", "", str) or "{}")
    except ValueError:
        return {}


def save_series_view(store, state):
    store.setValue("Window/series_view", json.dumps(state, ensure_ascii=False))


def update(store):
    """Bring the settings of an older version into sections. Returns a line for the log."""
    old = {name: store.value(name) for name in store.childKeys()}
    file = Path(store.fileName())
    if not old:
        return ""
    if file.exists():
        shutil.copyfile(file, file.with_name("settings-old.ini"))
    for name in old:
        store.remove(name)      # first, because "columns" also stands for everything in Columns
    for name, new in OLD_NAMES.items():
        if name in old:
            store.setValue(new, old[name])

    if "cover_compress" in old:
        store.setValue("Cover/format", "JPEG" if old["cover_compress"] in (True, "true")
                       else "Original")

    def read(name):
        try:
            return json.loads(old.get(name) or "")
        except (TypeError, ValueError):
            return None

    try:
        save_opus(store, OpusSettings.from_saved(read("opus") or {}))
    except (AttributeError, TypeError, ValueError):
        pass
    for name, save, default in (("fields", save_fields, None),
                                ("column_list", save_columns, default_columns())):
        entries = read(name)
        try:
            entries = [Field(*entry) for entry in entries] if entries else default
            if entries and name == "fields":
                save(store, entries)
            elif entries and read("columns"):
                by_key = {make_column(field).key: field for field in entries}
                state = read("columns")
                state["columns"] = [c for c in state["columns"] if c[0] in by_key]
                there = {c[0] for c in state["columns"]}
                for key, field in by_key.items():       # new since then
                    if key not in there:
                        column = make_column(field)
                        state["columns"].append([key, column.width, column.shown])
                save(store, [by_key[c[0]] for c in state["columns"]], state)
            elif entries and read(name):
                save(store, entries)
        except (AttributeError, KeyError, TypeError, ValueError):
            pass        # that part was damaged, so it starts anew
    store.sync()
    return "Sorted the settings into sections. The old file is settings-old.ini."


# ---------------------------------------------------------------- the encoder

def load_opus(store):
    """The saved settings. What somebody wrote there and cannot be used is left out."""
    saved = OpusSettings()
    allowed = {"container": ["m4b", "opus"], "mode": [v for _, v in MODES],
               "bandwidth": [v for _, v in BANDWIDTHS], "vbr": ["on", "constrained", "off"],
               "bitrate": range(6, 257), "complexity": range(11), "frame_length": FRAME_LENGTHS,
               "packet_loss": range(101)}
    for field in fields(OpusSettings):
        text = str(store.value("Opus/" + field.name, "")).strip().lower()
        try:
            value = {"true": True, "false": False}[text] if field.type is bool else field.type(text)
        except (KeyError, ValueError):
            continue
        if field.type is bool or value in allowed[field.name]:
            saved = replace(saved, **{field.name: value})
    return saved


def save_opus(store, opus):
    for name, value in asdict(opus).items():
        store.setValue("Opus/" + name, value)


def load_aac(store):
    saved = AacSettings()
    for name, allowed in (("bitrate", range(16, 321)), ("cutoff", AAC_CUTOFFS)):
        try:
            value = int(str(store.value("AAC/" + name, "")).strip())
        except ValueError:
            continue
        if value in allowed:
            saved = replace(saved, **{name: value})
    return saved


def load_encoders(store):
    """The settings of the chosen encoder, and those of the other one."""
    found = load_opus(store), load_aac(store)
    return found[::-1] if str(store.value("Encoder/name", "")).strip().lower() == "aac" else found


def save_encoders(store, chosen, opus, aac):
    store.setValue("Encoder/name", chosen.codec)
    save_opus(store, opus)
    for name, value in asdict(aac).items():
        store.setValue("AAC/" + name, value)


# ---------------------------------------------------------------- lists

def _save_list(store, section, entries):
    store.remove(section)
    for number, entry in enumerate(entries, 1):
        store.setValue(f"{section}/{number:02}", [str(value) for value in entry])


def _load_list(store, section, required):
    """The entries as (Field, other values). Nothing if they cannot be used."""
    store.beginGroup(section)
    entries = [store.value(name) for name in sorted(store.childKeys()) if name.isdecimal()]
    store.endGroup()
    try:
        entries = [(Field(*entry[:3]), entry[3:]) for entry in entries if isinstance(entry, list)]
    except TypeError:
        return []
    # Older versions allowed some tags that are about the old file.
    entries = [(field, more) for field, more in entries if field.is_info or not is_reserved(field.name)]
    kinds, info = {k for _, k in KINDS}, {info_column(label).name for label in INFO_KINDS}
    found = [field for field, _ in entries]
    usable = all(f.kind in kinds and (not f.is_info or f.name in info) for f in found)
    return entries if usable and not problem(found, required) else []


def load_fields(store):
    found = [field for field, _ in _load_list(store, "TagFields", PLAYER_FIELDS)]
    return default_fields() if not found or is_old_default(found) else found


def save_fields(store, shown):
    _save_list(store, "TagFields", [(f.label, f.name, f.kind) for f in shown])


def load_columns(store):
    return ([field for field, _ in _load_list(store, "Columns", ["title"])]
            or default_columns())


def load_layout(store):
    """The widths of the columns and so on, as BookTable wants it. None if nothing was saved."""
    columns = []
    for field, more in _load_list(store, "Columns", ["title"]):
        column = make_column(field)
        width = more[0] if more else ""
        columns.append([column.key, int(width) if width.isdecimal() else column.width,
                        more[1] == "shown" if len(more) > 1 else column.shown])
    if not columns:
        return None
    return {"layout": store.value("Columns/layout", 0, int), "columns": columns, "sort": [store.value("Columns/sorted_by", "", str),
                                         store.value("Columns/descending", False, bool)]}


def save_columns(store, columns, state=None):
    """state is what BookTable says about them, in the same order."""
    entries = [(f.label, f.name, f.kind) for f in columns]
    if state:
        entries = [(*entry, width, "shown" if shown else "hidden")
                   for entry, (_, width, shown) in zip(entries, state["columns"])]
    _save_list(store, "Columns", entries)
    if state:
        store.setValue("Columns/layout", state.get("layout", 0))
        store.setValue("Columns/sorted_by", state["sort"][0])
        store.setValue("Columns/descending", state["sort"][1])


# ---------------------------------------------------------------- windows

def numbers(name, count):
    value = store.value("Window/" + name) if store is not None else None
    try:
        found = [int(number) for number in value]
    except (TypeError, ValueError):
        return None
    return found if len(found) == count else None


def keep_size(window, name, **splitters):
    """Give a window the size and the dividers that it had last time, and remember new ones."""
    restore_size(window, name, **splitters)
    window.finished.connect(lambda: save_size(window, name, **splitters))


def restore_size(window, name, **splitters):
    """Whether there was a size."""
    size = numbers(name + "_size", 2)
    if size:
        screen = window.screen().availableGeometry()
        window.resize(min(max(size[0], 200), screen.width()),
                      min(max(size[1], 150), screen.height()))
    for part, splitter in splitters.items():
        sizes = numbers(f"{name}_{part}", splitter.count())
        if sizes and all(sizes):
            splitter.setSizes(sizes)
    return bool(size)


def save_size(window, name, **splitters):
    if store is None:
        return
    if not window.isMaximized():
        store.setValue(f"Window/{name}_size", [window.width(), window.height()])
    for part, splitter in splitters.items():
        if all(splitter.sizes()):       # nothing in it is hidden at the moment
            store.setValue(f"Window/{name}_{part}", splitter.sizes())


def restore_place(window):
    """Put the main window where it was, if there is still a screen."""
    size, place = numbers("main_size", 2), numbers("main_position", 2)
    screen = window.screen().availableGeometry()
    if size:
        window.resize(max(size[0], 400), max(size[1], 300))
    if size and place:
        title = QRect(place[0], place[1] - 30, size[0], 30)     # above the place, which is that of the inside
        seen = [s.availableGeometry().intersected(title) for s in QGuiApplication.screens()]
        if any(part.width() >= 100 and part.height() >= 20 for part in seen):
            window.setGeometry(QRect(*place, window.width(), window.height()))      # move() is about the frame
    if not size:
        window.resize(min(1280, screen.width() * 9 // 10), min(900, screen.height() * 9 // 10))
    return store.value("Window/main_maximized", False, bool)


def save_place(window):
    store.setValue("Window/main_maximized", window.isMaximized())
    normal = window.normalGeometry()
    if normal.isValid():
        store.setValue("Window/main_size", [normal.width(), normal.height()])
        store.setValue("Window/main_position", [normal.x(), normal.y()])
