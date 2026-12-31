"""Runs the app's own transcribing on a test book, as if somebody clicks "+ 30s from here" and then "+ 30s more" until the
end, and keeps what the speech program wrote for every piece, so that other ways to read it can be tried without listening
again.

    python bench_pc.py <model key> <variant name> <book.wav> [<book.wav> ...]

Needs BENCH_HOME, BENCH_REPO and BENCH_SPEECH. It touches no settings, list or books of the app: all that the chapter editor
keeps goes into a folder that is thrown away.
"""
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
BENCH = Path(os.environ["BENCH_HOME"])          # where cache and runs go
REPO = Path(os.environ["BENCH_REPO"])           # a copy of the app's code
sys.path.insert(0, str(REPO))

from PySide6.QtWidgets import QApplication  # noqa: E402

from converter.audio import engine, graphics, speech  # noqa: E402
from converter.audio.listening import CLIP  # noqa: E402
from converter.books import kept_heard, kept_pauses, transcripts  # noqa: E402
from converter.window import chapter_editor, listen_dialog, sound  # noqa: E402
from converter.window.chapter_editor import ChapterEditor  # noqa: E402
from converter.window.transcript_bar import HERE, MORE  # noqa: E402

# The app's own ffmpeg, from bin or from AUDIOTHECARY_BIN. BENCH_TOOLS is for a computer without it: ffmpeg;ffprobe;version
TOOLS = engine.Tools(*os.environ["BENCH_TOOLS"].split(";")) if os.environ.get("BENCH_TOOLS") else engine.find_tools()
SHELF = speech.Shelf(Path(os.environ["BENCH_SPEECH"]))      # the folder with the app's speech programs and models
CACHE = BENCH / "cache"
# The graphics card that does the work, as the app finds it. BENCH_CARD=none is the processor.
CARD = None if os.environ.get("BENCH_CARD", "cuda") == "none" else next(iter(graphics.cuda_cards()), None)
sound.open_sink = lambda: None          # nothing is played


def model_of(key):
    return next(model for model in SHELF.models() if model.key == key)


def cached(model, language="en"):
    """An engine for this model that only runs the speech program for pieces that it did not hear before."""
    base = speech.Parakeet if model.is_parakeet else speech.Local

    class Cached(base):
        asked = 0       # pieces that the program really listened to

        def folder(self, flags):
            name = f"{self.model.stem}-{self.language or 'auto'}-{hashlib.sha1(' '.join(flags).encode()).hexdigest()[:6]}"
            folder = CACHE / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "flags.txt").write_text(" ".join(flags))
            return folder

        def _some(self, book, spots, tools, progress, cut=lambda done: None):       # cut: main since 1.8
            contents = [speech.piece(book, spot, tools) for spot in spots]
            command, times = self._command(spots, [Path("x.wav")] * 0)
            flags = [*command[1:], *times]
            folder = self.folder(flags)
            keys = [hashlib.sha1(content).hexdigest()[:20] for content in contents]
            for key, content, spot in zip(keys, contents, spots):
                with open(folder / "pieces.txt", "a") as file:
                    file.write(json.dumps([key, Path(book.path).name, spot.listen, spot.length]) + "\n")
                if not (folder / f"{key}.wav").exists():
                    (folder / f"{key}.wav").write_bytes(content)
            missing = [key for key in dict.fromkeys(keys) if not (folder / f"{key}.done").exists()]
            if missing:
                self._run(folder, missing, command, times, tools)
            said = [self._read(folder, key) for key in keys]
            progress(len(spots))
            return said

        def _run(self, folder, keys, command, times, tools):
            sounds = [folder / f"{key}.wav" for key in keys]
            full = list(command)
            for path in sounds:
                full += ["-f", str(path)] + ([] if model.is_parakeet else ["-of", str(path.with_suffix(""))])
            Cached.asked += len(keys)
            code, _, messages = engine._execute(full + times, tools, "Speech recognition", options=speech._options(CARD))
            if code and len(keys) > 1:              # one of them breaks it off, so each by itself
                for key in keys:
                    self._run(folder, [key], command, times, tools)
                return
            if code and times and self.timed:       # as the app: this piece without the exact times
                code, _, messages = engine._execute(full + ["-ojf"], tools, "Speech recognition", options=speech._options(CARD))
                (folder / f"{keys[0]}.nodtw").write_text("")
            if code:
                raise speech.SpeechFailed(speech._why(code, messages))
            if CARD and not speech._used(CARD, messages):
                (folder / "NOT-ON-CARD.txt").write_text("The program ran, but did not say that it used the graphics card.")
            if model.is_parakeet:
                parts = messages.split(b"Processing file: ")
                assert len(parts) == len(keys) + 1, (len(parts), len(keys))
                for key, part in zip(keys, parts[1:]):
                    (folder / f"{key}.log").write_bytes(b"Processing file: " + part)
            for key in keys:
                (folder / f"{key}.done").write_text("")

        def _spoken(self, sound):
            """Where the app's speech finder hears somebody in a piece, kept like what the speech program wrote.
            BENCH_FINDER=no is the app without it."""
            if os.environ.get("BENCH_FINDER") == "no" or not getattr(self, "finder", None):
                return None
            kept = sound.with_suffix(".vad")
            if not kept.exists():
                found = speech._spoken(self.finder, sound, TOOLS)
                if found is None:
                    return None
                kept.write_text(json.dumps(found))
            return [tuple(one) for one in json.loads(kept.read_text())]

        def _read(self, folder, key):
            if model.is_parakeet:
                text, log = self._heard(folder / f"{key}.wav.txt"), (folder / f"{key}.log").read_bytes()
                if hasattr(speech, "_timed_tokens"):        # the code of the branch looks at the sound too
                    return self._all_heard([text], log, [folder / f"{key}.wav"])[0]
                return self._all_heard([text], log)[0]
            exact = self.timed
            if (folder / f"{key}.nodtw").exists():
                self.timed = None
            try:
                return self._heard(folder / f"{key}.txt")
            finally:
                self.timed = exact

    found = Cached(SHELF, model, language, CARD)
    found.helper = None         # Parakeet alone, so that it is clear whose words they are
    return found


