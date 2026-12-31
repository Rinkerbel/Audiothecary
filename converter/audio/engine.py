"""Converts audiobooks to Opus or AAC for audiobook players. No window code in here.

ffmpeg encodes the audio and writes the chapters. mutagen writes the tags and the cover, because
ffmpeg silently drops custom tags such as SERIES when it writes m4b. Every finished book is then
compared with its original before it gets its final name.
"""

import base64
import copy
import ctypes
import errno
import itertools
import json
import math
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from array import array
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, fields, replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import ClassVar

from mutagen import MutagenError
from mutagen.flac import Picture
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.ogg import OggPage
from mutagen.oggopus import OggOpus

from converter import ROOT, told
from converter.audio import durations
from converter.audio.chapter_file import chapter_file
from converter.books.languages import language_code

EXTENSIONS = {".m4b", ".m4a", ".mp4", ".mp3", ".opus", ".ogg", ".oga", ".flac", ".mka"}
MP4_EXTENSIONS = {".m4b", ".m4a", ".mp4"}
OUTPUT_FOLDER = "Converted"
VERSION = "1.9.1"
# In the standalone app the code sits in a temporary folder, so look at where the program itself is.
APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT

# Stops a console window from flashing up for every ffmpeg call on Windows.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
# The long encoding runs also give way to other programs, so the computer stays usable.
IN_BACKGROUND = ({"creationflags": subprocess.CREATE_NO_WINDOW
                  | subprocess.BELOW_NORMAL_PRIORITY_CLASS} if sys.platform == "win32" else {})


class ConversionError(Exception):
    pass


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- settings

MODES = [("Auto", "auto"), ("Voice", "voice"), ("Music", "music")]
BANDWIDTHS = [
    ("Auto", "auto"),
    ("Narrowband (4 kHz)", "narrowband"),
    ("Mediumband (6 kHz)", "mediumband"),
    ("Wideband (8 kHz)", "wideband"),
    ("Super wideband (12 kHz)", "superwideband"),
    ("Fullband (20 kHz)", "fullband"),
]
# What the first versions of this app saved.
OLD_MODES = {"audio": "auto", "voip": "voice"}
OLD_BANDWIDTHS = {0: "auto", 4000: "narrowband", 6000: "mediumband", 8000: "wideband",
                  12000: "superwideband", 20000: "fullband"}
FRAME_LENGTHS = [2.5, 5, 10, 20, 40, 60]


@dataclass
class OpusSettings:
    container: str = "m4b"          # m4b or opus
    mode: str = "voice"             # auto, voice or music
    bandwidth: str = "auto"         # the second value in BANDWIDTHS
    bitrate: int = 32               # kbps
    vbr: str = "on"                 # on, constrained or off
    complexity: int = 10
    frame_length: float = 20        # ms
    packet_loss: int = 0            # percent
    dtx: bool = False
    disable_phase_inversion: bool = False

    name: ClassVar = "Opus"
    codec: ClassVar = "opus"        # what ffprobe calls it

    @classmethod
    def from_saved(cls, saved):
        """Settings from a dictionary, also one that an older version of this app wrote."""
        saved = dict(saved)
        if "application" in saved:
            saved.setdefault("mode", OLD_MODES.get(saved["application"], "auto"))
        if not isinstance(saved.get("bandwidth", ""), str):
            saved["bandwidth"] = OLD_BANDWIDTHS.get(saved["bandwidth"], "auto")
        names = {f.name for f in fields(cls)}
        return cls(**{name: value for name, value in saved.items() if name in names})

    def cutting(self, rate):
        """For encoding in parts: how long a packet is in seconds, at every how many of them the sound can be
        cut, and with how many a part starts early."""
        frame = self.frame_length / 1000
        grid = math.lcm(20, math.ceil(self.frame_length)) / 1000 if frame >= 0.02 else 0.02
        return frame, round(grid / frame), round(RUN_UP / frame)

    def ffmpeg_args(self, rate=48000):
        """rate is that of the original, here and in the other functions."""
        args = [
            "-c:a", "libopus",
            "-ar", "48000",
            "-b:a", f"{self.bitrate}k",
            "-vbr", self.vbr,
            # The mode is only a hint about the sound. "-application voip" would also filter it.
            "-application", "audio",
            "-signal", self.mode,
            "-bandwidth", self.bandwidth,
            "-compression_level", str(self.complexity),
            "-frame_duration", f"{self.frame_length:g}",
            "-packet_loss", str(self.packet_loss),
        ]
        if self.disable_phase_inversion:
            args += ["-apply_phase_inv", "0"]
        if self.dtx:
            args += ["-dtx", "1"]
        return args

    def estimate(self, seconds, cover=0, rate=48000, channels=2):
        """The size to expect in bytes: the audio, the cover and what the container adds per packet."""
        # With a variable bitrate, Opus does not land exactly on the target. These shares are usual for narration.
        share = 1
        if self.vbr != "off":
            share = 1.06 if self.mode == "music" else 0.98
            if self.bitrate >= 56:      # from here on, all modes use the music method for speech
                share = 1 if self.bitrate < 80 else 0.92
        # An .m4b file has a table with 4 bytes for the size of every packet.
        packet = 4 if self.container == "m4b" else 1.5
        return seconds * (self.bitrate * 125 * share + packet * 1000 / self.frame_length) + cover

    def summary(self):
        mode = {"on": "VBR", "constrained": "constrained VBR", "off": "CBR"}[self.vbr]
        return (f"Opus in .{self.container}, {self.mode} mode, {self.bitrate} kbps {mode}, "
                f"complexity {self.complexity}, {self.frame_length:g} ms frames")


AAC_RATES = 8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000
AAC_FRAME = 1024        # samples in a packet. The first packet is only there to start the decoder.
AAC_CUTOFFS = 0, 16000, 14000, 12000, 10000, 8000      # Hz, and 0 leaves it to the encoder
AAC_RUN_UP = 30         # packets that a part starts early, see RUN_UP


@dataclass
class AacSettings:
    bitrate: int = 64               # kbps
    cutoff: int = 0                 # the highest frequency that is kept, in Hz. 0 is automatic.

    name: ClassVar = "AAC"
    codec: ClassVar = "aac"
    container: ClassVar = "m4b"

    @staticmethod
    def rate(rate):
        """The sample rate of the new file: that of the original, or the next one that AAC has."""
        return next((r for r in AAC_RATES if r >= rate), AAC_RATES[-1]) if rate else 44100

    def cutting(self, rate):
        """See OpusSettings. A part has to begin at a whole sample, before and after a change of the rate."""
        new = self.rate(rate)
        step = Fraction(AAC_FRAME * (rate or new), new).denominator
        return AAC_FRAME / new, step, math.ceil(AAC_RUN_UP / step) * step

    def ffmpeg_args(self, rate=44100):
        limit = ["-cutoff", str(self.cutoff)] if self.cutoff else []
        return ["-c:a", "aac", "-ar", str(self.rate(rate)), "-b:a", f"{self.bitrate}k", *limit]

    def estimate(self, seconds, cover=0, rate=44100, channels=2):
        """The size to expect in bytes: the audio, the cover and 4 bytes in a table for every packet."""
        rate = self.rate(rate)
        # A packet has at most 6144 bits for every channel.
        bitrate = min(self.bitrate * 1000, 6144 * min(channels or 2, 2) * rate / AAC_FRAME)
        return seconds * (bitrate / 8 + 4 * rate / AAC_FRAME) + cover

    def summary(self):
        return f"AAC in .m4b, {self.bitrate} kbps" + (f", up to {self.cutoff // 1000} kHz" if self.cutoff else "")


ENCODERS = OpusSettings, AacSettings


# ---------------------------------------------------------------- ffmpeg

@dataclass
class Tools:
    ffmpeg: str
    ffprobe: str
    version: str
    stopped: object = lambda: False         # asked again and again while a command runs
    log: object = lambda text: None

    def until(self, stop=None, log=None):
        """The same tools for one book: they end with Cancelled once the event stop is set."""
        return replace(self, stopped=stop.is_set if stop else self.stopped, log=log or self.log)

    def go_on(self):
        if self.stopped():
            raise Cancelled()


def find_tools():
    """Find the ffmpeg that comes with the app: inside the standalone app, or in bin next to it.

    Another ffmpeg on the computer is never used, because it lacks some of the Opus options.
    """
    folders = [Path(sys._MEIPASS) / "bin"] if hasattr(sys, "_MEIPASS") else []
    if other := told("BIN"):      # for code that is started from a folder without bin
        folders.append(Path(other))
    ending = ".exe" if sys.platform == "win32" else ""
    for folder in [*folders, APP_DIR / "bin"]:
        ffmpeg, ffprobe = (str(folder / (name + ending)) for name in ("ffmpeg", "ffprobe"))
        if os.path.isfile(ffmpeg) and os.path.isfile(ffprobe):
            break
    else:
        raise ConversionError("The ffmpeg that belongs to this app was not found. It should be in "
                              f"{APP_DIR / 'bin'}.")
    first_line = _run([ffmpeg, "-version"]).decode(errors="replace").splitlines()[0]
    options = _run([ffmpeg, "-hide_banner", "-h", "encoder=libopus"]).decode(errors="replace")
    lacking = [name for name in ("-signal", "-bandwidth", "-dtx")
               if not re.search(rf"^\s*{name}\s", options, re.M)]
    if lacking:
        raise ConversionError(f"{ffmpeg} is not the ffmpeg that belongs to this app. It lacks the "
                              f"Opus options {', '.join(lacking)}.")
    return Tools(ffmpeg, ffprobe, first_line.split()[2])


LOOK, STILL = 0.2, 180      # seconds until it looks whether to stop, and until the log says it stands still


def _execute(command, tools, what, progress=None, options=NO_WINDOW):
    """Run ffmpeg or ffprobe to its end: its code, output and messages. Everything goes through here.

    It ends with Cancelled soon after tools.stopped() says so, also while the program says nothing. With
    progress, the output is what "-progress" writes, and progress is called with the seconds that are done.
    what is for the log, if the program gets no further for a long time.
    """
    tools.go_on()
    pieces, output, place = queue.SimpleQueue(), [], None
    moved, since, told = time.monotonic(), time.strftime("%H:%M:%S"), False
    # Messages go to a file, because a full pipe that nobody reads would block ffmpeg.
    with tempfile.TemporaryFile() as messages:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=messages, **options)

        def read():
            source = process.stdout if progress else iter(lambda: process.stdout.read1(65536), b"")
            for piece in source:
                pieces.put(piece)
            pieces.put(None)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            ended = False
            while not ended or process.poll() is None:
                piece = b""
                try:
                    if ended:           # it says nothing more, but is not gone yet
                        process.wait(LOOK)
                    else:
                        piece = pieces.get(timeout=LOOK)
                except (queue.Empty, subprocess.TimeoutExpired):
                    pass
                tools.go_on()
                ended = ended or piece is None
                before = place
                if piece and not progress:
                    output.append(piece)
                    place = len(output)
                elif piece:
                    key, _, value = piece.decode(errors="replace").strip().partition("=")
                    if key == "out_time_us" and value.lstrip("-").isdigit():
                        place = max(0, int(value) / 1e6)
                        progress(place)
                now = time.monotonic()
                if place != before:
                    if told:
                        tools.log(f"{what}: it goes on after {_clock(now - moved)}")
                    moved, since, told = now, time.strftime("%H:%M:%S"), False
                elif not told and now - moved > STILL:
                    told = True
                    at = f" at {_clock(place)}" if progress and place else ""
                    tools.log(f"{what}: it has stood still{at} since {since}. Stop ends it.")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            reader.join()
            process.stdout.close()
        tools.go_on()
        messages.seek(0)
        return process.returncode, b"".join(output), messages.read()


def _run(command, tools=None, what=""):
    code, output, messages = _execute(command, tools or Tools("", "", ""), what)
    if code:
        raise ConversionError(_last_lines(messages) or "ffmpeg failed.")
    return output


def copy_file(source, target, tools):
    """Like shutil.copyfile, but it can be stopped."""
    with open(source, "rb") as old, open(target, "wb") as new:
        while data := old.read(4 << 20):
            tools.go_on()
            new.write(data)


def _last_lines(stderr, count=4):
    return "\n".join(stderr.decode(errors="replace").strip().splitlines()[-count:])


# ---------------------------------------------------------------- tags

