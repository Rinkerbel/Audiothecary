"""Looks for a book on several sites at once, and makes one result of what they say about it."""

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from threading import Event, Thread
from time import monotonic

from converter.online import lookup
from converter.online.lookup import Found, Source

NAME = "Several sites"
FEWEST = 2          # sites, or there is nothing to combine
PATIENCE = 45       # seconds for one site, so that a slow one does not keep the others waiting
SHORTER = 20        # seconds for a second search. Both together have to fit in the patience of the lookup window.
LONGEST = {"DESCRIPTION"}       # where the longest text says the most


def _bare(text):
    return re.sub(r"[\W_]", "", text.casefold())


def _agree(one, other, name, least):
    """Whether both say the same. True as well if one of them does not say it."""
    ours, theirs = one.values.get(name, ""), other.values.get(name, "")
    if not ours or not theirs:
        return True
    return max(lookup._same_people(ours, theirs), lookup._same_people(theirs, ours)) >= least


def same_edition(one, other):
    """Whether two results are the same recording, as far as can be known."""
    a, b = one.values, other.values
    for number in ("ASIN", "ISBN"):
        if a.get(number) and a.get(number) == b.get(number):
            return True
    volumes = [values.get("part") or lookup.volume(values.get("title", "")) for values in (a, b)]
    if all(volumes) and volumes[0].lstrip("0") != volumes[1].lstrip("0") or one.abridged != other.abridged:
        return False
    if one.minutes and other.minutes and abs(one.minutes - other.minutes) > 0.03 * max(one.minutes, other.minutes) + 1:
        return False
    titles = [values.get("title", "") for values in (a, b)]
    alike = max(lookup._alike(*titles), lookup._alike(*map(lookup._short, titles)) if any(volumes) else 0)
    return alike >= 0.85 and _agree(one, other, "author", 0.8) and _agree(one, other, "narrator", 0.75)


def _best(name, said, order):
    """The text to offer of (text, site, points). What most sites say, or else the best match."""
    if name in LONGEST:
        return max(said, key=lambda entry: len(entry[0]))
    groups = defaultdict(list)
    for entry in said:
        # Of 2013 and 2013-03-22, the whole date says more.
        groups[entry[0][:4] if name == "DATE" else _bare(entry[0])].append(entry)
    winner = max(groups.values(), key=lambda group: (len(group), max(points for _, _, points in group),
                                                     -min(order.index(site) for _, site, _ in group)))
    if name == "DATE":
        return max(winner, key=lambda entry: len(entry[0]))
    return max(winner, key=lambda entry: entry[2])


def merge(group, book, sure=()):
    """One result of (site, Found) pairs about the same recording.

    sure has the sites that can look for an ASIN. What others call the ASIN can be the one of Amazon, which has
    another one for the same book, and other programs do not know that.
    """
    group = sorted(group, key=lambda pair: -lookup.score(pair[1], book))
    order, first = [site for site, _ in group], group[0][1]
    choices, values = {}, {}
    for name in lookup.VALUES:
        said = [(found.values[name], site, lookup.score(found, book)) for site, found in group if found.values.get(name)]
        if said:
            best = _best(name, name == "ASIN" and [entry for entry in said if entry[1] in sure] or said, order)
            values[name] = best[0]
            choices[name] = [(text, site) for text, site, _ in sorted(said, key=lambda entry: entry is not best)]
    pictured = next((found for _, found in group if found.cover), first)
    return Found(key=first.key, region=first.region, address=first.address, abridged=first.abridged,
                 edition=first.edition if len(group) == 1 else "",
                 minutes=next((found.minutes for _, found in group if found.minutes), 0),
                 cover=pictured.cover, thumbnail=pictured.thumbnail, values=values, choices=choices, parts=list(group))


