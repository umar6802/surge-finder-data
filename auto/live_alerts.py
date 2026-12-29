"""Saves the "live alerts" found by the separate cloud check. Standard library only.

A cloud task looks every three hours for train trouble and motorway closures that are
going on right now. It writes what it confirmed to changes.json and runs this script:

    python3 auto/live_alerts.py /tmp/alerts

The folder must hold live.json (the newest data.json) and changes.json:

    {"trains": [["2026-12-29 15:10", "2026-12-29 18:00", "pstn bpool", 0.2, "No trains ..."]],
     "roads":  [["M6 northbound closed J27 to J28 ...", 53.62, -2.69, 6, "2026-12-29", "2026-12-29"]]}

The script writes data.json and msg.txt (a commit message) there, or prints NO CHANGE,
or prints STOP and writes nothing. The rules it keeps:

- A live alert is a train or road row whose message ends "(checked Tue 15:10)". The script
  adds that ending itself. Those are the only rows it adds, changes or removes; every other
  row and every other part of the file comes out exactly as it went in.
- The list starts again from nothing at every run: only what is in changes.json this time
  is in the file afterwards. That is how finished alerts disappear.
- Every alert is checked (times, areas, place on the map, length, wording). One bad alert
  stops the whole save and says why.
- A train alert is left out when a row already in the file says at least as much, so the
  same trouble is never counted twice. Road rows are only lines of text on the site, so a
  crash and planned works on the same stretch may both show.
"""
import datetime as D
import json
import os
import re
import sys

ZONES = frozenset(
    "alt anfield bburn bolton bpool burn bury concert deansgate deep dock etihad "
    "fallow haydock hd heaton lime lpl nq ot pcity picc pstn roch salf sq stock tc "
    "vic walton warr wigan wirral wyth".split()
)
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MARK = re.compile(r" \(checked (Mon|Tue|Wed|Thu|Fri|Sat|Sun) ([01][0-9]|2[0-3]):[0-5][0-9]\)\Z")
WHEN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} ([01][0-9]|2[0-3]):[0-5][0-9]")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
ROAD = re.compile(r"\b(?:M[0-9]{1,3}|A[0-9]{1,4}\(M\))(?![0-9A-Za-z(])")
WAY = re.compile(r"\b(?:north|south|east|west)bound\b|\b(?:anti-?)?clockwise\b|\bboth directions\b", re.I)

MAX_TRAINS, MAX_ROADS, MAX_AREAS = 6, 4, 8
TEXT_MIN, TEXT_MAX = 12, 110
MAX_BYTES = 700_000
AHEAD = D.timedelta(hours=24)       # an alert may run this far ahead; the next check renews it
BACK = D.timedelta(hours=24)        # ... and may have begun this long ago
SLACK = D.timedelta(hours=1)        # a live alert has already begun, give or take

# Roughly where each motorway runs inside the site's map (south, north, west, east), with a margin.
# Only to catch an alert placed on the wrong side of the region: checked against National Highways'
# own closure data for the M6, M53, M56, M57, M60, M61, M62, M65, M67 and M602.
ROAD_BOX = {
    "M6": (53.25, 53.95, -2.82, -2.33), "M53": (53.25, 53.44, -3.10, -2.82), "M55": (53.74, 53.84, -3.04, -2.66),
    "M56": (53.25, 53.43, -2.92, -2.19), "M57": (53.38, 53.52, -2.97, -2.77), "M58": (53.49, 53.57, -2.98, -2.66),
    "M60": (53.38, 53.58, -2.44, -2.06), "M61": (53.49, 53.77, -2.70, -2.31), "M62": (53.37, 53.67, -2.94, -1.98),
    "M65": (53.68, 53.89, -2.72, -2.11), "M66": (53.54, 53.73, -2.36, -2.23), "M67": (53.43, 53.48, -2.17, -2.03),
    "M602": (53.46, 53.51, -2.40, -2.24), "A627(M)": (53.53, 53.62, -2.21, -2.10), "A57(M)": (53.46, 53.49, -2.27, -2.21),
}