# Tags are handled under their Vorbis names, which is what an .opus file uses. Where two atoms have
# the same name, the later one is the one that gets written.
MP4_NAMES = {
    "\xa9nam": "TITLE", "\xa9alb": "ALBUM", "\xa9ART": "ARTIST", "aART": "ALBUMARTIST",
    "\xa9wrt": "COMPOSER", "\xa9gen": "GENRE", "\xa9day": "DATE", "\xa9cmt": "COMMENT",
    "\xa9des": "DESCRIPTION", "desc": "DESCRIPTION", "ldes": "LONGDESCRIPTION",
    "\xa9grp": "GROUPING", "\xa9cpy": "COPYRIGHT", "cprt": "COPYRIGHT",
    "\xa9mvn": "MOVEMENTNAME", "\xa9mvi": "MOVEMENT", "\xa9too": "ENCODER",
    "\xa9st3": "SUBTITLE", "\xa9pub": "PUBLISHER", "\xa9nrt": "NARRATOR", "\xa9lyr": "LYRICS",
    "tvsh": "SHOW", "sonm": "TITLESORT", "soal": "ALBUMSORT", "soar": "ARTISTSORT",
    "soaa": "ALBUMARTISTSORT", "soco": "COMPOSERSORT",
}
MP4_ATOMS = {name: atom for atom, name in MP4_NAMES.items()}
FFPROBE_NAMES = {
    "ALBUM_ARTIST": "ALBUMARTIST", "SYNOPSIS": "LONGDESCRIPTION", "MVNM": "MOVEMENTNAME",
    "MVIN": "MOVEMENT", "GRP1": "GROUPING", "TIT1": "GROUPING", "TIT3": "SUBTITLE",
    "TRACK": "TRACKNUMBER", "DISC": "DISCNUMBER",
}
# Facts about the old file rather than the book.
IGNORED = {"ENCODER", "MAJOR_BRAND", "MINOR_VERSION", "COMPATIBLE_BRANDS", "CREATION_TIME",
           "METADATA_BLOCK_PICTURE", "HANDLER_NAME", "VENDOR_ID", "DURATION"}
# The same goes for these, which other programs write. They are compared without spaces, dashes and underscores.
LEFTOVERS = {"ENCODEDBY", "ENCODERSETTINGS", "ENCODEROPTIONS", "ENCODINGPARAMS", "ENCODINGSETTINGS", "ENCODINGTOOL",
             "ENCODINGTIME", "ENCODEDDATE", "DATEENCODED", "TAGGINGTIME", "TAGGEDDATE", "DATETAGGED", "TOOL",
             "WRITINGAPPLICATION", "WRITINGLIBRARY", "TENC", "TSSE", "TDEN", "TDTG", "TLEN",
             "ITUNSMPB", "ITUNNORM", "ITUNPGAP", "BPS", "NUMBEROFFRAMES", "NUMBEROFBYTES"}
LEFTOVER_STARTS = "ITUNESCDDB", "STATISTICS"
FREEFORM = "----:com.apple.iTunes:"
# In m4b files: the program, and who bought the file and when.
LEFTOVER_ATOMS = {"\xa9enc", "\xa9too", "apID", "ownr", "purd", "akID", "sfID"}
# These hold numbers and have no name here. They stay in an m4b file as they are.
NUMBERS = {"\xa9mvc", "akID", "atID", "cmID", "cnID", "covr", "cpil", "geID", "gnre", "hdvd", "pcst", "pgap", "plID",
           "rtng", "sfID", "shwm", "stik", "tmpo", "tves", "tvsn"}

# The tags that can have the series, the one that counts first, each with its part.
SERIES_TAGS = [("SERIES", "SERIES-PART"), ("SHOW", "EPISODE_ID"), ("MOVEMENTNAME", "MOVEMENT")]
# Where other programs put what many players only look for under one name.
OTHER_NAMES = {
    "ARTIST": ["AUTHOR", "AUTHORS", "WRITER", "ALBUMARTIST"],
    "COMPOSER": ["NARRATOR", "NARRATORS", "NARRATEDBY", "NARRATED BY", "NARRATED_BY", "READER",
                 "READ BY", "PERFORMER"],
    "GENRE": ["GENRES", "CATEGORY", "CATEGORIES"],
}
# Other names for what has a field of its own, without spaces, dashes and underscores.
VARIANTS = {"DATE": ["DATE", "RELEASEDATE", "PUBLISHDATE", "PUBLICATIONDATE"],
            "PUBLISHER": ["PUBLISHER", "ORGANIZATION", "LABEL"],
            "LANGUAGE": ["LANGUAGE", "LANG"],
            "ASIN": ["ASIN", "AUDIBLEASIN", "CDEK"],
            "DESCRIPTION": ["DESCRIPTION", "LONGDESCRIPTION", "SYNOPSIS"]}
OTHER_SERIES = ["SERIESNAME", "SERIES NAME", "SERIES_NAME", "SERIES-NAME", "SERIES TITLE",
                "SERIESTITLE", "SERIES_TITLE", "BOOK SERIES", "BOOKSERIES"]
OTHER_PARTS = ["SERIES PART", "SERIES_PART", "SERIESPART", "SERIES INDEX", "SERIES_INDEX",
               "SERIES-INDEX", "SERIESINDEX", "SERIES NUMBER", "SERIES_NUMBER", "SERIES-NUMBER",
               "SERIES SEQUENCE", "SERIES_SEQUENCE", "SERIES-SEQUENCE", "SERIESSEQUENCE",
               "BOOK NUMBER", "BOOKNUMBER", "VOLUME"]
# Where the part of a book without a series is. Players may not show that one.
LONE_PARTS = ["SERIES-PART", "PART", *(name for name in OTHER_PARTS if name != "VOLUME")]
SERIES_IN_TEXT = re.compile(
    r"(?:^|[\n/])\s*Series:\s*([^\n/]+?),\s*(?:Book|Part|Volume|Vol\.?)\s+([\w.]+)", re.I)
# Several values of one tag are shown and typed like this, as in Mp3tag.
SEPARATOR = "\\\\"


JOINED = " (joined)"            # the end of the key of a book of several files


def is_reserved(name):
    """Tags that the converter writes by itself, or that are about the old file."""
    return name in IGNORED or _is_chapter_tag(name) or _is_leftover(name)


def _is_leftover(name):
    plain = re.sub(r"[\s_-]", "", name.upper())
    return plain in LEFTOVERS or plain.startswith(LEFTOVER_STARTS)


def _is_chapter_tag(name):
    return name.startswith("CHAPTER") and name[7:10].isdigit()


def _keep(tags):
    return {name: values for name, values in tags.items() if values and not is_reserved(name)
            and not name.startswith("ID3V2_PRIV")}


def _mp4_name(key):
    """The tag that is in an atom, or None. A text that is not known here is called like its atom."""
    if key.startswith("----:"):
        return key.split(":", 2)[2].upper()
    if key in NUMBERS or key in LEFTOVER_ATOMS or not key.isprintable():     # QuickTime only counts its keys
        return MP4_NAMES.get(key)
    return {"trkn": "TRACKNUMBER", "disk": "DISCNUMBER"}.get(key) or MP4_NAMES.get(key) or key.upper()


def _mp4_to_names(atoms):
    found = {}
    # The atom that players prefer comes last in MP4_NAMES, and it should win here.
    order = {key: number for number, key in enumerate(MP4_NAMES)}
    for key in sorted(atoms or {}, key=lambda k: -order.get(k, -1)):
        name, value = _mp4_name(key), atoms[key]
        if name is None:
            continue
        if key.startswith("----:"):
            values = [bytes(v).decode("utf-8", "replace") for v in value]
        elif key in ("trkn", "disk"):
            values = [f"{number}/{total}" if total else str(number) for number, total in value]
        else:
            values = [str(v) for v in value]
        found.setdefault(name, values)
    return _keep(found)


def _names_to_mp4(name, values):
    """The atoms for one tag."""
    try:
        number, _, total = values[0].partition("/")
        if name in ("TRACKNUMBER", "DISCNUMBER"):
            return {"trkn" if name == "TRACKNUMBER" else "disk": [(int(number), int(total or 0))]}
        if name == "MOVEMENT":
            return {"\xa9mvi": [int(number)], **({"\xa9mvc": [int(total)]} if total else {})}
    except ValueError:
        pass  # not a plain number, so keep it as a custom tag
    if name in MP4_ATOMS and name != "MOVEMENT":
        return {MP4_ATOMS[name]: list(values)}
    return {FREEFORM + name: [MP4FreeForm(v.encode("utf-8")) for v in values]}


def written_as(name):
    """What a tag is called in an .opus file, and in an .m4b file."""
    return name, next(iter(_names_to_mp4(name, ["1"]))).removeprefix(FREEFORM)


# This is in every file from here, in the place for the program that made it.
MAKER = "Audiothecary"
MAKERS = [MAKER], ["Voice Audiobook Converter"]       # also the old name of the app
WHOLE_DATE = "RELEASEDATE"


def _derived(tags):
    """What other players and servers look for, for a book that does not have it by itself.

    It is worked out again whenever tags are written, and left out when such a file is read. So it always
    follows the title, author, series and part.
    """
    book, found = Book(Path(), tags=tags), {}
    if book.title and not book.tag("TITLE"):
        found["TITLE"] = [book.title]
    if book.author and not book.tag("ALBUMARTIST"):
        found["ALBUMARTIST"] = list(tags["ARTIST"])
    if book.title and book.series and book.part and not book.tag("ALBUMSORT"):
        # Two digits, so that players which sort by this put part 10 after part 9.
        number = re.fullmatch(r"(\d+)(\.\d+)?", book.part)
        part = number[1].zfill(2) + (number[2] or "") if number else book.part
        found["ALBUMSORT"] = [f"{book.series} {part} - {book.title}"]
    return found


def _without_derived(tags):
    """The tags of a file from here, as they were before it was written.

    A title that is the same as the album can stay, because editing the title changes both.
    """
    tags = dict(tags)
    for name in ("ALBUMSORT", "ALBUMARTIST"):
        others = {n: values for n, values in tags.items() if n != name}
        if name in tags and _derived(others).get(name) == tags[name]:
            tags = others
    return tags


def _split_date(tags):
    """Only the year as the date, and the whole date in a tag of its own.

    Audiobookshelf counts with what is in the date, so that has to be a number.
    """
    book = Book(Path(), tags=tags)
    values = tags.get(book.tag_of("DATE"), [])
    if not values or not re.match(r"\d{4}", values[0].strip()):
        return tags
    tags, year = dict(tags), [values[0].strip()[:4]]
    tags["DATE"] = year
    if values == year:
        tags.pop(WHOLE_DATE, None)
    else:
        tags[WHOLE_DATE] = list(values)
    return tags


def _join_date(tags):
    """The opposite, for a file from here. If another program changed the date, that one counts."""
    if WHOLE_DATE not in tags or not tags.get("DATE"):
        return tags
    tags = dict(tags)
    whole, year = tags.pop(WHOLE_DATE), tags["DATE"][0]
    if len(year) == 4 and whole[0].strip().startswith(year):
        tags["DATE"] = whole
    return tags


def _for_players(tags):
    """The tags as they are written into a converted book."""
    return _split_date(_plain_lines(_keep({**tags, **_derived(tags)})))


def _plain_lines(tags):
    """Every line ends with one character, and not with the two of Windows, which some players show as two lines."""
    return {name: [value.replace("\r\n", "\n").replace("\r", "\n") for value in values] for name, values in tags.items()}


def split_genres(values):
    """Single genres, each only once."""
    found = {}
    for genre in (part.strip() for value in values for part in value.split(";")):
        if genre:
            found.setdefault(genre.casefold(), genre)
    return list(found.values())


def _vorbis_key(name):
    return "".join(c if " " <= c <= "}" and c != "=" else "_" for c in name)


# ---------------------------------------------------------------- reading a book

@lru_cache(10_000)      # the list of books asks for it many thousand times, and there are only so many names
def _plain(tag):
    return re.sub(r"[\s_-]", "", tag)