@dataclass
class Taste:
    """From which site the user wants what, for all books. site is for everything that has no other one in fields, where
    "cover" and "chapters" can be too. Without a site it is what fits best."""
    site: str = ""
    fields: dict = field(default_factory=dict)      # name of a field: name of a site

    def site_of(self, name, sites):
        """Which of these sites to take this from, or an empty text if none of them is preferred."""
        return next((site for site in (self.fields.get(name), self.site) if site and site in sites), "")

    def value(self, found, name):
        """(text, site) of a field, of the preferred site if that has one."""
        choices = found.choices.get(name) or []
        site = self.site_of(name, [site for _, site in choices])
        return next(((text, one) for text, one in choices if one == site), None) or (
            choices[0] if choices else (found.values.get(name, ""), ""))

    def cover(self, found):
        """The same result with the cover of the preferred site."""
        site = self.site_of("cover", [site for site, theirs in found.parts if theirs.cover])
        theirs = next((theirs for one, theirs in found.parts if one == site), None)
        return replace(found, cover=theirs.cover, thumbnail=theirs.thumbnail) if theirs else found

    def chapters(self, found):
        """The same result with the preferred site first, because the first one that has chapters counts."""
        site = self.site_of("chapters", [site for site, _ in found.parts])
        return replace(found, parts=sorted(found.parts, key=lambda pair: pair[0] != site)) if site else found

    def choose(self, name, site):
        """The user took this from that site."""
        self.fields.pop(name, None)
        if site != self.site:
            self.fields[name] = site


