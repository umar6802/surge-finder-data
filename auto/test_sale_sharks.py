"""Checks for the Sale Sharks source. No network: the saved sample and small made-up replies only.

The saved sample (samples/sale_sharks.json) is the club's real reply of 29 December 2026:
the newest 100 men's fixtures, which is the whole 2026/27 season and most of the two before.
"""
import datetime as D
import json
import unittest

from . import core
from .src_sale_sharks import SaleSharks, MAX_ROWS, _read

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)      # a winter Tuesday
SPRING = D.datetime(2027, 3, 29, 12, 0, tzinfo=core.UTC)    # British Summer Time has started


def fx(title, kickoff, override="", status="fixture", location="CorpAcq Stadium", **acf):
    """One fixture in the club's layout. override=None leaves the field out altogether."""
    a = {"competition": 31314, "status": status, "kickoff": kickoff, "location": location,
         "home_team": 253, "away_team": 30108}
    if override is not None:
        a["kickoff_override"] = override
    a.update(acf)
    return {"id": 1, "modified": "2026-12-28T19:26:57", "title": {"rendered": title}, "acf": a}


def parse(*fixtures, now=NOW):
    return SaleSharks().parse(json.dumps(list(fixtures)).encode(), now)


def rows(*fixtures, now=NOW):
    return parse(*fixtures, now=now)["FOUND"]


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = SaleSharks()
        self.raw = self.src.sample()
        self.out = self.src.parse(self.raw, NOW)

    def test_exact_rows(self):
        # The only three home games with a confirmed kick-off on 29 December 2026.
        self.assertEqual(self.out["FOUND"], [
            ["Sale Sharks v Clermont Auvergne", "salf", "2027-01-10", "19:15", 0.58, 0],   # 17:30 kick-off
            ["Sale Sharks v Leicester Tigers", "salf", "2027-01-23", "18:00", 0.58, 0],    # 16:15
            ["Sale Sharks v Gloucester Rugby", "salf", "2027-02-12", "21:30", 0.58, 0],    # 19:45
        ])
        self.assertNotIn("_notes", self.out)

    def test_rows_pass_the_site_checks(self):
        today = core.uk(NOW).date()
        for r in self.out["FOUND"]:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, "the finish is never published")

    def test_stand_in_dates_are_left_out(self):
        # In the sample the home games of 27 March and 24 April 2027 are inside the 120 days
        # but still marked "W/O ..." (week of): Saturday 3pm is only a stand-in.
        marked = [f for f in json.loads(self.raw)
                  if f["acf"]["kickoff"][:10] in ("2027-03-27", "2027-04-24")]
        self.assertEqual(len(marked), 2)
        for f in marked:
            self.assertTrue(f["acf"]["kickoff_override"].startswith("W/O"))
            self.assertEqual(f["acf"]["location"], "CorpAcq Stadium")
        self.assertFalse([r for r in self.out["FOUND"] if r[2] in ("2027-03-27", "2027-04-24")])

    def test_same_input_same_output(self):
        self.assertEqual(core.key(self.out), core.key(self.src.parse(self.raw, NOW)))
        doc = json.loads(self.raw)
        doc.reverse()
        self.assertEqual(core.key(self.out), core.key(self.src.parse(json.dumps(doc).encode(), NOW)))

    def test_a_year_and_a_half_later_the_sample_is_stale(self):
        with self.assertRaises(core.Bad):
            self.src.parse(self.raw, D.datetime(2028, 6, 1, 12, 0, tzinfo=core.UTC))


