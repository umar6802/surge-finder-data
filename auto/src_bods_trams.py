"""Metrolink tram closures, from the Bus Open Data Service disruptions feed.

What it is: the Department for Transport's Bus Open Data Service (BODS) publishes one
national file of public transport disruptions in SIRI-SX XML, rebuilt about every
minute. Transport for Greater Manchester (TfGM) enters Metrolink notices into it,
for example "no trams will operate between Deansgate-Castlefield and Exchange Square".

Licence: Open Government Licence v3.0. Credit: "Bus Open Data Service (DfT), TfGM".
Contains public sector information licensed under the Open Government Licence v3.0.

How it is read:
- With the secret BODS_API_KEY, the documented API is used. Without it, the bulk file
  is used, which needs no account. Both give the same XML. One request per run.
- The key travels in the web address, and the bulk file redirects to a signed address,
  so no address is ever printed, logged or put in an error message.

What comes out: rows for the TR slot only, at most six, soonest first.

Limits (each one is a "leave it out" rule, because a wrong row is worse than none):
- Only TfGM records marked as tram. Bus records and other regions are ignored.
- Lift and escalator faults are ignored. So is anything whose title has a word starting
  with "test" (a real test entry sits in the live feed).
- A record is used only for date ranges that touch the next seven days. Records whose
  dates have all passed stay in the feed for weeks and are ignored.
- A record with no end date is used only while it is under way, was edited in the last
  48 hours and the feed itself is fresh (its time stamp is under 3 hours old). It gets a
  short end time, one to two hours after the check and on the hour. The end moves on once
  an hour while the record is still in the feed, so the alert runs out by itself if this
  updater stops. An unplanned record that is under way is treated the same way; if the
  feed gives an end time that comes sooner, that is used.
- A planned closure keeps the start and end the feed gives, changed from UTC to UK time.
- The text is read clause by clause. A clause must plainly say trams are not running
  somewhere (no trams, no service, suspended, not running, line or stop closed,
  replacement buses). It is not used if it could mean something else: "not affected",
  "not suspended", "no planned closures", "if", "may", "cancelled", "as normal", late or
  fewer trams ("not running on time"), one tram ("the 05:30 will not run"), or something
  other than trams being suspended (ticket checks, replacement buses).
- If any part of the notice says the closure is over or called off ("services have
  resumed", "the strike has been called off"), the whole notice is left out.
- If the notice gives clock times or says "each night", but the feed's dates cover more
  than 12 hours at a stretch, it is left out: the row would be shown at the wrong hours.
  "Start of service" and "end of service" go with whole days and are not clock times.
- If the text names days ("on Thursday 31 December", "this weekend", "on Sunday",
  "tonight") but the feed's dates start before the first of them or run on past the last,
  it is left out. Other publishers in this feed use the dates to mean "show this notice
  from now", so the two must agree.
- The area comes from the places named in the message itself, then the title and the
  stops ticked by the publisher, then other clauses that say trams are not running.
  The rest of the notice is not used: it mostly names where to go instead. "All lines"
  means every Metrolink area. If no area the site knows can be worked out, it is left out.
- The message is built from the publisher's own words, for example "No trams between
  Whitefield and Bury". When only one line's trams are named ("Airport line services are
  not running to Victoria") the publisher's clause is quoted instead of being shortened.
  If no short, plain message can be made, it is left out.
- Nothing in the feed so far shows that TfGM posts sudden line suspensions here, only
  planned closures. Treat this as a planned-closure feed until a live one has been seen.
- The same closure may already be in data.json, written by hand in other words. The
  shared rule (core.same_tr) takes two tram rows with overlapping hours and an area in
  common as one closure, and the row already in the file wins. It knows a tram row by the
  word "tram" in its message, which every row from here has. A hand-made row without
  that word is not matched, so both would be shown.
- No Blackpool trams and nothing for Merseyside or Lancashire: the feed has none.
"""
import datetime as D
import io
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from . import core, places
from .base import Source, get

BULK_URL = "https://data.bus-data.dft.gov.uk/disruptions/download/bulk_archive"
API_URL = "https://data.bus-data.dft.gov.uk/api/v1/siri-sx/"
KEY_NAME = "BODS_API_KEY"

MAX_ZIP = 8_000_000        # the zip is about 160 KB
MAX_XML = 30_000_000       # the XML inside is about 3 MB
MAX_ROWS = 6
MAX_WINDOWS = 3            # date ranges used from one record
LOOK_AHEAD = D.timedelta(days=7)
RECENT = D.timedelta(hours=48)       # how lately a record with no end date must have been edited
FRESH = D.timedelta(hours=3)         # how old the feed's own time stamp may be for live alerts
LONGEST = D.timedelta(days=100)      # an end date further off than this, or a start longer ago, is not believed
ANCIENT = D.timedelta(days=730)      # a record with no end date cannot have started longer ago than this
PART_DAY = D.timedelta(hours=12)     # a closure "from 9pm" or "each night" must not be shown for longer than this
SKEW = D.timedelta(minutes=15)       # the run's clock is read before the fetch, so "now" can be a little behind the feed
MAX_NOTES = 4


# The feed is a 3 MB download that can be slow to reach GitHub's servers: it is given a minute, twice.
WAIT = 60

