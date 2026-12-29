"""When are two rows the same thing? Tried on the real file with the real hand-made rows.

Too loose a rule hides a real alert behind an unrelated hand-made row. Too tight a rule shows one
problem twice. Each test names the review finding it comes from. The hand-made rows are those of
29 December 2026 (see test_sys_rules_safety.real_file); the feed rows come from the saved samples,
or are copied word for word from what National Rail's real feed said that day.
No network and no real clock.
"""
import unittest

from . import core, places
from .test_sys_rules_safety import (BAYERN, M57_SLIPS, TR_29_DEC, RealCase, Sampled, real_sources)
from .test_sys_safety_sequences import Feed


def hand(text, day=None):
    """The hand-made train row with these words (on this day, if there is one a night)."""
    return next(r for r in TR_29_DEC if r[4].startswith(text) and (day is None or r[0].startswith(day)))


STRIKE = hand("TransPennine Express strike")
NORTHERN_STOP = hand("Most Northern trains stop")
LATE_AIRPORT = hand("Late Airport to Blackpool trains changed", "2026-12-29")
LAST_TRAIN = hand("Buses replace the last Liverpool to Manchester train", "2026-12-29")
ST_PETERS = hand("No trams through St Peter's Square")
MERSEYRAIL = hand("No Merseyrail trains")
LANCASTER = hand("Buses replace Preston to Lancaster trains")

# What the saved National Rail sample gives on 29 December (auto/samples/rail_incidents.xml).
ACTION = ["2026-12-31 05:00", "2026-12-31 23:59", "vic bpool wigan roch lime pstn pcity", 0.13,
          "Trains: Industrial action will affect Northern services on Thursday 31 December"]
TUNNEL = ["2026-11-02 05:00", "2027-01-01 23:59", "pstn pcity", 0.1,
          "Tunnel repairs: buses replace trains between Ormskirk and Preston until further notice"]
BURNLEY = ["2026-12-19 05:00", "2027-01-01 23:59", "bburn burn", 0.13,
           "Line closed: buses replace trains between Blackburn and Burnley Manchester Road from Saturday 19 December to Sunday 24 January"]
WIGAN_BOLTON = ["2026-12-29 22:00", "2026-12-30 02:00", "wigan bolton", 0.15,
                "Buses replace late night Northern trains between Wigan Wallgate and Bolton from Monday 28 to Wednesday 30 December"]
# What National Rail's real feed said on 29 December 2026, word for word.
OXFORD_ROAD = ["2026-12-29 22:00", "2026-12-30 02:00", "deansgate lime", 0.15,
               "Buses replace late night Northern trains between Manchester Oxford Road and Liverpool Lime Street from Monday 28 to Wednesday 30 December"]
SHEFFIELD = ["2026-12-30 22:00", "2026-12-31 02:00", "picc", 0.15,
             "Buses replace late night Northern trains between Manchester Piccadilly / Chinley and Sheffield on Wednesday 30 December"]
LANCASTER_FEED = ["2027-01-01 05:00", "2027-01-01 09:25", "pstn pcity", 0.15,
                  "Buses replace trains between Preston and Lancaster until 09:25 on Friday 1 January"]


