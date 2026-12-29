"""Gigs at the Albert Hall, Manchester (Peter Street), from the venue's own listing.

Source: the public "what's on" list of alberthallmanchester.com, read as the JSON the
page itself loads. One request, once a day.

Licence: none stated. robots.txt allows reading and the site's terms only cover tickets
and entry, so this is "not forbidden" rather than "permitted". Credit: Albert Hall Manchester.

Limits:
- The venue publishes a doors time only (nearly always 7pm), never a finish time, so
  every finish here is an estimate and the row is marked as not published.
- The JSON address is not a documented feed. If it changes, this source fails and its
  last good rows stay until they run out.
- Club nights, daytime parties, talks and anything else without a fair finish estimate
  are left out, and so are shows the venue promotes in other rooms, shows with doors
  before 6pm or after 8pm, and any show followed by another event in the hall that night.
- Comedy is left out. The listed time is doors, not stage time, so the house rule for
  comedy (2 hours 30 from the start) would give a finish 30 to 45 minutes early.
- An evening gig finishes at 23:00, the time places.py holds for this hall.
"""
import html
import json
import re

from . import core, places
from .base import Source, get

URL = "https://alberthallmanchester.com/wp-json/albert-hall/v1/whats-on"

DAYS_AHEAD = 120
MAX_ROWS = 60
# The usual doors time is 7pm. A finish is only estimated for doors from 6pm to 8pm:
# earlier is a day party or an early show, later is on the way to a club night.
EARLIEST_START = "18:00"
LATEST_START = "20:00"
SMALL_HOURS = "06:00"      # an event starting before this belongs to the night before

_CALLED_OFF = re.compile(r"cancel|postpon|reschedul|called off|moved to", re.I)
_CLOCK = re.compile(r"^\s*(\d{1,2})[.:](\d{2})\s*([ap])\.?m\.?\s*$", re.I)
_DATE = re.compile(r"(\d{2})\.(\d{2})\.(\d{2})\s*$")


def _clock(text):
    """'7.00PM' -> '19:00', or None."""
    m = _CLOCK.match(text) if isinstance(text, str) else None
    if not m:
        return None
    h, mi, half = int(m.group(1)), int(m.group(2)), m.group(3).lower()
    if not (1 <= h <= 12 and mi < 60):
        return None
    h = h % 12 + (12 if half == "p" else 0)
    return "%02d:%02d" % (h, mi)


def _shown_day(text):
    """'Fri 15.01.27' -> '2027-01-15', or None."""
    m = _DATE.search(text) if isinstance(text, str) else None
    if not m:
        return None
    day = "20%s-%s-%s" % (m.group(3), m.group(2), m.group(1))
    return day if core.is_day(day) else None


def _read(e):
    """One listing as a small dict, or None if it is not a usable record."""
    if not isinstance(e, dict):
        return None
    title, start = e.get("post_title"), e.get("event_start")
    if not isinstance(title, str) or not isinstance(start, str):
        return None
    try:
        when = core.uk(core.parse_iso(start))   # times without a zone are UK clock time
    except (ValueError, OverflowError):
        return None
    title = core.clean(html.unescape(title), 110)
    if not title:
        return None
    types = set()
    kinds = e.get("event_type")
    for t in kinds if isinstance(kinds, list) else []:
        if isinstance(t, dict) and isinstance(t.get("name"), str):
            types.add(t["name"].strip().lower())
    words = " ".join(str(e.get(k) or "") for k in ("event_availability", "event_buy_text"))
    # "event_venue" is empty for shows in the hall itself. The venue also promotes shows in
    # other rooms around town ("AH Presents"), and those carry the other room's name here.
    venue = e.get("event_venue")
    elsewhere = bool(venue) and not (isinstance(venue, str) and "albert hall" in venue.lower())
    return {
        "title": title, "day": when.strftime("%Y-%m-%d"), "start": when.strftime("%H:%M"),
        "types": types, "off": bool(_CALLED_OFF.search(title + " " + words)), "elsewhere": elsewhere,
        "shown_day": _shown_day(e.get("event_start_date")), "shown_start": _clock(e.get("event_start_time")),
    }


class AlbertHall(Source):
    id = "albert_hall"
    label = "Albert Hall shows"
    group = "daily"
    sample_file = "albert_hall.json"

    def fetch(self, env):
        return get(URL)

    def parse(self, raw, now):
        try:
            doc = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            raise core.Bad("Albert Hall: the reply is not JSON") from None
        if not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
            raise core.Bad("Albert Hall: the reply has no list of events")
        listed = doc["data"]
        if not listed:
            raise core.Bad("Albert Hall: the list of events is empty")   # the hall always has dozens on sale
        events = [x for x in map(_read, listed) if x]
        if len(events) * 2 < len(listed):
            raise core.Bad("Albert Hall: most events could not be read")
        if not any("gigs" in x["types"] for x in events):
            # Gigs are most of what the hall does. If none is marked, the labels have changed
            # and club nights can no longer be told from gigs.
            raise core.Bad("Albert Hall: no event is marked as a gig any more")

        today = core.uk(now).date()
        events.sort(key=lambda x: (x["day"], x["start"], x["title"]))
        starts = {}   # every start time in the hall on each day, whatever the event is
        comedy = set()   # (day, start) of every comedy show in the hall
        for x in events:
            if not x["elsewhere"] and not x["off"]:
                starts.setdefault(x["day"], []).append(x["start"])
                if any("comedy" in t for t in x["types"]):   # however the venue words the label
                    comedy.add((x["day"], x["start"]))

        rows, seen = [], set()
        for x in events:
            day, start, types = x["day"], x["start"], x["types"]
            if not core.day_in(day, today, 0, DAYS_AHEAD) or x["off"] or x["elsewhere"]:
                continue
            # The date and time printed on the page must agree with the machine-readable ones.
            if (x["shown_day"] and x["shown_day"] != day) or (x["shown_start"] and x["shown_start"] != start):
                continue
            if any("club" in t for t in types) or not (EARLIEST_START <= start <= LATEST_START):
                continue
            if "gigs" not in types or (day, start) in comedy:
                # Only gigs have a fair guess: not talks or screenings, not comedy, and not a
                # gig that is also listed as comedy at the same hour.
                continue
            if any("presents" in t for t in types):
                continue   # "AH Presents" is the venue's name for shows it puts on in other rooms
            row = places.found_row(x["title"], "albert_hall", day, start, show="music")
            if not row:
                continue
            # Anything else in the hall later that night (a late show, a club night) means
            # this one ends sooner than the usual estimate, so it is left out.
            next_day = core.add_minutes(day, "00:00", 24 * 60)[0]
            if any(other > start for other in starts[day]) or any(other < SMALL_HOURS for other in starts.get(next_day, ())):
                continue
            if (day, start) in seen:
                continue   # one hall, one time: the same show listed twice
            seen.add((day, start))
            rows.append(row)
        rows.sort(key=lambda r: (r[2], r[3], r[0]))
        out = {"FOUND": rows[:MAX_ROWS]}
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        pages, total = meta.get("last_page"), meta.get("total")
        if (isinstance(pages, int) and pages > 1) or (isinstance(total, int) and total > len(listed)):
            out["_notes"] = ["the Albert Hall list now has more than one page; only the first is read"]
        return out
