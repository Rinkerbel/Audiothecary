"""The tags that have their own field in the tag editor and their own column in the list."""

import json
from dataclasses import dataclass

import engine

KINDS = [("Text", "text"), ("Long text", "long"), ("Number", "number"), ("Date", "date")]
# What Voice shows or searches. These have a name of their own, because Voice looks for each of them
# in several tags. Here is the tag they are written to.
STORED_AS = {"title": "ALBUM", "author": "ARTIST", "narrator": "COMPOSER", "series": "SERIES",
             "part": "SERIES-PART"}
VOICE_FIELDS = [*STORED_AS, "GENRE"]


@dataclass
class Field:
    label: str
    name: str           # a tag, or one of the names in STORED_AS
    kind: str = "text"

    @property
    def tag(self):
        return STORED_AS.get(self.name, self.name)

    @property
    def is_fixed(self):
        """Fields of Voice can be renamed and moved, but not removed."""
        return self.name in VOICE_FIELDS


def default_fields():
    return [Field("Title", "title"), Field("Author", "author"), Field("Narrator", "narrator"),
            Field("Series", "series"), Field("Part", "part", "number"), Field("Genre", "GENRE"),
            Field("Release date", "DATE", "date"), Field("Publisher", "PUBLISHER"),
            Field("Language", "LANGUAGE"), Field("ASIN", "ASIN"),
            Field("Description", "DESCRIPTION", "long")]


def problem(fields):
    """Why these fields cannot be used, or an empty text."""
    seen = set()
    for field in fields:
        if not field.label.strip():
            return f"The field for the tag {field.tag or '(none)'} needs a display name."
        if not field.name.strip():
            return f"The field {field.label} needs a tag name."
        if engine.is_reserved(field.name) or "=" in field.name:
            return f"{field.name} cannot be used as a tag. Choose another name."
        if field.tag in seen:
            return f"The tag {field.tag} is there twice."
        seen.add(field.tag)
    missing = [name for name in VOICE_FIELDS if name not in {f.name for f in fields}]
    return f"The field for {missing[0]} is missing." if missing else ""


def load_fields(store):
    try:
        fields = [Field(label, name, kind if kind in dict(map(reversed, KINDS)) else "text")
                  for label, name, kind in json.loads(store.value("fields", "", str))]
        return default_fields() if problem(fields) else fields
    except (AttributeError, TypeError, ValueError):
        return default_fields()


def save_fields(store, fields):
    store.setValue("fields", json.dumps([[f.label, f.name, f.kind] for f in fields],
                                        ensure_ascii=False))
