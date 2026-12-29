"""Planned full closures of motorways and trunk roads, from National Highways.

Two official feeds are read together, because neither is enough alone:

1. The 7-day Road Closure Report (a spreadsheet linked from
   nationalhighways.co.uk/roads-and-travel/live-travel-updates/road-closure-report/).
   It lists every FULL closure for the next seven days: which slip road or stretch
   of carriageway, and the start and end time. It has no coordinates.
2. The open-data map layer "Public Scheduled Road Closures" (ArcGIS). It has a line
   on the map for every works scheme, but its text only describes the whole scheme.

A closure is published only when it is in the report AND its scheme is in the map
layer, inside our area, at the same time. The report gives the words and the hours;
the map layer gives the point. Anything that does not join is left out.

Licence: both are published under the Open Government Licence v3.0.
Credit: "Contains National Highways data licensed under the Open Government Licence v3.0".

Limits:
- National Highways roads only (M6, M60, M62, M56, M61, M65, M66, M602, M57, M58, M55,
  M53, M67, A56, A556 ...). Not the Mancunian Way, the A580, the tunnels or any council road.
- The report is refreshed twice a day on working days only, and plans change at short
  notice, so a listed closure may not happen.
- The report only looks forward: once it is refreshed after midnight it no longer lists
  the night that is still in progress, so that night's row goes at the next run.
- The point is the middle of the works scheme, not the exact slip road, so it can be
  a mile or two out. Schemes spread over a long stretch are left out for that reason.
- Wording we do not recognise (lay-bys, services, part closures, lane closures, anything
  marked cancelled, provisional or "to be confirmed", notes in brackets) is left out.
"""
import datetime as D
import html
import io
import json
import os
import math
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from . import core, places
from .base import HERE, Source, get

PAGE = "https://nationalhighways.co.uk/roads-and-travel/live-travel-updates/road-closure-report/"
LAYER = ("https://services-eu1.arcgis.com/mZXeBXkkZpekxjXT/arcgis/rest/services/"
         "PublicScheduledRoadClosures/FeatureServer/0/query")
HOSTS = ("nationalhighways.co.uk", "www.nationalhighways.co.uk")

MAX_ROWS = 10
RADIUS = {"carriageway": 5, "slip": 3}   # miles around the point where the message is shown
SHORT = D.timedelta(hours=18)            # up to this long is "one night" (or one day)
WEEK = 7                                 # only closures starting in the next 7 days
STALE_DAYS = 7                           # a report with nothing newer than this is out of date
ONE_MIN = D.timedelta(minutes=1)
MIN_SCHEME = 25                          # scheme wording shorter than this is too vague to join on


class NhPlanned(Source):
    id = "nh_planned"
    label = "Planned motorway closures"
    group = "slow"
    needs = ()

    def fetch(self, env):
        # Three requests: the report page (the spreadsheet's address changes), the spreadsheet, the map layer.
        page = get(PAGE).decode("utf-8", "replace")
        link = xlsx_link(page)
        if not link:
            raise core.Bad("no spreadsheet link on the closure report page")
        return {"xlsx": get(link), "geo": get(layer_url())}

    def sample(self):
        out = {}
        for name, file in (("xlsx", "nh_planned.xlsx"), ("geo", "nh_planned.geojson")):
            with open(os.path.join(HERE, "samples", file), "rb") as f:
                out[name] = f.read()
        return out

    def parse(self, raw, now):
        if not isinstance(raw, dict) or "xlsx" not in raw or "geo" not in raw:
            raise core.Bad("expected the spreadsheet and the map layer")
        report = read_report(raw["xlsx"])
        features, cut_short = read_layer(raw["geo"])
        notes = []
        if cut_short:
            notes.append("the map layer reply was cut short, so some closures may be missing")

        now_uk = core.uk(now).replace(tzinfo=None)   # UK wall-clock, as the report writes its times
        today = now_uk.date()
        # A current report always has closures starting this week. (A far-off start date is a typing
        # slip in the report, so it does not count as proof that the report is current.)
        recent = [r["start"].date() for r in report if -STALE_DAYS <= (r["start"].date() - today).days <= 2 * WEEK]
        if not recent:
            raise core.Bad("the closure report is out of date (no closure starts within the last week or the next two)")

        closures, unread, off_road = [], set(), set()
        seen = set()
        for r in report:
            # Finished, or more than a week away: not wanted.
            if r["end"] <= now_uk or (r["start"].date() - today).days >= WEEK:
                continue
            where = read_location(r["location"])
            if where and where["road"] != tidy_road(r["road"]):
                where = None
            ident = (r["location"].lower(), r["start"], r["end"])
            if ident in seen:        # long closures are repeated on every day's sheet
                continue
            lines = join(r, features, where["road"] if where else tidy_road(r["road"]))
            if not lines:            # no matching scheme on the map in our area: leave it out
                if join(r, features, None):
                    # The scheme is here but is about another road, so its point would be a guess.
                    off_road.add(core.clean(r["location"], 90))
                continue
            if not where:
                unread.add(core.clean(r["location"], 90))
                continue
            seen.add(ident)
            closures.append(dict(where, start=r["start"], end=r["end"], scheme=r["scheme"], lines=lines))

        rows = build_rows(closures, now_uk)
        for text in sorted(unread)[:3]:
            notes.append(f"left out, wording not recognised: {text}")
        for text in sorted(off_road)[:3]:
            notes.append(f"left out, not on the same road as its works scheme: {text}")
        if len(rows) > MAX_ROWS:
            notes.append(f"more than {MAX_ROWS} planned closures this week; only the first {MAX_ROWS} are listed")
        out = {"ROADS": [r[1] for r in rows[:MAX_ROWS]]}
        if notes:
            out["_notes"] = notes
        return out


