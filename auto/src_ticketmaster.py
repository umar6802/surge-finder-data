"""Arena, stadium and concert-hall listings from the Ticketmaster Discovery API (version 2).

READ THIS BEFORE ADDING THE KEY. This source is off until the GitHub secret TICKETMASTER_KEY
is added. Four points in Ticketmaster's API Terms of Use (June 2023) are NOT met, and none of
them can be met from this repository. The owner must decide on each one first:
  1. Keeping. Event content may only be kept "for reasonable periods". Every old copy of
     data.json stays in the public git history for good.
  2. Passing on. The licence cannot be passed on to anyone else. data.json is a public file
     that anyone can copy.
  3. Privacy notice. The site that shows the data must carry a privacy notice in its footer.
     The site is not part of this repository and cannot be changed from here.
  4. Republishing. The terms have no clause that allows showing event names and times on
     another public site at all. Our reading of the terms is "unclear", not "allowed".
Until these are settled, do not add the key.

What it is: Ticketmaster's public listings search. We ask for everything on sale around
Manchester, Liverpool and Blackpool for the next 300 days and keep only shows at venues
the site already knows (places.VENUES), one row per venue per evening.

Licence and credit: free developer key. The terms name no credit line; "Event data:
Ticketmaster" is the polite one to use. To keep as little as possible for as short as possible:
  - only the name, venue, date and time of coming shows are used, never descriptions or pictures;
  - a row is dropped by the updater as soon as the show is no longer in the feed, and soon after its date;
  - a raw reply is never saved in this repository (the sample in auto/samples is invented);
  - the saved-reply folder of auto.run (--cache-dir) must never be committed: it holds raw replies.
Ticketmaster may ask for an event to be removed within 24 hours: delete the row by hand and
the updater will leave it out.

Tonight's show (checked in the code): fetch() asks from 00:00 yesterday, UK time, and parse()
keeps today's shows whatever the clock says. So a show stays in our rows all evening, and a
night that runs past midnight stays until its finish. This source never needs the updater's
rule "keep tonight's row when the feed stops listing it". When one of its rows for tonight
does go, the show was called off or taken down, and the row is removed at that run. One gap
is left, and it is in auto/core.py, not here: if that happens in the last two hours before
the finish, the updater cannot tell it from a show that has simply started, and keeps the
row until 45 minutes after the finish. (Whether Ticketmaster really goes on listing a show
after it has started is not proven until the first real run.)

Limits:
  - Needs the GitHub secret TICKETMASTER_KEY. The key travels in the web address, so the
    address is never printed, logged or put in an error message.
  - Venues with their own careful source (OWN_SOURCE below) are left to that source. It
    leaves some shows out on purpose, and a rough estimate from here must not put them back.
  - Finish times are NOT published. Every finish is a careful estimate (marked 0) unless the
    listing carries a real end time, which is rare.
  - Start times are usually door times. A show with no date, no time (outside arenas and
    stadiums), a late start (club nights) or an unclear type is left out, not guessed.
  - Stadiums and parks are listed for concerts only, and side rooms (studios, bars, music
    rooms) of a known venue are left out, so a small event never gets a big venue's weight.
  - If one of the three searches comes back empty, or most listings are far from the places
    asked for, the whole reply is refused and the last good rows stay.
  - Football, rugby, cricket and other sport are left out (the site has its own fixture lists),
    except boxing, darts, wrestling and basketball at the arenas.
  - Venues that sell through someone else (many theatres) will simply not appear.
  - Not yet run against the real service, because that needs the key: the address, the field
    names and the type names (Music, Sports, Arts & Theatre...) come from the published
    documentation. Check the first real run by eye.
"""
import datetime as D
import html
import json
import os
import re
import time
import urllib.parse

from . import core, places
from .base import HERE, Source, get

API = "https://app.ticketmaster.com/discovery/v2/events.json"

