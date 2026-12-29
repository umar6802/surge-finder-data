"""Warehouse Project nights at Depot Mayfield (the 10,000-capacity club beside Piccadilly).

Source: the promoter's own calendar page, https://thewarehouseproject.com/calendar/
(credit: The Warehouse Project). The site states no licence or terms for reuse; its
robots.txt blocks nothing. We read the one page once a day and keep only the name of
the night, its date and the printed start and finish times.

What it gives: one FOUND row for each coming night that PRINTS a finish time, e.g.
"21:00 - 04:00". The date in the row is the date the night starts, even when it ends at
04:00 the next morning.

Limits, and what is left out on purpose:
- a night with no finish time on the page (nothing is guessed);
- a night somewhere other than Depot Mayfield;
- a date we cannot pin to a year. The page prints "Thursday 31 December" with no year,
  so the year comes from the month heading on the page ("december-2026") and must agree
  with the printed weekday; if it does not, the night is left out;
- anything marked cancelled, postponed or moved. The page has no "cancelled" field, so a
  cancelled night normally just disappears, and its row goes with it;
- the season runs from about September to New Year's Eve. For the rest of the year the
  page has nothing coming up and this source gives no rows, which is normal.
"Concourse only" nights use part of the building, so they get a lower weight.
A row stays for three hours after the printed finish, while the crowd is still leaving
(the daily run is at about 04:40, minutes after a 04:00 or 04:30 finish in winter), and
is then dropped.
If the page layout changes, or the page arrives cut short, parse() raises core.Bad and
the last good rows are kept.
"""
import datetime as D
import re
from html.parser import HTMLParser

from . import core, places
from .base import Source, get

URL = "https://thewarehouseproject.com/calendar/"
VENUE = "depot_mayfield"
MAX_ROWS = 30
MAX_AHEAD = 300            # days: nothing further off than this is believed
CONCOURSE_WEIGHT = 0.4     # the same weight the hand-made rows use for the smaller room
LONGEST = 16 * 60          # minutes: longer than this is not one night
KEEP_AFTER = D.timedelta(hours=3)   # a row stays this long after the finish, while people leave

_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_MONTHS = ("january february march april may june july august september october "
           "november december").split()
_DATE = re.compile(r"(" + "|".join(_DAYS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTHS)
                   + r")(?:\s+(\d{4}))?", re.I)
_SPAN = re.compile(r"(\d{1,2})[:.](\d\d)\s*[\u2014\u2013-]+\s*(\d{1,2})[:.](\d\d)")
_ONE = re.compile(r"(\d{1,2})[:.](\d\d)")
_OFF = re.compile(r"\b(cancell?ed|postponed|rescheduled|moved)\b", re.I)
_LOOKS_LISTED = re.compile(r"event-listing|\d{1,2}[:.]\d\d\s*(?:&#8212;|&mdash;|\u2014|\u2013)\s*\d{1,2}[:.]\d\d")

# The page prints names in capitals. These keep their capitals; the small words go lower case.
_KEEP = frozenset("DJ MC UK USA NYE RNB DNB UKG XXL WHP B2B II III".split())
_SMALL = frozenset("a an and at by for from in of on or to with la le de du el".split())


class _Calendar(HTMLParser):
    """Reads the calendar page and collects every listed night."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []      # open elements, outermost first: (tag, set of classes)
        self.items = []
        self.title = ""      # the page's <title>
        self.heading = None  # (month number, year) from the last month heading
        self.item = None     # the night being read
        self.depth = 0       # how deep the night's <div> sits

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            return
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        if tag == "h2" and "anchor-date" in classes:
            m = re.fullmatch(r"([a-z]+)-(\d{4})", (a.get("id") or "").lower())
            self.heading = (_MONTHS.index(m.group(1)) + 1, int(m.group(2))) if m and m.group(1) in _MONTHS else None
        if tag == "div" and {"calendar-item", "event-listing"} <= classes:
            if self.item is not None:      # the last night was never closed: start afresh
                del self.stack[self.depth:]
            self.item = {"date": "", "name": "", "tags": "", "venue": "", "time": "", "heading": self.heading,
                         "historic": any("historic-event" in c for _, c in self.stack)}
            self.depth = len(self.stack)
            self.items.append(self.item)
        self.stack.append((tag, classes))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        else:
            return      # a stray closing tag
        if self.item is not None and len(self.stack) <= self.depth:
            self.item = None

    def handle_data(self, data):
        if self.item is None:
            if self.stack and self.stack[-1][0] == "title":
                self.title += data
            return
        inside = self.stack[self.depth:]
        has = lambda tag, cls: any(t == tag and cls in c for t, c in inside)
        if has("span", "tp") or has("span", "ts"):
            self.item["tags"] += " " + data      # labels such as "FINAL TICKETS" or "CONCOURSE ONLY"
        elif has("h3", "title"):
            self.item["name"] += data
        elif has("span", "date"):
            self.item["date"] += data
        elif has("span", "venue"):
            self.item["venue"] += data
        elif has("span", "time"):
            self.item["time"] += data


def _tidy_case(name):
    """'THE STREETS - A GRAND DON'T COME FOR FREE' -> 'The Streets - A Grand Don't Come for Free'."""
    out, opening = [], True      # opening: the first word, or the first after a dash, colon or plus
    for word in name.replace("\u2019", "'").split():
        core_word = word.strip(":,.!?()")
        plain = core_word.replace("'", "")
        if not plain.isalpha() or not plain.isupper() or core_word in _KEEP:
            out.append(word)                 # mixed case, digits or symbols: leave as printed
        elif plain.lower() in _SMALL and not opening:
            out.append(word.lower())
        elif len(plain) <= 2 and plain.lower() not in _SMALL:
            out.append(word)                 # short names in capitals stay as printed
        else:
            out.append(word.capitalize())
        opening = word.endswith(":") or not any(c.isalnum() for c in word)
    return " ".join(out)


def _start_day(item, today):
    """The night's start date, or None unless exactly one year fits the printed weekday."""
    m = _DATE.fullmatch(" ".join(item["date"].split()))
    if not m:
        return None
    weekday, dom, month = _DAYS.index(m.group(1).lower()), int(m.group(2)), _MONTHS.index(m.group(3).lower()) + 1
    if m.group(4):
        years = [int(m.group(4))]
    elif item["heading"] and item["heading"][0] == month:
        years = [item["heading"][1]]
    else:
        years = [today.year - 1, today.year, today.year + 1]
    fits = []
    for y in years:
        try:
            d = D.date(y, month, dom)
        except ValueError:
            continue
        if d.weekday() == weekday:
            fits.append(d)
    return fits[0] if len(fits) == 1 else None


