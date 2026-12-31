"""Turns short pieces of a book into text: with whisper.cpp on this computer, or at a site with a key of the user.

The program and its models are no part of the app. They are downloaded when the user asks for them, only from
the addresses below, and only used if they are exactly those files. No window code in here.
"""

import base64
import hashlib
import io
import ipaddress
import json
import os
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
import zipfile
import zlib
from array import array
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path

from converter.audio import heard_right, pauses
from converter.audio.engine import IN_BACKGROUND, Cancelled, ConversionError, _execute, _last_lines, processors
from converter.audio.listening import CLIP
from converter.audio.word_times import FIRST_PART, PARAKEET as TIMED_PARAKEET, PARAKEET_STEP, begun
from converter.books.languages import LANGUAGES
from converter.online.lookup import _security

RATE = 16000                # what the models were made for
WHISPER, PARAKEET, SPEECH_FINDER = "whisper-cli", "parakeet-cli", "whisper-vad-speech-segments"
SECOND_LISTENER = 0.2       # of the progress bar, for a model that listens where the first one heard nothing
TOGETHER = 40               # pieces for one start of the program, because a command can only be so long
SOUND = 768                 # of 1500: how much of its 30 seconds the model looks at. This is 15 seconds
_BLOCK = 1 << 18
# What whisper.cpp calls the models of which it knows how to tell the time of every word.
_TIMED = {**{name: name for name in ("tiny", "base", "small", "medium", "tiny.en", "base.en", "small.en", "medium.en")},
          "large-v1": "large.v1", "large-v2": "large.v2", "large-v3": "large.v3", "large-v3-turbo": "large.v3.turbo"}
_SILERO = "silero-v6.2.0.bin"
_VULKAN = "ggml-vulkan.dll", "libggml-vulkan.so"      # for Windows and for Linux
# The folder of the program for every kind of graphics card, and without one.
_FOLDERS = {None: "program", "cuda": "program-gpu", "vulkan": "program-vulkan"}


class SpeechFailed(ConversionError):
    pass


class Heard(str):
    """The text of a piece. words has (start, end of its first part, word) in seconds from the start of the piece, or is
    None if whoever listened did not say when. language is the one that a model of Whisper took it for, if it was not told."""

    words, language = None, ""

    @classmethod
    def of(cls, text, words):
        heard = cls(text)
        heard.words = words or None
        return heard


def _spaceless(letter):
    """Whether it is of a language that is written without spaces, Japanese or Chinese."""
    return "\u3041" <= letter <= "\u30ff" or "\u3400" <= letter <= "\u9fff"


ENOUGH_TEXT = 12        # letters of a piece, to know its language
FEWEST_AGREE, AGREE = 3, 0.6    # how many pieces must be in the same language, and which part of them
_ONLY_OPENS = re.compile(r"[\"'“”‘„«(\[¿¡]+")
_BLANK = "[BLANK_AUDIO]"        # what the model writes for silence


def _said(path):
    """The text in a file of whisper-cli."""
    return path.read_text("utf-8", "replace").replace(_BLANK, "") if path.exists() else ""


def _and_more(word, start, end, text):
    """A word, as (start, end of its first part, text), with the next part of it. Nobody says a quotation mark, so the time
    of one before the word is only where the last word ended. That is before the pause, if there is one."""
    return (start, end, word[2] + text) if _ONLY_OPENS.fullmatch(word[2]) else (*word[:2], word[2] + text)


def _timed_words(content):
    """The words in what whisper-cli writes with -ojf, as (start, end of the first part, word), and for each what
    word_times.expected wants to know of the parts where it begins. Its -dtw gives the moment when a part of a word ends,
    which is also when the next one begins, unless there is a pause between them."""
    parts, before = [], 0.0
    # A letter can be divided over two parts, so these are read as bytes first.
    for segment in json.loads(content.decode("latin-1"))["transcription"]:
        for token in segment.get("tokens", ()):
            text = token["text"].encode("latin-1")
            if text.startswith(b"[_"):
                continue
            if token.get("t_dtw", -1) >= 0:
                end = token["t_dtw"] / 100
                parts.append((max(before, end - FIRST_PART), end, text))
            else:
                start, end = (token["offsets"][key] / 1000 for key in ("from", "to"))
                parts.append((start, end, text))
            before = end
    words, about, waiting = [], [], None
    for place, (start, end, text) in enumerate(parts):
        first = place
        if waiting:
            first, start, text, waiting = waiting[0], waiting[1], waiting[2] + text, None
        try:
            text = text.decode()
        except UnicodeDecodeError as problem:
            if problem.end == len(text):        # the rest of the letter comes with the next part
                waiting = first, start, text
                continue
            text = text.decode("utf-8", "replace")
        ago = parts[first - 1] if first else (0.0, 0.0, b"")
        known = parts[first - 2][1] if first > 1 else 0.0, ago[1], ago[2].decode("utf-8", "replace"), text
        for number, piece in enumerate(re.split(r"\s+", text)):
            goes_on = not number and words and not text[:1].isspace()
            if piece and goes_on and not (_spaceless(piece[0]) and words[-1][2][-1:] not in "「『（“"):
                if _ONLY_OPENS.fullmatch(words[-1][2]):
                    about[-1] = known           # the word takes its time from this part
                words[-1] = _and_more(words[-1], start, end, piece)
            elif piece:
                words.append((start, end, piece))
                about.append(known)
    kept = [number for number, word in enumerate(words) if word[-1] != _BLANK]
    return [words[number] for number in kept], [about[number] for number in kept]


def _words_of(content):
    return _timed_words(content)[0]


def _samples(sound):
    """The sound of a .wav file that was made for the speech program."""
    with wave.open(str(sound), "rb") as file:
        return array("h", file.readframes(file.getnframes()))


def _matched(text, words):
    """The words of a text with the times of words, which some sites give without capitals and punctuation."""
    said, times = text.split(), [(float(w["start"]), float(w["end"]), str(w["word"])) for w in words]
    one, two = ([re.sub(r"[\W_]+", "", word.lower()) for word in some] for some in (said, [w[2] for w in times]))
    if len(one) == len(two):
        return [(start, end, word) for word, (start, end, _) in zip(said, times)]
    found = {}
    for block in SequenceMatcher(None, one, two, autojunk=False).get_matching_blocks():
        found |= {block.a + n: times[block.b + n][:2] for n in range(block.size)}
    if len(found) < len(said) / 2:
        return None
    # Any other word begins where the one before it ended.
    result, last = [], (0.0, 0.0)
    for number, word in enumerate(said):
        last = found.get(number, (last[1], last[1]))
        result.append((*last, word))
    return result


@dataclass(frozen=True)
class Download:
    address: str
    size: int               # bytes, about
    kind: str               # of the check: sha1 or sha256
    check: str


