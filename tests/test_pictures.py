"""Pictures that are read in several threads at once."""

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QRectF, QSize
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from converter.window import look
from converter.window.widgets import blurred, picture_info
from test_app import window     # noqa: F401  (a fixture)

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


def two_colours(width, height):
    """Red on the left and blue on the right."""
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(QColor("red"))
    painter = QPainter(image)
    painter.fillRect(width // 2, 0, width, height, QColor("blue"))
    painter.end()
    return image


def test_blurred_fills_any_size_with_the_colours(window):
    for size in (QSize(590, 250), QSize(100, 400), QSize(3, 3), QSize(1, 60)):
        assert blurred(QPixmap.fromImage(two_colours(140, 200)), size).size() == size
    wide = blurred(QPixmap.fromImage(two_colours(140, 200)), QSize(600, 250))
    left, middle, right = (wide.pixelColor(x, 125) for x in (5, 300, 595))
    assert left.red() > 2 * left.blue() and right.blue() > 2 * right.red()
    assert abs(middle.red() - middle.blue()) < 25


def test_a_tall_cover_beside_the_list_has_its_colours_around_it(window):
    cover = window.info.cover
    cover.stand(True)
    cover.resize(300, 126)
    cover.show_picture(two_colours(140, 200))
    shown = cover.grab().toImage()
    ratio = shown.devicePixelRatio()
    at = lambda x, y: shown.pixelColor(round(x * ratio), round(y * ratio))
    assert at(140, 63) == QColor("red") and at(160, 63) == QColor("blue")
    assert at(20, 63).red() > 100 and at(280, 63).blue() > 100      # and not the empty window


def test_a_tall_cover_in_a_row_is_higher_than_a_square_one(window):
    drawn = {}
    for name, image in (("tall", two_colours(80, 128)), ("square", two_colours(128, 128))):
        thumbs = look.Thumbs(None)
        thumbs.find = lambda book, image=image: image
        page = QImage(60, 90, QImage.Format_RGB32)
        page.fill(QColor("white"))
        painter = QPainter(page)
        thumbs.paint(painter, QRectF(5, 5, 45, 72), None, window.palette())
        painter.end()
        drawn[name] = sum(page.pixelColor(20, y) != QColor("white") for y in range(90))
    assert drawn == {"tall": 72, "square": 45}
