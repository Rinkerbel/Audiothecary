"""python replay.py REPO DATA_FOLDER RESULT: how much work the books were that were listened to, from what was kept. Only reads."""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from converter.audio import listening, speech
from converter.audio.engine import find_tools, read_book
from converter.books import kept_heard, kept_pauses
data, tools, found = Path(sys.argv[2]), find_tools(), []
kept_pauses.folder, kept_heard.folder = data / "pauses", data / "heard"
for number, file in enumerate(sorted((data / "heard").glob("*.json"))):
    kept, one = json.loads(file.read_text(encoding="utf-8")), {"book": number}
    found.append(one)
    try:
        one["hours"] = round(kept["duration"] / 3600, 3)
        one["heard"] = {name: {str(length): sum(spot[2] == length for spot, *_ in pieces) for length in sorted({spot[2] for spot, *_ in pieces})}
                        for name, pieces in kept["heard"].items()}
        book = read_book(Path(kept["book"]), tools)
        pauses = kept_pauses.load(book)
        one["files"], one["chapters"] = len(getattr(book, "sources", None) or [1]), len(book.chapters)
        memory = {}
        kept_heard.load(book, memory)
        one["loaded"] = bool(memory)
        if not pauses:
            continue
        one["pauses"] = {str(least): sum(pause.length >= least for pause in pauses) for least in (0.6, 0.9, 1.2, 1.5, 2, 2.5, 3, 4)}
        one["first_spots"], one["runs"] = len(listening.first_spots(pauses, book.duration)), {}
        language = memory.get("language") or ""
        for name, pieces in memory.items():
            if name in ("voiceless", "language"):
                continue
            steps = []
            seen = set()
            def hear(spots, progress):
                new = [spot for spot in spots if spot not in seen]
                seen.update(new)
                steps.append([step[0][:32], sum(spot in pieces for spot in new), sum(spot not in pieces for spot in new),
                              round(sum(spot.length for spot in new) / max(1, len(new)), 1)])
                return [pieces.get(spot, speech.Heard("")) for spot in spots]
            step = [""]
            def tell(text, share):
                step[0] = text
            thorough = listening.Thorough(None, lambda progress: memory.get("voiceless"))
            result = listening.find(pauses, book.duration, hear, tell, thorough=thorough, language=language or "en")
            one["runs"][name] = {"steps": steps, "chapters": len(result.chapters)}
    except Exception as error:
        one["wrong"] = f"{type(error).__name__}"
Path(sys.argv[3]).write_text(json.dumps(found, separators=(",", ":")))
print(len(found), "books")
