"""The two lists that can be customized: the fields of the tag editor and the columns of the list."""

import json
from dataclasses import dataclass

import engine

KINDS = [("Text", "text"), ("Long text", "long"), ("Number", "number"), ("Date", "date")]
# What Voice shows or searches. These have a name of their own, because Voice looks for each of them
# in several tags. Here is the tag they are written to.
STORED_AS = {"title": "ALBUM", "author": "ARTIST", "narrator": "COMPOSER", "series": "SERIES",
             "part": "SERIES-PART"}
VOICE_FIELDS = [*STORED_AS, "GENRE"]
COLUMN_KINDS = [(label, kind) for label, kind in KINDS if kind != "long"]
# Columns about the file instead of its tags are called INFO + one of these.
INFO = "info:"
INFO_KINDS = {
    "Cover": "text", "File name": "text", "Folder": "text", "Container": "text", "Codec": "text",
    "Codec profile": "text", "Bitrate": "number", "Sample rate": "number", "Channels": "number",
    "Channel layout": "text", "Chapters": "number", "Length": "number", "Size": "number",
    "New size": "number", "Status": "text"}


@dataclass
class Field:
    """A field of the tag editor or a column of the list."""
    label: str
    name: str           # a tag, one of the names in STORED_AS, or for a column INFO + a property
    kind: str = "text"

    @property
    def is_info(self):
        return self.name.startswith(INFO)

    @property
    def tag(self):
        return STORED_AS.get(self.name, self.name)


def default_fields():
    return [Field("Title", "title"), Field("Author", "author"), Field("Narrator", "narrator"),
            Field("Series", "series"), Field("Part", "part", "number"), Field("Genre", "GENRE"),
            Field("Release date", "DATE", "date"), Field("Publisher", "PUBLISHER"),
            Field("Language", "LANGUAGE"), Field("ASIN", "ASIN"),
            Field("Description", "DESCRIPTION", "long")]


def info_column(label):
    return Field(label, INFO + label.casefold(), INFO_KINDS[label])


def default_columns():
    tags = [Field(f.label, f.name, "text" if f.kind == "long" else f.kind) for f in default_fields()]
    return tags + [info_column(label) for label in INFO_KINDS]


def name_of(tag):
    """The name for a tag that was typed, so that SERIES finds what Voice shows as the series."""
    tag = tag.strip().upper()
    return next((name for name, stored in STORED_AS.items() if stored == tag), tag)


def problem(fields, required=VOICE_FIELDS):
    """Why this list cannot be used, or an empty text."""
    seen = set()
    for field in fields:
        if not field.name.strip():
            return f"{field.label or 'The new line'} needs a tag name."
        if not field.label.strip():
            return f"The line for {field.tag} needs a display name."
        if not field.is_info and (engine.is_reserved(field.name) or "=" in field.name):
            return f"{field.name} cannot be used as a tag. Choose another name."
        if field.tag in seen:
            return f"{field.tag.removeprefix(INFO)} is there twice."
        seen.add(field.tag)
    missing = [name for name in required if name not in {f.name for f in fields}]
    return f"The line for {STORED_AS.get(missing[0], missing[0])} is missing." if missing else ""


def _load(store, key, default, required):
    try:
        fields = [Field(label, name, kind) for label, name, kind
                  in json.loads(store.value(key, "", str))]
        kinds = {kind for _, kind in KINDS}
        info = {column.name for column in map(info_column, INFO_KINDS)}
        usable = all(f.kind in kinds and (not f.is_info or f.name in info) for f in fields)
        return default if not usable or problem(fields, required) else fields
    except (AttributeError, TypeError, ValueError):
        return default


def _save(store, key, fields):
    store.setValue(key, json.dumps([[f.label, f.name, f.kind] for f in fields], ensure_ascii=False))


def load_fields(store):
    return _load(store, "fields", default_fields(), VOICE_FIELDS)


def save_fields(store, fields):
    _save(store, "fields", fields)


def load_columns(store):
    return _load(store, "column_list", default_columns(), ["title"])


def save_columns(store, columns):
    _save(store, "column_list", columns)
