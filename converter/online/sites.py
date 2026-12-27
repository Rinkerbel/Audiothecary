"""Shows in a readable way where a file on the internet is."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_NAME = r"[\w.-]+"
_BRANCH = rf"(?:refs/heads/)?(?P<branch>{_NAME})"
# What the host is called, what its addresses look like, and the page that shows the file.
_SITES = {
    "raw.githubusercontent.com": (
        "GitHub", rf"/(?P<owner>{_NAME}/{_NAME})/{_BRANCH}/(?P<path>.+)",
        "https://github.com/{owner}/blob/{branch}/{path}"),
    "github.com": (
        "GitHub", rf"/(?P<owner>{_NAME}/{_NAME})/(?:raw|blob)/{_BRANCH}/(?P<path>.+)",
        "https://github.com/{owner}/blob/{branch}/{path}"),
    "gist.githubusercontent.com": (
        "Gist", rf"/(?P<owner>{_NAME}/[0-9a-f]+)/raw/(?:[0-9a-f]{{40}}/)?(?P<path>[^/]+)",
        "https://gist.github.com/{owner}"),
    "gitlab.com": (
        "GitLab", rf"/(?P<owner>{_NAME}(?:/{_NAME})+)/-/raw/{_BRANCH}/(?P<path>.+)",
        "https://gitlab.com/{owner}/-/blob/{branch}/{path}"),
    "codeberg.org": (
        "Codeberg", rf"/(?P<owner>{_NAME}/{_NAME})/raw/branch/(?P<branch>{_NAME})/(?P<path>.+)",
        "https://codeberg.org/{owner}/src/branch/{branch}/{path}"),
}
NAMES = {name for name, *_ in _SITES.values()}
LONGEST = 60


@dataclass
class Place:
    label: str      # where the file is, in short
    origin: str     # who decides what is there: the user of such a site, or the host
    page: str       # what to open in a browser


def place(address):
    """The Place of an address. Only the real host decides what it is called."""
    try:
        parts = urlsplit(address)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        return Place(address, address, "")
    if not host:
        return Place(address, address, "")
    plain = port is None and "@" not in parts.netloc and not parts.query and not re.search(
        r"//|\\|%|(?:^|/)\.\.?(?:/|$)", parts.path)
    name, pattern, page = _SITES.get(host, ("", "", ""))
    if plain and (match := name and re.fullmatch(pattern, parts.path, re.ASCII)):
        found = match.groupdict()
        branch = found.get("branch")
        shown = f" ({branch})" if branch and branch not in ("main", "master") else ""
        origin = f"{name}: {found['owner']}"
        return Place(f"{origin}{shown}, {found['path']}", origin, page.format(**found))
    host += f":{port}" if port else ""
    rest = parts.path
    room = max(20, LONGEST - len(host))
    if len(rest) > room:
        rest = rest[:room // 3] + "…" + rest[-(room - room // 3 - 1):]
    return Place(host + rest, host, address)
