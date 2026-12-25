"""How many files a drive should work on at the same time. No window code in here."""

import ctypes
import os
import sys
from pathlib import Path

FAST = 4            # files at once on a drive without moving parts. With 8 it was only a little quicker than with 4.


def _is_fast_in_windows(path):
    kernel = ctypes.windll.kernel32
    kernel.CreateFileW.restype = ctypes.c_void_p
    place = ctypes.create_unicode_buffer(1024)
    if not kernel.GetVolumePathNameW(str(path), place, len(place)) or kernel.GetDriveTypeW(place.value) != 3:
        return False        # 3 is a drive that is built in
    volume = ctypes.create_unicode_buffer(64)
    if not kernel.GetVolumeNameForVolumeMountPointW(place.value, volume, len(volume)):
        return False
    # Asking what a drive is needs no right to read it.
    drive = ctypes.c_void_p(kernel.CreateFileW(volume.value.rstrip("\\"), 0, 3, None, 3, 0, None))
    if drive.value == ctypes.c_void_p(-1).value:
        return False
    try:
        question = (ctypes.c_uint32 * 3)(7, 0, 0)           # whether seeking takes time
        answer, count = (ctypes.c_uint8 * 12)(), ctypes.c_uint32()
        done = kernel.DeviceIoControl(drive, 0x2D1400, question, ctypes.sizeof(question), answer, ctypes.sizeof(answer),
                                      ctypes.byref(count), None)
        return bool(done) and count.value >= 9 and not answer[8]
    finally:
        kernel.CloseHandle(drive)


def _is_fast_in_linux(path):
    number = os.stat(path).st_dev
    place = Path(f"/sys/dev/block/{os.major(number)}:{os.minor(number)}").resolve(strict=True)
    drive = place if (place / "queue").is_dir() else place.parent       # a part of a drive says nothing about it
    return ((drive / "queue" / "rotational").read_text().strip() == "0"
            and not ((drive / "removable").exists() and (drive / "removable").read_text().strip() == "1"))


def is_fast(folder):
    """Whether this is a drive in the computer without moving parts. No, if it cannot be told."""
    try:
        return _is_fast_in_windows(folder) if sys.platform == "win32" else _is_fast_in_linux(folder)
    except (OSError, ValueError, AttributeError, ctypes.ArgumentError):
        return False


def files_at_once(paths):
    """For all of these together. A drive with moving parts, one that can be removed and one in the network get one."""
    return FAST if all(map(is_fast, {Path(path).parent for path in paths})) else 1
