"""Evening shows at King George's Hall, Blackburn, read from the venue's own what's-on page.

Source: https://bwdvenues.com/whats-on/ (Blackburn with Darwen Borough Council venues).
Normally one request a day; a second or third page is read only if the first page stops
short of the next 120 days. robots.txt blocks nothing and no website terms are published;
no licence or attribution is stated, so only bare facts are used (show name, date, time).

Limits
- The page gives a START or DOORS time only. Every finish is an estimate and is marked "not
  published". A "Start" time is treated as curtain-up: comedy plus 2 hours 30, everything else
  plus 2 hours 35. A "Doors" time is treated as a standing gig and gets the gig rule in
  places.py (about 22:45).
- Only King George's Hall is used: not Darwen Library Theatre, Derwent Hall or Blackburn
  Museum. The page does not say which room of the hall a show is in.
- The date text is typed by hand. A show is used only if its weekday, date and the month the
  page files it under all agree.
- Left out on purpose: club nights (they finish in the small hours at no stated time),
  community sessions, films, tours, workshops and classes, anything marked cancelled or
  postponed (in the name, the date or the corner badge the page puts on a show; a "Sold
  Out" badge is fine), runs written as "X - Y" or "Various Times", daytime shows, days with
  two evening houses, and music or comedy billed to start before 7pm (a long bill of several
  acts, or an early house: no fair guess at the finish).
- When the page lists two different events at the hall on one evening, of any kind, every
  event of that evening is left out: the crowd could be in either room and may leave together.
  A run written as "X - Y" is not counted for this, because its days are not read.
"""
import datetime as D
import html
import re
import time

from . import core, places
from .base import Source, get

URL = "https://bwdvenues.com/whats-on/"
VENUE = "king_georges_hall"
DAYS_AHEAD = 120
MAX_ROWS = 60
MAX_PAGES = 3
EVENING = 17 * 60          # shows starting before 17:00 are left out
EARLY = 19 * 60            # a music "start" or any comedy before 19:00: no fair guess at the finish

_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_WEEKDAYS = {d: i for i, d in enumerate("mon tue wed thu fri sat sun".split())}

_TILE = re.compile(r'<div class="tile\b[^"]*"([^>]*)>')
_ATTR = re.compile(r'\bdata-(venue|month|cats)="([^"]*)"')
_TITLE = re.compile(r'<h4 class="tile-title[^"]*">\s*<a\b[^>]*>(.*?)</a>', re.S)
_DATE = re.compile(r'<div class="date">(.*?)</div>', re.S)
_PLACE = re.compile(r'<div class="venue">(.*?)</div>', re.S)
# Every show ends with its "Book Now" button; nothing after that belongs to it.
_TILE_END = re.compile(r'<div class="buttons\b')

# The words the date half may be made of: "Fri 22 Jan 2027", "Fri 19th & Sat 20th March 2027".
_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<W>mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b"
    r"|(?P<Y>20\d\d)\b"
    r"|(?P<D>\d{1,2})(?:st|nd|rd|th)?\b"
    r"|(?P<M>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t|tember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b"
    r"|(?P<J>&|and\b|,)"
    r")\s*", re.I)
_DAYS = re.compile(r"WDM?Y?(?:JWDM?Y?)*")
_ONE_TIME = r"\d{1,2}(?:[.:]\d\d)? ?[ap]m"
# "7:30pm Start", "7:00pm Doors", "3pm & 7:30pm Start", "7:30pm"
_TIMES = re.compile(rf"({_ONE_TIME}(?:\s*(?:&|and|,)\s*{_ONE_TIME})*)(?:\s+(start|starts|doors))?", re.I)
# Runs and open-ended times: understood, and left out because no start time is given for each day.
_RUN = re.compile(r"\s[-\u2013]\s|\bto\b|\bvarious\b|\buntil\b|\bfrom\b|\bdaily\b|\btbc\b", re.I)

