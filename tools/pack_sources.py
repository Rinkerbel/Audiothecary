"""Puts the lookup sources in dist/lookup-sources.zip. The files are the same on every system."""

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pack(target=ROOT / "dist" / "lookup-sources.zip"):
    target.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as made:
        for path in sorted((ROOT / "sources").glob("*.py")):
            about = zipfile.ZipInfo(path.name, (2026, 1, 1, 0, 0, 0))
            about.compress_type, about.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            made.writestr(about, path.read_bytes().replace(b"\r\n", b"\n"))
    return target


if __name__ == "__main__":
    print(pack())
