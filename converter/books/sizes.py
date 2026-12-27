"""Writes the sizes of files, in the units that the system uses itself."""

import sys

# Explorer counts in steps of 1024, and the file managers of Linux in steps of 1000.
UNITS = {True: (1024, ["KiB", "MiB", "GiB", "TiB"]), False: (1000, ["kB", "MB", "GB", "TB"])}


def size_text(size, windows=sys.platform == "win32"):
    step, units = UNITS[windows]
    size = round(size)
    if size < 1000:
        return f"{size} byte{'' if size == 1 else 's'}"
    for number, unit in enumerate(units):
        size /= step
        # As it will be written, so that nothing is ever shown as 1000 of a unit.
        if round(size) < 1000 or unit == units[-1]:
            break
    decimals = 0 if number == 0 else 2 if number > 1 else 1 if size < 99.95 else 0
    return f"{size:.{decimals}f} {unit}"


def change_text(old, new):
    """How much smaller or larger something got, such as "73% smaller"."""
    if not old or old == new:
        return "same size"
    percent, how = abs(new - old) / old * 100, "smaller" if new < old else "larger"
    # Never 100% smaller, because something is left.
    percent = min(percent, 99) if new < old else percent
    return f"{'less than 1' if percent < 1 else round(percent)}% {how}"