# Where to look: name, "lat,lng", miles, most requests this area may use in one run.
AREAS = (
    ("Manchester", "53.48,-2.24", 14, 24),
    ("Liverpool", "53.41,-2.98", 8, 9),
    ("Blackpool", "53.82,-3.05", 6, 4),
)
MAX_CALLS = 37       # all areas together; the brief allows 40
PAGE_SIZE = 200      # the most the service gives per request
LAST_PAGE = 4        # size x page must stay under 1000, so pages 0 to 4 only
MAX_REPLY = 24_000_000   # bytes; a full page of 200 listings with all its picture links is several megabytes
PAUSE = 0.6          # seconds between requests: under 2 a second, the lower of the two published limits
DAYS_AHEAD = 300
MAX_ROWS = 500
NEAR_DAYS = 45       # shows this close are always kept; later ones are ranked biggest venue first
NEAR_MILES = 2.0     # a listing must be this close to where we know the venue is

CUT_SHORT = "the request limit was reached before every listing was read, so the furthest-ahead shows may be missing"
LISTED_END = "some finish times come from the listing's own end time and are marked as published; check they look real"
# fetch() adds this after the replies when it had to stop an area early, so parse can say so.
STOPPED_EARLY = b'{"stopped_early":true}'
TOO_MANY = f"more than {MAX_ROWS} shows found; kept the nearest dates and the biggest venues"
NO_TYPE = "many listings at known venues have no usable type and were left out; the type rules may need a look"

_LIVE = ("onsale", "offsale", "rescheduled")   # cancelled and postponed shows are left out

# Venues read from their own what's-on page (auto/src_<name>.py). Those sources know which
# shows have no fair finish time and leave them out; we must not add them back with a guess.
# Depot Mayfield is not here: we only list it when the listing gives a real end time.
OWN_SOURCE = frozenset(("albert_hall", "bridgewater_hall", "manchester_central", "stockport_plaza",
                        "parr_hall", "king_georges_hall"))

# Extras sold next to a show. They repeat the main listing, so they are left out.
_ADDON = re.compile(r"""\b(?:
    vip | hospitality | packages? | upgrades? | platinum | premium | parking | car\s+park | add[- ]?ons? |
    meet\s*(?:&|and|n)\s*greet | early\s+entry | priority\s+entry | fast\s*track | queue\s+jump |
    lounge\s+(?:access|pass|tickets?|upgrade) | club\s+(?:level|seats?|lounge) | box\s+seats? |
    (?:private|executive|hospitality)\s+(?:suite|box) | suite\s+(?:tickets?|hire) |
    pre[- ]show | pre[- ]concert | dining | soundcheck | after[- ]?party |
    coach\s+(?:travel|tickets?|transfers?|service) | shuttle | camping | lockers? | cloakroom | vouchers? |
    gift\s+cards? | season\s+tickets? | membership | donation | (?:stadium|venue|backstage)\s+tour |
    wheelchair | accessible\s+(?:seating|tickets?) | companion\s+tickets?
)\b""", re.I | re.X)
_ADDON_TYPE = re.compile(r"parking|upsell|hospitality|\bvip\b|package|add[- ]?on|donation|merchandise|voucher|"
                         r"transportation|nonticket", re.I)
# Not a place a crowd leaves from, whatever it is called: other buildings, and small side rooms of a known venue.
_NOT_A_VENUE = re.compile(r"\b(?:hotel|inn|library|car park|parking|hospitality|vip|lounge|suites?|"
                          r"rooms?|auditorium|exhibition centre|studio|foyer|bar|restaurant|caf[e\u00e9]|terrace)\b", re.I)
# Words that may stand next to an arena's or stadium's own name without making it a different place.
_PLAIN_WORDS = frozenset("manchester liverpool blackpool salford formerly fka stadium arena park city football club "
                         "cricket ground county lancashire".split())
# A show that is off but whose status was not changed, only its name ("CANCELLED - ...").
_CALLED_OFF = re.compile(r"\b(?:cancell?ed|postponed)\b", re.I)
# "... plus special guests", "... + support" and the like.
_SUPPORT = re.compile(r"\s*(?:[+&,]|\b(?:plus|with|and)\b|\bw/)\s*(?:very\s+)?"
                      r"(?:special\s+guests?|guests|support(?:\s+acts?)?)\b.*$", re.I)