class BodsTrams(Source):
    id = "bods_trams"
    label = "Metrolink trams"
    group = "live"
    needs = ()
    sample_file = "bods_trams.xml"

    def fetch(self, env):
        key = (env.get(KEY_NAME) or "").strip()
        try:
            if key:
                url = API_URL + "?api_key=" + urllib.parse.quote(key, safe="")
                return _unpack(get(url, limit=MAX_XML, timeout=WAIT, tries=2))
            return _unpack(get(BULK_URL, limit=MAX_ZIP, timeout=WAIT, tries=2))
        except (OSError, core.Bad):
            raise  # base.get and _unpack only ever name the host, never the full address
        except Exception as e:
            # Anything unexpected is reported by its type alone, in case its text holds an address.
            raise IOError(f"could not read the BODS disruptions feed ({type(e).__name__})") from None

    def parse(self, raw, now):
        records, stamp = _records(_root(raw))
        ours = [r for r in records if _text(r, "ParticipantRef").lower() == "tfgm"]
        if not ours:
            raise core.Bad("BODS feed has no TfGM records, which it always has")
        odd = [r for r in ours if not _text(r, "Summary") or not _kids(r, "ValidityPeriod")]
        if len(odd) * 2 > len(ours):
            raise core.Bad("most TfGM records in the BODS feed have no title or dates")

        # Live alerts are only trusted while the feed itself is being rebuilt.
        fresh = stamp is not None and abs(now - stamp) <= FRESH
        rows, notes, stale_live = [], [], False
        for rec in ours:
            if rec in odd:
                continue
            got, note, wanted_live = _rows_for(rec, now, fresh)
            stale_live = stale_live or wanted_live
            if note:
                notes.append(note)
            for row in got:
                if row not in rows:
                    rows.append(row)
        # A row the site's own check would refuse (a start date with a mistyped year, say) is dropped here,
        # so one odd record cannot stop the rest.
        today = core.uk(now).date()
        rows = [r for r in rows if core.ROW_OK["TR"](r, today)]
        rows.sort(key=lambda r: (r[0], r[1], r[4], r[2]))
        out = {"TR": rows[:MAX_ROWS]}
        if stale_live:
            notes.append("the feed's time stamp is old or missing, so tram alerts with no fixed end were left out")
        if notes:
            out["_notes"] = sorted(set(notes))[:MAX_NOTES]
        return out


# ---------- fetching ----------

def _unpack(body):
    """The bulk file is a zip holding one XML file. The API replies with the XML itself."""
    if body[:2] != b"PK":
        return body
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            inside = [i for i in z.infolist() if i.filename.lower().endswith(".xml")]
            if len(inside) != 1:
                raise core.Bad("BODS zip does not hold exactly one XML file")
            if inside[0].file_size > MAX_XML:
                raise core.Bad("BODS XML is too large")
            return z.read(inside[0])
    except zipfile.BadZipFile:
        raise core.Bad("BODS zip could not be opened") from None


# ---------- reading the XML ----------

def _name(el):
    """Tag name without the namespace."""
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _kids(el, name):
    return [c for c in el if _name(c) == name]


def _text(el, name):
    """Text of the first child with this name, or ''."""
    for c in el:
        if _name(c) == name:
            return (c.text or "").strip()
    return ""


def _deep(el, name):
    return [e for e in el.iter() if _name(e) == name]


def _root(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, (bytes, bytearray)) or not raw.strip():
        raise core.Bad("BODS reply is empty")
    raw = bytes(raw)
    head = raw[:3000].lower()
    if b"<html" in head or b"<!doctype html" in head:
        raise core.Bad("BODS reply is a web page, not the feed")
    if re.search(rb"<!(?:doctype|entity)", raw, re.I):
        raise core.Bad("BODS reply has a document type, which the feed never has")
    try:
        root = ET.fromstring(raw)
    except (ET.ParseError, ValueError, LookupError):   # LookupError: an encoding Python does not know
        raise core.Bad("BODS reply is not readable XML") from None
    if _name(root) != "Siri":
        raise core.Bad("BODS reply is not a SIRI document")
    return root


def _records(root):
    """Every disruption record in the feed, and the time the feed says it was built."""
    box, stamp = root, None
    for step in ("ServiceDelivery", "SituationExchangeDelivery", "Situations"):
        found = _kids(box, step)
        if not found:
            raise core.Bad(f"BODS reply has no {step} section")
        if step == "SituationExchangeDelivery":
            stamp = _when(_text(found[0], "ResponseTimestamp")) or _when(_text(box, "ResponseTimestamp"))
        box = found[0]
    records = _kids(box, "PtSituationElement")
    if not records:
        raise core.Bad("BODS feed has no records at all, which never happens")
    return records, stamp


_ZONED = re.compile(r"(?:Z|[+-]\d\d:?\d\d)$")


def _when(text):
    """A feed time as an aware UTC datetime, or None.

    Feed times are UTC and say so with a Z. A time with no zone is not trusted.
    """
    t = (text or "").strip()
    if not _ZONED.search(t):
        return None
    try:
        return core.parse_iso(t)
    except (ValueError, OverflowError):
        return None


# ---------- which records count ----------