class Several(Source):
    """All sources as one. The results have the site of every value in choices."""

    name = NAME
    about = "Asks the sites that you choose and puts together what they know"
    searching = "This can take a moment."
    exact = ("asin", "isbn")
    has_details = True
    has_chapters = True

    def __init__(self, sources, left_out=()):
        """left_out has the names of the sites not to ask. Without any left, all are asked."""
        super().__init__()
        self.possible = {source.name: source for source in sources if source.finds_books and source.is_ready()}
        self.problems = {}      # name of the site: why it did not answer the last search
        self.said = {}          # name of the site: (how many books it found, by what) in the last search
        self.leave_out(left_out)

    def leave_out(self, names):
        self.sources = {name: source for name, source in self.possible.items() if name not in names} or self.possible
        self.regions = next((source.regions for source in self.sources.values() if source.regions), {})

    def _region(self, source, region):
        return region if region in source.regions else next(iter(source.regions), "")

    def ask(self, book, region, stopped, fresh, way=None):
        """Every site looks in its own way, or for the words in way. Gives (way, results)."""
        def one(source, stop):
            place = self._region(source, region)
            if way:
                known = not way.exact or way.exact in source.exact
                return way, lookup.search(source, way, place, book, stop, fresh) if known else []
            return lookup.find(source, book, place, stop, fresh)

        answers, problems = self._all_at_once(one, stopped or Event())
        self.problems = problems
        if problems and not answers:
            raise lookup.LookupFailed("No site answered. " + " ".join(problems.values()))
        answers = {site: answers[site] for site in self.sources if site in answers}
        results = self._merged(answers, book)
        if more := self._ask_further(answers, results, book, region, stopped or Event(), fresh):
            answers |= more
            results = self._merged(answers, book)
        self.said = {site: (len(found), used.by if used and found else "") for site, (used, found) in answers.items()}
        way = way or next(iter(lookup.searches(book, self)), None)
        return (way if results else None), results[:lookup.MOST_RESULTS]

    def _merged(self, answers, book):
        pairs = [(site, one) for site, (_, found) in answers.items() for one in found]
        return sorted((merge(group, book, self._sure()) for group in self._groups(pairs, book)),
                      key=lambda found: lookup.score(found, book), reverse=True)

    def _ask_further(self, answers, results, book, region, stopped, fresh):
        """Other answers of the sites that did not find the best result, with what the others know about it.

        That is its ASIN or ISBN. If it was found by such a number itself, a site that has none is asked for its title
        and author, because the tags of the book may say little. Only for a result that is certain.
        """
        if not results:
            return {}
        best = results[0]
        there = {site for site, _ in best.parts}
        by_number = any(answers[site][0] and answers[site][0].exact for site in there)
        if not by_number and not lookup.is_clear(results, book):
            return {}
        asins, isbn = lookup.numbers(book)
        ways = {}
        for site, source in self.sources.items():
            if site not in answers or site in there:
                continue
            tried = {way.text for way in lookup.searches(book, source)}
            ways[site] = [
                lookup.Search(name, text, name.lower(), next(
                    (theirs.region for _, theirs in best.parts if theirs.values.get(name) == text), ""))
                for name in ("ASIN", "ISBN") if name.lower() in source.exact
                for text in dict.fromkeys(text for text, _ in best.choices.get(name, ())) if text not in (*asins, isbn)]
            if by_number and (title := best.values.get("title")):
                author = lookup._people(best.values.get("author", ""))[:1] if source.by_people else []
                way = lookup.Search("title and author" if author else "title", " ".join([title, *author]))
                ways[site] += [way] if way.text not in tried else []

        def one(source, stop):
            for way in ways[source.name]:
                found = lookup.search(source, way, self._region(source, region), book, stop, fresh)
                if not way.exact:       # words can find anything
                    found = [one for one in found if all(same_edition(one, theirs) for _, theirs in best.parts)]
                if found:
                    return way, found
            return None, []

        asked = {site: self.sources[site] for site in ways if ways[site]}
        found, _ = self._all_at_once(one, stopped, asked, SHORTER) if asked else ({}, {})
        more = {}
        for site, (way, theirs) in found.items():
            if theirs:
                keys = {one.key for one in theirs}
                more[site] = way, theirs + [one for one in answers[site][1] if one.key not in keys]
        return more

    def _sure(self):
        return [name for name, source in self.sources.items() if "asin" in source.exact]

    def _all_at_once(self, ask, stopped, sources=None, patience=None):
        """(site: results, site: why there are none). Raises Stopped if the user does not want it any more."""
        sources = sources or self.sources
        answers, problems, stops = {}, {}, {site: Event() for site in sources}

        def work(site, source):
            try:
                answers[site] = ask(source, stops[site])
            except lookup.Stopped:
                pass
            except Exception as error:      # the other sites can still answer
                problems[site] = (str(error) if isinstance(error, lookup.LookupFailed)
                                  else f"{site} does not work: {type(error).__name__}: {error}")

        threads = {site: Thread(target=work, args=(site, source), daemon=True)
                   for site, source in sources.items()}
        for thread in threads.values():
            thread.start()
        last = monotonic() + (patience or PATIENCE)
        while any(thread.is_alive() for thread in threads.values()):
            if stopped.wait(0.05) or monotonic() > last:
                for stop in stops.values():
                    stop.set()
                if stopped.is_set():
                    raise lookup.Stopped()
                late = [site for site, thread in threads.items() if thread.is_alive()]
                return dict(answers), {**problems, **{site: f"{site} takes too long." for site in late}}
        return answers, problems

    @staticmethod
    def _groups(pairs, book):
        """Results that are the same recording. Two of one site never are."""
        groups = []
        for site, found in sorted(pairs, key=lambda pair: -lookup.score(pair[1], book)):
            group = next((group for group in groups if all(site != other for other, _ in group)
                          and all(same_edition(found, theirs) for _, theirs in group)), None)
            group.append((site, found)) if group else groups.append([(site, found)])
        return groups

    def details_of(self, found, book, stopped):
        """With the details of every site, and without those that turn out to be another recording."""
        def one(pair):
            site, theirs = pair
            try:
                return site, lookup.details(self.sources[site], theirs, stopped)
            except lookup.Stopped:
                raise
            except Exception:
                return pair     # what the search said is still good
        with ThreadPoolExecutor(max(1, len(found.parts))) as pool:
            group = list(pool.map(one, found.parts))
        kept = [group[0]]
        kept += [pair for pair in group[1:] if same_edition(kept[0][1], pair[1])]
        return merge(kept, book, self._sure())

    def chapters_of(self, found, book, stopped):
        """The chapters of the first site that has some for this book."""
        notes = []
        for site, theirs in found.parts:
            source = self.sources[site]
            if not source.has_chapters:
                continue
            try:
                offered = lookup.chapters(source, theirs, book, stopped)
            except lookup.Stopped:
                raise
            except Exception as error:
                notes.append(f"{site}: {error}")
                continue
            if offered.names:
                return replace(offered, note=f"From {site}. {offered.note}".strip())
            notes.append(offered.note)
        return lookup.Chapters(note=" ".join(dict.fromkeys(notes)) or "None of the sites has chapters for this book.")

    def page_of(self, found):
        return ""

    def download_cover(self, found, stopped, small):
        for site, theirs in found.parts:
            if theirs.cover == found.cover and theirs.cover:
                return lookup.download_cover(self.sources[site], theirs, stopped, small)
        return None

    def address_of(self, found):
        for site, theirs in found.parts:
            if address := lookup.browser_address(self.sources[site], theirs):
                return address
        return ""


def clear_match(source, book, region, stopped=None):
    """(result with details, whether it is clear) of the best match for a book, or (None, False)."""
    _, results = lookup.find(source, book, region, stopped)
    if not results:
        return None, False
    clear = lookup.is_clear(results, book)
    return lookup.details(source, results[0], stopped, book), clear