_VERSUS = re.compile(r"\s+(?:vs?\.?|versus)\s+", re.I)
_TIME = re.compile(r"\d\d:\d\d(?::\d\d)?")

# Sport we keep, at arenas only, and the words that give it away.
_SPORTS = (
    ("boxing", re.compile(r"\bboxing\b", re.I)),
    ("darts", re.compile(r"\bdarts\b", re.I)),
    ("wrestling", re.compile(r"\bwrestling\b|\bwwe\b|\baew\b", re.I)),
    ("basketball", re.compile(r"\bbasketball\b|\bnba\b", re.I)),
)
# Theatre-type listings that are exhibitions, not shows with a curtain time.
_NOT_A_SHOW = ("fine art", "fashion", "multimedia")

# Towns each area's venues sit in, used only when a listing gives no map position.
_MANCHESTER = {"manchester", "salford", "stretford", "prestwich"}
_TOWNS = {"etihad": _MANCHESTER, "vic": _MANCHESTER, "picc": _MANCHESTER, "ot": _MANCHESTER,
          "deansgate": _MANCHESTER, "heaton": _MANCHESTER, "sq": _MANCHESTER,
          "dock": {"liverpool"}, "lime": {"liverpool"}, "concert": {"liverpool"},
          "bpool": {"blackpool"}, "stock": {"stockport"}, "warr": {"warrington"}, "bburn": {"blackburn"}}


class Ticketmaster(Source):
    id = "ticketmaster"
    label = "Arena and concert listings"
    group = "slow"
    keep_tonight = False   # the listing runs until a show is over and marks cancellations, so a dropped row really is gone
    needs = ("TICKETMASTER_KEY",)
    sample_file = "ticketmaster.json"

    # ---------- fetching ----------

    def fetch(self, env):
        """Every page of listings for the three areas, as a list of raw replies."""
        key = env["TICKETMASTER_KEY"].strip()    # a pasted secret often ends with a stray line break
        now = core.utcnow()
        # Start from yesterday morning so a show that is on right now does not drop out of the list.
        yesterday = (core.uk(now) - D.timedelta(days=1)).strftime("%Y-%m-%d")
        first = core.from_uk(yesterday, "00:00")
        last = now + D.timedelta(days=DAYS_AHEAD + 1)
        pages, stopped = [], False
        for _name, latlong, radius, budget in AREAS:
            since, page, used, finished = first, 0, 0, False
            while used < budget and len(pages) < MAX_CALLS:
                if pages:
                    time.sleep(PAUSE)
                body = _ask(key, latlong, radius, since, last, page)
                pages.append(body)
                used += 1
                seen = _peek(body)
                if seen is None:
                    return pages            # not a healthy listings page: parse will refuse it for the same reason
                total_pages, latest = seen
                if page + 1 >= total_pages:
                    finished = True         # this area has been read to the end
                    break
                if page < LAST_PAGE:
                    page += 1
                    continue
                # The service will not page any deeper. Listings come in date order, so carry
                # on with a new search that starts at the last show seen.
                if latest is None or latest <= since or latest >= last:
                    break                   # no way forward: stop here and say so
                since, page = latest, 0
            stopped = stopped or not finished
        if stopped:
            pages.append(STOPPED_EARLY)
        return pages

    def sample(self):
        """The saved sample: one file holding a list of pages."""
        with open(os.path.join(HERE, "samples", self.sample_file), encoding="utf-8") as f:
            return [json.dumps(p).encode() for p in json.load(f)]

    # ---------- reading ----------

    def parse(self, raw, now):
        pages, stopped = _pages(raw)
        today = core.uk(now).date()
        clock = core.uk(now).strftime("%H:%M")
        notes = []

        events, total = {}, 0
        for p in pages:
            for ev in p["events"]:
                total += 1
                if isinstance(ev, dict):
                    events.setdefault(_identity(ev), ev)
        if not total:
            raise core.Bad("Ticketmaster returned no events at all, which never happens for these areas")

        odd = known = no_type = placed = far = 0
        found = []
        for ident in sorted(events):
            ev = events[ident]
            name, venue, start = ev.get("name"), _venue(ev), _start(ev)
            if not isinstance(name, str) or not core.clean(name) or venue is None or start is None:
                odd += 1
                continue
            here = _position(venue)
            if here is not None:
                placed += 1
                far += not _asked_for(here)
            key = _known_venue(venue)
            if key is None:
                continue
            known += 1
            if key in OWN_SOURCE:
                continue                    # that venue's own source decides
            show = _pick(ev, name, key, start, today, clock)
            if show == "no type":
                no_type += 1
            elif show is not None:
                found.append(show + (ident,))
        if odd * 2 > len(events):
            raise core.Bad(f"{odd} of {len(events)} Ticketmaster events are missing a name, venue or date")
        if far >= 10 and far * 2 > placed:
            # The search by place has stopped working: this would be the whole country, read only in part.
            raise core.Bad(f"{far} of {placed} Ticketmaster events are far from the three places asked for")
        if not known:
            raise core.Bad(f"none of {len(events)} Ticketmaster events is at a venue we know")

        rows = _rank(_one_per_evening(found), today)
        if len(rows) > MAX_ROWS:
            rows = rows[:MAX_ROWS]
            notes.append(TOO_MANY)
        if stopped or _cut_short(pages):
            notes.append(CUT_SHORT)
        if any(r[5] == 1 for r in rows):
            notes.append(LISTED_END)
        if no_type * 5 > known:
            notes.append(NO_TYPE)
        out = {"FOUND": rows}
        if notes:
            out["_notes"] = notes
        return out