# "test" at the start of a word: Test, TEST2, test_entry, testing. Not "protest" or "latest".
_TEST = re.compile(r"(?<![A-Za-z])test", re.I)
_LIFT = re.compile(r"\b(?:lifts?|escalators?)\b", re.I)
_LIFT_REASONS = {"liftfailure", "escalatorfailure"}
_LIVE_STATES = {"", "open", "published"}
_ONE_STOP = re.compile(r"\b(?:stops?|station|platforms?)\b", re.I)
STOP_WEIGHT = 0.1          # the weight the hand-made rows give a small change


def _rows_for(rec, now, fresh):
    """(rows, note for the maintainer or '', whether a live alert was held back) for one TfGM record."""
    modes = {_text(n, "VehicleMode").lower() for n in _deep(rec, "AffectedNetwork")} - {""}
    if "tram" not in modes:
        return [], "", False
    summary = _text(rec, "Summary")
    reasons = {(c.text or "").strip().lower() for c in rec if _name(c).endswith("Reason")}
    if reasons & _LIFT_REASONS or _LIFT.search(summary) or _TEST.search(summary):
        return [], "", False
    if _text(rec, "Progress").lower() not in _LIVE_STATES:
        return [], "", False
    if not _on_show(rec, now):
        return [], "", False

    windows, held = _windows(rec, now, fresh)
    if not windows:
        return [], "", held

    title = core.clean(summary, 60) or "untitled"
    message, clear = _message(rec, summary, tram_only=(modes == {"tram"}))
    if not message:
        return [], f"left out tram notice '{title}': it does not plainly say trams are not running", held
    zones = _zones(rec, summary, message, clear)
    if not zones:
        return [], f"left out tram notice '{title}': could not tell which area it is in", held
    if _certain_hours(rec, summary):
        windows = [(a, b) for a, b in windows if b - a <= PART_DAY]
        if not windows:
            return [], f"left out tram notice '{title}': it is for certain hours but its dates cover whole days", held
    days = _days_named(rec, summary, clear, now)
    said = " . ".join(clear + [summary])
    windows = [(a, b) for a, b in windows if _days_fit(days, a, b) and (days or _loose_days_fit(said, a, b))]
    if not windows:
        return [], f"left out tram notice '{title}': its dates in the feed do not match the days it names", held
    # One stop shut while trams still pass through matters less than a stretch with no trams at all.
    weight = STOP_WEIGHT if _ONE_STOP.search(message) and not _stopped(message) else None
    rows = []
    for start, end in windows[:MAX_WINDOWS]:
        row = places.tr_row(start, end, zones, message, weight)
        if row and "tram" in row[4].lower():
            rows.append(row)
    return rows, "", held


def _on_show(rec, now):
    """Is the record inside the time its publisher wants it shown? No such time means yes."""
    for w in _kids(rec, "PublicationWindow"):
        start, end = _when(_text(w, "StartTime")), _when(_text(w, "EndTime"))
        if start is not None and start > now + SKEW:
            return False
        if end is not None and end <= now:
            return False
    return True


def _windows(rec, now, fresh):
    """Time spans to publish, soonest first, and whether a live one was held back by a stale feed.

    Each span is (start, end) as aware datetimes. Spans that are over, or more than a
    week away, are dropped.
    """
    planned = _text(rec, "Planned").lower() == "true"
    edited = _when(_text(rec, "VersionedAtTime"))
    out, held = [], False
    for vp in _kids(rec, "ValidityPeriod"):
        start = _when(_text(vp, "StartTime"))
        if start is None:
            continue
        end_text = _text(vp, "EndTime")
        if end_text:
            end = _when(end_text)
            if end is None or end <= start or end <= now or start >= now + LOOK_AHEAD:
                continue
            if end - now > LONGEST or now - start > LONGEST:
                continue    # a year typed wrongly, most likely (the feed has an end date in the year 3202)
            if start <= now and not planned:
                # Unplanned and under way: a live alert, so its end moves forward hour by hour.
                if not fresh:
                    held = True
                    continue
                end = _rolling(now, end)
        else:
            # No end date: only while under way and only if somebody edited it lately.
            # SKEW allows for a record entered in the minute or two since this run's clock was read.
            if start > now + SKEW or edited is None or not (-SKEW <= now - edited <= RECENT):
                continue
            if now - start > ANCIENT:
                continue    # a mistyped year
            if not fresh:
                held = True
                continue
            end = _rolling(now, None)
        if end > start and (start, end) not in out:
            out.append((start, end))
    out.sort()
    return out, held


def _rolling(now, until):
    """places.rolling_end as an aware datetime."""
    stamp = places.rolling_end(now, until)
    return core.from_uk(stamp[:10], stamp[11:])


# ---------- what the text says ----------
#
# The text is read one clause at a time ("A is closed; B is running" is two clauses).
# A clause counts only if it says, in a plain way, that trams are not running, a line or
# stop is closed, or buses replace trams - and says nothing that could turn that round
# ("not affected", "if", "cancelled", "as normal").

_CLAUSE_SPLIT = re.compile(r"\s*;\s*|,?\s+(?:but|however|although|though|whereas)\s+|,\s+and\s+", re.I)

# "no trams", "no tram service", "no Metrolink services", "no service" and any helping verbs after it.
_NO = re.compile(
    r"\bno\s+(?:metrolink\s+)?(?:trams?(?:\s+services?)?|services?)\b"
    r"(?:\s+(?:will|are|is|can|currently|be|able\s+to|expected\s+to)\b)*"
    r"(?:\s+(?:operate|operating|run|running)\b)?", re.I)
