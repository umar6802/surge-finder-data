"""Evening shows at Stockport Plaza, read from the theatre's own what's-on page.

Source: https://stockportplaza.co.uk/whats-on/ (Stockport Plaza Trust). One request a day:
the whole programme is on one page. The site's robots.txt allows reading it and its terms
only cover ticket sales; no licence or attribution is stated, so only bare facts are used
(show name, date, start time).

Limits
- The page gives START times only. Every finish is an estimate (curtain-up plus 2 hours 35,
  the house rule in places.py) and is marked "not published".
- The year is not written beside most dates. It is taken from the month heading above the
  show and must agree with the weekday in the text, otherwise the show is left out.
- Left out on purpose: films and screenings, backstage tours and the building "experience"
  walk, coffee mornings, the small Green Room, anything marked cancelled or postponed (in
  its name, its date or the few lines of description under it), runs written as "X to Y"
  (no time for each day), daytime shows (children's shows are often only an hour, so the
  estimate would be wrong) and days with two evening houses - whether written as one
  listing with two times or as two listings, since the theatre has one stage.
"""
import datetime as D
import html
import re

from . import core, places
from .base import Source, get

URL = "https://stockportplaza.co.uk/whats-on/"
VENUE = "stockport_plaza"
DAYS_AHEAD = 120
MAX_ROWS = 60
EVENING = 17 * 60          # shows starting before 17:00 are left out

_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_WEEKDAYS = {d: i for i, d in enumerate("mon tue wed thu fri sat sun".split())}

# One heading per month ("January 2027"), then one block per show.
_MARK = re.compile(r'<p class="monthName">\s*([A-Za-z]+)\s+(20\d\d)\b|<div class="eventDetails"')
_TITLE = re.compile(r'<p class="title">\s*(?:<a\b[^>]*>)?(.*?)(?:</a>)?\s*</p>', re.S)
_DATE = re.compile(r'<p class="date">(.*?)</p>', re.S)
_CAT = re.compile(r'href="/whats-on/type/([a-z0-9 -]+)"')

# The words a date line may be made of. Anything else ("to", "from", "evenings") means the
# line is not a plain list of days and times, and the show is left out.
_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<W>mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b"
    r"|(?P<Y>20\d\d)\b"
    r"|(?P<T>\d{1,2}(?:[.:]\d\d)?\s?[ap]m)\b"
    r"|(?P<D>\d{1,2})(?:st|nd|rd|th)?\b"
    r"|(?P<M>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t|tember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
    r"|(?P<A>at)\b"
    r"|(?P<J>&|and\b|,)"
    r")\s*", re.I)
# "Tuesday 16th and Wednesday 17th March at 7.30pm", "Monday 26th April at 1.00pm & 7.00pm and Tuesday 27th April at 1.00pm"
_GROUP = r"WDM?Y?(?:JWDM?Y?)*AT(?:JT)*"
_LINE = re.compile(rf"{_GROUP}(?:J{_GROUP})*")

_FILM = re.compile(r"\bfilms?\b|\bon screen\b|\bnt live\b|\bscreening\b|\bcert\.? ?(?:u|pg|12a?|15|18)\b|\bcinema\b", re.I)
_NOT_A_SHOW = re.compile(
    r"\b(?:behind the scenes|backstage|heritage|guided|theatre)\b.{0,20}\btours?\b|\bworkshops?\b|\bmasterclass\b"
    r"|\bclasses\b|\bcoffee morning\b|\bopen day\b|\bplaza experience\b", re.I)
_OFF = re.compile(r"\bcancell?ed\b|\bpostponed\b|\brescheduled\b|\bmoved to\b", re.I)
# The same news in the description under a show ("...has been Cancelled."). Only the two plain
# words are looked for there: a description may fairly say "rescheduled date, tickets stay valid".
_OFF_IN_BLURB = re.compile(r"\bcancell?ed\b|\bpostponed\b", re.I)
# Each show's own text ends at its row of buttons; nothing after that belongs to it.
_BLOCK_END = re.compile(r'<div class="ctaContainer\b')
_SKIP_CATS = {"film", "green-room", "green room"}
# Runs and open-ended times: understood, and left out because no start time is given for each day.
_RUN = re.compile(r"\bto\b|\bfrom\b|\buntil\b|\bvarious\b|\bevenings?\b|\bmatinees?\b|\bdaily\b|\s[-\u2013]\s", re.I)


