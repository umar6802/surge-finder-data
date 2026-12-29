"""Cancelled trains at twelve main stations, from National Rail live departure boards.

What it is: the "Live Departure Board" product on the Rail Data Marketplace (the same
information as the screens at the station). One board is read for each of twelve stations
and the cancelled departures are counted. When a lot of trains from a station are
cancelled, people are left looking for another way home, so the site is told.

Credit: National Rail. The data is free with attribution ("National Rail"), so every line
this source writes ends with "(National Rail)". It needs a free key, kept in the GitHub
secret RAIL_BOARDS_KEY. The key is only ever sent in a request header: it is never put in
a web address, printed, or copied into an error message.

Limits, so nobody expects more than it gives:
- It only counts trains the board shows as cancelled at that station. It knows nothing of
  trains that are late, cut short, or taken out of the timetable days ahead (a strike day
  shows as an empty board, not as cancellations).
- A station is only mentioned when at least 3 trains AND at least 30% of the trains listed
  are cancelled. Fewer than that says nothing.
- When fewer than 6 trains are cancelled the line says "A few trains ..." and carries the
  lowest weight, however large a share of the board they are: three cancelled trains before
  dawn are not a strike.
- The line is worded in broad bands ("About a third", "About half", "Most", "Nearly all")
  and its times are whole hours, so the public file only changes when the picture really
  changes or the hour turns, not every time one more train is cancelled.
- Each line runs out by itself one to two hours after the last successful check.
- Which board is asked for: the plain departure board (GetDepartureBoard), not the board
  "with details". National Rail's own documentation says a board with details holds fewer
  than 10 trains, while a plain board holds up to 149; 50 are asked for. Only the scheduled
  time and the cancelled mark are read, and both kinds of board carry them, so setting
  RAIL_BOARDS_URL to the "with details" address also works (with shorter boards).
- A board that may have been cut short (it lists 9, 10, or 50 or more services) is never
  called "the next 2 hours" unless it really reaches that far: this source then says
  "in the next hour or so", or nothing, rather than guess.
- NOT YET CONFIRMED (no key was available when this was written): the web address, the
  "x-apikey" header, and that the plain board is part of the same subscription.
"""
import datetime as D
import json
import os
import re

from . import core, places
from .base import HERE, Source, get

# The plain board. The documented limits are: fewer than 150 rows here, fewer than 10 on
# GetDepBoardWithDetails (https://lite.realtime.nationalrail.co.uk/OpenLDBWS/).
URL = "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS/api/20220120/GetDepartureBoard"
# What RAIL_BOARDS_URL may look like: https, a host, a plain path. No "?", "#" or "@",
# so a key can never be tucked into the address by mistake.
PLAIN_ADDRESS = re.compile(r"https://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~/-]*)?")
ROWS_ASKED = 50
QUERY = f"numRows={ROWS_ASKED}&timeWindow=120"

# The stations read, in the order they are asked for. Names and areas come from places.STATIONS.
STATION_CODES = ("MAN", "MCV", "MCO", "MIA", "SPT", "BON", "WGN", "WAC", "LIV", "PRE", "BBN", "BPN")
# Preston station serves the city centre as well.
ZONES = {"PRE": "pstn pcity"}

MIN_CANCELLED = 3
# (at least this many in a hundred cancelled, wording, wording when only a few trains, weight),
# worst first. Everything inside one band gives exactly the same row.
BANDS = (
    (80, "Nearly all trains", "nearly all", 0.25),
    (60, "Most trains", "most", 0.2),
    (42, "About half of trains", "about half", 0.16),
    (30, "About a third of trains", "about a third", 0.12),
)
# Fewer cancelled trains than this is "a few": a quiet station early or late, not a strike.
# The line then says so and never weighs more than FEW_WEIGHT, whatever the share.
FEW = 6
FEW_WEIGHT = 0.12
MAX_ROWS = 6
CREDIT = "(National Rail)"

# A board made more than this many minutes away from "now" is not trusted.
MAX_AGE = 30
# A board listing this many services may have been cut short by the feed.
# 9 and 10: the documented limit for boards "with details", and the number sent when none is asked for.
MAYBE_CUT = (9, 10)
FULL_REACH = 90   # minutes ahead a cut board must reach before we say "2 hours"
SOME_REACH = 45   # minutes ahead it must reach before we say anything at all

# Only present in a replayed sample: the moment the sample was recorded.
RECORDED = "_recorded"


class _Odd(Exception):
    """One station's board can't be used. The reason is a few plain words, never the reply itself."""