# "not running", "won't run", "cannot run", "no longer operating".
_NOT_RUN = re.compile(
    r"\b(?:not|\w+n't|no\s+longer|cannot|unable\s+to)\s+(?:be\s+|currently\s+)?(?:running|operating|run|operate)\b", re.I)
# "suspended", "we have suspended services", "suspension of tram services".
_SUSPENDED = re.compile(
    r"\bsuspend(?:ed|s)?\b(?P<what>\s+(?:all\s+)?(?:(?:tram|metrolink)\s+)?(?:services|trams)\b)?"
    r"|\bsuspension\b(?P<of>\s+of\s+(?:all\s+)?(?:(?:tram|metrolink)\s+)?(?:services|trams)\b)?", re.I)

# What may come straight after those words: nothing, a place ("between", "to", "on the Bury line"),
# a reason or a time. Anything else ("no service information", "not running every 6 minutes") does not count.
_DAY = r"(?:mon|tues?|wed(?:nes)?|thur?s?|fri|sat(?:ur)?|sun)(?:day)?\b"
_AFTER_OK = re.compile(
    r"(?:(?:between|to|from|at|on|through|via|towards|into|in|beyond|past|north|south|east|west|across|along|around|"
    r"calling|serving|stopping|due|owing|because|until|till|while|whilst|as|for|this|today|tonight|tomorrow|during|"
    r"after|before|following|currently|and|or|both|all|any|anywhere|throughout|over)\b|" + _DAY + ")", re.I)
# "not running on time", "not running to the usual timetable", "not running as often": late or fewer trams, not none.
_AFTER_BAD = re.compile(
    r"on\s+time\b|to\s+(?:time|timetable|schedule)\b"
    r"|(?:to|at|on|with|for|in)\s+(?:the\s+|a\s+|an\s+|its\s+|their\s+)?"
    r"(?:usual|normal|full|regular|reduced|published|same|revised|amended|current|advertised|planned)\b"
    r"|as\s+(?:frequently|often|normal|usual|planned|scheduled|expected|advertised|timetabled|regularly|far|much|many|"
    r"late|early|long)\b|for\s+(?:long|longer|much)\b|all\s+the\s+way\b|any\s+(?:more|longer)\b", re.I)

# What is not running. The last of these before "suspended" or "not running" must be trams or services...
_SUBJECT = re.compile(
    r"\b(?:(?P<good>trams|tram\s+services?|metrolink(?:\s+services?)?|services?|lines?|routes?|network)"
    r"|(?P<bad>bus(?:es)?|coach(?:es)?|shuttles?|ticket\w*|inspect\w+|payments?|contactless|lifts?|escalators?|parking|"
    r"car\s+parks?|toilets?|app|website|sales?|machines?|help\s+points?|displays?|screens?|announcements?|wi-?fi|"
    r"strikes?|action|works?))\b", re.I)
# ...and all of them, not "the first tram", "the 05:30 service", "some services" or "replacement bus services".
_ONLY_SOME = re.compile(
    r"\b(?:(?:first|last|next|one|few|double|direct|through|extra|additional|early|late|peak|"
    r"(?<!this )(?<!last )(?:evening|morning|night)|\d{1,2}[:.]\d\d|\d{1,2}\s?(?:am|pm))\s+"
    r"|(?:some|certain|selected|several|bus|replacement)\s+(?:[\w'-]+\s+)?)$", re.I)
# "Bury line services are not running to Victoria" is about one line's trams, so it is quoted, not shortened.
_ONE_LINE = re.compile(r"\b(?i:lines?|routes?)\b|\b(?i:from|to|towards|for)\s+[A-Z]")

# "closed" only counts next to the thing that is closed: a line, a stop, the track.
_CLOSED = re.compile(
    r"\b(?:lines?|stops?|station|tracks?|tramway|metrolink|trams?)\b[^.!?]{0,50}?\bclosed\b"
    r"|\bclosed\b[^.!?]{0,30}?\b(?:lines?|stops?|station|tracks?|tramway|trams?)\b"
    r"|\b(?:lines?|stops?|station|tracks?|tramway|metrolink)\b[\s:-]+(?:\w+\s+){0,2}closures?\b"
    r"|\bclosures?\s+of\s+(?:the\s+)?(?:[\w'-]+\s+){0,5}?(?:lines?|stops?|station|tracks?|tramway)\b", re.I)
_CLOSED_WORD = re.compile(r"\b(?:closed|closures?)\b", re.I)
_BUSES = re.compile(r"\breplacement\s+bus(?:es)?\b|\bbus(?:es)?\s+(?:will\s+|are\s+|is\s+)?replac\w+|\bbus\s+replacement\b", re.I)

_TRAM_WORD = re.compile(r"\b(?:trams?|metrolink)\b", re.I)
# A closed lift, car park or road is not a closed tram line.
_NOT_TRACK = re.compile(
    r"\b(?:lifts?|escalators?|car\s+park|park\s+and\s+ride|ticket|toilets?|cycle|footpath|footbridge|subway|ramp|"
    r"stairs|steps|shelter|walkway|entrance|road\s+clos\w+|bus\s+stops?|bus\s+station|stand)\b", re.I)