@dataclass(eq=False)
class Book:
    path: Path
    subfolder: Path = Path()        # where it sat inside the folder that was dropped
    size: int = 0
    modified: int = 0               # when the file was changed last, in nanoseconds
    duration: float = 0
    codec: str = ""
    bitrate: int = 0
    channels: int = 0
    channel_layout: str = ""
    sample_rate: int = 0
    profile: str = ""               # of the codec, such as LC
    container: str = ""
    offset: float = 0               # when the audio starts, in seconds
    track_language: str = ""        # the code that the audio itself has
    tags: dict = field(default_factory=dict)        # what the converted book gets
    file_tags: dict = field(default_factory=dict)   # exactly what is in the file
    added: dict = field(default_factory=dict)       # filled in from tags that many players do not read
    chapters: list = field(default_factory=list)    # (start in seconds, title)
    has_cover: bool = False
    file_has_cover: bool = False
    file_cover_size: int = 0
    made_here: bool = False         # whether the file says that this app made it
    new_cover: bytes | None = None  # None: the one in the file, empty: no cover
    file_chapters: list = field(default_factory=list)   # as they are in the file, see from_the_start
    has_opening: bool = False       # whether the first one there starts later, so that an opening was put before it
    # What is left to look at after finding chapters by listening, see doubts and not_heard.
    unsure: dict = field(default_factory=dict)          # start of a chapter: why
    lost: tuple = ("", 0)                               # the chapters that are missing, and how many there would be
    locked: frozenset = frozenset()     # (start, title) of the chapters that are right for sure, see locks
    untimed: list = field(default_factory=list)         # titles without a time, see untimed.py. They are never written
    # Only for a book of several files, which joining.py makes. Its path is only a name in their folder.
    files: list = field(default_factory=list)           # a Book for each, in order
    cover_file: Path | None = None                      # a picture next to them
    chapters_from: str = ""                             # see joining.CHAPTERS
    measured: dict = field(default_factory=dict)        # the exact length, see _measure

    def __post_init__(self):
        self.file_chapters = list(self.chapters)

    @property
    def originals(self):
        """The files that this book is made of."""
        return [file.path for file in self.files] or [self.path]

    @property
    def key(self):
        """What a book is remembered by. For several files, it does not depend on their order."""
        if self.files:
            return min(map(str, self.originals)) + JOINED
        return str(self.path)

    def tag(self, *names):
        for name in names:
            if self.tags.get(name):
                return self.tags[name][0].strip()
        return ""

    # The first of these tags that is there counts. The order is one that audiobook players use.
    @property
    def title(self):
        return self.tag("ALBUM", "TITLE")

    @property
    def author(self):
        return self.tag("ARTIST")

    @property
    def series(self):
        return self._series_and_part()[0]

    @property
    def part(self):
        return self._series_and_part()[1]

    @property
    def narrator(self):
        return self.tag("COMPOSER")

    @property
    def genre(self):
        return self.tag("GENRE")

    @property
    def genres(self):
        """Every genre by itself, because a book can have several."""
        return split_genres(self.tags.get("GENRE", []))

    def _series_and_part(self):
        for series_tag, part_tag in SERIES_TAGS:
            series = self.tag(series_tag)
            if series:
                part = self.tag(part_tag)
                if part_tag == "MOVEMENT":
                    part = part.partition("/")[0]
                part = part or self.tag("PART")
                return series.partition(";")[0].strip(), part.partition(";")[0].strip()
        for group in self.tag("GROUPING").split(";"):
            match = re.fullmatch(r"(.+) #([^#\s]+)", group.strip())
            if match:
                return match[1].strip(), match[2]
        return "", self.tag(*LONE_PARTS).partition(";")[0].strip()

    # ---- editing. Nothing here touches the file: the changes go into the converted book.

    def _variants(self, name):
        """The tags of this book that hold what usually is in this one, the best one first."""
        order = VARIANTS.get(name, [])
        found = [tag for tag in self.tags
                 if tag == name or order and _plain(tag) in order]
        # Often DATE is only the year, and another tag has the whole date. If the years differ, that
        # one is about something else, or was left behind when a program changed the year.
        year = re.match(r"\d{4}", self.tag("DATE"))
        whole = [tag for tag in found if name == "DATE"
                 and re.match(r"\d{4}-\d\d-\d\d", self.tag(tag))
                 and (not year or self.tag(tag).startswith(year[0]))]
        return sorted(found, key=lambda tag: (tag not in whole, tag != name,
                                              order and order.index(_plain(tag))))

    def tag_of(self, name):
        """The tag that a field shows and changes."""
        return next(iter(self._variants(name)), name)

    def get(self, name):
        """The text of a tag, or of a field such as "series" (in lower case)."""
        if name in ("title", "series", "part"):
            return getattr(self, name)
        tag = {"author": "ARTIST", "narrator": "COMPOSER"}.get(name) or self.tag_of(name)
        return SEPARATOR.join(self.tags.get(tag, []))

    def set(self, name, text):
        values = [v for v in text.split(SEPARATOR) if v.strip()]
        text = values[0].strip() if values else ""
        if name == "title":
            if self.tags.get("TITLE") == [self.title]:
                self._put("TITLE", values)
            self._put("ALBUM", values)
        elif name == "author":
            self._put("ARTIST", values)
            if "AUTHOR" in self.tags:
                self._put("AUTHOR", values)
        elif name == "narrator":
            self._put("COMPOSER", values)
            if "NARRATOR" in self.tags:
                self._put("NARRATOR", values)
        elif name in ("series", "part"):
            series = text if name == "series" else self.series
            part = text if name == "part" else self.part
            if not series:
                # Otherwise the old series would be found under its next name.
                for tag in ("SHOW", "MOVEMENTNAME"):
                    self._put(tag, [])
                if re.search(r" #[^#\s]+$", self.tag("GROUPING")):
                    if name == "series" and not self.tag(*LONE_PARTS):
                        part = ""       # it was in there as well
                    self._put("GROUPING", [])
            if not part:
                for tag in LONE_PARTS:
                    self._put(tag, [])
            self._put("SERIES", [series] if series else [])
            self._put("SERIES-PART", [part] if part else [])
        elif not values and name not in VARIANTS:
            self._remove(name)
        else:
            # The same thing can be in several tags, or only the year of a date.
            before = self.get(name)
            same = [tag for tag in self._variants(name)
                    if before.startswith(SEPARATOR.join(self.tags[tag]))]
            for tag in same or [name]:
                self._put(tag, values)

    def _remove(self, name):
        """Take out one tag. What the fields showed because of it moves to their own tags."""
        title, series, old = self.title, (self.series, self.part), self.tags.pop(name, [])
        if self.title != title:
            self._put("ALBUM", old)
        if (self.series, self.part) != series:
            for tag, text in zip(("SERIES", "SERIES-PART"), series):
                self._put(tag, [text] if text else [])

    def _put(self, name, values):
        if values:
            self.tags[name] = list(values)
        else:
            self.tags.pop(name, None)

    def can_swap(self):
        """Whether swapping would change anything. With only one name, that one moves to the other."""
        return self.get("author") != self.get("narrator")

    def swap_author_and_narrator(self):
        author, narrator = self.get("author"), self.get("narrator")
        self.set("author", narrator)
        self.set("narrator", author)

    def looks_swapped(self):
        """Whether the narrator seems to be in the place where players expect the author."""
        author, narrator = self.author.casefold(), self.narrator.casefold()
        if not author or not narrator or author == narrator:
            return False
        if self.tag("NARRATOR").casefold() == author or self.tag("AUTHOR").casefold() == narrator:
            return True
        text = "\n".join(self.tag(n) for n in ("COPYRIGHT", "COMMENT", "DESCRIPTION",
                                               "LONGDESCRIPTION")).casefold()
        if re.search(r"(?:narrated|read) by:?\s+" + re.escape(author), text):
            return True
        # A translation has the year of the original too, such as "2006; 2010".
        written = r"(?:\xa9|\(c\)|copyright)\s*(?:\d{4}[\s,;/&\u2013-]*(?:and\s+)?)*(?:by )?"
        return bool(re.search(written + re.escape(narrator), text)
                    and not re.search(written + re.escape(author), text))

    @property
    def cover_size(self):
        return self.file_cover_size if self.new_cover is None else len(self.new_cover)

    def set_cover(self, data):
        self.new_cover, self.has_cover = data, bool(data)

    @property
    def chapter_names(self):
        return [name for _, name in self.chapters]

    def set_chapter_names(self, names):
        """Rename all chapters, which keep their times."""
        if len(names) != len(self.chapters):
            raise ValueError("There must be one name for every chapter.")
        self.chapters = [(start, " ".join(name.split()))
                         for (start, _), name in zip(self.chapters, names)]

    def set_chapters(self, chapters):
        """Other chapters, as (start in seconds, name)."""
        chapters = from_the_start(chapters)
        if problem := chapter_problem(chapters, self.duration):
            raise ValueError(problem)
        self.chapters = [(start, " ".join(name.split())) for start, name in chapters]
        self.unsure, self.lost, self.untimed = {}, ("", 0), []

    @property
    def doubts(self):
        """start: why, for the chapters that are still there."""
        return {start: self.unsure[start] for start, _ in self.chapters if start in self.unsure}

    @property
    def locks(self):
        """The starts of the chapters whose start and title are both right. One that was changed since then is not locked."""
        return {chapter[0] for chapter in self.chapters if tuple(chapter) in self.locked}

    def lock(self, starts):
        """Only the chapters with these starts."""
        self.locked = frozenset(tuple(chapter) for chapter in self.chapters if chapter[0] in starts)

    @property
    def not_heard(self):
        """Which chapters are missing, until there are as many as there should be."""
        text, count = self.lost
        return text if len(self.chapters) < count else ""

    def take_heard(self, result):
        """The chapters of a listening.Result, and what it was not sure about."""
        self.chapters, self.unsure = list(result.chapters), dict(result.doubtful)
        self.lost = result.not_heard, len(result.chapters) + len(result.missing)
        self.lock(set(result.right))
        self.untimed = list(result.untimed)

    def original_tags(self):
        return {name: list(values) for name, values in {**self.file_tags, **self.added}.items()}

    def is_edited(self):
        return (self.new_cover is not None or self.chapters != self.file_chapters
                or self.tags != self.original_tags())

    def undo_edits(self):
        self.tags = self.original_tags()
        self.has_cover, self.new_cover = self.file_has_cover, None
        self.chapters = list(self.file_chapters)
        self.unsure, self.lost, self.locked, self.untimed = {}, ("", 0), frozenset(), []


OPENING_NAME = "Opening"    # for what comes before the first chapter, because nobody says what it is
OPENING = 3             # seconds before the first chapter that are no chapter of their own


def from_the_start(chapters):
    """The chapters with one that starts with the book. In an m4b file, the first one always does, whatever its time is. What comes
    before a first chapter that starts later is an opening, unless that is too short for one."""
    if not chapters or chapters[0][0] <= 0:
        return list(chapters)
    return [(0, chapters[0][1]), *chapters[1:]] if chapters[0][0] <= OPENING else [(0, OPENING_NAME), *chapters]


def chapter_problem(chapters, duration):
    """Why these chapters cannot be used, or an empty text."""
    starts = [start for start, _ in chapters]
    if any(later - start < 0.0009 for start, later in zip(starts, starts[1:])):
        return "Every chapter must start after the one before."
    if starts and (starts[0] < 0 or duration and starts[-1] >= duration):
        return "Every chapter must start inside the book."
    return ""


def _fill_in(book):
    """Copy what players need from the names that other programs use. Nothing is replaced."""
    def add(name, value):
        if value:
            book.added[name] = [value]
            book.tags[name] = [value]

    for name, others in OTHER_NAMES.items():
        if not book.tag(name):
            add(name, book.tag(*others))
    if not book.series:
        add("SERIES", book.tag(*OTHER_SERIES))
    if not book.series:
        match = SERIES_IN_TEXT.search("\n".join(
            book.tag(n) for n in ("COMMENT", "DESCRIPTION", "LONGDESCRIPTION")))
        if match:
            add("SERIES", match[1].strip())
            add("SERIES-PART", match[2])
    if book.series and not book.part:
        part = book.tag(*OTHER_PARTS)
        if part:
            add("SERIES", book.series)      # the part only counts next to its series
            add("SERIES-PART", part)


_real = {}          # paths that were looked up before


def real(path):
    """The path without links. It is looked up only once, because a network drive can be slow."""
    path = str(path)
    if path not in _real:
        _real[path] = Path(path).resolve()
    return _real[path]


def is_known_as(path, place):
    """Use what real() said at an earlier start."""
    _real.setdefault(str(path), Path(place))


def read_book(path, tools, subfolder=Path(), took=None):
    """took gets how many seconds each step needed, for the debug log."""
    path, began, took = Path(path), time.monotonic(), {} if took is None else took

    def step(name):
        nonlocal began
        took[name], began = time.monotonic() - began, time.monotonic()
    info = json.loads(_run([tools.ffprobe, "-v", "error", "-of", "json", "-show_format",
                            "-show_streams", "-show_chapters", str(path)], tools, f"Reading {path}"))
    streams = info.get("streams", [])
    step("opening it with ffprobe")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise ConversionError("There is no audio in this file.")
    start = float(info["format"].get("start_time") or 0)
    facts = path.stat()
    step("its size and date")
    chapters = [(float(c["start_time"]), c.get("tags", {}).get("title", "")) for c in info.get("chapters", [])]
    book = Book(
        path=path, subfolder=subfolder, size=facts.st_size, modified=facts.st_mtime_ns,
        duration=float(info["format"].get("duration") or audio.get("duration") or 0),
        codec=audio.get("codec_name", "?"),
        bitrate=int(audio.get("bit_rate") or info["format"].get("bit_rate") or 0),
        channels=int(audio.get("channels") or 0),
        channel_layout=audio.get("channel_layout", ""),
        sample_rate=int(audio.get("sample_rate") or 0), profile=audio.get("profile", ""),
        container=info["format"].get("format_long_name", ""),
        track_language=audio.get("tags", {}).get("language", "").removeprefix("und"),
        offset=max(0, float(audio.get("start_time") or start) - start),
        chapters=from_the_start(chapters), has_opening=len(from_the_start(chapters)) > len(chapters),
    )
    raw = {**audio.get("tags", {}), **info["format"].get("tags", {})}
    from_ffprobe = _keep({FFPROBE_NAMES.get(k.upper(), k.upper()): [v] for k, v in raw.items()})
    suffix = _kind(path)
    if suffix == "mp4":
        atoms = MP4(path).tags or {}
        # Some programs write QuickTime keys, which only ffprobe can read.
        book.file_tags = _mp4_to_names(atoms) or {
            name: values for name, values in from_ffprobe.items() if name != "LANGUAGE"}
        if atoms.get("\xa9too") in MAKERS:
            book.made_here = True
            book.file_tags = _join_date(_without_derived(book.file_tags))
            if "GENRE" in book.file_tags:
                book.file_tags["GENRE"] = split_genres(book.file_tags["GENRE"])
        book.has_cover = bool(atoms.get("covr"))
        book.file_cover_size = sum(map(len, atoms.get("covr") or []))
    elif suffix == "opus":
        opus = OggOpus(path)
        book.file_tags = _keep({key.upper(): list(opus[key]) for key in opus.keys()})
        if opus.get("ENCODER") in MAKERS:
            book.made_here = True
            book.file_tags = _join_date(_without_derived(book.file_tags))
        book.has_cover = "metadata_block_picture" in opus
    else:
        book.file_tags = from_ffprobe
        book.has_cover = any(s.get("disposition", {}).get("attached_pic") for s in streams)
    if not book.made_here and suffix in ("mp4", "opus") and "ALBUMSORT" in book.file_tags:
        # Update files also adds these to a file that another program made. They have to follow the other tags there too.
        if "ALBUMSORT" not in (tags := _without_derived(book.file_tags)):
            book.file_tags = tags
    step("its tags")
    book.file_has_cover = book.has_cover
    book.tags = {name: list(values) for name, values in book.file_tags.items()}
    _fill_in(book)
    return book