@dataclass(frozen=True)
class Model:
    """effort is how many seconds an ordinary processor with 4 cores needs for one piece, which is an estimate."""
    key: str                # the name that whisper.cpp has for it
    name: str = ""          # for the user. Empty for a file that the user put there
    file: Download | None = None
    english: Download | None = None     # the same size for only English, which hears that better
    memory: int = 0         # MB, when the processor does the work
    graphics: int = 0       # MB of graphics memory, when a card does it
    effort: float = 0
    size: str = ""          # as in heard_right.py
    parameters: int = 0     # millions
    quickness: int = 0      # how many times as quick as large, says OpenAI
    about: str = ""
    version: str = ""       # behind the size, if there were several
    on_card: tuple = (0, 0)     # seconds that an RTX 4090 needs to listen to a piece, and then to write what it heard

    def __str__(self):
        return f"Whisper {self.title}" if self.name and not self.is_parakeet else self.title

    @property
    def title(self):
        """The name with its version."""
        if self.name.startswith("Large turbo"):         # where its makers put it
            return self.name.replace("Large turbo", f"Large {self.version} turbo", 1)
        return f"{self.name} {self.version}".strip() or self.key

    @property
    def is_parakeet(self):
        return self.key.startswith("parakeet")

    @property
    def program(self):
        """The name of what runs it."""
        return PARAKEET if self.is_parakeet else WHISPER

    @property
    def rank(self):
        """The higher, the better it hears. The slower models of Whisper hear better, but Parakeet is quick and hears well."""
        return PARAKEET_RANK if self.is_parakeet and self.effort else self.effort

    @property
    def file_name(self):
        return f"ggml-{self.key}.bin"

    @property
    def english_name(self):
        return self.file_name.replace(self.size, self.size + ".en", 1)

    @property
    def downloads(self):
        """[(Download, name)] of all that belongs to it."""
        return [(file, name) for file, name in ((self.file, self.file_name), (self.english, self.english_name)) if file]

    @property
    def download_size(self):
        """Bytes, about."""
        return sum(file.size for file, _ in self.downloads)


PARAKEET_RANK = 10          # between Medium and Large turbo


