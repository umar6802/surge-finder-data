"""Football kick-off times and moved league games for the eight clubs the site tracks.

What it is
    The site reads its league fixtures from openfootball (public domain), which stopped
    being updated in September 2026, so many dates and times in it are now wrong and most
    Championship games have no time at all. This source reads the same two openfootball
    files the site reads (the "fixture file" below), looks up the real kick-off for every
    home game still to come, and writes only the corrections:

      KO     same day, the fixture file has no time
      MOVED  a different day, or the same day at a different time
      CUPS   Champions League home games (the fixture file has no cup games)

Where the real kick-offs come from
    Premier League and Champions League: OpenLigaDB (www.openligadb.de). No key needed.
        Data from OpenLigaDB, licensed under the Open Database License (ODbL) 1.0.
        Credit "OpenLigaDB" wherever these kick-offs are shown.
    Championship, and a second opinion on the other two: football-data.org, only when the
        secret FOOTBALL_DATA_KEY is set. Credit: "Football data provided by the
        Football-Data.org API". Without the key nothing is written for Preston, Bolton,
        Blackburn and Burnley.

Limits
    - Home games only, from today to 120 days ahead (a game due in that time that has been
      put back further still is corrected too, so the site stops showing the old day).
    - OpenLigaDB is typed in by volunteers and has no "postponed" flag: a postponed game
      simply keeps its old date until somebody changes it.
    - If OpenLigaDB and football-data.org disagree about a game, nothing is written for it.
    - No FA Cup or EFL Cup: no source we are allowed to use has them.
    - A game cannot be cancelled from here. A postponed game is only reported as a note
      for the maintainer.
    - A game brought FORWARD (say from Saturday to Friday night) keeps its correction until
      the fixture file's old day has passed, so the site does not show a played game again
      on the old day. The shared checks allow a new date up to 7 days back: a game brought
      forward by more than that loses its correction 8 days after it was played, and from
      then until the old day has passed there is only a note for the maintainer.
    - Kick-offs before 11:00 or after 21:00 UK time are treated as "time not known yet".
    - A Champions League game after 19 May is taken to be the final (neutral ground) and
      is never listed.
    - OpenLigaDB asks for few requests: this source makes two per run and belongs in the
      "daily" group (one run a day), never a quicker one.
    - The shared layer leaves out a MOVED entry for a club and day that also has a cup tie
      (the site would move the cup tie too) and writes the note for that itself.
"""
import datetime as D
import json
import os
import re
import unicodedata
from collections import namedtuple

from . import core
from .base import HERE, Source, get

# The season the site's fixture file is for. Change both when the site moves to the next season.
SEASON = 2026
SEASON_FOLDER = "2026-27"

OPENFOOTBALL = "https://raw.githubusercontent.com/openfootball/football.json/master/" + SEASON_FOLDER + "/en.%d.json"
OPENLIGADB = "https://api.openligadb.de/getmatchdata/%s/" + str(SEASON)
FOOTBALL_DATA = "https://api.football-data.org/v4/competitions/%s/matches?season=" + str(SEASON)
KEY_NAME = "FOOTBALL_DATA_KEY"

# Exactly as the site's fixture file spells them. Only these clubs' home games are looked at.
CLUBS = (
    "Manchester United FC", "Manchester City FC", "Liverpool FC", "Everton FC",
    "Preston North End FC", "Bolton Wanderers FC", "Blackburn Rovers FC", "Burnley FC",
)

AHEAD_DAYS = 120
BACK_DAYS = 7      # how far back core.ok_moved lets a MOVED entry's new date be
# Every game of the season falls between these days. Anything else is another season's data.
SEASON_DAYS = (f"{SEASON}-07-01", f"{SEASON + 1}-06-30")
EARLIEST, LATEST = "11:00", "21:00"   # a kick-off outside these hours is a placeholder, not a real time
MAX_CUPS = 8
MAX_NOTES = 8
# Semi-finals end in early May. A Champions League game after this day is the final, at a neutral
# ground, whatever the feed calls the round.
LAST_HOME_TIE = f"{SEASON + 1}-05-19"
# football-data.org keys are 32 letters and digits. Anything with spaces, line breaks or odd characters
# is refused before any request is made (a broken header value would otherwise end up in an error message).
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{8,128}")

