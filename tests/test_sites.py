"""Tests that an address is shown in a readable way, and never as something it is not."""

import pytest

from converter.online.sites import place

RAW = "https://raw.githubusercontent.com/"


@pytest.mark.parametrize("address, label, page", [
    (RAW + "User/Repo/main/sources/a.py", "GitHub: User/Repo, sources/a.py",
     "https://github.com/User/Repo/blob/main/sources/a.py"),
    (RAW + "U/R/refs/heads/master/a.py", "GitHub: U/R, a.py", "https://github.com/U/R/blob/master/a.py"),
    (RAW + "U/R/dev/a.py", "GitHub: U/R (dev), a.py", "https://github.com/U/R/blob/dev/a.py"),
    ("https://github.com/U/R/raw/main/x/a.py", "GitHub: U/R, x/a.py",
     "https://github.com/U/R/blob/main/x/a.py"),
    ("https://gist.githubusercontent.com/U/0123abc/raw/a.py", "Gist: U/0123abc, a.py",
     "https://gist.github.com/U/0123abc"),
    ("https://gitlab.com/G/Sub/R/-/raw/main/a.py", "GitLab: G/Sub/R, a.py",
     "https://gitlab.com/G/Sub/R/-/blob/main/a.py"),
    ("https://codeberg.org/U/R/raw/branch/dev/a.py", "Codeberg: U/R (dev), a.py",
     "https://codeberg.org/U/R/src/branch/dev/a.py"),
    ("https://example.com/a.py", "example.com/a.py", "https://example.com/a.py")])
def test_readable(address, label, page):
    found = place(address)
    assert (found.label, found.page) == (label, page)


@pytest.mark.parametrize("address, host", [
    ("https://raw.githubusercontent.com.example.com/U/R/main/a.py", "raw.githubusercontent.com.example.com"),
    ("https://raw.githubusercontent.com@example.com/U/R/main/a.py", "example.com"),
    ("https://raw.githubusercontent.com:x@example.com/U/R/main/a.py", "example.com"),
    ("https://raw.githubusercontent.com:8443/U/R/main/a.py", "raw.githubusercontent.com:8443"),
    (RAW + "U/R/main/../../../Other/R/main/a.py", "raw.githubusercontent.com"),
    (RAW + "U/R/main/%2e%2e/a.py", "raw.githubusercontent.com"),
    (RAW + "U/R/main/a.py?x=1", "raw.githubusercontent.com"),
    (RAW + "U", "raw.githubusercontent.com"),
    ("https://example.com/GitHub: U/R/" + "x" * 300 + "/a.py", "example.com")])
def test_the_real_host_is_shown(address, host):
    found = place(address)
    assert found.label.startswith(host + "/") and found.origin == host
    assert len(found.label) < len(host) + 70


def test_strange_addresses():
    for address in ("", "abc", "https://[x/", "https://example.com:99999/a"):
        assert place(address).label == address


def test_another_user_is_another_place():
    one, two = place(RAW + "A/R/main/a.py"), place(RAW + "B/R/main/a.py")
    assert one.origin != two.origin
    assert one.origin == place("https://github.com/A/R/raw/dev/b.py").origin