# ---------- fetching ----------

def xlsx_link(page):
    """The address of the report spreadsheet, read from the report page. '' if it is not there."""
    links = [html.unescape(h) for h in re.findall(r"""href\s*=\s*["']([^"'<>\s]+\.xlsx(?:\?[^"'<>\s]*)?)["']""", page, flags=re.I)]
    links.sort(key=lambda h: "closure" not in h.lower())   # the closure report first, if there are several
    for h in links:
        url = urllib.parse.urljoin(PAGE, h)
        parts = urllib.parse.urlsplit(url)
        # Only ever follow a link back to National Highways itself.
        if parts.scheme == "https" and parts.netloc.lower() in HOSTS:
            return url
    return ""


def layer_url():
    """One request for every scheduled closure whose line touches our area."""
    south, north, west, east = places.BOX
    query = {
        "where": "1=1",
        "geometry": f"{west},{south},{east},{north}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "description,road_number,scheduledplannedstartdate,scheduledplannedenddate",
        "outSR": "4326",
        "geometryPrecision": "5",
        "f": "geojson",
    }
    return LAYER + "?" + urllib.parse.urlencode(query)


# ---------- the spreadsheet (read with the standard library only) ----------

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_DOCREL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKGREL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_PART_LIMIT = 20_000_000      # one file inside the spreadsheet, unpacked (the real ones are under 200 KB)
_BOOK_LIMIT = 60_000_000      # all of them together


def _part(z, name, needed=True):
    """One XML file from inside the spreadsheet, parsed."""
    try:
        info = z.getinfo(name)
    except KeyError:
        if needed:
            raise core.Bad(f"the spreadsheet has no {name}") from None
        return None
    if info.file_size > _PART_LIMIT:
        raise core.Bad("the spreadsheet is far too big")
    data = z.read(name)
    # Excel writes plain UTF-8 with no document type. Anything else is not the report.
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data or b"\x00" in data[:200]:
        raise core.Bad("unexpected content in the spreadsheet")
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise core.Bad(f"{name} in the spreadsheet could not be read") from None


def _text(node):
    """The text of a shared or inline string, including text split into styled runs."""
    parts = [t.text or "" for t in node.findall(_MAIN + "t")]
    for run in node.findall(_MAIN + "r"):
        parts += [t.text or "" for t in run.findall(_MAIN + "t")]
    return "".join(parts)


