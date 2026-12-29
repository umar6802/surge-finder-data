"""Live motorway closures, from the National Highways "Road and Lane Closures" service.

What it is: National Highways Developer Portal, Road and Lane Closures API v2.0 (DATEX II
as JSON). We ask for the unplanned closures of the last six hours and publish, as ROADS
rows, only the stretches where EVERY lane is shut right now, inside the area the site covers.

How long a row can outlive its cause. A ROADS row only has dates, not an end time, so:
- Its last day is always TODAY (UK date), never tomorrow. While the closure lasts the row is
  built again after midnight with the new date. If the updater ever stops, the row is gone
  at midnight at the latest.
- The feed says the closure is over: the row goes at the next run (every 15 minutes).
- The feed keeps failing: drop_after_failing = 60, so the updater clears these rows an hour
  after the failures began.
- The feed keeps answering with an old reply, or a closure with no end time stops being
  renewed: nothing is believed after 90 minutes (FRESH). The six hours (LOOK_BACK) are only
  how far back we ask the service to look.

Licence and credit: free with a key (GitHub secret NH_API_KEY), Open Government Licence.
The terms ask for this line to be shown wherever the data is used:
    Powered by National Highways' Transport Data Feeds

Limits, so nobody expects more than it gives:
- It only knows closures that are set on the electronic signs and signals. A stretch with
  no signs (much of the M65, M66, M55, M58, A56) may be shut and never appear here.
- Only National Highways roads. Not the Mancunian Way, the A580 or the Mersey Tunnels.
- Finished closures stay listed as "active" for a week, so the end time is always checked.
- Only records that are plainly a closure are used: kind "laneClosures", "roadClosed" or
  "carriagewayClosures", mandatory, with every lane shut. A slip road or link road is only
  published when the feed's own description says that is what it is.
- We may only call it ten times a minute. One run makes one call, four at the very most.
- Not tried against the real service yet (it needs the key). The layout of the reply, the
  "x-next" paging header and the meaning of the lane counts are taken from the service's
  public definition, and the sample in auto/samples is invented in that layout.

When in doubt a closure is left out: a missing row is fine, a wrong one sends a driver
the wrong way.

    python3 -m auto.src_nh_live     # rows from the invented sample, as of the sample's own time
"""
import datetime as D
import gzip
import io
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import core, places
from .base import AGENT, Source

HOST = "api.data.nationalhighways.co.uk"
URL = "https://" + HOST + "/roads/v2.0/closures"
ATTRIBUTION = "Powered by National Highways' Transport Data Feeds"

MAX_PAGES = 4          # most calls in one run
MAX_ROWS = 5           # most closures shown at once
RADIUS = 5             # miles around the closure in which the message is shown
LOOK_BACK = D.timedelta(hours=6)   # how far back we ASK (the service's own advice). Used for the question only
FRESH = D.timedelta(minutes=90)    # how long we BELIEVE a reply, or a closure with no end time, that is not renewed
PAGE_LIMIT = 8_000_000
SPREAD = 10.0          # a "closure" whose points lie further than this from its middle is not believable
UNPACKED_LIMIT = 40_000_000        # most a packed page may unpack to
AHEAD = D.timedelta(minutes=15)    # a reply "published" further in the future than this has a clock we cannot trust

# The only kinds of record that mean "you cannot drive along here".
CLOSURE_KINDS = ("laneclosures", "roadclosed", "carriagewayclosures")

LONG_TAIL = " (live closure, check before you set off)"
SHORT_TAIL = " (live closure)"

NOTE_OLD = "the reply was published more than 90 minutes ago, so no live closures were taken from it"
NOTE_PAGES = f"there were more than {MAX_PAGES} pages of closures; only the first {MAX_PAGES} were read"
NOTE_LINK = "the link to the next page of closures could not be read, so only part of the list was read"
NOTE_MANY = f"more than {MAX_ROWS} live full closures; only the {MAX_ROWS} nearest to an area centre are shown"
NOTE_COUNTS = "some records say the road is closed but give no lane counts, so they were left out"
NOTE_AHEAD = "the reply is dated in the future, so its times cannot be trusted and no live closures were taken from it"
NOTE_KIND = "some records with every lane shut are of a kind this source does not know, so they were left out"
NOTE_SIDE = "some slip road or link road closures are described like the main road, so they were left out"


