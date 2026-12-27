# Lookup sources

Every file here lets the app look up books on one site. The app comes with those in [index.json](index.json).

`sevenseas.py` and `yenpress.py` moved to [audiothecary-extra-sources](https://github.com/Rinkerbel/audiothecary-extra-sources),
which says how to install them. They are only still here because installed copies look here for the update that tells them so.

A site is only asked for a book when you look something up, and hears from the app that it is Audiothecary. You can turn
each source off under **Plugins**.

The data of [RanobeDB](https://ranobedb.org) is under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/)
(ODbL), and its API is for non-commercial use.

## Add a site

Put a Python file in the folder `sources` (**Open sources folder** opens it) and start the app again. The site is then
in the list of the lookup. If something is wrong with the file, the log says what.

The app asks the file for a book and gets back a list of values, which it checks. The file is still
ordinary Python code, so only use files you trust.

```python
from lookup import Found, Source


class Example(Source):
    name = "Example"
    hosts = ["https://example.com"]     # the app does not ask any other place

    def search(self, way, region, web):
        books = web.json("https://example.com/search", q=way.text) or []
        return [Found(key=book["id"], cover=book["image"], minutes=book["minutes"],
                      values={"title": book["title"], "author": book["author"],
                              "PUBLISHER": "Example"}) for book in books]


source = Example()
```

Put `; ` between several genres, such as `"GENRE": "Fantasy; Epic"`, so that other programs can tell them apart.

Three more lines in the class make updates work: `version`, a whole number that goes up with every change,
`update_url`, the `https` address of the newest version of the file, and `needs`, the `INTERFACE` in
[lookup.py](../converter/online/lookup.py) that the file was written for. Write them as plain values, because the app reads them
without running the file. A source can build on another one with `from sources.audnexus import Audnexus`.

`about` is a short sentence and `icon` the `https` address of a small square picture, such as the favicon of the site. Both
are on the card of the source. Write them as plain values too. Without an icon, the card has the first letter.

`gives` has the names of the values that the site can have, and `"cover"` if it has covers. **Look up all books…** then only
offers the site for those. Without it, the site is offered for everything.

A source that needs a key or another setting lists it in `options`, and reads it with `self.option("key")`.

`Source` in [lookup.py](../converter/online/lookup.py) lists what else a site can have, such as details from another page or
chapter names. [yenpress.py](yenpress.py) reads a web page. The app itself sorts the
results, keeps answers for a week, and waits between requests.

