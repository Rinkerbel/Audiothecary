"""The sites that the online lookup can ask. Every file here is one of them, except this one."""

import importlib.util
import traceback
from pathlib import Path

from lookup import Source
from sources import audnexus, sevenseas, yenpress

BUILT_IN = [audnexus.source, yenpress.source, sevenseas.source]


def load(folder, log=lambda text: None):
    """The built-in sources and those in the files of a folder, by name.

    A file that does not work is left out, and the log says why.
    """
    found = {source.name: source for source in BUILT_IN}
    if Path(folder).resolve() == Path(__file__).resolve().parent:
        return found        # not a packed app, so these are the built-in ones
    for path in sorted(Path(folder).glob("*.py")):
        try:
            spec = importlib.util.spec_from_file_location(f"custom_source_{path.stem}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            source = getattr(module, "source", None)
            if not isinstance(source, Source) or not source.name:
                raise TypeError("it needs source = YourSource(), with a name")
            if not source.hosts or not isinstance(source.hosts, (tuple, list)):
                raise TypeError('hosts must be a list such as ["https://example.com"]')
        except (Exception, SystemExit) as error:
            place = traceback.extract_tb(error.__traceback__)
            line = next((f", line {p.lineno}" for p in reversed(place)
                         if p.filename == str(path)), "")
            log(f"The lookup source {path.name} cannot be used{line}: "
                f"{type(error).__name__}: {error}")
        else:
            found[source.name] = source
            log(f"Added the lookup source {source.name} from {path}")
    return found