def _kind(path):
    """mp4, opus or other. Looks past the .part ending of an unfinished file."""
    name = path.name.lower().removesuffix(".part")
    suffix = Path(name).suffix
    if suffix in MP4_EXTENSIONS:
        return "mp4"
    return "opus" if suffix == ".opus" else "other"


def read_cover(book, tools):
    """The cover for the converted book, or None. Unless it was changed, exactly as in the file."""
    if book.new_cover is not None:
        return book.new_cover or None
    if not book.has_cover:
        return None
    if book.files:
        first = next((file for file in book.files if file.has_cover), None)
        return read_cover(first, tools) if first else book.cover_file.read_bytes()
    kind = _kind(book.path)
    if kind == "mp4":
        return bytes(MP4(book.path).tags["covr"][0])
    if kind == "opus":
        encoded = OggOpus(book.path)["metadata_block_picture"][0]
        return Picture(base64.b64decode(encoded)).data
    return _run([tools.ffmpeg, "-v", "error", "-i", str(book.path), "-map", "0:v:0",
                 "-frames:v", "1", "-c", "copy", "-f", "image2pipe", "-"],
                tools, f"Reading the cover of {book.path}")


def find_books(paths, output_dir=None, tell=lambda count: None, is_made=lambda path: False):
    """Turn dropped files and folders into (file, subfolder) pairs. tell(count) hears how many there are so far, and can
    raise Cancelled.

    Folders are searched all the way down. The output folder and any folder called Converted are
    left out, so that finished books are not converted a second time. is_made(path) knows others
    in those folders.
    """
    output_dir = output_dir and Path(output_dir).resolve()
    found = []
    for path in map(Path, paths):
        if path.is_file():
            if path.suffix.lower() in EXTENSIONS:
                found.append((path, Path()))
            tell(len(found))
            continue
        for folder, subfolders, names in os.walk(path):
            tell(len(found))
            subfolders[:] = sorted(
                s for s in subfolders
                if s.lower() != OUTPUT_FOLDER.lower()
                and (Path(folder) / s).resolve() != output_dir)
            for name in sorted(names):
                file = Path(folder) / name
                if (file.suffix.lower() in EXTENSIONS and not name.startswith(".")
                        and not _made_beside(file, names) and not is_made(file)):
                    found.append((file, Path(folder).relative_to(path)))
        tell(len(found))
    return found


@dataclass
class Place:
    """What is at the place where a book would be converted to."""
    target: Path
    size: int           # 0 if there is no converted file
    there: bool
    is_original: bool   # of one of the books
    copy: Path | None = None        # the copy that only got other tags, if there is one
    copy_to: Path | None = None     # and where it is or would go, if that was asked


def look_at_targets(books, originals, plan, plan_copies=lambda: (), copies=None):
    """A Place for each book. plan() gives the targets, and plan_copies() those of the copies that only get other tags.
    This asks the disk a lot, so not in the thread of the window."""
    found, targets = [], plan()
    for book, target, copy_to in itertools.zip_longest(books[:len(targets)], targets, plan_copies()):
        known = copy_to and copies.target(book)
        known = known if known and known == copy_to else None
        if known and os.path.normcase(known) == os.path.normcase(target):   # converting replaces it
            found.append(Place(target, 0, False, False, known, copy_to))
            continue
        try:
            facts = target.stat()
        except (OSError, ValueError):
            found.append(Place(target, 0, False, False, known, copy_to))
            continue
        found.append(Place(target, facts.st_size if stat.S_ISREG(facts.st_mode) else 0, True, target.resolve() in originals,
                           known, copy_to))
    return found


# What the name of a converted book ends with if it is next to its original, and while it is made.
UNFINISHED = " (converting)"


BESIDE = f" ({MAKER})"


def _beside_before(settings):
    """What it was until version 1.6."""
    return f" ({settings.name})"


def _made_beside(file, names):
    """Whether this is a converted book next to its original, or what a crash left of one."""
    if file.stem.endswith(UNFINISHED):
        return True
    match = re.fullmatch(rf"(.+?)(?: \(first \d+ min\))?(?: \(\d+\))? \(({MAKER}|Opus|AAC)\)", file.stem)
    if not match or not any(
            Path(name).stem == match[1] and Path(name).suffix.lower() in EXTENSIONS for name in names):
        return False
    if match[2] != "AAC":
        return True
    # Many originals are AAC, so one of them could have such a name too.
    try:
        return (MP4(file).tags or {}).get("\xa9too") in MAKERS
    except (MutagenError, OSError):
        return False


# ---------------------------------------------------------------- converting

FOLDER, NEXT_TO, REPLACE = "folder", "next to", "replace"      # where the converted books go


def _could_be_ours(book):
    """Whether this app may have made this file. Many originals are AAC, so there it has to say so."""
    return _kind(book.path) != "other" and (book.codec == "opus" or book.codec == "aac" and book.made_here)


def is_converted(book, settings):
    """Whether this file is what converting would give, so that only its tags need a change."""
    return book.codec == settings.codec and _could_be_ours(book)


_lengths = {}       # of files that were looked at before, by (path, size, date)


def _as_long_as(book, path):
    """Whether this file can be the converted book, by its length."""
    try:
        facts = path.stat()
        about = str(path), facts.st_size, facts.st_mtime_ns
        if about not in _lengths:
            _lengths[about] = (MP4 if _kind(path) == "mp4" else OggOpus)(path).info.length
        return abs(_lengths[about] - book.duration) <= max(2, book.duration * 0.01)
    except (MutagenError, OSError):
        return False


def plan_targets(books, output_dir, settings, where=FOLDER, keep_folders=False,
                 made=None, again=False, folder_of=None, copies=None, copying=None,
                 name_of=None, stay=False):
    """Give every book its own output path, also when two books have the same file name.

    made (a MadeStore) knows which book a file was made from. So a book finds its own file again,
    and never takes the file of another book for its own. again says that books that are
    converted already are encoded once more. folder_of(book, name) gives the folder inside output_dir
    if it depends on the book. One that is converted already then stays where it is, because its tags
    can change later.

    copies is a TaggedStore. With copying, this is about copies that only get other tags, which keep the kind of their
    original. "all" plans one for each book, and "known" only gives those that are there, and None for the others.

    name_of(book, folder, ending) gives the name of a new file from the tags, without its ending, or nothing. A file that is
    there already keeps its name, see renaming.py. With REPLACE it is not used, because that file gets its name at the end.

    With stay, a book that has its file in a folder called Converted keeps it there. Up to 1.7, books went into such a folder
    beside them if nobody chose another one, and all of them would be converted again otherwise.
    """
    if copying:
        made, others = copies, [made]
    else:
        others = [copies]
    others = [store for store in (made, *others) if store]

    def key(path):
        return os.path.normcase(path)

    name_of = name_of if where != REPLACE else None

    def candidates(book, extra=BESIDE if where == NEXT_TO else "", plain=False):
        ending = "." + settings.container
        if where == REPLACE and is_converted(book, settings) and not again:
            ending = book.path.suffix       # only its tags can change
        ending = book.path.suffix if copying else ending
        stem = book.path.stem
        folder, tail = book.path.parent, f" (99){extra}{ending}"
        if name_of and not plain:
            stem = name_of(book, Path(output_dir) if where == FOLDER else folder, tail) or stem
        if where == FOLDER:
            folder = (folder_of(book, stem + ending) if folder_of else
                      Path(output_dir) / book.subfolder if keep_folders else Path(output_dir))
            if name_of and not plain:       # there can be less room for it in that folder
                stem = name_of(book, folder, tail) or book.path.stem
        yield folder / f"{stem}{extra}{ending}"
        for number in range(2, 100_000):
            yield folder / f"{stem} ({number}){extra}{ending}"

    def is_its_own(book, known):
        """Whether the file that was made from this book is where it would go now."""
        places = [path for path, _ in zip(candidates(book), range(50))]
        if where == NEXT_TO:
            places += [path for path, _ in zip(candidates(book, _beside_before(settings), True), range(50))]
        if name_of:             # from before its name came from the tags
            places += [path for path, _ in zip(candidates(book, plain=True), range(50))]
        if any(key(known) == key(path) for path in places):
            return True
        named = made.gave_name(known) and key(known.suffix) == key(places[0].suffix)       # see renaming.py
        if (stay and where == FOLDER and key(known.suffix) == key(places[0].suffix)
                and OUTPUT_FOLDER.lower() in (part.lower() for part in known.parent.parts)):
            return True
        if where == FOLDER and folder_of:
            inside = key(known).startswith(key(output_dir).rstrip(os.sep) + os.sep)
            return inside and (named or any(key(known.name) == key(path.name) for path in places))
        return where != REPLACE and named and key(known.parent) == key(places[0].parent)

    def first(book):
        """One that an older version made, if the app no longer knows from what."""
        old = [next(candidates(book, plain=True))] if name_of else []
        old += [next(candidates(book, _beside_before(settings), True))] if where == NEXT_TO else []
        there = [path for path in old if path.exists() and not (name_of and path.samefile(book.path))]
        return there[:1] if there and not next(candidates(book)).exists() else []

    def is_another(path, book):
        """Whether a file with a name from tags is another book. Titles are not as rare as the names of files."""
        copied = copies and copies.target(book)
        return bool(name_of) and path.exists() and not (copied and key(copied) == key(path)) and not _as_long_as(book, path)

    targets = [None] * len(books)
    # First those that have their file already, then the others around them.
    for index, book in enumerate(books):
        known = made and made.target(book)
        if known and is_its_own(book, known):
            targets[index] = known
    if copying == "known":
        return targets
    taken = {key(path) for path in targets if path}
    for index, book in enumerate(books):
        if targets[index] is None:
            for path in itertools.chain([] if copying else first(book), candidates(book)):
                # A copy never takes the place of a file that is no copy of the same book.
                other = (path.exists() and key(path) != key(book.path) if where == REPLACE or copying
                         else any(store.belongs_to_another(path, book) for store in others) or is_another(path, book))
                if key(path) not in taken and not other:
                    break
            taken.add(key(path))
            targets[index] = path
    return targets


def unfinished(target):
    """Where the new file is made that will replace an original."""
    return target.with_name(target.stem + UNFINISHED + target.suffix)


def replace_original(originals, new, target, trash):
    """Put the finished file new in the place of the originals, which go to the recycle bin.

    trash(path) says whether that worked.
    At every moment there is at least one complete book.
    """
    if target.exists() and not any(os.path.samefile(target, path) for path in originals):
        _keep_both(new, target)
        raise ConversionError(f"There is another file called {target.name}, so the original stays.")
    for number, original in enumerate(originals):
        if not trash(original) or original.exists():
            kept = _keep_both(new, target)
            what = "The original" if len(originals) == 1 else original.name
            moved = f" {number} of the {len(originals)} files are there already." if number else ""
            raise ConversionError(f"{what} could not be moved to the recycle bin, so it stays.{moved} "
                                  f"The converted book is next to it: {kept.name}")
    os.replace(new, target)
    return target


def _keep_both(new, target):
    number, kept = 2, target.with_name(target.stem + BESIDE + target.suffix)
    while kept.exists():
        kept = target.with_name(f"{target.stem} ({number}){BESIDE}{target.suffix}")
        number += 1
    os.replace(new, kept)
    return kept


