"""Shows at Manchester Central (the exhibition and conference hall by Deansgate).

Source: the venue's own "Upcoming Events" page, https://www.manchestercentral.co.uk/events
(credit: Manchester Central). The page has no stated licence or terms of use; its
robots.txt allows reading /events. We read it once a day, one page and at most three,
and keep only the event name, the days and the closing time.

What it gives: one FOUND row for each day of a show that has a PUBLISHED closing time,
for the next 60 days.

Limits, and what is left out on purpose:
- a closing time of 23:59 is a filler, not a real finish, so that day is left out;
- a show that lists the very same long block (10 hours or more) on three or more days,
  such as snooker listed 13:00 to 23:00 every day, is left out for the same reason;
- any single block of 10 hours or more that runs to 22:00 or later is left out too: it
  is the span of the sessions, not a closing time (this still catches the snooker if
  the page ever lists only the days that are left);
- awards, dinners and similar evenings that the page marks as not open to the public;
- anything marked cancelled or postponed. The page has no "cancelled" field, so a
  cancelled show normally just disappears from the page, and its row goes with it;
- only shows whose organisers chose to be listed are on the page at all.
Conferences and trade-only shows get a lower weight than public shows.
A row stays for three hours after its closing time, while people are still leaving,
and is then dropped.
If the page layout changes, or the page arrives cut short, parse() raises core.Bad and
the last good rows are kept.
"""
import datetime as D
import re
import time
from html.parser import HTMLParser

from . import core, places
from .base import HERE, Source, get

URL = "https://www.manchestercentral.co.uk/events"
VENUE = "manchester_central"
WINDOW_DAYS = 60       # only the next 60 days
MAX_ROWS = 40
MAX_PAGES = 3          # never more than three requests in a run
LONGEST = 14 * 60      # a single day's block longer than this is not a real opening time
BLOCK_DAYS, BLOCK_MINUTES = 3, 10 * 60   # "same long block every day" rule
LATE = "22:00"         # a block of BLOCK_MINUTES or more that runs this late is a span of sessions
TRADE_WEIGHT = 0.35    # conferences and trade-only shows draw a smaller taxi crowd than public ones
KEEP_AFTER = D.timedelta(hours=3)        # a row stays this long after closing, while people leave

_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_MONTHS = ("january february march april may june july august september october "
           "november december").split()
_PRIVATE = re.compile(r"\b(awards?|dinner|gala|ball|banquet|reception|ceremony)\b", re.I)
_OFF = re.compile(r"\b(cancell?ed|postponed|rescheduled)\b", re.I)
_BUSINESS = re.compile(r"\b(conferences?|trade)\b", re.I)     # the page's own categories
_CLOCK = re.compile(r"\b(\d{1,2})[:.](\d\d)\s*([ap])\.?m\b", re.I)
_DATE = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)