OLDB, FD = "OpenLigaDB", "football-data.org"

# One game as a feed describes it. state: "timed" (date and time are firm), "date_only",
# "postponed" or "off" (cancelled, abandoned, awarded).
Game = namedtuple("Game", "home away when state final")
# One game as the site's fixture file has it.
Listed = namedtuple("Listed", "league day time home away played")


# ---------- club names ----------

_LETTERS = str.maketrans({"ø": "o", "ß": "ss", "æ": "ae", "ı": "i", "đ": "d", "ł": "l"})


def _plain(name):
    """'Brentford F.C.' -> 'brentford', 'FC Liverpool' -> 'liverpool', 'Hull City AFC' -> 'hull city'."""
    s = unicodedata.normalize("NFKD", name.lower().translate(_LETTERS))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("&", " and ").replace(".", "").replace("'", "")
    return " ".join(w for w in re.findall(r"[a-z0-9]+", s) if w not in ("fc", "afc"))


# Other spellings of English clubs. Names are otherwise matched exactly once "FC"/"AFC",
# dots and capitals are ignored. Nothing is ever matched by guesswork.
_ALSO = {
    "manchester utd": "manchester united", "man united": "manchester united", "man utd": "manchester united",
    "manu": "manchester united", "man city": "manchester city", "mancity": "manchester city",
    "preston": "preston north end", "bolton": "bolton wanderers", "blackburn": "blackburn rovers",
    "brighton": "brighton and hove albion", "brighton hove albion": "brighton and hove albion",
    "newcastle": "newcastle united", "newcastle utd": "newcastle united",
    "tottenham": "tottenham hotspur", "west ham": "west ham united", "leeds": "leeds united",
    "wolverhampton": "wolverhampton wanderers", "wolves": "wolverhampton wanderers",
    "nottm forest": "nottingham forest", "sheffield utd": "sheffield united",
    "west brom": "west bromwich albion", "qpr": "queens park rangers",
    "hull": "hull city", "ipswich": "ipswich town",
    "coventry": "coventry city", "stoke": "stoke city", "swansea": "swansea city",
    "cardiff": "cardiff city", "norwich": "norwich city", "derby": "derby county",
    "birmingham": "birmingham city", "charlton": "charlton athletic", "lincoln": "lincoln city",
}


def _club(name):
    """A name to compare clubs by, however the feed spells them."""
    p = _plain(name)
    return _ALSO.get(p, p)


_OURS = {_club(c): c for c in CLUBS}

