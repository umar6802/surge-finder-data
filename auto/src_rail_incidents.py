"""Train disruption around Manchester, Liverpool and Preston, from National Rail Enquiries.

What it is
    The "Knowledgebase Incidents data" product on the Rail Data Marketplace
    (raildata.org.uk): one XML file, about 3 MB, holding every current and planned
    incident in Great Britain (Incidents XML version 5.0). It needs a free key, kept in
    the GitHub secret RAIL_INCIDENTS_KEY. The address can be changed with
    RAIL_INCIDENTS_URL if the marketplace shows a different one.

Licence and credit
    Open licence, free, may be passed on. The licence asks for a credit to the publisher
    and for the content to be left as it is, so each message here is the feed's own
    Summary line, only trimmed to fit (with "Trains: " put in front when the line never
    says train). Credit: "National Rail Enquiries / Rail Delivery Group".

What it gives the site
    TR rows, at most 10: live problems first, then planned work that takes trains away
    (buses instead of trains, no trains, a closed line, a strike, a reduced service).

Limits
    - The address and the "x-apikey" header are taken from other users' notes, not from the
      official pages, which sit behind sign-in. They are unconfirmed until a key exists.
    - Planned work is dated in whole days. The time of day is only in the words ("late
      night", "until 09:25", "after 9pm", "the last trains"), so the hours used here are
      careful guesses from those words. A time that cannot be placed ("until midnight", one
      named train, two spells on different days) leaves the work out.
    - Places are found by name. An incident is used when its Summary names a place of ours.
      If the Summary pins the problem to somewhere else it is left out, even when the trains
      affected start from our stations. If the Summary names no place at all (a strike
      notice, say) the places come from the list of routes affected.
    - Only Northern, TransPennine Express, Avanti West Coast, Merseyrail, Transport for
      Wales, East Midlands Railway and CrossCountry. No trams. (London Northwestern, which
      runs Liverpool to Birmingham, is not on the list.)
    - A live incident is shown from its start time for as long as the feed lists it as open,
      with a short end time that keeps moving forward: on the hour, one to two hours after
      the last check, so its row changes about once an hour (or the feed's own end time, when
      that is sooner). Minor delays are shown too, at a low weight.
      One with no end time is dropped a day after its last update, or three hours after its
      own "expected until ..." time, in case nobody marked it as cleared.
    - An unplanned closure that is already a day old and has a published end more than a day
      away is given an end at 04:00 the next morning instead, so its row changes once a day
      and not every hour for weeks. In its first day and its last it moves hourly like any other.
    - Planned work is only shown on the days its words name: "on Sunday 3 and Sunday 10
      January", "on Sundays", "Monday to Thursday nights", "at weekends", "on Boxing Day".
      Words that cannot be matched to a day inside the feed's dates leave the work out.
    - Notices that are not about trains running (lifts, ticket offices and machines, car
      parks, websites) are left out.
    - When unsure, the incident is left out.
"""
import datetime as D
import html
import re
import xml.etree.ElementTree as ET

from . import core, places
from .base import Source, get

URL = "https://api1.raildata.org.uk/1010-knowlegebase-incidents-xml-feed1_0/incidents.xml"
CREDIT = "National Rail Enquiries / Rail Delivery Group"

OPERATORS = frozenset({"NT", "TP", "VT", "ME", "AW", "EM", "XC"})
MAX_ROWS = 10                       # most rows this source ever gives
PER_INCIDENT = 3                    # most rows from one piece of planned work (three nights)
MAX_ZONES = 8
AHEAD = D.timedelta(days=4)         # how far ahead planned work is listed
STALE = D.timedelta(hours=24)       # an open live incident nobody has touched for this long is dropped
GRACE = D.timedelta(hours=3)        # ... or whose own "expected until 14:00" ran out this long ago
MIN_INCIDENTS = 50                  # the national file always holds hundreds (925 when it was first read)
LONG_RUNNING = D.timedelta(hours=24)   # an unplanned closure this old, with this long still to go, is a standing one
BLOCKED_HOSTS = ("nationalrail.co.uk",)   # the keyless copy there is not licensed for this use
DAY_START, DAY_END = "05:00", "23:59"   # the "whole operating day" when the words give no hours