class _Page(HTMLParser):
    """Reads one listing page and collects every event teaser on it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []     # open elements, outermost first: (tag, set of classes)
        self.events = []
        self.title = ""     # the page's <title>
        self.ev = None      # the event being read
        self.depth = 0      # how deep the event's <article> sits
        self.clock = None   # the <time> element being read

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            return
        a = dict(attrs)
        classes = set((a.get("class") or "").split())
        about = a.get("about") or ""
        if tag == "article" and about.startswith("/events/") and "node--type-event" in classes:
            self.ev = {"path": about, "name": "", "summary": "", "audience": "", "category": "", "days": []}
            self.depth = len(self.stack)
            self.events.append(self.ev)
        self.stack.append((tag, classes))
        if self.ev is None or not self._inside("field--name-field-smart-dates"):
            return
        if tag == "div" and "field__item" in classes:
            self.ev["days"].append([])      # one group of times for each listed day
        elif tag == "time" and self.ev["days"]:
            self.clock = {"at": a.get("datetime") or "", "text": ""}
            self.ev["days"][-1].append(self.clock)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        else:
            return      # a stray closing tag
        if tag == "time":
            self.clock = None
        if self.ev is not None and len(self.stack) <= self.depth:
            self.ev = self.clock = None

    def _inside(self, name):
        return any(name in classes for _, classes in self.stack[self.depth:])

    def handle_data(self, data):
        if self.ev is None:
            if self.stack and self.stack[-1][0] == "title":
                self.title += data
            return
        if self.clock is not None:
            self.clock["text"] += data
        elif any(tag == "h2" for tag, _ in self.stack[self.depth:]):
            self.ev["name"] += data
        elif self._inside("field--name-field-privacy-status"):
            self.ev["audience"] += data
        elif self._inside("field--name-field-event-categories"):
            self.ev["category"] += " " + data
        elif self._inside("field--name-body"):
            self.ev["summary"] += data


def _read_page(raw):
    """(page title, events) from one page of HTML."""
    if isinstance(raw, (bytes, bytearray)):
        text = bytes(raw).decode("utf-8", "replace")
    elif isinstance(raw, str):
        text = raw
    else:
        raise core.Bad("Manchester Central: the reply is not a web page")
    if "<html" not in text[:3000].lower():
        raise core.Bad("Manchester Central: the reply is not a web page")
    # A page that stops half way would lose shows, or days of a show, without any other sign.
    if "</html>" not in text[-3000:].lower():
        raise core.Bad("Manchester Central: the page is cut short")
    p = _Page()
    p.feed(text)
    p.close()
    return p.title, p.events


def _printed_clock(text):
    """'4:00pm' -> '16:00', or None if the text shows no clock time."""
    m = _CLOCK.search(text)
    if not m:
        return None
    h, mi = int(m.group(1)) % 12, int(m.group(2))
    if m.group(3).lower() == "p":
        h += 12
    return "%02d:%02d" % (h, mi)


def _printed_day(text):
    """'Saturday January 9th 2027 10:00am' -> '2027-01-09', or None."""
    m = _DATE.search(text)
    if not m:
        return None
    return "%04d-%02d-%02d" % (int(m.group(3)), _MONTHS.index(m.group(1).lower()) + 1, int(m.group(2)))


def _day(group):
    """One listed day -> dict(day, start, finish, ends, minutes, overnight), or None if it cannot be trusted."""
    if len(group) != 2:
        return None
    try:
        a, b = core.parse_iso(group[0]["at"]), core.parse_iso(group[1]["at"])
    except (ValueError, TypeError):
        return None
    ua, ub = core.uk(a), core.uk(b)
    day, start, finish = ua.strftime("%Y-%m-%d"), ua.strftime("%H:%M"), ub.strftime("%H:%M")
    # The page also prints the times in words. If they disagree with the machine-readable
    # times, something is wrong with one of them, so the day is not used.
    for text, hm in ((group[0]["text"], start), (group[1]["text"], finish)):
        if _printed_clock(text) not in (None, hm):
            return None
    if _printed_day(group[0]["text"]) not in (None, day):
        return None
    return {"day": day, "start": start, "finish": finish, "ends": b,
            "minutes": int((b - a).total_seconds() // 60),
            "overnight": ub.date() != ua.date(), "next_day": ub.date() == ua.date() + D.timedelta(days=1)}


def _published(d):
    """Is this day's closing time a real, usable finish?"""
    if d["finish"] == "23:59" or not 0 < d["minutes"] <= LONGEST:
        return False
    if d["minutes"] >= BLOCK_MINUTES and (d["overnight"] or d["finish"] >= LATE):
        return False    # ten hours or more, running late: the span of the sessions, not a closing time
    if d["overnight"]:
        # Only an evening that runs past midnight into the small hours fits the row format.
        return d["next_day"] and d["finish"] <= "06:00" and d["start"] >= "17:00"
    return d["finish"] > "06:00"


def _links_to(raw, n):
    """Does this page's own page list offer page n (counted from 0)?"""
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    return bool(re.search(r'href="\?(?:[^"]*&(?:amp;)?)?page=%d"' % n, text))


def _first_days(events):
    """The first day of each event, in page order (events with no readable day are passed over)."""
    out = []
    for e in events:
        days = [d["day"] for d in map(_day, e["days"]) if d]
        if days:
            out.append(min(days))
    return out


def _join(names):
    """Two shows sharing the halls and closing together are one crowd: one row, both names if they fit."""
    both = " + ".join(names)
    return both if len(both) <= 96 else names[0]