# European clubs as the site should show them -> how the feeds spell them (OpenLigaDB uses
# German names). An opponent that is not listed here is left out rather than guessed.
_EUROPE = {
    "AC Milan": ("AC Mailand", "Milan"),
    "AEK Athens": ("AEK Athen", "AEK Athens FC"),
    "Ajax": ("Ajax Amsterdam", "AFC Ajax"),
    "Atalanta": ("Atalanta Bergamo", "Atalanta BC"),
    "Athletic Club": ("Athletic Bilbao",),
    "Atletico Madrid": ("Club Atlético de Madrid", "Atlético Madrid", "Atletico de Madrid"),
    "Barcelona": ("FC Barcelona",),
    "Bayer Leverkusen": ("Bayer 04 Leverkusen",),
    "Bayern Munich": ("FC Bayern München", "Bayern München", "FC Bayern Munich"),
    "Benfica": ("Benfica Lissabon", "SL Benfica", "Sport Lisboa e Benfica"),
    "Bodo/Glimt": ("FK Bodö/Glimt", "FK Bodø/Glimt", "Bodø/Glimt", "Bodö/Glimt"),
    "Bologna": ("FC Bologna", "Bologna FC 1909"),
    "Borussia Dortmund": ("BV Borussia 09 Dortmund",),
    "Celtic": ("Celtic Glasgow", "Celtic FC"),
    "Club Brugge": ("FC Brügge", "Club Brugge KV"),
    "Como": ("Como 1907",),
    "Copenhagen": ("FC Kopenhagen", "FC København", "FC Copenhagen"),
    "Dinamo Zagreb": ("GNK Dinamo Zagreb",),
    "Eintracht Frankfurt": ("SG Eintracht Frankfurt",),
    "Fenerbahce": ("Fenerbahçe SK", "Fenerbahçe Istanbul", "Fenerbahce Istanbul"),
    "Feyenoord": ("Feyenoord Rotterdam",),
    "Galatasaray": ("Galatasaray Istanbul", "Galatasaray SK"),
    "Girona": ("FC Girona", "Girona FC"),
    "Inter Milan": ("Inter Mailand", "FC Internazionale Milano", "Internazionale", "Inter"),
    "Juventus": ("Juventus Turin", "Juventus FC"),
    "LASK": ("LASK Linz",),
    "Lazio": ("Lazio Rom", "SS Lazio"),
    "Lens": ("RC Lens", "Racing Club de Lens"),
    "Lille": ("Lille OSC", "OSC Lille", "LOSC Lille"),
    "Lyon": ("Olympique Lyon", "Olympique Lyonnais"),
    "Marseille": ("Olympique Marseille", "Olympique de Marseille"),
    "Monaco": ("AS Monaco", "AS Monaco FC"),
    "Napoli": ("SSC Napoli", "SSC Neapel"),
    "Olympiacos": ("Olympiakos Piräus", "Olympiacos Piraeus", "Olympiakos", "PAE Olympiakos SFP"),
    "Paris Saint-Germain": ("Paris St. Germain", "Paris Saint-Germain FC", "Paris SG", "PSG"),
    "Porto": ("FC Porto",),
    "PSV Eindhoven": ("PSV",),
    "Rangers": ("Glasgow Rangers", "Rangers FC"),
    "RB Leipzig": ("RasenBallsport Leipzig",),
    "RB Salzburg": ("FC Salzburg", "Red Bull Salzburg", "FC Red Bull Salzburg"),
    "Real Betis": ("Real Betis Sevilla", "Real Betis Balompié", "Betis Sevilla"),
    "Real Madrid": ("Real Madrid CF",),
    "Real Sociedad": ("Real Sociedad San Sebastian", "Real Sociedad de Fútbol"),
    "Red Star Belgrade": ("Roter Stern Belgrad", "FK Crvena Zvezda", "Crvena Zvezda"),
    "Roma": ("AS Rom", "AS Roma"),
    "Sabah": ("Sabah FK",),
    "Sevilla": ("FC Sevilla", "Sevilla FC"),
    "Shakhtar Donetsk": ("Schachtar Donezk", "FK Shakhtar Donetsk", "FC Shakhtar Donetsk"),
    "Slavia Prague": ("Slavia Prag", "SK Slavia Praha", "Slavia Praha"),
    "Slovan Bratislava": ("SK Slovan Bratislava", "ŠK Slovan Bratislava"),
    "Sparta Prague": ("Sparta Prag", "AC Sparta Praha", "Sparta Praha"),
    "Sporting CP": ("Sporting Lissabon", "Sporting Clube de Portugal", "Sporting Lisbon"),
    "Sturm Graz": ("SK Sturm Graz",),
    "Stuttgart": ("VfB Stuttgart",),
    "Union Saint-Gilloise": ("Union St. Gilloise", "Royale Union Saint-Gilloise", "Union Saint-Gilloise"),
    "Viking": ("Viking FK", "Viking Stavanger"),
    "Villarreal": ("Villarreal CF", "FC Villarreal"),
    "Young Boys": ("Young Boys Bern", "BSC Young Boys"),
}
_ABROAD = {}
for _shown, _spellings in _EUROPE.items():
    for _s in (_shown,) + _spellings:
        _ABROAD[_plain(_s)] = _shown


