"""Checks the safety rules: hand-made rows are never lost, bad rows never get in."""
import copy
import datetime as D
import json
import os
import unittest

from . import core

HERE = os.path.dirname(os.path.abspath(__file__))
NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)


def base():
    """A small but complete data file in the real layout."""
    found = [[f"Show {i}, Liverpool Empire", "lime", "2027-02-%02d" % (i % 27 + 1), "22:05", 0.5, 0] for i in range(110)]
    found.append(["Wigan Athletic v Barnsley", "wigan", "2027-01-16", "16:55", 0.5, 0, "Robin Park, Wigan"])
    return {
        "UPDATED": "29 December 2026", "NOTE": "A note", "STAMP": "2026-12-29T00:34Z", "CHECKED": "2026-12-27",
        "HOL0": {"2027-01-01": "New Year's Day"},
        "FOUND": sorted(found, key=lambda e: (e[2], e[0])),
        "CUPS": [], "MOVED": {}, "KO": {}, "RUN": [], "RAIN": [], "HOTELS": [], "DATES": {}, "BIG": [],
        "CURFEW": [], "EVNOTE": {}, "TERM": ["2027-01-11", "2027-03-19"], "CRUISE": [],
        "TR": [["2026-12-31 08:00", "2026-12-31 18:00", "picc vic", 0.16, "TransPennine Express strike"]],
        "ROADS": [["M57 junction 1 slip roads are closed", 53.397, -2.803, 6, "2026-09-02", "2027-01-31"]],
        "CL": [{"n": "x", "t": "y", "go": "z", "p": [53.5, -2.2], "z": "bury", "m": [], "c": {}}],
    }


