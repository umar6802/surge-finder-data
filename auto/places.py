"""Where things are: areas, stations, tram stops and venues, and the house rules for rows.

Every source uses these, so the same place always lands in the same area with the
same wording and weight as the rows already in data.json.
"""
import math
import re

from . import core

# Centre of each area the site knows (copied from the site).
ZONE_LL = {
    "fallow": (53.452, -2.218), "bury": (53.592, -2.298), "warr": (53.39, -2.595), "lpl": (53.345, -2.88),
    "deansgate": (53.476, -2.25), "sq": (53.472, -2.297), "tc": (53.466, -2.349), "salf": (53.469, -2.377),
    "heaton": (53.535, -2.269), "stock": (53.41, -2.16), "alt": (53.387, -2.35), "bolton": (53.578, -2.43),
    "roch": (53.6, -2.155), "wigan": (53.544, -2.633), "nq": (53.484, -2.236), "picc": (53.477, -2.231),
    "vic": (53.488, -2.243), "ot": (53.463, -2.285), "etihad": (53.483, -2.21), "wyth": (53.38, -2.265),
    "concert": (53.4035, -2.979), "lime": (53.4075, -2.978), "dock": (53.4, -2.992), "anfield": (53.431, -2.961),
    "hd": (53.425, -3.0), "walton": (53.46, -2.955), "wirral": (53.39, -3.021), "haydock": (53.478, -2.622),
    "pcity": (53.76, -2.699), "pstn": (53.756, -2.708), "deep": (53.772, -2.688), "bburn": (53.748, -2.482),
    "burn": (53.789, -2.245), "bpool": (53.817, -3.05),
}
assert set(ZONE_LL) == set(core.ZONES)

# The box the site covers, with a little margin.
BOX = (53.25, 53.95, -3.2, -1.98)  # south, north, west, east


def in_box(lat, lng):
    return BOX[0] <= lat <= BOX[1] and BOX[2] <= lng <= BOX[3]


def miles(a, b):
    """Straight-line miles between two (lat, lng) points."""
    return math.hypot((a[0] - b[0]) * 69.0, (a[1] - b[1]) * 41.2)


def zones_near(lat, lng, within=3.0, limit=4):
    """Area codes whose centre is within so many miles, nearest first."""
    near = sorted((miles((lat, lng), p), z) for z, p in ZONE_LL.items())
    return [z for d, z in near if d <= within][:limit]


# National Rail station codes -> areas.
STATIONS = {
    "MAN": ("Manchester Piccadilly", "picc"), "MCV": ("Manchester Victoria", "vic"),
    "MCO": ("Manchester Oxford Road", "deansgate"), "DGT": ("Deansgate", "deansgate"),
    "MIA": ("Manchester Airport", "wyth"), "SPT": ("Stockport", "stock"), "BON": ("Bolton", "bolton"),
    "WGN": ("Wigan North Western", "wigan"), "WGW": ("Wigan Wallgate", "wigan"),
    "WAC": ("Warrington Central", "warr"), "WBQ": ("Warrington Bank Quay", "warr"),
    "LIV": ("Liverpool Lime Street", "lime"), "LVC": ("Liverpool Central", "concert"),
    "LPY": ("Liverpool South Parkway", "lpl"), "PRE": ("Preston", "pstn"), "BBN": ("Blackburn", "bburn"),
    "BYM": ("Burnley Manchester Road", "burn"), "BPN": ("Blackpool North", "bpool"),
    "ALT": ("Altrincham", "alt"), "RCD": ("Rochdale", "roch"),
}

