"""Tells PyInstaller to put the lookup sources that come with the app into it, which are those in sources/index.json."""

import json
from pathlib import Path

folder = Path(__file__).resolve().parents[1] / "sources"
index = folder / "index.json"
datas = [(str(folder / name), "sources") for name in [index.name, *json.loads(index.read_text("utf-8"))]]