# ---------- fetching helpers ----------

def _ask(key, latlong, radius, since, until, page):
    """One request. Nothing about the address ever leaves this function, because it holds the key."""
    query = urllib.parse.urlencode({
        "apikey": key, "countryCode": "GB", "latlong": latlong, "radius": radius, "unit": "miles",
        "startDateTime": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "endDateTime": until.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "size": PAGE_SIZE, "page": page, "sort": "date,asc", "locale": "*",
    })
    try:
        return get(API + "?" + query, limit=MAX_REPLY)
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        for secret in (query, urllib.parse.quote_plus(key), urllib.parse.quote(key, safe=""), key):
            if secret:
                msg = msg.replace(secret, "***")
        raise IOError(msg[:200]) from None


def _peek(body):
    """(number of pages, start of the latest show on this page), or None if parse would refuse this reply."""
    try:
        page = _pages([body])[0][0]
    except core.Bad:
        return None
    latest = None
    for ev in page["events"]:
        try:
            t = core.parse_iso(ev["dates"]["start"]["dateTime"])
        except Exception:
            continue
        if latest is None or t > latest:
            latest = t
    return page["total_pages"], latest


# ---------- checking the replies ----------

def _pages(raw):
    """(each reply as {"number", "total_pages", "events"}, did fetch stop early?).

    Raises core.Bad unless every reply is a healthy listings page.
    """
    if isinstance(raw, (bytes, str)):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raise core.Bad("no Ticketmaster replies to read")
    raw = list(raw)
    stopped = bool(raw) and raw[-1] == STOPPED_EARLY
    if stopped:
        raw.pop()
    if not raw:
        raise core.Bad("no Ticketmaster replies to read")
    out = []
    for i, body in enumerate(raw):
        try:
            d = json.loads(body)
        except (ValueError, TypeError, RecursionError):
            raise core.Bad(f"Ticketmaster reply {i + 1} is not JSON") from None
        if not isinstance(d, dict) or "fault" in d or "errors" in d:
            raise core.Bad(f"Ticketmaster reply {i + 1} is an error message, not listings")
        page = d.get("page")
        if not isinstance(page, dict):
            raise core.Bad(f"Ticketmaster reply {i + 1} has no page details")
        nums = [page.get(k) for k in ("number", "totalPages", "totalElements")]
        if any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in nums):
            raise core.Bad(f"Ticketmaster reply {i + 1} has odd page details")
        number, total_pages, total = nums
        if total == 0:
            # Each of the three places always has listings. An empty search is a fault, and taking
            # it as news would wipe that place's rows.
            raise core.Bad(f"Ticketmaster reply {i + 1} is a search with nothing in it, which never happens for these areas")
        embedded = d.get("_embedded")
        events = embedded.get("events") if isinstance(embedded, dict) else None
        if events is None and embedded is None and number >= total_pages:
            events = []                     # a page past the end has no list at all
        if not isinstance(events, list) or (number < total_pages and not events):
            raise core.Bad(f"Ticketmaster reply {i + 1} says it has events but lists none")
        out.append({"number": number, "total_pages": total_pages, "events": events})
    return out, stopped