class NhLive(Source):
    id = "nh_live"
    label = "Live motorway closures"
    group = "live"
    drop_after_failing = 60   # a "live closure" message must not outlive the feed by more than an hour
    needs = ("NH_API_KEY",)
    sample_file = "nh_live.json"

    def fetch(self, env):
        """One call, then the next pages if the service says there are more. Returns {"page1": bytes, ...}."""
        key = _key(env)
        now = core.utcnow()
        pages, seen, cursor = {}, set(), None
        for n in range(1, MAX_PAGES + 1):
            body, link = _get_page(page_url(now, cursor), key)
            pages[f"page{n}"] = body
            cursor = next_cursor(link)
            if cursor is None or cursor in seen:
                if cursor is None and isinstance(link, str) and link.strip():
                    pages["unread"] = b"1"   # a next page was offered in a form we do not know
                break
            seen.add(cursor)
        else:
            pages["more"] = b"1"   # there was still another page: parse leaves a note
        return pages

    def parse(self, raw, now):
        bodies, notes = _pages(raw)
        today = core.uk(now).date()
        day = today.isoformat()

        situations, published = [], None
        for body in bodies:
            payload = _payload(body)
            when = _time(payload.get("publicationTime"))
            if when is None:
                raise core.Bad("the reply has no publication time")
            published = when if published is None else min(published, when)
            found = payload.get("situation")
            if found is not None and not isinstance(found, (list, dict)):
                raise core.Bad("the list of situations is not a list")
            situations.extend(_many(found))

        # Old news is not a live alert.
        if now - published > FRESH:
            return {"ROADS": [], "_notes": notes + [NOTE_OLD]}
        # A reply from "the future" means the feed's clock (or its time zone) is off, and every
        # "has it ended yet?" check below would be off with it.
        if published - now > AHEAD:
            return {"ROADS": [], "_notes": notes + [NOTE_AHEAD]}

        total = odd = 0
        no_counts = odd_kind = odd_side = False
        live = {}   # message -> set of (lat, lng)
        for situation in situations:
            if not isinstance(situation, dict):
                total, odd = total + 1, odd + 1
                continue
            # Exercises and test messages are not real closures.
            status = _dig(situation, "headerInformation", "informationStatus")
            if isinstance(status, str) and status.lower() != "real":
                continue
            records = _many(situation.get("situationRecord"))
            if not records:
                total, odd = total + 1, odd + 1
            for record in records:
                total += 1
                c = _closure(record, situation)
                if c is None:
                    odd += 1
                    continue
                if not _is_live(c, now) or c["contraflow"] or c["advisory"]:
                    continue
                broken = False
                for description, points, shut, side in c["stretches"]:
                    if shut is False:
                        continue
                    if points is None:
                        broken = broken or shut is True
                        continue
                    mid = _middle(points)
                    if not places.in_box(*mid) or max(places.miles(mid, p) for p in points) > SPREAD:
                        continue
                    # From here on the place is in our area, so anything left out earns a note
                    # (the rest of the country must not fill the maintainer's notes).
                    if shut is None:
                        no_counts = no_counts or c["type"] in ("roadclosed", "carriagewayclosures")
                        continue
                    if c["type"] not in CLOSURE_KINDS:
                        odd_kind = True
                        continue
                    # The feed says "slip road" but the words describe the main road: saying
                    # "M62 eastbound closed" would be wrong, so it is left out.
                    if side and not (isinstance(description, str) and _SIDE_WORDS.search(description)):
                        odd_side = True
                        continue
                    text = message(description)
                    if not text:
                        continue
                    live.setdefault(text, set()).update(points)
                if broken:
                    odd += 1
        if odd >= 3 and odd * 2 > total:
            raise core.Bad(f"{odd} of {total} closure records could not be read")

        ranked = []
        for text, points in live.items():
            # Sorted first, so the same closures always give exactly the same middle point.
            lat, lng = _middle(sorted(points))
            lat, lng = round(lat, 2), round(lng, 2)   # two places is under half a mile, and keeps the row steady
            # Today only, whatever end the feed gives: the row cannot outlive its cause past midnight.
            row = [text, lat, lng, RADIUS, day, day]
            if not core.ok_road(row, today):
                continue
            nearest = min(places.miles((lat, lng), centre) for centre in places.ZONE_LL.values())
            ranked.append((round(nearest, 2), text, row))
        ranked.sort(key=lambda r: (r[0], r[1]))
        if len(ranked) > MAX_ROWS:
            notes.append(NOTE_MANY)
        if no_counts:
            notes.append(NOTE_COUNTS)
        if odd_kind:
            notes.append(NOTE_KIND)
        if odd_side:
            notes.append(NOTE_SIDE)
        out = {"ROADS": [row for _, _, row in ranked[:MAX_ROWS]]}
        if notes:
            out["_notes"] = notes
        return out


