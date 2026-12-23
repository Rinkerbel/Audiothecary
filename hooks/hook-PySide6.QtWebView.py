"""Tells PyInstaller which part of Qt's web view the app needs: the one for the web view of Windows.

The other one would need a whole browser of about 200 MB.
"""

from pathlib import Path

from PyInstaller.utils.hooks import get_module_file_attribute

folder = Path(get_module_file_attribute("PySide6")).parent
plugin = folder / "plugins" / "webview" / "qtwebview_webview2.dll"
binaries = [(str(plugin), "PySide6/plugins/webview")] if plugin.exists() else []