# The clause says things are back to normal, or only that something might happen.
_ALL_CLEAR = re.compile(
    r"\b(?:resumed|running\s+again|running\s+normally|operating\s+normally|back\s+to\s+normal|returned\s+to\s+normal|"
    r"now\s+running|now\s+operating|reopened|no\s+longer(?!\s+(?:running|operating|run|operate)\b))\b", re.I)
_TITLE_CLEAR = re.compile(r"\b(?:good\s+service|normal\s+service|resolved|ended|cleared)\b", re.I)
_MAYBE = re.compile(
    r"\b(?:may|might|could)\s+(?:be\s+|not\s+|have\s+to\s+be\s+)*(?:suspended|closed|running|run|operate|replaced|withdrawn)\b"
    r"|\bat\s+short\s+notice\b", re.I)
# Words that turn the meaning round or make it uncertain. A clause with any of them is not used.
_FLIP = re.compile(
    r"\b(?:(?:is|are|be|been|was|were|not)\s+(?:\w+\s+){0,2}?affected|unaffected|impacted|cancel\w*|postpone\w*|"
    r"called\s+off|rescheduled|deferred|delayed|resum\w+|reopen\w*|restored|lifted|normal(?:ly)?|usual|"
    r"open(?:s|ed|ing)?|unless|in\s+the\s+event|subject\s+to|possibl[ey]|potential(?:ly)?|likely|proposed|"
    r"provisional(?:ly)?|previously|was|were|would|might|could|if)\b"
    r"|(?-i:\bmay\b)|^\s*should\b", re.I)
# "will not be suspended", "is not closed", "no planned closures", "no replacement buses", "buses will not run".
_NEGATED = re.compile(
    r"\b(?:not|never|no\s+longer)\s+(?:(?:be|been|being|currently|yet|fully|to\s+be)\s+)*"
    r"(?:suspended|closed|replac\w+|required|needed|provided|available)\b"
    r"|n't\s+(?:(?:be|been|being|currently|yet)\s+)*(?:suspended|closed|replac\w+|required|needed)\b"
    r"|\bno\s+(?:(?:planned|further|current|new|line|tram|track|stop|rail|full|more)\s+)*"
    r"(?:closures?|suspensions?|replacement|bus(?:es)?)\b"
    r"|\bbus(?:es)?\s+(?:services?\s+)?(?:(?:will|are|is|do|does|can)\s+)?(?:not|no\s+longer|\w+n't)\b", re.I)
# Anywhere in a notice, these mean the closure is over or is not going to happen, so the whole notice is left out
# (an old "no trams" line often stays underneath an update saying they are back).
_OVER = re.compile(
    r"\b(?:resumed|reopened|running\s+again|back\s+to\s+normal|returned\s+to\s+normal|no\s+longer\s+(?:suspended|closed))\b"
    r"|\b(?:closures?|suspensions?|strikes?|strike\s+action|industrial\s+action|walk-?outs?|engineering\s+works?)\s+"
    r"(?:[\w'-]+\s+){0,7}?(?:suspended|cancelled|postponed|called\s+off|averted|withdrawn|lifted)\b", re.I)

# A place name: words that start with a capital or a digit. Two Metrolink stops have "and" in the name.
_FIRST = r"(?:Shaw and Crompton|Newton Heath and Moston|[A-Z][\w'-]*)"
_WORD = r"(?:Shaw and Crompton|Newton Heath and Moston|[A-Z0-9][\w'-]*)"
_PLACE = rf"{_FIRST}(?:(?:\s+|\s*/\s*){_WORD})*"
_BETWEEN = re.compile(rf"\b[Bb]etween\s+(?:the\s+)?({_PLACE})\s+(?:and|&)\s+(?:the\s+)?({_PLACE})")
# What may stand between the words that say "not running" and the "between A and B" they belong to.
# Anything else in the gap (a verb, an "and") means the stretch named is about something different.
_GAP_BEFORE = re.compile(r"\s*(?:(?:of|to|on|for|in|the|all|both|directions|trams?|metrolink|services?|lines?|currently|"
                         r"[A-Z][\w'-]*)\s+){0,6}")
_GAP_AFTER = re.compile(r"\s*(?:(?:is|are|will|be|has|have|been|currently|now|remains?|temporarily)\s+){0,4}")
_GAP_BUSES = re.compile(r"\s*(?:(?:services?|will|are|is|be|also|now|currently|run|running|operate|operating|in|"
                        r"operation|trams?|the)\s+){0,6}")
# Words that are not part of a stop name when they end up on the end of one.
_NOT_NAME = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february",
             "march", "april", "may", "june", "july", "august", "september", "october", "november", "december",
             "today", "tonight", "tomorrow", "please", "customers", "passengers", "trams", "buses", "services",
             "replacement", "metrolink"}
# After "no trams", the place must start with one of these for the short form to be used.
_WHERE = re.compile(r"(?:between|to|from|at|on|through|via|towards|into|in|beyond|past|north|south|east|west|"
                    r"across|along|around|calling|serving|stopping)\b", re.I)
