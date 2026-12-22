"""Converts audiobooks to Opus for the Voice player. No window code in here.

ffmpeg encodes the audio and writes the chapters. mutagen writes the tags and the cover, because
ffmpeg silently drops custom tags such as SERIES when it writes m4b. Every finished book is then
compared with its original before it gets its final name.
"""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from mutagen.flac import Picture
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus

EXTENSIONS = {".m4b", ".m4a", ".mp4", ".mp3", ".opus", ".ogg", ".oga", ".flac", ".mka"}
MP4_EXTENSIONS = {".m4b", ".m4a", ".mp4"}
OUTPUT_FOLDER = "Converted"
APP_DIR = Path(__file__).resolve().parent

# Stops a console window from flashing up for every ffmpeg call on Windows.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


class ConversionError(Exception):
    pass


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- settings

BANDWIDTHS = [
    ("Auto", 0),
    ("Narrowband (4 kHz)", 4000),
    ("Mediumband (6 kHz)", 6000),
    ("Wideband (8 kHz)", 8000),
    ("Super wideband (12 kHz)", 12000),
    ("Fullband (20 kHz)", 20000),
]
FRAME_LENGTHS = [2.5, 5, 10, 20, 40, 60]


@dataclass
class OpusSettings:
    container: str = "m4b"          # m4b or opus
    application: str = "audio"      # audio or voip
    bandwidth: int = 0              # highest audio frequency in Hz, 0 = let the encoder choose
    bitrate: int = 32               # kbps
    vbr: str = "on"                 # on, constrained or off
    complexity: int = 10
    frame_length: float = 20        # ms
    packet_loss: int = 0            # percent
    dtx: bool = False
    disable_phase_inversion: bool = False

    def ffmpeg_args(self, has_dtx):
        args = [
            "-c:a", "libopus",
            "-ar", "48000",
            "-b:a", f"{self.bitrate}k",
            "-vbr", self.vbr,
            "-application", self.application,
            "-compression_level", str(self.complexity),
            "-frame_duration", f"{self.frame_length:g}",
            "-packet_loss", str(self.packet_loss),
        ]
        if self.bandwidth:
            args += ["-cutoff", str(self.bandwidth)]
        if self.disable_phase_inversion:
            args += ["-apply_phase_inv", "0"]
        if self.dtx and has_dtx:
            args += ["-dtx", "1"]
        return args

    def summary(self):
        mode = {"on": "VBR", "constrained": "constrained VBR", "off": "CBR"}[self.vbr]
        return (f"Opus in .{self.container}, {self.bitrate} kbps {mode}, "
                f"complexity {self.complexity}, {self.frame_length:g} ms frames")


# ---------------------------------------------------------------- ffmpeg

@dataclass
class Tools:
    ffmpeg: str
    ffprobe: str
    version: str
    has_dtx: bool


def find_tools():
    """Look for ffmpeg next to the app first, then on the PATH."""
    path = os.pathsep.join([str(APP_DIR), str(APP_DIR / "bin"), os.environ.get("PATH", "")])
    ffmpeg, ffprobe = shutil.which("ffmpeg", path=path), shutil.which("ffprobe", path=path)
    if not ffmpeg or not ffprobe:
        raise ConversionError("ffmpeg and ffprobe were not found.")
    first_line = _run([ffmpeg, "-version"]).decode(errors="replace").splitlines()[0]
    options = _run([ffmpeg, "-hide_banner", "-h", "encoder=libopus"]).decode(errors="replace")
    if "libopus AVOptions" not in options:
        raise ConversionError("This ffmpeg was built without the libopus encoder.")
    return Tools(ffmpeg, ffprobe, first_line.split()[2], "-dtx" in options)


def _run(command):
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, **NO_WINDOW)
    if result.returncode:
        raise ConversionError(_last_lines(result.stderr) or "ffmpeg failed.")
    return result.stdout


def _last_lines(stderr, count=4):
    return "\n".join(stderr.decode(errors="replace").strip().splitlines()[-count:])


# ---------------------------------------------------------------- tags