# What happens to a book besides the encoding.
PREPARING, SEARCHING = "Preparing", "Finding quiet moments"
JOINING, WRITING = "Joining the parts", "Writing the tags"
CHECKING, REPLACING = "Checking", "Replacing the original"
STAGES = PREPARING, SEARCHING, JOINING, WRITING, CHECKING, REPLACING
UPDATING = "Updating"           # only the tags, which has no figure for how far it is


def convert(book, target, settings, tools, progress=None, cancelled=None,
            parts=1, pool=None, log=None, queued=None, debug=False, stage=None, over_copy=False, pauses=()):
    """Convert one book and check the result. The original is only ever read.

    progress is called with a list of (seconds done, seconds in total), one for every part that is
    encoded by itself. cancelled is a threading.Event. Encoding runs in the pool of threads if there
    is one, in that many parts at the same time. queued is called once all of it is waiting in the
    pool. log gets lines of text, and with debug also the commands and all that ffmpeg says. debug
    can be a function, which is asked every time, so that it can change while a book is converted.
    stage is called with the names in STAGES. Encoding only calls progress. over_copy says that what is at target is a copy
    of the original from copy_with_tags, which may be replaced. pauses are those of the whole book, if they are known already.
    """
    tools = tools.until(cancelled, log)
    _refuse_originals(book, target)
    if not (over_copy and target.is_file() and not _other_sound(book, target, tools)):
        _refuse_others(target, tools)
    target.parent.mkdir(parents=True, exist_ok=True)
    # The final name only appears once the book is complete and checked.
    part = target.with_name(target.name + ".part")
    if part.exists() and any(os.path.samefile(part, path) for path in book.originals):
        raise ConversionError("The original has the name of a temporary file. Rename it first.")
    log, queued = log or (lambda text: None), queued or (lambda: None)
    stage = stage or (lambda name: None)
    job, as_read = _Job(book, settings, tools, progress, log, debug, stage), book
    try:
        stage(PREPARING)
        split = parts > 1 and can_split(book)
        # What an MP3 file says about its length can be wrong, so it has to be read once before it is cut.
        mp3 = not book.files and _is_mp3(book.path)
        if book.files:
            with job.step("Measuring the files"):
                book = job.book = _measured(book, tools, pool)
        elif mp3 and split and pool:
            with job.step("Measuring the file"):
                job.book = _measured(replace(book, files=[replace(book)]), tools, pool)
            split = job.book.files[0].measured["places"] == EXACT
            book = replace(book, duration=job.book.duration, chapters=job.book.chapters)
        job.pauses = _pauses_as_measured(as_read, job.book, pauses)
        what = f"{len(book.files)} files in {book.path.parent}" if book.files else book.path
        log(f"Input: {what}, {book.codec} {book.bitrate // 1000} kbps, "
            f"{_clock(book.duration)}, {len(book.chapters)} chapters")
        log("Output: " + settings.summary())
        if parts > 1 and not split:
            why = (f"{book.path.suffix} files cannot be cut exactly" if not mp3 else
                   "this MP3 file is damaged or was made of several, so it cannot be cut exactly")
            log(f"Encoding in one piece, because {why}")
        if len(book.files) > MOST_INPUTS and not pool:
            with ThreadPoolExecutor(1) as pool:
                _encode_in_parts(job, part, 1, pool, queued)
        elif pool and (split or len(book.files) > MOST_INPUTS):
            try:
                _encode_in_parts(job, part, parts, pool, queued)
            except ConversionError as error:
                if len(book.files) > MOST_INPUTS:
                    raise
                log(f"Encoding in parts did not work, so now in one go. {error}")
                pool.submit(_encode, job, part).result()
        elif pool:
            whole = pool.submit(_encode, job, part)
            queued()
            whole.result()
        else:
            _encode(job, part)
        log("Writing the tags and the cover")
        stage(WRITING)
        if book.get("LANGUAGE") and not audio_language(book):
            log(f"The language {book.get('LANGUAGE')!r} is not known, so only the tag has it")
        with job.step("Writing the tags"):
            _write_tags(book, part, tools)
        stage(CHECKING)
        with job.step("Checking"):
            _check(book, part, tools)
        log("Checked: the tags, cover, chapters and length match the original")
        tools.go_on()       # from here on, the book is finished
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


class OtherLength(ConversionError):
    """The converted file does not belong to the book as it is now."""


def _times_from(book, result):
    """The book with the length and the times of the chapters of its converted file, or None if they are too far apart."""
    margin = max(2, book.duration * 0.01)       # what files say about their length is often a guess
    ours, there = [(book.duration, "")] + book.chapters, [(result.duration, "")] + result.chapters
    if len(ours) != len(there) or any(abs(a[0] - b[0]) > margin for a, b in zip(ours, there)):
        return None
    return replace(book, duration=result.duration, chapters=[(b[0], a[1]) for a, b in zip(ours[1:], there[1:])])


def _like_converted(book, target, tools, same_times=False, pool=None):
    """The book with its exact length, as when it was converted, if it is needed.

    That means decoding all files. same_times says that the times of the chapters did not change since it was converted.
    Then those of the converted file are right, and nothing has to be decoded.
    """
    result = read_book(target, tools)
    if not _could_be_ours(result):
        raise ConversionError("The file in the output folder was not made by this app.")
    if same_times and (book.files or _is_mp3(book.path)) and (known := _times_from(book, result)):
        return known
    if book.files:
        return _measured(book, tools, pool)
    if _is_mp3(book.path) and _other_length(book, result):
        # What an MP3 says about its length is often a guess.
        exact = _measured(replace(book, files=[replace(book)]), tools, pool)
        return replace(book, duration=exact.duration, chapters=exact.chapters)
    return book


def needs_update(book, target, tools, same_times=False, pool=None):
    """Whether the tags, cover or chapters of a converted book are not those of the book any more."""
    book = _like_converted(book, target, tools, same_times, pool)
    if problem := _other_length(book, read_book(target, tools)):
        raise OtherLength(problem)
    return bool(compare(book, target, tools))


def update_tags(book, target, tools, same_times=False, pool=None):
    """Bring the tags and cover of a book that is already converted up to date. Nothing is encoded.

    The new file only takes the place of the old one once it is complete and was checked.
    """
    _refuse_originals(book, target)
    book = _like_converted(book, target, tools, same_times, pool)
    part = target.with_name(target.name + ".part")
    try:
        copy_file(target, part, tools)
        if _kind(target) == "mp4":
            job = _Job(book, OpusSettings(), tools, None, tools.log)
            _update_chapters(job, part)
        _write_tags(book, part, tools)
        _check(book, part, tools)
        tools.go_on()
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def _other_sound(book, path, tools):
    """Why this file cannot be a copy of the book with other tags, or an empty text."""
    result = read_book(path, tools)
    if (result.codec, result.sample_rate, result.channels) != (book.codec, book.sample_rate, book.channels):
        return "sound is another one"
    return _other_length(book, result)


def copy_problems(book, path, tools):
    """What a copy of the original does not have as the book has it now. An empty list means that it has everything."""
    result, problems = read_book(path, tools), []
    if problem := _other_sound(book, path, tools):
        problems.append(problem)
    file = MP4(path) if _kind(path) == "mp4" else OggOpus(path)

    def plain(tags, name):
        values = tags.get(name, [])
        return " ".join("; ".join(split_genres(values) if name == "GENRE" else values).split())
    # Reading a book leaves out what follows from its other tags, so that comes from the file itself. A copy without
    # edits can lack it, because then nothing is written.
    want, there = _join_date(_tags_to_save(book)), _join_date({**result.tags, **_tags_in(file)})
    lost = [name for name in {**want, **there} if plain(there, name) != plain(want, name)
            and (name in there or name in book.tags)]
    if lost:
        problems.append("tags differ (" + ", ".join(sorted(lost)) + ")")
    if read_cover(book, tools) != read_cover(result, tools):
        problems.append("cover differs")
    if len(book.chapters) != len(result.chapters) or any(
            abs(a[0] - b[0]) >= 0.25 or a[1] != b[1] for a, b in zip(book.chapters, result.chapters)):
        problems.append(f"chapters differ ({len(book.chapters)} expected, {len(result.chapters)} found)")
    return problems


def copy_with_tags(book, target, tools, own=False):
    """A copy of the file of a book with its edits. The sound is not encoded again, and the original is only read.

    own says that what is at target is an older copy of the same book, which it replaces. No other file is ever replaced.
    """
    if target.exists() and any(os.path.samefile(target, path) for path in book.originals):
        raise ConversionError("The copy with the new tags would replace the original. Choose another output folder.")
    if target.exists():
        if not own:
            raise ConversionError(f"There is already another file called {target.name}, so no copy was made.")
        if problem := _other_sound(book, target, tools):
            raise OtherLength(problem)
    part = unfinished(target)
    if part.exists() and any(os.path.samefile(part, path) for path in book.originals):
        raise ConversionError("The original has the name of a temporary file. Rename it first.")
    target.parent.mkdir(parents=True, exist_ok=True)
    # New chapters need the file twice for a moment.
    needed = book.path.stat().st_size * (2 if book.chapters != book.file_chapters else 1) + (1 << 20)
    if (free := shutil.disk_usage(target.parent).free) < needed:
        raise ConversionError(f"There is not enough room on the drive for a copy. It needs {needed >> 20:,} MiB, and "
                              f"{free >> 20:,} MiB are free.")
    try:
        copy_file(book.path, part, tools)
        changed = copy.copy(book)
        changed.path = part
        save_tags(changed, tools)
        if problems := copy_problems(book, part, tools):
            raise ConversionError("The copy did not match the book: " + "; ".join(problems))
        tools.go_on()
        if target.exists() and not own:         # it came in the meantime
            raise ConversionError(f"There is already another file called {target.name}, so no copy was made.")
        os.replace(part, target)
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise ConversionError("The drive is full, so no copy was made.") from None
        raise
    finally:
        part.unlink(missing_ok=True)
    return target


def can_hold_tags(book):
    """Whether the edits of this book can be written into its own file."""
    return not book.files and _kind(book.path) != "other"


def _tags_in(file):
    """The tags of an open file, with those that are left out when a book is read."""
    return _mp4_to_names(file.tags) if isinstance(file, MP4) else _keep({k.upper(): list(v) for k, v in file.items()})


def _tags_to_save(book):
    """The tags of a book with its edits, and with what follows from them. A value that followed before still does."""
    before = book.original_tags()
    others = {name: {n: v for n, v in before.items() if n != name} for name in before}
    tags = {name: values if values == before.get(name) else _plain_lines({name: values})[name]
            for name, values in book.tags.items()
            if values != before.get(name) or _derived(others[name]).get(name) != values}
    return {**tags, **_derived(tags)}


def save_tags(book, tools):
    """Write the edits into the file of the book itself, like a tag editor. The sound stays as it is.

    What was not edited stays, also tags that are not known here. What _derived adds is only filled in.
    """
    path, mp4 = book.path, _kind(book.path) == "mp4"
    file = MP4(path) if mp4 else OggOpus(path)
    if file.tags is None:
        file.add_tags()
    before = book.original_tags()
    if book.tags != before:
        raw = _tags_in(file)
        maker = file.tags.get("\xa9too") if mp4 else file.get("ENCODER")
        tags = _tags_to_save(book)
        if maker in MAKERS or book.get("DATE") != replace(book, tags=before).get("DATE"):
            tags = _split_date(tags)
        for name in {**raw, **before, **book.tags, **tags}:
            values = tags.get(name, [])
            if values == raw.get(name, []) or name == "GENRE" and values == before.get(name):
                continue
            if not mp4:
                file.pop(_vorbis_key(name), None)
                if values:
                    file[_vorbis_key(name)] = values
                continue
            for key in [k for k in file.tags if _mp4_name(k) == name]:
                del file.tags[key]
            if values:
                values = ["; ".join(split_genres(values))] if name == "GENRE" else values
                file.tags.update(_names_to_mp4(name, values))
        if mp4:
            if publisher := tags.get("PUBLISHER"):
                file.tags[FREEFORM + "PUBLISHER"] = [MP4FreeForm(v.encode("utf-8")) for v in publisher]
            for key, value in (("stik", [2]), ("pgap", True)):
                file.tags.setdefault(key, value)
    if book.new_cover is not None:
        _put_cover(file, book.new_cover, mp4)
    language = audio_language(book) if book.get("LANGUAGE") != replace(book, tags=before).get("LANGUAGE") else ""

    if mp4 and book.chapters != book.file_chapters:
        _save_with_chapters(book, file.tags, language, tools)
        return
    if book.chapters != book.file_chapters:
        for key in [k for k in file if _is_chapter_tag(k.upper())]:
            del file[key]
        _put_chapters(file, book.chapters)
    try:
        file.save()
        if mp4 and language:
            _set_language(path, language)
    except (MutagenError, OSError) as error:
        raise ConversionError(f"The tags could not be written into the file: {error}") from None


