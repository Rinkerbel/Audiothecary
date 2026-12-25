# SPDX-License-Identifier: GPL-3.0-or-later
"""The audiobook converter. The code is in the folders audio, books, online and window."""

import os
from pathlib import Path

# The folder with app.py. In the built app, the one where it unpacks itself.
ROOT = Path(__file__).resolve().parents[1]


def told(name):
    """What the environment says in AUDIOTHECARY_ + name, or in the name from before the app was called that."""
    return os.environ.get("AUDIOTHECARY_" + name) or os.environ.get("VOICE_CONVERTER_" + name, "")


# What tools/start_newest.py tells: the commit that runs, and a remark such as that GitHub was not reached.
NEWEST = told("NEWEST")
FRESH = bool(told("FRESH"))         # with empty data of its own, to try it as a new user
NOTE = told("NOTE")