def _sheets(z):
    """Each sheet as a list of rows; a row is {column letters: text}."""
    book = _part(z, "xl/workbook.xml")
    rels = _part(z, "xl/_rels/workbook.xml.rels")
    target = {r.get("Id"): r.get("Target") or "" for r in rels.findall(_PKGREL + "Relationship")}
    props = book.find(_MAIN + "workbookPr")
    from_1904 = props is not None and props.get("date1904") in ("1", "true")
    strings = _part(z, "xl/sharedStrings.xml", needed=False)
    shared = [_text(si) for si in strings.findall(_MAIN + "si")] if strings is not None else []
    out = []
    for sheet in book.findall(f"{_MAIN}sheets/{_MAIN}sheet"):
        path = target.get(sheet.get(_DOCREL + "id"), "")
        if not path:
            continue
        path = path[1:] if path.startswith("/") else "xl/" + path
        root = _part(z, path, needed=False)
        if root is None:
            continue
        rows = []
        for row in root.findall(f"{_MAIN}sheetData/{_MAIN}row"):
            cells = {}
            for i, c in enumerate(row.findall(_MAIN + "c")):
                m = re.match(r"[A-Z]+", c.get("r") or "")
                col = m.group(0) if m else str(i)
                kind = c.get("t")
                if kind == "inlineStr":
                    inline = c.find(_MAIN + "is")
                    val = _text(inline) if inline is not None else None
                else:
                    v = c.find(_MAIN + "v")
                    val = v.text if v is not None else None
                    if kind == "s" and val is not None:
                        try:
                            val = shared[int(val)]
                        except (ValueError, IndexError):
                            val = None
                if val is not None:
                    cells[col] = val
            rows.append(cells)
        out.append(rows)
    return out, from_1904


def _head(rows):
    """Find the heading row of a day's table. Returns (row index, {field: column}) or None."""
    for i, cells in enumerate(rows[:12]):
        cols = {}
        for col, val in cells.items():
            t = " ".join(val.lower().split())
            if t.startswith("road"):
                cols["road"] = col
            elif t == "location":
                cols["location"] = col
            elif "start" in t:
                cols["start"] = col
            elif "end" in t and "sched" in t:
                cols["end"] = col
            elif "details" in t:
                cols["details"] = col
        if len(cols) == 5:
            return i, cols
    return None


def _local_time(serial, from_1904):
    """An Excel date-time number as UK wall-clock time (which is what the report writes), or None."""
    try:
        days = float(serial)
    except (TypeError, ValueError):
        return None
    if not 36000 < days < 74000:      # roughly the years 1998 to 2102
        return None
    zero = D.datetime(1904, 1, 1) if from_1904 else D.datetime(1899, 12, 30)
    t = zero + D.timedelta(minutes=round(days * 1440))
    # The report often writes 04:59 or 19:59 where it means 5am or 8pm.
    return t + ONE_MIN if t.minute == 59 else t


