"""Concerts in the main hall of The Bridgewater Hall, Manchester, from the venue's own "what's on" page.

Source: https://www.bridgewater-hall.co.uk/whats-on/ (plain web pages, ten events each).
Only the first three pages are read, once a day: that is about the next month, and the
list moves forward by itself as days pass.

Licence: none stated. The site has no robots.txt and its terms only cover ticket sales,
so this is "not forbidden" rather than "permitted". Credit: The Bridgewater Hall.

Limits:
- The page gives a start time only, never a finish, so every finish is an estimate
  (2 hours 15 after the start, the house rule for this hall) and the row is marked as
  not published.
- Films with live orchestra (any name with the words "in concert") are left out: the
  film alone can run longer than the estimate, so there is no fair guess at the finish.
- The page does not say what kind of event each one is. Tours, lunchtime recitals,
  organ sessions, talks, anything before 1.30pm and anything in another room or building
  are left out by their wording, time and location. Pop concerts with support acts are
  left out too, because the estimate would be about an hour early for them.
- The list is cut off at the end of the third page, which can fall in the middle of a
  day. Events on that last day are left out until the whole day is on the pages read.
- If the page layout changes, this source fails and its last good rows stay until they
  run out.
"""
import datetime as D
import os
import re
from html.parser import HTMLParser

from . import core, places
from .base import HERE, Source, get

URL = "https://www.bridgewater-hall.co.uk/whats-on/"
PAGES = 3   # never more: three polite requests a day

DAYS_AHEAD = 120
MAX_ROWS = 60
EARLIEST_START = "13:30"   # before this: tours, lunchtime recitals, schools' and toddlers' concerts
LATEST_START = "21:00"     # nothing in the main hall normally starts this late

_CALLED_OFF = re.compile(r"cancel|postpon|reschedul|called off|moved to", re.I)
# Small events that are not a hall full of people leaving together.
_SMALL = re.compile(
    r"\btours?\b.*\b(?:building|organ|backstage|guided)\b|\b(?:building|organ|backstage|guided)\b.*\btours?\b"
    r"|\bplay the organ\b|\bmidday music\b|\blunchtime\b|\bbe hear now\b|\bmusic makers\b"
    r"|\bworkshops?\b|\bmasterclass(?:es)?\b|\bopen rehearsals?\b|\btalks?\b|\bin conversation\b|\blectures?\b"
    r"|\bopen day\b|\bfoyer\b|\bsessions?\b|\bclass(?:es)?\b|\bgraduations?\b",
    re.I)
_SUPPORT = re.compile(r"\bsupport\b|\bspecial guests?\b", re.I)
_FILM_NIGHT = re.compile(r"\bin\s+concert\b", re.I)   # "How to Train Your Dragon 2 in Concert"

_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
           "october", "november", "december")
# "Thursday 31 December 2026 8.00pm"
_WHEN = re.compile(r"^([a-z]+) (\d{1,2}) ([a-z]+) (\d{4}),? (?:at )?(\d{1,2})(?:[.:](\d{2}))? ?([ap])\.?m\.?$", re.I)
_PAGE_LINK = re.compile(rb"/whats-on/page/(\d{1,3})/")
_PAGE_LINK_TEXT = re.compile(r"/whats-on/page/(\d{1,3})/")


def when(text):
    """'Thursday 31 December 2026 8.00pm' -> ('2026-12-31', '20:00'), or None.

    The page shows UK clock time and data.json wants UK clock time, so nothing is converted.
    The weekday must match the date, which catches typing slips on the page.
    """
    m = _WHEN.match(re.sub(r"\s+", " ", text).strip())
    if not m:
        return None
    wd, d, mon, y, h, mi, half = m.groups()
    if wd.lower() not in _DAYS or mon.lower() not in _MONTHS:
        return None
    h, mi = int(h), int(mi or 0)
    if not (1 <= h <= 12 and mi < 60):
        return None
    h = h % 12 + (12 if half.lower() == "p" else 0)
    try:
        date = D.date(int(y), _MONTHS.index(mon.lower()) + 1, int(d))
    except ValueError:
        return None
    if date.weekday() != _DAYS.index(wd.lower()):
        return None
    return date.isoformat(), "%02d:%02d" % (h, mi)