# Place names found in disruption text -> areas. Longest names are tried first, and each
# stretch of text is used once, so "Manchester Airport" never also counts as "Manchester".
_NAMES = [
    # Look-alikes elsewhere in the country: matched first and mapped to nothing.
    ("london liverpool street", ""), ("liverpool street", ""), ("manchester, new hampshire", ""),
    ("london victoria", ""), ("southend victoria", ""), ("victoria line", ""), ("bury st edmunds", ""),
    ("bolton-upon-dearne", ""), ("bolton-le-sands", ""), ("bolton abbey", ""), ("preston park", ""),
    ("eccles road", ""), ("st james street", ""), ("leigh-on-sea", ""), ("radcliffe-on-trent", ""),
    ("radcliffe (notts)", ""), ("ashton gate", ""), ("piccadilly line", ""), ("piccadilly circus", ""),
    ("stockport road", ""), ("manchester road", ""), ("liverpool road", ""), ("preston road", ""),
    ("burnley manchester road", "burn"),
    # Metrolink stops that sit inside one of the site's areas.
    ("city centre", "deansgate nq picc vic"), ("cornbrook", "deansgate"), ("new islington", "etihad nq"),
    ("holt town", "etihad"), ("velopark", "etihad"), ("queens road", "vic"), ("bowker vale", "heaton"),
    ("crumpsall", "heaton"), ("besses o' th' barn", "bury"), ("stretford", "ot"), ("pomona", "ot sq"),
    ("anchorage", "sq"), ("langworthy", "sq"), ("weaste", "sq"), ("imperial war museum", "ot tc"),
    ("barton dock road", "tc"), ("oldham mumps", "roch"), ("milnrow", "roch"), ("newhey", "roch"),
    ("didsbury village", "fallow"), ("west didsbury", "fallow"), ("withington", "fallow"),
    ("burton road", "fallow"), ("chorlton", "fallow"), ("roundthorn", "wyth"), ("baguley", "wyth"),
    ("benchill", "wyth"), ("crossacres", "wyth"), ("peel hall", "wyth"), ("shadowmoss", "wyth"),
    ("robinswood road", "wyth"), ("northern moor", "wyth"),
    ("manchester piccadilly", "picc"), ("piccadilly gardens", "picc nq"), ("piccadilly", "picc"),
    ("manchester victoria", "vic"), ("victoria", "vic"), ("exchange square", "vic nq"),
    ("manchester oxford road", "deansgate"), ("oxford road", "deansgate"),
    ("deansgate-castlefield", "deansgate"), ("deansgate", "deansgate"), ("st peter's square", "deansgate"),
    ("st peters square", "deansgate"), ("market street", "nq"), ("shudehill", "nq"),
    ("manchester airport", "wyth"), ("wythenshawe", "wyth"),
    ("salford quays", "sq"), ("mediacityuk", "sq"), ("mediacity", "sq"), ("exchange quay", "sq"),
    ("harbour city", "sq"), ("eccles", "sq"),
    ("trafford centre", "tc"), ("trafford park", "tc"),
    ("old trafford", "ot"), ("trafford bar", "ot"), ("wharfside", "ot"),
    ("etihad campus", "etihad"), ("etihad", "etihad"),
    ("heaton park", "heaton"), ("bury", "bury"), ("radcliffe", "bury"), ("whitefield", "bury"),
    ("prestwich", "bury heaton"),
    ("altrincham", "alt"), ("timperley", "alt"), ("navigation road", "alt"),
    ("stockport", "stock"), ("hazel grove", "stock"),
    ("bolton", "bolton"), ("horwich parkway", "bolton"),
    ("rochdale", "roch"), ("oldham", "roch"), ("shaw and crompton", "roch"),
    ("wigan north western", "wigan"), ("wigan wallgate", "wigan"), ("wigan", "wigan"), ("leigh", "wigan"),
    ("warrington central", "warr"), ("warrington bank quay", "warr"), ("warrington", "warr"),
    ("east didsbury", "fallow"), ("fallowfield", "fallow"), ("belle vue", "fallow"),
    ("liverpool lime street", "lime"), ("lime street", "lime"), ("liverpool central", "concert"),
    ("moorfields", "concert lime"), ("james street", "dock"), ("liverpool south parkway", "lpl"),
    ("liverpool airport", "lpl"), ("sandhills", "hd"), ("kirkdale", "anfield"), ("aintree", "walton"),
    ("birkenhead", "wirral"), ("hamilton square", "wirral"), ("new brighton", "wirral"),
    ("west kirby", "wirral"), ("hooton", "wirral"),
    ("st helens", "haydock"), ("newton-le-willows", "haydock"), ("earlestown", "haydock"),
    ("preston", "pstn pcity"), ("blackburn", "bburn"), ("accrington", "bburn"), ("darwen", "bburn"),
    ("burnley", "burn"), ("blackpool north", "bpool"), ("blackpool", "bpool"), ("poulton-le-fylde", "bpool"),
    ("manchester", "picc vic"), ("liverpool", "lime"), ("merseyrail", "concert lime wirral"),
]
_NAMES.sort(key=lambda x: -len(x[0]))
_NAME_RE = re.compile("|".join(r"(?<![a-z])" + re.escape(n) + r"(?![a-z])" for n, _ in _NAMES))
_NAME_ZONES = dict(_NAMES)


