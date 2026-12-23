"""Tests that the check of the lookup sources includes new ones, without asking any site."""

import check_sources
import lookup


class New(lookup.Source):
    name, hosts = "New", ("https://example.com",)

    def search(self, way, region, web):
        return [lookup.Found(values={"title": "The Hobbit"})] if "Hobbit" in way.text else []


def test_a_new_source_needs_no_change_here():
    result, text = check_sources.outcome("new.py", New())
    assert result == "works" and text.startswith("The Hobbit")


def test_a_source_that_knows_no_usual_book(monkeypatch):
    monkeypatch.setattr(New, "search", lambda *_: [])
    assert check_sources.outcome("new.py", New())[0] == "untested"


def test_a_source_without_its_key(monkeypatch):
    monkeypatch.setattr(New, "is_ready", lambda self: False, raising=False)
    assert check_sources.outcome("new.py", New())[0] == "untested"


def test_blocked_is_not_changed(monkeypatch):
    def fail(error):
        def search(*_):
            raise error
        monkeypatch.setattr(New, "search", search)
        return check_sources.outcome("new.py", New())[0]
    assert fail(lookup.NeedsPerson("no", "https://example.com")) == "blocked"
    assert fail(lookup.LookupFailed("New cannot be reached.")) == "blocked"
    assert fail(lookup.LookupFailed("New sent an answer that cannot be read.")) == "CHANGED"
    assert fail(KeyError("title")) == "CHANGED"
