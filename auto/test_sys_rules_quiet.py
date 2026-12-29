"""Nothing new, nothing saved: data.json and auto/state.json only change when something really changed.

Every save of data.json makes each open copy of the public page reload, and every save of
state.json is a commit on the public repository. These tests run the real auto.run.main over
the real file and the saved samples at fixed times and compare the two files byte for byte.
They also check that state.json stays small, that older state files still load, and that the
updater's three memories (rows taken out by hand, hand-made rows it stood aside for, its own
replaced rows) stay in step with the daily check's edits over a week.
No network and no real clock.
"""
import datetime as D
import json
import os
import unittest

from . import core, places
from .test_sys_rules_safety import HITS, HITS_FEED, MILK, RealCase, real_sources
from .test_sys_safety_sequences import Feed, at

NO_KEY = ("bods_trams", "nh_planned", "bank_holidays", "football_fixtures", "manchester_central", "warehouse_project",
          "albert_hall", "bridgewater_hall", "stockport_plaza", "parr_hall", "king_georges_hall", "sale_sharks")


def later(when, minutes):
    return (at(when) + D.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")


class Quiet(RealCase):
    def both(self):
        return self.text(), self.state_text()

    def assert_no_change(self, when, sources, group):
        before = self.both()
        self.assertEqual(self.go(when, sources, group), 0, self.out)
        self.assertIn("No change.", self.out, f"{group} run at {when}")
        self.assertEqual(self.both(), before, f"{group} run at {when} changed a file")


class SameFeedsSameFiles(Quiet):
    def test_every_timer_in_any_order_within_the_hour_saves_nothing(self):
        """SAFE-8, S5, M2. After one run of everything, no timer finds anything to save."""
        src = real_sources()
        self.assertEqual(self.go("2026-12-29T04:05", src, "daily"), 0, self.out)
        self.assertTrue(self.notes())                                # the daily sources left notes for the owner
        clock = at("2026-12-29T04:06")
        for group in ("live", "slow", "live", "daily", "slow", "all", "live", "daily", "live", "slow"):
            self.assert_no_change(clock.strftime("%Y-%m-%dT%H:%M"), src, group)
            clock += D.timedelta(minutes=5)

    def test_it_does_not_matter_which_timer_fires_first(self):
        """The same three timers in three different orders end with the same two files."""
        src = real_sources()
        ends = []
        for order in (("live", "slow", "daily"), ("daily", "slow", "live"), ("slow", "daily", "live")):
            self.setUp()
            for group in order:
                self.assertEqual(self.go("2026-12-29T04:41", src, group), 0, self.out)
            data, state = self.data(), self.state()
            for slot in ("TR", "ROADS"):                             # rows are added in the order their feeds first ran
                data[slot] = sorted(data[slot], key=core.key)
            ends.append((core.dump(data), core.dump_state(state)))
        self.assertEqual(ends[0], ends[1])
        self.assertEqual(ends[0], ends[2])

    def test_the_sources_that_need_no_key_stay_still_all_day(self):
        """Today's real setup. Later the same UK day, with the same feeds, neither file changes."""
        src = real_sources(*NO_KEY)
        self.go("2026-12-29T04:41", src, "daily")
        for minutes, group in ((8, "live"), (15, "live"), (45, "slow"), (60, "live"), (6 * 60, "live"), (17 * 60, "slow"),
                               (19 * 60, "live")):
            self.assert_no_change(later("2026-12-29T04:41", minutes), src, group)
        # A day later the windows the feeds look through have moved on a day. That may change rows once...
        self.assertEqual(self.go("2026-12-30T04:41", src, "daily"), 0, self.out)
        # ...and then it is quiet again.
        self.assert_no_change("2026-12-30T04:49", src, "live")
        self.assert_no_change("2026-12-30T05:26", src, "slow")

    def test_with_live_train_trouble_the_file_moves_once_an_hour_and_only_those_rows(self):
        """S2 and D4. Open-ended alerts roll forward on the hour; nothing else may move."""
        src = real_sources()
        self.go("2026-12-29T11:34", src, "all")
        for when in ("2026-12-29T11:49", "2026-12-29T11:59"):
            self.assert_no_change(when, src, "live")
        before = self.data()
        self.assertEqual(self.go("2026-12-29T12:04", src, "live"), 0, self.out)
        after = self.data()
        for name in before:
            if name not in ("TR", "STAMP"):
                self.assertEqual(after[name], before[name], name)
        gone = [r for r in before["TR"] if r not in after["TR"]]
        new = [r for r in after["TR"] if r not in before["TR"]]
        self.assertTrue(gone)
        self.assertEqual(sorted(r[4] for r in gone), sorted(r[4] for r in new))      # the same lines, with later hours
        for r in new:
            self.assertEqual(r[1][-2:], "00", r)                     # every moving end sits on the hour
        for when in ("2026-12-29T12:19", "2026-12-29T12:34", "2026-12-29T12:49"):
            self.assert_no_change(when, src, "live")


class Notes(Quiet):
    def feeds(self, live_note="trains: live note one"):
        return [Feed("trains", {"TR": [], "_notes": [live_note.split(": ", 1)[1]]}, group="live"),
                Feed("roads", {"ROADS": [], "_notes": ["six-a-day note"]}, group="slow"),
                Feed("venue", {"FOUND": [], "_notes": ["once-a-day note"]}, group="daily")]

    def test_a_quick_run_keeps_the_notes_of_sources_it_did_not_run(self):
        """SAFE-8 (1), M2, WF-2. A 15-minute run used to wipe the daily sources' notes, and the next daily run wrote them back."""
        self.go("2026-12-29T04:41", self.feeds(), "daily")
        self.assertEqual(self.notes(), ["roads: six-a-day note", "trains: live note one", "venue: once-a-day note"])
        self.assert_no_change("2026-12-29T04:49", self.feeds(), "live")
        self.assert_no_change("2026-12-29T05:26", self.feeds(), "slow")
        # A source that ran has its notes replaced, the others keep theirs.
        self.go("2026-12-29T05:34", self.feeds("trains: live note two"), "live")
        self.assertEqual(self.notes(), ["roads: six-a-day note", "trains: live note two", "venue: once-a-day note"])

    def test_notes_of_a_source_that_no_longer_exists_are_dropped(self):
        self.go("2026-12-29T04:41", self.feeds(), "daily")
        self.go("2026-12-29T04:49", self.feeds()[:2], "live")
        self.assertEqual(self.notes(), ["roads: six-a-day note", "trains: live note one"])

    def test_the_daily_notes_are_still_there_after_a_real_15_minute_run(self):
        src = real_sources() + self.feeds()[2:]
        self.go("2026-12-29T04:41", src, "daily")
        daily_ids = {s.id for s in src if s.group == "daily"}
        kept = [n for n in self.notes() if n.split(":")[0] in daily_ids]
        self.assertIn("venue: once-a-day note", kept)
        self.go("2026-12-29T05:04", src, "live")                     # the hour has turned, so this run does save
        self.assertEqual([n for n in self.notes() if n.split(":")[0] in daily_ids], kept)


class RowsKeepTheirPlace(Quiet):
    LIVE = ["M60 clockwise closed J12 to J13 after a collision", 53.47, -2.36, 4, "2026-12-29", "2026-12-30"]
    PLANNED = ["M65 eastbound closed J7 to J8 overnight Mon 4 Jan, 9pm to 5am", 53.774, -2.361, 6, "2027-01-04", "2027-01-05"]

    def test_road_rows_do_not_swap_places_when_two_feeds_take_turns(self):
        """SAFE-8 (2) and S5. Live closures run every 15 minutes, planned ones six times a day."""
        src = [Feed("nh_live", {"ROADS": [self.LIVE]}, group="live"), Feed("nh_planned", {"ROADS": [self.PLANNED]}, group="slow")]
        self.go("2026-12-29T09:26", src, "slow")
        first = [r[0] for r in self.data()["ROADS"]]
        self.assertEqual(first[0][:14], "M57 junction 1")            # the hand-made row stays where it was
        for when, group in (("2026-12-29T09:34", "live"), ("2026-12-29T09:49", "live"), ("2026-12-29T13:26", "slow"),
                            ("2026-12-29T13:34", "live")):
            self.assert_no_change(when, src, group)

    def test_one_feed_missing_a_turn_does_not_reorder_the_train_rows(self):
        """S5, wider form: a tram feed that times out once, then comes back."""
        train = ["2026-12-29 10:00", "2026-12-29 15:00", "alt", 0.2, "Trains: No trains at Altrincham"]
        tram = ["2026-12-29 10:00", "2026-12-29 15:00", "bury", 0.2, "No trams to Bury"]
        trams = Feed("bods_trams", {"TR": [tram]})
        src = [Feed("rail_incidents", {"TR": [train]}), trams]
        self.go("2026-12-29T10:04", src)
        text = self.text()
        trams.rows = IOError("bods took too long to answer")
        self.go("2026-12-29T10:19", src)
        self.assertEqual(self.text(), text)                          # only state.json says the feed failed
        trams.rows = {"TR": [tram]}
        self.go("2026-12-29T10:34", src)
        self.assertEqual(self.text(), text)

    def test_a_row_that_stays_keeps_its_place_when_its_neighbour_changes(self):
        a = ["2026-12-29 10:00", "2026-12-29 15:00", "alt", 0.2, "Trains: No trains at Altrincham"]
        b = ["2026-12-29 10:00", "2026-12-29 15:00", "roch", 0.2, "Trains: No trains at Rochdale"]
        feed = Feed("rail_incidents", {"TR": [a, b]})
        self.go("2026-12-29T10:04", [feed])
        hand = len(self.data()["TR"]) - 2
        a2 = a[:1] + ["2026-12-29 16:00"] + a[2:]
        feed.rows = {"TR": [a2, b]}
        self.go("2026-12-29T10:19", [feed])
        self.assertEqual(self.data()["TR"][hand:], [b, a2])          # b did not move; the changed row is the new one


class StateStaysSmall(Quiet):
    def alert(self, on=lambda now: True):
        row = ["2026-12-29 10:10", "", "alt", 0.2, "Trains: All lines blocked at Altrincham"]
        return [Feed("rail_incidents", lambda now: {"TR": [row[:1] + [places.rolling_end(now)] + row[2:]] if on(now) else []})]

    def test_three_days_of_a_rolling_alert_do_not_pile_up_in_state_json(self):
        src = self.alert()
        clock, sizes = at("2026-12-29T10:19"), []
        for i in range(3 * 48):                                      # a run every half hour for three days
            self.assertEqual(self.go(clock.strftime("%Y-%m-%dT%H:%M"), src, "live"), 0, self.out)
            if i % 48 == 47:
                sizes.append(len(self.state_text()))
            clock += D.timedelta(minutes=30)
        entry = self.state()["sources"]["rail_incidents"]
        self.assertEqual(len(entry["rows"]["TR"]), 1)
        self.assertLessEqual(len(entry["old"]["TR"]), 50)
        self.assertLess(sizes[-1], 12_000)
        self.assertLess(sizes[2] - sizes[1], 500)                    # day three holds two or three rows more than day two, not 24
        self.assertGreater(sizes[1] - sizes[0], 2000)                # (day two did grow: the memory covers 48 hours)

    def test_after_an_alert_ends_the_memory_of_its_old_rows_is_dropped_in_one_go(self):
        """Found while testing SAFE-8: old rows were forgotten one by one, 48 hours later, each one a save
        of state.json with nothing new in it."""
        over = at("2026-12-29T13:10")
        src = self.alert(lambda now: now < over)
        clock, saves = at("2026-12-29T10:19"), []
        while clock < at("2027-01-01T12:00"):
            before = self.both() if saves or clock > at("2026-12-29T10:19") else ("", "")
            self.go(clock.strftime("%Y-%m-%dT%H:%M"), src, "live")
            after = self.both()
            if clock > over + D.timedelta(minutes=15) and after != before:
                self.assertEqual(after[0], before[0])                # data.json itself never moves again
                saves.append(clock.strftime("%d %H:%M"))
            # Every 15 minutes while the alert is on and just after, then once an hour for three days.
            clock += D.timedelta(minutes=15 if clock < at("2026-12-29T15:00") else 60)
        self.assertLessEqual(len(saves), 1, saves)
        self.assertNotIn("old", self.state()["sources"]["rail_incidents"])

    def test_a_blank_week_leaves_a_blank_state(self):
        """Feeds with nothing to say leave nothing behind but their health."""
        src = [Feed("trains", {"TR": []}), Feed("football", {"KO": {}, "MOVED": {}, "CUPS": []}, group="daily")]
        self.go("2026-12-29T04:41", src)
        first = self.state_text()
        self.assertEqual(json.loads(first)["sources"]["trains"], {"health": "ok", "hidden": {}, "rows": {"TR": []}})
        for day in range(30, 32):
            self.assert_no_change(f"2026-12-{day}T04:41", src, "daily")


class OlderStateFiles(Quiet):
    SHOW = ["Elbow, Made-up Hall", "deansgate", "2027-02-10", "23:00", 0.4, 0]

    def write_state(self, entry):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "sources": {"venue": entry}}, f)

    def test_the_first_layout_with_removals_kept_as_plain_text_still_loads(self):
        data = self.data()
        data["FOUND"] = sorted(data["FOUND"] + [self.SHOW], key=lambda e: (e[2], e[0]))
        self.write(data)
        self.write_state({"rows": {"FOUND": [self.SHOW]}, "hidden": {"FOUND": ["elbow made up hall|2027-03-01"], "TR": ["x|y"]},
                          "health": "ok"})
        src = [Feed("venue", {"FOUND": [self.SHOW], "TR": []}, group="daily")]
        self.assertEqual(self.go("2026-12-29T04:41", src), 0, self.out)
        self.assertNotIn("FAILED", self.out)
        entry = self.state()["sources"]["venue"]
        self.assertEqual((entry["health"], entry["rows"]["FOUND"], entry["hidden"]), ("ok", [self.SHOW], {}))
        self.assertIn(self.SHOW, self.data()["FOUND"])
        # The row is still known as the updater's own: when the feed drops it, it goes.
        src[0].rows = {"FOUND": [], "TR": []}
        self.go("2026-12-30T04:41", src)
        self.assertNotIn(self.SHOW, self.data()["FOUND"])

    def test_an_entry_with_only_rows_or_only_health_still_loads(self):
        for entry in ({"rows": {}}, {"health": "failing", "failing_since": "2026-12-28T04:41Z", "error": "IOError: HTTP 503 from the site"},
                      {}):
            self.write_state(entry)
            self.assertEqual(self.go("2026-12-29T04:41", [Feed("venue", {"FOUND": [self.SHOW]}, group="daily")]), 0, self.out)
            self.assertEqual(self.state()["sources"]["venue"]["health"], "ok")
            self.assertNotIn("failing_since", self.state()["sources"]["venue"])
            self.go("2026-12-29T04:49", [Feed("venue", {"FOUND": []}, group="daily")])


