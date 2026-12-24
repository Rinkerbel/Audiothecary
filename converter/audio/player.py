"""Plays a short clip with what the system has, so that the app does not have to bring a player."""

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROGRAMS = (["pw-play"], ["paplay"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-v", "error"])


def can_play():
    return sys.platform == "win32" or any(shutil.which(program[0]) for program in PROGRAMS)


class Player:
    """Plays one clip at a time. Without a window, so whoever has it asks playing() now and then."""

    def __init__(self):
        self.folder = self.process = None
        self.ends = 0

    def play(self, content, seconds):
        """content is a .wav file. Raises OSError if it cannot be played."""
        self.stop()
        self.folder = tempfile.TemporaryDirectory(prefix="voice-converter-", ignore_cleanup_errors=True)
        file = Path(self.folder.name) / "clip.wav"
        file.write_bytes(content)
        if sys.platform == "win32":
            import winsound
            try:
                winsound.PlaySound(str(file), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            except RuntimeError as error:
                raise OSError(str(error)) from None
        else:
            program = next((p for p in PROGRAMS if shutil.which(p[0])), None)
            if not program:
                raise OSError("There is no program here that plays sound, such as pw-play or aplay.")
            self.process = subprocess.Popen([*program, str(file)], stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.ends = time.monotonic() + seconds

    def playing(self):
        if self.process:
            return self.process.poll() is None
        return time.monotonic() < self.ends

    def stop(self):
        if self.process:
            if self.process.poll() is None:
                self.process.kill()
            self.process.wait()
        elif self.folder and sys.platform == "win32":
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        if self.folder:
            self.folder.cleanup()
        self.folder, self.process, self.ends = None, None, 0