# Words that say nothing about WHICH train problem it is.
PLAIN = frozenset("""train trains bus buses replace replaces replaced replacement between late night early morning
evening last first no not to from until till will affect affected service services on some are is be changed change
most stop stops by about after before strike strikes industrial action line lines closed closure blocked all
disruption disrupted major minor cancelled cancellations next hours hour national rail expected due running run
reduced fewer amended altered timetable day days monday tuesday wednesday thursday friday saturday sunday january
february march april may june july august september october november december further notice station stations few
those nearly half third of the and at a an in with fault because instead there""".split())


class Stop(Exception):
    """Something is wrong. Nothing is written."""


def uk_now(utc):
    """UK clock time for a naive UTC time (summer time runs from the last Sunday of March to the last of October)."""
    def last_sunday(month):
        d = D.datetime(utc.year, month, 31, 1)
        return d - D.timedelta(days=(d.weekday() + 1) % 7)
    return utc + D.timedelta(hours=1 if last_sunday(3) <= utc < last_sunday(10) else 0)


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) < 1e6


def when(s):
    try:
        return D.datetime.strptime(s, "%Y-%m-%d %H:%M") if isinstance(s, str) and WHEN.fullmatch(s) else None
    except ValueError:
        return None


def day(s):
    try:
        return D.date.fromisoformat(s) if isinstance(s, str) and DAY.fullmatch(s) else None
    except ValueError:
        return None


def text_fault(s):
    """Why a message cannot be used, or '' if it can."""
    if not isinstance(s, str) or not TEXT_MIN <= len(s) <= TEXT_MAX:
        return f"message must be {TEXT_MIN} to {TEXT_MAX} characters"
    if s != s.strip() or not s.isprintable() or re.search(r"[<>]|\s\s", s):
        return "message must be one plain line: no < or >, no line breaks, no double spaces"
    if re.search(r"\(checked|https?:|www\.|@", s, re.I):
        return 'message must not have "(checked", a web address or an @ in it'
    return ""


def train_faults(v, now):
    """Every reason a train alert is refused."""
    if not (isinstance(v, list) and len(v) == 5):
        return ["must be [start, end, areas, weight, message]"]
    a, b = when(v[0]), when(v[1])
    if not (a and b):
        return ['start and end must look like "2026-12-29 15:10" (UK time)']
    out = []
    if not a < b:
        out.append("end must be after start")
    if not now < b:
        out.append(f"end must be after now ({now:%Y-%m-%d %H:%M}): this alert is already over, leave it out")
    if not b <= now + AHEAD:
        out.append(f"end must be no later than {now + AHEAD:%Y-%m-%d %H:%M} (24 hours from now)")
    if not now - BACK <= a:
        out.append(f"start must be no earlier than {now - BACK:%Y-%m-%d %H:%M} (24 hours ago): use now")
    if not a <= now + SLACK:
        out.append("start must not be in the future: trouble that has not begun is not a live alert")
    areas = v[2].split(" ") if isinstance(v[2], str) else []
    if not (areas and len(areas) <= MAX_AREAS and len(set(areas)) == len(areas) and set(areas) <= ZONES):
        out.append(f"areas must be 1 to {MAX_AREAS} of the listed codes, each once, with single spaces")
    if not (is_num(v[3]) and 0.05 <= v[3] <= 0.3):
        out.append("weight must be 0.05 to 0.3")
    fault = text_fault(v[4])
    if fault:
        out.append(fault)
    elif not re.search(r"\btrains?\b", v[4], re.I):
        out.append('message must have the word "train" or "trains"')
    elif re.search(r"tram", v[4], re.I):
        out.append("message must not be about trams")
    return out


