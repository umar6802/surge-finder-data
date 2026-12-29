"""Evening shows at Parr Hall, Warrington, read from the hall's own what's-on page.

Source: https://parrhall.culturewarrington.org/whats-on/ (Culture Warrington). One request a
day: every show is on the first page (page 2 repeats it). robots.txt allows reading it and
the site terms ask only for lawful use; no licence or attribution is stated, so only bare
facts are used (show name, date, start time).

Limits
- The page gives START times only. Every finish is an estimate and is marked "not published":
  comedy is start plus 2 hours 30, everything else start plus 2 hours 35 (the house rules in
  places.py for a seated show with a curtain-up time, which is what the hall mostly stages).
- Only shows in Parr Hall itself are used, not the Pyramid rooms or Victoria Park.
- A run is written as "first day - last day, times". With one time, the first and last days
  are certain and are used; the days in between are not listed, so they are left out. With
  several times across several days (the pantomime) nothing is certain and the run is left out.
- Left out on purpose: films, tours, workshops and classes, anything marked cancelled or
  postponed (anywhere in its box on the page: name, price line, date or button), daytime
  shows (children's shows are often only an hour), days with two evening houses - whether
  written as one listing with two times or as two listings, since the hall has one stage -
  and music starting before 7pm (a long bill of several acts) or at 9pm or later (a club
  night): no fair guess at the finish.
"""
import datetime as D
import html
import re

from . import core, places
from .base import Source, get

URL = "https://parrhall.culturewarrington.org/whats-on/"
VENUE = "parr_hall"
DAYS_AHEAD = 120
MAX_ROWS = 60
EVENING = 17 * 60          # shows starting before 17:00 are left out
LATE = 21 * 60             # music starting this late is a club night
EARLY_MUSIC = 19 * 60      # music starting before 19:00 means several acts: no fair guess at the finish
LONGEST_RUN = 7            # days; anything longer is not a show run we can describe

_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_WEEKDAYS = {d: i for i, d in enumerate("mon tue wed thu fri sat sun".split())}

_ARTICLE = re.compile(r'<article\b[^>]*\bclass="([^"]*\bevent_post_type\b[^"]*)"[^>]*>(.*?)</article>', re.S)
_TITLE = re.compile(r'<h2 class="eventTitle[^"]*">(.*?)</h2>', re.S)
_WHEN = re.compile(r"<h3\b[^>]*>(.*?)</h3>", re.S)

_ONE_DAY = r"(mon|tue|wed|thu|fri|sat|sun)[a-z]* (\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (20\d\d)"
_ONE_TIME = r"\d{1,2}(?::\d\d)? ?[ap]m"
# "Thu 14 Jan 2027, 7:30PM"  or  "Thu 01 Apr 2027 - Fri 02 Apr 2027, 7:30PM"
_LINE = re.compile(rf"{_ONE_DAY}(?: - {_ONE_DAY})?, ({_ONE_TIME}(?: - {_ONE_TIME})*)", re.I)

_FILM = re.compile(r"\bfilms?\b|\bon screen\b|\bnt live\b|\bscreening\b|\bcert\.? ?(?:u|pg|12a?|15|18)\b|\bcinema\b", re.I)
_NOT_A_SHOW = re.compile(
    r"\b(?:behind the scenes|backstage|heritage|guided|ghost|venue)\b.{0,20}\btours?\b|\bworkshops?\b|\bmasterclass\b"
    r"|\bclasses\b|\bcoffee morning\b|\bopen day\b", re.I)
_OFF = re.compile(r"\bcancell?ed\b|\bpostponed\b|\brescheduled\b|\bmoved to\b", re.I)
_SKIP_TYPES = {"film", "films", "cinema", "workshop", "workshops", "classes", "exhibition", "exhibitions"}


