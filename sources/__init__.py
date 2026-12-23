"""The sites that the online lookup can ask. Every file here is one of them, except this one.

The packed app writes these files to a folder next to itself and uses them from there, so that they can
be updated apart from it. The ones inside the app are used when the files cannot be written or do not
work. See source_files.py.
"""

import importlib.util
import traceback
from pathlib import Path

from lookup import INTERFACE, Source
from source_files import FILES, deleted, number, sha256, written
from sources import audnexus, sevenseas, yenpress

BUILT_IN = [audnexus.source, yenpress.source, sevenseas.source]


def _read(path):
    """The source in a file. Raises an error if it does not work."""
    if number(path.read_bytes(), "needs") > INTERFACE:
        raise ValueError("it needs a newer version of the app")
    spec = importlib.util.spec_from_file_location(f"custom_source_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = getattr(module, "source", None)
    if not isinstance(source, Source) or not source.name:
        raise TypeError("it needs source = YourSource(), with a name")
    if not source.hosts or not isinstance(source.hosts, (tuple, list)):
        raise TypeError('hosts must be a list such as ["https://example.com"]')
    return source


def load(folder, log=lambda text: None):
    """The built-in sources and those in the files of a folder, by name.

    A file that does not work is left out, and the log says why.
    """
    found = dict(zip(FILES, BUILT_IN))
    folder = Path(folder)
    if folder.resolve() != Path(__file__).resolve().parent:     # else these are the built-in ones
        known = written(folder)
        for name in deleted(folder):
            found.pop(name, None)
        for path in sorted(folder.glob("*.py")):
            try:
                source = _read(path)
                own = known.get(path.name) != sha256(path.read_bytes())
            except (Exception, SystemExit) as error:
                place = traceback.extract_tb(error.__traceback__)
                line = next((f", line {p.lineno}" for p in reversed(place)
                             if p.filename == str(path)), "")
                instead = ". The one inside the app is used instead." if path.name in FILES else ""
                log(f"The lookup source {path.name} cannot be used{line}: "
                    f"{type(error).__name__}: {error}{instead}")
            else:
                found[path.name] = source
                if own:
                    log(f"Added the lookup source {source.name} from {path}")
    return {source.name: source for source in found.values()}