def _whisper(key, size, check):
    return Download(f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{key}.bin", size << 20, "sha1", check)


# The sizes and checks are those of https://huggingface.co/ggerganov/whisper.cpp. A q in the name says that it is
# compressed, which makes it smaller and a little quicker, and hardly worse. The memory is about the most that
# whisper.cpp takes with them. OpenAI names more, because its own program does not compress them. The parameters and how
# quick they are come from https://github.com/openai/whisper. There is no medium for only English, because in OpenAI's test it was not better.
MODELS = [
    Model("tiny-q5_1", "Tiny", _whisper("tiny-q5_1", 31, "2827a03e495b1ed3048ef28a6a4620537db4ee51"),
          _whisper("tiny.en-q5_1", 31, "3fb92ec865cbbc769f08137f22470d6b66e071b6"), 185, 750, 0.7, "tiny", 39, 10,
          "The quickest one. It often mishears names and numbers.", on_card=(0.005, 0.11)),
    Model("base-q5_1", "Base", _whisper("base-q5_1", 57, "a3733eda680ef76256db5fc5dd9de8629e62c5e7"),
          _whisper("base.en-q5_1", 57, "d26d7ce5a1b6e57bea5d0431b9c20ae49423c94a"), 255, 815, 1, "base", 74, 7,
          "For a slow computer. It hears better than Tiny and is still quick.", on_card=(0.009, 0.115)),
    Model("small-q5_1", "Small", _whisper("small-q5_1", 181, "6fe57ddcfdd1c6b07cdcc73aaf620810ce5fc771"),
          _whisper("small.en-q5_1", 181, "20f54878d608f94e4a8ee3ae56016571d47cba34"), 525, 1220, 3, "small", 244, 4,
          "Hears most chapters, also without a graphics card.", on_card=(0.023, 0.16)),
    Model("medium-q5_0", "Medium", _whisper("medium-q5_0", 514, "7718d4c1ec62ca96998f058114db98236937490e"),
          None, 1180, 1900, 8, "medium", 769, 2,
          "Hears better than Small, but takes about three times as long. With a graphics card, Large turbo is quicker and "
          "better.", on_card=(0.045, 0.22)),
    # Its memory, and how quick it is, were measured with this app.
    Model("parakeet-tdt-0.6b-v3-q4_k", "Parakeet",
          Download("https://huggingface.co/ggml-org/parakeet-GGUF/resolve/main/ggml-parakeet-tdt-0.6b-v3-q4_k.bin", 415611879,
                   "sha256", "8b205b8b39c6535e153de6fb11c51db46125d45c4f16ba496fe41a0fe71b885e"), None, 700, 1300, 0.65,
          "parakeet", 600, 24,
          "Made by NVIDIA, for 25 languages of Europe. It is much quicker than Large turbo, also on other cards and on the "
          "processor. It hears most chapters, but writes a title wrong now and then. Where it hears nothing, a model of "
          "Whisper listens again, if you have one.", "v3", on_card=(0.009, 0.04)),
    Model("large-v3-turbo-q5_0", "Large turbo",
          _whisper("large-v3-turbo-q5_0", 547, "e050f7970618a659205450ad97eb95a18d69c9ee"), None, 1250, 1570, 10.7,
          "large-v3-turbo", 809, 8,
          "Hears almost as well as Large and is much quicker. It is made for graphics cards. Without one, it is slower than "
          "Medium.", "v3", on_card=(0.071, 0.09)),
    Model("large-v3-q5_0", "Large", _whisper("large-v3-q5_0", 1126, "e6e2ed78495d403bef4b7cff42ef4aaadcfea8de"),
          None, 2000, 2400, 14, "large-v3", 1550, 1, "Makes the fewest mistakes, and is the slowest by far.",
          "v3", on_card=(0.071, 0.32))]
# Not offered, because it hardly hears better than the compressed one. Who has it can go on with it.
FORMER = [
    Model("large-v3-turbo", "Large turbo, not compressed",
          _whisper("large-v3-turbo", 1536, "4af2b29d7ec73d781377bfd1758ca957a807e941"), None, 2300, 2700, 12,
          "large-v3-turbo", 809, 8, "The same as Large turbo, but it needs more memory and hardly hears better.",
          "v3", on_card=(0.071, 0.11))]
USUAL = "small-q5_1"
BETTER = "large-v3-turbo-q5_0"      # with a graphics card, and for what the chosen one did not hear
QUICK = "parakeet-tdt-0.6b-v3-q4_k"


def recommended(card=None, memory=None, languages=()):
    """The Model that is best for most books with this Card, or without one. memory is that of the card in bytes, if it is
    known. languages are those of the books, as two letters, or empty for one that nobody knows.

    Without a good card it is Parakeet, because that hears better than Small in each of its languages and took about a quarter of
    the time on the processors that were measured, one with 8 cores and one with 12."""
    known = {model.key: model for model in MODELS}
    if card and not card.built_in and (memory is None or memory > 1.5 * (known[BETTER].graphics << 20)):
        return known[BETTER]
    return known[QUICK if all(heard_right.knows(known[QUICK], language) for language in languages) else USUAL]


def quicker(best, languages=()):
    """The Model that hears nearly as well as the recommended one in much less time, or None."""
    quick = next(model for model in MODELS if model.key == QUICK)
    return quick if best.key == BETTER and all(heard_right.knows(quick, language) for language in languages) else None


# Its checksum is the one that Scoop uses, https://github.com/ScoopInstaller/Versions (whisper.cpp-cuda).
GPU_PROGRAM = Download("https://github.com/ggml-org/whisper.cpp/releases/download/b5907/"
                       "whisper-bin-win-cuda-12.4.0-x64.zip", 671 << 20, "sha256",
                       "34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039")
# The same version for the processor. b5907 is 1.9.6: the numbered versions themselves have no files. The one for CUDA has to be
# the same, because not every copy of it has parakeet-cli, and then the two files that are missing come from this one.
PROGRAM = Download("https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip", 9168428,
                   "sha256", "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b")
# The part for Vulkan is from llama.cpp, which is made by the same people. This version of it has the same source as the one
# inside that whisper.cpp, so they have to be renewed together. See scripts/sync-ggml.last there, and then
# scripts/sync-llama.last in ggml.
VULKAN = Download("https://github.com/ggml-org/llama.cpp/releases/download/b12359/llama-b12359-bin-win-vulkan-x64.zip",
                  38090643, "sha256", "e8d18c6e4210cca87e7307c2ea78363ac8d158e4e1397358ec96ab70b53a0d5e")

# The same two for Linux, which need glibc 2.34. There is none for CUDA.
LINUX_PROGRAM = Download("https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-ubuntu-x64.tar.gz",
                         10413708, "sha256", "a6199027fe5b4239c84171d2bca4c0ff44ec86a515494d5a39b237b212d429bd")
LINUX_VULKAN = Download("https://github.com/ggml-org/llama.cpp/releases/download/b12359/llama-b12359-bin-ubuntu-vulkan-x64.tar.gz",
                        36153377, "sha256", "19b60f00395a3f4954e46a5037695bc1d843404fc9d3124f82a612ecd8fbe9f0")

# Silero VAD, which tells speech from music and silence. It is in the source of whisper.cpp for its own tests.
VOICES = Download("https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.9.6/models/for-tests-silero-v6.2.0-ggml.bin",
                  885098, "sha256", "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987")
# 11 seconds of a speech of 1961, for a test of the speed when there is no book yet. It is in the public domain.
SAMPLE = Download("https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.9.6/samples/jfk.wav", 352078, "sha256",
                  "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e")


@dataclass(frozen=True)
class Service:
    """kind is how it wants to be asked: openai, gemini or deepseek."""
    key: str
    name: str
    base: str               # address without what is asked. Empty if the user gives one
    model: str              # the usual one. Empty without a choice
    prices: dict            # model: dollars for an hour of sound
    keys: str = ""          # the page where the user gets a key
    kind: str = "openai"
    least: float = 0        # seconds that every piece is paid for at least
    listed: str = "models"  # what gives the list of models
    remark: str = ""
    at_once: int = 3        # requests
    per_minute: int = 0     # requests that also a free account may do. 0 without a limit
    patience: int = 60      # seconds
    a_day: dict = field(default_factory=dict)       # model: requests that a free account may do
    page: str = ""          # where the prices are
    limits: str = ""        # and the limits of the account
    tells_prices: bool = False      # whether Cloud.prices works, also without a key

    def price(self, model, pieces, prices=None):
        """Dollars, or None if that is not known. prices are newer ones than those above."""
        per_hour = (self.prices if prices is None else prices).get(model)
        return None if per_hour is None else pieces * max(self.least, CLIP + 0.4) / 3600 * per_hour


CHECKED = "December 2026"       # when somebody last looked up what is in this list. Prices and limits often change

SERVICES = [
    Service("groq", "Groq", "https://api.groq.com/openai/v1", "whisper-large-v3-turbo",
            {"whisper-large-v3-turbo": 0.04, "whisper-large-v3": 0.111}, "https://console.groq.com/keys", least=10,
            per_minute=10, a_day={"whisper-large-v3-turbo": 100, "whisper-large-v3": 100},
            page="https://console.groq.com/docs/speech-to-text", limits="https://console.groq.com/docs/rate-limits",
            remark="It does not keep the sound, except for up to 30 days to look into errors or abuse."),
    Service("openai", "OpenAI", "https://api.openai.com/v1", "gpt-transcribe",
            {"gpt-transcribe": 0.27, "gpt-4o-transcribe": 0.36, "gpt-4o-mini-transcribe": 0.18, "whisper-1": 0.36},
            "https://platform.openai.com/api-keys", page="https://developers.openai.com/api/docs/pricing",
            remark="It does not keep the sound or learn from it. Your account needs credit, there is no free one."),
    Service("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-transcribe-1",
            {"gemini-transcribe-1": 0.192, "gemini-3.5-transcribe": 0.3}, "https://aistudio.google.com/apikey", "gemini",
            listed="models?pageSize=1000", per_minute=25, a_day={"gemini-transcribe-1": 300},
            page="https://aistudio.google.com/docs/pricing", limits="https://aistudio.google.com/rate-limit",
            remark="A free account costs nothing, but Google may use what it sends to improve its products."),
    Service("deepseek", "DeepSeek", "https://api.deepseek.com", "", {"": 0.116},
            "https://platform.deepseek.com/api_keys", "deepseek", listed="",
            page="https://api-docs.deepseek.com/quick_start/pricing/",
            remark="It keeps data in China and may learn from it. It finds out the language by itself, but does not "
                   "name Dutch as one that it knows."),
    Service("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "openai/whisper-large-v3", {},
            "https://openrouter.ai/settings/keys", listed="models?output_modalities=transcription", tells_prices=True,
            page="https://openrouter.ai/collections/speech-to-text-models",
            remark="It passes the sound on to the company that runs the model, which has its own rules."),
    Service("other", "Another address", "", "", {}, at_once=1, patience=300)]


def base_of(text):
    """The address of a service that works like OpenAI, from what the user typed. SpeechFailed if it cannot be one."""
    text = text.strip().rstrip("/").removesuffix("/audio/transcriptions")
    try:
        parts = urllib.parse.urlsplit(text if "://" in text else "https://" + text)
        host, _ = parts.hostname or "", parts.port
    except ValueError:
        host = ""
    if not host or parts.scheme not in ("http", "https") or parts.username or re.search(r"\s", text):
        raise SpeechFailed("This is not an address. It looks like https://example.com/v1")
    if parts.scheme == "http" and not _is_near(host):
        raise SpeechFailed("An address outside your own network has to begin with https://")
    return f"{parts.scheme}://{parts.netloc}{parts.path or '/v1'}"


def _is_near(host):
    """Whether it is this computer or one in the same network."""
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return host == "localhost" or "." not in host or host.endswith((".local", ".lan", ".home.arpa"))


def language_of(code):
    """The two letters that speech recognition wants, for a code from languages.py."""
    short = LANGUAGES.get(code, "").split(" ")[0]
    return short if len(short) == 2 and code not in ("epo", "gle") else ""     # those it does not know


# ---------------------------------------------------------------- what is downloaded

class _NotElsewhere(urllib.request.HTTPRedirectHandler):
    """The sites send downloads on to their own storage, but never over an open connection."""

    def redirect_request(self, request, file, code, message, headers, address):
        if not address.startswith("https://"):
            raise SpeechFailed("The download was sent to an address that is not secure.")
        return super().redirect_request(request, file, code, message, headers, address)


def _open(address):
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_security()), _NotElsewhere)
    return opener.open(urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0"}), timeout=60)


def fetch(download, target, stopped=lambda: False, progress=lambda share: None):
    """Saves a file, but only under its name once it is complete and the right one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    check, got = hashlib.new(download.kind), 0
    try:
        if shutil.disk_usage(target.parent).free < download.size * 1.2:
            raise SpeechFailed(f"There is not enough space in {target.parent}.")
        with _open(download.address) as answer, open(part, "wb") as file:
            size = int(answer.headers.get("Content-Length") or 0) or download.size
            while block := answer.read(_BLOCK):
                if stopped():
                    raise Cancelled()
                file.write(block)
                check.update(block)
                got += len(block)
                progress(min(1, got / size))
        if check.hexdigest() != download.check:
            raise SpeechFailed(f"{target.name} is not the file that was expected, so it is not used. Try again later.")
        os.replace(part, target)
    except urllib.error.HTTPError as error:
        error.close()
        raise SpeechFailed(f"The download of {target.name} did not work (error {error.code}).") from None
    except OSError as error:
        raise SpeechFailed(f"The download of {target.name} did not work: {getattr(error, 'reason', error)}") from None
    finally:
        part.unlink(missing_ok=True)


_BROKEN = OSError, zipfile.BadZipFile, tarfile.TarError, EOFError, zlib.error


def _opened(file):
    """What unpacks a download, which is a .zip for Windows and a .tar.gz for Linux."""
    if file.suffix == ".zip":
        return zipfile.ZipFile(file)
    packed = tarfile.open(file)
    if hasattr(tarfile, "data_filter"):     # not in the first versions of Python 3.10 and 3.11
        packed.extraction_filter = tarfile.data_filter
    return packed


@dataclass(frozen=True)
class _AnyCard:
    kind: str


class Shelf:
    """The folder with the program and the models."""

    def __init__(self, folder):
        self.folder = Path(folder)

    def program(self, card=None, name=WHISPER):
        """The path of the program, or an empty text. On Linux, one that the user installed is used where none was downloaded."""
        return self._downloaded(card, name) or ("" if sys.platform == "win32" else shutil.which(name) or "")

    def _downloaded(self, card=None, name=WHISPER):
        folder, windows = _FOLDERS[card and card.kind], sys.platform == "win32"
        return next((str(path) for path in sorted(self.folder.glob(f"{folder}/**/{name}{'.exe' if windows else ''}"))
                     if folder != "program-vulkan" or path.with_name(_VULKAN[not windows]).is_file()), "")

    @staticmethod
    def can_download(card=None):
        """Whether there is a program for this card and this system that the app can download."""
        return sys.platform == "win32" or (sys.platform == "linux" and platform.machine() == "x86_64"
                                           and not (card and card.kind == "cuda"))

    def must_install(self, model=None, card=None):
        """Whether the program is missing and the app cannot download it."""
        return not self.can_download(card) and not self.program(card, model.program if model else WHISPER)

    def _any_program(self, name=WHISPER):
        """That for the processor, or else that for a graphics card."""
        return next(filter(None, (self.program(card, name) for card in (None, _AnyCard("cuda"), _AnyCard("vulkan")))), "")

    def speech_finder(self):
        """(program, its model), or None if they are not there. It is in the download of every program."""
        program, model = self._any_program(SPEECH_FINDER), self.folder / _SILERO
        return (program, model) if program and model.is_file() else None

    def model(self, model, language=""):
        """Its file, or None. That for only English is used for English, if it is there."""
        if language == "en" and model.english and (path := self.folder / model.english_name).is_file():
            return path
        path = self.folder / model.file_name
        return path if path.is_file() else None

    def size(self, model):
        """Bytes on the disk."""
        paths = [self.folder / name for name in (model.file_name, *(name for _, name in model.downloads[1:]))]
        return sum(path.stat().st_size for path in paths if path.is_file())

    def models(self):
        """Those that can be downloaded, and others that the user put in the folder."""
        known = MODELS + [model for model in FORMER if self.model(model)]
        # One for only English counts as an own file, if the model that it belongs to is not there.
        names = {name for model in known for _, name in model.downloads if name == model.file_name or self.model(model)}
        own = sorted(path for path in self.folder.glob("ggml-*.bin") if path.name not in names)
        return known + [Model(path.stem.removeprefix("ggml-")) for path in own]

    def needed(self, model=None, card=None, own=False):
        """[(Download, name)] of what this model does not work without and is not there yet. Without a model, it is only the
        program. With own, one that the user installed does not count."""
        needed = [(model.file, model.file_name)] if model and model.file and not self.model(model) else []
        name = model.program if model else WHISPER
        if not self.can_download(card) or (self._downloaded if own else self.program)(card, name):
            return needed
        return self._programs(card) + needed

    def _programs(self, card):
        folder = _FOLDERS[card and card.kind]
        if sys.platform != "win32":
            return [(LINUX_PROGRAM, folder + ".tar.gz"), *([(LINUX_VULKAN, "vulkan.tar.gz")] if card else [])]
        if folder == "program-gpu":
            return [(PROGRAM, "parakeet.zip") if self.program(card) else (GPU_PROGRAM, "program-gpu.zip")]
        return [(PROGRAM, folder + ".zip"), *([(VULKAN, "vulkan.zip")] if card else [])]

    def extras(self, model=None):
        """[(Download, name)] that comes along and is not there yet, but it also works without: the version of the model for
        only English, and what finds the places where somebody speaks."""
        extras = [(file, name) for file, name in (model.downloads[1:] if model else ()) if not (self.folder / name).is_file()]
        # A program that somebody put there by hand can lack what finds speech.
        if sys.platform == "win32" and self._any_program() and not self._any_program(SPEECH_FINDER):
            extras.append((PROGRAM, "program.zip"))
        if (self.can_download() or self._any_program(SPEECH_FINDER)) and not (self.folder / _SILERO).is_file():
            extras.append((VOICES, _SILERO))
        return extras

    @property
    def never_complete(self):
        """Whether something was downloaded before what finds speech came along with it."""
        return not (self.folder / _SILERO).is_file() and bool(self.extras()) and any(map(self.model, self.models()))

    def missing(self, model=None, card=None, own=False):
        """[(Download, name)] of all that is not there yet: what is needed, and the extras."""
        both = {name: file for file, name in [*self.needed(model, card, own), *self.extras(model)]}
        return [(file, name) for name, file in both.items()]

    def get(self, model=None, stopped=lambda: False, progress=lambda share: None, card=None,
            own=False):
        self._get(self.missing(model, card, own), stopped, progress)

    def complete(self, stopped=lambda: False, progress=lambda share: None):
        """Only what finds speech."""
        self._get(self.extras(), stopped, progress)

    def _get(self, needed, stopped, progress):
        total, before = sum(download.size for download, _ in needed), 0
        for download, name in needed:
            fetch(download, self.folder / name, stopped,
                  lambda share: progress((before + share * download.size) / total))
            if name in ("vulkan.zip", "vulkan.tar.gz"):
                self._add(self.folder / name, "program-vulkan", _VULKAN[name.endswith(".gz")])
            elif name == "parakeet.zip":        # the program last, because that says whether it is complete
                self._add(self.folder / name, "program-gpu", "parakeet.dll", PARAKEET + ".exe")
            elif name.endswith((".zip", ".tar.gz")):
                self._unpack(self.folder / name)
            before += download.size

    def _unpack(self, file):
        """First under another name, so that a program that is there is also complete."""
        new, folder = self.folder / "unpacked", file.with_name(file.name.partition(".")[0])
        shutil.rmtree(new, ignore_errors=True)
        try:
            with _opened(file) as packed:
                packed.extractall(new)
            shutil.rmtree(folder, ignore_errors=True)
            os.replace(new, folder)
        except _BROKEN as error:
            raise SpeechFailed(f"The speech program could not be unpacked: {error}") from None
        finally:
            file.unlink(missing_ok=True)
            shutil.rmtree(new, ignore_errors=True)

    def _add(self, file, folder, *names):
        """Puts files from a download next to the program, which looks there by itself for what it can work with."""
        program = next(path for ending in (".exe", "") for path in self.folder.glob(f"{folder}/**/{WHISPER}{ending}"))
        part = program.with_name("new.part")
        try:
            with _opened(file) as packed:
                tar = isinstance(packed, tarfile.TarFile)
                for name in names:
                    inside = next((path for path in (packed.getnames() if tar else packed.namelist())
                                   if path.split("/")[-1] == name), name)
                    with (packed.extractfile if tar else packed.open)(inside) as source, open(part, "wb") as target:
                        shutil.copyfileobj(source, target)
                    os.replace(part, program.with_name(name))
        except (KeyError, *_BROKEN) as error:
            raise SpeechFailed(f"{' and '.join(names)} could not be unpacked: {error}") from None
        finally:
            file.unlink(missing_ok=True)
            part.unlink(missing_ok=True)

    def remove(self, model):
        for name in {model.file_name, *(name for _, name in model.downloads)}:
            (self.folder / name).unlink(missing_ok=True)

    def program_size(self, card=None):
        """Bytes on the disk."""
        return sum(path.stat().st_size for path in (self.folder / _FOLDERS[card and card.kind]).rglob("*") if path.is_file())

    def remove_program(self, card=None):
        """An error if it is in use, and then it stays complete: Windows does not rename a folder with a running program."""
        folder = self.folder / _FOLDERS[card and card.kind]
        gone = folder.with_name("deleted")
        shutil.rmtree(gone, ignore_errors=True)
        os.replace(folder, gone)
        shutil.rmtree(gone, ignore_errors=True)


# ---------------------------------------------------------------- the sound of the pieces

def piece(book, spot, tools):
    """The content of a .wav file."""
    return _wav(pauses.sound(book, spot.listen, spot.listen + spot.length + 0.4, tools, RATE))


def _wav(samples):
    if len(samples) < RATE * 1.1:           # less than a second is refused
        samples.extend([0] * (round(RATE * 1.1) - len(samples)))
    content = io.BytesIO()
    with wave.open(content, "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(samples.tobytes())
    return content.getvalue()


_FROM_TO = re.compile(r"start = ([\d.]+), end = ([\d.]+)")


def _spoken(finder, sound, tools):
    """[(start, end)] in seconds of where somebody speaks in a sound file, or None if the speech finder cannot say."""
    program, model = finder
    try:
        code, output, _ = _execute([program, "-np", "-t", "1", "-vm", str(model), "-f", str(sound)], tools,
                                   "Looking for speech", options=IN_BACKGROUND)
        # It gives hundredths of a second.
        return None if code else [(float(one) / 100, float(two) / 100)
                                  for one, two in _FROM_TO.findall(output.decode("utf-8", "replace"))]
    except (OSError, ValueError):
        return None


def voiceless(book, shelf, tools, progress=lambda share: None, parts=None):
    """The stretches of the book without speech, as pauses in order. None if this computer has no program for that. parts are
    [(from, to)] of the only parts of the book to look at, which do not overlap."""
    if not (finder := shelf.speech_finder()):
        return None
    program, model = finder
    if parts is None:
        parts = [(start, start + pauses.PIECE) for start in range(0, max(1, int(book.duration)), pauses.PIECE)]
    done = []

    def some(part):
        start, end = part
        with tempfile.TemporaryDirectory(prefix="audiothecary-", ignore_cleanup_errors=True) as folder:
            sound = Path(folder) / "sound.wav"
            sound.write_bytes(_wav(pauses.sound(book, start, end, tools, RATE)))
            try:
                code, output, messages = _execute([program, "-np", "-t", "1", "-vm", str(model), "-f", str(sound)], tools,
                                                  "Looking for speech", options=IN_BACKGROUND)
            except OSError as error:
                raise SpeechFailed(f"The speech program could not start: {error}") from None
        if code:
            raise SpeechFailed(f"The speech program did not work. {_last_lines(messages) or f'error {code}'}")
        done.append(start)
        progress(len(done) / len(parts))
        # It gives hundredths of a second.
        return [(start + float(one) / 100, start + float(two) / 100)
                for one, two in _FROM_TO.findall(output.decode("utf-8", "replace"))]
    with ThreadPoolExecutor(max(1, processors() // 2)) as pool:
        spoken = [one for found in pool.map(some, parts) for one in found]
    ends, begins = [0, *(end for _, end in spoken)], [*(begin for begin, _ in spoken), book.duration]
    return [pauses.Pause(end, begin) for end, begin in zip(ends, begins) if begin - end > pauses.SHORTEST]


# ---------------------------------------------------------------- on this computer

# What Windows says when a program cannot even start.
_CANNOT_START = {
    0xC0000135: "It needs the Microsoft Visual C++ Redistributable (x64), which is free at "
                "https://aka.ms/vs/17/release/vc_redist.x64.exe",
    0xC000001D: "The processor of this computer is too old for it."}


def _why(code, messages):
    return _CANNOT_START.get(code & 0xFFFFFFFF) or _last_lines(messages) or f"error {code}"


def _options(card):
    """How the program starts, so that it takes this card."""
    options = dict(IN_BACKGROUND)
    if sys.platform == "linux" and hasattr(sys, "_MEIPASS"):
        # The built app looks for libraries in its own folder first. Those are too old for the drivers of a newer system.
        own = os.environ.get("LD_LIBRARY_PATH_ORIG")
        options["env"] = {**{name: value for name, value in os.environ.items() if name != "LD_LIBRARY_PATH"},
                          **({"LD_LIBRARY_PATH": own} if own else {})}
    usual = options.get("env", os.environ)
    if card and card.kind == "vulkan":
        options["env"] = {**usual, "GGML_VK_VISIBLE_DEVICES": str(card.place)}
    elif card and card.place:       # the first one is used anyway
        seen = [one for one in os.environ.get("CUDA_VISIBLE_DEVICES", "").split(",") if one.strip()]
        options["env"] = {**usual, "CUDA_VISIBLE_DEVICES": seen[card.place] if card.place < len(seen) else str(card.place)}
    return options


def _used(card, messages):
    """Whether the card did the work. Without it, the program goes on with the processor and calls that a success."""
    return f"using {card.kind}".encode() in messages.lower()


def try_program(shelf, card, tools):
    """Lets the program listen to a second of silence with the smallest model that is there. Gives what is wrong, or an
    empty text if it works. None without a model or a program."""
    there = [(path.stat().st_size, model.is_parakeet, str(path), program) for model in shelf.models()
             if (path := shelf.model(model)) and (program := shelf.program(card, model.program))]
    if not there:
        return None
    _, parakeet, model, program = min(there)
    with tempfile.TemporaryDirectory(prefix="audiothecary-", ignore_cleanup_errors=True) as folder:
        sound = Path(folder) / "silence.wav"
        sound.write_bytes(_wav(array("h")))
        command = [program, "-m", model, *(() if parakeet else ("-l", "en", "-nt", "-ac", str(SOUND))),
                   "-f", str(sound), *(() if card else ("-ng",))]
        try:
            code, _, messages = _execute(command, tools, "The test of the speech program", options=_options(card))
        except OSError as error:
            return f"It could not start: {error}"
    if code:
        return f"It stopped: {_why(code, messages)}"
    return "" if not card or _used(card, messages) else "It runs, but it does not use the graphics card."


LARGE = 5       # the effort from which a model is quicker with all that the processor can do at once


def _threads(model):
    """Measured with 12 cores that do two things each: the large models are twice as quick with all of them as with 8, and the
    small ones are not quicker with more than one for each core."""
    most, usual = max(1, processors() - 1), max(8, processors() // 2)
    return str(most if model and model.effort >= LARGE else min(most, usual))


class Local:
    """With a Card, that does the work. used_card says afterwards whether it did."""

    together = TOGETHER
    model_of = None         # the Model
    tell_heard = staticmethod(lambda spot, text: None)      # is called for every piece, as soon as it is heard
    tell_cut = staticmethod(lambda share: None)     # and this while the pieces are cut out of the book, before it can hear them

    def __init__(self, shelf, model, language="", card=None):
        self.program, self.model, self.model_of = shelf.program(card, model.program), shelf.model(model, language), model
        self.language = language
        self.card, self.used_card = card, None
        key = self.model.stem.removeprefix("ggml-") if self.model else model.key
        self.timed = _TIMED.get(re.sub(r"-q\d\w*$", "", key))
        self.tells_times = True         # until the program turns out to be too old for that
        self.name = f"{key} {language}"
        self.unfinished = {}            # what was heard since hear() was called, in case it is stopped
        self.finder, self.finding = shelf.speech_finder(), {}       # finding: for a sound, the answer that is on its way

    def hear(self, book, spots, tools, progress=lambda share: None):
        """What was Heard at every spot."""
        said, self.unfinished = [], {}
        for first in range(0, len(spots), TOGETHER):
            some = spots[first:first + TOGETHER]
            said += self._some(book, some, tools,
                               lambda done, first=first: progress((first + done) / len(spots)),
                               lambda done, first=first: self.tell_cut((first + done) / len(spots)))
        return said

    def _some(self, book, spots, tools, progress, cut=lambda done: None):
        with tempfile.TemporaryDirectory(prefix="audiothecary-", ignore_cleanup_errors=True) as folder, \
                ThreadPoolExecutor(2) as finders:
            folder = Path(folder)
            sounds = [folder / f"{number}.wav" for number in range(len(spots))]
            texts = [self._text_of(path) for path in sounds]
            with ThreadPoolExecutor(min(4, processors())) as pool:
                for number, content in enumerate(pool.map(lambda spot: piece(book, spot, tools), spots)):
                    sounds[number].write_bytes(content)
                    cut(number + 1)
            # Where somebody speaks in every piece, for the moments of the words. That is found while the program listens.
            self.finding = {path: finders.submit(_spoken, self.finder, path, tools) for path in sounds} \
                if self.finder and (self.timed or self.model_of.is_parakeet) else {}
            command, times = self._command(spots, sounds)
            options = _options(self.card)
            said = []

            def tell(count):
                # The moments of the words take a while to work out, so that is done while the program listens on.
                for spot, path in zip(spots[len(said):count], texts[len(said):count]):
                    said.append(self._heard(path))
                    self.unfinished[spot] = said[-1]
                    self.tell_heard(spot, said[-1])
                    if tools.stopped():
                        return

            def look():
                there = sum(path.exists() for path in texts)
                tell(max(0, there - 1))    # the last one may not be complete
                progress(len(said))
                return tools.stopped()
            try:
                code, _, messages = _execute(command + times, replace(tools, stopped=look), "Speech recognition",
                                             options=options)
                if times and not texts[0].exists() and b"unknown argument" in messages:
                    self.tells_times = False
                    code, _, messages = _execute(command, replace(tools, stopped=look), "Speech recognition",
                                                 options=options)
            except OSError as error:
                raise SpeechFailed(f"The speech program could not start: {error}") from None
            if code and times and self.timed and self.tells_times:
                tell(sum(path.exists() for path in texts))
                if rest := spots[len(said):]:
                    return said + self._without_exact_times(book, rest, tools, lambda done: progress(len(said) + done))
            if code or not texts[0].exists():
                why = _why(code, messages)
                hint = " Try it without the graphics card." if self.card else ""
                raise SpeechFailed(f"The speech program did not work. {why}{hint}")
            if self.card:
                self.used_card = self.used_card is not False and _used(self.card, messages)
            tell(len(spots))
            progress(len(spots))
            return self._all_heard(said, messages, sounds)

    def _without_exact_times(self, book, spots, tools, progress):
        """whisper.cpp before 1.9.6 breaks off at some pieces when it works out the exact times (WHISPER_ASSERT: filter_width),
        and it can still be on this computer. The first of these is such a piece, so it is heard without them, and the others
        go on as usual."""
        exact, self.timed = self.timed, None
        try:
            said = self._some(book, spots[:1], tools, progress)
        finally:
            self.timed = exact
        return said + (self._some(book, spots[1:], tools, lambda done: progress(1 + done)) if spots[1:] else [])

    @staticmethod
    def _text_of(sound):
        """Where the program writes the text of this sound."""
        return sound.with_suffix(".txt")

    def _command(self, spots, sounds):
        """The command, and what is added for the times of the words, which older programs do not know."""
        # Not with -nt: without times for its sentences, Whisper sometimes skips the rest of a piece.
        command = [self.program, "-m", str(self.model), "-l", self.language or "auto", "-otxt", "-t", _threads(self.model_of)]
        # A graphics card is quick enough to let the model look at all it can, which is a little better.
        if not self.card:
            command += ["-ng"] if any(spot.length > CLIP for spot in spots) else ["-ac", str(SOUND), "-ng"]
        for path in sounds:
            command += ["-f", str(path), "-of", str(path.with_suffix(""))]
        # The exact times do not go together with flash attention.
        return command, ["-ojf", *(["-dtw", self.timed, "-nfa"] if self.timed else [])] if self.tells_times else []

    def _all_heard(self, said, messages, sounds):
        """What was Heard, with what only the messages at the end say. sounds are the files that were listened to."""
        return said

    def _spoken(self, sound):
        """Where somebody speaks in a sound that the speech finder got, or None without an answer."""
        return self.finding[sound].result() if sound in self.finding else None

    def _heard(self, path):
        text = _said(path)
        try:
            content = path.with_suffix(".json").read_bytes()
            words, about = _timed_words(content)
            if self.timed:
                sound = path.with_suffix(".wav")
                words = begun(words, about, _samples(sound), self.timed, self._spoken(sound))
            heard = Heard.of(text, words)
            if not self.language:
                heard.language = json.loads(content.decode("latin-1")).get("result", {}).get("language", "")
            return heard
        except (OSError, ValueError, KeyError, TypeError, wave.Error):
            return Heard(text)


_TOKEN = re.compile(rb'\] id=.* frame= *(\d+) dur_idx= *\d+ dur_val= *(\d+) .* t0= *(\d+) t1= *(\d+) '
                    rb'word_start=(?:true|false) "(.*)"\s*$')
_BEGINS = "\u2581"          # how a part of a word begins that is the first one


def _timed_tokens(messages):
    """For every sound in what parakeet-cli writes with -ps: its words as (start, end of the first part, word), and for each
    what word_times.expected wants to know of the parts where it begins. It gives hundredths of a second, and for every
    part the step at which it begins and how many steps it takes. A mark gets the time of the word before it, so where
    the part before a word really was comes from its steps."""
    found, before = [], None
    for line in messages.splitlines():
        if line.startswith(b"Processing file: "):
            found.append(([], []))
            before = None
        elif found and (token := _TOKEN.search(line)):
            start, end, text = int(token[3]) / 100, int(token[4]) / 100, token[5].decode("utf-8", "replace")
            words, about = found[-1]
            known = (*(before or (start, start, "")), text.lstrip(_BEGINS))
            if text.startswith(_BEGINS) or not words:
                words.append((start, end, text.lstrip(_BEGINS)))
                about.append(known)
            elif not re.fullmatch("<.*>", text):
                # A sign for the start of a word can come alone, and then the word itself begins here.
                if not words[-1][2] or _ONLY_OPENS.fullmatch(words[-1][2]):
                    about[-1] = known
                words[-1] = _and_more(words[-1], start, end, text) if words[-1][2] else (start, end, text)
            before = int(token[1]) * PARAKEET_STEP, (int(token[1]) + int(token[2])) * PARAKEET_STEP, text
    kept = [[number for number, word in enumerate(words) if word[2]] for words, _ in found]
    return [([words[number] for number in some], [about[number] for number in some])
            for (words, about), some in zip(found, kept)]


def _tokens_of(messages):
    return [words for words, _ in _timed_tokens(messages)]


class Parakeet(Local):
    """The same with a model of NVIDIA, which finds out the language by itself. Now and then it writes nothing where somebody
    speaks, so a model of Whisper listens again there, if there is one."""

    def __init__(self, shelf, model, language="", card=None):
        super().__init__(shelf, model, language, card)
        there = {other.key: other for other in shelf.models() if other.effort and not other.is_parakeet and shelf.model(other)}
        order = (BETTER, USUAL) if card and not card.built_in else (USUAL, "base-q5_1", BETTER)
        best = next((there[key] for key in (*order, *reversed(there)) if key in there), None)
        self.helper = Local(shelf, best, language, card) if best and shelf.program(card) else None

    def hear(self, book, spots, tools, progress=lambda share: None):
        last = SECOND_LISTENER if self.helper else 0        # that part of the work is for the helper
        said = super().hear(book, spots, tools, lambda share: progress(share * (1 - last)))
        empty = [number for number, text in enumerate(said) if not text.strip()]
        if empty and self.helper:
            self.helper.tell_heard = self.tell_heard
            for number, text in zip(empty, self.helper.hear(book, [spots[number] for number in empty], tools,
                                                            lambda share: progress(1 - last + share * last))):
                said[number] = text
        progress(1)
        return said

    @staticmethod
    def _text_of(sound):
        return sound.with_name(sound.name + ".txt")

    def _command(self, spots, sounds):
        command = [self.program, "-m", str(self.model), "-otxt", "-ps", "-t", _threads(self.model_of), *(() if self.card else ("-ng",))]
        for path in sounds:
            command += ["-f", str(path)]
        return command, []

    def _heard(self, path):
        return Heard(_said(path))

    def _all_heard(self, said, messages, sounds):
        timed = _timed_tokens(messages)
        if len(timed) != len(said):
            return said
        try:
            return [Heard.of(text, begun(words, about, _samples(sound), TIMED_PARAKEET, self._spoken(sound)))
                    for text, (words, about), sound in zip(said, timed, sounds)]
        except (OSError, wave.Error):
            return [Heard.of(text, words) for text, (words, _) in zip(said, timed)]


def on_this_computer(shelf, model, language="", card=None):
    """What listens with this model."""
    return (Parakeet if model.is_parakeet else Local)(shelf, model, language, card)


# ---------------------------------------------------------------- at a site

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None                         # the key goes nowhere else


def _form(fields, sound):
    """(body, kind) of a form with a file."""
    edge, body = uuid.uuid4().hex, b""
    for name, value in fields.items():
        body += f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    body += (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="piece.wav"\r\n'
             "Content-Type: audio/wav\r\n\r\n").encode() + sound + f"\r\n--{edge}--\r\n".encode()
    return body, f"multipart/form-data; boundary={edge}"


class _Pace:
    """Spreads requests evenly, and lets all of them wait if the service says so."""

    def __init__(self, per_minute):
        self.lock, self.next, self.a_day = threading.Lock(), 0, 0       # a_day is what the service says, or 0
        self.limit(per_minute)

    def limit(self, per_minute):
        self.between = 60 / per_minute if per_minute else 0

    def hold(self, seconds):
        with self.lock:
            self.next = max(self.next, time.monotonic() + seconds)

    def wait(self, tools):
        with self.lock:
            turn = max(self.next, time.monotonic())
            self.next = turn + self.between
        while (left := turn - time.monotonic()) > 0:
            tools.go_on()
            time.sleep(min(0.2, left))
        tools.go_on()


def _google_limit(details):
    """(seconds to wait or None, whether it is for the whole day, requests a minute or 0) of a refusal by Google."""
    wait, day, per_minute = None, False, 0
    for detail in details if isinstance(details, list) else []:
        if not isinstance(detail, dict):
            continue
        if found := re.fullmatch(r"([\d.]+)s", str(detail.get("retryDelay", ""))):
            wait = float(found[1])
        violations = detail.get("violations")
        for broken in violations if isinstance(violations, list) else []:
            kind, value = str(broken.get("quotaId", "")), str(broken.get("quotaValue", ""))
            day = day or "PerDay" in kind
            if "RequestsPerMinute" in kind and value.isdecimal():
                per_minute = int(value)
    return wait, day, per_minute


class Cloud:
    TRIES, LONGEST_WAIT = 5, 90
    together = 12           # pieces after which what was heard is kept
    model_of = None         # it is not one of those above
    tell_heard = staticmethod(lambda spot, text: None)      # as that of Local

    def __init__(self, service, key, language="", model="", base="", per_minute=0):
        self.service, self.key, self.language = service, key, language
        self.model, self.base = model or service.model, base or service.base
        self.pace = _Pace(per_minute)
        self.name = f"{service.key} {self.base} {self.model} {language}"

    def with_language(self, language):
        """The same for a book in another language. They share the limit of requests."""
        other = Cloud(self.service, self.key, language, self.model, self.base)
        other.pace = self.pace
        return other

    def hear(self, book, spots, tools, progress=lambda share: None):
        done, lock, wrong = [], threading.Lock(), threading.Event()

        def one(spot):
            if wrong.is_set():
                return ""
            try:
                text = self._text(self._send(*self._question(piece(book, spot, tools)), tools))
            except BaseException:
                wrong.set()
                raise
            with lock:
                done.append(spot)
                self.tell_heard(spot, text)
                progress(len(done) / len(spots))
            return text
        with ThreadPoolExecutor(self.service.at_once) as pool:
            answers = [pool.submit(one, spot) for spot in spots]
        for answer in answers:
            if problem := answer.exception():
                raise problem
        return [answer.result() for answer in answers]

    def models(self, tools):
        """The names of the models that can do this, as far as the service tells, and how many others it has."""
        found = self._send(f"{self.base}/{self.service.listed}", None, "", tools)
        found = found.get("data") or found.get("models") if isinstance(found, dict) else found
        names, found = [], found if isinstance(found, list) else []
        for entry in found:
            entry = entry if isinstance(entry, dict) else {}
            name = str(entry.get("id") or entry.get("name") or "").removeprefix("models/")
            if name and "generateContent" in entry.get("supportedGenerationMethods", ["generateContent"]):
                names.append(name)
        # Most services list all their models, also those that only write or draw.
        hears = (r"gemini-.*(transcribe|flash|pro)(?!.*(tts|image|live|embed|audio|robotics|computer))"
                 if self.service.kind == "gemini" else r"transcri|whisper|voxtral|parakeet|canary|speech|asr|stt")
        fitting = [name for name in names if re.search(hears, name, re.IGNORECASE)]
        names = sorted(set(fitting or names), key=str.lower)
        return names, len(found) - len(names)

    def prices(self, tools):
        """What the service itself says now, as {model: dollars for an hour of sound}. Only OpenRouter does that."""
        found = self._send(f"{self.base}/{self.service.listed}", None, "", tools)
        entries = found.get("data") if isinstance(found, dict) else None
        prices = {}
        for entry in entries if isinstance(entries, list) else ():
            try:
                price, text = (float(entry["pricing"].get(name) or 0) for name in ("prompt", "completion"))
                name = str(entry["id"])
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            # The unit is not in the list. If the text has a price too, both are for a piece of a word, which says
            # nothing about time. Most others are for a second. Those of half a cent and more can only be for an hour.
            if text == 0 and 0 <= price < 100:
                prices[name] = price if price >= 0.005 else price * 3600
        return prices

    def _question(self, sound):
        """(address, body, kind) that asks for the text of a .wav file."""
        if self.service.kind == "deepseek":
            return f"{self.base}/v1/tools/asr", *_form({}, sound)
        if self.service.kind == "gemini":
            parts, settings = [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(sound).decode()}}], {}
            if "transcribe" in self.model:      # made for this, and takes no instructions
                if self.language:
                    settings = {"audioTranscriptionConfig": {"languageCodes": [self.language]}}
            else:
                parts.append({"text": "Write down word for word what is said in this piece of an audiobook, with "
                                      "punctuation. Answer with nothing else, and with an empty text if nobody speaks."
                                      + (f" The language is {self.language}." if self.language else "")})
            question = {"contents": [{"role": "user", "parts": parts}], "generationConfig": settings}
            name = urllib.parse.quote(self.model.removeprefix("models/"))
            return f"{self.base}/models/{name}:generateContent", json.dumps(question).encode(), "application/json"
        fields = {"model": self.model, "response_format": "json"}
        if self.service.key in ("groq", "openai") and "whisper" in self.model:
            fields |= {"response_format": "verbose_json", "timestamp_granularities[]": "word"}
        if self.language:
            fields["languages[]" if self.model.startswith("gpt-transcribe") else "language"] = self.language
        return f"{self.base}/audio/transcriptions", *_form(fields, sound)

    def _text(self, found):
        if not isinstance(found, dict):
            return ""
        if self.service.kind != "gemini":
            text = str(found.get("text") or "")
            try:
                return Heard.of(text, _matched(text, found["words"]))
            except (KeyError, TypeError, ValueError):
                return Heard(text)
        try:
            parts = found["candidates"][0]["content"]["parts"]
            return " ".join(str(part.get("text") or (part.get("audioTranscription") or {}).get("text") or "").strip()
                            for part in parts if not part.get("thought"))
        except (KeyError, IndexError, TypeError, AttributeError):
            return ""       # it heard nothing

    def _signed(self):
        """The headers with the key."""
        return {"x-goog-api-key": self.key} if self.service.kind == "gemini" else {"Authorization": f"Bearer {self.key}"}

    def _send(self, address, body, kind, tools):
        """Asks one thing, and again if the service is busy. Gives what is in its answer."""
        name = self.service.name if self.service.base else urllib.parse.urlsplit(self.base).netloc
        headers = {"User-Agent": "Mozilla/5.0"}
        if kind:
            headers["Content-Type"] = kind
        if self.key:
            headers |= self._signed()
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_security()), _Stay)
        for attempt in range(1, self.TRIES + 1):
            self.pace.wait(tools)
            wait = 2 ** attempt
            try:
                with opener.open(urllib.request.Request(address, body, headers), timeout=self.service.patience) as answer:
                    if self.service.key == "groq":      # for others this is not the number for a day
                        limit = answer.headers.get("x-ratelimit-limit-requests") or ""
                        self.pace.a_day = int(limit) if limit.isdecimal() else self.pace.a_day
                    return json.loads(answer.read(20_000_000))
            except urllib.error.HTTPError as error:
                try:
                    told = json.loads(error.read(100_000))
                    told = told.get("error", told)
                except (OSError, ValueError, AttributeError):
                    told = {}
                told = told if isinstance(told, dict) else {"message": told}
                error.close()
                if error.code == 401:
                    raise SpeechFailed(f"{name} did not accept your key." if self.key else
                                       f"{name} wants a key.") from None
                if error.code == 402 or told.get("code") == "insufficient_quota":
                    raise SpeechFailed(f"Your account at {name} has no credit left.") from None
                if error.code == 429:
                    problem = (f"The limit of your account at {name} is reached. Try again later: what was heard "
                               "is kept as long as this window with the tags is open.")
                    asked, day, per_minute = _google_limit(told.get("details"))
                    try:
                        asked = float(error.headers.get("Retry-After") or "")
                    except ValueError:
                        pass
                    wait = max(wait, 10) if asked is None else asked + 0.5
                    if day or wait > self.LONGEST_WAIT:
                        raise SpeechFailed(problem.replace("The limit", "The limit for today") if day else problem) from None
                    if per_minute:
                        self.pace.limit(max(1, per_minute - 1))
                elif error.code >= 500:
                    problem = f"{name} has a problem at the moment (error {error.code})."
                else:
                    why = " ".join(str(told.get("message") or "").split())[:300]
                    why = why.replace(self.key, "…") if self.key else why
                    raise SpeechFailed(f"{name} refused this (error {error.code}). {why}".strip()) from None
            except ValueError:
                raise SpeechFailed(f"{name} sent an answer that cannot be read. Is the address right?") from None
            except OSError:
                problem = f"{name} cannot be reached. Check the internet connection."
            self.pace.hold(wait)        # for all requests, because they have the same limit
        raise SpeechFailed(problem)


def spoken_language(said):
    """The language of a book from some pieces that were Heard, or "" if they do not agree. In a short piece, a model can
    take it for another one."""
    found = Counter(text.language for text in said if len(text.strip()) >= ENOUGH_TEXT and getattr(text, "language", ""))
    language, count = found.most_common(1)[0] if found else ("", 0)
    return language if count >= FEWEST_AGREE and count >= AGREE * found.total() else ""


class Remembering:
    """Asks an engine only for what it did not hear before. memory is a dict that the caller keeps. kept() is called when
    there is more in it. others are the names of engines in it whose pieces are as good as its own, and known(spot, text) is
    called once for every piece that was there already."""

    def __init__(self, engine, memory, kept=lambda: None, others=(), known=lambda spot, text: None):
        self.kept, self.known, self.told = kept, known, set()
        self.engine, self.memory = engine, memory.setdefault(engine.name, {})
        # Apart from its own, so that a new search with this engine hears everything itself.
        self.others = {spot: text for name in others for spot, text in memory.get(name, {}).items()}

    def __contains__(self, spot):
        return spot in self.memory or spot in self.others

    def hear(self, book, spots, tools, progress=lambda share: None):
        new = [spot for spot in spots if spot not in self]
        for spot in spots:
            if spot in self and spot not in self.told:
                self.known(spot, self._text(spot))
        self.told.update(spots)
        # In small portions, so that not everything is lost if it ends halfway.
        for first in range(0, len(new), self.engine.together):
            some = new[first:first + self.engine.together]
            try:
                said = self.engine.hear(book, some, tools,
                                        lambda share, first=first, some=some: progress(
                                            (first + share * len(some)) / len(new)))
            except Cancelled:
                if unfinished := {spot: text for spot, text in getattr(self.engine, "unfinished", {}).items()
                                  if text.words and spot in some}:
                    self.memory.update(unfinished)
                    self.kept()
                raise
            self.memory.update(zip(some, said))
            self.kept()
        return [self._text(spot) for spot in spots]

    def _text(self, spot):
        return self.memory[spot] if spot in self.memory else self.others[spot]
