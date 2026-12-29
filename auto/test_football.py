"""Checks for the football kick-off source. No network: saved samples and a fixed clock.

    cd <repo> && python3 -m unittest auto.test_football -v

Samples in auto/samples:
  football_en1.json, football_en2.json    openfootball (public domain), cut down to our clubs' games
  football_oldb_pl.json, _oldb_ucl.json   OpenLigaDB (ODbL 1.0), cut down, goal scorers and badge links removed
  football_fd_pl/elc/cl.json              football-data.org layout, written by hand (not real replies)
"""
import copy
import datetime as D
import json
import os
import random
import unittest

from . import core
from . import src_football as fb

SRC = fb.FootballFixtures()
NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)   # a Tuesday lunchtime in winter
TODAY = core.uk(NOW).date()
FD_PARTS = ("fd_pl", "fd_elc", "fd_cl")

# What OpenLigaDB alone gives on the sample: every Premier League kick-off the fixture file has wrong.
PL_MOVED = {
    "2027-01-23|Everton FC": ["2027-01-24", "14:00"],
    "2027-01-23|Manchester United FC": ["2027-01-24", "16:30"],
    "2027-01-30|Liverpool FC": ["2027-01-30", "12:30"],
    "2027-01-30|Manchester City FC": ["2027-01-31", "16:30"],
    "2027-02-06|Everton FC": ["2027-02-07", "14:00"],
    "2027-02-06|Manchester United FC": ["2027-02-06", "17:30"],
    "2027-02-10|Everton FC": ["2027-02-10", "19:30"],
    "2027-02-10|Manchester United FC": ["2027-02-09", "20:15"],
    "2027-02-20|Liverpool FC": ["2027-02-21", "14:00"],
    "2027-02-20|Manchester City FC": ["2027-02-20", "17:30"],
    "2027-02-27|Manchester United FC": ["2027-02-28", "16:30"],
}
# With the hand-written football-data.org sample: every Championship home game that has a firm time
# there and no time in the fixture file.
ELC_KO = {
    "2027-01-01|Burnley FC": "17:30",
    "2027-01-16|Blackburn Rovers FC": "15:00",
    "2027-01-16|Bolton Wanderers FC": "15:00",
    "2027-01-16|Preston North End FC": "15:00",
    "2027-01-23|Blackburn Rovers FC": "15:00",
    "2027-01-26|Bolton Wanderers FC": "19:45",
    "2027-01-26|Burnley FC": "19:45",
    "2027-01-30|Bolton Wanderers FC": "12:30",
    "2027-01-30|Burnley FC": "15:00",
    "2027-02-06|Preston North End FC": "15:00",
    "2027-02-13|Burnley FC": "15:00",
    "2027-02-16|Blackburn Rovers FC": "20:00",
    "2027-02-16|Preston North End FC": "19:45",
    "2027-02-17|Bolton Wanderers FC": "19:45",
    "2027-02-20|Blackburn Rovers FC": "15:00",
    "2027-02-20|Bolton Wanderers FC": "15:00",
    "2027-02-20|Preston North End FC": "15:00",
    "2027-02-27|Burnley FC": "15:00",
    "2027-03-02|Bolton Wanderers FC": "19:45",
    "2027-03-02|Burnley FC": "19:45",
}
ELC_MOVED = {
    "2027-01-23|Preston North End FC": ["2027-01-22", "20:00"],
    "2027-02-06|Blackburn Rovers FC": ["2027-02-07", "12:00"],
}
CUPS = [
    ["Manchester United FC", "Bayern Munich", "2027-01-20", "20:00", "Champions League"],
    ["Liverpool FC", "Lens", "2027-01-27", "20:00", "Champions League"],
    ["Manchester City FC", "Sporting CP", "2027-01-27", "20:00", "Champions League"],
]

_SAMPLE = {k: json.loads(v) for k, v in SRC.sample().items()}


def parts(key=True):
    """The sample as editable JSON. key=False leaves out football-data.org, as when no key is set."""
    return {k: copy.deepcopy(v) for k, v in _SAMPLE.items() if key or k not in FD_PARTS}


def raw(p):
    return {k: json.dumps(v, ensure_ascii=False).encode() for k, v in p.items()}


def run(p, now=NOW):
    return SRC.parse(raw(p), now)


def oldb(p, part, home, away):
    """One OpenLigaDB game, by the feed's own team names."""
    hit = [m for m in p[part] if m["team1"]["teamName"] == home and m["team2"]["teamName"] == away]
    assert len(hit) == 1, (home, away, len(hit))
    return hit[0]


def fd(p, part, home, away):
    hit = [m for m in p[part]["matches"] if m["homeTeam"]["name"] == home and m["awayTeam"]["name"] == away]
    assert len(hit) == 1, (home, away, len(hit))
    return hit[0]


def has_note(out, *words):
    return any(all(w in n for w in words) for n in out["_notes"])


