"""Pictures that are read in several threads at once."""

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer
from PySide6.QtGui import QImage

from converter.window.widgets import picture_info

AT_ONCE = """
import sys, threading
from PySide6.QtGui import QGuiApplication, QImage
from converter.window.cover_options import convert
from converter.window.widgets import picture_info
app = QGuiApplication([])
image = QImage(60, 40, QImage.Format_RGB32)
image.fill(0)
image.save(sys.argv[1], "PNG")
data = open(sys.argv[1], "rb").read()
def many(work):
    for _ in range(3000):
        work(data)
works = [picture_info, QImage.fromData, lambda data: convert(data, "JPEG"), picture_info]
threads = [threading.Thread(target=many, args=(work,), daemon=True) for work in works]
for thread in threads: thread.start()
for thread in threads: thread.join()
print("done")
"""


def picture(kind):
    image, buffer = QImage(300, 200, QImage.Format_RGB32), QBuffer()
    image.fill(0)
    buffer.open(QBuffer.WriteOnly)
    assert image.save(buffer, kind)
    return buffer.data().data()


def test_reading_pictures_at_once_does_not_freeze(tmp_path):
    """Qt has a lock for this. If it asks Python for the data meanwhile, two threads wait for each other."""
    result = subprocess.run([sys.executable, "-c", AT_ONCE, str(tmp_path / "a.png")], capture_output=True,
                            text=True, timeout=60, cwd=Path(__file__).parent.parent,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.stdout.strip() == "done", result.stderr


def test_what_a_picture_is():
    for kind in ("JPEG", "PNG", "BMP"):
        assert picture_info(picture(kind)).startswith(f"300 × 200, {kind}, ")
    assert picture_info(b"no picture") == picture_info(b"") == picture_info(None) == ""