def _cut_short(pages):
    """Did a search stop before its last page because the request limit ran out?"""
    for i, p in enumerate(pages):
        more = p["number"] + 1 < p["total_pages"]
        if not more:
            continue
        nxt = pages[i + 1] if i + 1 < len(pages) else None
        if nxt is not None and nxt["number"] == p["number"] + 1:
            continue                        # the same search, next page
        if nxt is not None and p["number"] >= LAST_PAGE and nxt["number"] == 0:
            continue                        # as deep as paging goes; a new search carried on from here
        return True
    return False


# ---------- reading one event ----------

def _identity(ev):
    """Something that is the same for the same listing on two pages."""
    if isinstance(ev.get("id"), str) and ev["id"]:
        return "id:" + ev["id"]
    return "no-id:" + core.key([ev.get("name"), ev.get("dates"), (_venue(ev) or {}).get("name")])


def _venue(ev):
    venues = (ev.get("_embedded") or {}).get("venues") if isinstance(ev.get("_embedded"), dict) else None
    if isinstance(venues, list) and venues and isinstance(venues[0], dict) and isinstance(venues[0].get("name"), str):
        return venues[0]
    return None


def _start(ev):
    """The 'start' part of the dates, or None if the event has none."""
    dates = ev.get("dates")
    start = dates.get("start") if isinstance(dates, dict) else None
    return start if isinstance(start, dict) else None


def _position(venue):
    """(latitude, longitude) of the venue, or None if the listing gives no usable map position."""
    loc = venue.get("location")
    try:
        here = (float(loc["latitude"]), float(loc["longitude"]))
    except (TypeError, KeyError, ValueError):
        return None
    if here == (0.0, 0.0) or not (-90 <= here[0] <= 90 and -180 <= here[1] <= 180):   # also false for "not a number"
        return None
    return here


def _asked_for(here):
    """Is this position roughly inside one of the three searches? (Twice the radius, to be generous.)"""
    for _name, latlong, radius, _budget in AREAS:
        lat, lng = map(float, latlong.split(","))
        if places.miles(here, (lat, lng)) <= 2 * radius:
            return True
    return False


def _known_venue(venue):
    """The places.VENUES key, but only if the listing really is that venue and not a namesake elsewhere."""
    name = venue["name"]
    key = places.venue_for(name)
    if key is None or _NOT_A_VENUE.search(name):
        return None
    if places.VENUES[key]["kind"] in ("arena", "stadium"):
        # The biggest weights are only for the arena or stadium itself, not "The Point at ..." or a club next door.
        rest = re.sub(places.VENUES[key]["match"], " ", name.lower().replace("\u2019", "'"))
        if set(core.words(rest)) - _PLAIN_WORDS:
            return None
    zone = places.VENUES[key]["zone"]
    here = _position(venue)
    if here is not None:
        return key if places.miles(here, places.ZONE_LL[zone]) <= NEAR_MILES else None
    city = venue.get("city")
    town = core.norm(city.get("name", "")) if isinstance(city, dict) and isinstance(city.get("name"), str) else ""
    return key if town in _TOWNS.get(zone, ()) else None