def _save_with_chapters(book, atoms, language, tools):
    """The chapters of an m4b file are a track of their own, so ffmpeg has to put the file together."""
    tracks = json.loads(_run([tools.ffprobe, "-v", "error", "-of", "json", "-show_streams",
                              str(book.path)], tools, f"Reading {book.path}")).get("streams", [])
    if sum(t.get("codec_type") == "audio" or t.get("codec_type") == "video"
           and not t.get("disposition", {}).get("attached_pic") for t in tracks) > 1:
        raise ConversionError("The chapters cannot be changed, because the file has more than one track.")
    part = book.path.with_name(book.path.name + ".part")
    job = _Job(book, OpusSettings(), tools, None, tools.log)
    try:
        _copy_with_chapters(job, book.path, part)
        new = MP4(part)
        if new.tags is None:
            new.add_tags()
        new.tags.clear()
        new.tags.update(atoms)
        new.save()
        _set_language(part, language or book.track_language)
        result = read_book(part, tools)
        if len(result.chapters) != len(book.chapters) or _other_length(book, result):
            raise ConversionError("The chapters could not be written.")
        tools.go_on()
        os.replace(part, book.path)
    except (MutagenError, OSError) as error:
        raise ConversionError(f"The tags could not be written into the file: {error}") from None
    finally:
        part.unlink(missing_ok=True)


def _refuse_originals(book, target):
    if target.exists() and any(os.path.samefile(target, path) for path in book.originals):
        raise ConversionError("The output would replace the original. Choose another folder.")


def _refuse_others(target, tools):
    """Never write over a book that this app did not make, also if overwriting is allowed."""
    if not target.is_file():
        return
    try:
        ours = _could_be_ours(read_book(target, tools))
    except Cancelled:
        raise
    except Exception:       # no book, or a broken one
        return
    if not ours:
        raise ConversionError(f"{target.name} is in the output folder already, and this app did not make it. "
                              "Choose another folder.")


def _check(book, part, tools):
    problems = compare(book, part, tools)
    if problems:
        raise ConversionError("The result did not match the original: " + "; ".join(problems))


@dataclass
class _Job:
    book: Book
    settings: object        # one of ENCODERS
    tools: Tools
    on_progress: object
    log: object
    debug: object = False
    stage: object = lambda name: None
    pauses: list = ()       # (start, end) of those that are known

    @property
    def debugging(self):
        return self.debug() if callable(self.debug) else self.debug

    @contextmanager
    def step(self, name):
        started = time.monotonic()
        yield
        if self.debugging:
            self.log(f"{name} took {time_text(time.monotonic() - started)}")

    @property
    def length(self):
        return self.book.duration

    def progress(self, parts):
        if self.on_progress:
            self.on_progress(parts)


def _encoder_args(job):
    args = job.settings.ffmpeg_args(job.book.sample_rate)
    return args + ["-ac", "2"] if job.book.channels > 2 else args


def _container_args(job, path):
    if job.settings.container == "opus":
        return ["-f", "opus", str(path)]
    # Without the timescale, ffmpeg 9.1 can write wrong times for chapters over about 50 minutes.
    args = ["-movie_timescale", "1000"]
    if len(job.book.chapters) > 255:
        # The short chapter list in m4b stops at 255, so only write the full chapter track.
        args += ["-movflags", "disable_chpl"]
    return args + ["-f", "mp4", str(path)]


@contextmanager
def _chapter_args(job, target, inputs=1):
    """The input after the sound, which has the chapters. Only for m4b, because _write_tags does .opus.

    The other tags are left out here, because _write_tags adds them all.
    """
    if job.settings.container == "opus":
        yield ["-map_chapters", "-1", "-map_metadata", "-1"]
        return
    path = target.with_name(target.name + ".chapters")
    try:
        path.write_bytes(chapter_file(job.book.chapters, job.length))
        # A plain "-map_metadata -1" would also remove the names of the chapters.
        yield ["-f", "matroska", "-i", str(path), "-map_chapters", str(inputs),
               "-map_metadata:g", "-1"]
    finally:
        path.unlink(missing_ok=True)


def _copy_with_chapters(job, source, target, priority=IN_BACKGROUND, samples=0):
    """Put finished audio into an m4b file with the chapters of the book. samples is only for an .aac file,
    which does not say itself how long it is."""
    rate = job.settings.rate(job.book.sample_rate) if samples else 0
    # The first packet comes before the start.
    early = ["-itsoffset", f"{-AAC_FRAME / rate:.6f}"] if samples else []
    with _chapter_args(job, target) as chapters:
        command = [*early, "-i", str(source), *chapters, "-map", "0:a:0", "-c", "copy"]
        # "error" hides a harmless warning about the frame size.
        _ffmpeg(job, command + _container_args(job, target), "", level="error", priority=priority)
    if job.settings.container == "m4b":
        _whole_last_packet(target)
        if samples:
            _start_and_end(target, samples, rate)
        elif _kind(source) == "mp4":
            _same_end(source, target)


def _update_chapters(job, path):
    """Give a finished m4b file the chapters of the book, if it has others."""
    want = job.book.chapters
    there = read_book(path, job.tools).chapters
    if len(want) == len(there) and all(abs(a[0] - b[0]) < 0.002 and a[1] == b[1]
                                       for a, b in zip(want, there)):
        return
    changed = path.with_name(path.name + ".new")
    try:
        _copy_with_chapters(job, path, changed)
        os.replace(changed, path)
    finally:
        changed.unlink(missing_ok=True)


def _encode(job, part):
    job.progress([(0, job.length)])
    started = time.monotonic()
    sound, wanted, _ = _sound(job.book)
    with _chapter_args(job, part, sound.count("-i")) as chapters:
        command = [*sound, *chapters, *wanted, *_encoder_args(job)]
        _ffmpeg(job, command + _container_args(job, part), "",
                lambda seconds: job.progress([(min(seconds, job.length), job.length)]))
    job.log(f"Encoded {_clock(job.length)} in {time_text(time.monotonic() - started)}")


# A track in the original has no time scale of its own, so ffmpeg takes that of the file.
HARMLESS = re.compile(r"\[[^\]]+\] stream \d+, timescale not set\s*")


def _worth_logging(text):
    """What ffmpeg said, without the one warning that never matters."""
    kept, hidden = [], False
    for line in text.splitlines():
        if not (hidden and re.fullmatch(r"\s*Last message repeated \d+ times?\s*", line)):
            hidden = bool(HARMLESS.fullmatch(line))
        if not hidden:
            kept.append(line)
    return "\n".join(kept).strip()


# The commands that run now and are not in the log: something for each, with its log and the text for it.
_running = {}


def log_running():
    """Log the commands that run already, for when the debug log is switched on in the middle."""
    for one in list(_running):
        log, text = _running.pop(one, (None, ""))
        if log:
            log(text)


def _ffmpeg(job, args, name, progress=lambda seconds: None, failed=lambda: False, level="warning",
            priority=IN_BACKGROUND):
    """Run ffmpeg to its end, or stop it, also when failed() says that another part did not work."""
    command = [job.tools.ffmpeg, "-hide_banner", "-loglevel",
               "info" if (debugging := job.debugging) else level, "-nostats", "-y",
               "-progress", "pipe:1", *args]
    tools, line = job.tools, subprocess.list2cmdline(command)
    one = object()
    if debugging:
        job.log(name + line)
    else:
        _running[one] = job.log, f"{name}running: {line}"
        if job.debugging:       # switched on just now
            log_running()
    try:
        code, _, messages = _execute(
            command, replace(tools, stopped=lambda: tools.stopped() or failed(), log=job.log),
            f"{name}Writing the sound of {job.book.path}", progress, priority)
    finally:
        _running.pop(one, None)
    if code:
        job.log(f"{name}ffmpeg stopped with code {code}. The command was: {line}")
    said = messages.decode(errors="replace").strip()
    if not code and not debugging:
        said = _worth_logging(said)
    if said:
        job.log(f"{name}ffmpeg says: {said}")
    if code:
        raise ConversionError(_last_lines(messages) or f"ffmpeg stopped with code {code}.")


def time_text(seconds):
    """How long something took, for the log."""
    if seconds < 59.95:
        return f"{seconds:.1f} s"
    return durations.length(seconds, 3600)


def _clock(seconds):
    return f"{int(seconds) // 3600:02}:{int(seconds) // 60 % 60:02}:{int(seconds) % 60:02}"


# ---------------------------------------------------------------- one book from several files

MOST_INPUTS = 40        # files in one command, which cannot be longer than 32,000 characters
MIXED = "aresample=48000{volume},aformat=sample_rates=48000:channel_layouts={layout}"


def _filter(book, file):
    """What makes the sound of this file like that of the others, if they are not all the same."""
    mixed = len({(f.sample_rate, f.channels, f.channel_layout) for f in book.files}) > 1
    # At other rates, a packet of Opus does not begin at a whole sample.
    if not mixed and file.sample_rate and file.sample_rate % 50 == 0 and file.channels <= 2:
        return ""
    layout = "stereo" if max(f.channels for f in book.files) > 1 else "mono"
    # ffmpeg would make one channel quieter when it becomes two.
    louder = ":rematrix_volume=1.41421356" if layout == "stereo" and file.channels == 1 else ""
    return MIXED.format(volume=louder, layout=layout)


EXACT, COUNTED, TIMED = "exact", "counted", "timed"
PIECE = 1800        # seconds of a long MP3 file that are measured by one process


def _measure(file, filters, tools):
    """The exact number of samples, their rate and channels, by decoding all of it.

    Also how to find a place in it again. It is EXACT if every packet became sound, because then the times
    in the file are the same as the places in the sound, also after a jump. Damaged files, and those that
    were made by putting several behind each other, have gaps in their times. So there the samples have to
    be counted from the start: COUNTED. If also the rate changes in the middle, only the times are left.
    """
    if filters not in file.measured:
        samples, rate, channels, read, changes = _decode(
            file, tools, after=["-af", filters] if filters else [])
        # A packet of which nothing is left, at the start or the end, does not count as a frame.
        packets, frames, errors, sound = read
        exact = not errors and packets - frames <= 4 and (filters or sound == samples)
        file.measured[filters] = samples, rate, channels, (
            TIMED if changes else EXACT if exact else COUNTED)
    return file.measured[filters]


def _measure_in_pieces(files, tools, pool):
    """Measure long MP3 files in several processes at once, if that gives the same as in one go.

    It does if every piece has no errors and exactly as many samples as it should. Then the file has no
    gaps and is EXACT. The others are left to _measure.
    """
    jobs = [(file, start, start + PIECE if start + 2 * PIECE <= file.duration else None)
            for file in files if _is_mp3(file.path) and "" not in file.measured
            for start in range(0, max(1, int(file.duration) - PIECE + 1), PIECE)
            if file.duration >= 2 * PIECE]

    def piece(job):
        file, start, end = job
        try:
            return _decode(file, tools, ["-ss", str(start)] if start else [],
                           ["-t", str(PIECE)] if end else [])
        except ConversionError:         # nothing there, because the file is shorter than it says
            return None

    results = list(pool.map(piece, jobs))
    for file in files:
        mine = [(job, result) for job, result in zip(jobs, results) if job[0] is file]
        if not mine or not all(result for _, result in mine):
            continue
        (_, start, _), (rest, rate, channels, (packets, frames, *_), _) = mine[-1]
        if packets - frames <= 4 and all(
                not changes and not read[2] and (r, c) == (rate, channels)
                and (end is None or samples == PIECE * rate)
                for (_, _, end), (samples, r, c, read, changes) in mine):
            file.measured[""] = start * rate + rest, rate, channels, EXACT


def _decode(file, tools, before=(), after=()):
    """What ffmpeg says about the sound: samples, rate, channels, (packets, frames, errors, samples
    before the filters), and whether something changes in the middle."""
    code, _, output = _execute(
        [tools.ffmpeg, "-hide_banner", "-nostats", "-progress", "pipe:1", "-v", "verbose", "-threads", "1",
         *before, "-i", str(file.path), "-map", "0:a:0", *after, "-c:a", "pcm_s16le", "-f", "null", "-"],
        tools, f"Measuring {file.path}", lambda seconds: None, IN_BACKGROUND)
    said = output.decode(errors="replace")
    size = re.search(r"frames encoded \((\d+) samples\)", said)
    kind = re.search(r"Audio: pcm_s16le.*?, (\d+) Hz, .*?, s16, (\d+) kb/s", said)
    read = re.search(r"(\d+) packets read .*?; (\d+) frames decoded; (\d+) decode errors "
                     r"\((\d+) samples\)", said)
    if code or not size or not kind or not read or not int(size[1]):
        raise ConversionError(f"{file.path.name} could not be read. " + _last_lines(output, 2))
    rate = int(kind[1])
    channels = max(1, round(int(kind[2]) * 1000 / rate / 16))
    return (int(size[1]), rate, channels, tuple(map(int, read.groups())),
            "Reconfiguring filter" in said)