class ManchesterCentral(Source):
    id = "manchester_central"
    label = "Manchester Central shows"
    group = "daily"
    sample_file = "manchester_central.html"

    def fetch(self, env):
        pages = {"page0": get(URL)}
        horizon = (core.uk(core.utcnow()).date() + D.timedelta(days=WINDOW_DAYS)).isoformat()
        for n in range(1, MAX_PAGES):
            last = pages["page%d" % (n - 1)]
            # The list is in date order. Stop when there is no further page, or when this
            # page already reaches past the 60 days we use.
            if not _links_to(last, n):
                break
            try:
                firsts = _first_days(_read_page(last)[1])
            except core.Bad:
                break
            # Later pages hold shows that start later still, so once the last show here
            # starts beyond the 60 days there is nothing more to ask for. If the page is
            # not in date order after all, that shortcut is not taken.
            if not firsts or (firsts == sorted(firsts) and firsts[-1] > horizon):
                break
            time.sleep(1)
            pages["page%d" % n] = get(URL + "?page=%d" % n)
        return pages

    def sample(self):
        out = {}
        for key, name in (("page0", "manchester_central.html"), ("page1", "manchester_central_page2.html")):
            with open(HERE + "/samples/" + name, "rb") as f:
                out[key] = f.read()
        return out

    def parse(self, raw, now):
        pages = raw if isinstance(raw, dict) else {"page0": raw}
        if not pages or "page0" not in pages:
            raise core.Bad("Manchester Central: no first page")
        events, seen, found = [], set(), []
        for key in sorted(pages):
            title, found = _read_page(pages[key])
            if "manchester central" not in title.lower():
                raise core.Bad(f"Manchester Central: {key} is not the events page")
            if not found:
                # The hall always has something coming up, and a later page is only asked for
                # when the page before links to it, so an empty list means the layout changed.
                raise core.Bad(f"Manchester Central: no events found on {key}")
            for e in found:
                if e["path"] not in seen:
                    seen.add(e["path"])
                    events.append(e)

        today = core.uk(now).date()
        odd, notes, slots = 0, [], {}
        # Only three pages are ever read. Say so if the list goes on and is still inside the 60 days.
        horizon = (today + D.timedelta(days=WINDOW_DAYS)).isoformat()
        if len(pages) >= MAX_PAGES and _links_to(pages[sorted(pages)[-1]], len(pages)) \
                and all(day <= horizon for day in _first_days(found)):
            notes.append(f"the list runs past {MAX_PAGES} pages inside the {WINDOW_DAYS} days; later shows are not read")
        for e in events:
            name = core.clean(e["name"], 100)
            days = [_day(g) for g in e["days"]]
            if not name or "\ufffd" in name or not days or None in days:
                odd += 1        # no name, a name with damaged letters, or a day that cannot be read
                continue
            in_window = [d for d in days if core.day_in(d["day"], today, -1, WINDOW_DAYS)
                         and d["ends"] + KEEP_AFTER > now]
            if not in_window or _OFF.search(name + " " + e["summary"]):
                continue
            audience = e["audience"].lower()
            public = "open to public" in audience
            if audience.strip() and not public and _PRIVATE.search(name + " " + e["summary"]):
                continue    # a private awards night or dinner
            # "Open to public" alone does not make a big crowd: a conference is still delegates only.
            business = (bool(audience.strip()) and not public) or bool(_BUSINESS.search(e["category"]))
            blocks = {(d["start"], d["finish"]) for d in days}
            if len(days) >= BLOCK_DAYS and len(blocks) == 1 and days[0]["minutes"] >= BLOCK_MINUTES:
                notes.append(f"{name}: the same {days[0]['start']}-{days[0]['finish']} block on all "
                             f"{len(days)} days is not a real finish time, so it is left out")
                continue
            for d in in_window:
                if not _published(d):
                    notes.append(f"{name} on {d['day']}: no closing time published "
                                 f"(page shows {d['start']} to {d['finish']})")
                    continue
                slot = slots.setdefault((d["day"], d["finish"]), {"names": [], "trade": True, "start": d["start"]})
                if name not in slot["names"]:
                    slot["names"].append(name)
                slot["trade"] = slot["trade"] and business
        if events and odd * 2 > len(events):
            raise core.Bad(f"Manchester Central: {odd} of {len(events)} events could not be read")

        rows = []
        for (day, finish), slot in sorted(slots.items()):
            row = places.found_row(_join(slot["names"]), VENUE, day, slot["start"], finish=finish,
                                   weight=TRADE_WEIGHT if slot["trade"] else None)
            if row:
                rows.append(row)
        out = {"FOUND": rows[:MAX_ROWS]}
        if notes:
            out["_notes"] = sorted(set(notes))[:6]
        return out