class TheRule(unittest.TestCase):
    """core.same_tr and core.same_road on the real pairs of rows from the review."""

    def test_the_five_pairs_that_share_only_a_station_and_a_day_are_different_troubles(self):
        """SAFE-3 and D1: each hand-made row here used to hide the feed's row beside it."""
        for a, b in ((STRIKE, ACTION), (STRIKE, TUNNEL), (NORTHERN_STOP, BURNLEY), (LATE_AIRPORT, WIGAN_BOLTON),
                     (hand("Late Airport to Blackpool trains changed", "2026-12-30"),
                      ["2026-12-30 22:00", "2026-12-31 02:00"] + WIGAN_BOLTON[2:])):
            self.assertFalse(core.same_tr(a, b), (a[4], b[4]))
            self.assertFalse(core.same_tr(b, a), (a[4], b[4]))

    def test_the_real_duplicates_are_still_one_trouble(self):
        tram = ["2026-12-31 21:00", "2027-01-01 02:00", "deansgate vic nq picc", 0.2,
                "No trams between Deansgate-Castlefield and Exchange Square/Market Street/Piccadilly Gardens"]
        late_merseyrail = ["2026-12-31 22:00", "2027-01-01 02:00", "concert lime wirral", 0.15,
                           "Buses replace late night Merseyrail trains between Liverpool Central and Hooton on Thursday nights until further notice"]
        for a, b in ((ST_PETERS, tram), (LAST_TRAIN, OXFORD_ROAD), (MERSEYRAIL, late_merseyrail), (LANCASTER, LANCASTER_FEED)):
            self.assertTrue(core.same_tr(a, b), (a[4], b[4]))
            self.assertTrue(core.same_tr(b, a), (a[4], b[4]))

    def test_trains_and_trams_are_never_the_same_trouble_and_hours_must_overlap(self):
        tram = ["2026-12-31 08:00", "2026-12-31 18:00", "picc vic", 0.2, "No trams at Piccadilly or Victoria: TransPennine Express strike"]
        self.assertFalse(core.same_tr(STRIKE, tram))
        next_day = ["2027-01-01 08:00", "2027-01-01 18:00"] + STRIKE[2:4] + ["TransPennine Express strike, second day"]
        self.assertFalse(core.same_tr(STRIKE, next_day))
        self.assertTrue(core.same_tr(STRIKE, ["2026-12-31 05:00", "2026-12-31 23:59", "picc", 0.2, "Trains: TransPennine Express strike today"]))

    def test_a_carriageway_closure_is_not_a_slip_road_closure(self):
        """SAFE-9."""
        collision = ["M57 northbound closed J1 to J2 after a collision", 53.409, -2.811, 4, "2026-12-29", "2026-12-29"]
        slips = ["M57 J1 northbound entry and southbound exit slip roads closed day and night until 31 Jan", 53.401, -2.811, 6,
                 "2026-01-01", "2027-01-31"]
        self.assertFalse(core.same_road(M57_SLIPS, collision))
        self.assertFalse(core.same_road(collision, M57_SLIPS))
        self.assertTrue(core.same_road(M57_SLIPS, slips))

    def test_a_cup_tie_is_the_same_tie_on_another_day_but_not_another_opponent(self):
        """S4."""
        self.assertTrue(core.same_cup(BAYERN, BAYERN[:2] + ["2027-01-19", "17:45", "Champions League"]))
        self.assertTrue(core.same_cup(BAYERN, ["Manchester United FC", "FC Bayern Munich", "2027-01-21", "20:00", "Champions League"]))
        self.assertFalse(core.same_cup(BAYERN, BAYERN[:2] + ["2027-02-10", "20:00", "Champions League"]))      # weeks apart
        self.assertFalse(core.same_cup(BAYERN, ["Manchester United FC", "Lens", "2027-01-27", "20:00", "Champions League"]))
        self.assertFalse(core.same_cup(BAYERN, BAYERN[:2] + ["2027-01-19", "20:00", "FA Cup"]))
        self.assertFalse(core.same_cup(BAYERN, ["Manchester City FC"] + BAYERN[1:]))
        # Same club, same day: one of them is wrong, whoever the opponent is said to be.
        self.assertTrue(core.same_cup(BAYERN, ["Manchester United FC", "Lens", "2027-01-20", "20:00", "Champions League"]))