# Tags are handled under their Vorbis names, which is what an .opus file uses.
MP4_NAMES = {
    "\xa9nam": "TITLE", "\xa9alb": "ALBUM", "\xa9ART": "ARTIST", "aART": "ALBUMARTIST",
    "\xa9wrt": "COMPOSER", "\xa9gen": "GENRE", "\xa9day": "DATE", "\xa9cmt": "COMMENT",
    "desc": "DESCRIPTION", "ldes": "LONGDESCRIPTION", "\xa9grp": "GROUPING", "cprt": "COPYRIGHT",
    "\xa9mvn": "MOVEMENTNAME", "\xa9mvi": "MOVEMENT", "\xa9too": "ENCODER",
}
MP4_ATOMS = {name: atom for atom, name in MP4_NAMES.items()}
FFPROBE_NAMES = {
    "ALBUM_ARTIST": "ALBUMARTIST", "SYNOPSIS": "LONGDESCRIPTION", "MVNM": "MOVEMENTNAME",
    "MVIN": "MOVEMENT", "GRP1": "GROUPING", "TRACK": "TRACKNUMBER", "DISC": "DISCNUMBER",
}
# Facts about the old file rather than the book.
IGNORED = {"ENCODER", "MAJOR_BRAND", "MINOR_VERSION", "COMPATIBLE_BRANDS", "CREATION_TIME",
           "METADATA_BLOCK_PICTURE", "HANDLER_NAME", "VENDOR_ID", "DURATION"}
FREEFORM = "----:com.apple.iTunes:"


def _is_chapter_tag(name):
    return name.startswith("CHAPTER") and name[7:10].isdigit()


def _keep(tags):
    return {name: values for name, values in tags.items()
            if values and name not in IGNORED and not _is_chapter_tag(name)}


def _mp4_to_names(tags):
    found = {}
    for key, value in (tags or {}).items():
        if key.startswith("----:"):
            name = key.split(":", 2)[2].upper()
            values = [bytes(v).decode("utf-8", "replace") for v in value]
        elif key in ("trkn", "disk"):
            name = "TRACKNUMBER" if key == "trkn" else "DISCNUMBER"
            values = [f"{number}/{total}" if total else str(number) for number, total in value]
        elif key in MP4_NAMES:
            name, values = MP4_NAMES[key], [str(v) for v in value]
        else:
            continue
        found.setdefault(name, values)
    return _keep(found)


def _write_mp4_names(mp4, tags):
    for name, values in tags.items():
        try:
            if name in ("TRACKNUMBER", "DISCNUMBER"):
                number, _, total = values[0].partition("/")
                mp4["trkn" if name == "TRACKNUMBER" else "disk"] = [(int(number), int(total or 0))]
                continue
            if name == "MOVEMENT":
                mp4["\xa9mvi"] = [int(values[0])]
                continue
        except ValueError:
            pass  # not a plain number, so keep it as a custom tag
        if name in MP4_ATOMS and name != "MOVEMENT":
            mp4[MP4_ATOMS[name]] = values
        else:
            mp4[FREEFORM + name] = [MP4FreeForm(v.encode("utf-8")) for v in values]


def _vorbis_key(name):
    return "".join(c if " " <= c <= "}" and c != "=" else "_" for c in name)


# ---------------------------------------------------------------- reading a book

@dataclass
class Book:
    path: Path
    subfolder: Path = Path()        # where it sat inside the folder that was dropped
    size: int = 0
    duration: float = 0
    codec: str = ""
    bitrate: int = 0
    channels: int = 0
    tags: dict = field(default_factory=dict)
    chapters: list = field(default_factory=list)    # (start in seconds, title)
    has_cover: bool = False

    def tag(self, *names):
        for name in names:
            if self.tags.get(name):
                return self.tags[name][0].strip()
        return ""

    # These follow the order in which Voice looks for each field.
    @property
    def title(self):
        return self.tag("ALBUM", "TITLE")

    @property
    def author(self):
        return self.tag("ARTIST")

    @property
    def series(self):
        return self.tag("SERIES", "MOVEMENTNAME") or self._grouping()[0]

    @property
    def part(self):
        return self.tag("SERIES-PART", "MOVEMENT") or self._grouping()[1]

    @property
    def narrator(self):
        return self.tag("COMPOSER")

    @property
    def genre(self):
        return self.tag("GENRE")

    def _grouping(self):
        series, mark, part = self.tag("GROUPING").rpartition("#")
        return (series.strip(" ,"), part.strip()) if mark else ("", "")

    def missing(self):
        """What Voice could show or search for, but this book does not have."""
        fields = {"title": self.title, "author": self.author, "series": self.series,
                  "part": self.part, "narrator": self.narrator, "genre": self.genre,
                  "cover": self.has_cover, "chapters": self.chapters}
        return [name for name, value in fields.items() if not value]


