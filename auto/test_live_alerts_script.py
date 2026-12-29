"""The script the cloud check uses to save its live alerts (auto/live_alerts.py)."""
import copy
import datetime as D
import json
import os
import subprocess
import sys
import tempfile
import unittest

from . import core, live_alerts as la
from . import run as runner
from .test_core import base

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UTC_NOW = D.datetime(2026, 12, 29, 15, 10)          # Tuesday 15:10 in the UK
TRAIN = ["2026-12-29 14:30", "2026-12-29 18:00", "pstn bpool", 0.2,
         "No trains between Preston and Blackpool North, signal fault, until about 18:00"]
ROAD = ["M6 northbound closed J27 to J28 after a crash, expected to reopen about 18:00", 53.62, -2.69, 6,
        "2026-12-29", "2026-12-29"]
TAG = " (checked Tue 15:10)"


def real_file():
    path = os.path.join(ROOT, "data.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


class Case(unittest.TestCase):
    def go(self, live, trains=(), roads=(), utc=UTC_NOW, changes=None):
        """One run on copies. Returns (new file as dict or None, printed lines, commit message)."""
        changes = {"trains": list(trains), "roads": list(roads)} if changes is None else changes
        text, lines, msg = la.build(copy.deepcopy(live), copy.deepcopy(changes), utc)
        return (json.loads(text) if text else None), lines, msg

    def refused(self, live, trains=(), roads=(), utc=UTC_NOW, changes=None):
        with self.assertRaises(la.Stop) as c:
            self.go(live, trains, roads, utc, changes)
        return str(c.exception)


class Lifecycle(Case):
    def test_nothing_before_and_nothing_now_is_no_change(self):
        new, lines, msg = self.go(base())
        self.assertIsNone(new)
        self.assertTrue(lines[-1].startswith("NO CHANGE"))
        self.assertIn("0 train alerts, 0 road alerts", lines[-1])

    def test_added_renewed_and_removed(self):
        live = base()
        one, lines, msg = self.go(live, [TRAIN], [ROAD])
        self.assertEqual(one["TR"], live["TR"] + [TRAIN[:4] + [TRAIN[4] + TAG]])
        self.assertEqual(one["ROADS"], live["ROADS"] + [[ROAD[0] + TAG] + ROAD[1:]])
        self.assertEqual(one["STAMP"], "2026-12-29T15:10Z")
        self.assertEqual(msg, "Live check: 1 train alert, 1 road alert")
        for k in live:
            if k not in ("TR", "ROADS", "STAMP"):
                self.assertEqual(one[k], live[k], k)
        # three hours on: the road is open again, the trains are still off
        later = UTC_NOW + D.timedelta(hours=3)
        train2 = ["2026-12-29 14:30", "2026-12-29 21:40", "pstn bpool", 0.2, "No trains between Preston and Blackpool North, signal fault"]
        two, lines, msg = self.go(one, [train2], [], later)
        self.assertEqual(two["TR"], live["TR"] + [train2[:4] + [train2[4] + " (checked Tue 18:10)"]])
        self.assertEqual(two["ROADS"], live["ROADS"])
        self.assertEqual(msg, "Live check: 1 train alert, 0 road alerts")
        # and then nothing is confirmed: everything of ours goes, the file is as it was but for the stamp
        three, _, _ = self.go(two, utc=later + D.timedelta(hours=3))
        self.assertEqual({k: v for k, v in three.items() if k != "STAMP"}, {k: v for k, v in live.items() if k != "STAMP"})

    def test_the_same_alerts_in_the_same_minute_change_nothing(self):
        one, _, _ = self.go(base(), [TRAIN], [ROAD])
        again, lines, _ = self.go(one, [TRAIN], [ROAD])
        self.assertIsNone(again)
        self.assertIn("1 train alert, 1 road alert", lines[-1])

    def test_the_stamp_always_moves_on(self):
        live = base()
        for old, new in (("2026-12-29T15:10Z", "2026-12-29T15:11Z"), ("2026-12-29T15:30Z", "2026-12-29T15:31Z"),
                         ("2026-12-31T23:59Z", "2027-01-01T00:00Z"), ("odd", "2026-12-29T15:10Z"),
                         ("9999-12-31T23:59Z", "2026-12-29T15:10Z")):
            live["STAMP"] = old
            self.assertEqual(self.go(live, [TRAIN])[0]["STAMP"], new, old)

    def test_only_rows_with_the_ending_are_ours(self):
        live = base()
        others = [
            ["2026-12-29 11:00", "2026-12-29 23:00", "picc", 0.1, "Trains (checked Tue 11:10) are late"],
            ["2026-12-29 11:00", "2026-12-29 23:00", "picc", 0.1, "No trains (checked Tue 11:10)."],
            ["2026-12-29 11:00", "2026-12-29 23:00", "picc", 0.1, "No trains (checked tue 11:10)"],
            ["2026-12-29 11:00", "2026-12-29 23:00", "picc", 0.1, "No trains (checked Tue 24:10)"],
            ["2026-12-29 11:00", "2026-12-29 23:00", "picc", 0.1, "No trains (checked Tue 11:10)\n"],
            "not a row", None, 7, [], ["short"],
        ]
        mine = ["2026-12-29 11:00", "2026-12-29 23:00", "picc", 0.1, "No trains at all (checked Tue 11:10)"]
        live["TR"] += others[:3] + [mine] + others[3:]
        live["ROADS"] += [["M6 closed (checked Tue 11:10)", 53.6, -2.7, 4, "2026-12-29", "2026-12-29"], None, "x"]
        live["FOUND"][0][0] += " (checked Tue 11:10)"
        new, _, _ = self.go(live)
        self.assertEqual(new["TR"], base()["TR"] + others)
        self.assertEqual(new["ROADS"], base()["ROADS"] + [None, "x"])
        self.assertEqual(new["FOUND"], live["FOUND"])

    def test_the_real_file_comes_out_byte_for_byte_but_for_our_rows(self):
        text = real_file()
        if text is None:
            self.skipTest("no data.json here")
        live = json.loads(text)
        utc = D.datetime.now(D.timezone.utc).replace(second=0, microsecond=0, tzinfo=None)
        now = la.uk_now(utc)
        train = [f"{now:%Y-%m-%d %H:%M}", f"{now + D.timedelta(hours=3):%Y-%m-%d %H:%M}", "burn", 0.1,
                 "No trains between Burnley Manchester Road and Todmorden, a tree on the line"]
        new_text, _, _ = la.build(copy.deepcopy(live), {"trains": [train], "roads": []}, utc)
        tagged = train[:4] + [train[4] + f" (checked {la.DAYS[now.weekday()]} {now:%H:%M})"]
        expect = copy.deepcopy(live)
        expect["TR"] = [r for r in live["TR"] if not la.is_mine(r, 4)] + [tagged]
        expect["ROADS"] = [r for r in live["ROADS"] if not la.is_mine(r, 0)]
        expect["STAMP"] = json.loads(new_text)["STAMP"]
        self.assertEqual(new_text, core.dump(expect))
        self.assertEqual(core.dump(live), text.strip())          # and the layout is the one the other writers use


class Refusals(Case):
    def test_shape_of_the_changes(self):
        for changes in ([], {}, {"trains": []}, {"trains": [], "roads": [], "note": "x"}, {"trains": {}, "roads": []}):
            self.assertIn("changes.json must be", self.refused(base(), changes=changes))
        for live in ({}, {"TR": [], "ROADS": []}, {"TR": {}, "ROADS": [], "STAMP": "x"}, []):
            self.assertIn("live.json", self.refused(live))

    def train(self, **kw):
        row = list(TRAIN)
        for k, v in kw.items():
            row[{"start": 0, "end": 1, "areas": 2, "weight": 3, "text": 4}[k]] = v
        return row

    def test_train_alerts_and_the_reason_given(self):
        for row, word in (
            (self.train(end="2026-12-29 15:10"), "already over"),
            (self.train(end="2026-12-29 14:00"), "end must be after start"),
            (self.train(end="2026-12-30 15:11"), "24 hours from now"),
            (self.train(start="2026-12-28 15:09"), "24 hours ago"),
            (self.train(start="2026-12-29 16:11"), "not begun"),
            (self.train(start="2026-12-29 1410"), "must look like"),
            (self.train(start="2026-12-2\uff19 14:30"), "must look like"),
            (self.train(end="2026-02-30 18:00"), "must look like"),
            (self.train(areas="pstn mars"), "areas"), (self.train(areas=""), "areas"), (self.train(areas="pstn  bpool"), "areas"),
            (self.train(areas="pstn pstn"), "areas"), (self.train(areas="picc vic deansgate wyth stock bolton wigan warr alt"), "areas"),
            (self.train(areas=["pstn"]), "areas"),
            (self.train(weight=0.31), "weight"), (self.train(weight=0.04), "weight"), (self.train(weight=True), "weight"),
            (self.train(weight="0.2"), "weight"), (self.train(weight=float("nan")), "weight"),
            (self.train(text="No trains"), "12 to 110"), (self.train(text="No trains " + "x" * 101), "12 to 110"),
            (self.train(text="Line blocked at Preston until 18:00"), "must have the word"),
            (self.train(text="No trains or trams between Bury and Victoria"), "trams"),
            (self.train(text="No trains at Preston (checked Tue 15:10)"), "(checked"),
            (self.train(text="No trains at Preston, see www.example.com"), "web address"),
            (self.train(text="No trains at Preston <b>now</b>"), "plain line"),
            (self.train(text="No trains\nat Preston today"), "plain line"),
            (self.train(text="No trains\u200bat Preston today"), "plain line"),
            (self.train(text="No trains  at Preston today"), "plain line"),
            (self.train(text=None), "12 to 110"),
            (TRAIN[:4], "must be [start"), ("x", "must be [start"), (None, "must be [start"),
        ):
            self.assertIn(word, self.refused(base(), [row]), row)
        self.assertIn("more than 6", self.refused(base(), [self.train(text=TRAIN[4] + " " + str(i)) for i in range(7)]))

    def test_times_that_are_allowed(self):
        for row in (self.train(start="2026-12-28 15:10"), self.train(start="2026-12-29 16:10", end="2026-12-29 20:00"),
                    self.train(end="2026-12-30 15:10"), self.train(end="2026-12-29 15:11")):
            self.assertIsNotNone(self.go(base(), [row])[0], row)
        # "all day" at the first check after midnight
        utc = D.datetime(2026, 12, 30, 0, 10)
        row = ["2026-12-30 00:10", "2026-12-30 23:59", "lime", 0.25, "No trains from Liverpool Lime Street all day, station closed"]
        self.assertIsNotNone(self.go(base(), [row], utc=utc)[0])

    def test_summer_time(self):
        utc = D.datetime(2027, 7, 6, 14, 10)                    # 15:10 in the UK
        row = ["2027-07-06 15:00", "2027-07-06 18:00", "pstn", 0.2, "No trains between Preston and Lancaster, signal fault"]
        new, _, _ = self.go(base(), [row], utc=utc)
        self.assertTrue(new["TR"][-1][4].endswith("(checked Tue 15:10)"))
        self.assertEqual(new["STAMP"], "2027-07-06T14:10Z")
        for stamp, hour in (("2027-03-28 00:59", 0), ("2027-03-28 01:00", 2), ("2027-10-31 00:59", 1), ("2027-10-31 01:00", 1),
                            ("2028-02-29 12:00", 12), ("2026-12-31 23:59", 23)):
            utc = D.datetime.strptime(stamp, "%Y-%m-%d %H:%M")
            self.assertEqual(la.uk_now(utc), utc.replace(tzinfo=core.UTC).astimezone(core.UK).replace(tzinfo=None), stamp)

    def road(self, **kw):
        row = list(ROAD)
        for k, v in kw.items():
            row[{"text": 0, "lat": 1, "lng": 2, "miles": 3, "first": 4, "last": 5}[k]] = v
        return row

    def test_road_alerts_and_the_reason_given(self):
        for row, word in (
            (self.road(text="A6 closed in Preston city centre after a crash"), "one of these roads"),
            (self.road(text="M25 clockwise closed J10 to J11 after a crash"), "one of these roads"),
            (self.road(text="Motorway closed near Standish after a crash"), "one of these roads"),
            (self.road(text="M6 northbound one lane shut J27 to J28 after a crash"), "must have the word"),
            (self.road(lat=53.48, lng=-2.24), "not on the M6"),            # Manchester city centre
            (self.road(lat=51.5, lng=-0.1), "not on the M6"),
            (self.road(text="M60 clockwise closed J12 to J13 after a crash"), "not on the M60"),
            (self.road(lat="53.62"), "numbers"), (self.road(lng=None), "numbers"), (self.road(lat=float("inf")), "numbers"),
            (self.road(miles=0.5), "miles"), (self.road(miles=11), "miles"), (self.road(miles=True), "miles"),
            (self.road(first="2026-12-27"), "first day"), (self.road(last="2026-12-31"), "first day"),
            (self.road(first="2026-12-30", last="2026-12-29"), "first day"), (self.road(first="29/12/2026"), "first day"),
            (self.road(text="M6 closed (checked Tue 15:10) J27 to J28"), "(checked"),
            (ROAD[:5], "must be [message"), ({}, "must be [message"),
        ):
            self.assertIn(word, self.refused(base(), roads=[row]), row)
        four = [self.road(text=f"M6 northbound closed at J{j} after a crash, no reopening time yet", lat=53.3 + j / 100) for j in range(20, 25)]
        self.assertIn("more than 4", self.refused(base(), roads=four))

    def test_roads_that_are_allowed(self):
        for row in (self.road(first="2026-12-28"), self.road(last="2026-12-30"),
                    self.road(text="M60 anticlockwise closed J12 to J10 after a crash, no reopening time yet", lat=53.47, lng=-2.36),
                    self.road(text="A627(M) southbound closed after a crash, expected to reopen about 19:00", lat=53.57, lng=-2.15),
                    self.road(text="M602 eastbound closed J2 to J3, police incident, no reopening time yet", lat=53.486, lng=-2.3)):
            self.assertIsNotNone(self.go(base(), roads=[row])[0], row)

    def test_every_position_national_highways_gives_is_inside_the_right_box(self):
        path = os.path.join(HERE, "samples", "nh_planned.geojson")
        with open(path, encoding="utf-8") as f:
            features = json.load(f)["features"]
        seen = 0
        for feat in features:
            road = (feat.get("properties") or {}).get("road_number")
            geom = feat.get("geometry") or {}
            if road not in la.ROAD_BOX or geom.get("type") != "MultiLineString":
                continue
            s, n, w, e = la.ROAD_BOX[road]
            for line in geom["coordinates"]:
                for lng, lat in line:
                    if 53.25 <= lat <= 53.95 and -3.2 <= lng <= -1.98:
                        seen += 1
                        self.assertTrue(s <= lat <= n and w <= lng <= e, (road, lat, lng))
        self.assertGreater(seen, 1000)

    def test_one_bad_alert_stops_everything(self):
        why = self.refused(base(), [TRAIN], [self.road(miles=40)])
        self.assertIn("road alert", why)
        self.assertNotIn("train alert", why)

    def test_a_file_that_cannot_be_written_safely(self):
        live = base()
        live["X"] = float("nan")
        self.assertIn("cannot be written safely", self.refused(live, [TRAIN]))
        live = base()
        live["NOTE"] = "x" * 700_000
        self.assertIn("too big", self.refused(live, [TRAIN]))


class NotTwice(Case):
    """A train alert is counted on the site, so the same trouble must not be there twice. But a small
    planned row must never hide something bigger."""

    def setUp(self):
        self.live = base()
        self.live["TR"] = [
            ["2026-12-29 14:00", "2026-12-30 01:00", "pstn bpool wigan bolton", 0.25, "Most Northern trains from Preston stop early today"],
            ["2026-12-29 22:05", "2026-12-30 01:00", "stock picc", 0.15, "Late Piccadilly trains to Crewe and Hazel Grove cut short, buses instead"],
            ["2026-12-29 23:15", "2026-12-30 00:45", "lime", 0.12, "Buses replace the last Liverpool to Manchester train"],
            ["2026-12-29 14:00", "2026-12-29 20:00", "deansgate nq picc", 0.2, "No trams through Piccadilly Gardens"],
        ]

    def test_left_out_when_a_row_already_says_as_much(self):
        row = ["2026-12-29 14:30", "2026-12-29 18:00", "pstn bpool", 0.2, "No Northern trains between Preston and Blackpool North"]
        new, lines, _ = self.go(self.live, [row])
        self.assertIsNone(new)
        self.assertTrue(lines[0].startswith("note: train alert left out"), lines)

    def test_a_small_planned_row_does_not_hide_a_bigger_alert(self):
        for row in (
            ["2026-12-29 15:00", "2026-12-30 01:40", "picc", 0.25, "Manchester Piccadilly closed by police, no trains at all"],
            ["2026-12-29 15:00", "2026-12-29 23:59", "lime", 0.25, "No trains from Liverpool Lime Street, station closed after a fire"],
            ["2026-12-29 15:00", "2026-12-29 18:00", "pstn bpool bburn", 0.2, "No trains from Preston to Blackpool North or Blackburn"],
            ["2026-12-29 15:00", "2026-12-29 18:00", "picc deansgate", 0.2, "No trains between Piccadilly and Oxford Road, signal fault"],
        ):
            new, lines, _ = self.go(self.live, [row])
            self.assertIsNotNone(new, lines)
            self.assertEqual(new["TR"][-1][:4], row[:4])

    def test_a_row_that_has_not_begun_yet_covers_nothing_now(self):
        row = ["2026-12-29 15:00", "2026-12-29 23:30", "stock picc", 0.15, "No trains between Stockport and Piccadilly, overhead wires down"]
        self.assertIsNotNone(self.go(self.live, [row])[0])

    def test_two_wordings_of_one_trouble_in_the_same_run(self):
        a = ["2026-12-29 14:30", "2026-12-29 18:00", "burn", 0.1, "No trains between Burnley and Todmorden, tree on the line"]
        b = ["2026-12-29 14:35", "2026-12-29 18:00", "burn", 0.1, "Trains cannot run from Burnley towards Todmorden"]
        new, lines, msg = self.go(self.live, [a, b, a])
        self.assertEqual(len(new["TR"]), len(self.live["TR"]) + 1)
        self.assertEqual(msg, "Live check: 1 train alert, 0 road alerts")

    def test_roads_show_beside_planned_works_but_not_twice_from_one_run(self):
        live = base()
        live["ROADS"].append(["M6 northbound closed J27 to J28 overnight Tue 29 Dec, 9pm to 5am", 53.62, -2.69, 5, "2026-12-29", "2026-12-30"])
        again = ["M6 northbound closed between J27 and J28, serious collision", 53.622, -2.693, 6, "2026-12-29", "2026-12-29"]
        other_way = ["M6 southbound closed J28 to J27 after a second crash, no reopening time yet", 53.62, -2.69, 6, "2026-12-29", "2026-12-29"]
        new, lines, msg = self.go(live, roads=[ROAD, again, other_way])
        self.assertEqual([r[0] for r in new["ROADS"][-2:]], [ROAD[0] + TAG, other_way[0] + TAG])
        self.assertEqual(new["ROADS"][:-2], live["ROADS"])
        self.assertEqual(len([l for l in lines if l.startswith("note: road alert left out")]), 1)


class WithTheOtherWriters(Case):
    def test_the_updater_leaves_fresh_alerts_alone_and_they_pass_its_checks(self):
        before, _, _ = self.go(base(), [TRAIN], [ROAD])
        now = UTC_NOW.replace(tzinfo=core.UTC) + D.timedelta(minutes=20)
        today = core.uk(now).date()
        self.assertTrue(core.ok_tr(before["TR"][-1], today))
        self.assertTrue(core.ok_road(before["ROADS"][-1], today))
        self.assertAlmostEqual(core.live_age("TR", before["TR"][-1], now), 20 / 60)
        self.assertAlmostEqual(core.live_age("ROADS", before["ROADS"][-1], now), 20 / 60)
        data, state = copy.deepcopy(before), core.blank_state()
        runner.run(data, state, group="all", samples=True, now=now, env={}, log=lambda *_: None)
        self.assertIn(before["TR"][-1], data["TR"])
        self.assertIn(before["ROADS"][-1], data["ROADS"])
        core.check_file(before, data, core.blank_state(), state, now)
        # ...and clears them if the cloud check stops coming back
        late = now + D.timedelta(hours=8)
        runner.run(data, state, group="live", samples=True, now=late, env={}, log=lambda *_: None)
        self.assertNotIn(before["TR"][-1], data["TR"])
        self.assertNotIn(before["ROADS"][-1], data["ROADS"])

    def test_both_scripts_agree_on_what_a_live_alert_is(self):
        now = UTC_NOW.replace(tzinfo=core.UTC)
        for text in ("No trains (checked Tue 15:10)", "No trains (checked Tue 15:10)\n", "No trains (checked Tue 15:10) ",
                     "No trains (checked Tue 25:10)", "No trains (checked tue 15:10)", "No trains(checked Tue 15:10)",
                     "No trains (checked Tue 15:1\uff10)", "No trains (checked Tue 9:10)"):
            row = ["2026-12-29 14:30", "2026-12-29 18:00", "pstn", 0.2, text]
            self.assertEqual(la.is_mine(row, 4), core.live_age("TR", row, now) is not None, repr(text))
        self.assertEqual(set(la.ZONES), set(core.ZONES))
        self.assertEqual(la.MAX_BYTES, core.MAX_BYTES)


class FromTheCommandLine(unittest.TestCase):
    def run_in(self, folder):
        return subprocess.run([sys.executable, os.path.join(HERE, "live_alerts.py"), folder], capture_output=True, text=True)

    def test_files_written_and_cleared(self):
        with tempfile.TemporaryDirectory() as d:
            p = lambda n: os.path.join(d, n)
            with open(p("live.json"), "w", encoding="utf-8") as f:
                f.write(core.dump(base()))
            with open(p("changes.json"), "w", encoding="utf-8") as f:
                json.dump({"trains": [], "roads": []}, f)
            for name in ("data.json", "msg.txt"):                    # left over from an earlier try
                with open(p(name), "w") as f:
                    f.write("old")
            r = self.run_in(d)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("NO CHANGE", r.stdout)
            self.assertFalse(os.path.exists(p("data.json")) or os.path.exists(p("msg.txt")))
            now = la.uk_now(D.datetime.now(D.timezone.utc).replace(tzinfo=None))
            train = [f"{now:%Y-%m-%d %H:%M}", f"{now + D.timedelta(hours=3):%Y-%m-%d %H:%M}", "pstn", 0.2,
                     "No trains between Preston and Lancaster, signal fault"]
            with open(p("changes.json"), "w", encoding="utf-8") as f:
                json.dump({"trains": [train], "roads": []}, f)
            r = self.run_in(d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("OK live alerts now: 1 train alert, 0 road alerts", r.stdout)
            with open(p("data.json"), encoding="utf-8") as f:
                self.assertIn("(checked ", json.load(f)["TR"][-1][4])
            with open(p("msg.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "Live check: 1 train alert, 0 road alerts\n")
            with open(p("changes.json"), "w", encoding="utf-8") as f:
                f.write('{"trains": [')
            r = self.run_in(d)
            self.assertEqual(r.returncode, 1)
            self.assertIn("STOP, nothing written", r.stdout)
            self.assertNotIn("Traceback", r.stdout + r.stderr)
            self.assertFalse(os.path.exists(p("data.json")) or os.path.exists(p("msg.txt")))


if __name__ == "__main__":
    unittest.main()
