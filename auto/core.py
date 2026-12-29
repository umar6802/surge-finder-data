"""Shared rules for the automatic updaters. Standard library only.

data.json is read by the site and is also edited once a day by a separate
daily check. Everything here follows three rules:

1. Only rows that an updater added itself are ever changed or removed.
   auto/state.json remembers which rows those are. Every other row is left
   exactly as it is. The one exception: a "live alert" row kept by the separate
   cloud check (it ends "(checked Tue 15:10)") is cleared when that check has
   not confirmed it again for 8 hours.
2. Nothing is written unless every new row passes the same checks the daily
   script uses, and the whole file still looks right afterwards.
3. If a source fails or looks wrong, its last good rows stay until they
   run out by themselves.
"""
import datetime as D
import json
import re
import unicodedata
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
UTC = D.timezone.utc

# Area codes the site knows. A row with any other code would break the page.
ZONES = frozenset(
    "alt anfield bburn bolton bpool burn bury concert deansgate deep dock etihad "
    "fallow haydock hd heaton lime lpl nq ot pcity picc pstn roch salf sq stock tc "
    "vic walton warr wigan wirral wyth".split()
)
# The daily script only accepts these for events, so the updaters do the same.
EVENT_ZONES = ZONES - {"anfield", "lpl"}

LIST_SLOTS = ("FOUND", "TR", "ROADS", "CRUISE", "CUPS", "RUN")
DICT_SLOTS = ("HOL0", "MOVED", "KO")
# Never touched by any updater.
PROTECTED = ("CL", "HOTELS", "BIG", "CURFEW", "EVNOTE", "CHECKED", "TERM", "NOTE",
             "DATES", "UPDATED", "RAIN")

# Most rows all the updaters together may hold in each slot.
MAX_AUTO = {"FOUND": 900, "TR": 30, "ROADS": 16, "CRUISE": 80, "CUPS": 40, "RUN": 60}
MAX_BYTES = 700_000
MIN_FOUND = 100

_HM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_DAY = re.compile(r"\d{4}-\d\d-\d\d")
_STAMP = re.compile(r"\d{4}-\d\d-\d\d [0-2]\d:[0-5]\d")
_CLUB = re.compile(r"\d{4}-\d\d-\d\d\|[A-Z][A-Za-z ]+ FC")


class Bad(Exception):
    """A source or the finished file failed a check. Nothing is saved."""


# ---------- time ----------

def utcnow():
    return D.datetime.now(UTC).replace(second=0, microsecond=0)


def uk(dt):
    return dt.astimezone(UK)


def uk_stamp(dt):
    """'YYYY-MM-DD HH:MM' in UK time, the form TR rows use."""
    return uk(dt).strftime("%Y-%m-%d %H:%M")


def from_uk(day, hm):
    """UK wall-clock date and time to an aware UTC datetime."""
    y, m, d = map(int, day.split("-"))
    h, mi = map(int, hm.split(":"))
    return D.datetime(y, m, d, h, mi, tzinfo=UK).astimezone(UTC)


def parse_iso(s):
    """ISO 8601 text to aware UTC. Naive values are read as UK time."""
    s = s.strip().replace("Z", "+00:00")
    if re.search(r"[+-]\d{4}$", s):
        s = s[:-2] + ":" + s[-2:]
    s = re.sub(r"\.(\d{1,6})\d*", lambda m: "." + m.group(1).ljust(6, "0"), s)
    dt = D.datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UK)
    return dt.astimezone(UTC)


def is_hm(t):
    return isinstance(t, str) and bool(_HM.fullmatch(t))


def is_day(d):
    if not (isinstance(d, str) and _DAY.fullmatch(d)):
        return False
    try:
        D.date.fromisoformat(d)
        return True
    except ValueError:
        return False


def day_in(d, today, lo=-1, hi=400):
    return is_day(d) and lo <= (D.date.fromisoformat(d) - today).days <= hi


def add_minutes(day, hm, minutes):
    """(day, 'HH:MM') plus minutes, in UK wall-clock time. Returns (day, 'HH:MM')."""
    y, m, d = map(int, day.split("-"))
    h, mi = map(int, hm.split(":"))
    t = D.datetime(y, m, d, h, mi) + D.timedelta(minutes=minutes)
    return t.strftime("%Y-%m-%d"), t.strftime("%H:%M")


# ---------- text ----------

