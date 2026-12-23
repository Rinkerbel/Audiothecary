"""Tells PyInstaller to also pack the lookup sources as files, which the app writes next to itself."""

from pathlib import Path

datas = [(str(path), "source-files")
         for path in (Path(__file__).resolve().parents[1] / "sources").glob("*.py")
         if path.name != "__init__.py"]