class TrainsOnTheRealFile(RealCase):
    def in_file(self, row):
        return row in self.data()["TR"]

    def test_planned_work_from_the_saved_sample_is_kept_beside_the_unrelated_hand_made_rows(self):
        """SAFE-3 and D1 (2), end to end: four of the five rows the review named are now published."""
        before = self.hand_made()
        self.assertEqual(self.go("2026-12-29T12:00", real_sources("rail_incidents")), 0, self.out)
        for row in (TUNNEL, BURNLEY, WIGAN_BOLTON, ["2026-12-30 22:00", "2026-12-31 02:00"] + WIGAN_BOLTON[2:]):
            self.assertTrue(self.in_file(row), row[4])
        self.assert_kept(before)
        # The fifth, the Northern strike notice, is the same operator on the same evening as the hand-made
        # 'Most Northern trains stop by about 20:00', so by the rule the hand-made row stands for it.
        self.assertTrue(core.same_tr(NORTHERN_STOP, ACTION))
        self.assertFalse(self.in_file(ACTION))

    def test_the_real_duplicates_are_not_added_beside_the_hand_made_rows(self):
        feeds = real_sources("rail_incidents", "bods_trams") + [
            Feed("national_rail", {"TR": [OXFORD_ROAD, ["2026-12-30 22:00", "2026-12-31 02:00"] + OXFORD_ROAD[2:], SHEFFIELD, LANCASTER_FEED]})]
        self.go("2026-12-29T12:00", feeds)
        data = self.data()
        self.assertEqual(self.rows("TR", "Oxford Road"), [])                 # 'Buses replace the last Liverpool to Manchester train'
        self.assertEqual(self.rows("TR", "Preston and Lancaster"), [])       # 'Buses replace Preston to Lancaster trains until 13:45'
        self.assertEqual(self.rows("TR", "Deansgate-Castlefield"), [])       # 'No trams through St Peter's Square after 21:00'
        self.assertEqual(self.rows("TR", "late night Merseyrail"), [])       # 'No Merseyrail trains after about 20:30'
        self.assertIn(SHEFFIELD, data["TR"])                                 # nothing by hand is about this one
        self.assertEqual([r for r in data["TR"] if r in TR_29_DEC], TR_29_DEC)

    def test_a_live_alert_already_showing_is_not_withdrawn_when_it_grows_to_touch_a_hand_made_row(self):
        """SAFE-3 and D1 (1). The alert's end rolls forward until it reaches tonight's 23:15 hand-made row."""
        words = "Trains: All lines blocked between Liverpool Lime Street and Manchester Piccadilly"
        src = [Feed("rail_incidents", lambda now: {"TR": [["2026-12-29 20:10", places.rolling_end(now), "lime picc", 0.2, words]]})]
        seen = []
        for when in ("20:19", "21:04", "21:34", "22:04", "22:34", "23:19"):
            self.assertEqual(self.go(f"2026-12-29T{when}", src), 0, self.out)
            rows = self.rows("TR", words)
            self.assertEqual(len(rows), 1, f"{when}: the live alert left the file")
            seen.append(rows[0][1])
        self.assertEqual(seen[0], "2026-12-29 22:00")
        self.assertGreater(seen[-1], LAST_TRAIN[0])                          # it now overlaps the hand-made row
        self.assertTrue(core.same_tr(LAST_TRAIN, self.rows("TR", words)[0]))  # which the rule alone would call the same
        self.assertIn(LAST_TRAIN, self.data()["TR"])

    def test_a_cancelled_trains_line_already_showing_is_not_withdrawn_either(self):
        """The same for a line whose start moves on every hour (found while testing D1)."""
        src = real_sources("rail_boards")
        line = "Most trains from Liverpool Lime Street cancelled"
        for when, hours in (("21:04", ["2026-12-29 21:00", "2026-12-29 23:00"]), ("22:04", ["2026-12-29 22:00", "2026-12-30 00:00"]),
                            ("23:34", ["2026-12-29 23:00", "2026-12-30 01:00"])):
            self.go(f"2026-12-29T{when}", src)
            self.assertEqual([r[:2] for r in self.rows("TR", line)], [hours], when)
        self.assertTrue(core.same_tr(LAST_TRAIN, self.rows("TR", line)[0]))

    def test_weeks_of_planned_work_from_one_feed_do_not_hide_a_live_line_from_another(self):
        """S3. And a second run at the same time changes nothing: neither row pushes the other out."""
        src = real_sources("rail_incidents", "rail_boards")
        self.go("2026-12-29T12:04", src)
        board = self.rows("TR", "trains from Blackburn cancelled")
        self.assertEqual(len(board), 1)
        self.assertTrue(self.in_file(BURNLEY))
        self.assertTrue(core.same_tr(BURNLEY, board[0]))                     # same station, overlapping hours
        text, state = self.text(), self.state_text()
        self.assertEqual(self.go("2026-12-29T12:04", src), 0)
        self.assertEqual((self.text(), self.state_text()), (text, state))
        # Two short rows about one station at one time are still one trouble: the first feed's row stands.
        self.assertEqual(len(self.rows("TR", "All lines blocked between Stockport and Manchester Piccadilly")), 1)
        self.assertEqual(self.rows("TR", "trains from Manchester Piccadilly cancelled"), [])

    def test_a_hand_made_row_of_a_few_hours_does_not_hide_weeks_of_planned_work(self):
        """D1 (2). Found on the real pair: Preston to Lancaster buses on 1 January against the Ormskirk tunnel."""
        self.assertTrue(core.same_tr(LANCASTER, TUNNEL))                     # both name Preston, and the hours overlap
        self.go("2026-12-29T12:00", [Feed("rail_incidents", {"TR": [TUNNEL]})])
        self.assertTrue(self.in_file(TUNNEL))
        # The other way round the hand-made row still wins: weeks of trams to Bury off, written by hand,
        # stand for a night of the same closure from the feed.
        night = ["2027-02-01 21:00", "2027-02-02 01:00", "bury", 0.2, "No trams between Bury and Whitefield"]
        self.go("2026-12-29T12:15", [Feed("bods_trams", {"TR": [night]})])
        self.assertFalse(self.in_file(night))