class RailBoards(Source):
    id = "rail_boards"
    label = "Cancelled trains"
    group = "live"
    needs = ("RAIL_BOARDS_KEY",)
    sample_file = "rail_boards.json"

    def fetch(self, env):
        """One request per station, in order, no second tries. Returns {station code: reply}."""
        key = (env.get("RAIL_BOARDS_KEY") or "").strip()
        if not key:
            raise IOError("RAIL_BOARDS_KEY is not set")
        base = (env.get("RAIL_BOARDS_URL") or URL).strip().rstrip("/")
        if base.lower().endswith("/{crs}"):   # pasted from the documentation with its placeholder
            base = base[:-len("/{crs}")].rstrip("/")
        if not PLAIN_ADDRESS.fullmatch(base):
            # The address itself is not repeated, in case somebody pasted a key into it.
            raise IOError("RAIL_BOARDS_URL must be a plain https address with no ? # or @ in it")
        headers = {"x-apikey": key, "Accept": "application/json"}
        most = len(STATION_CODES) // 2   # more failures than this and the run is given up
        out, failed = {}, []
        for crs in STATION_CODES:
            try:
                out[crs] = get(f"{base}/{crs}?{QUERY}", headers=headers)
            except OSError as e:
                # base.get words its own errors and names only the host, so these are safe to keep.
                failed.append(str(e)[:80])
                if re.match(r"HTTP (401|403|429) ", str(e)):
                    # Refused or told to slow down: asking for the other stations would only make it worse.
                    failed.extend(["not asked"] * (len(STATION_CODES) - len(out) - len(failed)))
                    break
            except Exception as e:
                # Anything else might quote the request, so only its kind is kept.
                failed.append(type(e).__name__)
            if len(failed) > most:
                break
        if len(failed) > most:
            why = next((f for f in failed if f != "not asked"), "no reply")
            raise IOError(f"only {len(out)} of {len(STATION_CODES)} station boards arrived ({why})")
        return out

    def sample(self):
        """The saved boards in the shape fetch gives, plus the moment they were recorded."""
        with open(os.path.join(HERE, "samples", self.sample_file), encoding="utf-8") as f:
            saved = json.load(f)
        out = {RECORDED: saved["recorded"].encode()}
        for crs, board in saved["boards"].items():
            # A saved error page is kept as plain text; a board is kept as JSON.
            out[crs] = (board if isinstance(board, str) else json.dumps(board)).encode()
        return out

    def parse(self, raw, now):
        if not isinstance(raw, dict) or not raw:
            raise core.Bad("no station boards to read")
        if not isinstance(now, D.datetime) or now.tzinfo is None:
            raise core.Bad("the time of the run must carry a time zone")
        # Boards must be fresh. A replayed sample is measured against the moment it was recorded.
        fresh_at = now
        if RECORDED in raw:
            try:
                fresh_at = core.parse_iso(_text(raw[RECORDED]))
            except Exception:
                raise core.Bad("the sample does not say when it was recorded") from None

        boards, odd = {}, []
        for crs in STATION_CODES:
            if crs not in raw:
                continue
            try:
                boards[crs] = _read_board(crs, raw[crs], fresh_at)
            except _Odd as e:
                odd.append(f"{crs} {e}")
        if len(boards) * 2 < len(STATION_CODES):
            why = "; ".join(odd[:3]) or "the rest are missing"
            raise core.Bad(f"only {len(boards)} of {len(STATION_CODES)} station boards could be used ({why})")

        notes = [f"board left out: {o}" for o in odd]
        picked, held_back = [], False
        for order, crs in enumerate(STATION_CODES):
            b = boards.get(crs)
            if not b:
                continue
            band = _band(b["cancelled"], b["trains"])
            if band is None:
                continue
            span = _span(b)
            if not span:
                held_back = True
                continue
            picked.append((b["cancelled"] < FEW, band, order, crs, span))
        if held_back:
            notes.append("a station with many cancelled trains was left out because its board was cut short "
                         "(the feed may be giving fewer trains than asked for)")

        # Many cancelled trains before a few, then worst first, then the fixed station order,
        # so the same boards always give the same list.
        picked.sort()
        start = _hour_before(now)
        end_text = places.rolling_end(now)
        end = core.from_uk(end_text[:10], end_text[11:])
        # The night the clocks go back, 01:00 to 01:59 comes round twice. The site reads such a time
        # as the second one and the updater as the first. So the start steps back to a time written
        # only once, and an end is never written that the updater would read as already past.
        hour = D.timedelta(hours=1)
        while core.uk_stamp(start + hour) == core.uk_stamp(start):
            start -= hour
        while core.uk_stamp(end) <= core.uk_stamp(now):
            end += hour
        rows = []
        for few, band, _, crs, span in picked:
            name, zone = places.STATIONS[crs]
            weight = BANDS[band][3]
            row = places.tr_row(start, end, ZONES.get(crs, zone).split(), _line(band, few, name, span),
                                min(weight, FEW_WEIGHT) if few else weight)
            if row:
                rows.append(row)
        out = {"TR": rows[:MAX_ROWS]}
        if notes:
            out["_notes"] = notes
        return out


def _text(body):
    if isinstance(body, (bytes, bytearray)):
        return bytes(body).decode("utf-8-sig")
    if isinstance(body, str):
        return body
    raise ValueError("not text")


