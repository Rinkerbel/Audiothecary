"""How much memory and room on the disk this computer has, and how much of it is free. No window code in here."""

import ctypes
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from converter.audio import graphics
from converter.audio.engine import IN_BACKGROUND


GB = 1 << 30


def text(size):
    """Such as "181 MB" or "1.2 GB"."""
    return f"{size / (1 << 20):.0f} MB" if size < 1000 << 20 else f"{size / GB:.1f} GB"


@dataclass(frozen=True)
class Room:
    """In bytes. free is None if only the total is known."""
    total: int
    free: int | None = None


class _Memory(ctypes.Structure):        # MEMORYSTATUSEX
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32), *((name, ctypes.c_uint64) for name in (
        "total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "extended"))]


def memory():
    """That of the computer itself, or None."""
    try:
        if sys.platform == "win32":
            found = _Memory(size=ctypes.sizeof(_Memory))
            return Room(found.total, found.free) if ctypes.windll.kernel32.GlobalMemoryStatusEx(
                ctypes.byref(found)) else None
        lines = dict(re.findall(r"(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text()))
        return Room(int(lines["MemTotal"]) << 10, int(lines["MemAvailable"]) << 10)
    except (OSError, KeyError, AttributeError):
        return None


def card_memory(card):
    """That of a graphics card, or None. One that is a part of the processor uses the memory of the computer."""
    if card.built_in:
        return memory()
    if card.kind == "cuda" or "nvidia" in card.name.lower():
        try:
            said = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free",
                                   "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                                  **IN_BACKGROUND).stdout
        except (OSError, subprocess.SubprocessError):
            said = ""
        # Some drivers leave out a part of the name.
        if found := nvidia(said, card.name) or (nvidia(said) if card.kind == "cuda" and not card.place else None):
            return found
    total = graphics.vulkan_memory(card.place) if card.kind == "vulkan" else 0
    return Room(total) if total else None


def nvidia(said, name=""):
    """The Room of a card in what nvidia-smi says, or None. Without a name, it is the first one."""
    for line in said.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) == 3 and parts[1].isdecimal() and parts[2].isdecimal() and (not name or parts[0] in name):
            return Room(int(parts[1]) << 20, int(parts[2]) << 20)
    return None


def disk(folder):
    """That of the disk where this folder is or will be, or None."""
    folder = Path(folder).absolute()
    try:
        used = shutil.disk_usage(next(place for place in (folder, *folder.parents) if place.exists()))
        return Room(used.total, used.free)
    except (OSError, StopIteration):
        return None
