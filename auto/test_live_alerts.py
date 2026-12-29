"""Live alerts kept by the separate cloud check (rows ending "(checked Tue 15:10)").

The road feeds must not stand aside for them or read their going as a row taken out by
hand, and an alert nobody has confirmed for hours must clear itself.
"""
import copy
import datetime as D
import unittest

from . import core
from . import run as runner
from .test_core import base

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)      # a Tuesday, 12:00 UK time
PLANNED = ["M6 northbound closed J27 to J28 overnight Tue 29 Dec, 9pm to 5am", 53.62, -2.69, 5, "2026-12-29", "2026-12-30"]
LIVE = ["M6 northbound closed J27 to J28 after a crash, expected to reopen about 14:00 (checked Tue 11:10)",
        53.621, -2.692, 6, "2026-12-29", "2026-12-29"]
BY_HAND = ["M6 northbound closed J27 to J28 after a crash", 53.621, -2.692, 6, "2026-12-29", "2026-12-29"]


def hours(n):
    return D.timedelta(hours=n)


class Age(unittest.TestCase):
    def test_how_old_a_live_alert_is(self):
        self.assertAlmostEqual(core.live_age("ROADS", LIVE, NOW), 50 / 60)
        self.assertAlmostEqual(core.live_age("ROADS", LIVE, NOW + hours(8)), 8 + 50 / 60)
        train = ["2026-12-29 11:00", "2026-12-29 14:40", "pstn bpool", 0.2, "No trains to Blackpool (checked Tue 11:10)"]
        self.assertAlmostEqual(core.live_age("TR", train, NOW), 50 / 60)

    def test_yesterday_and_last_week(self):
        row = ["M6 closed (checked Mon 23:50)", 53.6, -2.7, 4, "2026-12-28", "2026-12-29"]
        self.assertAlmostEqual(core.live_age("ROADS", row, NOW), 12 + 10 / 60)
        row[0] = "M6 closed (checked Wed 09:00)"            # tomorrow's name: it can only mean six days ago
        self.assertAlmostEqual(core.live_age("ROADS", row, NOW), 6 * 24 + 3)
        row[0] = "M6 closed (checked Tue 12:30)"            # later today: a week ago
        self.assertAlmostEqual(core.live_age("ROADS", row, NOW), 7 * 24 - 0.5)

    def test_two_clocks_a_few_minutes_apart(self):
        row = ["M6 closed (checked Tue 12:10)", 53.6, -2.7, 4, "2026-12-29", "2026-12-29"]
        self.assertEqual(core.live_age("ROADS", row, NOW), 0.0)

    def test_summer_time(self):
        now = D.datetime(2027, 7, 6, 14, 30, tzinfo=core.UTC)   # Tuesday 15:30 in the UK
        row = ["M6 closed (checked Tue 15:10)", 53.6, -2.7, 4, "2027-07-06", "2027-07-06"]
        self.assertAlmostEqual(core.live_age("ROADS", row, now), 20 / 60)

    def test_rows_that_are_not_live_alerts(self):
        for slot, row in (("ROADS", PLANNED), ("ROADS", BY_HAND), ("ROADS", ["M6 closed (checked Tue 25:10)", 1, 1, 1, "", ""]),
                          ("ROADS", ["M6 closed (checked Tue 11:10) until later", 1, 1, 1, "", ""]), ("ROADS", [5]), ("ROADS", None),
                          ("TR", ["2026-12-29 11:00", "2026-12-29 14:00", "picc", 0.1, "TransPennine Express strike"]),
                          ("FOUND", ["Band (checked Tue 11:10)", "picc", "2026-12-29", "22:45", 0.5, 0])):
            self.assertIsNone(core.live_age(slot, row, NOW), row)
            self.assertFalse(core.stale_live(slot, row, NOW + hours(100)), row)

    def test_road_and_train_alerts_go_stale_after_eight_hours(self):
        self.assertFalse(core.stale_live("ROADS", LIVE, NOW + hours(7)))
        self.assertTrue(core.stale_live("ROADS", LIVE, NOW + hours(8)))
        train = ["2026-12-29 11:00", "2026-12-30 07:00", "pstn bpool", 0.2, "No trains to Blackpool (checked Tue 11:10)"]
        self.assertFalse(core.stale_live("TR", train, NOW + hours(7)))
        self.assertTrue(core.stale_live("TR", train, NOW + hours(8)))

    def test_midnight_between_two_clocks(self):
        now = D.datetime(2026, 12, 29, 23, 50, tzinfo=core.UTC)          # Tuesday 23:50; the other clock says Wednesday
        row = ["M6 closed (checked Wed 00:00)", 53.6, -2.7, 4, "2026-12-29", "2026-12-30"]
        self.assertEqual(core.live_age("ROADS", row, now), 0.0)

    def test_the_night_the_clocks_go_back(self):
        row = ["M6 closed (checked Sun 01:40)", 53.6, -2.7, 4, "2027-10-31", "2027-10-31"]
        first = D.datetime(2027, 10, 31, 0, 40, tzinfo=core.UTC)         # 01:40 summer time
        self.assertAlmostEqual(core.live_age("ROADS", row, first + D.timedelta(minutes=25)), 25 / 60)   # 01:05 winter time
        self.assertAlmostEqual(core.live_age("ROADS", row, first + hours(9)), 8.0)   # read as the later 01:40: never too old

    def test_the_ending_must_be_the_very_end(self):
        self.assertIsNone(core.live_age("ROADS", ["M6 closed (checked Tue 11:10)\n", 53.6, -2.7, 4, "", ""], NOW))
        self.assertIsNone(core.live_age("ROADS", ["M6 closed (checked Tue 11:\uff11\uff10)", 53.6, -2.7, 4, "", ""], NOW))

    def test_the_ending_is_not_one_of_the_words_that_name_the_trouble(self):
        live = ["2026-12-29 11:00", "2026-12-29 14:40", "pstn", 0.2, "No trains between Preston and Blackpool North (checked Tue 11:10)"]
        other = ["2026-12-29 11:00", "2026-12-29 14:40", "pstn", 0.2, "Trains: tickets checked on board Lancaster services until Tue 5 Jan"]
        self.assertFalse(core.same_tr(live, other))
        self.assertNotIn("checked", core._tr_words(live[4]))
        self.assertNotIn("tue", core._tr_words(live[4]))