class _Listing(HTMLParser):
    """Collects the text of each event block on a what's-on page."""
    FIELDS = {"c-event-item__heading": "name", "c-event-item__subheading": "sub",
              "c-event-item__datetime": "when", "c-event-item__location": "where",
              "c-event-item__cta": "buttons"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.field = self.tag = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        classes = (dict(attrs).get("class") or "").split()
        if tag == "div" and "c-event-item" in classes:
            self.items.append({"name": "", "sub": "", "when": "", "where": "", "buttons": ""})
            self.field = None
            return
        if self.field:
            if tag == self.tag:
                self.depth += 1
            return
        for c in classes:
            if c in self.FIELDS and self.items:
                self.field, self.tag, self.depth = self.FIELDS[c], tag, 1

    def handle_endtag(self, tag):
        if self.field and tag == self.tag:
            self.depth -= 1
            if self.depth == 0:
                self.field = None

    def handle_data(self, data):
        if self.field:
            self.items[-1][self.field] += data + " "


def read_page(page):
    """The event blocks on one page, as dicts of plain text. Raises Bad if it is not a what's-on page."""
    text = page.decode("utf-8", "replace") if isinstance(page, (bytes, bytearray)) else page
    if not isinstance(text, str) or "c-event-listings" not in text:
        raise core.Bad("Bridgewater Hall: this is not the what's-on page")
    if "</html>" not in text[text.index("c-event-listings"):].lower():
        raise core.Bad("Bridgewater Hall: the page is cut short")   # half a page would drop real events
    p = _Listing()
    p.feed(text)
    p.close()
    return [{k: re.sub(r"\s+", " ", v).strip() for k, v in it.items()} for it in p.items]


def last_page_linked(page):
    """The highest page number a page links to (1 if it links to none)."""
    text = page.decode("utf-8", "replace") if isinstance(page, (bytes, bytearray)) else page
    return max([int(n) for n in _PAGE_LINK_TEXT.findall(text if isinstance(text, str) else "")] or [1])


class BridgewaterHall(Source):
    id = "bridgewater_hall"
    label = "Bridgewater Hall concerts"
    group = "daily"
    sample_file = "bridgewater_hall_1.html"   # pages 2 and 3 sit beside it

    def fetch(self, env):
        pages = {"1": get(URL)}
        # Only ask for pages the first page says exist.
        last = max([int(n) for n in _PAGE_LINK.findall(pages["1"])] or [1])
        for n in range(2, min(PAGES, last) + 1):
            pages[str(n)] = get(f"{URL}page/{n}/")
        return pages

    def sample(self):
        out = {}
        for n in range(1, PAGES + 1):
            with open(os.path.join(HERE, "samples", f"bridgewater_hall_{n}.html"), "rb") as f:
                out[str(n)] = f.read()
        return out

    def parse(self, raw, now):
        if isinstance(raw, (bytes, bytearray)):
            raw = {"1": raw}
        if not isinstance(raw, dict) or "1" not in raw:
            raise core.Bad("Bridgewater Hall: the first page is missing")
        if not all(isinstance(k, str) and k.isdigit() for k in raw):
            raise core.Bad("Bridgewater Hall: pages must be numbered")
        items = []
        for n in sorted(raw, key=int):
            found = read_page(raw[n])
            if not found:
                raise core.Bad(f"Bridgewater Hall: no events on page {n}")   # the hall always has months listed
            items += found
        # Are there more pages than were read? Then the list stops part-way, perhaps mid-day.
        cut_off = max(last_page_linked(p) for p in raw.values()) > max(int(k) for k in raw)

        events, odd = [], 0
        for it in items:
            t = when(it["when"])
            name = core.clean(it["name"], 100)
            if not t or not name:
                odd += 1
                continue
            events.append({"name": name, "day": t[0], "start": t[1], "sub": it["sub"],
                           "main_hall": core.norm(it["where"]) == "bridgewater hall",
                           "off": bool(_CALLED_OFF.search(" ".join((it["name"], it["sub"], it["buttons"])))),
                           "small": bool(_SMALL.search(it["name"] + " | " + it["sub"]))})
        if odd * 2 > len(items):
            raise core.Bad("Bridgewater Hall: most events could not be read")

        today = core.uk(now).date()
        events.sort(key=lambda x: (x["day"], x["start"], x["name"]))
        # The last day on a cut-off list may have later events on the next page, so the
        # checks below (a second event the same day) cannot be trusted for it yet.
        unfinished_day = events[-1]["day"] if cut_off and events else None
        starts = {}   # every start time in the main hall on each day
        for x in events:
            if x["main_hall"] and not x["off"]:
                starts.setdefault(x["day"], []).append(x["start"])

        rows, seen = [], set()
        for x in events:
            day, start = x["day"], x["start"]
            if not x["main_hall"] or x["off"] or x["small"] or day == unfinished_day:
                continue
            if not core.day_in(day, today, 0, DAYS_AHEAD) or not (EARLIEST_START <= start < LATEST_START):
                continue
            if _SUPPORT.search(x["sub"]):
                continue   # a pop concert with support acts runs well past the hall's usual length
            if _FILM_NIGHT.search(x["name"]):
                continue   # a film with live orchestra lasts as long as the film, which the page does not give
            # The page does not say what kind of show it is, and the house rule for this hall is
            # the same for every kind (start plus 2 hours 15), so all are sent as "classical".
            row = places.found_row(x["name"], "bridgewater_hall", day, start, show="classical")
            if not row or row[3] <= start:
                continue
            # Another event in the hall before this one's estimated finish means the estimate is wrong.
            if any(start < other <= row[3] for other in starts[day]):
                continue
            if (day, start) in seen:
                continue   # the same event shown on two pages, or listed twice
            seen.add((day, start))
            rows.append(row)
        rows.sort(key=lambda r: (r[2], r[3], r[0]))
        return {"FOUND": rows[:MAX_ROWS]}