class Rows(unittest.TestCase):
    def setUp(self):
        self.today = core.uk(NOW).date()

    def test_found(self):
        ok = ["Band, Co-op Live", "etihad", "2027-01-05", "22:45", 0.7, 0]
        self.assertTrue(core.ok_found(ok, self.today))
        for bad in (
            ["Band, Co-op Live", "nowhere", "2027-01-05", "22:45", 0.7, 0],
            ["Band, Co-op Live", "etihad", "2027-13-05", "22:45", 0.7, 0],
            ["Band, Co-op Live", "etihad", "2027-01-05", "24:10", 0.7, 0],
            ["Band, Co-op Live", "etihad", "2027-01-05", "22:45", 0.99, 0],
            ["Band, Co-op Live", "etihad", "2027-01-05", "22:45", 0.7, 2],
            ["<b>Band</b>", "etihad", "2027-01-05", "22:45", 0.7, 0],
            ["Band, Co-op Live", "etihad", "2025-01-05", "22:45", 0.7, 0],
            ["Band, Co-op Live", "etihad", "2027-01-05", "22:45", 0.7, 0, "x" * 81],
            ["Band, Co-op Live", "etihad", "2027-01-05", "22:45", True, 0],
        ):
            self.assertFalse(core.ok_found(bad, self.today), bad)

    def test_tr(self):
        self.assertTrue(core.ok_tr(["2026-12-29 12:00", "2026-12-29 14:00", "picc vic", 0.15, "No trains to Leeds"], self.today))
        self.assertFalse(core.ok_tr(["2026-12-29 14:00", "2026-12-29 12:00", "picc", 0.15, "No trains to Leeds"], self.today))
        self.assertFalse(core.ok_tr(["2026-12-29 12:00", "2026-12-29 14:00", "picc mars", 0.15, "No trains to Leeds"], self.today))
        self.assertFalse(core.ok_tr(["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.5, "No trains to Leeds"], self.today))
        self.assertFalse(core.ok_tr(["2026-12-29 12:00", "2026-12-29 14:00", "", 0.1, "No trains to Leeds"], self.today))

    def test_road(self):
        self.assertTrue(core.ok_road(["M62 closed eastbound at junction 12", 53.47, -2.37, 4, "2026-12-29", "2026-12-30"], self.today))
        self.assertFalse(core.ok_road(["M25 closed", 51.5, -0.1, 4, "2026-12-29", "2026-12-30"], self.today))
        self.assertFalse(core.ok_road(["M62 closed", 53.47, -2.37, 40, "2026-12-29", "2026-12-30"], self.today))

    def test_clean(self):
        self.assertEqual(core.clean("  <p>No  trains</p>\n today "), "No trains today")
        self.assertEqual(core.clean("New Year\u2019s Day"), "New Year's Day")
        self.assertLessEqual(len(core.clean("word " * 100, 60)), 60)
        self.assertEqual(core.clean("a"), "")
        self.assertNotIn("<", core.clean("5 < 6 > 2 and so on"))

    def test_same_event(self):
        a = ["Jack Whitehall, Co-op Live", "etihad", "2027-01-02", "22:15", 0.72, 0]
        self.assertTrue(core.same_event(a, ["Jack Whitehall: Bad Influence, Co-op Live", "etihad", "2027-01-02", "22:45", 0.7, 0]))
        self.assertFalse(core.same_event(a, ["Jack Whitehall, Co-op Live", "etihad", "2027-01-03", "22:15", 0.72, 0]))
        # One hall, one evening: whatever it is called, it is the same show.
        self.assertTrue(core.same_event(a, ["Elbow, Co-op Live", "etihad", "2027-01-02", "22:45", 0.7, 0]))
        self.assertFalse(core.same_event(a, ["Elbow, Co-op Live", "etihad", "2027-01-02", "17:00", 0.7, 0]))
        self.assertFalse(core.same_event(a, ["Elbow, Hope Mill Theatre", "etihad", "2027-01-02", "22:15", 0.3, 0]))
        f = ["Wigan Athletic v Barnsley", "wigan", "2027-01-16", "16:55", 0.5, 0]
        self.assertTrue(core.same_event(f, ["Wigan Athletic v Barnsley FC", "wigan", "2027-01-16", "14:25", 0.5, 0]))
        self.assertFalse(core.same_event(f, ["Wigan Warriors v Hull FC", "wigan", "2027-01-16", "16:50", 0.6, 0]))

    def test_same_road(self):
        hand = ["M57 junction 1 slip roads are closed until 31 January. Allow extra time", 53.397, -2.803, 6, "2026-09-02", "2027-01-31"]
        self.assertTrue(core.same_road(hand, ["M57 southbound exit slip at J1 closed", 53.40, -2.81, 3, "2026-12-29", "2027-01-31"]))
        self.assertFalse(core.same_road(hand, ["M62 eastbound closed J10 to J12", 53.40, -2.81, 3, "2026-12-29", "2027-01-31"]))
        self.assertFalse(core.same_road(hand, ["M57 northbound closed J4 to J5", 53.47, -2.87, 3, "2026-12-29", "2027-01-31"]))
        self.assertFalse(core.same_road(hand, ["M57 southbound exit slip at J1 closed", 53.40, -2.81, 3, "2027-02-02", "2027-02-03"]))
        # A slip-road notice and a closure of the motorway itself are different things, even at the same junction.
        self.assertFalse(core.same_road(hand, ["M57 northbound closed J1 to J2 after a collision", 53.40, -2.81, 3, "2026-12-29", "2026-12-29"]))
        self.assertTrue(core.same_road(["M57 northbound closed J1 to J2 overnight", 53.41, -2.81, 3, "2026-12-29", "2026-12-30"],
                                       ["M57 northbound closed J1 to J2 after a collision", 53.40, -2.81, 3, "2026-12-29", "2026-12-29"]))

    def test_same_tr(self):
        strike = ["2026-12-31 08:00", "2026-12-31 18:00", "picc vic", 0.16, "TransPennine Express strike"]
        works = ["2026-12-31 05:00", "2026-12-31 23:59", "vic roch", 0.13, "Trains: Industrial action will affect Northern services"]
        self.assertFalse(core.same_tr(strike, works))             # one shared station and day, nothing named in common
        same = ["2026-12-31 05:00", "2026-12-31 23:59", "picc", 0.2, "Trains: TransPennine Express will not run today"]
        self.assertTrue(core.same_tr(strike, same))               # the operator is named in both
        self.assertTrue(core.same_tr(same, strike))
        self.assertFalse(core.same_tr(strike, same[:2] + ["lime"] + same[3:]))             # no area in common
        self.assertFalse(core.same_tr(strike, ["2026-12-31 18:00", "2026-12-31 23:00"] + same[2:]))   # hours only touch
        # Trams: one network, so the hours and an area are enough. A tram row is never a train row.
        a = ["2026-12-31 21:00", "2027-01-01 01:15", "deansgate nq picc", 0.2, "No trams through St Peter's Square after 21:00"]
        b = ["2026-12-31 21:00", "2027-01-01 02:00", "deansgate vic", 0.2, "No trams between Deansgate-Castlefield and Exchange Square"]
        self.assertTrue(core.same_tr(a, b))
        self.assertFalse(core.same_tr(a, ["2026-12-31 21:00", "2027-01-01 02:00", "picc", 0.2, "No trains at Piccadilly: St Peter's Square"]))
        # The very same row is always itself, whatever it says.
        self.assertTrue(core.same_tr(strike, list(strike)))
        self.assertGreater(core.tr_minutes(works), core.tr_minutes(strike))
        self.assertEqual(core.tr_minutes(strike), 600)

    def test_same_cup(self):
        tie = ["Manchester United FC", "Bayern Munich", "2027-01-20", "20:00", "Champions League"]
        self.assertTrue(core.same_cup(tie, ["Manchester United FC", "Somebody Else", "2027-01-20", "17:45", "FA Cup"]))   # club and day
        self.assertTrue(core.same_cup(tie, ["Manchester United FC", "FC Bayern Munich", "2027-01-30", "20:00", "Champions League"]))
        self.assertFalse(core.same_cup(tie, ["Manchester United FC", "Bayern Munich", "2027-01-31", "20:00", "Champions League"]))  # 11 days
        self.assertFalse(core.same_cup(tie, ["Manchester City FC", "Bayern Munich", "2027-01-20", "20:00", "Champions League"]))
        self.assertFalse(core.same_cup(tie, ["Manchester United FC", "Bayern Munich", "not a day", "20:00", "Champions League"]))

    def test_when_a_row_is_over(self):
        over = lambda slot, row, when: core._over(slot, row, D.datetime.fromisoformat(when).replace(tzinfo=core.UTC))
        cup = ["Manchester United FC", "Bayern Munich", "2027-01-20", "20:00", "Champions League"]
        self.assertFalse(over("CUPS", cup, "2027-01-20T23:59"))
        self.assertTrue(over("CUPS", cup, "2027-01-21T00:00"))     # the day after, in step with ok_cup
        self.assertFalse(core.ok_cup(cup, D.date(2027, 1, 21)))
        show = ["Band, Co-op Live", "etihad", "2027-01-20", "22:45", 0.7, 0]
        self.assertFalse(over("FOUND", show, "2027-01-21T23:59"))  # shows keep one more day, like the daily script
        self.assertTrue(over("FOUND", show, "2027-01-22T00:00"))
        train = ["2027-01-20 12:00", "2027-01-20 14:00", "picc", 0.15, "No trains to Leeds"]
        self.assertFalse(over("TR", train, "2027-01-20T13:59"))
        self.assertTrue(over("TR", train, "2027-01-20T14:00"))
        self.assertTrue(over("TR", ["nonsense"], "2027-01-20T14:00"))

    def test_time(self):
        self.assertEqual(core.uk_stamp(D.datetime(2027, 7, 1, 12, 0, tzinfo=core.UTC)), "2027-07-01 13:00")
        self.assertEqual(core.uk_stamp(core.from_uk("2027-07-01", "13:00")), "2027-07-01 13:00")
        self.assertEqual(core.uk_stamp(core.parse_iso("2026-12-29T00:27:00.000+00:00")), "2026-12-29 00:27")
        self.assertEqual(core.uk_stamp(core.parse_iso("2027-06-01T10:00:00Z")), "2027-06-01 11:00")
        self.assertEqual(core.add_minutes("2027-01-01", "22:30", 115), ("2027-01-02", "00:25"))


class Merge(unittest.TestCase):
    def setUp(self):
        self.before = base()
        self.data = copy.deepcopy(self.before)
        self.state = core.blank_state()
        self.notes = []

    def check(self, state_before=None):
        return core.check_file(self.before, self.data, state_before or core.blank_state(), self.state, NOW)

    def test_add_then_remove(self):
        rows = [["Blackpool v Luton Town", "bpool", "2027-03-06", "16:55", 0.5, 0, "Bloomfield Road, Blackpool"]]
        self.assertEqual(core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes), (1, 0))
        self.check()
        self.assertEqual(self.data["FOUND"], sorted(self.data["FOUND"], key=lambda e: (e[2], e[0])))
        again = copy.deepcopy(self.data)
        core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes)
        self.assertEqual(again, self.data)
        self.assertEqual(core.apply_list(self.data, self.state, "s", "FOUND", [], NOW, self.notes), (0, 1))
        self.assertEqual(self.data, self.before)

    def test_hand_made_row_wins(self):
        rows = [["Wigan Athletic v Barnsley", "wigan", "2027-01-16", "14:25", 0.5, 0, "Robin Park, Wigan"]]
        core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes)
        self.assertEqual(self.data["FOUND"], self.before["FOUND"])
        self.assertTrue(any("16:55" in n and "14:25" in n for n in self.notes))

    def test_row_removed_by_hand_stays_out(self):
        rows = [["Blackpool v Luton Town", "bpool", "2027-03-06", "16:55", 0.5, 0]]
        core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes)
        self.data["FOUND"] = [r for r in self.data["FOUND"] if r[0] != "Blackpool v Luton Town"]
        core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes)
        core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes)
        self.assertEqual(self.data["FOUND"], self.before["FOUND"])
        moved = [["Blackpool v Luton Town", "bpool", "2027-03-07", "14:25", 0.5, 0]]
        core.apply_list(self.data, self.state, "s", "FOUND", moved, NOW, self.notes)
        self.assertIn(moved[0], self.data["FOUND"])

    def test_two_sources_do_not_touch_each_other(self):
        a = [["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.15, "No trains to Leeds"]]
        b = [["2026-12-29 12:00", "2026-12-29 15:00", "bury", 0.15, "No trams to Bury"]]
        core.apply_list(self.data, self.state, "a", "TR", a, NOW, self.notes)
        core.apply_list(self.data, self.state, "b", "TR", b, NOW, self.notes)
        core.apply_list(self.data, self.state, "a", "TR", [], NOW, self.notes)
        self.assertEqual(self.data["TR"], self.before["TR"] + b)
        self.check()

    def test_bad_row_stops_the_source(self):
        with self.assertRaises(core.Bad):
            core.apply_list(self.data, self.state, "s", "TR", [["2026-12-29 12:00", "2026-12-29 14:00", "mars", 0.15, "No trains"]], NOW, self.notes)
        self.assertEqual(self.data, self.before)

    def test_failed_source_keeps_rows_until_they_run_out(self):
        rows = [["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.15, "No trains to Leeds"]]
        core.apply_list(self.data, self.state, "s", "TR", rows, NOW, self.notes)
        self.assertEqual(core.keep_last_good(self.data, self.state, "s", NOW + D.timedelta(hours=1)), 0)
        self.assertIn(rows[0], self.data["TR"])
        self.assertEqual(core.keep_last_good(self.data, self.state, "s", NOW + D.timedelta(hours=3)), 1)
        self.assertEqual(self.data["TR"], self.before["TR"])

    def test_a_row_already_in_the_file_never_stops_a_save_but_a_new_bad_row_does(self):
        # Works that began 393 days ago: allowed today, too old in ten days' time, and not over until the end of January.
        road = ["M62 eastbound J20 exit slip road closed until 31 January", 53.586, -2.162, 3, "2025-12-01", "2027-01-31"]
        core.apply_list(self.data, self.state, "r", "ROADS", [road], NOW, self.notes)
        published, owned = copy.deepcopy(self.data), copy.deepcopy(self.state)
        later = NOW + D.timedelta(days=10)
        self.assertFalse(core.ok_road(road, core.uk(later).date()))
        self.assertFalse(core._over("ROADS", road, later))
        core.check_file(published, copy.deepcopy(published), owned, owned, later)       # already published: not re-tested
        # The same row arriving new on that day is refused by apply_list, and by check_file if it slipped through.
        with self.assertRaises(core.Bad):
            core.apply_list(copy.deepcopy(self.before), core.blank_state(), "r", "ROADS", [road], later, [])
        with self.assertRaises(core.Bad):
            core.check_file(self.before, published, core.blank_state(), owned, later)

    def test_missing_rows_counts_what_is_gone_but_not_what_is_over(self):
        rows = [["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.15, "No trains to Leeds"],
                ["2026-12-29 12:00", "2026-12-29 15:00", "bury", 0.15, "No trams to Bury"]]
        core.apply_list(self.data, self.state, "a", "TR", rows, NOW, self.notes)
        self.assertEqual(core.missing_rows(self.data, self.state, NOW), 0)
        self.data["TR"] = self.before["TR"]
        self.assertEqual(core.missing_rows(self.data, self.state, NOW), 2)
        self.assertEqual(core.missing_rows(self.data, self.state, NOW + D.timedelta(hours=2, minutes=30)), 1)
        self.assertEqual(core.missing_rows({}, self.state, NOW), 2)

    def test_clear_source_takes_out_its_rows_and_entries_and_nothing_else(self):
        tr = [["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.15, "No trains to Leeds"]]
        core.apply_list(self.data, self.state, "a", "TR", tr, NOW, self.notes)
        core.apply_dict(self.data, self.state, "a", "HOL0", {"2027-03-26": "Good Friday", "2027-01-01": "New Year"}, NOW, self.notes)
        core.apply_list(self.data, self.state, "b", "TR", tr, NOW, self.notes)      # b reports the same trouble
        self.assertEqual(core.clear_source(self.data, self.state, "a"), 2)
        self.assertEqual(self.data, self.before)
        self.assertEqual(self.state["sources"]["a"]["rows"], {"TR": [], "HOL0": {}})

    def test_rows_keep_their_place(self):
        a = [["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.15, "No trains to Leeds"]]
        b = [["2026-12-29 12:00", "2026-12-29 15:00", "bury", 0.15, "No trams to Bury"]]
        core.apply_list(self.data, self.state, "a", "TR", a, NOW, self.notes)
        core.apply_list(self.data, self.state, "b", "TR", b, NOW, self.notes)
        order = copy.deepcopy(self.data["TR"])
        for sid, rows in (("a", a), ("b", b), ("a", a)):
            self.assertEqual(core.apply_list(self.data, self.state, sid, "TR", rows, NOW, self.notes), (0, 0))
            self.assertEqual(self.data["TR"], order)

    def test_an_older_copy_of_our_own_row_is_replaced_not_kept_as_hand_made(self):
        old = ["2026-12-29 11:00", "2026-12-29 13:00", "picc", 0.2, "Trains: All lines blocked at Piccadilly"]
        new = old[:1] + ["2026-12-29 14:00"] + old[2:]
        core.apply_list(self.data, self.state, "a", "TR", [old], NOW, self.notes)
        core.apply_list(self.data, self.state, "a", "TR", [new], NOW, self.notes)
        self.assertEqual(self.state["sources"]["a"]["old"]["TR"], [[core.key(old), "2026-12-29T12:00Z"]])
        newer_file, newer_state = copy.deepcopy(self.data), copy.deepcopy(self.state)
        self.data["TR"] = self.before["TR"] + [old]                 # an older copy of the file is saved over the newer one
        rolled = copy.deepcopy(self.data)
        self.assertEqual(core.apply_list(self.data, self.state, "a", "TR", [new], NOW, self.notes), (1, 1))
        self.assertEqual(self.data["TR"], newer_file["TR"])
        self.assertEqual(self.state["sources"]["a"]["hidden"], {})
        core.check_file(rolled, self.data, newer_state, self.state, NOW)       # and the whole-file check agrees
        # Two days later the memory has run out: an identical row is then somebody's own.
        later = NOW + D.timedelta(hours=49)
        self.assertEqual(core.trail_keys(newer_state, "TR", NOW), {core.key(old)})
        self.assertEqual(core.trail_keys(newer_state, "TR", later), set())

    def test_an_old_state_file_with_removals_kept_as_text_is_read_without_error(self):
        self.state["sources"]["s"] = {"rows": {"FOUND": []}, "hidden": {"FOUND": ["blackpool v luton town|2027-03-06"]}}
        rows = [["Blackpool v Luton Town", "bpool", "2027-03-06", "16:55", 0.5, 0]]
        self.assertEqual(core.apply_list(self.data, self.state, "s", "FOUND", rows, NOW, self.notes), (1, 0))
        self.assertEqual(self.state["sources"]["s"]["hidden"], {})
        self.assertEqual(core.hidden_rows(self.state, "FOUND"), [])

    def test_dict_slot(self):
        want = {"2027-01-01": "Something else", "2027-03-26": "Good Friday"}
        self.assertEqual(core.apply_dict(self.data, self.state, "h", "HOL0", want, NOW, self.notes), (1, 0))
        self.assertEqual(self.data["HOL0"], {"2027-01-01": "New Year's Day", "2027-03-26": "Good Friday"})
        self.check()
        core.apply_dict(self.data, self.state, "h", "HOL0", {}, NOW, self.notes)
        self.assertEqual(self.data["HOL0"], self.before["HOL0"])

    def test_file_checks(self):
        for change in (
            lambda d: d["FOUND"].pop(0),
            lambda d: d["TR"].clear(),
            lambda d: d.pop("CL"),
            lambda d: d["CL"][0].update(n="changed"),
            lambda d: d.update(NOTE="changed"),
            lambda d: d.update(NEW=1),
            lambda d: d["HOL0"].update({"2027-01-01": "changed"}),
            lambda d: d.update(FOUND=d["FOUND"][:50]),
        ):
            self.data = copy.deepcopy(self.before)
            change(self.data)
            with self.assertRaises(core.Bad):
                self.check()

    def test_output_layout_matches_daily_script(self):
        text = core.dump(self.before)
        self.assertEqual(text, json.dumps(self.before, ensure_ascii=False, separators=(",", ":")))
        self.assertNotIn("\n", text)


class RealFile(unittest.TestCase):
    """The live data.json in this repo must always pass its own checks."""

    def test_live_file(self):
        path = os.path.join(HERE, "..", "data.json")
        if not os.path.exists(path):
            self.skipTest("no data.json here")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        state = core.blank_state()
        state_path = os.path.join(HERE, "state.json")
        if os.path.exists(state_path):
            with open(state_path, encoding="utf-8") as f:
                state = json.load(f)
        # Any fixed time will do: rows already in the file are never what stops a save.
        core.check_file(data, copy.deepcopy(data), state, state, NOW)
        core.check_file(data, copy.deepcopy(data), state, state, NOW + D.timedelta(days=400))
        for e in data["FOUND"]:
            self.assertIn(e[1], core.ZONES, e)
        for t in data["TR"]:
            self.assertLessEqual(set(t[2].split(" ")), core.ZONES, t)


if __name__ == "__main__":
    unittest.main()