def train_row_ok(r):
    """A train row of any kind that is whole enough to compare with."""
    return (isinstance(r, list) and len(r) == 5 and when(r[0]) and when(r[1]) and isinstance(r[2], str)
            and is_num(r[3]) and isinstance(r[4], str))


def road_faults(v, today):
    """Every reason a road alert is refused."""
    if not (isinstance(v, list) and len(v) == 6):
        return ["must be [message, lat, lng, miles, first day, last day]"]
    out = []
    fault = text_fault(v[0])
    road = ROAD.search(v[0]) if isinstance(v[0], str) else None
    if fault:
        out.append(fault)
    elif not road or road.group() not in ROAD_BOX:
        out.append("message must begin with or contain one of these roads, written like this: " + ", ".join(ROAD_BOX))
    elif not re.search(r"\bclosed\b", v[0], re.I):
        out.append('message must have the word "closed"')
    if not (is_num(v[1]) and is_num(v[2])):
        out.append("lat and lng must be numbers")
    elif road and road.group() in ROAD_BOX:
        s, n, w, e = ROAD_BOX[road.group()]
        if not (s <= v[1] <= n and w <= v[2] <= e):
            out.append(f"that place is not on the {road.group()} inside our area ({s} to {n} north, {w} to {e} east): "
                       f"check the position, and leave the alert out if you are not sure of it")
    if not (is_num(v[3]) and 1 <= v[3] <= 10):
        out.append("miles must be 1 to 10")
    a, b = day(v[4]), day(v[5])
    one = D.timedelta(days=1)
    if not (a and b and a <= b and a in (today - one, today) and b in (today, today + one)):
        out.append("first day must be today or yesterday, last day today or tomorrow")
    return out


def name_words(msg):
    msg = MARK.sub("", msg)
    return {w for w in re.findall(r"[a-z0-9]+", msg.lower()) if w not in PLAIN and not w.isdigit()}


def covers_train(old, new, now_text):
    """Does a row already there say at least as much as the new alert, in every one of its areas?"""
    if not (train_row_ok(old) and "tram" not in old[4].lower()):
        return False
    return (old[0] < new[1] and new[0] < old[1] and old[0] <= max(new[0], now_text)
            and set(new[2].split(" ")) <= set(old[2].split(" ")) and round(new[3] - old[3], 3) <= 0.04
            and bool(name_words(old[4]) & name_words(new[4])))


def same_closure(a, b):
    """Two of this run's road alerts about one closure: same road, same side, same spot."""
    wa, wb = {w.lower() for w in WAY.findall(a[0])}, {w.lower() for w in WAY.findall(b[0])}
    both = "both directions"
    return (ROAD.search(a[0]).group() == ROAD.search(b[0]).group()
            and (not wa or not wb or bool(wa & wb) or both in wa or both in wb)
            and ((a[1] - b[1]) * 69.0) ** 2 + ((a[2] - b[2]) * 41.2) ** 2 <= 2.5 ** 2)


def is_mine(row, i):
    return isinstance(row, list) and len(row) > i and isinstance(row[i], str) and bool(MARK.search(row[i]))