def _measured(book, tools, pool=None):
    """The same book with the exact length of its files, and chapters that fit to that.

    What a file says about its own length is often not exact, above all in MP3.
    """
    if not pool:
        with ThreadPoolExecutor(processors()) as own:
            return _measured(book, tools, own)
    files = [replace(file, chapters=[]) for file in book.files]     # with the same measured
    found = replace(book, files=files)

    def measure(file):
        return _measure(file, _filter(found, file), tools)

    def all_files():
        _measure_in_pieces([f for f in files if not _filter(found, f)], tools, pool)
        return list(pool.map(measure, files))

    # Files can also say the wrong thing about their rate. Then they are measured as they really are.
    lengths = all_files()
    if not _filter(found, files[0]):
        for file, (_, rate, channels, _) in zip(files, lengths):
            if (rate, channels) != (file.sample_rate, file.channels):
                file.sample_rate, file.channels, file.channel_layout = rate, channels, ""
        lengths = all_files()
    found.sample_rate, found.channels = lengths[0][1:3]
    before, starts, chapters = [0], [0], []
    for old, (samples, *_) in zip(book.files, lengths):
        before.append(before[-1] + old.duration)
        starts.append(starts[-1] + samples)
    rate = found.sample_rate
    for start, name in book.chapters:
        index = min(bisect_right(before, start), len(files)) - 1
        first, end = starts[index] / rate, starts[index + 1] / rate
        chapters.append((min(first + start - before[index], end - 0.001), name))
    found.chapters, found.duration = chapters, starts[-1] / rate
    for file, start, end, length in zip(files, starts, starts[1:], lengths):
        file.measured = {"start": start, "end": end, "places": length[3]}
    return found


def _sound(book, start=0, end=None):
    """What gives ffmpeg the sound of a book, or a stretch of it.

    Gives the inputs, what to take from them, and what still has to be left out at the start.
    """
    if not book.files:
        seek = ["-ss", f"{start + book.offset:.6f}"] if start else []
        return [*seek, "-i", str(book.path)], ["-map", "0:a:0"], []
    first, last = round(start * book.sample_rate), book.files[-1].measured["end"]
    if end is not None:
        last = min(last, round(end * book.sample_rate))
    files = [f for f in book.files if f.measured["end"] > first and f.measured["start"] < last]
    early, rate = first - files[0].measured["start"], book.sample_rate      # in samples
    inputs, chain, names = [], "", ""
    for number, file in enumerate(files):
        filters = _filter(book, file)
        inputs += ["-threads", "1"]
        if number == 0 and early:
            if can_seek(file.path) and not filters:
                inputs += ["-ss", f"{early / rate + file.offset:.6f}"]
                early = 0
            elif file.measured["places"] == COUNTED:
                inputs += ["-itsoffset", f"{-early / rate:.6f}"]
                filters = f"{filters}{filters and ','}atrim=start_sample={early}"
                early = 0
            elif _is_mp3(file.path) and file.measured["places"] == EXACT and early >= 2 * rate:
                # The first moment after a jump sounds different, because MP3 packets need the ones before
                # them. So it goes to a whole second before the place, and the rest is left out exactly.
                # Never with "-fflags +fastseek", which only estimates the place.
                seconds = early // rate - 1
                inputs += ["-ss", str(seconds)]
                early -= seconds * rate
        inputs += ["-i", str(file.path)]
        if filters:
            chain += f"[{number}:a:0]{filters}[a{number}];"
        names += f"[a{number}]" if filters else f"[{number}:a:0]"
    skip = ["-ss", f"{early / rate:.6f}"] if early else []
    if len(files) == 1 and not chain:
        return inputs, ["-map", "0:a:0"], skip
    return (inputs, ["-filter_complex", f"{chain}{names}concat=n={len(files)}:v=0:a=1[sound]",
                     "-map", "[sound]"], skip)


def _with_fewer_files(book, starts, grid, run_up):
    """More places to cut, so that no part has too many files for one command."""
    if len(book.files) <= MOST_INPUTS:
        return starts
    edges = [file.measured["start"] / book.sample_rate for file in book.files]
    found, count = [0], 0
    for place in sorted({*starts[1:], *edges[1:]}):
        if place in edges:
            count += 1
        cut = math.ceil(place / grid) * grid
        if place in starts or count >= MOST_INPUTS - 8 and cut - found[-1] > 2 * run_up:
            found.append(place if place in starts else cut)
            # The run-up and the end of a part can reach into some files more.
            count = 0
    return sorted(set(found))


# ---------------------------------------------------------------- one book in parts

# Every part starts this much early. Those packets are thrown away, but they let the encoder settle,
# so that its first real packet fits onto the last one of the part before.
RUN_UP = 1.2
SHORTEST_PART = 120


def _is_mp3(path):
    return path.suffix.lower() == ".mp3"


def jump(place):
    """(before the input, after it) for ffmpeg, to begin at a place. It goes to a moment before it and leaves that out:
    Opus and MP3 sound wrong right after a jump, because their packets need the ones before them."""
    early = min(place, 0.4)
    return (["-ss", f"{place - early:.6f}"], ["-ss", f"{early:.6f}"]) if place > 0 else ([], [])


def can_seek(path):
    """Whether one jump leads to the exact same moment. MP3 needs more care, see _sound, and Ogg Vorbis
    is read from its start."""
    return path.suffix.lower() not in (".mp3", ".ogg", ".oga")


def can_split(book):
    # Also with discontinuous transmission, because every frame has a packet, only a tiny one in silence.
    return bool(book.files) or can_seek(book.path) or _is_mp3(book.path)


def processors():
    """How many processors this app may use. That many processes at the same time are the fastest."""
    count = getattr(os, "process_cpu_count", os.cpu_count)      # new in Python 3.13
    return count() or 1