class Feeds(unittest.TestCase):
    def setUp(self):
        self.before = base()
        self.data = copy.deepcopy(self.before)
        self.state = core.blank_state()
        self.notes = []

    def feed(self, rows, now=NOW):
        return core.apply_list(self.data, self.state, "nh", "ROADS", rows, now, self.notes)

    def test_a_feed_row_is_not_pushed_out_by_a_live_alert(self):
        self.feed([PLANNED])
        self.data["ROADS"].append(LIVE)                          # the cloud check adds its alert on the same stretch
        self.assertTrue(core.same_road(LIVE, PLANNED))
        self.assertEqual(self.feed([PLANNED]), (0, 0))
        self.assertIn(PLANNED, self.data["ROADS"])
        self.assertIn(LIVE, self.data["ROADS"])
        self.assertNotIn("shadow", self.state["sources"]["nh"])

    def test_a_new_feed_row_arrives_while_a_live_alert_is_there_and_stays_when_it_goes(self):
        self.data["ROADS"].append(LIVE)
        self.assertEqual(self.feed([PLANNED]), (1, 0))
        self.data["ROADS"].remove(LIVE)                          # the crash is cleared, the cloud check removes its row
        self.assertEqual(self.feed([PLANNED], NOW + hours(3)), (0, 0))
        self.assertIn(PLANNED, self.data["ROADS"])
        self.assertEqual(self.state["sources"]["nh"]["hidden"], {})
        self.assertEqual([n for n in self.notes if "removed by hand" in n], [])

    def test_the_live_alert_is_rewritten_every_few_hours_without_upsetting_the_feed(self):
        self.data["ROADS"].append(LIVE)
        self.feed([PLANNED])
        for h, mark in ((3, "14:10"), (6, "17:10")):
            self.data["ROADS"] = [r for r in self.data["ROADS"] if core.live_age("ROADS", r, NOW) is None]
            self.data["ROADS"].append([LIVE[0].replace("11:10", mark)] + LIVE[1:])
            self.assertEqual(self.feed([PLANNED], NOW + hours(h)), (0, 0))
            self.assertIn(PLANNED, self.data["ROADS"])
        self.assertEqual(len(self.data["ROADS"]), 3)

    def test_the_feed_never_changes_or_owns_a_live_alert(self):
        self.data["ROADS"].append(LIVE)
        self.feed([PLANNED])
        self.feed([])
        self.assertIn(LIVE, self.data["ROADS"])
        self.assertNotIn(PLANNED, self.data["ROADS"])
        self.assertEqual(self.state["sources"]["nh"]["rows"]["ROADS"], [])

    def test_a_row_written_by_a_person_still_wins(self):
        self.data["ROADS"].append(BY_HAND)
        self.assertEqual(self.feed([PLANNED]), (0, 0))
        self.assertNotIn(PLANNED, self.data["ROADS"])
        self.assertEqual(self.state["sources"]["nh"]["shadow"]["ROADS"], [{"row": PLANNED, "twin": BY_HAND}])

    def test_train_alerts_are_left_as_they_were(self):
        # A live train alert still stands in for a feed's row about the same trouble, so it is never counted twice.
        live = ["2026-12-29 11:00", "2026-12-29 14:40", "pstn bpool", 0.2, "No trains between Preston and Blackpool North (checked Tue 11:10)"]
        feed = ["2026-12-29 11:05", "2026-12-29 14:00", "pstn bpool", 0.2, "Trains: disruption between Preston and Blackpool North"]
        self.data["TR"].append(live)
        self.assertEqual(core.apply_list(self.data, self.state, "rail", "TR", [feed], NOW, self.notes), (0, 0))
        self.assertNotIn(feed, self.data["TR"])
        self.data["TR"].remove(live)
        self.assertEqual(core.apply_list(self.data, self.state, "rail", "TR", [feed], NOW, self.notes), (1, 0))
        self.assertEqual(self.state["sources"]["rail"]["hidden"], {})

    def test_a_shadow_left_by_the_older_scripts_does_not_hide_the_feed_row(self):
        # Written by the scripts before they knew live alerts: the feed's row stood aside for a live alert.
        self.data["ROADS"].append(LIVE)
        st = core.src_state(self.state, "nh")
        st["shadow"] = {"ROADS": [{"row": PLANNED, "twin": LIVE}]}
        self.data["ROADS"].remove(LIVE)
        self.data["ROADS"].append([LIVE[0].replace("11:10", "14:10")] + LIVE[1:])      # the cloud check re-confirms it
        self.assertEqual(self.feed([PLANNED], NOW + hours(3)), (1, 0))
        self.assertIn(PLANNED, self.data["ROADS"])
        self.assertEqual(self.state["sources"]["nh"]["hidden"], {})


