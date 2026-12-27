"""Puts the lookup sources that the app does not come with in dist/lookup-sources.zip. The files are the same on every
system."""

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pack(target=ROOT / "dist" / "lookup-sources.zip"):
    included = json.loads((ROOT / "sources" / "index.json").read_text("utf-8"))
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as made:
        for path in sorted(path for path in (ROOT / "sources").glob("*.py") if path.name not in included):
            about = zipfile.ZipInfo(path.name, (2026, 1, 1, 0, 0, 0))
            about.compress_type, about.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            made.writestr(about, path.read_bytes().replace(b"\r\n", b"\n"))
    return target


if __name__ == "__main__":
    print(pack())