@lru_cache(1)
def cores():
    """How many cores the processor has. Many can do two things each, which helps less than another core."""
    found = 0
    try:
        if sys.platform == "win32":
            size = ctypes.c_uint32()
            tell = ctypes.windll.kernel32.GetLogicalProcessorInformation
            tell(None, ctypes.byref(size))
            said = (ctypes.c_uint64 * (size.value // 8))()
            if tell(said, ctypes.byref(size)):
                # Four numbers for each thing that it knows: which processors, what kind, and more about it. 0 is a core.
                found = sum(kind & 0xFFFFFFFF == 0 for kind in said[1::4])
        else:
            found = len({(path.read_text(), path.with_name("physical_package_id").read_text())
                         for path in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/topology/core_id")})
    except (OSError, AttributeError):
        pass
    return min(found, processors()) or processors()


def count_parts(seconds, processes):
    return max(1, min(processes, int(seconds // SHORTEST_PART)))


def _pauses_as_measured(book, measured, pauses):
    """(start, end) of the pauses in the book with its exact length. They were found with the lengths that the files claim.

    In a file whose claim is wrong, a jump lands in another place too, so what was found there does not count.
    """
    if not measured.files:
        return [(pause.start, pause.end) for pause in pauses]
    found, before, rate = [], 0, measured.sample_rate
    for old, new in zip(book.files or [book], measured.files):
        start, end = new.measured["start"] / rate, new.measured["end"] / rate
        if abs(end - start - old.duration) < 0.1:
            found += [(pause.start + start - before, pause.end + start - before) for pause in pauses
                      if before <= pause.start and pause.end <= before + old.duration]
        before += old.duration
    return found


def _in_pause(job, around, reach):
    """The middle of the longest known pause within so many seconds, or None."""
    near = [(end - start, (start + end) / 2) for start, end in job.pauses if abs((start + end) / 2 - around) <= reach]
    return max(near)[1] if near else None


_one_at_a_time = threading.Lock()


def levels_of(samples, step):
    """The loudness of every so many samples, as a sum."""
    # Only one thread of Python can compute at a time anyway. With a dozen that want to, the window hardly gets a turn.
    with _one_at_a_time:
        return [sum(map(abs, samples[i:i + step])) for i in range(0, len(samples) - step + 1, step)]


def _quiet_moment(job, around, reach=10):
    """The quietest moment within so many seconds, so that a cut never lands inside a word."""
    start = max(0, around - reach)
    sound, wanted, skip = _sound(job.book, start, around + reach)
    data = _run([job.tools.ffmpeg, "-v", "error", *sound, *wanted, *skip,
                 "-t", f"{around + reach - start:.3f}", "-ac", "1", "-ar", "8000",
                 "-f", "s16le", "-"], job.tools, f"{SEARCHING} in {job.book.path}")
    samples = array("h", data[:len(data) // 2 * 2])
    loudness = levels_of(samples, 160)
    if len(loudness) < reach * 10:
        raise ConversionError("There is less audio than expected.")
    width = 15      # 0.3 seconds
    quietest = min(range(len(loudness) - width),
                   key=lambda i: sum(loudness[i:i + width]))
    return start + (quietest + width / 2) * 0.02


def _encode_in_parts(job, target, count, pool, queued):
    """Encode several stretches of the book at once and join their packets.

    The packets land exactly where they would be if the book had been encoded in one go.
    """
    frame, step, run_up = job.settings.cutting(job.book.sample_rate)
    grid, aac = step * frame, job.settings.codec == "aac"
    # Less than half the way to the next cut, so that they always stay in order.
    reach = min(10, 0.45 * job.length / count)
    known = {place: _in_pause(job, place, reach) for place in (job.length * i / count for i in range(1, count))}
    if None in known.values():
        job.stage(SEARCHING)
    with job.step(SEARCHING):
        moments = pool.map(lambda place: _quiet_moment(job, place, reach) if known[place] is None else known[place], known)
        starts = _with_fewer_files(
            job.book, [0] + [round(moment / grid) * grid for moment in moments], grid, run_up * frame)
        count = len(starts)
    failed, done, ends = threading.Event(), [0.0] * count, [0.0] * count
    lengths = [end - start for start, end in zip(starts, [*starts[1:], job.length])]
    job.progress([(0, length) for length in lengths])
    job.log(f"Encoding in {count} parts" + (
        ", joined at " + ", ".join(map(_clock, starts[1:])) if job.debugging else ""))

    with tempfile.TemporaryDirectory(prefix="audiothecary-") as folder:
        def encode(index):
            start, last = starts[index], index == count - 1
            early = run_up * frame if index else 0
            length, began = lengths[index], time.monotonic()
            sound, wanted, skip = _sound(job.book, start - early,
                                         None if last else start + length + 0.5)
            args = [*sound, *wanted, *skip, "-map_chapters", "-1", "-map_metadata", "-1",
                    *_encoder_args(job)]
            if not last:
                args += ["-t", f"{length + early + 0.5:.6f}"]
            kind = "aac" if aac else "opus"
            path = Path(folder) / f"{index}.{kind}"

            def progress(seconds):
                ends[index] = seconds
                done[index] = min(max(0, seconds - early), length)
                job.progress(list(zip(done, lengths)))
            try:
                _ffmpeg(job, args + ["-f", "adts" if aac else "opus", str(path)], f"Part {index + 1}: ", progress,
                        failed.is_set)
            except BaseException:
                failed.set()
                raise
            progress(early + length)
            if job.debugging:
                took = time.monotonic() - began
                job.log(f"Part {index + 1} of {count} finished: {_clock(length)} in {time_text(took)}, "
                        f"{length / took:.0f}x speed")
            return path

        futures = [pool.submit(encode, index) for index in range(count)]
        queued()
        errors = [e for e in (f.exception() for f in futures) if e]
        if errors:
            raise next((e for e in errors if not isinstance(e, Cancelled)), errors[0])
        job.log("Joining the parts")
        job.stage(JOINING)
        joined = target if job.settings.container == "opus" else Path(folder) / ("joined." + job.settings.codec)
        paths, places, samples = [f.result() for f in futures], [round(s / frame) for s in starts], 0
        with job.step("Joining"):
            if aac:
                samples = _join_aac(paths, places, run_up, round(ends[-1] * AAC_FRAME / frame),
                                    joined, job.tools)
            else:
                _join(paths, places, run_up, round(frame * 48000), joined, job.tools)
        if job.settings.container == "m4b":
            # It is short, and would otherwise wait for the encoders of the next books.
            with job.step("Putting the audio into the m4b file"):
                _copy_with_chapters(job, joined, target, NO_WINDOW, samples)


def _read_packets(path):
    """The packets of an .opus file, and the position it ends at."""
    packets, position, unfinished = [], 0, False
    with open(path, "rb") as file:
        while True:
            try:
                page = OggPage(file)
            except EOFError:
                return packets, position
            for number, packet in enumerate(page.packets):
                if number == 0 and unfinished:
                    packets[-1] += packet
                else:
                    packets.append(packet)
            unfinished = not page.complete
            if page.position >= 0:
                position = page.position


def _aac_packets(path):
    """The packets of an .aac file, each with the header that says how long it is."""
    data, place, packets = path.read_bytes(), 0, []
    while place < len(data):
        head = data[place:place + 6]
        size = int.from_bytes(head[3:6], "big") >> 5 & 0x1FFF
        if len(head) < 6 or head[0] != 0xFF or size < 7 or place + size > len(data):
            raise ConversionError("A part is damaged.")
        packets.append(data[place:place + size])
        place += size
    return packets


def _join_aac(paths, first_packets, run_up, samples, target, tools):
    """Like _join, for AAC. samples is how long the last part is, and the result how long the book is."""
    with open(target, "wb") as out:
        for index, path in enumerate(paths):
            tools.go_on()
            packets, skip = _aac_packets(path), run_up if index else 0
            if index == len(paths) - 1:
                # One packet comes before the start, and the last one is only filled in part.
                if len(packets) <= skip or not 0 <= (len(packets) - 1) * AAC_FRAME - samples < AAC_FRAME:
                    raise ConversionError(f"Part {index + 1} has another length than expected.")
                out.write(b"".join(packets[skip:]))
                return samples + (first_packets[index] - skip) * AAC_FRAME
            count = first_packets[index + 1] - first_packets[index]
            if len(packets) < skip + count:
                raise ConversionError(f"Part {index + 1} is too short.")
            out.write(b"".join(packets[skip:skip + count]))


def _join(paths, first_packets, run_up, frame, target, tools):
    """frame is in samples at 48 kHz, first_packets says where in the book each part begins."""
    vendor = b"audiothecary"
    sequence = written = 0
    with open(target, "wb") as out:
        def write(packets, position, first=False, last=False):
            nonlocal sequence
            tools.go_on()
            page = OggPage()
            page.packets, page.position, page.sequence = packets, position, sequence
            page.serial, page.first, page.last = 1, first, last
            out.write(page.write())
            sequence += 1

        for index, path in enumerate(paths):
            (head, _, *packets), end = _read_packets(path)
            skip = run_up if index else 0
            last = index == len(paths) - 1
            if index == 0:
                write([head], 0, first=True)
                write([b"OpusTags" + len(vendor).to_bytes(4, "little") + vendor + bytes(4)], 0)
            if last:
                packets = packets[skip:]
            else:
                count = first_packets[index + 1] - first_packets[index]
                packets = packets[skip:skip + count]
                if len(packets) != count:
                    raise ConversionError(f"Part {index + 1} is too short.")
            if not packets:
                raise ConversionError(f"Part {index + 1} is empty.")
            page, size = [], 0
            for packet in packets:
                laces = len(packet) // 255 + 1
                if page and (size + laces > 255 or len(page) * frame >= 48000):
                    write(page, written * frame)
                    page, size = [], 0
                page.append(packet)
                size += laces
                written += 1
            # The very last position says how much of the last packet is real audio.
            position = end + (first_packets[index] - skip) * frame if last else written * frame
            write(page, position, last=last)


# ---------------------------------------------------------------- writing tags and checking

def _image_type(data):
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    raise ConversionError("The cover is neither JPEG nor PNG.")


def _put_cover(tags, cover, mp4):
    """Replace the cover in the tags of a file. An empty one removes it."""
    tags.pop("covr" if mp4 else "METADATA_BLOCK_PICTURE", None)
    if cover and mp4:
        png = _image_type(cover) == "image/png"
        tags["covr"] = [MP4Cover(cover, MP4Cover.FORMAT_PNG if png else MP4Cover.FORMAT_JPEG)]
    elif cover:
        picture = Picture()
        picture.type, picture.mime, picture.data = 3, _image_type(cover), cover
        tags["METADATA_BLOCK_PICTURE"] = [base64.b64encode(picture.write()).decode("ascii")]


def _put_chapters(tags, chapters):
    """An .opus file stores its chapters as tags. ffmpeg can write their times a second too late, so they
    are written here instead."""
    for number, (start, name) in enumerate(chapters):
        minutes, ms = divmod(round(start * 1000), 60_000)
        tags[f"CHAPTER{number:03}"] = (f"{minutes // 60:02}:{minutes % 60:02}:"
                                       f"{ms // 1000:02}.{ms % 1000:03}")
        tags[f"CHAPTER{number:03}NAME"] = name


def _mp4_atoms(book, tools):
    """Everything the tag list of an m4b file should hold for this book."""
    # From the same kind of file, take over the whole set as it is, then apply the differences.
    atoms = dict(MP4(book.path).tags or {}) if _kind(book.path) == "mp4" else {}
    for key in [key for key in atoms if key in LEFTOVER_ATOMS or is_reserved(_mp4_name(key) or "")]:
        del atoms[key]
    before, tags = _mp4_to_names(atoms), _for_players(book.tags)
    if genres := split_genres(tags.get("GENRE", [])):
        # Of several values, ffprobe and some players only read the first.
        tags["GENRE"] = ["; ".join(genres)]
    for name in {**before, **tags}:
        if before.get(name) != tags.get(name):
            for key in [k for k in atoms if _mp4_name(k) == name]:
                del atoms[key]
            if tags.get(name):
                atoms.update(_names_to_mp4(name, tags[name]))
    if tags.get("PUBLISHER"):
        # ffprobe, and so Audiobookshelf, only knows the one with a name.
        for key in [k for k in atoms if _mp4_name(k) == "PUBLISHER"]:
            del atoms[key]
        atoms.update(_names_to_mp4("PUBLISHER", tags["PUBLISHER"]))
        atoms[FREEFORM + "PUBLISHER"] = [MP4FreeForm(v.encode("utf-8")) for v in tags["PUBLISHER"]]
    # An audiobook, whose chapters or files follow each other without a gap.
    atoms.update({"stik": [2], "pgap": True, "\xa9too": [MAKER]})
    if _kind(book.path) != "mp4" or book.new_cover is not None:
        cover = read_cover(book, tools)
        _put_cover(atoms, cover, True)
    return atoms


def audio_language(book):
    """The code of the language for the audio itself, or nothing if it is not known."""
    return language_code(book.get("LANGUAGE")) or (
        "" if book.get("LANGUAGE") else language_code(book.track_language))


def _boxes(file, start, end):
    """The boxes of an mp4 file between two places, as (name, start of the content, end)."""
    while start + 8 <= end:
        file.seek(start)
        size, name, head = int.from_bytes(file.read(4), "big"), file.read(4), 8
        if size == 1:
            size, head = int.from_bytes(file.read(8), "big"), 16
        size = size or end - start
        if size < head:
            return
        yield name, start + head, min(start + size, end)
        start += size


def _inside(file, place, *names):
    """All boxes with the last name, in those with the names before it."""
    found = [place]
    for wanted in names:
        found = [(a, b) for outer in found for name, a, b in _boxes(file, *outer) if name == wanted]
    return found


def _audio_media(file):
    """The box with everything about the audio track, or nothing."""
    whole = 0, os.fstat(file.fileno()).st_size
    for media in _inside(file, whole, b"moov", b"trak", b"mdia"):
        handler, = _inside(file, media, b"hdlr")
        file.seek(handler[0] + 8)
        if file.read(4) == b"soun":
            return media
    return None


def _number(file, place, size=4):
    file.seek(place)
    return int.from_bytes(file.read(size), "big")


def _edit(file):
    """How long the audio is played, in milliseconds, and where that is written, as (place, size).

    None if the file has no such list, or a longer one than usual."""
    whole = 0, os.fstat(file.fileno()).st_size
    header = _inside(file, whole, b"moov", b"mvhd")
    for track in _inside(file, whole, b"moov", b"trak"):
        handler = _inside(file, track, b"mdia", b"hdlr")
        lists = _inside(file, track, b"edts", b"elst")
        if not header or not handler or not lists or _number(file, handler[0][0] + 8) != 0x736F756E:
            continue        # that was "soun"
        scale = _number(file, header[0][0] + (20 if _number(file, header[0][0], 1) == 1 else 12))
        start, size = lists[0][0], 8 if _number(file, lists[0][0], 1) == 1 else 4
        if _number(file, start + 4) != 1 or not scale:
            return None
        return math.ceil(_number(file, start + 8, size) * 1000 / scale), scale, (start + 8, size)
    return None


def _same_end(source, target):
    """Let the copied audio end where it does in the source. ffmpeg counts the last packet as a whole."""
    with open(source, "rb") as file:
        wanted = _edit(file)
    with open(target, "r+b") as file:
        there = _edit(file)
        if not wanted or not there or there[1] != 1000 or not 0 < there[0] - wanted[0] <= 130:
            return      # only ever a part of one packet
        place, size = there[2]
        file.seek(place)
        file.write(wanted[0].to_bytes(size, "big"))


def _start_and_end(path, samples, rate):
    """Say where the sound begins and ends in joined AAC packets, as when ffmpeg encodes into an m4b."""
    with open(path, "r+b") as file:
        if not (there := _edit(file)):
            raise ConversionError("The m4b file does not say how long the sound is.")
        _, scale, (place, size) = there
        file.seek(place)
        file.write((samples * scale // rate).to_bytes(size, "big") + AAC_FRAME.to_bytes(size, "big"))


def _set_language(path, code):
    """Write the language of the audio track. It has a fixed place, so nothing else moves."""
    with open(path, "r+b") as file:
        if not (media := _audio_media(file)):
            return
        header, = _inside(file, media, b"mdhd")
        file.seek(header[0])
        # The times before it take more room in the newer form.
        place = header[0] + (32 if file.read(1) == b"\x01" else 20)
        number = 0
        for letter in code or "und":
            number = number << 5 | ord(letter) - 0x60
        file.seek(place)
        file.write(number.to_bytes(2, "big"))


def _whole_last_packet(path):
    """Say that the last packet of the audio is as long as the others, as when ffmpeg encodes into an m4b.

    When it only copies packets, it writes how much of the last one is wanted. The edit list says that
    already, and players that go by both of them play some milliseconds too much.
    """
    with open(path, "r+b") as file:
        def number(place, size=4):
            return _number(file, place, size)

        media = _audio_media(file)
        table = _inside(file, media, b"minf", b"stbl", b"stts") if media else []
        # Two entries, each with how many packets and how long they are: all, and the last one.
        if not table or number(table[0][0] + 4) != 2 or number(table[0][0] + 16) != 1:
            return
        usual, last = number(table[0][0] + 12), table[0][0] + 20
        more = usual - number(last)
        if more <= 0:
            return
        file.seek(last)
        file.write(usual.to_bytes(4, "big"))
        header, = _inside(file, media, b"mdhd")
        place, size = (header[0] + 24, 8) if number(header[0], 1) == 1 else (header[0] + 16, 4)
        length = number(place, size) + more
        file.seek(place)
        file.write(length.to_bytes(size, "big"))


def _write_tags(book, part, tools):
    if _kind(part) == "mp4":
        target = MP4(part)
        if target.tags is None:
            target.add_tags()
        target.tags.clear()
        target.tags.update(_mp4_atoms(book, tools))
        target.save()
        _set_language(part, audio_language(book))
        return

    target = OggOpus(part)
    target.delete()
    target = OggOpus(part)
    _put_chapters(target, book.chapters)
    for name, values in {**_for_players(book.tags), "ENCODER": [MAKER]}.items():
        target[_vorbis_key(name)] = values
    cover = read_cover(book, tools)
    if cover:
        _put_cover(target, cover, False)
    target.save()


def _other_length(book, result):
    duration = book.duration
    # The length of an MP3 is often only an estimate, so allow more room there.
    margin = max(2, duration * 0.01) if _kind(book.path) == "other" and not book.files else 2
    if abs(duration - result.duration) > margin:
        return f"length differs ({duration:.0f}s expected, {result.duration:.0f}s found)"
    return ""


def compare(book, target, tools):
    """What is wrong with target compared to its original. An empty list means it is complete."""
    result, problems = read_book(target, tools), []

    if _kind(target) == "mp4":
        atoms = _mp4_atoms(book, tools)
        want, there = _mp4_to_names(atoms), _mp4_to_names(MP4(target).tags)
    else:
        want = {_vorbis_key(name): values
                for name, values in _for_players(book.tags).items()}
        there = _keep({key.upper(): list(values) for key, values in OggOpus(target).items()})
    lost = sorted(name for name in {**want, **there} if there.get(name) != want.get(name))
    if lost:
        problems.append("tags differ (" + ", ".join(lost) + ")")
    elif _kind(target) == "mp4" and dict(MP4(target).tags or {}) != atoms:
        problems.append("tags differ")
    if _kind(target) == "mp4" and result.track_language != audio_language(book):
        problems.append("the language of the audio differs")
    if read_cover(book, tools) != read_cover(result, tools):
        problems.append("cover differs")

    chapters = book.chapters
    # Some files start with a fraction of a second of padding, which shifts the chapters slightly.
    same = len(chapters) == len(result.chapters) and all(
        abs(a[0] - b[0]) < 0.25 and a[1] == b[1] for a, b in zip(chapters, result.chapters))
    if not same:
        problems.append(f"chapters differ ({len(chapters)} expected, {len(result.chapters)} found)")

    if problem := _other_length(book, result):
        problems.append(problem)
    return problems