# ---------- fetching ----------

def _key(env):
    """The key from the environment. It is never echoed, even when it is wrong."""
    key = (env.get("NH_API_KEY") or "").strip()
    if not re.fullmatch(r"[\x21-\x7e]{8,200}", key):
        raise IOError("NH_API_KEY is missing or not in the expected form")
    return key


def page_url(now, cursor=None):
    """The address for the last six hours of unplanned closures (the key travels in a header, not here).

    The service does not say whether these times are UTC or UK clock time. So the start is
    written in UTC and the end in UK time: the same thing in winter, and in summer the
    window is an hour wider instead of an hour short, whichever way the service reads it.
    """
    fmt = "%Y-%m-%dT%H:%M:%S"
    query = [("closureType", "unplanned"),
             ("startDateTime", (now - LOOK_BACK).astimezone(core.UTC).strftime(fmt)),
             ("endDateTime", core.uk(now).strftime(fmt))]
    if cursor:
        query.append(("pageCursor", cursor))
    return URL + "?" + urllib.parse.urlencode(query, safe=":")


def next_cursor(link):
    """The page cursor inside the service's "x-next" header, or None when there is no next page.

    Only the cursor is taken from the link. The address itself is always our own, so the
    key can never be sent anywhere else.
    """
    if not isinstance(link, str) or not link.strip():
        return None
    link = link.strip()
    if "=" in link or "/" in link or "?" in link:
        # Usually a whole address; a bare "pageCursor=2&..." is understood too.
        bare = "?" not in link and "://" not in link
        query = urllib.parse.parse_qs(link if bare else urllib.parse.urlsplit(link).query)
        values = [v for k, vs in query.items() if k.lower() == "pagecursor" for v in vs]
        link = values[0].strip() if values else ""
    return link if re.fullmatch(r"[A-Za-z0-9._~-]{1,120}", link) else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key to another address, so it is refused."""

    def redirect_request(self, *args, **kwargs):
        return None


def _get_page(url, key):
    """One page: (body, value of the x-next header). Errors never repeat the address or any header."""
    headers = {"User-Agent": AGENT, "Accept-Encoding": "gzip", "Accept": "application/json",
               "X-Response-MediaType": "application/json", "Ocp-Apim-Subscription-Key": key}
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=25) as r:
            body = r.read(PAGE_LIMIT + 1)
            link = r.headers.get("x-next")
            packed = r.headers.get("Content-Encoding") == "gzip"
    except urllib.error.HTTPError as e:
        e.close()
        raise IOError(f"HTTP {e.code} from {HOST}") from None
    except urllib.error.URLError as e:
        raise IOError(f"could not reach {HOST}: {e.reason}") from None
    except Exception as e:
        # Some library errors quote the header they choked on. Only the kind of error is passed on.
        raise IOError(f"could not read {HOST}: {type(e).__name__}") from None
    if len(body) > PAGE_LIMIT:
        raise IOError("reply too large")
    if packed or body[:2] == b"\x1f\x8b":
        body = _unpack(body)
    return body, link


def _unpack(body):
    """Gunzip, but never to more than UNPACKED_LIMIT bytes (a small packed reply can unpack to a huge one)."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as f:
            out = f.read(UNPACKED_LIMIT + 1)
    except Exception:
        raise IOError("reply could not be unpacked") from None
    if len(out) > UNPACKED_LIMIT:
        raise IOError("reply too large")
    return out


# ---------- reading the reply ----------

def _pages(raw):
    """The page bodies in order, and a note for each way the list may be incomplete."""
    if isinstance(raw, (bytes, bytearray)):
        return [bytes(raw)], []
    if isinstance(raw, dict):
        names = sorted(k for k in raw if isinstance(k, str) and k.startswith("page"))
        if names and all(isinstance(raw[k], (bytes, bytearray)) for k in names):
            notes = [note for flag, note in (("more", NOTE_PAGES), ("unread", NOTE_LINK)) if raw.get(flag)]
            return [bytes(raw[k]) for k in names], notes
    raise core.Bad("nothing to read")