def read_book(path, tools, subfolder=Path()):
    path = Path(path)
    info = json.loads(_run([tools.ffprobe, "-v", "error", "-of", "json", "-show_format",
                            "-show_streams", "-show_chapters", str(path)]))
    streams = info.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise ConversionError("There is no audio in this file.")
    book = Book(
        path=path, subfolder=subfolder, size=path.stat().st_size,
        duration=float(info["format"].get("duration") or audio.get("duration") or 0),
        codec=audio.get("codec_name", "?"),
        bitrate=int(audio.get("bit_rate") or info["format"].get("bit_rate") or 0),
        channels=int(audio.get("channels") or 0),
        chapters=[(float(c["start_time"]), c.get("tags", {}).get("title", ""))
                  for c in info.get("chapters", [])],
    )
    suffix = _kind(path)
    if suffix == "mp4":
        mp4 = MP4(path)
        book.tags = _mp4_to_names(mp4.tags)
        book.has_cover = bool(mp4.tags and mp4.tags.get("covr"))
    elif suffix == "opus":
        opus = OggOpus(path)
        book.tags = _keep({key.upper(): list(opus[key]) for key in opus.keys()})
        book.has_cover = "metadata_block_picture" in opus
    else:
        raw = {**audio.get("tags", {}), **info["format"].get("tags", {})}
        book.tags = _keep({FFPROBE_NAMES.get(k.upper(), k.upper()): [v] for k, v in raw.items()})
        book.has_cover = any(s.get("disposition", {}).get("attached_pic") for s in streams)
    return book


def _kind(path):
    """mp4, opus or other. Looks past the .part ending of an unfinished file."""
    name = path.name.lower().removesuffix(".part")
    suffix = Path(name).suffix
    if suffix in MP4_EXTENSIONS:
        return "mp4"
    return "opus" if suffix == ".opus" else "other"


def read_cover(book, tools):
    """The cover image exactly as it is stored in the book, or None."""
    if not book.has_cover:
        return None
    kind = _kind(book.path)
    if kind == "mp4":
        return bytes(MP4(book.path).tags["covr"][0])
    if kind == "opus":
        encoded = OggOpus(book.path)["metadata_block_picture"][0]
        return Picture(base64.b64decode(encoded)).data
    return _run([tools.ffmpeg, "-v", "error", "-i", str(book.path), "-map", "0:v:0",
                 "-frames:v", "1", "-c", "copy", "-f", "image2pipe", "-"])


def find_books(paths, output_dir=None):
    """Turn dropped files and folders into (file, subfolder) pairs.

    Folders are searched all the way down. The output folder and any folder called Converted are
    left out, so that finished books are not converted a second time.
    """
    output_dir = output_dir and Path(output_dir).resolve()
    found = []
    for path in map(Path, paths):
        if path.is_file():
            if path.suffix.lower() in EXTENSIONS:
                found.append((path, Path()))
            continue
        for folder, subfolders, names in os.walk(path):
            subfolders[:] = sorted(
                s for s in subfolders
                if s.lower() != OUTPUT_FOLDER.lower() and (Path(folder) / s).resolve() != output_dir)
            for name in sorted(names):
                file = Path(folder) / name
                if file.suffix.lower() in EXTENSIONS and not name.startswith("."):
                    found.append((file, Path(folder).relative_to(path)))
    return found


# ---------------------------------------------------------------- converting

def plan_targets(books, output_dir, settings, clip_minutes=0):
    """Give every book its own output path, also when two books have the same file name."""
    taken, targets = set(), []
    for book in books:
        stem = book.path.stem + (f" (first {clip_minutes} min)" if clip_minutes else "")
        folder, name, number = Path(output_dir) / book.subfolder, stem, 2
        while str(folder / name).casefold() in taken:
            name, number = f"{stem} ({number})", number + 1
        taken.add(str(folder / name).casefold())
        targets.append(folder / f"{name}.{settings.container}")
    return targets