def _text(fragment):
    """Plain text from a small piece of HTML."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", fragment))).strip()


def _minutes(word):
    """'7:30PM' -> 1170 minutes after midnight, or None."""
    m = re.fullmatch(r"(\d{1,2})(?::(\d\d))? ?([ap])m", word.lower())
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not 1 <= h <= 12 or mi > 59:
        return None
    return (h % 12 + (12 if m.group(3) == "p" else 0)) * 60 + mi


def _day(weekday, day, month, year):
    """A date, or None unless it exists and falls on the weekday the page names."""
    try:
        d = D.date(int(year), _MONTHS[month.lower()], int(day))
    except ValueError:
        return None
    return d if d.weekday() == _WEEKDAYS[weekday.lower()] else None


def _performances(line):
    """What a date line says for certain.

    Returns a list of (date, [start minutes]) - empty when the line is a run we cannot pin
    down - or None when the wording is not understood at all.
    """
    m = _LINE.fullmatch(line)
    if not m:
        return None
    first = _day(*m.group(1, 2, 3, 4))
    last = _day(*m.group(5, 6, 7, 8)) if m.group(5) else first
    times = [_minutes(t) for t in m.group(9).split(" - ")]
    if first is None or last is None or None in times or last < first:
        return None
    times = sorted(set(times))
    if first == last:
        return [(first, times)]
    if len(times) == 1 and (last - first).days < LONGEST_RUN:
        return [(first, times), (last, times)]
    return []


def _tidy(title):
    """The show's name without a promoter in front or an age warning behind."""
    t = re.sub(r"\s*\(\s*adults? only\s*\)?\s*$", "", title, flags=re.I)
    t = re.sub(r"^.{3,70}?\bpresents?\s*[:\-\u2013]\s+", "", t, flags=re.I)
    return t.strip()


def _hm(mins):
    return "%02d:%02d" % (mins // 60, mins % 60)


class ParrHall(Source):
    id = "parr_hall"
    label = "Parr Hall shows"
    group = "daily"
    sample_file = "parr_hall.html"

    def fetch(self, env):
        return get(URL)

    def parse(self, raw, now):
        if not isinstance(raw, (bytes, bytearray)):
            raise core.Bad("Parr Hall: reply is not a page")
        page = bytes(raw).decode("utf-8", "replace")
        articles = _ARTICLE.findall(page)
        if "<html" not in page.lower() or len(articles) < 5:
            raise core.Bad("Parr Hall: this is not the what's-on page (too few shows)")

        today = core.uk(now).date()
        last_day = today + D.timedelta(days=DAYS_AHEAD)
        understood, odd = 0, []
        shows = {}          # (name, day) -> (start minutes, show type)
        for classes, body in articles:
            t = _TITLE.search(body)
            title = _text(t.group(1)) if t else ""
            # The date is in an <h3>; a show elsewhere has a second <h3> saying "At Victoria Park".
            lines = [_text(w) for w in _WHEN.findall(body)]
            line = next((x for x in lines if _performances(x) is not None), lines[-1] if lines else "")
            if not title or not line:
                continue
            perfs = _performances(line)
            if perfs is None:
                if len(odd) < 3:
                    odd.append(core.clean(f"{title}: {line}", 90))
                continue
            understood += 1
            classes = classes.split()
            if "event_cat_venue-parr-hall" not in classes:
                continue                     # Pyramid, Victoria Park and anywhere else
            types = {c[len("event_cat_type-"):] for c in classes if c.startswith("event_cat_type-")}
            if types & _SKIP_TYPES or _FILM.search(title) or _NOT_A_SHOW.search(title):
                continue
            # A show's box holds only its name, price line, date and button. "Cancelled" in any of them counts.
            if _OFF.search(_text(body)):
                continue
            show = "comedy" if "comedy" in types else "theatre"
            name = _tidy(title)
            for when, starts in perfs:
                evening = [s for s in starts if s >= EVENING]
                if len(evening) != 1 or not today <= when <= last_day:
                    continue                 # daytime only, or two evening houses: no fair guess at the finish
                if "music" in types and not EARLY_MUSIC <= evening[0] < LATE:
                    continue
                shows[(name, when.isoformat())] = (evening[0], show)

        if understood * 2 < len(articles):
            raise core.Bad("Parr Hall: most dates on the page could not be read, the layout may have changed")

        # The hall has one stage. Two different listings on the same evening mean an early and a
        # late house (or a mistake on the page): no fair guess at either finish, so both are left out.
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