def build(live, changes, utc):
    """Returns (new file text or None, lines to print, commit message). Raises Stop."""
    now = uk_now(utc)
    today = now.date()
    tag = f" (checked {DAYS[now.weekday()]} {now:%H:%M})"
    if not (isinstance(live, dict) and isinstance(live.get("TR"), list) and isinstance(live.get("ROADS"), list)
            and isinstance(live.get("STAMP"), str)):
        raise Stop("live.json is not in the right shape")
    if not (isinstance(changes, dict) and set(changes) == {"trains", "roads"}
            and isinstance(changes["trains"], list) and isinstance(changes["roads"], list)):
        raise Stop('changes.json must be {"trains": [...], "roads": [...]} and nothing else')
    bad = []
    for v in changes["trains"]:
        why = train_faults(v, now)
        if why:
            bad.append({"train alert": v, "refused because": why})
    for v in changes["roads"]:
        why = road_faults(v, today)
        if why:
            bad.append({"road alert": v, "refused because": why})
    if len(changes["trains"]) > MAX_TRAINS:
        bad.append(f"more than {MAX_TRAINS} train alerts")
    if len(changes["roads"]) > MAX_ROADS:
        bad.append(f"more than {MAX_ROADS} road alerts")
    if bad:
        raise Stop(json.dumps(bad, ensure_ascii=False, indent=1))

    lines = []
    now_text = f"{now:%Y-%m-%d %H:%M}"
    old_tr, old_roads = live["TR"], live["ROADS"]

    keep = [r for r in old_tr if not is_mine(r, 4)]
    trains = []
    for v in changes["trains"]:
        row = v[:4] + [v[4] + tag]
        twin = next((r for r in keep + trains if covers_train(r, row, now_text)), None)
        if twin is not None:
            lines.append(f'note: train alert left out, "{twin[4]}" already says as much: "{v[4]}"')
        else:
            trains.append(row)
    live["TR"] = keep + trains

    keep = [r for r in old_roads if not is_mine(r, 0)]
    roads = []
    for v in changes["roads"]:
        row = [v[0] + tag] + v[1:]
        twin = next((r for r in roads if same_closure(r, row)), None)
        if twin is not None:
            lines.append(f'note: road alert left out, it repeats "{MARK.sub("", twin[0])}": "{v[0]}"')
        else:
            roads.append(row)
    live["ROADS"] = keep + roads

    counts = f"{len(trains)} train alert{'s' * (len(trains) != 1)}, {len(roads)} road alert{'s' * (len(roads) != 1)}"
    if live["TR"] == old_tr and live["ROADS"] == old_roads:
        lines.append(f"NO CHANGE: the file already holds exactly these live alerts ({counts}). {now:%a %H:%M} UK.")
        return None, lines, ""
    stamp = utc.strftime("%Y-%m-%dT%H:%MZ")
    try:
        if stamp <= live["STAMP"]:      # the site reloads when the stamp changes, so it must always move on
            stamp = (D.datetime.strptime(live["STAMP"], "%Y-%m-%dT%H:%MZ") + D.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%MZ")
    except (ValueError, OverflowError):
        pass
    live["STAMP"] = stamp
    try:
        text = json.dumps(live, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        json.loads(text)
        size = len(text.encode("utf-8"))
    except (ValueError, UnicodeError) as e:
        raise Stop(f"the file cannot be written safely ({str(e)[:80]})")
    if size > MAX_BYTES:
        raise Stop("data.json would be too big")
    was = f"{sum(is_mine(r, 4) for r in old_tr)} train, {sum(is_mine(r, 0) for r in old_roads)} road"
    lines.append(f"OK live alerts now: {counts} (before: {was}). {size} bytes, stamp {stamp}")
    return text, lines, f"Live check: {counts}"


def main(folder=".", utc=None, out=print):
    utc = utc or D.datetime.now(D.timezone.utc).replace(second=0, microsecond=0, tzinfo=None)
    path = lambda name: os.path.join(folder, name)
    for name in ("data.json", "msg.txt"):       # never leave an older result lying about
        if os.path.exists(path(name)):
            os.remove(path(name))
    try:
        try:
            with open(path("live.json"), encoding="utf-8") as f:
                live = json.load(f)
            with open(path("changes.json"), encoding="utf-8") as f:
                changes = json.load(f)
        except (OSError, ValueError, RecursionError) as e:
            raise Stop(f"live.json or changes.json cannot be read ({type(e).__name__}: {str(e)[:80]})")
        text, lines, message = build(live, changes, utc)
    except Stop as e:
        out(f"STOP, nothing written: {e}")
        return 1
    for line in lines:
        out(line)
    if text is not None:
        with open(path("data.json"), "w", encoding="utf-8") as f:
            f.write(text)
        with open(path("msg.txt"), "w", encoding="utf-8") as f:
            f.write(message + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