def convert(book, target, settings, tools, clip_minutes=0, progress=None, cancelled=None):
    """Convert one book and check the result. The original is only ever read.

    progress is called with the seconds converted so far. cancelled is a threading.Event.
    """
    if target.exists() and os.path.samefile(target, book.path):
        raise ConversionError("The output would replace the original. Choose another folder.")
    target.parent.mkdir(parents=True, exist_ok=True)
    # The final name only appears once the book is complete and checked.
    part = target.with_name(target.name + ".part")
    if part.exists() and os.path.samefile(part, book.path):
        raise ConversionError("The original has the name of a temporary file. Rename it first.")
    limit = clip_minutes * 60 if clip_minutes else 0
    try:
        _encode(book, part, settings, tools, limit, progress, cancelled)
        _write_tags(book, part, settings, tools, limit)
        problems = compare(book, part, tools, limit)
        if problems:
            raise ConversionError("The result did not match the original: " + "; ".join(problems))
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def _encode(book, part, settings, tools, limit, progress, cancelled):
    command = [tools.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-y",
               "-progress", "pipe:1", "-i", str(book.path),
               "-map", "0:a:0", "-map_chapters", "0" if settings.container == "m4b" else "-1",
               # Only the book's own tags are left out here (_write_tags adds them). A plain
               # "-map_metadata -1" would also remove the chapter names.
               "-map_metadata:g", "-1",
               *settings.ffmpeg_args(tools.has_dtx)]
    if book.channels > 2:
        command += ["-ac", "2"]
    if limit:
        command += ["-t", str(limit)]
    if settings.container == "m4b":
        # Without this, ffmpeg 9.1 can write wrong times for chapters over about 50 minutes.
        command += ["-movie_timescale", "1000"]
        if len(book.chapters) > 255:
            # The short chapter list in m4b stops at 255, so only write the full chapter track.
            command += ["-movflags", "disable_chpl"]
        command += ["-f", "mp4", str(part)]
    else:
        command += ["-f", "opus", str(part)]

    # Errors go to a file, because a full pipe that nobody reads would block ffmpeg.
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=errors, **NO_WINDOW)
        try:
            for line in process.stdout:
                if cancelled is not None and cancelled.is_set():
                    raise Cancelled()
                key, _, value = line.decode(errors="replace").strip().partition("=")
                if key == "out_time_us" and progress and value.lstrip("-").isdigit():
                    progress(max(0, int(value) / 1e6))
            code = process.wait()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()
        if cancelled is not None and cancelled.is_set():
            raise Cancelled()
        if code:
            errors.seek(0)
            raise ConversionError(_last_lines(errors.read()) or f"ffmpeg stopped with code {code}.")


def _image_type(data):
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    raise ConversionError("The cover is neither JPEG nor PNG.")


def _write_tags(book, part, settings, tools, limit):
    if settings.container == "m4b":
        target = MP4(part)
        if target.tags is None:
            target.add_tags()
        target.tags.clear()
        if _kind(book.path) == "mp4":
            # Same kind of file, so take over the whole set as it is.
            target.tags.update(MP4(book.path).tags or {})
        else:
            _write_mp4_names(target, book.tags)
            cover = read_cover(book, tools)
            if cover:
                png = _image_type(cover) == "image/png"
                target["covr"] = [MP4Cover(cover, MP4Cover.FORMAT_PNG if png
                                           else MP4Cover.FORMAT_JPEG)]
        target.save()
        return

    target = OggOpus(part)
    target.delete()
    target = OggOpus(part)
    # An .opus file stores its chapters as tags. ffmpeg can write their times a second too late,
    # so they are written here instead.
    for number, (start, name) in enumerate(book.chapters):
        if limit and start >= limit:
            break
        minutes, ms = divmod(round(start * 1000), 60_000)
        target[f"CHAPTER{number:03}"] = (f"{minutes // 60:02}:{minutes % 60:02}:"
                                         f"{ms // 1000:02}.{ms % 1000:03}")
        target[f"CHAPTER{number:03}NAME"] = name
    for name, values in book.tags.items():
        target[_vorbis_key(name)] = values
    cover = read_cover(book, tools)
    if cover:
        picture = Picture()
        picture.type, picture.mime, picture.data = 3, _image_type(cover), cover
        target["METADATA_BLOCK_PICTURE"] = [base64.b64encode(picture.write()).decode("ascii")]
    target.save()


def compare(book, target, tools, limit=0):
    """What is wrong with target compared to its original. An empty list means it is complete."""
    result, problems = read_book(target, tools), []

    want = {_vorbis_key(k) if _kind(target) == "opus" else k: v for k, v in book.tags.items()}
    lost = sorted(name for name, values in want.items() if result.tags.get(name) != values)
    if lost:
        problems.append("tags differ (" + ", ".join(lost) + ")")
    if _kind(book.path) == "mp4" and _kind(target) == "mp4":
        source_tags, target_tags = MP4(book.path).tags or {}, MP4(target).tags or {}
        if dict(source_tags) != dict(target_tags) and not lost:
            problems.append("tags differ")
    if read_cover(book, tools) != read_cover(result, tools):
        problems.append("cover differs")

    chapters = [c for c in book.chapters if not limit or c[0] < limit]
    # Some files start with a fraction of a second of padding, which shifts the chapters slightly.
    same = len(chapters) == len(result.chapters) and all(
        abs(a[0] - b[0]) < 0.25 and a[1] == b[1] for a, b in zip(chapters, result.chapters))
    if not same:
        problems.append(f"chapters differ ({len(chapters)} expected, {len(result.chapters)} found)")

    duration = min(book.duration, limit) if limit else book.duration
    # The length of an MP3 is often only an estimate, so allow more room there.
    margin = max(2, duration * 0.01) if _kind(book.path) == "other" else 2
    if abs(duration - result.duration) > margin:
        problems.append(f"length differs ({duration:.0f}s expected, {result.duration:.0f}s found)")
    return problems