def clean(s, n=120):
    """One tidy line of plain text, at most n characters, or '' if unusable."""
    if not isinstance(s, str):
        return ""
    s = unicodedata.normalize("NFC", s)
    s = s.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x00A0: " ", 0x2013: "-", 0x2014: "-"})
    s = re.sub(r"<[^>]{0,200}>", " ", s)
    s = s.replace("<", " ").replace(">", " ")
    s = "".join(c if c.isprintable() else " " for c in s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > n:
        cut = s[:n + 1]
        s = (cut[:cut.rfind(" ")] if " " in cut[n // 2:] else s[:n]).rstrip(" ,;:-")
    return s if len(s) > 2 else ""


def ok_text(s, n=120):
    return isinstance(s, str) and 2 < len(s) <= n and not re.search(r"[<>\n\r\t]", s)


_DROP = {"fc", "afc", "the", "and", "at", "live", "tour", "uk", "presents", "an", "a",
         "evening", "with", "in", "concert", "show", "night", "of"}


def words(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("&", " and ")
    return [w for w in re.findall(r"[a-z0-9]+", s) if w not in _DROP]


def norm(s):
    return " ".join(words(s))


def home_side(name):
    """'Wigan Athletic v Barnsley, Brick Stadium' -> 'wigan athletic'. '' if not a fixture."""
    m = re.match(r"^(?:[^:]{0,30}: )?(.+?) v (.+)$", name)
    return norm(m.group(1)) if m else ""


def same_event(a, b):
    """Do two FOUND rows describe the same thing on the same day?"""
    if a[2] != b[2]:
        return False
    # Same venue named after the last comma, finishing within two hours: one show, however it is titled.
    va, vb = a[0].rsplit(", ", 1), b[0].rsplit(", ", 1)
    if (a[1] == b[1] and len(va) == 2 and len(vb) == 2 and norm(va[1]) and norm(va[1]) == norm(vb[1])
            and is_hm(a[3]) and is_hm(b[3])):
        gap = abs((int(a[3][:2]) * 60 + int(a[3][3:])) - (int(b[3][:2]) * 60 + int(b[3][3:])))
        if min(gap, 1440 - gap) <= 120:
            return True
    ha, hb = home_side(a[0]), home_side(b[0])
    if ha or hb:
        return bool(ha) and ha == hb
    if a[1] != b[1]:
        return False
    wa, wb = set(words(a[0])), set(words(b[0]))
    if not wa or not wb:
        return False
    both = len(wa & wb)
    return both / len(wa | wb) >= 0.6 or (both >= 2 and (wa <= wb or wb <= wa))


# ---------- row checks (the same limits the daily script uses) ----------

def ok_found(e, today):
    return (isinstance(e, list) and len(e) in (6, 7) and ok_text(e[0]) and e[1] in EVENT_ZONES
            and day_in(e[2], today) and is_hm(e[3]) and isinstance(e[4], (int, float))
            and not isinstance(e[4], bool) and 0.1 <= e[4] <= 0.95 and e[5] in (0, 1)
            and not isinstance(e[5], bool) and (len(e) == 6 or ok_text(e[6], 80)))


def ok_tr(v, today):
    return (isinstance(v, list) and len(v) == 5 and all(isinstance(x, str) and _STAMP.fullmatch(x) for x in v[:2])
            and is_day(v[0][:10]) and is_day(v[1][:10]) and is_hm(v[0][11:]) and is_hm(v[1][11:])
            and v[0] < v[1] and day_in(v[1][:10], today, 0, 400) and isinstance(v[2], str) and v[2]
            and set(v[2].split(" ")) <= ZONES and isinstance(v[3], (int, float)) and not isinstance(v[3], bool)
            and 0.05 <= v[3] <= 0.3 and ok_text(v[4], 140))


def ok_road(v, today):
    num = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)
    return (isinstance(v, list) and len(v) == 6 and ok_text(v[0], 140) and num(v[1]) and num(v[2]) and num(v[3])
            and 53 < v[1] < 54.2 and -3.4 < v[2] < -1.9 and 1 <= v[3] <= 10
            and day_in(v[4], today, -400, 400) and day_in(v[5], today, 0, 400) and v[4] <= v[5])


def ok_cruise(v, today):
    return (isinstance(v, list) and len(v) == 4 and ok_text(v[0], 60) and day_in(v[1], today, 0, 400)
            and is_hm(v[2]) and is_hm(v[3]))


def ok_cup(v, today):
    return (isinstance(v, list) and len(v) == 5 and all(ok_text(x) for x in (v[0], v[1], v[4]))
            and day_in(v[2], today, 0, 400) and is_hm(v[3]))


def ok_run(v, today):
    return (isinstance(v, list) and len(v) in (7, 8) and v[0] in ZONES and day_in(v[1], today, -30, 400)
            and day_in(v[2], today, 0, 400) and v[1] <= v[2] and is_hm(v[3]) and is_hm(v[4]) and v[3] < v[4]
            and isinstance(v[5], (int, float)) and not isinstance(v[5], bool) and 0.05 <= v[5] <= 0.6
            and ok_text(v[6], 140) and (len(v) == 7 or ok_text(v[7], 80)))


def ok_hol(k, v, today):
    return day_in(k, today, -400, 800) and ok_text(v, 60)


def ok_moved(k, v, today):
    return (isinstance(k, str) and bool(_CLUB.fullmatch(k)) and isinstance(v, list) and len(v) == 2
            and day_in(v[0], today, -7, 400) and is_hm(v[1]))


def ok_ko(k, v, today):
    return isinstance(k, str) and bool(_CLUB.fullmatch(k)) and is_hm(v)


ROW_OK = {"FOUND": ok_found, "TR": ok_tr, "ROADS": ok_road, "CRUISE": ok_cruise, "CUPS": ok_cup, "RUN": ok_run}
ITEM_OK = {"HOL0": ok_hol, "MOVED": ok_moved, "KO": ok_ko}

IDENT = {
    "FOUND": lambda r: norm(r[0]) + "|" + r[2],
    "TR": lambda r: r[0] + "|" + r[4],
    "ROADS": lambda r: r[0],
    "CRUISE": lambda r: norm(r[0]) + "|" + r[1],
    "CUPS": lambda r: "|".join(r[:3]),
    "RUN": lambda r: "|".join((r[0], r[1], r[3], r[6])),
}


def _same_cruise(a, b):
    return a[1] == b[1] and norm(a[0]) == norm(b[0])


_ROAD = re.compile(r"\b[AM]\d{1,4}(?:\(M\))?")


def same_road(a, b):
    """Two ROADS rows about the same stretch: same message, or same road number, same kind
    (slip road or main carriageway), close by, on overlapping days."""
    if a[0] == b[0]:
        return True
    ra, rb = set(_ROAD.findall(a[0])), set(_ROAD.findall(b[0]))
    if not (ra & rb) or a[4] > b[5] or b[4] > a[5]:
        return False
    if ("slip" in a[0].lower()) != ("slip" in b[0].lower()):
        return False
    return ((a[1] - b[1]) * 69.0) ** 2 + ((a[2] - b[2]) * 41.2) ** 2 <= 2.5 ** 2


# Words that say nothing about WHICH train problem it is.
_RAIL_WORDS = set("""train trains tram trams bus buses replace replaces replaced replacement between late
night early morning evening last first no not to from until till will affect affected service services on
some are is be changed change most stop stops by about after before strike strikes industrial action line
lines closed closure blocked all disruption disrupted major minor cancelled cancellations next hours hour
national rail trains: expected due running run reduced fewer amended altered timetable day days monday
tuesday wednesday thursday friday saturday sunday january february march april may june july august
september october november december further notice station stations few those nearly half third of""".split())


def _tr_words(msg):
    msg = re.sub(r" \(checked [A-Z][a-z][a-z] [0-9:]{5}\)\Z", "", msg)    # a live alert's "(checked Tue 15:10)" is not about the trouble
    return {w for w in words(msg) if w not in _RAIL_WORDS and not w.isdigit()}


def tr_minutes(r):
    """How long a TR row runs, in minutes."""
    try:
        return (from_uk(r[1][:10], r[1][11:]) - from_uk(r[0][:10], r[0][11:])).total_seconds() / 60
    except Exception:
        return 0


def same_tr(a, b):
    """Two train or tram rows about the same trouble.

    Trams: same hours and an area in common is enough (one network, few closures).
    Trains: they must also name something in common (a place or an operator), because a
    strike on one company and engineering work on another often share a station and a day.
    The row already in the file wins, which avoids counting one problem twice.
    """
    if a[0] == b[0] and a[4] == b[4]:
        return True
    tram_a, tram_b = "tram" in a[4].lower(), "tram" in b[4].lower()
    if tram_a != tram_b:
        return False
    if a[0] >= b[1] or b[0] >= a[1]:
        return False
    if not set(a[2].split(" ")) & set(b[2].split(" ")):
        return False
    return tram_a or bool(_tr_words(a[4]) & _tr_words(b[4]))


def same_cup(a, b):
    """The same cup tie: same home club on the same day, or the same opponent and cup within ten days."""
    if a[0] != b[0]:
        return False
    if a[2] == b[2]:
        return True
    try:
        gap = abs((D.date.fromisoformat(a[2]) - D.date.fromisoformat(b[2])).days)
    except ValueError:
        return False
    return gap <= 10 and norm(a[1]) == norm(b[1]) and norm(a[4]) == norm(b[4])


SAME = {
    "FOUND": same_event,
    "TR": same_tr,
    "ROADS": same_road,
    "CRUISE": _same_cruise,
    "CUPS": same_cup,
    "RUN": lambda a, b: a[0] == b[0] and a[1] == b[1] and a[3] == b[3] and norm(a[6]) == norm(b[6]),
}

# Has a row run out? Used to drop a source's old rows when it can't be reached.
def _over(slot, r, now):
    try:
        if slot == "TR":
            return from_uk(r[1][:10], r[1][11:]) <= now
        if slot == "ROADS":
            return r[5] < uk(now).strftime("%Y-%m-%d")
        if slot == "CRUISE":
            return r[1] < uk(now).strftime("%Y-%m-%d")
        if slot == "RUN":
            return r[2] < uk(now).strftime("%Y-%m-%d")
        if slot == "CUPS":
            return r[2] < uk(now).strftime("%Y-%m-%d")
        if slot == "FOUND":
            return r[2] < (uk(now) - D.timedelta(days=1)).strftime("%Y-%m-%d")
    except Exception:
        return True
    return False


def _gap(a, b):
    """Minutes between two 'HH:MM' times, the short way round the clock."""
    if not (is_hm(a) and is_hm(b)):
        return 0
    d = abs(int(a[:2]) * 60 + int(a[3:]) - int(b[:2]) * 60 - int(b[3:]))
    return min(d, 1440 - d)


def _on_now(r, now):
    """Is this event row's finish still ahead, and less than two hours away?"""
    try:
        day = r[2] if r[3] > "06:00" else add_minutes(r[2], "12:00", 1440)[0]
        left = (from_uk(day, r[3]) - now).total_seconds() / 60
        return -45 <= left <= 120
    except Exception:
        return False


def key(r):
    return json.dumps(r, ensure_ascii=False, separators=(",", ":"))


# ---------- live alerts from the cloud check ----------

# A separate cloud task reads official pages every three hours and keeps a few "live alert" rows in TR
# and ROADS. Each one ends with the day and UK time it was last confirmed: "... (checked Tue 15:10)".
# That task rewrites or removes them at its next run, so they are neither a feed's rows nor a person's
# choice: a road feed never stands aside for one, and taking one away says nothing about the feed's own row.
_LIVE = re.compile(r" \(checked (Mon|Tue|Wed|Thu|Fri|Sat|Sun) ([01][0-9]|2[0-3]):([0-5][0-9])\)\Z")
_LIVE_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_LIVE_TEXT = {"TR": 4, "ROADS": 0}
LIVE_STALE_HOURS = 8    # the check runs every 3 hours by day, with one 6-hour gap overnight


def live_age(slot, r, now):
    """Hours since a live alert was last confirmed. None if the row is not a live alert."""
    i = _LIVE_TEXT.get(slot)
    if i is None or not (isinstance(r, list) and len(r) > i and isinstance(r[i], str)):
        return None
    m = _LIVE.search(r[i])
    if not m:
        return None
    # The latest moment with that weekday and UK clock time that is not in the future. A few minutes ahead is
    # only two clocks disagreeing. Worked out in real time, so midnight and the clock changes come out right.
    limit = now + D.timedelta(minutes=15)
    day0 = uk(now).date()
    for back in range(-1, 8):
        day = day0 - D.timedelta(days=back)
        if day.weekday() != _LIVE_DAYS.index(m.group(1)):
            continue
        for fold in (1, 0):
            seen = D.datetime(day.year, day.month, day.day, int(m.group(2)), int(m.group(3)), tzinfo=UK, fold=fold).astimezone(UTC)
            if seen <= limit:
                return max(0.0, (now - seen).total_seconds() / 3600)
    return None


def stale_live(slot, r, now):
    """A live alert that the cloud check has not confirmed again in time (it may have stopped running)."""
    return (live_age(slot, r, now) or 0) > LIVE_STALE_HOURS


def drop_stale_live(data, now):
    """Take stale live alerts out of the train and road lists. Returns how many went."""
    gone = 0
    for slot in _LIVE_TEXT:
        rows = data.get(slot)
        if not isinstance(rows, list):
            continue
        keep = [r for r in rows if not stale_live(slot, r, now)]
        if len(keep) != len(rows):
            gone += len(rows) - len(keep)
            data[slot] = keep
    return gone


# ---------- state ----------

def blank_state():
    return {"version": 1, "sources": {}}


def src_state(state, sid):
    s = state["sources"].setdefault(sid, {})
    s.setdefault("rows", {})
    s.setdefault("hidden", {})
    return s


def owned_keys(state, slot):
    """Every row in this slot that some updater added."""
    out = set()
    for s in state.get("sources", {}).values():
        rows = s.get("rows", {}).get(slot)
        if isinstance(rows, list):
            out.update(key(r) for r in rows)
    return out


def owned_items(state, slot):
    out = {}
    for s in state.get("sources", {}).values():
        rows = s.get("rows", {}).get(slot)
        if isinstance(rows, dict):
            out.update(rows)
    return out


# ---------- merging one source into data ----------

HIDE_DAYS = 3      # how long a removal by hand is remembered after the feed stops listing the row
TRAIL_HOURS = 48   # how long the updater remembers rows it has itself replaced or removed


def stamp(now):
    return now.strftime("%Y-%m-%dT%H:%MZ")


def _within(when, now, hours):
    try:
        return (now - parse_iso(when)).total_seconds() <= hours * 3600
    except Exception:
        return False


def hidden_rows(state, slot, but=None):
    """Rows that were taken out by hand, as remembered by every source (except `but`)."""
    out = []
    for sid, s in state.get("sources", {}).items():
        if sid == but:
            continue
        for h in s.get("hidden", {}).get(slot, []):
            if isinstance(h, dict) and isinstance(h.get("row"), list):
                out.append(h["row"])
    return out


def trail_keys(state, slot, now):
    """Rows the updaters themselves replaced or removed lately (apply_list keeps them under "old")."""
    out = set()
    for s in state.get("sources", {}).values():
        old = s.get("old", {})
        for t in old.get(slot, []) if isinstance(old, dict) else []:
            if isinstance(t, list) and len(t) == 2 and _within(t[1], now, TRAIL_HOURS):
                out.add(t[0])
    return out


def missing_rows(data, state, now):
    """How many rows the updaters own that are no longer in the file, though not yet finished.

    The daily check removes a few rows at a time. Dozens going at once means an older
    copy of the file was saved over a newer one, not that somebody removed them.
    """
    n = 0
    for slot in LIST_SLOTS:
        have = {key(r) for r in data.get(slot, [])} if isinstance(data.get(slot), list) else set()
        for s in state.get("sources", {}).values():
            rows = s.get("rows", {}).get(slot, [])
            if isinstance(rows, list):
                n += sum(1 for r in rows if key(r) not in have and not _over(slot, r, now))
    return n


def apply_list(data, state, sid, slot, wanted, now, notes, rolled_back=False, keep_tonight=True):
    """Swap this source's old rows in a list slot for its new ones.

    rolled_back: the file is known to be an older copy, so missing rows are put back
    instead of being taken as removed by hand.
    """
    today = uk(now).date()
    ok, ident, same = ROW_OK[slot], IDENT[slot], SAME[slot]
    st = src_state(state, sid)
    prev = st["rows"].get(slot, [])
    cur = data.get(slot)
    if not isinstance(cur, list):
        raise Bad(f"{slot} is missing from data.json")
    cur_keys = {key(r) for r in cur}

    # Rows this source replaced or removed lately. If one is back in the file, an older copy of
    # the file has been saved over a newer one: that row is still ours to replace, not a hand-made row.
    stored = [t for t in st.setdefault("old", {}).get(slot, []) if isinstance(t, list) and len(t) == 2]
    trail = [t for t in stored if _within(t[1], now, TRAIL_HOURS)]
    back = {t[0] for t in trail} & cur_keys
    if back:
        rolled_back = True
    prev_keys = {key(r) for r in prev} | back
    others = owned_keys(state, slot) - prev_keys
    # Live road alerts from the cloud check come and go by themselves: a feed neither stands aside for one
    # nor reads its going as a row taken out by hand.
    foreign = [r for r in cur if key(r) not in prev_keys and not (slot == "ROADS" and live_age(slot, r, now) is not None)]
    hand_keys = {key(r) for r in foreign if key(r) not in others}

    good = []
    for r in wanted:
        if not ok(r, today):
            raise Bad(f"{sid}: bad {slot} row {key(r)[:160]}")
        if all(key(r) != key(x) for x in good):
            good.append(r)

    def covers(a, b):
        """Is row b the feed's (perhaps re-worded or re-timed) version of row a?"""
        if ident(a) == ident(b):
            return True
        # Train rows are "the same trouble" on one shared area and name. That is right for not counting a
        # problem twice, but taking one notice out by hand must not keep a different alert away:
        # here the words or the start must match as well.
        return same(a, b) and (slot != "TR" or a[4] == b[4] or a[0] == b[0])

    def listed(row):
        return any(covers(row, g) for g in good)

    # --- what was taken out by hand stays out ---
    hidden = [h for h in st["hidden"].get(slot, []) if isinstance(h, dict) and isinstance(h.get("row"), list)]

    def is_hidden(row, more=()):
        return any(covers(h, row) for h in [x["row"] for x in hidden] + list(more))

    if not rolled_back:
        # 1. One of our rows has gone from the file while the feed still lists it.
        for r in prev:
            if key(r) not in cur_keys and not _over(slot, r, now) and listed(r) and not is_hidden(r):
                hidden.append({"row": r})
        # 2. A hand-made row we stood aside for has gone, and nothing by hand replaces it.
        for sh in st.get("shadow", {}).get(slot, []):
            mine_row, twin = sh.get("row"), sh.get("twin")
            if not (isinstance(mine_row, list) and isinstance(twin, list)):
                continue
            if slot == "ROADS" and live_age(slot, twin, now) is not None:
                continue    # a shadow written before live alerts were told apart: its going is not a removal by hand
            hand_now = [x for x in foreign if key(x) in hand_keys]
            if (key(twin) not in cur_keys and not _over(slot, twin, now) and listed(mine_row)
                    and not any(same(x, mine_row) for x in hand_now) and not is_hidden(mine_row)):
                hidden.append({"row": mine_row})
    kept = []
    for h in hidden:
        if _over(slot, h["row"], now):
            continue
        if listed(h["row"]):
            h.pop("gone", None)
        else:
            h.setdefault("gone", stamp(now))       # remembered for a few days in case the feed lists it again
            if not _within(h["gone"], now, HIDE_DAYS * 24):
                continue
        kept.append(h)
    hidden = kept[-200:]
    elsewhere = hidden_rows(state, slot, but=sid)
    if not rolled_back:
        # A row of another source that has gone from the file was taken out by hand as well, even if
        # that source has not had its next turn yet to remember it (a daily source, or one that is failing).
        for other, s in state.get("sources", {}).items():
            rows = s.get("rows", {}).get(slot) if other != sid else None
            if isinstance(rows, list):
                elsewhere += [r for r in rows if key(r) not in cur_keys and not _over(slot, r, now)]
    for h in hidden:
        notes.append(f"{sid}: {slot} '{h['row'][4] if slot == 'TR' else h['row'][0]}' was removed by hand, so it stays out")

    # --- build this source's rows ---
    def blocks(x, r):
        """Does row x, already in the file, stand in for the feed's row r?"""
        if not same(x, r):
            return False
        if slot == "TR":
            # A live alert already showing (its hours may have moved on) is not withdrawn because it has
            # grown to touch a hand-made row.
            if key(x) in hand_keys and any(key(p) in cur_keys and covers(p, r) for p in prev):
                return False
            long_x, long_r = tr_minutes(x) > 1440, tr_minutes(r) > 1440
            if long_r and not long_x:
                return False    # a row of a few hours must not hide weeks of planned work on every other day
            if key(x) not in hand_keys and long_x != long_r:
                return False    # weeks of planned work and a live alert from another feed are different things
        return True

    mine, shadow = [], []
    for r in good:
        if is_hidden(r, elsewhere):
            continue
        twin = next((x for x in foreign if blocks(x, r)), None)
        if twin is not None:
            if key(twin) in hand_keys:
                if slot != "TR":
                    shadow.append({"row": r, "twin": twin})
                if slot == "FOUND" and _gap(twin[3], r[3]) >= (5 if r[5] else 30):
                    notes.append(f"{sid}: '{twin[0]}' on {twin[2]} is listed to finish {twin[3]}, the feed "
                                 f"{'says' if r[5] else 'suggests'} {r[3]}")
                if slot == "CUPS" and (twin[2] != r[2] or twin[3] != r[3]):
                    notes.append(f"{sid}: {twin[0]} v {twin[1]} is listed for {twin[2]} {twin[3]} by hand, "
                                 f"the feed says {r[2]} {r[3]}")
            continue
        mine.append(r)
    if slot == "FOUND" and keep_tonight:
        # A feed may stop listing a show once it has started. Keep tonight's row until the crowd has gone.
        for r in prev:
            if (key(r) in cur_keys and not listed(r) and _on_now(r, now)
                    and not any(same(x, r) for x in foreign + mine)):
                mine.append(r)
    if len(mine) + len([r for r in foreign if key(r) in others]) > MAX_AUTO[slot]:
        raise Bad(f"{sid}: {len(mine)} more {slot} rows would pass the limit of {MAX_AUTO[slot]}")

    # Rows that stay keep their place, so the file only changes when something really changed.
    mine_keys = {key(r) for r in mine}
    merged = [r for r in cur if key(r) not in prev_keys or key(r) in mine_keys]
    merged += [r for r in mine if key(r) not in cur_keys]
    if slot == "FOUND":
        merged.sort(key=lambda e: (e[2], e[0]))
    data[slot] = merged
    st["rows"][slot] = mine

    # Only rows this run itself took out of the file. A row that had already gone was removed by hand:
    # if a person puts it back, it is theirs.
    fresh = [[k, stamp(now)] for k in sorted(({key(r) for r in prev} & cur_keys) - mine_keys) if k not in {t[0] for t in trail}]
    # Entries that have aged out are dropped when a new one is added or when all have aged out, not one
    # by one: otherwise state.json would change, and be saved, hour after hour with nothing new in it.
    trail = (trail + fresh)[-50:] if fresh or not trail else stored
    for name, value in (("hidden", hidden), ("shadow", shadow), ("old", trail)):
        box = st.setdefault(name, {})
        if value:
            box[slot] = value
        else:
            box.pop(slot, None)
        if not box and name != "hidden":
            st.pop(name, None)
    added = len([r for r in mine if key(r) not in cur_keys])
    gone = len([r for r in cur if key(r) in prev_keys and key(r) not in mine_keys])
    return added, gone


def apply_dict(data, state, sid, slot, wanted, now, notes):
    """Add this source's entries to a dictionary slot. An entry made by hand always wins."""
    today = uk(now).date()
    ok = ITEM_OK[slot]
    st = src_state(state, sid)
    prev = st["rows"].get(slot, {})
    cur = data.get(slot)
    if not isinstance(cur, dict):
        raise Bad(f"{slot} is missing from data.json")
    for k, v in wanted.items():
        if not ok(k, v, today):
            raise Bad(f"{sid}: bad {slot} entry {k}: {key(v)[:120]}")
    out = dict(cur)
    mine, added, gone = {}, 0, 0
    for k, v in prev.items():
        if k in out and out[k] == v and k not in wanted:
            del out[k]
            gone += 1
    cup_days = {f"{c[2]}|{c[0]}" for c in data.get("CUPS", []) if isinstance(c, list) and len(c) >= 3}
    twin_slot = {"KO": "MOVED", "MOVED": "KO"}.get(slot)
    twin = data.get(twin_slot, {}) if twin_slot else {}
    twin_auto = owned_items(state, twin_slot) if twin_slot else {}
    for k, v in wanted.items():
        ours = k in prev and cur.get(k) == prev[k]
        if k in twin and twin_auto.get(k) != twin[k]:
            notes.append(f"{sid}: {slot} {k} left out because {twin_slot} has a hand-made entry for that game")
            if ours:
                out.pop(k, None)
            continue
        if slot == "MOVED" and k in cup_days:
            # The site applies MOVED to cup ties too, so this would drag a cup tie to the league game's new day.
            notes.append(f"{sid}: MOVED {k} left out because a cup tie is listed for that club on that day")
            if ours:
                out.pop(k, None)
            continue
        if k not in out or ours:
            if out.get(k) != v:
                added += 1
            out[k] = v
            mine[k] = v
        elif out[k] != v and slot != "HOL0":
            notes.append(f"{sid}: {slot} {k} is {key(out[k])} by hand, the feed says {key(v)}")
    data[slot] = out
    st["rows"][slot] = mine
    return added, gone


def keep_last_good(data, state, sid, now):
    """The source could not be read. Keep what it gave last time, minus anything that has run out."""
    st = src_state(state, sid)
    dropped = 0
    for slot, prev in list(st["rows"].items()):
        if not isinstance(prev, list) or slot not in LIST_SLOTS:
            continue
        dead = {key(r) for r in prev if _over(slot, r, now)}
        if not dead:
            continue
        others = owned_keys(state, slot) - {key(r) for r in prev}
        data[slot] = [r for r in data.get(slot, []) if key(r) not in dead or key(r) in others]
        st["rows"][slot] = [r for r in prev if key(r) not in dead]
        dropped += len(dead)
    return dropped


def clear_source(data, state, sid):
    """Take out every row this source still has in the file (used when it has been failing too long)."""
    st = src_state(state, sid)
    dropped = 0
    for slot, prev in list(st["rows"].items()):
        if isinstance(prev, list) and slot in LIST_SLOTS:
            others = owned_keys(state, slot) - {key(r) for r in prev}
            mine = {key(r) for r in prev}
            before = len(data.get(slot, []))
            data[slot] = [r for r in data.get(slot, []) if key(r) not in mine or key(r) in others]
            dropped += before - len(data[slot])
            st["rows"][slot] = []
        elif isinstance(prev, dict) and slot in DICT_SLOTS:
            for k, v in prev.items():
                if data.get(slot, {}).get(k) == v:
                    del data[slot][k]
                    dropped += 1
            st["rows"][slot] = {}
    return dropped


# ---------- whole-file checks before saving ----------

def check_file(before, after, state_before, state_after, now):
    """Raise Bad unless the finished file is safe to publish."""
    today = uk(now).date()
    if set(before) - set(after):
        raise Bad(f"keys went missing: {sorted(set(before) - set(after))}")
    if set(after) - set(before):
        raise Bad(f"unexpected new keys: {sorted(set(after) - set(before))}")
    for k in before:
        if type(before[k]) is not type(after[k]):
            raise Bad(f"{k} changed type")
    for k in PROTECTED:
        if k in before and key(before[k]) != key(after[k]):
            raise Bad(f"{k} must not be changed by an updater")
    if not isinstance(after.get("CL"), list) or not after["CL"]:
        raise Bad("CL is empty")
    for slot in LIST_SLOTS:
        if slot not in before:
            continue
        # An older copy of one of our own rows, back in the file, is ours to replace (see apply_list).
        was_auto = owned_keys(state_before, slot) | trail_keys(state_before, slot, now)
        after_keys = {key(r) for r in after[slot]}
        lost = [r for r in before[slot] if key(r) not in was_auto and key(r) not in after_keys
                and not stale_live(slot, r, now)]
        if lost:
            raise Bad(f"{slot}: {len(lost)} hand-made rows would be lost, e.g. {key(lost[0])[:120]}")
        now_auto = owned_keys(state_after, slot)
        was_there = {key(r) for r in before[slot]}
        for r in after[slot]:
            # Only rows that are new in this run are tested: a row already published must never stop the next save.
            if key(r) in now_auto and key(r) not in was_there and not ROW_OK[slot](r, today) and not _over(slot, r, now):
                raise Bad(f"{slot}: automatic row fails checks: {key(r)[:160]}")
        if len([r for r in after[slot] if key(r) in now_auto]) > MAX_AUTO[slot]:
            raise Bad(f"{slot}: too many automatic rows")
        if len(after_keys) != len(after[slot]):
            dup = len(after[slot]) - len(after_keys)
            if dup > len(before[slot]) - len({key(r) for r in before[slot]}):
                raise Bad(f"{slot}: {dup} duplicate rows")
    for slot in DICT_SLOTS:
        if slot not in before:
            continue
        was_auto = owned_items(state_before, slot)
        for k, v in before[slot].items():
            if was_auto.get(k) == v and k in was_auto:
                continue
            if after[slot].get(k) != v:
                raise Bad(f"{slot}: hand-made entry {k} would be changed")
    if len(after.get("FOUND", [])) < MIN_FOUND:
        raise Bad("fewer than 100 events left")
    for e in after["FOUND"]:
        if not (isinstance(e, list) and len(e) >= 5 and all(isinstance(x, str) for x in e[:4])):
            raise Bad(f"FOUND row has the wrong shape: {key(e)[:120]}")
    text = dump(after)
    if len(text.encode()) > MAX_BYTES:
        raise Bad("data.json would be too big")
    json.loads(text)
    return text


def dump(data):
    """Exactly the layout the daily script writes."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def dump_state(state):
    return json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
