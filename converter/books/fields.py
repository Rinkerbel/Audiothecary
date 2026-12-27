"""The two lists that can be customized: the fields of the tag editor and the columns of the list."""

from dataclasses import dataclass

from converter.audio import engine
from converter.books.languages import in_words

KINDS = [("Text", "text"), ("Long text", "long"), ("Number", "number"), ("Date", "date")]
# What players show or search. These have a name of their own, because each of them can be in several tags. Which ones,
# and in which order, is in engine.Book. Here is the tag they are written to.
STORED_AS = {"title": "ALBUM", "author": "ARTIST", "narrator": "COMPOSER", "series": "SERIES",
             "part": "SERIES-PART"}
PLAYER_FIELDS = [*STORED_AS, "GENRE"]
COLUMN_KINDS = [(label, kind) for label, kind in KINDS if kind != "long"]
# Columns about the file instead of its tags are called INFO + one of these.
INFO = "info:"
INFO_KINDS = {
    "Cover": "text", "File name": "text", "Files": "number", "Folder": "text", "Container": "text", "Codec": "text",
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
    return [Field("Title", "title"), Field("Author", "author"),
            Field("Narrator", "narrator"),
            Field("Series", "series"), Field("Part", "part", "number"), Field("Genre", "GENRE"),
            Field("Release date", "DATE", "date"), Field("Publisher", "PUBLISHER"),
            Field("Language", "LANGUAGE"), Field("ASIN", "ASIN"),
            Field("ISBN", "ISBN"), Field("Description", "DESCRIPTION", "long")]


def as_shown(name, text):
    """The text of a field for where it is only shown: several genres with commas. Editing keeps what is stored."""
    return ", ".join(engine.split_genres(text.split(engine.SEPARATOR))) if name == "GENRE" else text


def as_listed(name, text):
    """The same for the list and the details, with the name of a language instead of its code. Not for where values are
    compared, because eng and English would look the same there."""
    return engine.SEPARATOR.join(map(in_words, text.split(engine.SEPARATOR))) if name == "LANGUAGE" else as_shown(name, text)


def is_old_default(fields):
    """Whether these are the fields of older versions, which nobody changed."""
    usual = default_fields()
    return fields == [usual[0], Field("Subtitle", "SUBTITLE"), *usual[1:]]


def info_column(label):
    return Field(label, INFO + label.casefold(), INFO_KINDS[label])


def default_columns():
    tags = [Field(f.label, f.name, "text" if f.kind == "long" else f.kind) for f in default_fields()]
    return tags + [info_column(label) for label in INFO_KINDS]


def name_of(tag):
    """The name for a tag that was typed, so that SERIES finds what is shown as the series."""
    tag = tag.strip().upper()
    return next((name for name, stored in STORED_AS.items() if stored == tag), tag)


def problem(fields, required=PLAYER_FIELDS):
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

