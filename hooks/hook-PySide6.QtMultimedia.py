"""Tells PyInstaller to leave out the plugins of Qt's multimedia part, with an ffmpeg of about 20 MB.

The app only gives samples to the sound device, and that is in the library itself.
"""

hiddenimports = ["PySide6.QtCore", "PySide6.QtGui", "PySide6.QtNetwork"]