# Words that mean trains are really taken away. "Amended" alone is not enough.
_LOSS = re.compile(
    r"bus(?:es)? (?:will )?replac|replacement bus|rail replacement"
    r"|\bno\b(?! (?:change|changes|alteration|alterations|longer)\b)(?: [\w&'/-]+){0,4}? (?:trains?|services?)\b"
    r"|\bclosed\b|\bclosures?\b|lines? (?:is |are )?blocked|\bsuspended\b"
    r"|\bstrikes?\b|industrial action"
    r"|not running|(?:will|do|does) not run|not be running"
    r"|reduced (?:[\w&'-]+ ){0,3}?(?:services?|timetable|trains?)|fewer trains"
    r"|cancell?ed\b|cancellations?", re.I)
# Things at a station that can be closed without any train being lost.
_NOT_TRAINS = re.compile(
    r"ticket office|booking office|car park|\blifts?\b|escalator|toilet|waiting room|footbridge|subway"
    r"|ticket (?:vending )?machines?|\bwebsites?\b|\bapps?\b|phone lines?|contact centre"
    r"|information screens?|departure (?:boards?|screens?)|wi-?fi\b|catering|first class|seat reservations?"
    r"|cycle (?:hub|storage|parking)", re.I)
# The summary itself says it is over.
_OVER = re.compile(r"lines? (?:have |has )?(?:now )?reopened|normal service|running normally|(?:has|have) now ended", re.I)
# Words about the day the summary was written ("until the end of the day").
_SAME_DAY = re.compile(r"end of (?:the )?day|end of service|rest of the day|\btoday\b|\btonight\b|this (?:morning|afternoon|evening)", re.I)
_STRIKE = re.compile(r"(?<!lightning )\bstrikes?\b|industrial action", re.I)

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september",
           "october", "november", "december")
_WD = "|".join(_WEEKDAYS)
_DAY_NUMBER = r"(\d{1,2})(?:st|nd|rd|th)?\b(?![:.]\d)"       # "30" or "30th", but not the 09 of "09:50"
_NAMED_DAY = re.compile(
    r"(?:\b(until|till)\s+)?\b(" + _WD + r")\s+" + _DAY_NUMBER + r"(?:\s+(" + "|".join(_MONTHS) + r")\b)?", re.I)
# A weekday with no day number after it: "on Sundays", "Monday to Thursday nights".
_BARE_DAY = re.compile(r"\b(" + _WD + r")s?\b(?!\s+" + _DAY_NUMBER + r")", re.I)
_BARE_DAYS_RUN = re.compile(
    r"\b(" + _WD + r")s?\s+(?:to|until|till|through to|-)\s+(" + _WD + r")s?\b(?!\s+" + _DAY_NUMBER + r")", re.I)
# "A Sunday service will run" names a timetable, not a day.
_TIMETABLE_DAY = re.compile(r"\b(?:" + _WD + r")s?\s+(?:service|timetable)s?\b", re.I)
# Words in front of a named day that make it one end of a run of days ("from Monday 28 to Wednesday 30").
_RUN_OF_DAYS = re.compile(r"(?:\b(?:from|since|to|until|till|through|between)|-)\s*$", re.I)
_HOLIDAYS = (("christmas eve", 12, 24), ("christmas day", 12, 25), ("boxing day", 12, 26),
             ("new year's eve", 12, 31), ("new years eve", 12, 31), ("new year's day", 1, 1), ("new years day", 1, 1))
_DATE_WORDS = re.compile(
    r"\b(?:" + "|".join(_WEEKDAYS + _MONTHS) + r"|christmas|boxing|new year(?:'s)?|easter|good|bank holiday|eve|day)\b", re.I)
# Names that start with a capital letter but are not places.
_OPERATOR_WORDS = re.compile(
    r"\b(?:Northern(?: Trains| Rail)?|TransPennine(?: Express)?|TPE|Avanti(?: West Coast)?|Merseyrail|Transport for Wales|TfW"
    r"|East Midlands Railway|EMR|CrossCountry|Cross Country|National Rail|Network Rail|RMT|ASLEF|TSSA|Unite)\b")
