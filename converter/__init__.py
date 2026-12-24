"""The audiobook converter. The code is in the folders audio, books, online and window."""

import os
from pathlib import Path

# The folder with app.py. In the built app, the one where it unpacks itself.
ROOT = Path(__file__).resolve().parents[1]
# What tools/start_newest.py tells: the commit that runs, and a remark such as that GitHub was not reached.
NEWEST = os.environ.get("VOICE_CONVERTER_NEWEST", "")
NOTE = os.environ.get("VOICE_CONVERTER_NOTE", "")
