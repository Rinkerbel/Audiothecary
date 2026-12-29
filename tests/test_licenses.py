"""The page with the licenses links to the source of the versions that are in a release."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_page_has_the_versions_that_are_built_in():
    page = (ROOT / "licenses" / "README.md").read_text(encoding="utf-8")
    build = (ROOT / "ffmpeg" / "build.sh").read_text(encoding="utf-8")
    needed = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")
    ffmpeg, opus = (re.search(rf"^{name}=(\S+)$", build, re.M)[1] for name in ("FFMPEG", "OPUS"))
    pinned = dict(re.findall(r"^([\w-]+)==(\S+)$", needed, re.M))
    qt = pinned["PySide6-Essentials"]
    assert pinned["PySide6-Addons"] == qt
    qt_files = "https://download.qt.io/official_releases"
    for link in (f"[FFmpeg {ffmpeg}](https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n{ffmpeg}.tar.gz)",
                 f"[Opus {opus}](https://github.com/xiph/opus/archive/refs/tags/v{opus}.tar.gz)",
                 f"[mutagen {pinned['mutagen']}](https://pypi.org/project/mutagen/{pinned['mutagen']}/#files)",
                 f"[Qt {qt}]({qt_files}/qt/{qt.rpartition('.')[0]}/{qt}/single/)",
                 f"[PySide6 {qt}]({qt_files}/QtForPython/pyside6/PySide6-{qt}-src/)"):
        assert link in page
