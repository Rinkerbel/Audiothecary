"""Tests that the check of the lookup sources includes new ones, without asking any site."""

import check_sources
from converter.online import lookup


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


def test_a_typed_key_is_only_given_to_the_source(monkeypatch, capsys):
    source = New()
    source.options = (lookup.Option("key", "API key", True),)
    monkeypatch.setattr(check_sources.getpass, "getpass", lambda text: " made-up ")
    check_sources.ask_for_keys(source)
    assert source.option("key") == "made-up" and "made-up" not in capsys.readouterr().out
    monkeypatch.setattr(check_sources.getpass, "getpass", lambda text: "")      # a console that cannot paste into it
    monkeypatch.setattr("builtins.input", lambda text: "pasted ")
    check_sources.ask_for_keys(source)
    assert source.option("key") == "pasted" and "pasted" not in capsys.readouterr().out