# Where the useful part of a "no trams ..." clause stops: punctuation, a reason, or a time.
_CUT = re.compile(
    r"[.;:,(!?]|\s-\s|\s(?:"
    r"(?:due\s+to|owing\s+to|because|while|whilst|as\s+a\s+result|as\s+part|until|till|to\s+allow|to\s+enable|"
    r"so\s+that|following|after|before|during|today|tonight|tomorrow|at\s+this\s+time|at\s+present|at\s+the\s+moment)\b"
    r"|(?:from|on|between)\s+(?:\d|the\s+start\b|" + _DAY + r")"
    r"|this\s+(?:morning|afternoon|evening|weekend|week)\b"
    r"|and\s+(?:a\s+)?(?:replacement|bus|buses|customers|passengers|tickets|trams|services)\b"
    r")", re.I)
# After the preposition there must be a name, not "the interest of safety".
_NAMED = re.compile(r"[A-Z]|\bcity\s+centre\b|\blines?\b")
# The publisher's own clause is only quoted if it is short and is one statement.
OWN_WORDS = 110
_AND_MORE = re.compile(r"\s(?:and|or)\s+(?![A-Z])|\s&\s")
# "Trams are running between A and B only, due to the closure at C" is about where trams do run.
_STILL_RUNS = re.compile(r"\b(?:are|is|be|still)\s+(?:running|operating)\b|\bwill\s+(?:run|operate)\b|\bterminat\w+|\bonly\b", re.I)


# The closure is only for part of the day.
_EACH_NIGHT = re.compile(
    r"\b(?:each|every)\s+(?:night|evening|morning|day)\b|\bnightly\b|\bovernight\b|\b(?:nights|evenings|mornings)\b"
    r"|\bduring\s+(?:these|those)\s+(?:times|hours)\b", re.I)
# A time of day. "Start of service" and "end of service" are not: they go with whole days.
_CLOCK = re.compile(
    r"\b\d{1,2}(?:[:.]\d\d)?\s?(?:am|pm)\b|\b(?:[01]?\d|2[0-3])[:.][0-5]\d\b|\bmidnight\b|\bmidday\b|\bnoon\b", re.I)
# Sentences about the phone line, whose opening hours say nothing about the trams.
_CONTACT = re.compile(
    r"\blines\s+are\s+open\b|\bcontact\s+centre\b|\bphone\b|\btelephone\b|\bcall\s+(?:us|0)|\btravelshop\b"
    r"|\bticket\s+office\b|\bopening\s+(?:hours|times)\b", re.I)


def _certain_hours(rec, summary):
    """Does the notice, anywhere in it, give times of day or say the work is nightly?"""
    text = _all_text(rec, summary)
    if _EACH_NIGHT.search(text):
        return True
    return any(_CLOCK.search(s) for s in _sentences(text) if not _CONTACT.search(s))


# A day named in the text, such as "from Saturday 30 January" or "31st December 2026".
_MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
_DATE = re.compile(
    r"(?:\b(?i:(from|since|starting|beginning|commencing)|(until|till|to|through))\s+)?"
    r"(?:(?i:mon|tues|wednes|thurs|fri|satur|sun)day\s+)?(?:the\s+)?"
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?"
    r"(January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\b(?:\s+(20\d\d))?")
# The first day of "Saturday 2 and Sunday 3 January" or "2-3 January", which shares the month of the second.
_DATE_PAIR = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(?:-|\u2013|to|and|&|until)\s*(?:(?i:mon|tues|wednes|thurs|fri|satur|sun)day\s+)?"
    r"(?:the\s+)?\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?"
    r"(January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\b(?:\s+(20\d\d))?")


def _all_text(rec, summary):
    return " . ".join([summary, _text(rec, "Description")]
                      + [(d.text or "") for a in _deep(rec, "Advice") for d in _kids(a, "Details")])


def _days_named(rec, summary, clear, now):
    """Days the notice names, as [(date, 'start' | 'end' | '')].

    'start' is a day after "from", 'end' a day after "until". The year is the one that
    puts the day nearest to today, unless the text gives it.
    """
    today = core.uk(now).date()

    def nearest(day, month, year):
        best = None
        for y in ([int(year)] if year else [today.year - 1, today.year, today.year + 1]):
            try:
                d = D.date(y, _MONTHS[month[:3].lower()], int(day))
            except ValueError:
                continue
            if best is None or abs(d - today) < abs(best - today):
                best = d
        return best

    def read(text):
        out = []
        for m in _DATE.finditer(text):
            d = nearest(m.group(3), m.group(4), m.group(5))
            if d:
                out.append((d, "start" if m.group(1) else "end" if m.group(2) else ""))
        for m in _DATE_PAIR.finditer(text):
            d = nearest(m.group(1), m.group(2), m.group(3))
            if d:
                out.append((d, ""))
        return out

    # The clauses that say trams are not running count first; the rest only if they name no day.
    return read(" . ".join(clear + [summary])) or read(_all_text(rec, summary))


def _days_fit(days, start, end):
    """Do the feed's dates for a closure agree with the days its text names?

    The span must not begin before the first day named (unless that day is an "until"),
    and must not run past 6am after the last day named (unless that day is a "from").
    """
    if not days:
        return True
    first = min(d for d, _ in days)
    last = max(d for d, _ in days)
    if any(d == first and mark != "end" for d, mark in days):
        if start < core.from_uk(first.isoformat(), "00:00"):
            return False
    if any(d == last and mark != "start" for d, mark in days):
        if end > core.from_uk((last + D.timedelta(days=1)).isoformat(), "06:00"):
            return False
    return True