def zones_in_text(text):
    """Area codes for the places named in a piece of text, in the order first seen."""
    out = []
    for m in _NAME_RE.finditer(text.lower().replace("\u2019", "'")):
        for z in _NAME_ZONES[m.group(0)].split():
            if z not in out:
                out.append(z)
    return out


def zone_string(zones, limit=12):
    """'picc vic stock' from a list, keeping only codes the site knows."""
    out = []
    for z in zones:
        if z in core.ZONES and z not in out:
            out.append(z)
    return " ".join(out[:limit])


# ---------- train and tram rows ----------

def tr_weight(text):
    """How much a train or tram problem matters, on the 0.05-0.3 scale the hand-made rows use."""
    t = text.lower()
    if re.search(r"no (trains|trams|service)|not running|suspended|line (is )?closed|closed|strike|industrial action|all lines blocked|blocked", t):
        return 0.2
    if re.search(r"bus(es)? replac|replacement bus|rail replacement|cancel", t):
        return 0.15
    if re.search(r"major|severe|reduced service|fewer (trains|trams)", t):
        return 0.12
    return 0.08


def rolling_end(now, until=None, hold=60, step=60):
    """End time for a live alert, as 'YYYY-MM-DD HH:MM' UK time.

    A live alert is given a short end time that moves forward while the feed keeps
    reporting it. If the updater ever stops running, the alert runs out by itself,
    one to two hours after the last check. The end is rounded up to the hour, so the
    row (and the public file) changes once an hour while the trouble lasts, not at every check.
    `until` (aware datetime) is used instead when the feed gives a real end time sooner.
    """
    import datetime as D
    end = (now + D.timedelta(minutes=hold)).replace(second=0, microsecond=0)
    end += D.timedelta(minutes=(-(end.hour * 60 + end.minute)) % step)
    if until is not None and until < end:
        end = until
    return core.uk_stamp(end)


def tr_row(start, end, zones, text, weight=None):
    """A checked TR row, or None if it has no usable area, text or time span.

    start and end are aware datetimes; text is cut to 140 characters.
    """
    z = zone_string(zones)
    msg = core.clean(text, 140)
    a, b = core.uk_stamp(start), core.uk_stamp(end)
    if not z or not msg or a >= b:
        return None
    w = tr_weight(msg) if weight is None else weight
    return [a, b, z, round(min(0.3, max(0.05, w)), 2), msg]