# "between Leeds", "at Carlisle", "in the Nottingham area": the summary pins the problem to a place.
_SOMEWHERE = re.compile(
    r"\b(?:between|at|through|via|near|around|towards|across|throughout|in|on the|from|to|to\s*/\s*from|to and from)"
    r"\s+(?:the\s+)?[A-Z]")
# Any other word with a capital letter is taken to be a name (a place, a line, a storm) unless it is one
# of these ordinary words, which summaries often start with.
_NAME = re.compile(r"\b[A-Z][a-z]{2,}\b")
_ORDINARY = frozenset(
    "a action additional all altered amended an and bus buses cancellations cancelled changes check cleared customers "
    "delays disruption do due early emergency engineering evening expected fewer following from further heavy industrial "
    "late limited line lines major many minor morning most nationwide night no ongoing overnight passengers planned please "
    "poor possible rail railway reduced replacement residual revised service services severe short signalling significant "
    "some speed staff station stations strike strikes the there this ticket tickets timetable today tomorrow tonight train "
    "trains travel until update updated urgent very walkout weather widespread "
    "advance autumn ban cold conditions conductors continued continuing crew drivers flooding forecast guards heat high "
    "hot ice important information leaf likely low members notice overtime rain reminder shortage snow spring summer "
    "temperatures union unions warning wind winds winter".split())

# Station names that look like places of ours but are not. places.zones_in_text would read
# "Burnley Manchester Road" as Manchester and "Southend Victoria" as Manchester Victoria.
_LOOKALIKES = (
    (re.compile(r"\bBurnley Manchester Road\b", re.I), "Burnley"),
    (re.compile(r"\b(?:London|Southend) Victoria\b|\bVictoria line\b", re.I), " "),
    (re.compile(r"\bBury St\.? Edmunds\b", re.I), " "),
    (re.compile(r"\bBolton[- ](?:up)?on[- ]Dearne\b|\bBolton[- ]le[- ]Sands\b|\bBolton Abbey\b", re.I), " "),
    (re.compile(r"\bPiccadilly line\b|\bPiccadilly Circus\b|\bAshton Gate\b", re.I), " "),
    (re.compile(r"\bPreston Park\b|\bEccles Road\b|\bSt\.? James Street\b", re.I), " "),
    # Radcliffe and Leigh have no railway station in our area: in rail news they are in Nottinghamshire, Kent or Essex.
    (re.compile(r"\bRadcliffe\b|\bLeigh\b", re.I), " "),
)

_CLOCK = r"(\d{1,2})[:.](\d\d)\b"
_ABOUT = r"(?:approximately |approx\.? |around |about )?"
_BETWEEN_TIMES = re.compile(r"\bbetween " + _ABOUT + _CLOCK + r" and " + _ABOUT + _CLOCK)
_FROM_TIME = re.compile(r"\b(?:from|after) " + _ABOUT + r"(?:" + _CLOCK + r"|(?:12 )?(?:noon|midday)\b)")
_UNTIL_TIME = re.compile(r"\b(?:until|till|before|up to) " + _ABOUT + r"(?:" + _CLOCK + r"|(?:12 )?(?:noon|midday)\b)")
_ANY_TIME = re.compile(r"\b\d{1,2}[:.]\d\d\b")
_AM_PM = re.compile(r"\b(\d{1,2})(?:[:.](\d\d))?\s?([ap])\.?m\b")
# Times of day this module cannot place safely: "midnight", "2130 hrs".
_ODD_TIME = re.compile(r"\bmidnight\b|\b\d{3,4}\s?(?:hrs|hours)\b")