class AWeekWithTheDailyCheck(Quiet):
    """The three memories together: each morning the daily check edits the file, then the timers run."""

    def test_removals_corrections_and_an_older_copy_all_in_one_week(self):
        src = real_sources()
        gone_for_good = []                                           # (slot, row) taken out by hand while the feed lists it
        self.go("2026-12-29T04:41", src, "daily")
        hall = [r for r in self.owned("albert_hall", "FOUND") if r[2] >= "2027-01-12" and r != MILK][-1:]
        plaza = [r for r in self.owned("stockport_plaza", "FOUND") if r[2] >= "2027-01-12"][-1:]
        fixed = ["Hits Out of Hell (Meat Loaf tribute), Stockport Plaza"] + HITS[1:3] + ["22:20"] + HITS[4:]
        mornings = {
            "2026-12-30": dict(remove=[[MILK[0], MILK[2]]]),                                     # an automatic show
            "2026-12-31": dict(remove=[[HITS[0], HITS[2]]], add=[fixed]),                        # a hand-made show, corrected
            "2027-01-01": dict(remove=[[hall[0][0], hall[0][2]], [plaza[0][0], plaza[0][2]]],
                               add=[["Hand-made night, Parr Hall", "warr", "2027-06-01", "22:00", 0.38, 0]]),
            "2027-01-02": dict(remove=[[fixed[0], fixed[2]]]),                                   # ...and then called off
            "2027-01-03": dict(),
        }
        taken = {"2026-12-30": [MILK], "2027-01-01": [hall[0], plaza[0]], "2027-01-02": [HITS_FEED]}
        for day, changes in mornings.items():
            if day == "2027-01-03":
                older = self.text()                                  # the daily check downloads the file...
                self.go(f"{day}T02:04", src, "live")                 # ...an updater run lands...
                self.write(json.loads(older))                        # ...and the daily check saves over it
            self.daily(day, **changes)
            gone_for_good += taken.get(day, [])
            for clock, group in (("02:19", "live"), ("04:41", "daily"), ("09:26", "slow"), ("09:34", "live"), ("23:49", "live")):
                before = self.hand_made()
                self.assertEqual(self.go(f"{day}T{clock}", src, group), 0, f"{day} {clock}: {self.out}")
                self.assert_kept(before)
                found = self.data()["FOUND"]
                for row in gone_for_good:
                    self.assertFalse([r for r in found if core.same_event(r, row)], f"{day} {clock}: {row[0]} came back")
                self.assertEqual(len({core.key(r) for r in found}), len(found), "the same row twice")
                if group == "daily":                                 # every source has had its turn since the morning's edits
                    self.assert_state_matches_file()
            # Whatever the updaters own is never the same show as a hand-made row.
            state, found = self.state(), self.data()["FOUND"]
            auto = core.owned_keys(state, "FOUND")
            by_hand = [r for r in found if core.key(r) not in auto]
            for r in (r for r in found if core.key(r) in auto):
                self.assertFalse([x[0] for x in by_hand if core.same_event(x, r)], r[0])
        state = self.state()
        self.assertCountEqual(self.hidden("albert_hall", "FOUND"), [MILK, hall[0]])
        self.assertCountEqual(self.hidden("stockport_plaza", "FOUND"), [plaza[0], HITS_FEED])
        self.assertLess(len(self.state_text()), 150_000)
        self.assertIn(["Hand-made night, Parr Hall", "warr", "2027-06-01", "22:00", 0.38, 0], self.data()["FOUND"])
        self.assertFalse([n for n in state.get("notes", []) if n.startswith("all: ")])


if __name__ == "__main__":
    unittest.main()