# ---------- venues and event rows ----------
# label: the name used after the comma in data.json. zone, weight and waiting place follow the rows already there.
# kind: "arena", "stadium", "music", "theatre", "classical", "hall". curfew: latest finish, where published.
# evening: the finish the hand-made rows use for an ordinary evening gig, where it differs from the general rule.
VENUES = {
    "coop_live": dict(label="Co-op Live", zone="etihad", weight=0.72, kind="arena", curfew="23:00", match=r"co-?op live"),
    "ao_arena": dict(label="AO Arena", zone="vic", weight=0.7, kind="arena", curfew="23:00", match=r"\bao arena|manchester arena"),
    "ms_bank_arena": dict(label="M&S Bank Arena", zone="dock", weight=0.65, kind="arena", match=r"m ?& ?s bank arena|echo arena"),
    "etihad_stadium": dict(label="Etihad Stadium", zone="etihad", weight=0.95, kind="stadium", match=r"etihad stadium"),
    "heaton_park": dict(label="Heaton Park", zone="heaton", weight=0.95, kind="stadium", match=r"heaton park"),
    "emirates_ot": dict(label="Emirates Old Trafford", zone="ot", weight=0.9, kind="stadium", go="Emirates Old Trafford, Talbot Road, Manchester", match=r"emirates old trafford"),
    "o2_apollo": dict(label="O2 Apollo", zone="picc", weight=0.5, kind="music", match=r"o2 apollo"),
    "o2_victoria_warehouse": dict(label="O2 Victoria Warehouse", zone="ot", weight=0.52, kind="music", evening="23:00", match=r"victoria warehouse"),
    "o2_ritz": dict(label="O2 Ritz", zone="picc", weight=0.35, kind="music", match=r"o2 ritz|ritz manchester"),
    "albert_hall": dict(label="Albert Hall", zone="deansgate", weight=0.4, kind="music", evening="23:00", match=r"albert hall"),
    "manchester_academy": dict(label="Manchester Academy", zone="picc", weight=0.4, kind="music", match=r"manchester academy(?! [23])"),
    "aviva_studios": dict(label="Aviva Studios", zone="deansgate", weight=0.5, kind="music", match=r"aviva studios|factory international"),
    "depot_mayfield": dict(label="Depot Mayfield", zone="picc", weight=0.62, kind="club", match=r"depot mayfield|warehouse project"),
    "bridgewater_hall": dict(label="Bridgewater Hall", zone="deansgate", weight=0.45, kind="classical", go="Bridgewater Hall, Manchester", match=r"bridgewater hall"),
    "palace_theatre": dict(label="Palace Theatre", zone="picc", weight=0.5, kind="theatre", go="Palace Theatre, Oxford Street, Manchester", match=r"palace theatre"),
    "opera_house": dict(label="Manchester Opera House", zone="deansgate", weight=0.5, kind="theatre", go="Opera House, Quay Street, Manchester", match=r"opera house manchester|manchester opera house"),
    "lowry": dict(label="The Lowry", zone="sq", weight=0.5, kind="theatre", match=r"the lowry|lowry theatre"),
    "manchester_central": dict(label="Manchester Central", zone="deansgate", weight=0.45, kind="hall", match=r"manchester central"),
    "liverpool_empire": dict(label="Liverpool Empire", zone="lime", weight=0.52, kind="theatre", go="Liverpool Empire, Lime Street", match=r"liverpool empire|empire theatre"),
    "liverpool_phil": dict(label="Liverpool Philharmonic Hall", zone="concert", weight=0.42, kind="classical", go="Philharmonic Hall, Hope Street, Liverpool", match=r"liverpool philharmonic|philharmonic hall"),
    "o2_academy_liverpool": dict(label="O2 Academy Liverpool", zone="lime", weight=0.35, kind="music", match=r"o2 academy liverpool"),
    "olympia": dict(label="Liverpool Olympia", zone="lime", weight=0.42, kind="music", go="Olympia, West Derby Road, Liverpool", match=r"olympia"),
    "winter_gardens": dict(label="Winter Gardens", zone="bpool", weight=0.5, kind="theatre", go="Winter Gardens, Blackpool", match=r"winter gardens|opera house blackpool|empress ballroom"),
    "blackpool_grand": dict(label="Blackpool Grand", zone="bpool", weight=0.38, kind="theatre", go="Grand Theatre, Blackpool", match=r"grand theatre,? blackpool|blackpool grand"),
    "stockport_plaza": dict(label="Stockport Plaza", zone="stock", weight=0.4, kind="theatre", go="Mersey Square, Stockport", match=r"stockport plaza|plaza stockport"),
    "parr_hall": dict(label="Parr Hall", zone="warr", weight=0.38, kind="music", go="Parr Hall, Warrington", match=r"parr hall"),
    "king_georges_hall": dict(label="King George's Hall", zone="bburn", weight=0.38, kind="music", go="King George's Hall, Blackburn", match=r"king george'?s hall"),
}


def venue_for(name):
    """The key of the venue a source's venue name refers to, or None."""
    t = name.lower().replace("\u2019", "'")
    for k, v in VENUES.items():
        if re.search(v["match"], t):
            return k
    return None


def _mins(hm):
    return int(hm[:2]) * 60 + int(hm[3:])