class RailIncidents(Source):
    id = "rail_incidents"
    label = "Train disruption"
    group = "live"
    needs = ("RAIL_INCIDENTS_KEY",)
    sample_file = "rail_incidents.xml"

    def fetch(self, env):
        # One request for the whole file. The key is never put in an error message.
        key = (env.get("RAIL_INCIDENTS_KEY") or "").strip()
        if not re.fullmatch(r"[\x21-\x7e]{8,300}", key):
            raise IOError("RAIL_INCIDENTS_KEY is missing or is not a plain key")
        url = (env.get("RAIL_INCIDENTS_URL") or URL).strip()
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::\d+)?/[\x21-\x7e]*", url):
            raise IOError("RAIL_INCIDENTS_URL must be a plain https address")
        host = url.split("/")[2].split(":")[0].lower().rstrip(".")
        if any(host == h or host.endswith("." + h) for h in BLOCKED_HOSTS):
            raise IOError("RAIL_INCIDENTS_URL points at a site this updater is not allowed to read")
        try:
            return get(url, headers={"x-apikey": key})
        except Exception as e:
            if key in str(e):
                raise IOError("the rail incidents request failed") from None
            raise

    def parse(self, raw, now):
        incidents = _incidents(raw)
        today = core.uk(now).date()
        live, planned, notes = [], [], []
        for inc in incidents:
            if inc["cleared"] or inc["summary"].lower().startswith("cleared") or _OVER.search(inc["summary"]):
                continue
            if not OPERATORS & set(inc["operators"]):
                continue
            if _NOT_TRAINS.search(inc["summary"]):      # a lift, a ticket office, a website: not trains
                continue
            try:
                spans = _planned_spans(inc, now) if inc["planned"] else _live_spans(inc, now)
                if not spans:
                    continue
                zones = _zones(inc)
                if not zones:
                    # Worth a line for the maintainer: a strike on one of our operators that could not be placed.
                    if _STRIKE.search(inc["summary"]) and not _pinned_elsewhere(inc):
                        notes.append("a strike notice names no place of ours, so it was left out: " + _fit(inc["summary"], 110))
                    continue
                message = _message(inc["summary"])
                made = [places.tr_row(start, end, zones, message, weight) for start, end, weight in spans]
            except (ValueError, OverflowError):         # a date that cannot be worked with: skip the one record
                continue
            (planned if inc["planned"] else live).extend(r for r in made if r and core.ROW_OK["TR"](r, today))
        # Live problems first, the worst at the top. Then planned work in the order it starts.
        live.sort(key=lambda r: (r[4], r[1], r[2]))
        live.sort(key=lambda r: r[0], reverse=True)      # the newest first among equals
        live.sort(key=lambda r: -r[3])
        planned.sort(key=lambda r: (r[0], -r[3], r[4], r[1], r[2]))
        rows = []
        for r in live + planned:
            if r not in rows:
                rows.append(r)
        out = {"TR": rows[:MAX_ROWS]}
        if notes:
            out["_notes"] = sorted(set(notes))[:3]
        return out


# ---------- reading the file ----------