# ---------- reading each feed ----------

def _json(raw, what):
    if not isinstance(raw, (bytes, bytearray)) or not raw.strip():
        raise core.Bad(f"{what}: empty reply")
    try:
        return json.loads(bytes(raw).decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise core.Bad(f"{what}: the reply is not JSON") from None


def _name(x):
    return isinstance(x, str) and 2 < len(x.strip()) <= 60


def _enough(what, good, odd, least):
    if good < least or odd * 10 > good:
        raise core.Bad(f"{what}: only {good} usable games and {odd} odd ones, expected at least {least}")


def _utc(text):
    """A feed's UTC kick-off as an aware datetime, or None unless it clearly says which timezone."""
    if not isinstance(text, str) or not re.search(r"T\d\d:\d\d.*(Z|[+-]\d\d:?\d\d)$", text.strip()):
        return None
    try:
        when = core.parse_iso(text)
    except (ValueError, OverflowError):
        return None
    # Year 1 or year 9999 would overflow when turned into UK time. Nothing outside the season is used anyway.
    return when if SEASON - 1 <= when.year <= SEASON + 2 else None


def _is_final(round_name):
    """Is this round the final, played at a neutral ground? "Finale", "Final 2027" and "Endspiel" are;
    "Halbfinale", "Viertelfinale", "Semi-finals" and "1/8 Finale" are ordinary home ties."""
    s = str(round_name).strip().lower()
    if re.search(r"halb|viertel|achtel|sechzehntel|semi|quarter|1/\d", s):
        return False
    return bool(re.search(r"\b(finale?|endspiel)\b", s))


def _fixture_file(raw, league, word):
    """The site's own fixture list: [Listed]. This is what the corrections are measured against."""
    what = f"openfootball {league}"
    d = _json(raw, what)
    if not isinstance(d, dict) or not isinstance(d.get("matches"), list) or word not in str(d.get("name")):
        raise core.Bad(f"{what}: this is not the {word} fixture file")
    out, odd = [], 0
    for m in d["matches"]:
        if not (isinstance(m, dict) and core.is_day(m.get("date")) and _name(m.get("team1")) and _name(m.get("team2"))):
            odd += 1
            continue
        time = m.get("time") or None
        out.append(Listed(league, m["date"], time if isinstance(time, str) else None,
                          m["team1"].strip(), m["team2"].strip(), "score" in m))
    _enough(what, len(out), odd, 50)
    return out


def _openligadb(raw, shortcut, least):
    """OpenLigaDB season list -> [Game]. Only matchDateTimeUTC is trusted: the feed's
    'local' time is German time whatever its timezone label says."""
    what = f"{OLDB} {shortcut}"
    d = _json(raw, what)
    if not isinstance(d, list):
        raise core.Bad(f"{what}: expected a list of games")
    out, odd = [], 0
    for m in d:
        try:
            home, away = m["team1"]["teamName"], m["team2"]["teamName"]
            when, done = _utc(m["matchDateTimeUTC"]), m["matchIsFinished"]
            league, rnd = m["leagueShortcut"], (m.get("group") or {}).get("groupName") or ""
            season = m.get("leagueSeason", SEASON)
        except (KeyError, TypeError, AttributeError):
            odd += 1
            continue
        if not (_name(home) and _name(away) and when and isinstance(done, bool) and league == shortcut
                and season == SEASON):
            odd += 1
            continue
        out.append(Game(home, away, when, "timed", _is_final(rnd)))
    _enough(what, len(out), odd, least)
    return out


_FD_STATE = {
    "TIMED": "timed", "IN_PLAY": "timed", "PAUSED": "timed", "FINISHED": "timed", "LIVE": "timed",
    "EXTRA_TIME": "timed", "PENALTY_SHOOTOUT": "timed",
    "SCHEDULED": "date_only", "POSTPONED": "postponed",
    "SUSPENDED": "off", "CANCELLED": "off", "CANCELED": "off", "AWARDED": "off",
}


def _football_data(raw, code, least, league=False):
    """football-data.org competition matches -> [Game]. Games whose teams are not decided yet are dropped.
    league=True also drops play-off games, which would look like a second meeting of the same two clubs."""
    what = f"{FD} {code}"
    d = _json(raw, what)
    if not isinstance(d, dict) or not isinstance(d.get("matches"), list):
        raise core.Bad(f"{what}: no list of matches in the reply")
    out, odd, undecided = [], 0, 0
    for m in d["matches"]:
        try:
            home, away = (m["homeTeam"] or {}).get("name"), (m["awayTeam"] or {}).get("name")
            state, when = _FD_STATE.get(m["status"]), _utc(m["utcDate"])
            comp = (m.get("competition") or d.get("competition") or {}).get("code", code)
        except (KeyError, TypeError, AttributeError):
            odd += 1
            continue
        if home is None or away is None:
            undecided += 1
            continue
        if not (_name(home) and _name(away) and state and when and comp == code):
            odd += 1
            continue
        stage = m.get("stage")
        if league and isinstance(stage, str) and re.search(r"PLAY.?OFF|FINAL", stage.upper()):
            undecided += 1
            continue
        out.append(Game(home, away, when, state, stage == "FINAL"))
    _enough(what, len(out) + undecided, odd, least)
    return out


def _by_pair(games):
    """{(home, away): [Game]} for our clubs' home games."""
    out = {}
    for g in games:
        if _club(g.home) in _OURS:
            out.setdefault((_club(g.home), _club(g.away)), []).append(g)
    return out


def _uk(when):
    """UK date and time of a kick-off, or None if it is not a believable kick-off in this season."""
    day, hm = core.uk_stamp(when).split(" ")
    return (day, hm) if EARLIEST <= hm <= LATEST and SEASON_DAYS[0] <= day <= SEASON_DAYS[1] else None


def _days(day, today):
    return (D.date.fromisoformat(day) - today).days


# ---------- the source ----------

class FootballFixtures(Source):
    id = "football_fixtures"
    label = "Football kick-offs"
    group = "daily"
    needs = ()   # the football-data.org key is optional
    sample_files = {
        "en1": "football_en1.json", "en2": "football_en2.json",
        "oldb_pl": "football_oldb_pl.json", "oldb_ucl": "football_oldb_ucl.json",
        "fd_pl": "football_fd_pl.json", "fd_elc": "football_fd_elc.json", "fd_cl": "football_fd_cl.json",
    }

    def fetch(self, env):
        """Four requests without a key, seven with one. Any failure fails the whole source,
        so the last good rows are kept rather than half of them being removed."""
        key = (env.get(KEY_NAME) or "").strip()
        if key and not _KEY_SHAPE.fullmatch(key):
            # Deliberately says nothing about the value itself.
            raise core.Bad(f"{KEY_NAME} is set but does not look like a football-data.org key; nothing was fetched")
        json_please = {"Accept": "application/json"}
        raw = {
            "en1": get(OPENFOOTBALL % 1),
            "en2": get(OPENFOOTBALL % 2),
            "oldb_pl": get(OPENLIGADB % "pl", headers=json_please),
            "oldb_ucl": get(OPENLIGADB % "ucl", headers=json_please),
        }
        if key:
            # The key only ever travels in this header. It is never printed or put in an error.
            head = {"X-Auth-Token": key}
            for code in ("PL", "ELC", "CL"):
                raw["fd_" + code.lower()] = get(FOOTBALL_DATA % code, headers=head)
        return raw

    def sample(self):
        """Saved replies. The three football-data.org files are written by hand in the documented layout."""
        out = {}
        for part, name in self.sample_files.items():
            with open(os.path.join(HERE, "samples", name), "rb") as f:
                out[part] = f.read()
        return out

    def parse(self, raw, now):
        if not isinstance(raw, dict):
            raise core.Bad("football: expected one reply per feed")
        for part in ("en1", "en2", "oldb_pl", "oldb_ucl"):
            if part not in raw:
                raise core.Bad(f"football: the {part} reply is missing")
        today = core.uk(now).date()
        notes = []

        listed = _fixture_file(raw["en1"], "PL", "Premier League") + _fixture_file(raw["en2"], "ELC", "Championship")
        # Which feeds can speak for which league. football-data.org only if its replies are there.
        feeds = {"PL": [(OLDB, _by_pair(_openligadb(raw["oldb_pl"], "pl", 20)))], "ELC": []}
        for league in ("PL", "ELC"):
            part = "fd_" + league.lower()
            if part in raw:
                feeds[league].append((FD, _by_pair(_football_data(raw[part], league, 20, league=True))))
        cl_feeds = [(OLDB, _openligadb(raw["oldb_ucl"], "ucl", 10))]
        if "fd_cl" in raw:
            cl_feeds.append((FD, _football_data(raw["fd_cl"], "CL", 5)))

        ko, moved = self._league(listed, feeds, today, notes)
        english = {_club(t): t for g in listed for t in (g.home, g.away)}
        cups = self._cups(cl_feeds, english, today, notes)

        notes = sorted(set(notes))
        if len(notes) > MAX_NOTES:
            notes = notes[:MAX_NOTES - 1] + [f"and {len(notes) - MAX_NOTES + 1} more football notes"]
        # CUPS first: the slots are applied in this order, and the shared layer leaves out a MOVED
        # entry for a club and day that has a cup tie, which it can only see once the tie is in.
        return {"CUPS": cups, "KO": dict(sorted(ko.items())), "MOVED": dict(sorted(moved.items())), "_notes": notes}

    # ----- league games: KO and MOVED -----

    def _league(self, listed, feeds, today, notes):
        ko, moved = {}, {}
        ours = [g for g in listed if g.home in CLUBS and not g.played]
        for club in CLUBS:
            if not any(g.home == club for g in listed):
                notes.append(f"The {SEASON_FOLDER} fixture file has no home games for {club}, so nothing can be "
                             "written for it. Has it changed division or spelling?")
        # Two games on one key, or the same pairing twice, cannot be told apart: leave them alone.
        keys, pairs = {}, {}
        for g in ours:
            keys[(g.day, g.home)] = keys.get((g.day, g.home), 0) + 1
            pairs[(g.home, g.away)] = pairs.get((g.home, g.away), 0) + 1
        due = {"PL": 0, "ELC": 0}        # games in the next 120 days, per league
        found = {}                        # (league, feed) -> how many of those the feed knows
        unknown = {}
        for g in ours:
            if keys[(g.day, g.home)] > 1 or pairs[(g.home, g.away)] > 1:
                continue
            soon = 0 <= _days(g.day, today) <= AHEAD_DAYS
            due[g.league] += soon
            pair, title = (_club(g.home), _club(g.away)), f"{g.home} v {g.away}"
            said, stop = [], False
            for name, index in feeds[g.league]:
                games = index.get(pair, [])
                if soon:
                    found[(g.league, name)] = found.get((g.league, name), 0) + bool(games)
                    if not games:
                        unknown.setdefault(name, []).append(title)
                if len(games) > 1:
                    notes.append(f"{title}: {name} lists it {len(games)} times, so it was left alone")
                    stop = True
                for x in games[:1]:
                    if x.state == "postponed":
                        stop = True
                        if _days(g.day, today) >= 0:
                            notes.append(f"Postponed, no new date yet: {title}. The site still lists it on {g.day}.")
                    elif x.state == "off":
                        stop = True
                    elif x.state == "timed" and _uk(x.when):
                        said.append((name, _uk(x.when)))
            if stop or not said:
                continue
            if len({when for _, when in said}) > 1:
                notes.append(f"{title}: " + ", ".join(f"{n} says {d} {t}" for n, (d, t) in said) + ". Nothing written.")
                continue
            day, hm = said[0][1]
            ahead = _days(day, today)
            if ahead < 0:
                # Already played. If the fixture file's day is still to come the game was brought forward:
                # keep the correction until that day has passed, or the site shows the game again.
                if _days(g.day, today) < 0:
                    continue
                if ahead < -BACK_DAYS:
                    notes.append(f"{title} was on {day} but the site still lists it on {g.day}.")
                    continue
            if (ahead > AHEAD_DAYS and not soon) or ahead > 400:
                continue
            key = f"{g.day}|{g.home}"
            if day != g.day:
                moved[key] = [day, hm]
            elif g.time is None:
                ko[key] = hm
            elif g.time != hm:
                moved[key] = [day, hm]

        # If a feed knows none of the coming games, its club names have changed: stop rather than say nothing.
        for (league, name), n in sorted(found.items()):
            if due[league] >= 4 and n == 0:
                raise core.Bad(f"football: {name} matches none of the {due[league]} coming {league} home games")
        for name, titles in sorted(unknown.items()):
            notes.append(f"{name} has no entry for {len(titles)} of the coming home games, e.g. {sorted(titles)[0]}")
        if due["ELC"] and not feeds["ELC"]:
            clubs = sorted({g.home for g in ours if g.league == "ELC"})
            notes.append(f"No {KEY_NAME} set, so no kick-offs for {', '.join(c[:-3] for c in clubs)}")
        if not (due["PL"] or due["ELC"]):
            notes.append(f"No home league games in the next {AHEAD_DAYS} days in the {SEASON_FOLDER} fixture file. "
                         "If a new season has started, update SEASON in auto/src_football.py.")
        return ko, moved

    # ----- Champions League home games: CUPS -----

    def _cups(self, cl_feeds, english, today, notes):
        views = []   # per feed: ({(home, away): {(day, hm)}}, pairings it says are postponed or off)
        for name, games in cl_feeds:
            firm, stopped = {}, set()
            for g in games:
                home = _OURS.get(_club(g.home))
                if not home or g.final or core.uk_stamp(g.when)[:10] > LAST_HOME_TIE:
                    continue
                away = english.get(_club(g.away)) or _ABROAD.get(_plain(g.away))
                ahead = _days(core.uk_stamp(g.when)[:10], today)
                if not away:
                    if g.state == "timed" and 0 <= ahead <= AHEAD_DAYS:
                        notes.append(f"Champions League: club name '{core.clean(g.away, 40)}' from {name} is not "
                                     f"in the list, so {home}'s home game on {core.uk_stamp(g.when)[:10]} was left out")
                    continue
                if g.state in ("postponed", "off"):
                    stopped.add((home, away))
                    if g.state == "postponed" and ahead >= 0:
                        notes.append(f"Postponed, no new date yet: {home} v {away} (Champions League)")
                elif g.state == "timed" and 0 <= ahead <= AHEAD_DAYS and _uk(g.when):
                    firm.setdefault((home, away), set()).add(_uk(g.when))
            views.append((name, firm, stopped))

        rows = []
        for pair in sorted({p for _, firm, _ in views for p in firm}):
            if any(pair in stopped for _, _, stopped in views):
                continue
            said = [(name, firm[pair]) for name, firm, _ in views if pair in firm]
            if any(when != said[0][1] for _, when in said):
                notes.append(f"{pair[0]} v {pair[1]} (Champions League): " + ", ".join(
                    f"{n} says {' and '.join(d + ' ' + t for d, t in sorted(w))}" for n, w in said) + ". Nothing written.")
                continue
            for day, hm in sorted(said[0][1]):
                rows.append([pair[0], pair[1], day, hm, "Champions League"])
        # A club cannot be at home twice in one day, or to the same opponent twice within ten days
        # (the shared layer would take those for one tie): if the feeds say so, believe neither.
        twice = [r for r in rows if any(x is not r and core.same_cup(x, r) for x in rows)]
        for r in twice:
            notes.append(f"{r[0]} v {r[1]} on {r[2]} (Champions League): the feed lists another home game "
                         "too close to it, so both were left out")
        rows = [r for r in rows if r not in twice]
        rows.sort(key=lambda r: (r[2], r[3], r[0]))
        return rows[:MAX_CUPS]