# Days given without a date: "this weekend", "on Sunday", "tonight".
_WEEKDAY = re.compile(r"(?:\b(until|till|to|through|by)\s+)?\b(mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
_WEEKDAY_NO = {"mon": 0, "tues": 1, "wednes": 2, "thurs": 3, "fri": 4, "satur": 5, "sun": 6}
_WEEKEND = re.compile(r"\bweekend\b", re.I)
_SOON = re.compile(r"\b(?:today|tonight|tomorrow|this\s+(?:morning|afternoon|evening))\b", re.I)
SOON = D.timedelta(hours=36)


def _loose_days_fit(said, start, end):
    """The same check for a closure that names a weekday but no date.

    "No trams this weekend" entered with dates that start on a Tuesday would be shown
    four days early, so the span must start on a day the text names (or in the small
    hours after it). "Today", "tonight" and "tomorrow" must not go with a span of several days.
    """
    wanted = {_WEEKDAY_NO[m.group(2).lower()] for m in _WEEKDAY.finditer(said) if not m.group(1)}
    if _WEEKEND.search(said):
        wanted |= {4, 5, 6}
    began = {core.uk(start).weekday(), core.uk(start - D.timedelta(hours=6)).weekday()}
    if wanted and not (wanted & began):
        return False
    if _SOON.search(said) and end - start > SOON:
        return False
    return True


def _sentences(text):
    """Plain sentences from a block of feed text."""
    out = []
    for line in re.split(r"[\r\n]+", text or ""):
        line = core.clean(line, 4000)
        if not line:
            continue
        line = re.sub(r"\bSt\.\s", "St ", line)
        out.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+", line) if s.strip())
    return out


def _clauses(text):
    """Sentences cut again at ";", "but" and ", and", so each piece says one thing."""
    return [c.strip() for s in _sentences(text) for c in _CLAUSE_SPLIT.split(s) if c and c.strip()]


def _goes_on_plainly(clause, end):
    """Is what follows "no trams" / "not running" / "suspended" a place, a reason, a time or nothing?"""
    rest = clause[end:].lstrip()
    if not rest or rest[0] in ".,:!?()-":
        return True
    return bool(_AFTER_OK.match(rest)) and not _AFTER_BAD.match(rest)


def _about_trams(clause, start):
    """(is the thing that is suspended or not running the trams, is it only one line's trams)."""
    head = clause[:start]
    last = None
    for last in _SUBJECT.finditer(head):
        pass
    if last is None or not last.group("good") or _ONLY_SOME.search(head[:last.start()]):
        return False, False
    return True, bool(_ONE_LINE.search(head))


def _stopped(clause):
    """Where a clause says trams or services are not running: [(start, end, only one line's trams)]."""
    out = [(m.start(), m.end(), False) for m in _NO.finditer(clause) if _goes_on_plainly(clause, m.end())]
    for m in list(_NOT_RUN.finditer(clause)) + list(_SUSPENDED.finditer(clause)):
        if not _goes_on_plainly(clause, m.end()):
            continue
        ours, one_line = _about_trams(clause, m.start())
        if not ours and m.re is _SUSPENDED and (m.group("what") or m.group("of")):
            ours, one_line = True, False    # "we have suspended services between ..."
        if ours:
            out.append((m.start(), m.end(), one_line))
    return sorted(out)


def _closed(clause):
    """Where a clause says a line, stop or track is closed: [(start, end)]."""
    if not _CLOSED.search(clause) or _NOT_TRACK.search(clause):
        return []
    return [m.span() for m in _CLOSED_WORD.finditer(clause)]


def _says_stopped(clause, tram_only):
    """Does this clause plainly say trams are not running, a line or stop is closed, or buses replace trams?"""
    if _ALL_CLEAR.search(clause) or _MAYBE.search(clause) or _FLIP.search(clause) or _NEGATED.search(clause):
        return False
    # A notice that also covers buses must name trams in the clause itself.
    if not tram_only and not _TRAM_WORD.search(clause):
        return False
    return bool(_stopped(clause) or _closed(clause) or _BUSES.search(clause))


def _message(rec, summary, tram_only):
    """(one short sentence saying where trams are not running, the clauses it rests on), or ('', [])."""
    if _ALL_CLEAR.search(summary) or _TITLE_CLEAR.search(summary):
        return "", []
    texts = [_text(rec, "Description")]
    texts += [(d.text or "") for a in _deep(rec, "Advice") for d in _kids(a, "Details")]
    texts.append(summary)
    if any(_OVER.search(t) for t in texts):
        return "", []
    clear = []      # clauses that plainly say trams are not running
    for c in (x for t in texts for x in _clauses(t)):
        if c not in clear and _says_stopped(c, tram_only):
            clear.append(c)
    if not clear:
        return "", []

    # 1. "... between A and B", right next to the words that say trams are not running.
    for c in clear:
        msg = _between(c)
        if msg:
            return msg, clear
    # 2. "no trams (will run) to/on/through somewhere", "trams are not running to somewhere".
    for c in clear:
        for _, end, one_line in _stopped(c):
            if one_line:
                continue
            rest = c[end:]
            cut = _CUT.search(rest)
            rest = _one_place((rest[:cut.start()] if cut else rest).strip())
            where = _WHERE.match(rest)
            if where and _NAMED.search(rest[where.end():]):
                msg = "No trams " + rest
                if len(msg) <= 140:
                    return msg, clear
    # 3. The publisher's own clause, up to the reason or the time, if it is short, says one thing
    #    and names a place the site knows.
    for c in clear:
        ends = [b for _, b, _ in _stopped(c)] + [b for _, b in _closed(c)]
        if not ends or _STILL_RUNS.search(c):
            continue
        cut = _CUT.search(c, min(ends))
        for msg in ((c[:cut.start()] if cut else c), c):
            msg = msg.rstrip(".!? ")
            if not msg or len(msg) > OWN_WORDS or _AND_MORE.search(msg):
                continue
            msg = msg[0].upper() + msg[1:]
            if "tram" not in msg.lower():
                msg = "Trams: " + msg
            if places.zones_in_text(_no_boilerplate(msg)) or _NETWORK.search(msg):
                return msg, clear
    return "", []


def _one_place(rest):
    """Cut "to the Airport and a shuttle runs ..." back to "to the Airport".

    An "and" followed by a name stays ("to Bury and Radcliffe"), and so does the one
    that belongs to "between A and B".
    """
    spare = rest.lower().startswith("between")
    for m in re.finditer(r"\s+and\s+", rest):
        if spare:
            spare = False
        elif not rest[m.end():m.end() + 1].isupper():
            return rest[:m.start()]
    return rest


def _between(clause):
    """'No trams between A and B' if the clause says so plainly, else ''."""
    spans = [(a, b) for a, b, one_line in _stopped(clause) if not one_line] + _closed(clause)
    buses = [m.span() for m in _BUSES.finditer(clause)]
    for m in _BETWEEN.finditer(clause):
        a, b = _trim_name(m.group(1)), _trim_name(m.group(2))
        if not a or not b or a.lower() == b.lower():
            continue
        start, end = m.start(), m.start(2) + len(b)
        if (any(y <= start and _GAP_BEFORE.fullmatch(clause[y:start]) for _, y in spans)
                or any(x >= end and _GAP_AFTER.fullmatch(clause[end:x]) for x, _ in spans)):
            msg = f"No trams between {a} and {b}"
        elif any(y <= start and _GAP_BUSES.fullmatch(clause[y:start]) for _, y in buses):
            msg = f"Buses replace trams between {a} and {b}"
        else:
            continue
        if len(msg) <= 140:
            return msg
    return ""


def _trim_name(name):
    """Drop days, months and stray words caught on the end of a stop name."""
    words = name.split()
    while words and (words[-1].lower().strip("/") in _NOT_NAME or words[-1].isdigit()):
        words.pop()
    out = " ".join(words).strip(" /")
    return out if 2 < len(out) <= 70 else ""


# ---------- where it is ----------

# Wording that names Manchester without meaning the city centre.
_BOILERPLATE = re.compile(
    r"\(Manchester Metrolink\)|Transport for Greater Manchester|Greater Manchester|Manchester Metrolink|"
    r"Manchester[- ]bound|(?:towards|toward|away from)\s+Manchester(?!\s+(?:Piccadilly|Victoria|Airport|Oxford))|"
    r"Manchester City Council|Manchester United|Manchester City(?!\s+[Cc]entre)", re.I)
_BARE_CITY = re.compile(r"\bManchester\b(?!\s+(?:Piccadilly|Victoria|Airport|Oxford\s+Road|city\s+centre))", re.I)


# The whole network, said in so many words. The areas are the ones the hand-made rows use for Metrolink.
_NETWORK = re.compile(
    r"\b(?:all|any|every)\s+(?:metrolink\s+|tram\s+)?lines?\b|\b(?:entire|whole)\s+(?:metrolink\s+|tram\s+)?network\b"
    r"|\bacross\s+the\s+(?:metrolink\s+|tram\s+)?network\b|\bnetwork[- ]wide\b", re.I)
NETWORK_ZONES = "deansgate nq picc vic ot etihad bury sq tc heaton alt roch".split()
# In a Metrolink notice "the city centre" is Manchester's: the stops from Deansgate-Castlefield to Victoria and Piccadilly.
_CITY_CENTRE = re.compile(r"\bcity\s+centre\b", re.I)
CITY_ZONES = "deansgate nq picc vic".split()


def _no_boilerplate(text):
    return _BOILERPLATE.sub(" ", text)


def _zones(rec, summary, message, clear):
    """Area codes for the closure, most certain first. [] if none can be worked out."""
    # First the places named in the message itself: that is the stretch with no trams.
    zones = places.zones_in_text(_no_boilerplate(message))
    if _CITY_CENTRE.search(message):
        zones += [z for z in CITY_ZONES if z not in zones]
    if zones:
        return zones
    if _NETWORK.search(message):
        return list(NETWORK_ZONES)
    # Then the title and the stops the publisher ticked.
    stops = [(e.text or "") for e in _deep(rec, "StopPointName")]
    zones = places.zones_in_text(_no_boilerplate(" . ".join([summary] + stops)))
    if zones:
        return zones
    # Last, the other clauses that say trams are not running. A bare "Manchester" there is too loose,
    # and the rest of the notice is not used at all: it mostly names where to go instead.
    return places.zones_in_text(_BARE_CITY.sub(" ", _no_boilerplate(" . ".join(clear))))