def _hm(h, m):
    h, m = int(h), int(m)
    return "%02d:%02d" % (h, m) if h < 24 and m < 60 else None


def _times(text):
    """'21:00 - 04:00' -> ('21:00', '04:00'). ('21:00', None) if no finish is printed. None if unreadable."""
    text = " ".join(text.split())
    if not re.search(r"\d", text):
        return ("", None)                # nothing printed, or words such as "TBC"
    m = _SPAN.fullmatch(text)
    if m:
        start, finish = _hm(m.group(1), m.group(2)), _hm(m.group(3), m.group(4))
        return (start, finish) if start and finish else None
    m = _ONE.fullmatch(text)
    if m and _hm(m.group(1), m.group(2)):
        return (_hm(m.group(1), m.group(2)), None)
    return None


def _end_moment(day, start, finish):
    """When the night ends (aware UTC), or None if the times do not describe one night."""
    s, f = int(start[:2]) * 60 + int(start[3:]), int(finish[:2]) * 60 + int(finish[3:])
    if s < 10 * 60:
        return None                      # a start before 10am: not clear which night is meant
    if f > s:
        return core.from_uk(day.isoformat(), finish)
    if f > 6 * 60 or f + 1440 - s > LONGEST:
        return None                      # past 6am the site would read it as the same day
    return core.from_uk((day + D.timedelta(days=1)).isoformat(), finish)


class WarehouseProject(Source):
    id = "warehouse_project"
    label = "Warehouse Project nights"
    group = "daily"
    sample_file = "warehouse_project.html"

    def fetch(self, env):
        return get(URL)

    def parse(self, raw, now):
        if isinstance(raw, (bytes, bytearray)):
            text = bytes(raw).decode("utf-8", "replace")
        elif isinstance(raw, str):
            text = raw
        else:
            raise core.Bad("Warehouse Project: the reply is not a web page")
        if "<html" not in text[:3000].lower():
            raise core.Bad("Warehouse Project: the reply is not a web page")
        # A page that stops half way would lose the nights at the foot of it, which are the coming ones.
        if "</html>" not in text[-3000:].lower():
            raise core.Bad("Warehouse Project: the page is cut short")
        page = _Calendar()
        page.feed(text)
        page.close()
        if "warehouse project" not in page.title.lower():
            raise core.Bad("Warehouse Project: this is not the calendar page")
        if not page.items:
            if _LOOKS_LISTED.search(text) or "calendar" not in page.title.lower():
                raise core.Bad("Warehouse Project: nights are on the page but could not be read")
            return {"FOUND": [], "_notes": ["the calendar page lists no nights (normal between seasons)"]}

        today = core.uk(now).date()
        odd, notes, nights = 0, [], {}
        for it in page.items:
            name = core.clean(_tidy_case(" ".join(it["name"].split())), 100)
            day = _start_day(it, today)
            times = _times(it["time"])
            if not name or "\ufffd" in name or day is None or times is None:
                odd += 1                 # no name, a name with damaged letters, or no readable date or times
                continue
            start, finish = times
            if not -1 <= (day - today).days <= MAX_AHEAD:
                continue                 # long gone, or too far off to believe
            if it["historic"] and day > today:
                continue                 # the page files it under past nights: the date is in doubt
            if _OFF.search(name + " " + it["tags"]):
                continue
            venue = " ".join(it["venue"].split())
            if places.venue_for(venue) != VENUE or "mayfield" not in venue.lower():
                continue
            if not finish:
                if day >= today:
                    notes.append(f"{name} on {day.isoformat()}: no finish time on the page, so it is left out")
                continue
            ends = _end_moment(day, start, finish)
            if ends is None or ends + KEEP_AFTER <= now:
                continue
            small = "concourse" in (it["tags"] + " " + name + " " + venue).lower()
            row = places.found_row(name, VENUE, day.isoformat(), start, finish=finish,
                                   weight=CONCOURSE_WEIGHT if small else None)
            if row:
                nights.setdefault((day.isoformat(), ends, row[0]), row)
        if odd * 2 > len(page.items):
            raise core.Bad(f"Warehouse Project: {odd} of {len(page.items)} nights could not be read")

        out = {"FOUND": [nights[k] for k in sorted(nights)][:MAX_ROWS]}
        if notes:
            out["_notes"] = sorted(set(notes))[:6]
        return out