def _payload(body):
    """The D2Payload part of one page, or Bad if this is not the closures feed."""
    try:
        text = body.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        raise core.Bad("the reply is not text") from None
    if not text:
        raise core.Bad("the reply is empty")
    if text[0] == "<":
        raise core.Bad("the reply is a web page or XML, not JSON")
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        raise core.Bad("the reply is not JSON") from None
    payload = doc.get("D2Payload") if isinstance(doc, dict) else None
    if not isinstance(payload, dict):
        said = core.clean(doc.get("message"), 80) if isinstance(doc, dict) else ""
        raise core.Bad("the reply is not the closures feed" + (f" (it says: {said})" if said else ""))
    return payload


def _many(x):
    """A list, whether the feed gave a list, a single item or nothing."""
    if isinstance(x, list):
        return x
    return [] if x is None else [x]


def _dig(d, *names):
    """d[a][b][c], or None as soon as something is missing."""
    for n in names:
        if not isinstance(d, dict):
            return None
        d = d.get(n)
    return d


def _time(s):
    """An aware UTC time from the feed's text, or None."""
    if not isinstance(s, str) or not re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", s.strip()):
        return None
    try:
        return core.parse_iso(s)
    except (ValueError, OverflowError):   # OverflowError: year 1 or 9999 pushed over the edge by its time zone
        return None


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool)


def _closure(record, situation):
    """The facts we need from one record, or None if it cannot be read."""
    body = record.get("sitRoadOrCarriagewayOrLaneManagement") if isinstance(record, dict) else None
    if not isinstance(body, dict):
        return None
    status = _dig(body, "validity", "validityStatus")
    span = _dig(body, "validity", "validityTimeSpecification")
    start = _time(_dig(span, "overallStartTime"))
    if not isinstance(status, str) or start is None:
        return None
    end = _dig(span, "overallEndTime")
    if end is not None:
        end = _time(end)
        if end is None:          # an end time we cannot read: we could not tell if it is over
            return None
    stretches = _stretches(body.get("locationReference"))
    if not stretches:
        return None
    seen = [t for t in (start, _time(body.get("situationRecordVersionTime")), _time(situation.get("situationVersionTime"))) if t]
    kind = _dig(body, "roadOrCarriagewayOrLaneManagementType", "value")
    # "advisory" is a suggestion, and "riskOf"/"improbable" is not something that has happened.
    must, chance = body.get("complianceOption"), body.get("probabilityOfOccurrence")
    advisory = ((isinstance(must, str) and must.lower() != "mandatory")
                or (isinstance(chance, str) and chance.lower() not in ("certain", "probable")))
    return {
        "status": status.lower(), "start": start, "end": end, "updated": max(seen),
        "type": kind.lower() if isinstance(kind, str) else "",
        "contraflow": _dig(body, "roadOrCarriagewayOrLaneManagementExtensionG", "hasContraFlow") is True,
        "advisory": advisory,
        "stretches": stretches,
    }


def _is_live(c, now):
    """Is this closure in force at this moment?"""
    if c["start"] > now:
        return False
    if c["end"] is not None:
        # "active" lingers for a week after the end, so the end time decides.
        return c["end"] > now and c["status"] in ("active", "definedbyvaliditytimespec")
    # No end given: believe it only while "active" and started or renewed in the last 90 minutes.
    return c["status"] == "active" and now - c["updated"] <= FRESH


def _stretches(ref):
    """Each separate place in a record: (description, points or None if broken, every lane shut?, slip or link road?)."""
    if not isinstance(ref, dict):
        return []
    group = ref.get("locLocationGroupByList")
    items = _many(group.get("locationContainedInGroup")) if isinstance(group, dict) else [ref]
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        line, point = item.get("locLinearLocation"), item.get("locPointLocation")
        if isinstance(line, dict):
            where, points = line, _line_points(line)
        elif isinstance(point, dict):
            where, points = point, _one_point(point)
        else:
            continue
        extra = where.get("supplementaryPositionalDescription")
        extra = extra if isinstance(extra, dict) else {}
        out.append((extra.get("locationDescription"), points, _all_lanes_shut(extra.get("carriageway")),
                    _side_road(extra.get("carriageway"))))
    return out


_SIDE_KINDS = re.compile(r"slip|connecting|link|feeder|parallel|roundabout|service", re.I)
_SIDE_WORDS = re.compile(r"slip|link road|\bexit\b|\bentry\b|roundabout|\bservices\b|\bspur\b", re.I)


def _side_road(carriageways):
    """Does the feed say this is ONLY a slip road, link road or roundabout, with no main carriageway listed?"""
    entries = [c for c in _many(carriageways) if isinstance(c, dict)]
    for c in entries:
        kind = _dig(c, "carriageway")
        words = [w for w in (_dig(kind, "value"), _dig(kind, "extendedValueG")) if isinstance(w, str)]
        if not any(_SIDE_KINDS.search(w) for w in words):
            return False
    return bool(entries)