_FILM = re.compile(r"\bfilms?\b|\bon screen\b|\bnt live\b|\bscreening\b|\bcert\.? ?(?:u|pg|12a?|15|18)\b|\bcinema\b", re.I)
_NOT_A_SHOW = re.compile(
    r"\b(?:behind the scenes|backstage|heritage|guided|ghost|venue)\b.{0,20}\btours?\b|\bworkshops?\b|\bmasterclass\b"
    r"|\bclasses\b|\bcoffee morning\b|\bopen day\b|\bclub night\b", re.I)
_OFF = re.compile(r"\bcancell?ed\b|\bpostponed\b|\brescheduled\b|\bmoved to\b", re.I)
_SKIP_CATS = {"club-nights", "community", "film", "films", "cinema", "workshops", "workshop", "classes",
              "exhibitions", "exhibition", "tours"}


def _text(fragment):
    """Plain text from a small piece of HTML."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", fragment))).strip()


def _minutes(word):
    """'7:30pm' -> 1170 minutes after midnight, or None."""
    m = re.fullmatch(r"(\d{1,2})(?:[.:](\d\d))? ?([ap])m", word.lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not 1 <= h <= 12 or mi > 59:
        return None
    return (h % 12 + (12 if m.group(3) == "p" else 0)) * 60 + mi


def _days(text):
    """The dates in the first half of the line, or None unless every weekday agrees with its date."""
    tokens, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            return None
        tokens.append((m.lastgroup, m.group(m.lastgroup).lower()))
        pos = m.end()
    if not tokens or not _DAYS.fullmatch("".join(k for k, _ in tokens)):
        return None
    days = []
    for kind, word in tokens:
        if kind == "W":
            days.append({"W": word})
        elif kind in ("D", "M", "Y"):
            days[-1][kind] = word
    # "Fri 19th & Sat 20th March 2027": the earlier day takes the month and year that follow.
    month = year = None
    for d in reversed(days):
        month, year = d.get("M") or month, d.get("Y") or year
        d["M"], d["Y"] = month, year
    out = []
    for d in days:
        if not d["M"] or not d["Y"]:
            return None
        try:
            when = D.date(int(d["Y"]), _MONTHS[d["M"][:3]], int(d["D"]))
        except ValueError:
            return None
        if when.weekday() != _WEEKDAYS[d["W"][:3]]:
            return None
        out.append(when)
    return out


def _performances(line, month_tag):
    """(dates, start minutes, "start" or "doors") for a date line.

    Returns () for a run that is left out on purpose and None when the wording is not understood.
    month_tag is the page's own data-month value (YYYYMM), which the first date must match.
    """
    halves = [h.strip() for h in line.split("/")]
    if len(halves) != 2:
        return () if _RUN.search(line) else None
    days, t = _days(halves[0]), _TIMES.fullmatch(halves[1])
    if days is None or t is None:
        return () if _RUN.search(line) else None
    if days[0].strftime("%Y%m") != month_tag:
        return None
    starts = [_minutes(x.strip()) for x in re.split(r"&|and|,", t.group(1), flags=re.I)]
    if None in starts:
        return None
    return days, sorted(set(starts)), "doors" if (t.group(2) or "").lower() == "doors" else "start"


def _hm(mins):
    return "%02d:%02d" % (mins // 60, mins % 60)


def _pages(raw):
    """The reply as a list of page texts, first page first."""
    if isinstance(raw, (bytes, bytearray)):
        raw = {"1": raw}
    if not isinstance(raw, dict) or not raw or not all(isinstance(v, (bytes, bytearray)) for v in raw.values()):
        raise core.Bad("King George's Hall: reply is not a page")
    return [bytes(raw[k]).decode("utf-8", "replace") for k in sorted(raw)]


class KingGeorgesHall(Source):
    id = "king_georges_hall"
    label = "King George's Hall shows"
    group = "daily"
    sample_file = "king_georges_hall.html"

    def fetch(self, env):
        # The first page normally reaches more than a year ahead. Read on only if it stops short.
        limit = (core.uk(core.utcnow()).date() + D.timedelta(days=DAYS_AHEAD)).strftime("%Y%m")
        pages = {}
        for n in range(1, MAX_PAGES + 1):
            body = get(URL if n == 1 else f"{URL}page/{n}/")
            pages[str(n)] = body
            text = body.decode("utf-8", "replace")
            months = re.findall(r'data-month="(\d{6})"', text)
            if f"/whats-on/page/{n + 1}/" not in text or not months or max(months) > limit:
                break
            time.sleep(1)
        return pages

    def sample(self):
        return {"1": super().sample()}

    def parse(self, raw, now):
        tiles = []          # (attributes, html of the tile)
        for n, page in enumerate(_pages(raw)):
            marks = list(_TILE.finditer(page))
            # The first page always holds dozens of shows. A later page may hold only a few.
            if "<html" not in page.lower() or len(marks) < (5 if n == 0 else 1):
                raise core.Bad("King George's Hall: this is not the what's-on page (too few shows)")
            for i, m in enumerate(marks):
                attrs = dict(_ATTR.findall(m.group(1)))
                body = page[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(page)]
                end = _TILE_END.search(body)
                # Stop at the show's own button, so the last show never takes in the page footer.
                tiles.append((attrs, body[:end.start()] if end else body))
        if not any(a.get("venue") == "king-georges-hall" for a, _ in tiles):
            raise core.Bad("King George's Hall: no shows for the hall on the page, the layout may have changed")

        today = core.uk(now).date()
        last_day = today + D.timedelta(days=DAYS_AHEAD)
        understood, odd = 0, []
        shows = {}          # (name, day) -> (start minutes, show type)
        evenings = {}       # day -> every different evening listing at the hall, of any kind
        for attrs, body in tiles:
            t, d, p = _TITLE.search(body), _DATE.search(body), _PLACE.search(body)
            title, line = _text(t.group(1)) if t else "", _text(d.group(1)) if d else ""
            if not title or not line:
                continue
            perfs = _performances(line, attrs.get("month", ""))
            if perfs is None:
                if len(odd) < 3 and attrs.get("venue") == "king-georges-hall":
                    odd.append(core.clean(f"{title}: {line}", 90))
                continue
            understood += 1
            if not perfs:
                continue
            place = core.norm(_text(p.group(1))) if p else ""
            if attrs.get("venue") != "king-georges-hall" or "king george" not in place:
                continue                     # Darwen Library Theatre, Derwent Hall, Blackburn Museum
            # "Cancelled" is normally a corner badge (<div class="badge">), not part of the name,
            # so look at every word the page shows for this show: name, subtitle, date, badge.
            if _OFF.search(_text(body)):
                continue
            days, starts, kind = perfs
            evening = [s for s in starts if s >= EVENING]
            if evening:
                # Counted before anything is left out by kind: a club night fills the building too.
                # A set, so the same show repeated on a second page is still one listing.
                for when in days:
                    evenings.setdefault(when.isoformat(), set()).add((title, tuple(evening)))
            cats = set(attrs.get("cats", "").split())
            if cats & _SKIP_CATS or _FILM.search(title) or _NOT_A_SHOW.search(title):
                continue
            if len(evening) != 1:
                continue                     # daytime only, or two evening houses: no fair guess at the finish
            if evening[0] < EARLY and ("comedy" in cats or ("music" in cats and kind == "start")):
                continue
            show = "comedy" if "comedy" in cats else "music" if kind == "doors" else "theatre"
            for when in days:
                if today <= when <= last_day:
                    shows[(title, when.isoformat())] = (evening[0], show)

        if understood * 2 < len(tiles):
            raise core.Bad("King George's Hall: most dates on the page could not be read, the layout may have changed")

        rows = []
        for (name, day), (start, show) in shows.items():
            if len(evenings[day]) > 1:
                continue                     # two events at the hall that evening: the page does not say which room
            row = places.found_row(name, VENUE, day, _hm(start), show=show)
            if row:
                rows.append(row)
        rows.sort(key=lambda r: (r[2], r[3], r[0]))
        out = {"FOUND": rows[:MAX_ROWS]}
        if odd:
            out["_notes"] = ["date not understood, left out: " + "; ".join(odd)]
        return out
