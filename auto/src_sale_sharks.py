"""Sale Sharks home games at the CorpAcq Stadium (Barton, Salford), from the club's own site.

Source: the fixture list of salesharks.com, read as the JSON the WordPress site serves.
One request, once a day: the newest 100 men's fixtures, which always holds the whole
current season, so no season number has to be looked up.

Licence: none stated. The site has no robots.txt and no website terms, so this is
"not forbidden" rather than "permitted". Credit: salesharks.com.

Limits:
- Only games with a CONFIRMED kick-off are listed. Until the TV picks are made the club
  stores a stand-in (Saturday 3pm) and writes "W/O 5 June 2027" (week of) in a second
  field, "kickoff_override". Anything with text in that field is left out.
- Only games at the club's usual ground are listed. A home game moved elsewhere is left
  out and noted for the maintainer.
- The finish is kick-off plus 1 hour 45, the same as the hand-made rows. It is an
  estimate, never published, so the row is marked as not published.
- Play-off and European knock-out games only appear once they are drawn.
- This is not a documented feed. If it changes, this source fails and its last good
  rows stay until they run out.
"""
import datetime as D
import html
import json
import re

from . import core, places
from .base import Source, get

# squad 18 is the men's first team. Only the fields that are used are asked for.
URL = ("https://www.salesharks.com/wp-json/wp/v2/fixture?squad=18&per_page=100"
       "&_fields=id,modified,title,acf.kickoff,acf.kickoff_override,acf.status,acf.location,"
       "acf.home_team,acf.away_team,acf.competition")

HOME = "Sale Sharks"
SALE_ID = 253   # the club's own number for itself in "home_team" and "away_team"
# Names the club has used for its ground. Friendlies at Heywood Road and games moved to
# another ground are not here on purpose: the crowd would be somewhere else.
HOME_GROUNDS = ("corpacq stadium", "salford community stadium", "salford stadium", "aj bell stadium")
DAYS_AHEAD = 120
MAX_ROWS = 60
EARLIEST_KICKOFF, LATEST_KICKOFF = "11:00", "20:30"   # outside this a time is a stand-in or a slip
STALE_DAYS = 250   # the summer gap between seasons is far shorter than this

_CALLED_OFF = re.compile(r"cancel|postpon|abandon|reschedul|called off|\b(?:tbc|tba|tbd)\b", re.I)
# "Sale Sharks v Leicester Tigers 2026/27", "Sale Sharks v Connacht Rugby - 2025/26",
# "Bath Rugby vs Sale Sharks 23/24", "Sale Sharks v Caldy RUFC 24/25 PRC"
_VERSUS = re.compile(r"\s+vs?\.?\s+", re.I)
# Where the away side's name stops: at the season, a dash, a bracket or the cup's initials.
_AFTER_NAME = re.compile(r"\s*(?:\d{2,4}/\d{2,4}|\s-\s|-\s*$|\(|\sPRC\b).*$")


def _read(e):
    """One fixture as a small dict, or None if it is not a usable record."""
    if not isinstance(e, dict) or not isinstance(e.get("acf"), dict) or not isinstance(e.get("title"), dict):
        return None
    acf, title = e["acf"], e["title"].get("rendered")
    kickoff, status, ground = acf.get("kickoff"), acf.get("status"), acf.get("location")
    if not all(isinstance(x, str) for x in (title, kickoff, status)):
        return None
    try:
        # "2027-01-10 17:30:00" is UK clock time; "2026-04-04T19:00:00.000Z" (also seen) is UTC.
        when = core.parse_iso(kickoff)
    except (ValueError, OverflowError):
        return None
    sides = _VERSUS.split(core.clean(html.unescape(title), 200), maxsplit=1)
    if len(sides) != 2:
        return None
    home, away = sides[0].strip(), _AFTER_NAME.sub("", sides[1]).strip(" -")
    if not home or not away:
        return None
    local = core.uk(when)
    return {
        "home": home, "away": away, "when": when,
        "home_id": acf.get("home_team"), "away_id": acf.get("away_team"),
        "day": local.strftime("%Y-%m-%d"), "kickoff": local.strftime("%H:%M"),
        "status": status.strip().lower(), "ground": ground.strip() if isinstance(ground, str) else "",
        "has_flag": "kickoff_override" in acf, "flag": acf.get("kickoff_override"),
        "off": bool(_CALLED_OFF.search(title)),
    }


class SaleSharks(Source):
    id = "sale_sharks"
    label = "Sale Sharks home games"
    group = "daily"
    sample_file = "sale_sharks.json"

    def fetch(self, env):
        return get(URL)

    def parse(self, raw, now):
        try:
            doc = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            raise core.Bad("Sale Sharks: the reply is not JSON") from None
        if not isinstance(doc, list):
            raise core.Bad("Sale Sharks: the reply is not a list of fixtures")
        if not doc:
            raise core.Bad("Sale Sharks: the list of fixtures is empty")
        games = [x for x in map(_read, doc) if x]
        if len(games) * 2 < len(doc):
            raise core.Bad("Sale Sharks: most fixtures could not be read")
        if not any(g["has_flag"] for g in games):
            # Without this field a stand-in time cannot be told from a real one.
            raise core.Bad("Sale Sharks: the field that marks unconfirmed kick-offs is missing")
        if max(g["when"] for g in games) < now - D.timedelta(days=STALE_DAYS):
            raise core.Bad("Sale Sharks: the fixture list is out of date")

        today = core.uk(now).date()
        by_day, notes = {}, []
        for g in games:
            if g["home"] != HOME or g["status"] != "fixture" or g["off"]:
                continue   # away games, finished games, and anything called off
            if not core.day_in(g["day"], today, 0, DAYS_AHEAD):
                continue
            # The club's team numbers must not contradict the title.
            home_id, away_id = (str(g[k]).strip() if g[k] not in (None, "", False) else "" for k in ("home_id", "away_id"))
            if (home_id and home_id != str(SALE_ID)) or away_id == str(SALE_ID):
                continue
            if not g["has_flag"] or g["flag"] != "":
                continue   # "W/O ..." or anything else written there: not confirmed yet
            if not (EARLIEST_KICKOFF <= g["kickoff"] <= LATEST_KICKOFF):
                continue
            if g["ground"].lower() not in HOME_GROUNDS:
                where = core.clean(g["ground"], 50) or "an unnamed ground"
                notes.append(f"home game on {g['day']} is listed at {where}, not the usual ground, so it was left out")
                continue
            row = places.fixture_row(HOME, g["away"], g["day"], g["kickoff"])
            if row and row not in by_day.setdefault(g["day"], []):   # the same game listed twice is one game
                by_day[g["day"]].append(row)
        # Two different home games on one day cannot both be right, so neither is used.
        rows = sorted((r[0] for r in by_day.values() if len(r) == 1), key=lambda r: (r[2], r[3], r[0]))
        out = {"FOUND": rows[:MAX_ROWS]}
        if notes:
            out["_notes"] = sorted(set(notes))
        return out