class RoadsAndCupsOnTheRealFile(RealCase):
    def test_a_carriageway_closure_near_the_hand_made_slip_road_row_is_kept(self):
        """SAFE-9. The hand-made M57 junction 1 slip-road row must not block a closure of the motorway itself."""
        collision = ["M57 northbound closed J1 to J2 after a collision", 53.409, -2.811, 4, "2026-12-29", "2026-12-29"]
        src = [Feed("nh_live", {"ROADS": [collision]})] + real_sources("nh_planned")
        self.assertEqual(self.go("2026-12-29T09:26", src), 0, self.out)
        roads = self.data()["ROADS"]
        self.assertEqual(roads[0], M57_SLIPS)
        self.assertIn(collision, roads)
        # The planned-closures feed's own line for the same slip roads is still left to the hand-made row.
        self.assertEqual([r[0] for r in roads if "M57" in r[0]], [M57_SLIPS[0], collision[0]])
        self.assertGreater(len(roads), 3)

    def with_bayern_on(self, day, hm="20:00"):
        def edit(out, now):
            self.assertIn(BAYERN, out["CUPS"])                               # the saved sample lists the tie
            out["CUPS"] = [c if c != BAYERN else BAYERN[:2] + [day, hm, BAYERN[4]] for c in out["CUPS"]]
            return out
        return [Sampled(s.src, rows=edit) for s in real_sources("football_fixtures")]

    def test_a_cup_tie_listed_by_hand_on_another_day_stays_one_row_with_a_note(self):
        """S4. The feed says the 19th, the hand-made row says the 20th: two 'Major event' nights for one game."""
        for when in ("2026-12-29T04:41", "2026-12-30T04:41"):
            self.assertEqual(self.go(when, self.with_bayern_on("2027-01-19")), 0, self.out)
            self.assertEqual([c for c in self.data()["CUPS"] if c[:2] == BAYERN[:2]], [BAYERN])
            notes = [n for n in self.notes() if "Bayern Munich" in n]
            self.assertEqual(len(notes), 1, self.notes())
            self.assertIn("2027-01-20 20:00 by hand", notes[0])
            self.assertIn("the feed says 2027-01-19 20:00", notes[0])
        self.assertEqual(self.owned("football_fixtures", "CUPS"), [])

    def test_a_different_kick_off_on_the_same_day_is_noted_too(self):
        self.go("2026-12-29T04:41", self.with_bayern_on("2027-01-20", "17:45"))
        self.assertEqual([c for c in self.data()["CUPS"] if c[:2] == BAYERN[:2]], [BAYERN])
        self.assertTrue(any("the feed says 2027-01-20 17:45" in n for n in self.notes()), self.notes())

    def test_when_feed_and_hand_agree_there_is_no_note(self):
        self.go("2026-12-29T04:41", real_sources("football_fixtures"))
        self.assertEqual([n for n in self.notes() if "Bayern" in n], [])


class MovedOnACupDay(RealCase):
    KEY = "2027-03-20|Manchester City FC"
    CUP = ["Manchester City FC", "Chelsea FC", "2027-03-20", "17:15", "FA Cup"]

    def feed(self):
        return [Feed("football", {"MOVED": {self.KEY: ["2027-04-07", "20:00"], "2027-03-13|Liverpool FC": ["2027-03-14", "14:00"]}},
                     group="daily")]

    def test_a_moved_entry_for_a_club_with_a_cup_tie_that_day_is_left_out_with_a_note(self):
        """S7. The page applies MOVED to cup ties too, so this entry would move the cup tie to 7 April."""
        self.daily("2026-12-29", cups=[self.CUP])
        self.go("2026-12-29T04:41", self.feed())
        moved = self.data()["MOVED"]
        self.assertNotIn(self.KEY, moved)
        self.assertEqual(moved["2027-03-13|Liverpool FC"], ["2027-03-14", "14:00"])      # other games are still corrected
        notes = [n for n in self.notes() if self.KEY in n]
        self.assertEqual(len(notes), 1, self.notes())
        self.assertIn("cup tie", notes[0])

    def test_an_entry_written_before_the_cup_tie_was_listed_is_taken_out_again(self):
        """S7, the usual order: the league game is moved first, the cup tie is put on the freed day later."""
        self.go("2026-12-29T04:41", self.feed())
        self.assertEqual(self.data()["MOVED"][self.KEY], ["2027-04-07", "20:00"])
        self.daily("2026-12-30", cups=[self.CUP])
        self.go("2026-12-30T04:41", self.feed())
        self.assertNotIn(self.KEY, self.data()["MOVED"])
        self.assertNotIn(self.KEY, self.owned("football", "MOVED"))
        self.assertTrue(any(self.KEY in n and "cup tie" in n for n in self.notes()))
        # The cup tie is called off again: the correction comes back.
        self.daily("2026-12-31", uncup=[self.CUP[:3]])
        self.go("2026-12-31T04:41", self.feed())
        self.assertEqual(self.data()["MOVED"][self.KEY], ["2027-04-07", "20:00"])

    def test_a_hand_made_moved_entry_on_a_cup_day_is_never_touched(self):
        self.daily("2026-12-29", cups=[self.CUP], moved={self.KEY: ["2027-04-08", "19:45"]})
        self.go("2026-12-29T04:41", self.feed())
        self.assertEqual(self.data()["MOVED"][self.KEY], ["2027-04-08", "19:45"])


if __name__ == "__main__":
    unittest.main()