def _in_britain(lat, lng):
    return 49.0 < lat < 61.0 and -9.0 < lng < 3.0


def _line_points(line):
    """[(lat, lng), ...] from a posList ("lat lng lat lng ..."), or None if it is not sound."""
    shape = _dig(line, "gmlLineString", "locGmlLineString")
    text = _dig(shape, "posList")
    if not isinstance(text, str) or _dig(shape, "srsDimension") not in (None, 2):
        return None
    try:
        nums = [float(x) for x in text.split()]
    except ValueError:
        return None
    if not nums or len(nums) % 2:
        return None
    points = list(zip(nums[0::2], nums[1::2]))
    return points if all(_in_britain(*p) for p in points) else None


def _one_point(point):
    at = _dig(point, "pointByCoordinates", "pointCoordinates")
    lat, lng = _dig(at, "latitude"), _dig(at, "longitude")
    ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lat, lng))
    return [(float(lat), float(lng))] if ok and _in_britain(lat, lng) else None


def _all_lanes_shut(carriageways):
    """True: every lane is shut. False: at least one runs. None: the record does not say enough.

    The lane counts decide: at least one lane restricted and no lane left running. Some
    records list only the lanes that are affected, so "every listed lane is closed" is
    not enough by itself. A listed lane that is not closed always means no.
    """
    entries = [c for c in _many(carriageways) if isinstance(c, dict)]
    if not entries:
        return None
    sure = True
    for c in entries:
        for lane in _many(c.get("lane")):
            state = _dig(lane, "laneExtensionG", "impactOnLanes", "impactExtensionG", "lanesStatus")
            if not (isinstance(state, str) and state.lower() == "closed"):
                return False
        shut = _dig(c, "carriagewayExtensionG", "impactOnCarriageway", "numberOfLanesRestricted")
        running = _dig(c, "carriagewayExtensionG", "impactOnCarriageway", "numberOfOperationalLanes")
        if _whole(running) and running != 0:
            return False
        if not (_whole(running) and _whole(shut) and shut >= 1):
            sure = False
    return True if sure else None


def _middle(points):
    n = len(points)
    return sum(p[0] for p in points) / n, sum(p[1] for p in points) / n


_ROAD = re.compile(r"\b[AM]\d{1,4}(?:\(M\))?(?![0-9A-Za-z])")
_LEAD = re.compile(
    r"^([AM]\d{1,4}(?:\(M\))? (?:(?:north|south|east|west)bound|anti-?clockwise|clockwise)) "
    r"((?:between|within|at|from|near|after|before) .+)$", re.I)


_NOT_SHUT = re.compile(r"\blanes?\s+(\d|one|two|three|four|five|closed|closures?)\b|\b(re-?)?open(ed|s)?\b", re.I)


def message(description):
    """'M62 eastbound between J10 and J11' -> 'M62 eastbound closed between J10 and J11 (live closure, ...)'.

    Nothing that changes from one run to the next (no clock times) goes in, so the same
    closure keeps the same row. None if the place cannot be said clearly in 140 characters.
    """
    text = core.clean(description, 200).rstrip(" .") if isinstance(description, str) else ""
    if not text or not _ROAD.search(text) or "hard shoulder" in text.lower():
        return None
    # "M6" by itself says nothing useful, and words about single lanes or an open road
    # do not belong in a message that says "closed".
    if len(text.split()) < 4 or _NOT_SHUT.search(text):
        return None
    text = text[0].upper() + text[1:]
    if not re.search(r"\bclosed\b", text, re.I):
        m = _LEAD.match(text)
        text = f"{m.group(1)} closed {m.group(2)}" if m else f"{text} closed"
    for tail in (LONG_TAIL, SHORT_TAIL):
        if len(text) + len(tail) <= 140:
            return text + tail
    return None


if __name__ == "__main__":
    # The sample is invented and dated in the past, so an ordinary --samples run rightly
    # shows nothing live. This prints what it gives at the moment the sample was "published".
    src = NhLive()
    raw = src.sample()
    then = core.parse_iso(json.loads(raw)["D2Payload"]["publicationTime"])
    result = src.parse(raw, then)
    print("as of", core.uk_stamp(then), "UK time:")
    for row in result["ROADS"]:
        print("  ", core.key(row))
    for note in result.get("_notes", []):
        print("note:", note)