class Times(unittest.TestCase):
    def test_winter(self):
        self.assertEqual(rows(fx("Sale Sharks v Leicester Tigers 2026/27", "2027-01-23 16:15:00")),
                         [["Sale Sharks v Leicester Tigers", "salf", "2027-01-23", "18:00", 0.58, 0]])
        # The club's other way of writing a time is UTC, which in winter is the same clock time.
        self.assertEqual(rows(fx("Sale Sharks v Leicester Tigers 2026/27", "2027-01-23T16:15:00.000Z")),
                         [["Sale Sharks v Leicester Tigers", "salf", "2027-01-23", "18:00", 0.58, 0]])

    def test_summer_time(self):
        want = [["Sale Sharks v Saracens", "salf", "2027-04-24", "16:45", 0.58, 0]]
        # A plain time is UK clock time: 3pm stays 3pm in April.
        self.assertEqual(rows(fx("Sale Sharks v Saracens 2026/27", "2027-04-24 15:00:00"), now=SPRING), want)
        # A UTC time is moved to the UK clock: 14:00 UTC is 3pm in April.
        self.assertEqual(rows(fx("Sale Sharks v Saracens 2026/27", "2027-04-24T14:00:00.000Z"), now=SPRING), want)

    def test_the_clubs_own_words_confirm_the_utc_reading(self):
        # One real record gives the kick-off both ways: "2025-05-16T18:45:00.000Z" and, in words,
        # "Friday 16th May 2025 7:45pm". So a time ending in Z is UTC, and 18:45Z in May is 7:45pm here.
        both = [f for f in json.loads(SaleSharks().sample())
                if f["acf"]["kickoff"] == "2025-05-16T18:45:00.000Z"]
        self.assertEqual(len(both), 1)
        self.assertEqual(both[0]["acf"]["kickoff_override"], "Friday 16th May 2025 7:45pm")
        got = _read(both[0])
        self.assertEqual((got["day"], got["kickoff"]), ("2025-05-16", "19:45"))

    def test_utc_time_just_before_midnight_in_summer(self):
        # 23:30 UTC on 23 April is 00:30 on the 24th in Salford: not a kick-off time, so no row,
        # and above all no row on the wrong day.
        self.assertEqual(rows(fx("Sale Sharks v Saracens 2026/27", "2027-04-23T23:30:00.000Z"), now=SPRING), [])
        # An evening game is finished the same day: 19:45 kick-off, 21:30 finish.
        self.assertEqual(rows(fx("Sale Sharks v Saracens 2026/27", "2027-04-23T18:45:00.000Z"), now=SPRING),
                         [["Sale Sharks v Saracens", "salf", "2027-04-23", "21:30", 0.58, 0]])

    def test_today_is_the_uk_day(self):
        # 23:30 UTC on 23 April is already 24 April in Salford, so a game on the 23rd is in the past.
        late = D.datetime(2027, 4, 23, 23, 30, tzinfo=core.UTC)
        got = rows(fx("Sale Sharks v Bath Rugby 2026/27", "2027-04-23 19:45:00"),
                   fx("Sale Sharks v Saracens 2026/27", "2027-04-24 15:00:00"), now=late)
        self.assertEqual(got, [["Sale Sharks v Saracens", "salf", "2027-04-24", "16:45", 0.58, 0]])