class NormalRows(unittest.TestCase):
    def test_without_a_key_only_premier_league_and_champions_league(self):
        out = run(parts(key=False))
        self.assertEqual(out["MOVED"], PL_MOVED)
        self.assertEqual(out["KO"], {})
        self.assertEqual(out["CUPS"], CUPS)
        self.assertTrue(has_note(out, "No FOOTBALL_DATA_KEY", "Preston North End"))

    def test_with_a_key_the_championship_is_added(self):
        out = run(parts())
        # A different day -> MOVED.
        self.assertEqual(out["MOVED"]["2027-01-23|Preston North End FC"], ["2027-01-22", "20:00"])
        self.assertEqual(out["MOVED"]["2027-02-06|Blackburn Rovers FC"], ["2027-02-07", "12:00"])
        # Same day, the fixture file has no time -> KO.
        self.assertEqual(out["KO"]["2027-01-01|Burnley FC"], "17:30")
        self.assertEqual(out["KO"]["2027-01-30|Bolton Wanderers FC"], "12:30")
        self.assertEqual(out["KO"]["2027-02-16|Blackburn Rovers FC"], "20:00")
        self.assertEqual(out["KO"]["2027-03-02|Bolton Wanderers FC"], "19:45")
        self.assertEqual(out["KO"], ELC_KO)
        # The Premier League answers are unchanged: both feeds agree.
        self.assertEqual(out["MOVED"], {**PL_MOVED, **ELC_MOVED})
        # One game never has both a KO and a MOVED entry.
        self.assertFalse(set(out["KO"]) & set(out["MOVED"]))
        self.assertEqual(out["CUPS"], CUPS)
        self.assertEqual(out["_notes"], [])

    def test_same_day_different_time_is_moved_not_ko(self):
        # The fixture file says Liverpool v Everton 30 January 15:00; it is really 12:30.
        out = run(parts(key=False))
        self.assertEqual(out["MOVED"]["2027-01-30|Liverpool FC"], ["2027-01-30", "12:30"])
        self.assertNotIn("2027-01-30|Liverpool FC", out["KO"])

    def test_every_row_passes_the_shared_checks(self):
        out = run(parts())
        for k, v in out["KO"].items():
            self.assertTrue(core.ITEM_OK["KO"](k, v, TODAY), k)
        for k, v in out["MOVED"].items():
            self.assertTrue(core.ITEM_OK["MOVED"](k, v, TODAY), k)
        for r in out["CUPS"]:
            self.assertTrue(core.ROW_OK["CUPS"](r, TODAY), r)
        self.assertEqual(set(out), {"KO", "MOVED", "CUPS", "_notes"})

    def test_only_home_games_of_our_clubs(self):
        out = run(parts())
        for k in list(out["KO"]) + list(out["MOVED"]):
            self.assertIn(k.split("|")[1], fb.CLUBS)
        for r in out["CUPS"]:
            self.assertIn(r[0], fb.CLUBS)
        # Away European nights (Inter v Liverpool, Villarreal v Man Utd) are not listed.
        self.assertFalse([r for r in out["CUPS"] if r[1] in ("Inter Milan", "Villarreal")])

    def test_merges_into_the_file_without_touching_hand_made_entries(self):
        data = {"KO": {"2027-01-01|Burnley FC": "12:30"}, "MOVED": {}, "CUPS": [list(CUPS[0])]}
        state, notes = core.blank_state(), []
        out = run(parts())
        core.apply_dict(data, state, SRC.id, "KO", out["KO"], NOW, notes)
        core.apply_dict(data, state, SRC.id, "MOVED", out["MOVED"], NOW, notes)
        core.apply_list(data, state, SRC.id, "CUPS", out["CUPS"], NOW, notes)
        self.assertEqual(data["KO"]["2027-01-01|Burnley FC"], "12:30")      # the hand-made time stays
        self.assertEqual(data["KO"]["2027-01-16|Bolton Wanderers FC"], "15:00")
        self.assertEqual(data["MOVED"]["2027-02-10|Manchester United FC"], ["2027-02-09", "20:15"])
        self.assertEqual(len(data["CUPS"]), 3)                               # no second Bayern row