def _text(fragment):
    """Plain text from a small piece of HTML."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", fragment))).strip()


def _minutes(word):
    """'7.30pm' -> 1170 minutes after midnight, or None."""
    m = re.fullmatch(r"(\d{1,2})(?:[.:](\d\d))?\s?([ap])m", word.lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not 1 <= h <= 12 or mi > 59:
        return None
    return (h % 12 + (12 if m.group(3) == "p" else 0)) * 60 + mi


def _day(weekday, day, month, year, heading):
    """The calendar day meant, as a date, or None unless the weekday agrees.

    With no year in the text, the year is the one in the month heading (or the year either
    side of it, for a show listed under a neighbouring month) whose weekday fits.
    """
    years = [year] if year else [heading[0], heading[0] + 1, heading[0] - 1]
    anchor = D.date(heading[0], heading[1], 15)
    for y in years:
        try:
            d = D.date(y, month, day)
        except ValueError:
            continue
        if d.weekday() == weekday and abs((d - anchor).days) <= 62:
            return d
    return None


def _performances(line, heading):
    """[(date, minutes after midnight)] for a date line, or None if the wording is not understood."""
    tokens, pos = [], 0
    while pos < len(line):
        m = _TOKEN.match(line, pos)
        if not m or m.end() == pos:
            return None
        tokens.append((m.lastgroup, m.group(m.lastgroup).lower()))
        pos = m.end()
    if not _LINE.fullmatch("".join(k for k, _ in tokens)):
        return None
    out, days, times, seen_at = [], [], [], False

    def close():
        # A day written without its month ("Tuesday 16th and Wednesday 17th March") takes the next one given.
        month = year = None
        for d in reversed(days):
            month, year = d.get("M") or month, d.get("Y") or year
            d["M"], d["Y"] = month, year
        for d in days:
            if not d["M"]:
                return False
            when = _day(_WEEKDAYS[d["W"][:3]], int(d["D"]), _MONTHS[d["M"][:3]], int(d["Y"]) if d["Y"] else None, heading)
            if when is None:
                return False
            for t in times:
                mins = _minutes(t)
                if mins is None:
                    return False
                out.append((when, mins))
        return True

    for kind, word in tokens:
        if kind == "W":
            if seen_at:                      # a new set of days begins
                if not close():
                    return None
                days, times, seen_at = [], [], False
            days.append({"W": word})
        elif kind in ("D", "M", "Y"):
            days[-1][kind] = word
        elif kind == "A":
            seen_at = True
        elif kind == "T":
            times.append(word)
    if not close():
        return None
    return out


def _tidy(title):
    """The show's name without the promoter in front or the age warning behind."""
    t = re.sub(r"\s*\(\s*adults? only\s*\)?\s*$", "", title, flags=re.I)
    t = re.sub(r"^.{3,70}?\bpresents?\s*[:\-\u2013]\s+", "", t, flags=re.I)
    t = re.sub(r"^(?=.{0,70}?\b(?:live nation|productions?|entertainments?|promotions?)\b).{3,70}?\bpresents?\s+", "", t, flags=re.I)
    return t.strip()


def _hm(mins):
    return "%02d:%02d" % (mins // 60, mins % 60)


class StockportPlaza(Source):
    id = "stockport_plaza"
    label = "Stockport Plaza shows"
    group = "daily"
    sample_file = "stockport_plaza.html"

    def fetch(self, env):
        return get(URL)

    def parse(self, raw, now):
        if not isinstance(raw, (bytes, bytearray)):
            raise core.Bad("Stockport Plaza: reply is not a page")
        page = bytes(raw).decode("utf-8", "replace")
        marks = list(_MARK.finditer(page))
        blocks = [m for m in marks if m.group(1) is None]
        if "<html" not in page.lower() or len(blocks) < 10 or len(marks) == len(blocks):
            raise core.Bad("Stockport Plaza: this is not the what's-on page (too few shows or no month headings)")

        today = core.uk(now).date()
        last = today + D.timedelta(days=DAYS_AHEAD)
        heading, understood, odd = None, 0, []
        shows = {}          # (name, day) -> [start minutes, show type]
        for i, m in enumerate(marks):
            if m.group(1) is not None:
                month = _MONTHS.get(m.group(1)[:3].lower())
                heading = (int(m.group(2)), month) if month else None
                continue
            block = page[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(page)]
            end = _BLOCK_END.search(block)
            if end:                          # so the last show of a month never takes in the footer
                block = block[:end.start()]
            t, d = _TITLE.search(block), _DATE.search(block)
            title, line = _text(t.group(1)) if t else "", _text(d.group(1)) if d else ""
            if not title or not line or heading is None:
                continue
            perfs = _performances(line, heading)
            if perfs is None:
                if _RUN.search(line):
                    understood += 1          # a run with no time for each day: left out on purpose
                elif len(odd) < 3:
                    odd.append(core.clean(f"{title}: {line}", 90))
                continue
            understood += 1
            cats = {c.strip() for c in _CAT.findall(block)}
            if cats & _SKIP_CATS or _FILM.search(title) or _NOT_A_SHOW.search(title) or _OFF.search(title + " " + line):
                continue
            if _OFF_IN_BLURB.search(_text(block)):
                continue                     # the name looks normal but the description says it is off
            show = "comedy" if "comedy" in cats and "music" not in cats else "music" if "music" in cats else "theatre"
            name = _tidy(title)
            by_day = {}
            for when, mins in perfs:
                by_day.setdefault(when, set()).add(mins)
            for when, starts in by_day.items():
                evening = sorted(s for s in starts if s >= EVENING)
                if len(evening) != 1 or not today <= when <= last:
                    continue                 # daytime only, or two evening houses: no fair guess at the finish
                shows[(name, when.isoformat())] = (evening[0], show)

        if understood * 2 < len(blocks):
            raise core.Bad("Stockport Plaza: most dates on the page could not be read, the layout may have changed")

        # The theatre has one stage (the Green Room is already left out). Two different listings
        # on the same evening mean an early and a late house, or a mistake on the page: no fair
        # guess at either finish, so both are left out.
        per_day = {}
        for (name, day) in shows:
            per_day[day] = per_day.get(day, 0) + 1

        rows = []
        for (name, day), (start, show) in shows.items():
            if per_day[day] > 1:
                continue
            row = places.found_row(name, VENUE, day, _hm(start), show=show)
            if row:
                rows.append(row)
        rows.sort(key=lambda r: (r[2], r[3], r[0]))
        out = {"FOUND": rows[:MAX_ROWS]}
        if odd:
            out["_notes"] = ["date not understood, left out: " + "; ".join(odd)]
        return out