class Stale(unittest.TestCase):
    def setUp(self):
        self.before = base()
        self.before["ROADS"] += [BY_HAND, LIVE]
        self.before["TR"].append(["2026-12-29 11:00", "2026-12-29 14:40", "pstn bpool", 0.2, "No trains to Blackpool (checked Tue 11:10)"])

    def run_at(self, now, only=None):
        data, state = copy.deepcopy(self.before), core.blank_state()
        lines = []
        summary, notes = runner.run(data, state, group="live", only=only, samples=True, now=now, env={}, log=lines.append)
        return data, state, summary, lines

    def test_a_fresh_alert_stays(self):
        data, state, summary, _ = self.run_at(NOW + hours(7))
        for row in self.before["ROADS"] + self.before["TR"]:
            self.assertIn(row, data["ROADS"] + data["TR"])
        self.assertEqual([s for s in summary if "live check" in s], [])
        core.check_file(self.before, data, core.blank_state(), state, NOW + hours(7))

    def test_an_alert_nobody_confirmed_again_is_cleared(self):
        now = NOW + hours(8)
        data, state, summary, lines = self.run_at(now)
        self.assertNotIn(LIVE, data["ROADS"])
        self.assertIn(BY_HAND, data["ROADS"])
        for row in self.before["TR"][:-1]:
            self.assertIn(row, data["TR"])
        self.assertNotIn(self.before["TR"][-1], data["TR"])              # the live train alert goes as well
        self.assertIn("live check: 2 old live alerts cleared", summary)
        self.assertTrue(any("live check" in line for line in lines))
        core.check_file(self.before, data, core.blank_state(), state, now)      # the save is allowed
        again, state2 = copy.deepcopy(data), copy.deepcopy(state)       # the next run has nothing left to clear
        summary2, _ = runner.run(again, state2, group="live", samples=True, now=now, env={}, log=lambda *_: None)
        self.assertEqual(again, data)
        self.assertEqual(summary2, [])

    def test_trying_one_source_by_hand_clears_nothing(self):
        data, _, _, _ = self.run_at(NOW + hours(8), only=["bank_holidays"])
        self.assertIn(LIVE, data["ROADS"])

    def test_the_file_check_still_protects_fresh_alerts_and_rows_by_hand(self):
        for gone, now in ((LIVE, NOW + hours(7)), (BY_HAND, NOW + hours(8)), (BY_HAND, NOW + hours(200))):
            after = copy.deepcopy(self.before)
            after["ROADS"].remove(gone)
            with self.assertRaises(core.Bad):
                core.check_file(self.before, after, core.blank_state(), core.blank_state(), now)

    def test_drop_stale_live_copes_with_a_broken_file(self):
        self.assertEqual(core.drop_stale_live({}, NOW), 0)
        self.assertEqual(core.drop_stale_live({"ROADS": "x"}, NOW), 0)
        odd = {"ROADS": [None, 5, [], ["M6 closed (checked Mon 01:00)"], LIVE], "TR": 7}
        self.assertEqual(core.drop_stale_live(odd, NOW), 1)
        self.assertEqual(odd, {"ROADS": [None, 5, [], LIVE], "TR": 7})


if __name__ == "__main__":
    unittest.main()