class LeftOut(unittest.TestCase):
    GOOD = fx("Sale Sharks v Leicester Tigers 2026/27", "2027-01-23 16:15:00")

    def only_good(self, *others):
        self.assertEqual([r[0] for r in rows(self.GOOD, *others)], ["Sale Sharks v Leicester Tigers"])

    def test_unconfirmed_kick_off(self):
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", "W/O 27 March 2027"))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", "TBC"))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", " "))
        # Field missing, null or not text on one fixture: cannot tell, so it is left out.
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", None))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", kickoff_override=None))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", kickoff_override=False))

    def test_away_games(self):
        self.only_good(fx("Bristol Bears v Sale Sharks 2026/27", "2027-01-30 15:00:00", location="Ashton Gate"))
        # Even if the ground were mislabelled, the away side is never listed.
        self.only_good(fx("Bristol Bears v Sale Sharks 2026/27", "2027-01-30 15:00:00"))
        self.only_good(fx("Sale Sharks Women v Bristol Bears Women 2026/27", "2027-01-30 15:00:00"))

    def test_team_numbers_must_agree_with_the_title(self):
        # Title says home, the club's own team numbers say away (or the reverse): left out.
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-01-30 15:00:00", home_team=30097, away_team=253))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-01-30 15:00:00", home_team=30097))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-01-30 15:00:00", away_team="253"))
        # Numbers missing altogether: the title and the ground are enough. As text they still count.
        for extra in ({"home_team": None, "away_team": None}, {"home_team": "253"}):
            got = rows(fx("Sale Sharks v Bath Rugby 2026/27", "2027-01-30 15:00:00", **extra))
            self.assertEqual(got, [["Sale Sharks v Bath Rugby", "salf", "2027-01-30", "16:45", 0.58, 0]], extra)

    def test_finished_or_called_off(self):
        self.only_good(fx("Sale Sharks v Exeter Chiefs 2026/27", "2027-01-02 15:00:00", status="result"))
        self.only_good(fx("Sale Sharks v Exeter Chiefs 2026/27", "2027-01-02 15:00:00", status="postponed"))
        self.only_good(fx("Sale Sharks v Exeter Chiefs 2026/27 - POSTPONED", "2027-01-02 15:00:00"))
        self.only_good(fx("Sale Sharks v Exeter Chiefs (cancelled)", "2027-01-02 15:00:00"))
        self.only_good(fx("Sale Sharks v TBC 2026/27", "2027-04-03 15:00:00"))

    def test_home_game_at_another_ground(self):
        out = parse(self.GOOD, fx("Sale Sharks v Caldy 2026/27", "2027-02-05 19:30:00", location="Heywood Road"))
        self.assertEqual([r[0] for r in out["FOUND"]], ["Sale Sharks v Leicester Tigers"])
        self.assertEqual(out["_notes"], ["home game on 2027-02-05 is listed at Heywood Road, "
                                         "not the usual ground, so it was left out"])
        self.only_good(fx("Sale Sharks v Caldy 2026/27", "2027-02-05 19:30:00", location=""))
        self.only_good(fx("Sale Sharks v Caldy 2026/27", "2027-02-05 19:30:00", location=None))
        # Earlier names of the same ground are fine.
        got = rows(fx("Sale Sharks v Caldy 2026/27", "2027-02-05 19:30:00", location="Salford Community Stadium"))
        self.assertEqual(got, [["Sale Sharks v Caldy", "salf", "2027-02-05", "21:15", 0.58, 0]])

    def test_stand_in_times(self):
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 00:00:00"))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 09:00:00"))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 22:00:00"))

    def test_outside_the_next_120_days(self):
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2026-12-28 15:00:00"))
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-04-29 15:00:00"))
        self.assertEqual(len(rows(self.GOOD, fx("Sale Sharks v Bath Rugby 2026/27", "2027-04-28 15:00:00"))), 2)
        self.assertEqual(len(rows(self.GOOD, fx("Sale Sharks v Bath Rugby 2026/27", "2026-12-29 15:00:00"))), 2)

    def test_two_home_games_on_one_day(self):
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-06 15:00:00"),
                       fx("Sale Sharks v Harlequins 2026/27", "2027-03-06 17:30:00"))
        # The same opponent at two different times is just as doubtful.
        self.only_good(fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-06 15:00:00"),
                       fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-06 17:30:00"))

    def test_same_game_listed_twice(self):
        twice = fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-06 15:00:00")
        self.assertEqual(rows(twice, twice), [["Sale Sharks v Bath Rugby", "salf", "2027-03-06", "16:45", 0.58, 0]])

    def test_odd_records_are_skipped(self):
        away = fx("Bristol Bears v Sale Sharks 2026/27", "2027-01-30 15:00:00", location="Ashton Gate")
        self.only_good(away, away, fx("Sale Sharks v Bath Rugby 2026/27", "soon"), {"id": 7}, "text")


class Tidy(unittest.TestCase):
    def test_names(self):
        got = rows(fx("Sale Sharks v Connacht Rugby &#8211; 2026/27", "2027-01-09 15:00:00"),
                   fx("Sale Sharks vs Bath Rugby 26/27", "2027-01-16 15:00:00"),
                   fx("Sale Sharks v Stade Fran&ccedil;ais Paris", "2027-01-23 15:00:00"))
        self.assertEqual([r[0] for r in got], ["Sale Sharks v Connacht Rugby", "Sale Sharks v Bath Rugby",
                                               "Sale Sharks v Stade Français Paris"])
        # Titles as the club has really written them in the saved sample, plus a few near misses.
        for title, want in (("Sale Sharks v Caldy RUFC 24/25 PRC", "Sale Sharks v Caldy RUFC"),
                            ("Sale Sharks v Newcastle Falcons  24/25 PRC", "Sale Sharks v Newcastle Falcons"),
                            ("Sale Sharks v Doncaster Knights 24/25 PRC", "Sale Sharks v Doncaster Knights"),
                            ("Sale Sharks v Doncaster Knights PRC 24/25", "Sale Sharks v Doncaster Knights"),
                            ("Sale Sharks V Bath Rugby 2026/27", "Sale Sharks v Bath Rugby"),
                            ("Sale Sharks vs. Bath Rugby (2026/27)", "Sale Sharks v Bath Rugby"),
                            ("Sale Sharks v Bath Rugby - Round 5", "Sale Sharks v Bath Rugby"),
                            ("Sale Sharks v Saint-Étienne 2026/27", "Sale Sharks v Saint-Étienne"),
                            ("Sale Sharks v <b>Bath</b> Rugby 2026/27", "Sale Sharks v Bath Rugby")):
            got = rows(fx(title, "2027-01-09 15:00:00"))
            self.assertEqual([r[0] for r in got], [want], title)
        # Nothing left for the away side: no row.
        self.assertEqual(rows(fx("Sale Sharks v 2026/27", "2027-01-09 15:00:00"), LeftOut.GOOD),
                         [["Sale Sharks v Leicester Tigers", "salf", "2027-01-23", "18:00", 0.58, 0]])

    def test_every_title_in_the_sample_reads_cleanly(self):
        for f in json.loads(SaleSharks().sample()):
            got = _read(f)
            self.assertIsNotNone(got, f["title"])
            self.assertNotRegex(got["home"] + got["away"], r"\d\d/\d\d|PRC|[<>&;]", f["title"])
            self.assertIn("Sale Sharks", (got["home"], got["away"]), f["title"])

    def test_cap(self):
        start = D.date(2027, 1, 1)
        many = [fx(f"Sale Sharks v Team {i} 2026/27", (start + D.timedelta(days=i)).isoformat() + " 15:00:00")
                for i in range(80)]
        got = rows(*many)
        self.assertEqual(len(got), MAX_ROWS)
        self.assertEqual((got[0][2], got[-1][2]), ("2027-01-01", "2027-03-01"))


class Broken(unittest.TestCase):
    def bad(self, raw, now=NOW):
        with self.assertRaises(core.Bad):
            SaleSharks().parse(raw, now)

    def test_not_the_feed(self):
        self.bad(b"")
        self.bad(b"<!DOCTYPE html><html><body><h1>403 Forbidden</h1></body></html>")
        self.bad(b"[]")
        self.bad(b"null")
        self.bad(b'{"code":"rest_invalid_param","message":"Invalid parameter(s): squad","data":{"status":400}}')
        self.bad(None)
        self.bad(b"[" * 100000 + b"]" * 100000)

    def test_mostly_unreadable(self):
        self.bad(json.dumps([LeftOut.GOOD, {"a": 1}, {"b": 2}]).encode())

    def test_confirmation_field_gone(self):
        # If no fixture carries "kickoff_override" any more, stand-in times cannot be spotted.
        self.bad(json.dumps([fx("Sale Sharks v Leicester Tigers 2026/27", "2027-01-23 16:15:00", None),
                             fx("Sale Sharks v Bath Rugby 2026/27", "2027-03-27 15:00:00", None)]).encode())

    def test_out_of_date(self):
        self.bad(json.dumps([fx("Sale Sharks v Bath Rugby 2024/25", "2025-03-27 15:00:00", status="result")]).encode())

    def test_healthy_but_nothing_soon(self):
        # Summer: last season's results only. Not an error, just no rows.
        self.assertEqual(rows(fx("Sale Sharks v Bath Rugby 2026/27", "2026-12-06 15:00:00", status="result"),
                              fx("Bath Rugby v Sale Sharks 2026/27", "2027-02-27 15:00:00", location="The Rec")), [])


if __name__ == "__main__":
    unittest.main()