def _read_board(crs, body, fresh_at):
    """Count the trains on one station's board. Raises _Odd if the board can't be trusted."""
    try:
        text = _text(body).strip()
    except ValueError:   # includes text that is not UTF-8
        raise _Odd("is not text") from None
    if not text.startswith("{"):   # an error page, or XML
        raise _Odd("is not a board")
    try:
        b = json.loads(text)
    except (ValueError, RecursionError):   # broken JSON, or brackets nested absurdly deep
        raise _Odd("is not a board") from None
    if not isinstance(b, dict) or not isinstance(b.get("generatedAt"), str):
        raise _Odd("is not a board")
    name = b.get("locationName")
    if b.get("crs") != crs or not isinstance(name, str) or not name.strip():
        raise _Odd("is for a different station")
    try:
        made = core.parse_iso(b["generatedAt"])
    except Exception:
        raise _Odd("has no readable time") from None
    if abs((made - fresh_at).total_seconds()) > MAX_AGE * 60:
        raise _Odd("is out of date")
    if b.get("areServicesAvailable") is False:
        raise _Odd("says train information is unavailable")

    lists = {}
    for k in ("trainServices", "busServices", "ferryServices"):
        v = b.get(k)
        if v is None:      # left out when there is nothing to list
            v = []
        if not isinstance(v, list):
            raise _Odd("is not a board")
        lists[k] = v

    # Times on the board are UK clock times with no date, so they are read against the board's own
    # time: the same clock time yesterday, today and tomorrow, whichever is close enough.
    made = made.replace(second=0, microsecond=0)
    today = core.uk(made).date()
    days = [(today + D.timedelta(days=d)).isoformat() for d in (0, 1, -1)]
    seen, ahead, cancelled, unreadable = set(), [], 0, 0
    for s in lists["trainServices"]:
        t = _read_train(s, made, days)
        if t is None:
            unreadable += 1
            continue
        sid = s.get("serviceID")
        if isinstance(sid, str) and sid:
            if sid in seen:   # the same train listed twice counts once
                continue
            seen.add(sid)
        ahead.append(t[0])
        cancelled += t[1]
    if unreadable * 2 > len(lists["trainServices"]):
        raise _Odd("has mostly unreadable trains")
    return {
        "trains": len(ahead),
        "cancelled": cancelled,
        "reach": max(ahead) if ahead else 0,
        "listed": sum(len(v) for v in lists.values()),
    }


def _read_train(s, made, days):
    """(minutes until it is due to leave, 1 if cancelled else 0), or None for a record that can't be read.

    made: when the board was made. days: the UK dates the train's clock time might belong to.
    """
    if not isinstance(s, dict):
        return None
    std, kind = _clock(s.get("std")), s.get("serviceType")
    if not core.is_hm(std):
        return None
    # Everything in the train list is a train. Only a record that says otherwise is turned away.
    if isinstance(kind, str) and kind.strip().lower() in ("bus", "ferry"):
        return None
    flag, etd = s.get("isCancelled"), _clock(s.get("etd"))
    if flag is not None and not isinstance(flag, bool):
        return None
    # Real minutes from the board's time, worked out through UK time so the two nights a year when
    # the clocks change are counted properly. Accepted: from 4 hours ago (a very late train still
    # to leave) to 130 minutes ahead (the board was asked for the next 2 hours only).
    mins = None
    for day in days:
        gap = int((core.from_uk(day, std) - made).total_seconds() // 60)
        if -240 <= gap <= 130:
            mins = gap
            break
    if mins is None:
        return None
    gone = flag is True or (isinstance(etd, str) and etd.lower() == "cancelled")
    return mins, 1 if gone else 0


def _clock(value):
    """A time field as the feed writes it, without the "*" it may add to mean "uncertain"."""
    return value.strip().rstrip("*").strip() if isinstance(value, str) else value


def _band(cancelled, trains):
    """Which line of BANDS fits, or None when too few trains are cancelled to say anything."""
    if cancelled < MIN_CANCELLED or trains <= 0:
        return None
    for i, band in enumerate(BANDS):
        if cancelled * 100 >= band[0] * trains:
            return i
    return None


def _line(band, few, name, span):
    """The words for one station. `few`: only a handful of trains are cancelled, so say that first."""
    _, wording, share, _ = BANDS[band]
    if few:
        return f"A few trains from {name} cancelled {span}, {share} of those due {CREDIT}"
    return f"{wording} from {name} cancelled {span} {CREDIT}"


def _span(b):
    """The honest words for how far ahead the board looks, or '' if it is too short to judge."""
    cut = b["listed"] >= ROWS_ASKED or b["listed"] in MAYBE_CUT
    if not cut or b["reach"] >= FULL_REACH:
        return "in the next 2 hours"
    if b["reach"] >= SOME_REACH:
        return "in the next hour or so"
    return ""


def _hour_before(now):
    """The hour mark just before now (12:00 gives 11:00; 12:01 to 13:00 give 12:00).

    places.rolling_end moves at the same moments, so start and end change together
    once an hour and the row stays the same in between.
    """
    t = now.replace(second=0, microsecond=0)
    return t - D.timedelta(minutes=t.minute or 60)