def _incidents(raw):
    """Every readable incident in the file, one per incident number, in a fixed order."""
    if not isinstance(raw, (bytes, bytearray)) or not raw.strip():
        raise core.Bad("rail incidents: empty reply")
    raw = bytes(raw)
    if raw.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] != b"<":
        raise core.Bad("rail incidents: the reply is not XML")
    # The real feed has no document type or entities. A web page (or anything tricky) has.
    if re.search(rb"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I):
        raise core.Bad("rail incidents: the reply is a web page or has a document type, not the feed")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise core.Bad("rail incidents: the reply is not readable XML") from None
    if _local(root.tag) != "Incidents":
        raise core.Bad("rail incidents: the top element is not Incidents")
    found = [el for el in root if _local(el.tag) == "PtIncident"]
    if len(found) < MIN_INCIDENTS:
        raise core.Bad(f"rail incidents: only {len(found)} incidents, the real file has hundreds")
    best, odd = {}, 0
    for el in found:
        inc = _read(el)
        if inc is None:
            odd += 1
            continue
        # The same incident can be listed twice. Keep the newest copy; between equals a cleared copy wins,
        # and the choice never depends on the order in the file.
        old = best.get(inc["id"])
        if old is None or _rank(inc) > _rank(old):
            best[inc["id"]] = inc
    if odd * 2 > len(found):
        raise core.Bad(f"rail incidents: {odd} of {len(found)} incidents could not be read")
    return [best[k] for k in sorted(best)]


def _rank(inc):
    version, changed_text = inc["version"]
    return (int(version) if version.isdigit() and len(version) < 30 else -1,
            inc["changed"] or D.datetime.min.replace(tzinfo=core.UTC), changed_text,
            inc["cleared"], inc["summary"], inc["start"], inc["end"] or inc["start"], inc["planned"],
            sorted(inc["operators"]), inc["routes"])


def _local(tag):
    """Element name without its namespace."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _find(el, *names):
    for name in names:
        el = next((c for c in el if _local(c.tag) == name), None)
        if el is None:
            return None
    return el


def _text(el, *names):
    found = _find(el, *names)
    return (found.text or "").strip() if found is not None else ""


def _when(text):
    try:
        return core.parse_iso(text) if text else None
    except (ValueError, OverflowError):
        return None


def _plain(text, n):
    """Feed text (sometimes HTML) as one line of plain words."""
    return core.clean(html.unescape(text), n)


def _read(el):
    """One PtIncident as a dictionary, or None if it lacks what every incident has."""
    number = _text(el, "IncidentNumber")
    summary = _plain(_text(el, "Summary"), 400)
    planned = _text(el, "Planned").lower()
    start = _when(_text(el, "ValidityPeriod", "StartTime"))
    end_text = _text(el, "ValidityPeriod", "EndTime")
    end = _when(end_text)
    if not number or not summary or planned not in ("true", "false") or start is None or (end_text and end is None):
        return None
    if not 2000 <= start.year <= 2200:                  # a date from the year 1 is not a real incident
        return None
    affects = _find(el, "Affects")
    operators, names = [], []
    if affects is not None:
        for c in affects.iter():
            if _local(c.tag) == "OperatorRef" and c.text:
                operators.append(c.text.strip().upper())
            elif _local(c.tag) == "OperatorName" and c.text:
                names.append(c.text.strip())
    changed_text = _text(el, "ChangeHistory", "LastChangedDate")
    return {
        "id": number, "summary": summary, "planned": planned == "true", "start": start, "end": end,
        "changed": _when(changed_text), "version": (_text(el, "Version"), changed_text),
        "cleared": _text(el, "ClearedIncident").lower() == "true",
        "operators": operators, "operator_names": names,
        "routes": _plain(_text(el, "Affects", "RoutesAffected"), 6000),
    }


# ---------- where ----------

def _our_places(text):
    for pattern, swap in _LOOKALIKES:
        text = pattern.sub(swap, text)
    return places.zones_in_text(text)


def _zones(inc):
    """Area codes for an incident, or [] when it is not clearly about our area."""
    here = _our_places(inc["summary"])
    if here:
        return here[:MAX_ZONES]
    # No place of ours in the summary. If it names some other place, the problem is elsewhere.
    if _pinned_elsewhere(inc):
        return []
    # A notice for a whole operator (a strike, say): use the routes it lists.
    return _our_places(inc["routes"])[:MAX_ZONES]


def _pinned_elsewhere(inc):
    """Does the summary tie the problem to a named place ("between Leeds and York", "at Carlisle")?"""
    bare = inc["summary"]
    for name in inc["operator_names"]:
        bare = bare.replace(name, " ")
    bare = _DATE_WORDS.sub(" ", _OPERATOR_WORDS.sub(" ", bare))
    if _SOMEWHERE.search(bare):
        return True
    # "Storm Amy affecting Wales", "Huddersfield station closed": a name with no "at" or "between" in front.
    return any(w.lower() not in _ORDINARY for w in _NAME.findall(bare))


# ---------- when: live incidents ----------

def _live_spans(inc, now):
    """[(start, end, weight)] for an unplanned incident that is going on right now, else []."""
    start, end = inc["start"], inc["end"]
    if start > now:
        return []
    if end is not None:
        if end <= now:
            return []
    elif inc["changed"] is None or now - inc["changed"] > STALE or _estimate_ran_out(inc, now):
        return []
    if not _named_days_fit(inc["summary"], now):
        return []
    weight = places.tr_weight(inc["summary"])
    if end is not None and now - start >= LONG_RUNNING and end - now >= LONG_RUNNING:
        # A standing closure with a published end. Its row ends at 04:00 tomorrow, so it changes once a day.
        return [(start, min(end, _next_early_morning(now)), weight)]
    # A short end time, on the hour, that moves forward while the feed still lists the incident.
    stamp = places.rolling_end(now, end)
    return [(start, core.from_uk(stamp[:10], stamp[11:]), weight)]


def _next_early_morning(now):
    """The next 04:00 UK time that is at least two hours away."""
    day = core.uk(now).date()
    while True:
        at = core.from_uk(day.isoformat(), "04:00")
        if at - now >= D.timedelta(hours=2):
            return at
        day += D.timedelta(days=1)


def _estimate_ran_out(inc, now):
    """True when an open incident's own estimate ("expected until 14:00") passed hours ago with no update."""
    text = inc["summary"].lower()
    written = core.uk(inc["changed"]).date()
    if _SAME_DAY.search(text) and core.uk(now - D.timedelta(hours=4)).date() > written:
        return True
    times = [_hm(m.group(1), m.group(2)) if m.group(1) else "12:00" for m in _UNTIL_TIME.finditer(text)]
    if len(times) != 1 or not times[0]:
        return False
    expected = core.from_uk(written.isoformat(), times[0])
    if expected < inc["changed"]:       # "until 01:00", written late in the evening
        expected = core.from_uk((written + D.timedelta(days=1)).isoformat(), times[0])
    return now > expected + GRACE


def _named_days_fit(summary, now):
    """False when the summary is about named days and today is not one of them.

    A notice can be published long before the day it is about ("... on Thursday 31 December").
    """
    today = core.uk(now).date()
    named = []
    for m in _NAMED_DAY.finditer(summary):
        day = _resolve_day(m.group(2), int(m.group(3)), m.group(4), today)
        if day:
            named.append((day, bool(m.group(1))))
    if not named:
        return True
    first, runs_until_then = min(named)
    last = max(named)[0]
    if core.uk(now - D.timedelta(hours=4)).date() > last:
        return False
    return today >= first or runs_until_then


def _resolve_day(weekday, number, month, today):
    """The date nearest to today that is that weekday and day of the month, or None."""
    wd = _WEEKDAYS.index(weekday.lower())
    mo = _MONTHS.index(month.lower()) + 1 if month else None
    best = None
    for offset in range(-60, 200):
        d = today + D.timedelta(days=offset)
        if d.day == number and d.weekday() == wd and (mo is None or d.month == mo):
            if best is None or abs(offset) < abs((best - today).days):
                best = d
    return best


# ---------- when: planned work ----------

def _planned_spans(inc, now):
    """[(start, end, weight)] for planned work that takes trains away in the next four days."""
    summary = inc["summary"]
    if inc["end"] is None or not _LOSS.search(summary) or _NOT_TRAINS.search(summary):
        return []
    first, last, whole_days = _work_days(inc)
    if last < first:
        return []
    horizon = now + AHEAD
    weight = places.tr_weight(summary)
    low = round(weight * 2 / 3, 2)
    hours = _hours(summary, several_days=first != last)
    if hours == "unclear":
        return []
    # Which of the days the words are about. None means every day the feed gives.
    wanted = _day_test(summary)
    if wanted is not None and (last - first).days <= 60 and all(
            wanted(first + D.timedelta(days=i)) for i in range((last - first).days + 1)):
        wanted = None
    if hours:
        return _daily_spans(first, last, hours, now, horizon, weight, wanted)
    if wanted is not None and whole_days:
        # Whole days, but only some of them: one row for each of those days.
        return _daily_spans(first, last, [(DAY_START, DAY_END, False)], now, horizon, low, wanted)

    # No hours in the words: one row for the whole of the days, at a lower weight.
    # It ends at the close of the last full day inside the four days, so the row only changes once a day.
    last_shown = core.uk(now + AHEAD - D.timedelta(days=1)).date()
    cap = core.from_uk(last_shown.isoformat(), DAY_END)
    if whole_days:
        start = core.from_uk(first.isoformat(), DAY_START)
        end = core.from_uk(min(last, last_shown).isoformat(), DAY_END)
    else:
        # Unusual: the feed gave real clock times, so use them.
        start, end = inc["start"], min(inc["end"], cap)
        if inc["end"] - inc["start"] <= D.timedelta(hours=24):
            low = weight
    if end <= now or start >= end or start >= horizon:
        return []
    return [(start, end, low)]


def _work_days(inc):
    """(first day, last day, True when the feed gave whole days and not clock times) for planned work.

    Whole days run from 00:00 to 23:59 (or to 00:00 on the last day). The feed writes them in UK time;
    if it ever wrote them in UTC during summer time they would look like 01:00 to 00:59 the next
    day, so both readings are tried before the times are taken as real clock times.
    """
    for zone in (core.UK, core.UTC):
        a, b = inc["start"].astimezone(zone), inc["end"].astimezone(zone)
        if a.strftime("%H:%M") == "00:00" and b.strftime("%H:%M") in ("23:59", "00:00"):
            return a.date(), b.date(), True
    return core.uk(inc["start"]).date(), core.uk(inc["end"]).date(), False


def _day_test(summary):
    """A check "is this day one the words are about?", or None when the words do not narrow the days.

    "on Sunday 3 and Sunday 10 January" means those two days only, even though the feed's dates run
    from the 3rd to the 10th. "from Monday 28 to Wednesday 30" is a run of days and narrows nothing.
    "on Sundays", "Monday to Thursday nights" and "at weekends" keep those days of the week.
    """
    text = _TIMETABLE_DAY.sub(" ", summary.lower())
    weekdays = set()
    for m in _BARE_DAYS_RUN.finditer(text):
        a, b = _WEEKDAYS.index(m.group(1)), _WEEKDAYS.index(m.group(2))
        weekdays.update((a + i) % 7 for i in range((b - a) % 7 + 1))
    rest = _BARE_DAYS_RUN.sub(" ", text)
    weekdays.update(_WEEKDAYS.index(m.group(1)) for m in _BARE_DAY.finditer(rest))
    if re.search(r"\bweekends?\b", rest):
        weekdays.update((5, 6))
    if re.search(r"\bweek ?days?\b", rest):
        weekdays.update(range(5))
    listed, run = [], False
    for m in _NAMED_DAY.finditer(text):
        listed.append((_WEEKDAYS.index(m.group(2)), int(m.group(3)), _MONTHS.index(m.group(4)) + 1 if m.group(4) else None))
        run = run or bool(m.group(1)) or bool(_RUN_OF_DAYS.search(text[:m.start(2)]))
    for name, month, number in _HOLIDAYS:
        for m in re.finditer(r"\b" + name + r"\b", text):
            listed.append((None, number, month))
            run = run or bool(_RUN_OF_DAYS.search(text[:m.start()]))
    if run:
        listed = []
    if not weekdays and not listed:
        return None

    def wanted(day):
        if weekdays and day.weekday() not in weekdays:
            return False
        return not listed or any((wd is None or wd == day.weekday()) and number == day.day and month in (None, day.month)
                                 for wd, number, month in listed)
    return wanted


def _daily_spans(first, last, hours, now, horizon, weight, wanted=None):
    """The same hours on each day of the work: the next few that are still to finish."""
    lo = max(first, core.uk(now).date() - D.timedelta(days=1))
    hi = min(last, core.uk(horizon).date())
    spans = []
    day = lo - D.timedelta(days=1)
    while day < hi:
        day += D.timedelta(days=1)
        if wanted is not None and not wanted(day):
            continue
        for a, b, named in hours:
            overnight = b <= a
            # Hours given as clock times that run past midnight end on the work's last day.
            if overnight and not named and day == last and first != last and wanted is None:
                continue
            start = core.from_uk(day.isoformat(), a)
            if overnight and not named and (first == last or wanted is not None):
                # One day of work, or days picked out one by one: nothing is claimed for the morning after.
                end = core.from_uk(day.isoformat(), DAY_END)
            else:
                end = core.from_uk((day + D.timedelta(days=1) if overnight else day).isoformat(), b)
            if end > now and start < horizon:
                spans.append((start, end, weight))
    spans.sort()
    return spans[:PER_INCIDENT]


def _hours(summary, several_days=False):
    """The hours of the day the words point to.

    Returns a list of (from, to, named) clock times, [] when the words give no hours,
    or "unclear" when there is a time that cannot be understood (usually one named train).
    """
    t = _AM_PM.sub(_clock24, summary.lower())           # "9pm" and "9.30 pm" become 21:00 and 21:30
    if _ODD_TIME.search(t):
        return "unclear"
    frm, until = [], []
    m = _BETWEEN_TIMES.search(t)
    if m:
        frm.append(_hm(m.group(1), m.group(2)))
        until.append(_hm(m.group(3), m.group(4)))
        t = t[:m.start()] + " " + t[m.end():]
    first_from, first_until = _FROM_TIME.search(t), _UNTIL_TIME.search(t)
    if several_days and first_from and first_until and first_until.start() < first_from.start():
        # "until 09:25 on Saturday and after 21:00 on Sunday": two separate spells on different days.
        # Joining them up would claim the night in between, so this one is left out.
        return "unclear"
    for found, pattern in ((frm, _FROM_TIME), (until, _UNTIL_TIME)):
        for m in pattern.finditer(t):
            found.append(_hm(m.group(1), m.group(2)) if m.group(1) else "12:00")
        t = pattern.sub(" ", t)
    if _ANY_TIME.search(t) or None in frm or None in until:
        return "unclear"
    if until and not frm and min(until) == "00:00":     # "until 00:00": the start of the day or the end of it?
        return "unclear"

    # "the last two trains", "the first train", "first and last trains". ("First" alone can be part of a company name.)
    late = re.search(r"late[- ]night|late[- ]evening|overnight"
                     r"|\b(?:the|and) (?:last|final)\b[^.;:,]{0,40}?\b(?:trains?|services?|departures?)\b", t)
    early = re.search(r"early[- ]morning|\b(?:the first|first and last)\b[^.;:,]{0,40}?\b(?:trains?|services?|departures?)\b", t)
    rest = re.sub(r"late[- ]evening|early[- ]morning", " ", t)
    evening = re.search(r"\bevenings?\b", rest)
    morning = re.search(r"\bmornings?\b", rest)
    named = []
    if early:
        named.append(("04:30", "08:00", True))
    if morning:
        named.append(("05:00", "12:00", True))
    if re.search(r"\bafternoons?\b", rest):
        named.append(("12:00", "18:00", True))
    if evening and late:
        named.append(("19:00", "02:00", True))
    elif evening:
        named.append(("19:00", "01:00", True))
    elif late:
        named.append(("22:00", "02:00", True))
    if len(named) > 1 or not (frm or until):
        return named
    # A clock time in the words is better than a guess. With several, take the shortest span.
    a, b, is_named = named[0] if named else (DAY_START, DAY_END, False)
    if frm:
        a = max(frm)
    if until:
        b = min(until)
    if a == b:
        return "unclear"
    return [(a, b, is_named)]


def _hm(h, m):
    h, m = int(h), int(m)
    return "%02d:%02d" % (h, m) if h < 24 and m < 60 else None


def _clock24(m):
    """'9pm' -> '21:00'. A time that makes no sense becomes one that is refused later."""
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not 1 <= h <= 12 or mi > 59:
        return "99:99"
    return "%02d:%02d" % (h % 12 + (12 if m.group(3) == "p" else 0), mi)


# ---------- words ----------

def _fit(text, n):
    """The text as written, cut at a word with "..." when it is too long."""
    short = core.clean(text, n)
    if short and short != core.clean(text, 1000):
        short = core.clean(text, n - 3) + "..."
    return short


def _message(summary):
    """The feed's own summary line. The site only shows lines that say train or tram."""
    msg = _fit(summary, 140)
    if not re.search(r"train|tram", msg, re.I):
        msg = "Trains: " + _fit(summary, 132)
    return msg
