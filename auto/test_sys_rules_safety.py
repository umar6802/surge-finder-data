"""The rules that keep hand-made rows and the updaters' rows apart, tried on the real file.

Each test is a short story: real runs of auto.run.main over the real data.json and the saved
samples, at fixed times, taking turns with the edits the daily check makes. Every story here
went wrong before the whole-system review (the review's name for it is in each test's first line).

The real data.json changes every day, so real_file() winds the parts these stories lean on back
to how they stood on 29 December 2026. No network and no real clock.
"""
import contextlib
import copy
import datetime as D
import io
import json
import os
import unittest
from unittest import mock

from . import core, places
from . import run as runner
from .sources import SOURCES
from .test_sys_safety_sequences import Case, Feed, at, daily_check

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# The hand-made train, tram, road and cup rows of 29 December 2026, word for word.
TR_29_DEC = [
    ["2026-12-28 22:45", "2026-12-29 00:45", "bolton", 0.1, "Late Airport to Blackpool trains changed, some are buses"],
    ["2026-12-29 22:45", "2026-12-30 00:45", "bolton", 0.1, "Late Airport to Blackpool trains changed, some are buses"],
    ["2026-12-30 22:45", "2026-12-31 00:45", "bolton", 0.1, "Late Airport to Blackpool trains changed, some are buses"],
    ["2026-12-31 21:00", "2027-01-01 01:15", "deansgate nq picc", 0.2, "No trams through St Peter's Square after 21:00"],
    ["2026-12-28 23:15", "2026-12-29 00:45", "lime", 0.12, "Buses replace the last Liverpool to Manchester train"],
    ["2026-12-29 23:15", "2026-12-30 00:45", "lime", 0.12, "Buses replace the last Liverpool to Manchester train"],
    ["2026-12-30 23:15", "2026-12-31 00:45", "lime", 0.12, "Buses replace the last Liverpool to Manchester train"],
    ["2026-12-31 08:00", "2026-12-31 18:00", "picc vic lime pstn", 0.16, "TransPennine Express strike"],
    ["2026-12-31 18:00", "2027-01-01 05:00", "picc vic pstn pcity warr stock bolton wigan roch bburn burn bpool", 0.25,
     "Most Northern trains stop by about 20:00"],
    ["2026-12-31 20:30", "2027-01-01 05:00", "concert lime dock wirral walton", 0.3, "No Merseyrail trains after about 20:30"],
    ["2027-01-01 01:00", "2027-01-01 05:00", "deansgate nq picc vic ot etihad bury sq tc heaton alt roch", 0.25,
     "Last trams leave the city centre around 01:00"],
    ["2027-01-30 05:30", "2027-03-07 23:59", "bury", 0.2, "No trams to Bury or Radcliffe, buses to Whitefield instead"],
    ["2027-01-01 08:00", "2027-01-01 13:45", "pstn", 0.2, "Buses replace Preston to Lancaster trains until 13:45"],
    ["2027-01-03 22:45", "2027-01-04 00:45", "pstn bpool", 0.1, "Late Airport to Blackpool train stops at Preston, bus from there"],
    ["2027-01-04 22:05", "2027-01-05 01:00", "stock picc", 0.15,
     "Late Piccadilly trains to Crewe, Alderley Edge, Buxton and Hazel Grove cut short, buses instead"],
    ["2027-01-04 23:45", "2027-01-05 01:45", "pstn bpool", 0.1, "Last Airport to Blackpool train stops at Preston, bus from there"],
]
M57_SLIPS = ["M57 junction 1 slip roads are closed until 31 January. Allow extra time", 53.397, -2.803, 6, "2026-09-02", "2027-01-31"]
BAYERN = ["Manchester United FC", "Bayern Munich", "2027-01-20", "20:00", "Champions League"]
CUPS_29_DEC = [
    ["Preston North End FC", "West Ham United FC", "2027-01-10", "14:30", "FA Cup"],
    ["Everton FC", "Manchester City FC", "2027-01-12", "20:00", "Carabao Cup"],
    ["Liverpool FC", "Crystal Palace FC", "2027-01-13", "20:00", "Carabao Cup"],
    BAYERN,
    ["Liverpool FC", "Lens", "2027-01-27", "20:00", "Champions League"],
    ["Manchester City FC", "Sporting CP", "2027-01-27", "20:00", "Champions League"],
    ["Manchester City FC", "Everton FC", "2027-02-04", "20:00", "Carabao Cup"],
    ["Bolton Wanderers FC", "Burnley FC", "2027-01-09", "12:15", "FA Cup"],
    ["Blackburn Rovers FC", "Newcastle United FC", "2027-01-11", "19:30", "FA Cup"],
]
# Two hand-made shows the stories use, and the days they stand alone on.
HITS = ["Hits Out of Hell, Stockport Plaza", "stock", "2027-01-09", "22:00", 0.4, 0, "Mersey Square, Stockport"]
BURLESQUE = ["Burlesque, Manchester Opera House", "deansgate", "2027-01-16", "21:50", 0.5, 0, "Opera House, Quay Street, Manchester"]
# What the venues' own samples say for those days.
HITS_FEED = ["Hits Out of Hell: The Legend of Meat Loaf, Stockport Plaza", "stock", "2027-01-09", "22:05", 0.4, 0,
             "Mersey Square, Stockport"]