def app():
    return QApplication.instance() or QApplication([])


def wait(ready, seconds=3600):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "took too long"
        QApplication.processEvents()
        time.sleep(0.005)


def transcribe(path, found, name="bench"):
    """The Transcript that the chapter editor has after transcribing the whole book, and how many clicks that took."""
    app()
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        transcripts.folder, kept_pauses.folder, kept_heard.folder = scratch / "t", scratch / "p", scratch / "h"
        book = engine.read_book(Path(path), TOOLS)
        listen_dialog.engine_for_words = lambda book: (found, name)
        editor = ChapterEditor(book, TOOLS)
        problems = []
        editor._failed = lambda text: problems.append(text)
        try:
            editor.go_to(0)
            editor.transcribe(HERE, 0)
            wait(lambda: not editor.hearing.busy)
            clicks, before = 1, -1
            while not problems:
                known = [run for run in editor.transcript.runs]
                end = known[0].end if known and known[0].start <= 0.5 else 0
                for run in known[1:]:
                    if run.start - end < 0.05:
                        end = max(end, run.end)
                if end >= book.duration - 0.5 or end <= before + 0.01:
                    break
                before = end
                editor.go_to(end)
                editor.transcribe(MORE, end)
                wait(lambda: not editor.hearing.busy)
                clicks += 1
            runs = editor.transcript.as_list()
        finally:
            editor.stop()
            wait(lambda: not editor.hearing.busy and not editor.work.busy, 60)
        return {"runs": runs, "clicks": clicks, "problems": problems, "end": before, "duration": book.duration}


if __name__ == "__main__":
    key, variant, books = sys.argv[1], sys.argv[2], sys.argv[3:]
    print(f"card: {CARD}", flush=True)
    language = os.environ.get("BENCH_LANGUAGE", "en")
    found = cached(model_of(key), language)
    out = BENCH / "runs" / variant / f"{found.model.stem}-{language or 'auto'}"
    out.mkdir(parents=True, exist_ok=True)
    for path in books:
        target = out / (Path(path).stem + ".json")
        if target.exists() and not os.environ.get("BENCH_AGAIN"):
            continue
        began, asked = time.monotonic(), type(found).asked
        result = transcribe(path, found)
        result["seconds"], result["pieces_heard"] = round(time.monotonic() - began, 1), type(found).asked - asked
        target.write_text(json.dumps(result, ensure_ascii=False), "utf-8")
        words = sum(len(run[2]) for run in result["runs"])
        print(f"{Path(path).stem}: {words} words, {result['clicks']} clicks, {result['pieces_heard']} pieces heard, "
              f"{result['seconds']} s{', PROBLEMS ' + str(result['problems']) if result['problems'] else ''}", flush=True)