def _hm(value):
    """'19:30:00' -> '19:30'. None if it is not a time."""
    if isinstance(value, str) and _TIME.fullmatch(value) and core.is_hm(value[:5]):
        return value[:5]
    return None


def _agrees(part, day, hm):
    """If the listing also gives the moment in world time, it must be the same moment as the UK date and time."""
    stamp = part.get("dateTime")
    if stamp is None:
        return True
    try:
        return core.uk_stamp(core.parse_iso(stamp)) == f"{day} {hm}"
    except Exception:            # not a date, or one so far out that it cannot be turned into UK time
        return False


def _types(ev):
    """(segment, genre, all the type words) of the main classification, in lower case."""
    cls = ev.get("classifications")
    cls = [c for c in cls if isinstance(c, dict)] if isinstance(cls, list) else []
    if not cls:
        return "", "", ""
    main = next((c for c in cls if c.get("primary") is True), cls[0])

    def word(k):
        v = main.get(k)
        n = v.get("name") if isinstance(v, dict) else None
        n = n.strip().lower() if isinstance(n, str) else ""
        return "" if n == "undefined" else n

    return word("segment"), word("genre"), " ".join(w for w in map(word, ("genre", "subGenre", "type", "subType")) if w)


def _real_end(dates, day, start):
    """'HH:MM' if the listing gives a believable end time, else None."""
    end = dates.get("end")
    if not isinstance(end, dict) or start is None or end.get("approximate") or end.get("noSpecificTime"):
        return None
    end_day, hm = end.get("localDate"), _hm(end.get("localTime"))
    if not core.is_day(end_day) or hm is None or hm in ("00:00", "23:59") or not _agrees(end, end_day, hm):
        return None
    a = D.datetime.fromisoformat(f"{day}T{start}")
    b = D.datetime.fromisoformat(f"{end_day}T{hm}")
    minutes = (b - a).total_seconds() / 60
    if not 45 <= minutes <= 12 * 60:
        return None
    # The site reads a finish of 06:00 or earlier as the next morning, and nothing else that way.
    next_day = (a.date() + D.timedelta(days=1)).isoformat()
    if (end_day == day and hm > "06:00") or (end_day == next_day and hm <= "06:00"):
        return hm
    return None


def _tidy(name):
    """The act's name without support acts, and without the tour name when it is very long."""
    s = core.clean(html.unescape(name), 200)
    s = _SUPPORT.sub("", s).strip(" -:,+&")
    for sep in (" - ", ": "):
        if len(s) > 60:
            head = s.split(sep)[0].strip(" -:,")
            if len(head) >= 3:
                s = head
    return s