class Timezones(unittest.TestCase):
    def test_summer_time_game_that_agrees_writes_nothing(self):
        # 10 April 14:00 UTC is 15:00 in Britain, which is what the fixture file says.
        p = parts(key=False)
        self.assertEqual(oldb(p, "oldb_pl", "FC Liverpool", "Newcastle United FC")["matchDateTimeUTC"], "2027-04-10T14:00:00Z")
        out = run(p)
        self.assertNotIn("2027-04-10|Liverpool FC", out["MOVED"])
        self.assertNotIn("2027-04-10|Liverpool FC", out["KO"])

    def test_summer_time_kick_off_is_given_in_uk_time(self):
        p = parts(key=False)
        oldb(p, "oldb_pl", "FC Liverpool", "Newcastle United FC")["matchDateTimeUTC"] = "2027-04-11T15:30:00Z"
        self.assertEqual(run(p)["MOVED"]["2027-04-10|Liverpool FC"], ["2027-04-11", "16:30"])

    def test_winter_kick_off_is_the_same_as_utc(self):
        p = parts(key=False)
        self.assertEqual(oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"], "2027-01-24T16:30:00Z")
        self.assertEqual(run(p)["MOVED"]["2027-01-23|Manchester United FC"], ["2027-01-24", "16:30"])

    def test_the_feeds_german_local_time_is_never_used(self):
        p = parts(key=False)
        for part in ("oldb_pl", "oldb_ucl"):
            for m in p[part]:
                self.assertNotEqual(m["matchDateTime"][11:16], m["matchDateTimeUTC"][11:16])   # one or two hours ahead
                m["matchDateTime"], m["timeZoneID"] = "nonsense", None
        out = run(p)
        self.assertEqual(out["MOVED"], PL_MOVED)
        self.assertEqual(out["CUPS"], CUPS)

    def test_football_data_summer_time(self):
        p = parts()
        m = fd(p, "fd_elc", "Bolton Wanderers FC", "Watford FC")       # Saturday 3 April, no time in the fixture file
        m["status"], m["utcDate"] = "TIMED", "2027-04-03T11:30:00Z"
        self.assertEqual(run(p)["KO"]["2027-04-03|Bolton Wanderers FC"], "12:30")

    def test_an_evening_game_stays_on_its_own_day_in_summer_time(self):
        p = parts()
        m = fd(p, "fd_elc", "Burnley FC", "Wrexham AFC")               # Tuesday 6 April
        m["status"], m["utcDate"] = "TIMED", "2027-04-06T19:00:00+00:00"
        self.assertEqual(run(p)["KO"]["2027-04-06|Burnley FC"], "20:00")

    def test_midnight_in_summer_time_goes_by_the_uk_day(self):
        # Liverpool v Newcastle really on Sunday 11 April, 16:30 British Summer Time.
        p = parts(key=False)
        oldb(p, "oldb_pl", "FC Liverpool", "Newcastle United FC")["matchDateTimeUTC"] = "2027-04-11T15:30:00Z"
        # 22:30 UTC is 23:30 in Britain, still the 11th: the correction is kept and passes the shared check.
        late = D.datetime(2027, 4, 11, 22, 30, tzinfo=core.UTC)
        out = run(p, late)
        self.assertEqual(out["MOVED"]["2027-04-10|Liverpool FC"], ["2027-04-11", "16:30"])
        self.assertEqual(core.uk(late).date(), D.date(2027, 4, 11))
        # 23:30 UTC is 00:30 on the 12th in Britain although still the 11th in UTC: the game is over,
        # and a row dated the 11th would now be refused by the shared check and stop the whole source.
        after = D.datetime(2027, 4, 11, 23, 30, tzinfo=core.UTC)
        out = run(p, after)
        self.assertEqual(core.uk(after).date(), D.date(2027, 4, 12))
        self.assertNotIn("2027-04-10|Liverpool FC", out["MOVED"])
        for k, v in out["MOVED"].items():
            self.assertTrue(core.ITEM_OK["MOVED"](k, v, core.uk(after).date()), k)

    def test_a_time_given_with_an_offset_is_converted(self):
        p = parts(key=False)
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"] = "2027-01-24T17:30:00+01:00"
        self.assertEqual(run(p)["MOVED"]["2027-01-23|Manchester United FC"], ["2027-01-24", "16:30"])
        oldb(p, "oldb_pl", "FC Liverpool", "Newcastle United FC")["matchDateTimeUTC"] = "2027-04-11T17:30:00+02:00"
        self.assertEqual(run(p)["MOVED"]["2027-04-10|Liverpool FC"], ["2027-04-11", "16:30"])

    def test_a_summer_evening_time_that_falls_after_midnight_in_britain_is_not_a_kick_off(self):
        p = parts(key=False)
        oldb(p, "oldb_pl", "FC Liverpool", "Newcastle United FC")["matchDateTimeUTC"] = "2027-04-10T23:30:00Z"
        out = run(p)
        self.assertFalse([k for k in list(out["MOVED"]) + list(out["KO"]) if k.endswith("04-10|Liverpool FC")])
        self.assertFalse([v for v in out["MOVED"].values() if v[0] == "2027-04-11"])

    def test_impossible_dates_are_skipped_not_a_crash(self):
        p = parts()
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"] = "9999-12-31T23:59:59Z"
        oldb(p, "oldb_pl", "Everton FC", "Brentford F.C.")["matchDateTimeUTC"] = "0001-01-01T00:00:00Z"
        oldb(p, "oldb_ucl", "FC Liverpool", "RC Lens")["matchDateTimeUTC"] = "9999-12-31T23:59:59-05:00"
        fd(p, "fd_pl", "Manchester United FC", "Liverpool FC")["utcDate"] = "9999-12-31T23:59:59Z"
        fd(p, "fd_pl", "Everton FC", "Brentford FC")["utcDate"] = "2027-02-30T15:00:00Z"
        out = run(p)
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertNotIn("2027-01-23|Everton FC", out["MOVED"])
        # Liverpool v Lens: OpenLigaDB's date is unusable, football-data.org's is fine and is enough alone.
        self.assertEqual(out["CUPS"], CUPS)
        self.assertEqual(len(out["MOVED"]), 11)
        self.assertIsNone(fb._utc("0001-01-01T00:00:00+14:00"))
        self.assertIsNone(fb._utc("9999-12-31T23:59:59-05:00"))
        self.assertIsNone(fb._utc("2027-02-30T15:00:00Z"))

    def test_a_time_with_no_timezone_is_not_trusted(self):
        p = parts(key=False)
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"] = "2027-01-24T16:30:00"
        self.assertNotIn("2027-01-23|Manchester United FC", run(p)["MOVED"])


class LeftOut(unittest.TestCase):
    def test_agreeing_games_write_nothing(self):
        out = run(parts())
        # Man Utd v Sunderland 30 December 19:30 and tonight's Burnley v Lincoln 19:45 are already right.
        for key in ("2026-12-30|Manchester United FC", "2026-12-29|Burnley FC", "2026-12-29|Everton FC"):
            self.assertNotIn(key, out["KO"])
            self.assertNotIn(key, out["MOVED"])

    def test_two_feeds_disagree(self):
        p = parts()
        fd(p, "fd_pl", "Manchester United FC", "Liverpool FC")["utcDate"] = "2027-01-24T14:00:00Z"
        out = run(p)
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertTrue(has_note(out, "Manchester United FC v Liverpool FC", "OpenLigaDB says 2027-01-24 16:30",
                                 "football-data.org says 2027-01-24 14:00"))
        self.assertEqual(len(out["MOVED"]), 12)     # the other games are untouched

    def test_two_feeds_disagree_on_the_day(self):
        p = parts()
        fd(p, "fd_pl", "Everton FC", "Newcastle United FC")["utcDate"] = "2027-02-06T15:00:00Z"
        out = run(p)
        self.assertNotIn("2027-02-06|Everton FC", out["MOVED"])
        self.assertTrue(has_note(out, "Everton FC v Newcastle United FC", "Nothing written"))

    def test_date_not_final_at_football_data_leaves_openligadb_to_answer(self):
        p = parts()
        m = fd(p, "fd_pl", "Manchester United FC", "Liverpool FC")
        m["status"], m["utcDate"] = "SCHEDULED", "2027-01-23T15:00:00Z"
        self.assertEqual(run(p)["MOVED"]["2027-01-23|Manchester United FC"], ["2027-01-24", "16:30"])

    def test_championship_game_without_a_firm_time(self):
        p = parts()
        fd(p, "fd_elc", "Burnley FC", "Sheffield United FC")["status"] = "SCHEDULED"
        out = run(p)
        self.assertNotIn("2027-01-01|Burnley FC", out["KO"])
        self.assertEqual(len(out["KO"]), 19)

    def test_postponed(self):
        p = parts()
        fd(p, "fd_elc", "Preston North End FC", "Stoke City FC")["status"] = "POSTPONED"
        # Postponed at football-data.org also silences OpenLigaDB, which has no such flag.
        fd(p, "fd_pl", "Manchester United FC", "Liverpool FC")["status"] = "POSTPONED"
        out = run(p)
        self.assertNotIn("2027-01-23|Preston North End FC", out["MOVED"])
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertTrue(has_note(out, "Postponed", "Preston North End FC v Stoke City FC", "2027-01-23"))
        self.assertTrue(has_note(out, "Postponed", "Manchester United FC v Liverpool FC"))

    def test_cancelled_or_abandoned(self):
        for status in ("CANCELLED", "SUSPENDED", "AWARDED"):
            p = parts()
            fd(p, "fd_elc", "Preston North End FC", "Stoke City FC")["status"] = status
            self.assertNotIn("2027-01-23|Preston North End FC", run(p)["MOVED"], status)

    def test_placeholder_time(self):
        p = parts()
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"] = "2027-01-24T00:00:00Z"
        fd(p, "fd_pl", "Manchester United FC", "Liverpool FC")["utcDate"] = "2027-01-24T00:00:00Z"
        fd(p, "fd_elc", "Burnley FC", "Sheffield United FC")["utcDate"] = "2027-01-01T23:00:00Z"
        out = run(p)
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertNotIn("2027-01-01|Burnley FC", out["KO"])

    def test_more_than_120_days_ahead(self):
        p = parts(key=False)
        oldb(p, "oldb_pl", "FC Liverpool", "Chelsea FC")["matchDateTimeUTC"] = "2027-05-02T15:30:00Z"   # really moved
        self.assertNotIn("2027-05-01|Liverpool FC", run(p)["MOVED"])
        later = D.datetime(2027, 3, 1, 12, 0, tzinfo=core.UTC)
        self.assertEqual(run(p, later)["MOVED"]["2027-05-01|Liverpool FC"], ["2027-05-02", "16:30"])

    def test_a_coming_game_moved_beyond_120_days_is_still_corrected(self):
        # Otherwise the site would go on showing it on the old day.
        p = parts(key=False)
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"] = "2027-05-12T19:00:00Z"
        self.assertEqual(run(p)["MOVED"]["2027-01-23|Manchester United FC"], ["2027-05-12", "20:00"])

    def test_games_already_gone(self):
        later = D.datetime(2027, 1, 25, 9, 0, tzinfo=core.UTC)
        out = run(parts(), later)
        for k, v in out["MOVED"].items():
            # Either the real day or the fixture file's day is still to come.
            self.assertGreaterEqual(max(v[0], k[:10]), "2027-01-25", k)
            self.assertTrue(core.ITEM_OK["MOVED"](k, v, core.uk(later).date()), k)
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertNotIn("2027-01-16|Bolton Wanderers FC", out["KO"])

    def test_on_the_day_the_correction_stays_even_after_full_time(self):
        p = parts()
        evening = D.datetime(2027, 1, 24, 21, 30, tzinfo=core.UTC)
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchIsFinished"] = True
        fd(p, "fd_pl", "Manchester United FC", "Liverpool FC")["status"] = "FINISHED"
        self.assertEqual(run(p, evening)["MOVED"]["2027-01-23|Manchester United FC"], ["2027-01-24", "16:30"])

    def test_played_earlier_than_the_fixture_file_says(self):
        # Man Utd v Brighton was brought forward from 10 to 9 February. On the 10th the correction
        # must still be there, or the site shows the game again the day after it was played.
        key = "2027-02-10|Manchester United FC"
        on_the_day = D.datetime(2027, 2, 10, 9, 0, tzinfo=core.UTC)
        out = run(parts(), on_the_day)
        self.assertEqual(out["MOVED"][key], ["2027-02-09", "20:15"])
        self.assertTrue(core.ITEM_OK["MOVED"](key, out["MOVED"][key], core.uk(on_the_day).date()))
        self.assertFalse(has_note(out, "Manchester United FC v Brighton"))
        # The day after the fixture file's day there is nothing left to correct.
        out = run(parts(), D.datetime(2027, 2, 11, 9, 0, tzinfo=core.UTC))
        self.assertNotIn(key, out["MOVED"])
        self.assertNotIn(key, out["KO"])
        self.assertFalse(has_note(out, "Manchester United FC v Brighton"))

    def test_brought_forward_game_is_corrected_until_the_fixture_files_day_has_passed(self):
        # Preston v Stoke: fixture file Saturday 23 January, really Friday 22 January 20:00.
        key = "2027-01-23|Preston North End FC"
        for when in ((22, 23, 0), (23, 0, 30), (23, 23, 30)):      # Friday night, then all of Saturday
            now = D.datetime(2027, 1, *when, tzinfo=core.UTC)
            out = run(parts(), now)
            self.assertEqual(out["MOVED"][key], ["2027-01-22", "20:00"], when)
            self.assertNotIn(key, out["KO"])
            self.assertFalse(has_note(out, "Preston North End FC v Stoke City FC"), when)
            for k, v in out["MOVED"].items():
                self.assertTrue(core.ITEM_OK["MOVED"](k, v, core.uk(now).date()), k)
        out = run(parts(), D.datetime(2027, 1, 24, 0, 30, tzinfo=core.UTC))    # Sunday
        self.assertNotIn(key, out["MOVED"])
        self.assertNotIn(key, out["KO"])
        self.assertFalse(has_note(out, "Preston North End FC v Stoke City FC"))

    def test_brought_forward_entry_stays_in_the_file_until_the_old_day_has_passed(self):
        # The same game through the shared layer, one run a day.
        key = "2027-01-23|Preston North End FC"
        data, state = {"KO": {}, "MOVED": {}, "CUPS": []}, core.blank_state()
        for day, there in ((21, True), (22, True), (23, True), (24, False)):
            now = D.datetime(2027, 1, day, 4, 41, tzinfo=core.UTC)
            core.apply_dict(data, state, SRC.id, "MOVED", run(parts(), now)["MOVED"], now, [])
            self.assertEqual(data["MOVED"].get(key), ["2027-01-22", "20:00"] if there else None, day)

    def test_brought_forward_by_more_than_the_shared_checks_allow(self):
        # Man Utd v Liverpool: fixture file 23 January, played 12 January. core.ok_moved takes a new
        # date up to 7 days back, so from the 20th it cannot be written and the maintainer is told.
        p = parts(key=False)
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["matchDateTimeUTC"] = "2027-01-12T20:00:00Z"
        key = "2027-01-23|Manchester United FC"
        for day, there, note in ((12, True, False), (19, True, False), (20, False, True), (23, False, True),
                                 (24, False, False)):
            now = D.datetime(2027, 1, day, 9, 0, tzinfo=core.UTC)
            out = run(p, now)
            self.assertEqual(out["MOVED"].get(key), ["2027-01-12", "20:00"] if there else None, day)
            self.assertEqual(has_note(out, "Manchester United FC v Liverpool FC", "was on 2027-01-12", "2027-01-23"),
                             note, day)
            for k, v in out["MOVED"].items():
                self.assertTrue(core.ITEM_OK["MOVED"](k, v, core.uk(now).date()), (day, k))

    def test_play_off_between_the_same_clubs_is_not_a_second_league_game(self):
        p = parts()
        extra = copy.deepcopy(fd(p, "fd_elc", "Preston North End FC", "Stoke City FC"))
        extra["stage"], extra["utcDate"], extra["status"] = "PLAYOFFS", "2027-05-10T19:00:00Z", "SCHEDULED"
        p["fd_elc"]["matches"].append(extra)
        out = run(p)
        self.assertEqual(out["MOVED"]["2027-01-23|Preston North End FC"], ["2027-01-22", "20:00"])
        self.assertFalse(has_note(out, "lists it 2 times"))

    def test_a_tracked_club_missing_from_the_fixture_file(self):
        p = parts()
        for m in p["en2"]["matches"]:
            if m["team1"] == "Bolton Wanderers FC":
                m["team1"] = "Bolton Wanderers"
        out = run(p)
        self.assertFalse([k for k in list(out["KO"]) + list(out["MOVED"]) if "Bolton" in k])
        self.assertTrue(has_note(out, "no home games for Bolton Wanderers FC"))
        self.assertEqual(out["MOVED"], {**PL_MOVED, **ELC_MOVED})

    def test_game_the_fixture_file_already_has_a_result_for(self):
        p = parts(key=False)
        m = next(m for m in p["en1"]["matches"] if m["team1"] == "Manchester United FC" and m["date"] == "2027-01-23")
        m["score"] = {"ft": [1, 0]}
        self.assertNotIn("2027-01-23|Manchester United FC", run(p)["MOVED"])

    def test_unknown_club_name_is_skipped_not_guessed(self):
        p = parts(key=False)
        oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool")["team2"]["teamName"] = "Liverpool Reds 1892"
        out = run(p)
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertTrue(has_note(out, "OpenLigaDB has no entry for 1 of", "Manchester United FC v Liverpool FC"))
        self.assertEqual(len(out["MOVED"]), 10)

    def test_listed_twice_by_a_feed(self):
        p = parts(key=False)
        twin = copy.deepcopy(oldb(p, "oldb_pl", "Manchester United FC", "FC Liverpool"))
        twin["matchDateTimeUTC"] = "2027-03-03T20:00:00Z"
        p["oldb_pl"].append(twin)
        out = run(p)
        self.assertNotIn("2027-01-23|Manchester United FC", out["MOVED"])
        self.assertTrue(has_note(out, "lists it 2 times"))

    def test_two_fixture_file_games_on_one_key(self):
        p = parts(key=False)
        m = next(m for m in p["en1"]["matches"] if m["team1"] == "Manchester United FC" and m["date"] == "2027-01-23")
        p["en1"]["matches"].append(dict(m, team2="Chelsea FC"))
        self.assertNotIn("2027-01-23|Manchester United FC", run(p)["MOVED"])

    def test_names_differ_only_in_spelling(self):
        self.assertEqual(fb._club("FC Liverpool"), fb._club("Liverpool FC"))
        self.assertEqual(fb._club("Brentford F.C."), fb._club("Brentford FC"))
        self.assertEqual(fb._club("Brighton & Hove Albion"), fb._club("Brighton & Hove Albion FC"))
        self.assertEqual(fb._club("Hull City"), fb._club("Hull City AFC"))
        self.assertEqual(fb._club("Manchester City"), fb._club("Manchester City FC"))
        self.assertEqual(fb._club("Wolves"), fb._club("Wolverhampton Wanderers FC"))
        self.assertEqual(fb._plain("FK Bodø/Glimt"), fb._plain("FK Bodö/Glimt"))
        self.assertEqual(fb._ABROAD[fb._plain("FC Bayern München")], "Bayern Munich")
        self.assertEqual(fb._ABROAD[fb._plain("SSC Napoli ")], "Napoli")
        self.assertNotEqual(fb._club("Manchester City"), fb._club("Manchester United FC"))
        self.assertNotEqual(fb._club("Sheffield United FC"), fb._club("Sheffield Wednesday FC"))
        self.assertNotEqual(fb._club("Bristol City FC"), fb._club("Bristol Rovers FC"))


class ChampionsLeague(unittest.TestCase):
    def test_final_is_not_a_home_game(self):
        p = parts(key=False)
        m = oldb(p, "oldb_ucl", "Manchester City", "Sporting CP")
        m["group"]["groupName"] = "Finale"
        self.assertEqual(run(p)["CUPS"], CUPS[:2])
        m["group"]["groupName"] = "Halbfinale"      # a semi-final is an ordinary home tie
        self.assertEqual(run(p)["CUPS"], CUPS)
        p = parts()
        p["oldb_ucl"].remove(oldb(p, "oldb_ucl", "Manchester City", "Sporting CP"))
        fd(p, "fd_cl", "Manchester City FC", "Sporting Clube de Portugal")["stage"] = "FINAL"
        self.assertEqual(run(p)["CUPS"], CUPS[:2])

    def test_round_names_that_mean_the_final(self):
        for name in ("Finale", "Final", "finale ", "Endspiel", "Finale 2027", "Final (Madrid)"):
            self.assertTrue(fb._is_final(name), name)
        for name in ("Halbfinale", "Viertelfinale", "Achtelfinale", "Semi-final", "Semi-finals", "Quarter-final",
                     "1/8 Finale", "8. Spieltag", "Play-offs", "", None, 7):
            self.assertFalse(fb._is_final(name), name)

    def test_a_game_after_the_semi_finals_is_the_final_whatever_it_is_called(self):
        p = parts(key=False)
        m = oldb(p, "oldb_ucl", "Manchester City", "Sporting CP")
        m["matchDateTimeUTC"], m["group"]["groupName"] = "2027-06-05T19:00:00Z", "Endrunde"
        may = D.datetime(2027, 5, 20, 9, 0, tzinfo=core.UTC)
        self.assertEqual(run(p, may)["CUPS"], [])
        m["matchDateTimeUTC"] = "2027-05-05T19:00:00Z"       # a semi-final second leg is a home game
        self.assertEqual(run(p, D.datetime(2027, 5, 1, 9, 0, tzinfo=core.UTC))["CUPS"],
                         [["Manchester City FC", "Sporting CP", "2027-05-05", "20:00", "Champions League"]])

    def test_unknown_opponent_is_left_out(self):
        p = parts(key=False)
        oldb(p, "oldb_ucl", "Manchester City", "Sporting CP")["team2"]["teamName"] = "Sieger Play-off 3"
        out = run(p)
        self.assertEqual(out["CUPS"], CUPS[:2])
        self.assertTrue(has_note(out, "Sieger Play-off 3", "Manchester City FC", "2027-01-27"))

    def test_english_opponent_is_spelt_as_in_the_fixture_file(self):
        p = parts(key=False)
        oldb(p, "oldb_ucl", "Manchester City", "Sporting CP")["team2"]["teamName"] = "FC Arsenal"
        self.assertIn(["Manchester City FC", "Arsenal FC", "2027-01-27", "20:00", "Champions League"], run(p)["CUPS"])

    def test_feeds_disagree(self):
        p = parts()
        fd(p, "fd_cl", "Liverpool FC", "Racing Club de Lens")["utcDate"] = "2027-01-26T20:00:00Z"
        out = run(p)
        self.assertEqual(out["CUPS"], [CUPS[0], CUPS[2]])
        self.assertTrue(has_note(out, "Liverpool FC v Lens", "Nothing written"))

    def test_postponed(self):
        p = parts()
        fd(p, "fd_cl", "Liverpool FC", "Racing Club de Lens")["status"] = "POSTPONED"
        out = run(p)
        self.assertEqual(out["CUPS"], [CUPS[0], CUPS[2]])
        self.assertTrue(has_note(out, "Postponed", "Liverpool FC v Lens"))

    def test_one_feed_alone_is_enough(self):
        p = parts()
        p["oldb_ucl"].remove(oldb(p, "oldb_ucl", "FC Liverpool", "RC Lens"))
        self.assertEqual(run(p)["CUPS"], CUPS)

    def test_no_time_yet_or_too_far_ahead(self):
        p = parts(key=False)
        oldb(p, "oldb_ucl", "FC Liverpool", "RC Lens")["matchDateTimeUTC"] = "2027-01-27T00:00:00Z"
        oldb(p, "oldb_ucl", "Manchester City", "Sporting CP")["matchDateTimeUTC"] = "2027-05-04T19:00:00Z"
        self.assertEqual(run(p)["CUPS"], CUPS[:1])

    def test_summer_time(self):
        p = parts(key=False)
        oldb(p, "oldb_ucl", "Manchester City", "Sporting CP")["matchDateTimeUTC"] = "2027-04-13T19:00:00Z"
        self.assertIn(["Manchester City FC", "Sporting CP", "2027-04-13", "20:00", "Champions League"], run(p)["CUPS"])

    def test_two_home_games_on_one_day_are_both_dropped(self):
        p = parts(key=False)
        twin = copy.deepcopy(oldb(p, "oldb_ucl", "Manchester City", "Sporting CP"))
        twin["team2"]["teamName"] = "Real Madrid"
        p["oldb_ucl"].append(twin)
        out = run(p)
        self.assertEqual(out["CUPS"], CUPS[:2])
        self.assertTrue(has_note(out, "Manchester City FC v Real Madrid on 2027-01-27", "both were left out"))

    def test_one_tie_listed_on_two_days_is_dropped(self):
        # The shared layer takes the same opponent within ten days for one tie (core.same_cup),
        # so two such rows would be two cards for one game.
        p = parts(key=False)
        twin = copy.deepcopy(oldb(p, "oldb_ucl", "Manchester City", "Sporting CP"))
        twin["matchDateTimeUTC"] = "2027-02-02T20:00:00Z"            # six days after the first
        p["oldb_ucl"].append(twin)
        out = run(p)
        self.assertEqual(out["CUPS"], CUPS[:2])
        self.assertTrue(has_note(out, "Manchester City FC v Sporting CP on 2027-01-27", "both were left out"))
        self.assertTrue(has_note(out, "Manchester City FC v Sporting CP on 2027-02-02", "both were left out"))
        # Three weeks apart they are two games (a league-phase game and a knock-out tie).
        twin["matchDateTimeUTC"] = "2027-02-17T20:00:00Z"
        out = run(p)
        self.assertEqual(out["CUPS"], CUPS + [["Manchester City FC", "Sporting CP", "2027-02-17", "20:00",
                                               "Champions League"]])
        self.assertFalse(has_note(out, "both were left out"))
        for a in out["CUPS"]:
            self.assertEqual([b for b in out["CUPS"] if core.same_cup(a, b)], [a])

    def test_rows_never_look_like_one_tie_to_the_shared_layer(self):
        rows = run(parts())["CUPS"]
        for a in rows:
            self.assertEqual([b for b in rows if core.same_cup(a, b)], [a])

    def test_hand_made_tie_on_another_day_wins_and_only_the_shared_layer_says_so(self):
        # The daily check lists Man Utd v Bayern for the 19th, the feed says the 20th.
        hand = ["Manchester United FC", "Bayern Munich", "2027-01-19", "20:00", "Champions League"]
        data, state, notes = {"CUPS": [list(hand)]}, core.blank_state(), []
        out = run(parts())
        core.apply_list(data, state, SRC.id, "CUPS", out["CUPS"], NOW, notes)
        self.assertEqual(data["CUPS"], [hand] + CUPS[1:])
        self.assertEqual(len([n for n in notes if "Bayern Munich" in n]), 1)
        self.assertFalse(has_note(out, "Bayern Munich"))

    def test_moved_league_game_on_a_cup_night_is_left_out_from_the_first_run(self):
        # Man Utd's league game listed for 23 January is really on the 24th. Put their Champions
        # League home game on the 23rd: the site would move the cup tie along with the league game.
        p = parts(key=False)
        oldb(p, "oldb_ucl", "Manchester United FC", "FC Bayern München")["matchDateTimeUTC"] = "2027-01-23T20:00:00Z"
        out = run(p)
        key = "2027-01-23|Manchester United FC"
        self.assertEqual(out["MOVED"][key], ["2027-01-24", "16:30"])
        self.assertFalse(has_note(out, "cup"))                    # the shared layer writes that note, once
        data, state, notes = {"KO": {}, "MOVED": {}, "CUPS": []}, core.blank_state(), []
        for slot in [s for s in out if s != "_notes"]:            # in the order the runner applies them
            if slot in core.LIST_SLOTS:
                core.apply_list(data, state, SRC.id, slot, out[slot], NOW, notes)
            else:
                core.apply_dict(data, state, SRC.id, slot, out[slot], NOW, notes)
        self.assertIn(["Manchester United FC", "Bayern Munich", "2027-01-23", "20:00", "Champions League"], data["CUPS"])
        self.assertNotIn(key, data["MOVED"])
        self.assertEqual(len(data["MOVED"]), len(PL_MOVED) - 1)
        self.assertEqual(len([n for n in notes if key in n]), 1)

    def test_cup_rows_end_with_their_day(self):
        # A tie is listed up to and including its day and not after, and the shared layer agrees.
        tie = CUPS[0]
        on_the_day = D.datetime(2027, 1, 20, 23, 30, tzinfo=core.UTC)
        self.assertIn(tie, run(parts(), on_the_day)["CUPS"])
        self.assertTrue(core.ROW_OK["CUPS"](tie, core.uk(on_the_day).date()))
        after = D.datetime(2027, 1, 21, 0, 5, tzinfo=core.UTC)
        self.assertNotIn(tie, run(parts(), after)["CUPS"])
        self.assertTrue(core._over("CUPS", tie, after))
        data, state = {"CUPS": []}, core.blank_state()
        core.apply_list(data, state, SRC.id, "CUPS", run(parts(), on_the_day)["CUPS"], on_the_day, [])
        self.assertIn(tie, data["CUPS"])
        core.apply_list(data, state, SRC.id, "CUPS", run(parts(), after)["CUPS"], after, [])
        self.assertEqual(data["CUPS"], CUPS[1:])

    def test_played_games_are_not_listed(self):
        out = run(parts(), D.datetime(2027, 1, 21, 9, 0, tzinfo=core.UTC))
        self.assertEqual(out["CUPS"], CUPS[1:])

    def test_only_the_champions_league(self):
        self.assertEqual({r[4] for r in run(parts())["CUPS"]}, {"Champions League"})

    def test_every_club_in_the_saved_feed_has_a_name(self):
        english = {fb._club(m[t]) for m in _SAMPLE["en1"]["matches"] for t in ("team1", "team2")}
        for m in _SAMPLE["oldb_ucl"]:
            for side in ("team1", "team2"):
                name = m[side]["teamName"]
                self.assertTrue(fb._club(name) in english or fb._plain(name) in fb._ABROAD, name)


class BadReplies(unittest.TestCase):
    def bad(self, change, key=True):
        r = raw(parts(key))
        change(r)
        with self.assertRaises(core.Bad):
            SRC.parse(r, NOW)

    def test_empty_html_or_not_json(self):
        html = b"<!DOCTYPE html><html><head><title>503 Service Unavailable</title></head><body>Sorry</body></html>"
        for part in ("en1", "en2", "oldb_pl", "oldb_ucl") + FD_PARTS:
            for junk in (b"", b"   ", html, b"{\"matches\": [", None):
                self.bad(lambda r: r.__setitem__(part, junk))

    def test_absurdly_nested_reply(self):
        deep = b"[" * 200_000
        for part in ("en1", "oldb_pl", "fd_cl"):
            self.bad(lambda r: r.__setitem__(part, deep))

    def test_wrong_shape(self):
        for part in ("en1", "en2", "oldb_pl", "oldb_ucl") + FD_PARTS:
            for junk in (b"[]", b"{}", b"null", b"\"ok\"", b"{\"matches\": []}", b"{\"matches\": {}}"):
                self.bad(lambda r: r.__setitem__(part, junk))

    def test_football_data_error_message(self):
        msg = b'{"message": "The resource you are looking for is restricted.", "errorCode": 403}'
        for part in FD_PARTS:
            self.bad(lambda r: r.__setitem__(part, msg))

    def test_a_reply_is_missing(self):
        for part in ("en1", "en2", "oldb_pl", "oldb_ucl"):
            self.bad(lambda r: r.pop(part))
        with self.assertRaises(core.Bad):
            SRC.parse(b"[]", NOW)

    def test_fixture_files_swapped(self):
        def swap(r):
            r["en1"], r["en2"] = r["en2"], r["en1"]
        self.bad(swap)

    def test_too_few_games(self):
        def cut(part):
            def go(r):
                d = json.loads(r[part])
                if isinstance(d, list):
                    d = d[:5]
                else:
                    d["matches"] = d["matches"][:3]
                r[part] = json.dumps(d).encode()
            return go
        for part in ("en1", "en2", "oldb_pl", "oldb_ucl") + FD_PARTS:
            self.bad(cut(part))

    def test_most_records_odd(self):
        def spoil(r):
            d = json.loads(r["oldb_pl"])
            for m in d[::2]:
                del m["matchDateTimeUTC"]
            r["oldb_pl"] = json.dumps(d).encode()
        self.bad(spoil)

    def test_a_few_odd_records_are_skipped_quietly(self):
        p = parts()
        p["oldb_pl"][0] = {"error": "x"}
        p["oldb_pl"][1]["team1"] = None
        p["fd_elc"]["matches"][-1] = "?"
        p["en2"]["matches"][0] = {"round": "Matchday 1"}
        out = run(p)
        self.assertEqual(len(out["MOVED"]), 13)
        self.assertEqual(len(out["KO"]), 20)

    def test_another_league_or_season_in_the_reply(self):
        def every(part, field, value):
            p = parts()
            for m in (p[part] if isinstance(p[part], list) else p[part]["matches"]):
                if field == "code":
                    m["competition"]["code"] = value
                else:
                    m[field] = value
            with self.assertRaises(core.Bad, msg=(part, field)):
                run(p)
        every("oldb_pl", "leagueShortcut", "bl1")
        every("oldb_ucl", "leagueShortcut", "ucl2026")
        every("oldb_pl", "leagueSeason", 2025)
        every("fd_elc", "code", "FL1")
        every("fd_pl", "code", "ELC")

    def test_next_seasons_dates_are_never_written(self):
        # The same pairings a year on must not be mistaken for this season's games.
        p = parts()
        for m in p["fd_pl"]["matches"] + p["fd_elc"]["matches"]:
            m["utcDate"] = str(int(m["utcDate"][:4]) + 1) + m["utcDate"][4:]
        out = run(p)
        self.assertEqual(out["KO"], {})
        self.assertEqual({k: v for k, v in out["MOVED"].items() if v[0] > "2027-06-30"}, {})

    def test_team_names_all_changed(self):
        def rename(r):
            r["oldb_pl"] = (r["oldb_pl"].replace(b"Manchester United FC", b"Red Devils").replace(b"Manchester City", b"Sky Blues")
                            .replace(b"FC Liverpool", b"Reds").replace(b"Everton FC", b"Toffees"))
            self.assertNotIn(b"Everton FC", r["oldb_pl"])
        self.bad(rename, key=False)

    def test_undecided_knock_out_ties_are_not_odd(self):
        p = parts()
        blank = [m for m in p["fd_cl"]["matches"] if m["homeTeam"]["name"] is None]
        self.assertGreaterEqual(len(blank), 3)
        blank[0]["homeTeam"] = blank[0]["awayTeam"] = None
        self.assertEqual(run(p)["CUPS"], CUPS)

    def test_end_of_season_is_quiet_not_an_error(self):
        out = run(parts(), D.datetime(2027, 6, 20, 9, 0, tzinfo=core.UTC))
        self.assertEqual((out["KO"], out["MOVED"], out["CUPS"]), ({}, {}, []))
        self.assertTrue(has_note(out, "update SEASON"))


class Steady(unittest.TestCase):
    def test_same_input_same_output(self):
        a, b = run(parts()), run(parts())
        self.assertEqual(core.key(a), core.key(b))
        self.assertEqual(list(a["KO"]), sorted(a["KO"]))
        self.assertEqual(list(a["MOVED"]), sorted(a["MOVED"]))

    def test_order_of_the_feed_does_not_matter(self):
        p = parts()
        rnd = random.Random(7)
        for part in ("oldb_pl", "oldb_ucl"):
            rnd.shuffle(p[part])
        for part in ("en1", "en2") + FD_PARTS:
            rnd.shuffle(p[part]["matches"])
        self.assertEqual(core.key(run(p)), core.key(run(parts())))

    def test_parse_does_not_change_its_input(self):
        r = raw(parts())
        before = dict(r)
        SRC.parse(r, NOW)
        self.assertEqual(r, before)

    def test_notes_are_capped(self):
        p = parts()
        for m in p["fd_elc"]["matches"]:
            m["status"] = "POSTPONED"
        out = run(p)
        self.assertLessEqual(len(out["_notes"]), fb.MAX_NOTES)
        self.assertTrue(out["_notes"][-1].endswith("more football notes"))
        self.assertEqual(out["KO"], {})


class Fetching(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.real = fb.get
        fb.get = lambda url, headers=None, **kw: self.calls.append((url, dict(headers or {}))) or b"x"

    def tearDown(self):
        fb.get = self.real

    def test_no_key_four_requests(self):
        got = SRC.fetch({})
        self.assertEqual(sorted(got), ["en1", "en2", "oldb_pl", "oldb_ucl"])
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(SRC.fetch({"FOOTBALL_DATA_KEY": "  "}).keys(), got.keys())
        self.assertFalse([u for u, h in self.calls if "football-data.org" in u or "X-Auth-Token" in h])
        urls = [u for u, _ in self.calls[:4]]
        self.assertEqual(urls, [
            "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/en.1.json",
            "https://raw.githubusercontent.com/openfootball/football.json/master/2026-27/en.2.json",
            "https://api.openligadb.de/getmatchdata/pl/2026",
            "https://api.openligadb.de/getmatchdata/ucl/2026",
        ])

    def test_key_goes_only_in_the_header_and_only_to_football_data(self):
        secret = "not-a-real-key-0123456789"
        got = SRC.fetch({"FOOTBALL_DATA_KEY": secret})
        self.assertEqual(sorted(got), sorted(SRC.sample_files))
        self.assertEqual(len(self.calls), 7)
        for url, head in self.calls:
            self.assertNotIn(secret, url)
            if url.startswith("https://api.football-data.org/v4/competitions/"):
                self.assertEqual(head.get("X-Auth-Token"), secret)
            else:
                self.assertNotIn(secret, json.dumps(head))
        self.assertEqual([u for u, _ in self.calls[4:]], [
            "https://api.football-data.org/v4/competitions/PL/matches?season=2026",
            "https://api.football-data.org/v4/competitions/ELC/matches?season=2026",
            "https://api.football-data.org/v4/competitions/CL/matches?season=2026",
        ])

    def test_a_malformed_key_is_refused_before_any_request_and_never_repeated(self):
        for secret in ("abc123\ndef4567890abcdef", "two words 0123456789", "short", "k\u00e9y-0123456789abcdef",
                       "0123456789abcdef\r\nX-Other: 1"):
            with self.assertRaises(core.Bad) as caught:
                SRC.fetch({"FOOTBALL_DATA_KEY": secret})
            text = str(caught.exception)
            for piece in secret.split():
                self.assertNotIn(piece, text)
            self.assertIn("FOOTBALL_DATA_KEY", text)
        self.assertEqual(self.calls, [])
        # Spaces or a line break around a good key (a common paste slip) are simply dropped.
        SRC.fetch({"FOOTBALL_DATA_KEY": " 0123456789abcdef0123456789abcdef\n"})
        self.assertEqual([h["X-Auth-Token"] for u, h in self.calls if "football-data.org" in u],
                         ["0123456789abcdef0123456789abcdef"] * 3)

    def test_a_failed_request_stops_the_rest_and_hides_the_key(self):
        secret = "0123456789abcdef0123456789abcdef"

        def failing(url, headers=None, **kw):
            self.calls.append((url, dict(headers or {})))
            if "football-data.org" in url:
                raise IOError("HTTP 403 from api.football-data.org")
            return b"x"
        fb.get = failing
        with self.assertRaises(IOError) as caught:
            SRC.fetch({"FOOTBALL_DATA_KEY": secret})
        self.assertNotIn(secret, str(caught.exception))
        self.assertEqual(len(self.calls), 5)       # no retry, and the other two competitions are not asked

    def test_source_settings(self):
        self.assertEqual((SRC.id, SRC.label, SRC.group, SRC.needs), ("football_fixtures", "Football kick-offs", "daily", ()))


class Samples(unittest.TestCase):
    def test_samples_are_small_and_complete(self):
        got = SRC.sample()
        self.assertEqual(sorted(got), sorted(SRC.sample_files))
        for part, name in SRC.sample_files.items():
            self.assertTrue(name.startswith("football_"))
            self.assertLess(os.path.getsize(os.path.join(fb.HERE, "samples", name)), 150_000, name)
            self.assertIsInstance(got[part], bytes)

    def test_made_up_samples_say_so(self):
        for part in FD_PARTS:
            self.assertIn("NOT a real reply", _SAMPLE[part]["_note"])


if __name__ == "__main__":
    unittest.main()
