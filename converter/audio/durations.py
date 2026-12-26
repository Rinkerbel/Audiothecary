"""How the app writes lengths of time. Everything that says how long something is, takes or still needs asks here, so hours
are hours everywhere. A place in a book is written as on a clock instead, such as 1:02:33. No window code."""


def minutes(count):
    """Such as "25 min", "2 h" or "1 h 25 min", for a whole number of minutes."""
    if count < 60:
        return f"{count} min"
    return f"{count // 60} h" + (f" {count % 60} min" if count % 60 else "")


def length(seconds, exact=600):
    """Such as "45 s", "1 min 26 s" or "1 h 26 min". From exact seconds on, it is without the seconds."""
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds} s"
    if seconds < exact:
        rest = seconds % 60
        return minutes(seconds // 60) + (f" {rest} s" if rest else "")
    return minutes(round(seconds / 60))