def _pick(ev, name, key, start, today, clock):
    """(venue key, day, finish in minutes, row, name, time known) for a show worth listing, 'no type' or None."""
    kind = places.VENUES[key]["kind"]
    dates = ev["dates"]
    if ev.get("test") is True:
        return None
    status = dates.get("status")
    if not isinstance(status, dict) or status.get("code") not in _LIVE:
        return None                                   # cancelled, postponed or unclear
    if dates.get("timezone") not in (None, "Europe/London"):
        return None
    if start.get("dateTBA") or start.get("dateTBD") or dates.get("spanMultipleDays"):
        return None
    day = start.get("localDate")
    if not core.day_in(day, today, -1, DAYS_AHEAD):
        return None

    segment, genre, words = _types(ev)
    if _ADDON.search(name) or _ADDON_TYPE.search(words) or _CALLED_OFF.search(name):
        return None
    act = _tidy(name)
    if not act:
        return None

    # The listed time is already UK time. It is usually when the doors open.
    hm = None if start.get("timeTBA") or start.get("noSpecificTime") else _hm(start.get("localTime"))
    if hm is not None and not _agrees(start, day, hm):
        return None                                   # the two times given do not match: do not guess
    if hm is not None and (hm < "09:00" or hm == "23:59"):
        return None                                   # doors before 9am or at 23:59: a filler value or a mistake
    finish = _real_end(dates, day, hm)                # a published end time, when there is one (rare)
    curfew = places.VENUES[key].get("curfew")
    if finish and curfew and (finish <= "06:00" or finish > curfew):
        return None                                   # ends after the venue's own curfew: one of the two is wrong
    guess, weight, show = None, None, "music"

    if segment == "sports":
        if kind != "arena" or hm is None:
            return None
        sport = next((s for s, rx in _SPORTS if rx.search(words)), None)
        if sport is None and genre in ("", "miscellaneous"):
            sport = next((s for s, rx in _SPORTS if rx.search(name)), None)   # no kind of sport given: go by the name
        if sport is None:
            return None                               # football, rugby, ice hockey and the rest
        act = _VERSUS.sub(" v ", act)
        if sport == "basketball":
            if not "11:00" <= hm <= "20:30":
                return None
            guess = core.add_minutes(day, hm, 120)[1]             # about two hours from tip-off
            if not re.search(r"\bnba\b", act, re.I):
                weight = 0.3                                      # a league game part-fills an arena
                if not re.search("basketball", act, re.I):
                    act = "Basketball: " + act
        else:
            if hm < "16:00" and not finish:
                return None                                       # an afternoon session: no fair guess
            if sport == "boxing":
                guess = "23:00"                                   # the main fight comes last
            if not re.search(sport, act, re.I):
                act = f"{act} {sport}"
    elif segment == "music":
        if hm is not None and hm < "16:00" and not finish:
            if kind != "stadium":
                return None                                       # a matinee or an all-day event: no fair guess
            hm = None                                             # early gates; stadium shows still end at night
    elif segment == "arts & theatre":
        if any(w in words for w in _NOT_A_SHOW):
            return None
        show = "comedy" if "comedy" in words else "classical" if "classical" in words else "theatre"
    else:
        return "no type"                                          # film, fairs, exhibitions, unlabelled
    if kind == "stadium" and segment != "music":
        return None                                               # a stadium's weight is for stadium concerts only
    if kind == "club" and not finish:
        return None                                               # club spaces: no fair guess without a listed end
    if hm is None and (kind not in ("arena", "stadium") or show not in ("music", "comedy")):
        return None                                               # time unknown: only big-venue concerts have a safe default

    row = places.found_row(act, key, day, hm, finish=finish or guess, show=show, weight=weight)
    if row and not finish:
        row[5] = 0                                                # our estimate, not a published time
    if not row or not core.ok_found(row, today):
        return None
    if day < today.isoformat() and (row[3] > "06:00" or row[3] <= clock):
        return None                                               # yesterday's show, already over
    return key, day, _minutes(row[3]) + (1440 if row[3] <= "06:00" else 0), row, act, hm is not None


def _minutes(hm):
    return int(hm[:2]) * 60 + int(hm[3:])


# ---------- choosing what to keep ----------

def _one_per_evening(found):
    """Drop repeat listings of one show: same venue, same day, finishing within two hours."""
    # The main listing is the one with a known time and the plainest (shortest) name.
    order = sorted(found, key=lambda c: (c[0], c[1], not c[5], len(c[4]), c[4].lower(), c[6]))
    kept = []
    for c in order:
        same_night = [k for k in kept if k[0] == c[0] and k[1] == c[1]]
        if any(abs(k[2] - c[2]) <= 120 for k in same_night):
            continue
        twin = next((k for k in same_night if core.norm(k[4]) == core.norm(c[4])), None)
        if twin is not None:
            # Two houses of the same show on one day (matinee and evening): the later one is the one that matters.
            if c[2] > twin[2]:
                kept[kept.index(twin)] = c
            continue
        kept.append(c)
    return [k[3] for k in kept]


def _rank(rows, today):
    """Most useful first: everything in the next few weeks by date, then the rest biggest venue first."""
    edge = (today + D.timedelta(days=NEAR_DAYS)).isoformat()
    soon = sorted((r for r in rows if r[2] <= edge), key=lambda r: (r[2], -r[4], r[0], r[3]))
    rest = sorted((r for r in rows if r[2] > edge), key=lambda r: (-r[4], r[2], r[0], r[3]))
    return soon + rest