def _hm(m):
    m %= 1440
    return "%02d:%02d" % (m // 60, m % 60)


def estimate_finish(kind, start=None, show="music"):
    """A careful guess at when a show ends, as 'HH:MM', or None if there is no fair guess.

    These follow the rules the daily check uses: arena concerts about 22:45, theatre
    about 2 hours 35 after curtain-up, classical concerts about 2 hours 15.
    """
    s = _mins(start) if start else None
    if show == "theatre" or kind == "theatre":
        if s is None:
            return "22:05"
        return _hm(s + 155)
    if show == "classical" or kind == "classical":
        return _hm(s + 135) if s is not None else None
    if show == "comedy":
        if kind in ("arena", "stadium") and (s is None or s >= 17 * 60):
            return "22:30"
        if s is None:
            return "22:15"
        return _hm(s + 150)
    if kind in ("arena", "stadium", "music"):
        if s is None:
            return "22:30" if kind == "stadium" else "22:45"
        if s >= 21 * 60:      # a late start is a club night: no fair guess
            return None
        if s < 16 * 60 and kind != "stadium":   # afternoon show (stadium gates open early, the show still ends late)
            return _hm(s + 180)
        return "22:30" if kind == "stadium" else "22:45"
    return None


def found_row(act, venue_key, day, start=None, finish=None, show="music", weight=None):
    """A checked FOUND row in the house style, or None if it should be left out.

    act: the event name. day: start date. start: 'HH:MM' doors or curtain-up if known.
    finish: 'HH:MM' only when the venue publishes it (the row is then marked as published).
    """
    v = VENUES[venue_key]
    sure = 1 if finish else 0
    end = finish or estimate_finish(v["kind"], start, show)
    # Some halls run later than the general rule: the hand-made rows use this time for evening gigs.
    if not finish and end and show == "music" and v.get("evening") and (start is None or "17:00" <= start < "21:00"):
        end = v["evening"]
    if not end or not core.is_hm(end) or not core.is_day(day):
        return None
    cap = v.get("curfew")
    if cap and not sure and "06:00" < end and end > cap:
        end = cap
    label = v["label"]
    # The site files any name containing "Women v " under football, so a show or another sport is reworded.
    act = act.replace("Women v ", "Women vs ") if isinstance(act, str) else act
    name = core.clean(act, 118 - len(label))
    if not name:
        return None
    if norm_has(name, label):
        full = core.clean(name, 120)
    else:
        full = f"{name}, {label}"
    w = v["weight"] if weight is None else weight
    row = [full, v["zone"], day, end, round(min(0.95, max(0.1, w)), 2), sure]
    if v.get("go"):
        row.append(v["go"])
    return row


def norm_has(text, label):
    return core.norm(label) in core.norm(text)


# Lower-league and other home teams the site lists as events, in the house style.
# name as written in data.json -> (zone, weight, waiting place, minutes from start to finish)
TEAMS = {
    "Wigan Athletic": ("wigan", 0.5, "Robin Park, Wigan", 115),
    "Stockport County": ("stock", 0.52, "Stockport station", 115),
    "Blackpool": ("bpool", 0.5, "Bloomfield Road, Blackpool", 115),
    "Rochdale": ("roch", 0.4, "Crown Oil Arena, Rochdale", 115),
    "Oldham Athletic": ("roch", 0.45, "Boundary Park, Oldham", 115),
    "Tranmere Rovers": ("wirral", 0.45, "Prenton Park, Birkenhead", 115),
    "Accrington Stanley": ("bburn", 0.3, "Accrington station", 115),
    "Salford City": ("salf", 0.3, "Moor Lane, Salford", 115),
    "Fleetwood Town": ("bpool", 0.28, "Highbury Stadium, Fleetwood", 115),
    "Sale Sharks": ("salf", 0.58, None, 105),
    "Wigan Warriors": ("wigan", 0.62, "Robin Park, Wigan", 110),
    "St Helens": ("haydock", 0.58, "St Helens Central station", 110),
    "Warrington Wolves": ("warr", 0.56, "Halliwell Jones Stadium, Warrington", 110),
    "Leigh Leopards": ("wigan", 0.5, "Leigh Sports Village", 110),
}


def fixture_row(home, away, day, kickoff):
    """A FOUND row for a home fixture of one of TEAMS, or None."""
    t = TEAMS.get(home)
    if not t or not core.is_day(day) or not core.is_hm(kickoff):
        return None
    zone, weight, go, mins = t
    away = core.clean(away, 60)
    if not away:
        return None
    end_day, end = core.add_minutes(day, kickoff, mins)
    if end_day != day and end > "06:00":
        return None
    row = [f"{home} v {away}", zone, day, end, weight, 0]
    if go:
        row.append(go)
    return row