def _scheme_key(text):
    """Scheme wording boiled down for comparing: lower-case letters and digits only."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def read_report(blob):
    """Every closure in the report, all days together. Raises core.Bad if it is not the report."""
    if not isinstance(blob, (bytes, bytearray)) or blob[:2] != b"PK":
        raise core.Bad("the closure report is not a spreadsheet")
    try:
        with zipfile.ZipFile(io.BytesIO(bytes(blob))) as z:
            if sum(i.file_size for i in z.infolist()) > _BOOK_LIMIT:
                raise core.Bad("the spreadsheet is far too big")
            sheets, from_1904 = _sheets(z)
    except core.Bad:
        raise
    except Exception:   # a damaged archive can fail in many ways; none of them is worth a crash
        raise core.Bad("the closure report spreadsheet is damaged") from None
    tables = total = 0
    out = []
    for rows in sheets:
        head = _head(rows)
        if not head:
            continue                  # the front page and the hidden list have no table
        tables += 1
        at, cols = head
        for cells in rows[at + 1:]:
            road, location = cells.get(cols["road"], "").strip(), cells.get(cols["location"], "").strip()
            if not road and not location:
                continue              # blank line
            total += 1
            start = _local_time(cells.get(cols["start"]), from_1904)
            end = _local_time(cells.get(cols["end"]), from_1904)
            details = cells.get(cols["details"], "")
            if not road or not location or not start or not end or end <= start or not details.strip():
                continue              # an odd line: skip it
            details = re.sub(r"(?i)^\s*overall scheme details\s*:?", "", details).strip()
            first = next((ln for ln in details.splitlines() if ln.strip()), "")
            out.append({"road": road, "location": location, "start": start, "end": end,
                        "scheme": _scheme_key(details), "scheme_first": _scheme_key(first)})
    if not tables:
        raise core.Bad("the closure report has no daily tables")
    if not total:
        raise core.Bad("the closure report lists no closures at all, which never happens")
    if len(out) * 2 < total:
        raise core.Bad("most lines of the closure report could not be read")
    return out


# ---------- the map layer ----------

def _lines(geometry):
    """A GeoJSON line or set of lines as [[(lat, lng), ...], ...]."""
    kind, coords = geometry.get("type"), geometry.get("coordinates")
    if kind == "LineString":
        coords = [coords]
    elif kind != "MultiLineString":
        return []
    out = []
    for line in coords:
        pts = []
        for p in line:
            lng, lat = p[0], p[1]
            if isinstance(lat, bool) or isinstance(lng, bool) or not -90 <= lat <= 90 or not -180 <= lng <= 180:
                raise ValueError("not a coordinate")
            pts.append((float(lat), float(lng)))
        if pts:
            out.append(pts)
    return out


def read_layer(blob):
    """Scheduled closures from the map layer. Returns (features, was the reply cut short)."""
    try:
        doc = json.loads(blob)
    except (ValueError, TypeError, RecursionError):
        raise core.Bad("the map layer reply is not JSON") from None
    if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection" or not isinstance(doc.get("features"), list):
        raise core.Bad("the map layer reply is not a list of features")
    if not doc["features"]:
        raise core.Bad("the map layer has no closures in our area, which never happens")
    out = []
    for f in doc["features"]:
        try:
            p = f["properties"]
            text = p["description"]
            # These are true UTC times in milliseconds.
            if isinstance(p["scheduledplannedstartdate"], bool) or isinstance(p["scheduledplannedenddate"], bool):
                continue
            start = D.datetime.fromtimestamp(p["scheduledplannedstartdate"] / 1000, core.UTC)
            end = D.datetime.fromtimestamp(p["scheduledplannedenddate"] / 1000, core.UTC)
            lines = _lines(f["geometry"])
            road = p.get("road_number")
        except (KeyError, TypeError, ValueError, IndexError, OverflowError, OSError, AttributeError):
            continue
        if not isinstance(text, str) or not text.strip() or end <= start or not lines:
            continue
        first = next((ln for ln in text.splitlines() if ln.strip()), "")
        roads = {tidy_road(x) for x in _ROAD_ANY.findall(text)}
        if isinstance(road, str) and road.strip():
            roads.add(tidy_road(road))
        out.append({"scheme": _scheme_key(text), "scheme_first": _scheme_key(first), "roads": roads,
                    "start": start, "end": end, "lines": lines})
    if len(out) * 2 < len(doc["features"]):
        raise core.Bad("most features of the map layer could not be read")
    extra = doc.get("properties")
    cut_short = bool(doc.get("exceededTransferLimit") or (isinstance(extra, dict) and extra.get("exceededTransferLimit")))
    return out, cut_short


_ROAD_ANY = re.compile(r"\b[ABM]\d{1,4}(?:\(M\)|M\b)?")


def tidy_road(name):
    """'A627(M)' and 'A627M' are the same road."""
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def join(row, features, road):
    """The map lines for one report line: same scheme wording, same road, overlapping times.
    (road=None skips the road check; that is only used to tell the maintainer what was left out.)"""
    day, hm = row["start"].strftime("%Y-%m-%d"), row["start"].strftime("%H:%M")
    start = core.from_uk(day, hm)
    end = core.from_uk(row["end"].strftime("%Y-%m-%d"), row["end"].strftime("%H:%M"))
    if len(row["scheme"]) < MIN_SCHEME:
        return []                # blank or one-word details could match anything
    live = [f for f in features if f["start"] < end and start < f["end"] and (road is None or road in f["roads"])]
    hits = [f for f in live if f["scheme"] == row["scheme"]]
    if not hits and len(row["scheme_first"]) >= MIN_SCHEME:
        # The report sometimes adds lines (diversions) after the scheme's first line.
        hits = [f for f in live if f["scheme_first"] == row["scheme_first"]]
    lines = []
    for f in hits:
        for line in f["lines"]:
            if line not in lines:
                lines.append(line)
    return lines


def centre(lines):
    """Middle of a set of lines (weighted by length) and how far its furthest point is, in miles."""
    lines = sorted(lines)      # the layer may list features in any order; the sum must not depend on it
    pts = [p for line in lines for p in line]
    total = lat = lng = 0.0
    for line in lines:
        for a, b in zip(line, line[1:]):
            w = places.miles(a, b)
            total += w
            lat += w * (a[0] + b[0]) / 2
            lng += w * (a[1] + b[1]) / 2
    if total > 0:
        mid = (lat / total, lng / total)
    else:
        mid = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    return mid, max(places.miles(mid, p) for p in pts)


# ---------- wording ----------

_WAY = r"(?:north|south|east|west)bound|anti-?clockwise|clockwise|both (?:directions|ways)"
_ROAD_START = r"[ABM]\d{1,4}(?:\(M\)|M)?"
_JCT = re.compile(r"\b(?:junction|jct|jcn|junc|jn|j)\.?\s*(\d{1,2}[a-z]?)\b", re.I)
_PLAIN = re.compile(
    r"\b(?:" + _WAY + r"|carriageway|closures?|closed|entry|exit|(?:slip|link)(?: roads?)?|slips|between|and|the|to)\b",
    re.I)
# Not a closure of the road itself, only part of one, or one that may not happen.
_NOT_FULL = re.compile(
    r"partial|part closure|lay-?by|services|turn point|hard shoulder|footway|footpath|cycle"
    r"|\blanes?\s+(?:\d|one|two|three|four|closures?|closed|running|restrict)|\b(?:\d|one|two|three|four)\s+lanes?\b"
    r"|nearside|offside|contraflow|narrow|rolling|\bonly\b|\bexcept\b"
    r"|cancel|postpon|withdrawn|deferred|suspend|\bremoved\b|no longer|not required|(?:if|as|when) required"
    r"|to be confirmed|\btb[ca]\b|provisional|stand-?by|contingen|reserve|weather", re.I)
# Letters in brackets at the end name the slip roads at a big junction, e.g. "(CB)" or "(AC and AE)".
_SLIP_CODES = re.compile(r"\s*\((?:[A-Z]{1,3})(?:(?:\s*,\s*|\s+and\s+)[A-Z]{1,3})*\)\s*$")
_FILLER = frozenset("carriageway closure closures closed between the exit and entry slip slips road roads".split())
_PLACE_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9 '&()/-]{0,38}")


def read_location(text):
    """Work out what a report line closes. Returns a dict, or None when the wording is not understood.

    kind 'carriageway': form 'stretch' (a to b), 'at' (place) or 'through' (the main road
    between a junction's exit and entry slip roads).
    kind 'slip': form 'slip' (place, slip 'entry' or 'exit' or 'entry and exit') or 'link' (place, to).
    """
    t = core.clean(text, 300)
    if not t or _NOT_FULL.search(t):
        return None
    t = re.sub(r"(?i)carrageway", "carriageway", t)
    t = re.sub(r"(?i)\broad(closures?)\b", r"road \1", t)
    while True:   # drop endings such as "(CB)", "24/7" and full stops
        cut = re.sub(r"\s*(?:24/7|[.,;:-])\s*$", "", _SLIP_CODES.sub("", t))
        if cut == t:
            break
        t = cut
    if t.endswith(")"):
        return None   # any other note in brackets might change the meaning, so the line is left out
    t = _JCT.sub(lambda m: "J" + m.group(1).upper(), t)
    t = re.sub(r"\b(J\d{1,2}[A-Z]?) to (\d{1,2}[A-Za-z]?)\b", lambda m: f"{m.group(1)} to J{m.group(2).upper()}", t)
    t = _PLAIN.sub(lambda m: m.group(0).lower(), t)
    t = re.sub(r"anti-?clockwise", "anticlockwise", t).replace("both ways", "both directions")
    m = re.match(rf"({_ROAD_START})\s+({_WAY}|anticlockwise)\b[\s.,-]*(.*)$", t)
    if not m:
        return None
    road, way, rest = tidy_road(m.group(1)), m.group(2), " ".join(m.group(3).replace(". ", " ").split())
    base = {"road": road, "name": m.group(1).upper(), "way": way}
    slip = bool(re.search(r"\bslips?\b", rest))
    link = "link road" in rest
    main = "carriageway" in rest

    def place(p):
        p = (p or "").strip(" -,")
        return p if _PLACE_OK.fullmatch(p) and "clos" not in p.lower() else None

    # The main road closed between one junction's exit and entry slip roads.
    if slip and all(re.search(rf"\b{w}\b", rest) for w in ("between", "exit", "entry")):
        p = place(" ".join(w for w in rest.split() if w not in _FILLER))
        if p and len(re.findall(r"\bJ\d", p)) > 1:
            return None          # two junctions named: not the simple "through one junction" case
        return dict(base, kind="carriageway", form="through", place=p) if p else None
    # A link road from one road to another.
    m = re.fullmatch(r"(?:(.+?) )?to (.+?) link roads? (?:closures?|closed)", rest)
    if m and not slip and not main:
        a, b = place(m.group(1)) if m.group(1) else "", place(m.group(2))
        return dict(base, kind="slip", form="link", place=a, to=b) if a is not None and b else None
    # An entry or exit slip road.
    m = re.fullmatch(r"(.+?) (entry|exit|entry and exit|exit and entry) slip(?: roads?)?(?: slip roads?)?"
                     r"(?: carriageway)? (?:closures?|closed)", rest)
    if m and not link:
        p = place(m.group(1))
        slips = "entry and exit" if "and" in m.group(2) else m.group(2)
        return dict(base, kind="slip", form="slip", place=p, slip=slips) if p else None
    # A stretch of the main road. The words "carriageway closure" must come first or last, and what
    # is left is the place; anything on both sides of them is wording we do not know.
    m = re.fullmatch(r"(?:(.+?)[\s-]+)?carriageway (?:closures?|closed)(?:[\s-]+(.+))?", rest)
    if main and not slip and not link and m and bool(m.group(1)) != bool(m.group(2)):
        left = (m.group(1) or m.group(2)).strip()
        m = re.fullmatch(r"between (.+?) and (.+)", left) or re.fullmatch(r"(?:from )?(.+?) to (.+)", left)
        if m:
            a, b = place(m.group(1)), place(m.group(2))
            return dict(base, kind="carriageway", form="stretch", a=a, b=b) if a and b else None
        p = place(left)
        if p and not re.match(r"(?:between|from|to|and)\b", p):
            return dict(base, kind="carriageway", form="at", place=p)
    return None


def _on(c):
    """'M60 clockwise' or, for both directions, just 'M60'."""
    return c["name"] if c["way"] == "both directions" else f"{c['name']} {c['way']}"


def _both(c):
    return " both ways" if c["way"] == "both directions" else ""


def what(c):
    """The start of the message for anything but a slip road: what is closed, in plain words."""
    if c["form"] == "stretch":
        return f"{_on(c)} closed{_both(c)} {c['a']} to {c['b']}"
    if c["form"] == "at":
        return f"{_on(c)} closed{_both(c)} at {c['place']}"
    if c["form"] == "through":
        return f"{_on(c)} closed{_both(c)} at {c['place']} between the exit and entry slip roads"
    if c["form"] == "link":
        junction = f" {c['place']}" if c["place"] else ""
        return f"{_on(c)}{junction} link road to {c['to']} closed"
    raise ValueError(c["form"])


def slips_text(name, place, pairs):
    """One line for all the slip roads closed at one junction. pairs: {(direction, 'entry' or 'exit')}.
    None if they cannot be put in one line truthfully."""
    by_way = {}
    for way, slip in sorted(pairs):
        by_way.setdefault(way, []).append(slip)
    kinds = lambda s: " and ".join(s)
    if "both directions" in by_way:
        if len(by_way) > 1:
            return None          # a mix of "both directions" and one direction cannot be said in one line
        return f"{name} {place} {kinds(by_way['both directions'])} slip roads closed in both directions"
    if len(by_way) == 1:
        way, s = next(iter(by_way.items()))
        return f"{name} {way} {place} {kinds(s)} slip road{'s' if len(s) > 1 else ''} closed"
    if len({tuple(s) for s in by_way.values()}) == 1:
        s = next(iter(by_way.values()))
        return f"{name} {place} {kinds(s)} slip roads closed {' and '.join(by_way)}"
    return f"{name} {place} " + " and ".join(f"{way} {kinds(s)}" for way, s in by_way.items()) + " slip roads closed"


_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def clock(t):
    """'9pm', '5:30am', 'midnight', 'midday'."""
    if (t.hour, t.minute) == (0, 0):
        return "midnight"
    if (t.hour, t.minute) == (12, 0):
        return "midday"
    mins = f":{t.minute:02d}" if t.minute else ""
    return f"{t.hour % 12 or 12}{mins}{'am' if t.hour < 12 else 'pm'}"


def day(d, weekday=True):
    """'Mon 4 Jan'."""
    return (f"{_DAYS[d.weekday()]} " if weekday else "") + f"{d.day} {_MONTHS[d.month - 1]}"


def is_short(start, end):
    """One night, or part of one day. A closure that runs past midday the next day is not 'overnight'."""
    if end - start > SHORT:
        return False
    return start.date() == end.date() or (end.hour, end.minute) < (12, 0)


def when(nights, now_uk):
    """The hours and days, in words. nights: [(start, end), ...] in UK time, one per night."""
    start, end = nights[0]
    if is_short(start, end):
        hours = f"{clock(start)} to {clock(end)}"
        overnight = start.date() != end.date() and (end.hour, end.minute) != (0, 0)
        # "midnight to 5am" on its own could be read as either end of the day.
        early = "early " if start.hour < 6 and not overnight else ""
        if len(nights) == 1:
            return f"overnight {day(start)}, {hours}" if overnight else f"{early}{day(start)}, {hours}"
        first, last = start.date(), nights[-1][0].date()
        span = f"{day(first) if first.month != last.month else day(first)[:-4]} to {day(last)}"
        return f"each night {span}, {hours}" if overnight else f"{early}each day {span}, {hours}"
    # A long closure, in force day and night.
    if end - now_uk <= D.timedelta(days=WEEK):
        if (end.hour, end.minute) == (0, 0):
            until = f"the end of {day(end - ONE_MIN)}"
        else:
            until = f"{clock(end)} {day(end)}"
        always = ""
    else:
        far = (end.date() - now_uk.date()).days > 300
        if (end.hour, end.minute) == (0, 0):     # midnight: the last closed day is the one before
            last = end - ONE_MIN
            until = "the end of " + day(last, weekday=False) + (f" {last.year}" if far else "")
        else:
            until = day(end, weekday=False) + (f" {end.year}" if far else "")
        always = "day and night "       # only a date is given, so say it is not just overnight
    if start <= now_uk:
        return f"{always}until {until}"
    if (start.hour, start.minute) == (0, 0):
        return f"{always}from the start of {day(start)} until {until}"
    return f"{always}from {clock(start)} {day(start)} until {until}"


def _first_day(start, today):
    """First day for a row. A closure that began long ago is given the start of this year,
    which the site's checks accept and which does not change from day to day."""
    d = start.date()
    if (today - d).days > 300:
        d = D.date(today.year, 1, 1)
    return d


def _last_day(end, today):
    """Last day the closure is still in force. Far-off ends are held within the site's one-year limit."""
    d = (end - ONE_MIN).date()
    if (d - today).days > 365:
        far = today + D.timedelta(days=365)
        d = D.date(far.year, far.month, 1)
    return d


# ---------- from closures to rows ----------

_OPPOSITE = {"northbound": "southbound", "southbound": "northbound", "eastbound": "westbound",
             "westbound": "eastbound", "clockwise": "anticlockwise", "anticlockwise": "clockwise"}


def _same_closure(c):
    """Closures with this key on following nights are one closure."""
    return (c["kind"], c["form"], c["road"], c["way"], c.get("place"), c.get("a"), c.get("b"), c.get("to"),
            c.get("slip"), c["start"].time(), c["end"].time(), c["end"] - c["start"])


def build_rows(closures, now_uk):
    """Merge nights and junctions, write the messages and rank. Returns [(rank, row), ...] in order."""
    today = now_uk.date()

    # 1. The same closure on nights in a row becomes one item.
    items = []
    groups = {}
    for c in closures:
        groups.setdefault(_same_closure(c), []).append(c)
    for group in groups.values():
        group.sort(key=lambda c: c["start"])
        run = []
        for c in group + [None]:
            short = run and is_short(run[0]["start"], run[0]["end"])
            follows = (c is not None and run and short
                       and (c["start"].date() - run[-1]["start"].date()).days == 1)
            if run and not follows:
                first = run[0]
                lines = []
                for x in run:
                    lines += [ln for ln in x["lines"] if ln not in lines]
                nights = [(x["start"], x["end"]) for x in run]
                items.append(dict(first, lines=lines, nights=nights, when=when(nights, now_uk),
                                  schemes={x["scheme"] for x in run},
                                  first_day=_first_day(first["start"], today),
                                  last_day=_last_day(run[-1]["end"], today)))
                run = []
            if c is not None:
                run.append(c)

    # 2. A closed stretch already says the way on at its start and the way off at its end are shut:
    #    drop those two slip roads. Any other slip road in the same works is a closure of its own.
    mains = [i for i in items if i["kind"] == "carriageway"]

    def covered(i):
        at = (i["place"] or "").lower()
        for m in mains:
            if (m["form"] != "stretch" or m["road"] != i["road"] or m["way"] != i["way"]
                    or m["when"] != i["when"] or not m["schemes"] & i["schemes"]):
                continue
            ends = {"entry": m["a"].lower(), "exit": m["b"].lower()}
            if all(ends.get(s) == at for s in i["slip"].split(" and ")):
                return True
        return False

    slips = [i for i in items if i["form"] == "slip" and not covered(i)]
    links = [i for i in items if i["form"] == "link"]

    # 3. The same stretch closed in both directions becomes one line.
    paired = []
    for i in mains:
        twin = next((m for m in paired if m["form"] == i["form"] == "stretch" and m["road"] == i["road"]
                     and m["when"] == i["when"] and _OPPOSITE.get(m["way"]) == i["way"]
                     and (m["a"], m["b"]) == (i["b"], i["a"])), None)
        if twin is None:
            paired.append(i)
        else:
            twin.update(way="both directions", schemes=twin["schemes"] | i["schemes"],
                        lines=twin["lines"] + [ln for ln in i["lines"] if ln not in twin["lines"]])
    mains = paired

    # 4. Slip roads at one junction with the same hours become one line.
    ready = [(what(i), i) for i in mains + links]
    at = {}
    for i in slips:
        at.setdefault((i["name"], i["place"], i["when"], i["way"] == "both directions"), []).append(i)
    for (name, place, _, _), group in at.items():
        pairs = {(i["way"], s) for i in group for s in i["slip"].split(" and ")}
        lines = []
        for i in group:
            lines += [ln for ln in i["lines"] if ln not in lines]
        merged = dict(group[0], lines=lines, first_day=min(i["first_day"] for i in group),
                      last_day=max(i["last_day"] for i in group),
                      nights=min((i["nights"] for i in group), key=lambda n: n[0]))
        ready.append((slips_text(name, place, pairs), merged))

    # 5. Messages, points and ranking.
    rows, used = [], set()
    for text, i in ready:
        if not text:
            continue
        mid, spread = centre(i["lines"])
        radius = RADIUS[i["kind"]]
        message = f"{text} {i['when']}"
        if not core.ok_text(message, 140) or message in used:
            continue
        # The point must be in our area, and the scheme must be compact enough for the point to mean something.
        if not places.in_box(*mid) or spread > radius:
            continue
        if i["last_day"] < today or i["first_day"] > i["last_day"]:
            continue
        used.add(message)
        lat, lng = round(mid[0], 3), round(mid[1], 3)
        nearest = min(places.miles((lat, lng), p) for p in places.ZONE_LL.values())
        # The site shows a message on suggestions within the radius, so stretch it to reach the nearest
        # area it covers (never past 6 miles; anything further from every area is left out).
        if nearest > 5.5:
            continue
        radius = max(radius, math.ceil(nearest + 0.5))
        # Carriageway closures first, then the soonest, then the nearest to an area the site covers.
        rank = (0 if i["kind"] == "carriageway" else 1, max(i["first_day"], today), round(nearest, 2),
                i["nights"][0][0], message)
        rows.append((rank, [message, lat, lng, radius, i["first_day"].isoformat(), i["last_day"].isoformat()]))
    rows.sort(key=lambda r: r[0])
    return rows
