"""Gives ffmpeg a list of chapters, as a Matroska file that has nothing else in it.

That way they are exact to the millisecond, and there can be any number of them with any name.
"""


def _element(code, content):
    if isinstance(content, int):
        content = content.to_bytes(8, "big")
    elif isinstance(content, str):
        content = content.encode("utf-8")
    # The first bit of these 8 bytes says that the length has 8 bytes.
    return bytes.fromhex(code) + (len(content) | 1 << 56).to_bytes(8, "big") + content


def _time(seconds):
    return round(seconds * 1000) * 1_000_000


def chapter_file(chapters, duration):
    """The content of the file. chapters is a list of (start in seconds, name)."""
    atoms, ends = b"", [start for start, _ in chapters[1:]]
    for number, (start, name) in enumerate(chapters):
        end = ends[number] if number < len(ends) else max(duration, start + 0.001)
        display = _element("85", name) + _element("437C", "und")
        atoms += _element("B6", _element("73C4", number + 1) + _element("91", _time(start))
                          + _element("92", _time(end)) + _element("80", display))
    return (_element("1A45DFA3", _element("4282", "matroska") + _element("4287", 4)
                     + _element("4285", 2))
            + _element("18538067", _element("1549A966", _element("2AD7B1", 1_000_000))
                       + _element("1043A770", _element("45B9", atoms))
                       + _element("1F43B675", _element("E7", 0))))      # ffmpeg looks for sound