MILK = ["The Milk Carton Kids, Albert Hall", "deansgate", "2027-01-16", "23:00", 0.4, 0]


# Kick-off entries the stories add themselves: the real file must not already hold them.
OUR_GAMES = ("2027-03-13|Burnley FC", "2027-03-20|Burnley FC", "2027-03-13|Liverpool FC", "2027-03-20|Manchester City FC")


def real_file():
    """The real data.json, with the parts the stories lean on as they stood on 29 December 2026:
    the train, road and cup rows, and the two days of shows named above, and without the updaters' own rows.
    data.json and auto/state.json must come from the same commit, or those rows cannot be told apart."""
    with open(os.path.join(ROOT, "data.json"), encoding="utf-8") as f:
        data = json.load(f)
    data["TR"], data["ROADS"], data["CUPS"] = copy.deepcopy(TR_29_DEC), [list(M57_SLIPS)], copy.deepcopy(CUPS_29_DEC)
    # The real file now holds the updaters' own rows as well. The stories begin before any updater has run,
    # so those are taken out again (auto/state.json records which they are).
    try:
        with open(os.path.join(ROOT, "auto", "state.json"), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = core.blank_state()
    for slot in ("FOUND", "CRUISE", "RUN"):
        ours = core.owned_keys(state, slot)
        data[slot] = [r for r in data.get(slot, []) if core.key(r) not in ours]
    for slot in core.DICT_SLOTS:
        ours = core.owned_items(state, slot)
        data[slot] = {k: v for k, v in data.get(slot, {}).items() if not (k in ours and ours[k] == v)}
    for slot in ("KO", "MOVED"):
        data[slot] = {k: v for k, v in data[slot].items() if k not in OUR_GAMES}
    pinned = [HITS, BURLESQUE]
    days = {(r[1], r[2]) for r in pinned}
    found = [r for r in data["FOUND"] if (r[1], r[2]) not in days] + copy.deepcopy(pinned)
    data["FOUND"] = sorted(found, key=lambda e: (e[2], e[0]))
    data["STAMP"] = "2026-12-29T02:08Z"
    return data


class Sampled:
    """A real source that reads its saved sample (or what the test hands it) instead of the network.

    raw: bytes to parse, an Exception to play a feed that is down, or None for the saved sample.
    rows: a function (rows, now) -> rows that edits what the source made, to play a feed that changed.
    """
    needs = ()

    def __init__(self, src, raw=None, rows=None):
        self.src, self.raw, self.rows = src, raw, rows

    def __getattr__(self, name):
        return getattr(self.src, name)

    def fetch(self, env):
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.src.sample() if self.raw is None else self.raw

    def parse(self, raw, now):
        out = self.src.parse(raw, now)
        return self.rows(out, now) if self.rows else out


def real_sources(*only):
    """Every real source, or just the ones named, reading saved samples with no key needed."""
    out = [Sampled(s) for s in SOURCES if not only or s.id in only]
    assert not only or len(out) == len(only), only
    return out


class RealCase(Case):
    """A temporary copy of the real file, real runs of auto.run.main, and the daily check's edits."""

    def setUp(self):
        if not os.path.exists(os.path.join(ROOT, "data.json")):
            self.skipTest("no data.json here")
        super().setUp()
        self.write(real_file())

    def daily(self, today, **changes):
        """The daily check saves at 02:08 on that day."""
        self.write(daily_check(self.data(), changes, today))

    def owned(self, sid, slot):
        return self.state()["sources"].get(sid, {}).get("rows", {}).get(slot, [])

    def hidden(self, sid, slot):
        return [h["row"] for h in self.state()["sources"].get(sid, {}).get("hidden", {}).get(slot, [])]

    def notes(self):
        return self.state().get("notes", [])

    def rows(self, slot, word):
        return [r for r in self.data()[slot] if word in (r[4] if slot == "TR" else r[0])]

    def hand_made(self):
        """As in Case, except that an older copy of one of the updaters' own rows is not a hand-made row."""
        out = super().hand_made()
        state = self.state() if os.path.exists(self.state_path) else core.blank_state()
        old = {t[0] for s in state["sources"].values() for rows in s.get("old", {}).values() for t in rows}
        for slot in core.LIST_SLOTS:
            out[slot] = [k for k in out[slot] if k not in old]
        return out

    def hand_made_rows(self, state):
        """Like hand_made(), but against a given idea of which rows are automatic."""
        data, out = self.data(), {}
        for slot in core.LIST_SLOTS:
            auto = core.owned_keys(state, slot)
            out[slot] = [core.key(r) for r in data[slot] if core.key(r) not in auto]
        out.update({slot: dict(data[slot]) for slot in core.DICT_SLOTS})
        out["protected"] = {k: core.key(data[k]) for k in core.PROTECTED if k in data}
        return out


class DayAfterACupTie(RealCase):
    def test_runs_still_save_the_day_after_an_automatic_cup_tie(self):
        """SAFE-1. A cup tie the updater added must not stop every run on the day after the game."""
        data = self.data()
        data["CUPS"] = [c for c in data["CUPS"] if c != BAYERN]      # the daily check has not listed this tie yet
        self.write(data)
        src = real_sources()
        self.assertEqual(self.go("2026-12-29T04:41", src, "daily"), 0, self.out)
        self.assertEqual(self.owned("football_fixtures", "CUPS"), [BAYERN])
        alert = ["2027-01-21 00:10", "2027-01-21 02:00", "alt", 0.2, "Trains: All lines blocked at Altrincham"]
        live = src + [Feed("late_alert", {"TR": [alert]})]
        for when, group in (("2027-01-20T23:49", "live"), ("2027-01-21T00:19", "live"), ("2027-01-21T01:26", "slow")):
            self.assertEqual(self.go(when, live, group), 0, f"{when}: {self.out}")
            self.assertNotIn("STOP", self.out)
        self.assertIn(alert, self.data()["TR"])                      # a live alert after midnight still got through
        self.assertIn(BAYERN, self.data()["CUPS"])                   # the football feed has not run since the game
        # The football feed is down at the daily run: yesterday's tie is cleared, not left to block anything.
        down = [Sampled(s.src, IOError("could not reach the site")) if s.id == "football_fixtures" else s for s in live]
        self.assertEqual(self.go("2027-01-21T04:41", down, "daily"), 0, self.out)
        self.assertNotIn(BAYERN, self.data()["CUPS"])
        self.assertEqual(self.go("2027-01-21T04:49", down, "live"), 0, self.out)
        self.assert_state_matches_file()

    def test_a_new_cup_row_that_is_already_over_is_still_refused(self):
        """The other half of SAFE-1: only rows already published are excused from the checks."""
        old_tie = Feed("cups", {"CUPS": [["Manchester City FC", "Real Madrid", "2026-12-20", "20:00", "Champions League"]]})
        before = self.text()
        self.assertEqual(self.go("2026-12-29T04:41", [old_tie]), 0, self.out)
        self.assertEqual(self.text(), before)
        self.assertEqual(self.state()["sources"]["cups"]["health"], "failing")


def rolling(start, zones, text):
    """A made-up live rail feed: one open incident whose end rolls forward the way the real sources roll it."""
    return Feed("rail_incidents", lambda now: {"TR": [[start, places.rolling_end(now), zones, 0.2, text]]})


class AnOlderCopyOfTheFile(RealCase):
    def test_dozens_of_rows_missing_at_once_are_put_back_and_nothing_is_hidden(self):
        """SAFE-2. An older data.json saved over a newer one is not dozens of removals by hand."""
        src = real_sources()
        older = self.text()                                          # what the daily check downloaded
        self.assertEqual(self.go("2026-12-29T04:41", src, "daily"), 0, self.out)
        newer, state = self.data(), self.state()
        self.assertGreater(len(core.owned_keys(state, "FOUND")), runner.ROLLED_BACK)
        self.write(daily_check(json.loads(older), {}, "2026-12-29"))  # ...and saves, after the updater's save
        hand = self.hand_made_rows(core.blank_state())
        # The next 15-minute run notices, puts its own rows back and remembers nothing as removed.
        self.assertEqual(self.go("2026-12-29T04:49", src, "live"), 0, self.out)
        self.assertTrue(any(n.startswith("all: ") and "put back" in n for n in self.notes()), self.notes())
        for sid in ("rail_incidents", "rail_boards", "bods_trams"):
            for r in state["sources"][sid]["rows"].get("TR", []):
                self.assertIn(r, self.data()["TR"])
        # A run of everything puts the rest back: the file is the newer one again, row for row.
        self.assertEqual(self.go("2026-12-29T04:55", src, "all"), 0, self.out)
        after = self.data()
        for slot in core.LIST_SLOTS + core.DICT_SLOTS:
            self.assertEqual(after[slot], newer[slot], slot)
        self.assertEqual([s["hidden"] for s in self.state()["sources"].values() if s["hidden"]], [])
        self.assert_kept(hand)
        self.assert_state_matches_file()
        # Once the rows are back the warning goes.
        self.assertEqual(self.go("2026-12-29T05:04", src, "live"), 0, self.out)
        self.assertFalse([n for n in self.notes() if n.startswith("all: ")])

    def test_one_stale_live_alert_is_replaced_and_the_alert_carries_on(self):
        """MISS-3. Going back by a single updater save must not freeze a live alert at its old end time."""
        src = [rolling("2026-12-30 01:40", "lime warr", "Trains: All lines blocked between Liverpool Lime Street and Warrington Central")]
        ends = lambda: [r[1] for r in self.rows("TR", "All lines blocked")]
        hand = dict(self.hand_made(), protected={})                  # the daily check itself changes UPDATED
        self.go("2026-12-30T01:49", src)
        self.assertEqual(ends(), ["2026-12-30 03:00"])
        older = self.text()                                          # the daily check downloads the file at 02:00
        self.go("2026-12-30T02:04", src)
        self.assertEqual(ends(), ["2026-12-30 04:00"])
        self.write(daily_check(json.loads(older), {}, "2026-12-30"))  # and saves at 02:08 from that download
        self.assertEqual(ends(), ["2026-12-30 03:00"])
        for when, end in (("2026-12-30T02:19", "04:00"), ("2026-12-30T03:34", "05:00"), ("2026-12-30T09:04", "11:00")):
            self.assertEqual(self.go(when, src), 0, f"{when}: {self.out}")
            self.assertEqual(ends(), ["2026-12-30 " + end], when)     # one row, the current one
            self.assertEqual(self.hidden("rail_incidents", "TR"), [])
            self.assertEqual(len(self.owned("rail_incidents", "TR")), 1)
        self.assert_kept(hand)

    def test_25_rows_gone_is_a_removal_by_hand_and_26_is_an_older_copy(self):
        """The daily script never removes more than 25 rows in one go."""
        shows = [[f"Made-up show {i}, Made-up Hall", "warr", "2027-05-%02d" % (i + 1), "22:00", 0.38, 0] for i in range(30)]
        made_up = lambda: [r for r in self.data()["FOUND"] if r[0].startswith("Made-up show")]
        for gone, back in ((25, False), (26, True)):
            self.write(real_file())
            if os.path.exists(self.state_path):
                os.remove(self.state_path)
            src = [Feed("venue", {"FOUND": shows}, group="daily")]
            self.go("2026-12-29T04:41", src)
            self.assertEqual(made_up(), shows)
            self.daily("2026-12-30", remove=[[r[0], r[2]] for r in shows[:gone]])
            self.go("2026-12-30T04:41", src)
            self.assertEqual(made_up(), shows if back else shows[gone:], gone)
            self.assertEqual(self.hidden("venue", "FOUND"), [] if back else shows[:gone], gone)


class TakenOutByHandStaysOut(RealCase):
    def test_a_hand_made_cup_tie_taken_out_while_the_feed_still_lists_it_stays_out(self):
        """V1. The updater stood aside for the hand-made tie. When a person takes it out, it must not come back."""
        src = real_sources("football_fixtures")
        self.go("2026-12-29T04:41", src)
        self.assertIn(BAYERN, self.data()["CUPS"])
        self.assertNotIn(BAYERN, self.owned("football_fixtures", "CUPS"))    # the hand-made row is the one in the file
        self.daily("2026-12-30", uncup=[BAYERN[:3]])                         # postponed: taken out by hand
        for when in ("2026-12-30T04:41", "2026-12-31T04:41", "2027-01-19T04:41"):
            self.assertEqual(self.go(when, src), 0, self.out)
            self.assertEqual([c for c in self.data()["CUPS"] if c[:2] == BAYERN[:2]], [], when)
            self.assertEqual(self.hidden("football_fixtures", "CUPS"), [BAYERN])
            self.assertTrue(any("Manchester United FC" in n and "removed by hand" in n for n in self.notes()))
        self.assert_state_matches_file()

    def test_a_hand_made_show_taken_out_while_the_venue_still_lists_it_stays_out(self):
        """SAFE-4 (1). The venue's own wording of the show must not appear once the hand-made row is removed."""
        src = real_sources("stockport_plaza")
        self.go("2026-12-29T04:41", src)
        on_the_day = lambda: [r for r in self.data()["FOUND"] if r[1:3] == HITS[1:3]]
        self.assertEqual(on_the_day(), [HITS])
        self.daily("2026-12-30", remove=[[HITS[0], HITS[2]]])
        for when in ("2026-12-30T04:41", "2026-12-31T04:41"):
            self.go(when, src)
            self.assertEqual(on_the_day(), [], when)
        self.assertEqual(self.hidden("stockport_plaza", "FOUND"), [HITS_FEED])
        self.assert_state_matches_file()

    def test_a_hand_made_show_corrected_by_remove_and_add_is_not_doubled(self):
        """SAFE-4. The daily check corrects a row by removing it and adding the new version."""
        src = real_sources("stockport_plaza")
        self.go("2026-12-29T04:41", src)
        fixed = ["Hits Out of Hell (Meat Loaf tribute), Stockport Plaza"] + HITS[1:3] + ["22:20"] + HITS[4:]
        self.daily("2026-12-30", remove=[[HITS[0], HITS[2]]], add=[fixed])
        for when in ("2026-12-30T04:41", "2026-12-31T04:41"):
            self.go(when, src)
            self.assertEqual([r for r in self.data()["FOUND"] if r[1:3] == HITS[1:3]], [fixed], when)
        self.assertEqual(self.hidden("stockport_plaza", "FOUND"), [])        # nothing was taken out, only corrected

    def test_a_hand_made_show_moved_to_another_day_does_not_stay_on_the_old_day_as_well(self):
        """SAFE-4 (E5). Moved by hand to a new date while the venue page still shows the old one."""
        src = real_sources("stockport_plaza")
        self.go("2026-12-29T04:41", src)
        moved = HITS[:2] + ["2027-06-19"] + HITS[3:]
        self.daily("2026-12-30", remove=[[HITS[0], HITS[2]]], add=[moved])
        self.go("2026-12-30T04:41", src)
        self.assertEqual([r for r in self.data()["FOUND"] if r[1:3] == HITS[1:3]], [])
        self.assertIn(moved, self.data()["FOUND"])

    def test_an_automatic_show_taken_out_stays_out_when_a_second_feed_lists_it_too(self):
        """SAFE-4 (2). The venue's row is removed by hand; the ticket seller's listing of the same show must not replace it."""
        tickets = ["The Milk Carton Kids - UK Tour 2027, Albert Hall", "deansgate", "2027-01-16", "22:45", 0.4, 0]
        src = real_sources("albert_hall") + [Feed("tickets", {"FOUND": [tickets]}, group="daily")]
        self.go("2026-12-29T04:41", src)
        albert = lambda: [r for r in self.data()["FOUND"] if r[2] == "2027-01-16" and "Albert Hall" in r[0]]
        self.assertEqual(albert(), [MILK])                                   # one show, one row: the venue's own
        self.daily("2026-12-30", remove=[[MILK[0], MILK[2]]])
        for when in ("2026-12-30T04:41", "2026-12-31T04:41"):
            self.go(when, src)
            self.assertEqual(albert(), [], when)
        self.assertEqual(self.hidden("albert_hall", "FOUND"), [MILK])
        # The other way round: only the second feed lists it now. Still out.
        self.go("2027-01-01T04:41", [Sampled(src[0].src, rows=without(MILK)), src[1]])
        self.assertEqual(albert(), [])

    def test_it_stays_out_even_if_the_second_feed_has_its_turn_first(self):
        """SAFE-4 (2), by timing: the venue is read once a day, the ticket seller six times a day.
        A row taken out at midday must not come back from the ticket seller at 13:26."""
        tickets = ["The Milk Carton Kids - UK Tour 2027, Albert Hall", "deansgate", "2027-01-16", "22:45", 0.4, 0]
        src = real_sources("albert_hall") + [Feed("tickets", {"FOUND": [tickets]}, group="slow")]
        self.go("2026-12-29T04:41", src, "daily")
        data = self.data()
        data["FOUND"].remove(MILK)                                           # the owner edits the file at midday
        self.write(data)
        albert = lambda: [r for r in self.data()["FOUND"] if r[2] == "2027-01-16" and "Albert Hall" in r[0]]
        for when, group in (("2026-12-29T13:26", "slow"), ("2026-12-29T17:26", "slow"), ("2026-12-30T04:41", "daily"),
                            ("2026-12-30T05:26", "slow")):
            self.go(when, src, group)
            self.assertEqual(albert(), [], when)
        self.assertEqual(self.hidden("albert_hall", "FOUND"), [MILK])


class PutBackByHand(RealCase):
    SHOW = ["Elbow, Made-up Hall", "deansgate", "2027-02-10", "23:00", 0.4, 0]

    def test_a_row_taken_out_by_hand_and_then_put_back_by_hand_is_left_alone(self):
        """Found while testing SAFE-2. A person removes an automatic row, changes their mind the next day and
        puts the very same row back. It was taken for an older copy of the file and removed again."""
        src = [Feed("venue", {"FOUND": [self.SHOW]}, group="daily")]
        self.go("2026-12-29T04:41", src)
        self.daily("2026-12-30", remove=[[self.SHOW[0], self.SHOW[2]]])
        self.go("2026-12-30T04:41", src)
        self.assertNotIn(self.SHOW, self.data()["FOUND"])
        self.daily("2026-12-31", add=[self.SHOW])
        for when, group in (("2026-12-31T02:19", "live"), ("2026-12-31T04:41", "daily"), ("2027-01-03T04:41", "daily")):
            self.assertEqual(self.go(when, src, group), 0, self.out)
            self.assertEqual(self.data()["FOUND"].count(self.SHOW), 1, when)
            self.assertEqual(self.owned("venue", "FOUND"), [])               # it is the person's row now
        # And as a hand-made row it outlives the feed.
        src[0].rows = {"FOUND": []}
        self.go("2027-01-04T04:41", src)
        self.assertIn(self.SHOW, self.data()["FOUND"])

    def test_a_row_the_updater_itself_dropped_and_a_person_adds_within_two_days_counts_as_an_older_copy(self):
        """The limit of telling the two apart: the updater took the row out itself (the venue stopped listing
        the show) and the identical row comes back. That looks exactly like an older copy of the file, so
        it is taken out again. Worded differently, the row would stay: see auto/README.md."""
        src = [Feed("venue", {"FOUND": [self.SHOW]}, group="daily")]
        self.go("2026-12-29T04:41", src)
        src[0].rows = {"FOUND": []}
        self.go("2026-12-30T04:41", src)
        self.assertNotIn(self.SHOW, self.data()["FOUND"])
        reworded = ["Elbow (back on), Made-up Hall"] + self.SHOW[1:]
        self.daily("2026-12-31", add=[self.SHOW, reworded])
        self.assertEqual(self.go("2026-12-31T04:41", src), 0, self.out)
        self.assertNotIn(self.SHOW, self.data()["FOUND"])
        self.assertIn(reworded, self.data()["FOUND"])


def without(row, reworded=None):
    """Edits what a real source made: leaves one row out, or gives it another name."""
    def edit(out, now):
        slot = next(s for s in out if isinstance(out[s], list) and row in out[s])
        out[slot] = [r if r != row else [reworded] + r[1:] for r in out[slot] if r != row or reworded]
        return out
    return edit


class TheMemoryOfARemoval(RealCase):
    def test_it_survives_a_day_off_the_feed_and_a_new_wording_and_ends_three_days_after_the_feed_stops(self):
        """SAFE-5 (1) and MISS-1."""
        hall = next(s for s in SOURCES if s.id == "albert_hall")
        listed, quiet = [Sampled(hall)], [Sampled(hall, rows=without(MILK))]
        reworded = [Sampled(hall, rows=without(MILK, "The Milk Carton Kids: Farewell Tour (rescheduled), Albert Hall"))]
        albert = lambda: [r[0] for r in self.data()["FOUND"] if r[2] == "2027-01-16" and "Albert Hall" in r[0]]
        self.go("2026-12-29T04:41", listed)
        self.assertEqual(albert(), [MILK[0]])
        self.daily("2026-12-30", remove=[[MILK[0], MILK[2]]])                 # called off: taken out by hand
        for when, src in (("2026-12-30T04:41", listed), ("2026-12-31T04:41", quiet), ("2027-01-01T04:41", listed),
                          ("2027-01-02T04:41", reworded), ("2027-01-03T04:41", quiet), ("2027-01-05T04:41", quiet),
                          ("2027-01-06T04:30", reworded)):
            self.assertEqual(self.go(when, src), 0, self.out)
            self.assertEqual(albert(), [], f"{when}: a show removed by hand came back")
            self.assertEqual(self.hidden("albert_hall", "FOUND"), [MILK], when)
        # Off the feed for more than three days: forgotten. If the venue lists it after that, it is a new listing.
        for when in ("2027-01-07T04:41", "2027-01-09T04:41", "2027-01-10T04:45"):
            self.go(when, quiet)
        self.assertEqual(self.hidden("albert_hall", "FOUND"), [])
        self.go("2027-01-11T04:41", listed)
        self.assertEqual(albert(), [MILK[0]])

    def test_it_ends_when_the_row_would_be_over_anyway(self):
        """SAFE-5. Nothing is remembered about a show after its night, even if the feed still lists it."""
        show = ["Made-up night, Made-up Hall", "warr", "2026-12-30", "22:00", 0.38, 0]
        src = [Feed("venue", {"FOUND": [show]}, group="daily")]
        self.go("2026-12-29T04:41", src)
        self.daily("2026-12-29", remove=[[show[0], show[2]]])
        self.go("2026-12-30T04:41", src)
        self.assertEqual(self.hidden("venue", "FOUND"), [show])
        self.go("2026-12-31T04:41", src)                                     # the morning after: still inside the page's window
        self.assertEqual(self.hidden("venue", "FOUND"), [show])
        self.assertNotIn(show, self.data()["FOUND"])
        src[0].rows = {"FOUND": []}
        self.go("2027-01-01T04:41", src)
        self.assertEqual(self.hidden("venue", "FOUND"), [])

    def test_a_rolling_cancelled_trains_line_stays_out_while_it_says_the_same(self):
        """SAFE-5 (2). The line's start moves on every hour; taking it out must last longer than that."""
        src = real_sources("rail_boards")
        self.go("2026-12-29T23:04", src)
        line = self.owned("rail_boards", "TR")[0]
        self.assertEqual(line[:2], ["2026-12-29 23:00", "2026-12-30 01:00"])
        others = len(self.owned("rail_boards", "TR")) - 1
        self.daily("2026-12-29", untrain=[[line[0], line[4]]])
        for when in ("2026-12-29T23:19", "2026-12-30T00:04", "2026-12-30T00:49"):
            self.go(when, src)
            self.assertEqual(self.rows("TR", line[4]), [], when)
            self.assertEqual(len(self.owned("rail_boards", "TR")), others, when)    # the other boards carry on
        # The line that was taken out ended at 01:00. What the board says after that is a new reading.
        self.go("2026-12-30T01:04", src)
        self.assertEqual([r[:2] for r in self.rows("TR", line[4])], [["2026-12-30 01:00", "2026-12-30 03:00"]])
        self.assertEqual(self.hidden("rail_boards", "TR"), [])

    def test_taking_one_train_notice_out_does_not_keep_a_different_alert_away(self):
        """Found while testing SAFE-5: the memory matched any train row sharing an area and a place name."""
        src = real_sources("rail_incidents")
        self.go("2026-12-29T12:04", src)
        buses = [r for r in self.rows("TR", "Wigan Wallgate and Bolton") if r[0] == "2026-12-29 22:00"][0]
        closed = self.rows("TR", "Blackburn and Burnley Manchester Road")[0]
        self.daily("2026-12-29", untrain=[[buses[0], buses[4]], [closed[0], closed[4]]])
        self.go("2026-12-29T12:19", src)
        self.assertCountEqual(self.hidden("rail_incidents", "TR"), [buses, closed])
        # That night the line through Bolton is blocked, and the cancelled-trains board for Blackburn fills up.
        blocked = ["2026-12-29 22:30", "2026-12-30 00:00", "bolton pstn", 0.2, "Trains: All lines blocked between Bolton and Preston"]

        def tonight(out, now):
            out["TR"] = [blocked] + out["TR"]
            return out
        board = ["2026-12-29 22:00", "2026-12-30 00:00", "bburn", 0.25, "Nearly all trains from Blackburn cancelled in the next 2 hours (National Rail)"]
        self.go("2026-12-29T22:34", [Sampled(src[0].src, rows=tonight), Feed("rail_boards", {"TR": [board]})])
        self.assertIn(blocked, self.data()["TR"])                            # same source as the notices taken out
        self.assertIn(board, self.data()["TR"])                              # another source
        self.assertEqual(self.rows("TR", buses[4])[0][0], "2026-12-30 22:00")       # tonight's notice itself stays out
        self.assertEqual(self.rows("TR", "Blackburn and Burnley Manchester Road"), [])


class TonightsShow(RealCase):
    SHOW = ["Elbow, Made-up Hall", "deansgate", "2026-12-30", "23:00", 0.4, 0]

    def shown(self, word="Elbow"):
        return [r for r in self.data()["FOUND"] if word in r[0]]

    def test_dropped_by_the_feed_more_than_two_hours_before_the_finish_it_goes(self):
        """SAFE-6 and M1. Called off in the afternoon: the row must not stay up all evening."""
        src = [Feed("venue", {"FOUND": [self.SHOW]})]
        self.go("2026-12-30T09:26", src)
        self.assertEqual(self.shown(), [self.SHOW])
        src[0].rows = {"FOUND": []}
        self.go("2026-12-30T20:45", src)                                     # 2 hours 15 before the finish
        self.assertEqual(self.shown(), [])

    def test_dropped_within_two_hours_of_the_finish_it_stays_until_the_crowd_has_gone(self):
        """A venue page may stop listing a show once it has started."""
        src = [Feed("venue", {"FOUND": [self.SHOW]})]
        self.go("2026-12-30T09:26", src)
        src[0].rows = {"FOUND": []}
        for when in ("2026-12-30T21:15", "2026-12-30T22:59", "2026-12-30T23:40"):
            self.go(when, src)
            self.assertEqual(self.shown(), [self.SHOW], when)
        self.go("2026-12-30T23:50", src)                                     # more than 45 minutes after the finish
        self.assertEqual(self.shown(), [])

    def test_a_club_night_that_ends_after_midnight_is_measured_from_the_next_morning(self):
        night = ["Made-up club night, Made-up Warehouse", "picc", "2026-12-30", "04:00", 0.62, 1]
        src = [Feed("venue", {"FOUND": [night]})]
        self.go("2026-12-30T09:26", src)
        src[0].rows = {"FOUND": []}
        self.go("2026-12-31T02:30", src)                                     # 1 hour 30 before it ends
        self.assertEqual(self.shown("club night"), [night])
        self.go("2026-12-31T04:50", src)
        self.assertEqual(self.shown("club night"), [])

    def test_a_new_title_on_the_night_gives_one_row_not_two(self):
        """SAFE-6, second part: the kept row and the feed's new wording are the same show."""
        src = [Feed("venue", {"FOUND": [self.SHOW]})]
        self.go("2026-12-30T09:26", src)
        new = ["Elbow: Audio Vertigo Tour (rescheduled), Made-up Hall"] + self.SHOW[1:]
        src[0].rows = {"FOUND": [new]}
        self.go("2026-12-30T21:30", src)
        self.assertEqual(self.shown(), [new])


class ASourceThatIsNoLongerUsed(RealCase):
    def test_its_rows_are_cleared_and_its_state_entry_is_removed(self):
        """SAFE-7. A source taken out of sources.py must not leave rows behind that nobody looks after."""
        show = ["Elbow, Made-up Hall", "deansgate", "2027-02-10", "23:00", 0.4, 0]
        cup = ["Manchester City FC", "Real Madrid", "2027-02-17", "20:00", "Champions League"]
        ko = {"2027-03-13|Burnley FC": "12:30"}
        gone = Feed("old_feed", {"FOUND": [show], "CUPS": [cup], "KO": ko}, group="daily")
        stays = Feed("trains", {"TR": [["2026-12-29 12:00", "2026-12-29 14:00", "alt", 0.2, "No trains at Altrincham"]]})
        before = self.data()
        self.go("2026-12-29T04:41", [gone, stays])
        self.assertIn(show, self.data()["FOUND"])
        hand = self.hand_made()
        # A 15-minute run is enough: nobody has to wait for the group the old source was in.
        self.assertEqual(self.go("2026-12-29T04:49", [stays], "live"), 0, self.out)
        self.assertIn("old_feed: no longer used, 3 rows cleared", self.out)
        data = self.data()
        self.assertEqual((data["FOUND"], data["CUPS"], data["KO"]), (before["FOUND"], before["CUPS"], before["KO"]))
        self.assertEqual(sorted(self.state()["sources"]), ["trains"])
        self.assert_kept(hand)

    def test_a_renamed_source_keeps_its_rows_in_the_same_run(self):
        show = ["Elbow, Made-up Hall", "deansgate", "2027-02-10", "23:00", 0.4, 0]
        self.go("2026-12-29T04:41", [Feed("venue", {"FOUND": [show]}, group="daily")])
        self.go("2026-12-30T04:41", [Feed("venue_v2", {"FOUND": [show]}, group="daily")])
        self.assertIn(show, self.data()["FOUND"])
        self.assertEqual(sorted(self.state()["sources"]), ["venue_v2"])
        self.assertEqual(self.owned("venue_v2", "FOUND"), [show])

    def test_a_run_of_one_named_source_leaves_the_others_alone(self):
        show = ["Elbow, Made-up Hall", "deansgate", "2027-02-10", "23:00", 0.4, 0]
        venue = Feed("venue", {"FOUND": [show]}, group="daily")
        trains = Feed("trains", {"TR": []})
        self.go("2026-12-29T04:41", [venue, trains])
        with mock.patch.object(core, "utcnow", lambda: at("2026-12-29T04:49")), mock.patch.object(runner, "SOURCES", [trains]), \
                contextlib.redirect_stdout(io.StringIO()):
            runner.main(["--only", "trains", "--data", self.data_path, "--state", self.state_path])
        self.assertIn(show, self.data()["FOUND"])                            # --only is for trying one source, not for tidying


class WhenThingsAreDamaged(RealCase):
    def test_a_damaged_state_file_gives_a_plain_message_and_writes_nothing(self):
        """SAFE-10. No Python traceback, exit code 1, both files untouched, and the message says how to put it right."""
        self.go("2026-12-29T04:41", real_sources("stockport_plaza"))
        good = self.state()
        shapes = ("", '{"sources": {"sto', "[]", "{}", "null", '{"version": 1, "sources": []}',
                  json.dumps({"version": 1, "sources": {"stockport_plaza": None}}),
                  json.dumps({"version": 1, "sources": {"stockport_plaza": {"rows": []}}}),
                  "<<<<<<< HEAD\n" + core.dump_state(good) + "=======\n" + core.dump_state(good) + ">>>>>>> other\n")
        for text in shapes:
            with open(self.state_path, "w", encoding="utf-8") as f:
                f.write(text)
            before = self.text()
            code = self.go("2026-12-29T12:00", real_sources("stockport_plaza"))      # must not raise
            self.assertEqual(code, 1, repr(text[:40]))
            self.assertIn("STOP, nothing written", self.out)
            self.assertIn("is damaged", self.out)
            self.assertIn("git checkout", self.out)
            self.assertNotIn("Traceback", self.out)
            self.assertEqual(self.text(), before)
            self.assertEqual(self.state_text(), text)

    def test_sample_files_can_never_reach_the_real_file(self):
        """--samples is for trying things out: it always means --dry-run, whatever else is asked for."""
        before = self.text()
        with mock.patch.object(core, "utcnow", lambda: at("2026-12-29T04:41")), contextlib.redirect_stdout(io.StringIO()) as out:
            code = runner.main(["--group", "all", "--samples", "--data", self.data_path, "--state", self.state_path,
                                "--message-file", os.path.join(self.tmp.name, "msg")])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("Would write.", out.getvalue())
        self.assertNotIn("FAILED", out.getvalue())
        self.assertEqual(self.text(), before)
        self.assertFalse(os.path.exists(self.state_path))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "msg")))

    def test_a_source_whose_second_part_is_bad_changes_nothing_at_all(self):
        """SAFE-11. 'Kept last good data' must be true for every part of a source, not only the part that failed."""
        key, cup = "2027-03-13|Burnley FC", ["Manchester City FC", "Real Madrid", "2027-02-17", "20:00", "Champions League"]
        feed = Feed("football", {"KO": {key: "12:30"}, "CUPS": [cup]}, group="daily")
        self.go("2026-12-29T04:41", [feed])
        before, rows = self.text(), self.state()["sources"]["football"]["rows"]
        bad = cup[:2] + ["2027-02-30"] + cup[3:]                             # no such day
        feed.rows = {"KO": {key: "17:30", "2027-03-20|Burnley FC": "12:30"}, "CUPS": [bad]}
        self.assertEqual(self.go("2026-12-30T04:41", [feed]), 0, self.out)
        self.assertIn("FAILED, kept last good data", self.out)
        self.assertEqual(self.text(), before)
        entry = self.state()["sources"]["football"]
        self.assertEqual(entry["rows"], rows)
        self.assertEqual(entry["health"], "failing")
        self.assertEqual(self.data()["KO"][key], "12:30")

    def test_an_automatic_kick_off_is_withdrawn_when_the_game_is_moved_by_hand(self):
        """SAFE-12 (2). The updater's KO entry must not be left behind looking hand-made for ever."""
        key = "2027-03-13|Burnley FC"
        feed = [Feed("football", {"KO": {key: "12:30"}}, group="daily")]
        self.go("2026-12-29T04:41", feed)
        self.assertEqual(self.data()["KO"][key], "12:30")
        self.daily("2026-12-30", moved={key: ["2027-03-14", "14:00"]})
        self.go("2026-12-30T04:41", feed)
        self.assertNotIn(key, self.data()["KO"])
        self.assertEqual(self.data()["MOVED"][key], ["2027-03-14", "14:00"])
        self.assertEqual(self.owned("football", "KO"), {})
        self.assertTrue(any(key in n and "hand-made" in n for n in self.notes()))


if __name__ == "__main__":
    unittest.main()
