"""What a driver would see: the file stays still when nothing changed, and live alerts go away.

Every test uses the saved samples and a fixed clock. No network, no real time.
"""
import copy
import datetime as D
import json
import os
import unittest

from . import core, places, run
from .sources import SOURCES
from .src_nh_live import NhLive
from .src_rail_incidents import RailIncidents
from .src_bods_trams import BodsTrams
from .src_stockport_plaza import StockportPlaza

HERE = os.path.dirname(os.path.abspath(__file__))
M = D.timedelta(minutes=1)
NO_KEY = ("bods_trams", "nh_planned", "bank_holidays", "football_fixtures", "manchester_central",
          "warehouse_project", "albert_hall", "bridgewater_hall", "stockport_plaza", "parr_hall",
          "king_georges_hall", "sale_sharks")


def at(text):
    return D.datetime.fromisoformat(text).replace(tzinfo=core.UTC)


def blank_data():
    """An empty file with every part the updaters write to."""
    return {"FOUND": [], "TR": [], "ROADS": [], "CRUISE": [], "CUPS": [], "RUN": [], "HOL0": {}, "MOVED": {}, "KO": {}}


class Fixed:
    """A source whose 'sample' is whatever the test hands it. An exception plays a feed that is down."""

    def __init__(self, src, raw):
        self.src, self.raw = src, raw

    def __getattr__(self, name):
        return getattr(self.src, name)

    def sample(self):
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw


def run_sources(sources, data, state, now):
    """auto.run.run over just these sources, from samples, at a fixed clock."""
    old = run.SOURCES
    run.SOURCES = list(sources)
    try:
        return run.run(data, state, "all", None, True, now, env={}, log=lambda *_: None)
    finally:
        run.SOURCES = old


def live_rail_sample():
    """The rail sample with one open incident that has no end time (the other live one is taken out)."""
    with open(os.path.join(HERE, "samples", RailIncidents.sample_file), "rb") as f:
        text = f.read().decode("utf-8")
    assert "All lines blocked between Stockport and Manchester Piccadilly" in text
    return text.replace("Major disruption between Liverpool Central and Hooton expected until 13:00", "CLEARED: sample")


def blocked(data):
    return [r for r in data["TR"] if "All lines blocked" in r[4]]


class NothingChangedNothingSaved(unittest.TestCase):

    def test_same_clock_twice_gives_the_same_file(self):
        now = at("2026-12-29T11:34")
        data, state = blank_data(), core.blank_state()
        run_sources(SOURCES, data, state, now)
        again, state_again = copy.deepcopy(data), copy.deepcopy(state)
        run_sources(SOURCES, again, state_again, now)
        self.assertEqual(core.key(data), core.key(again))
        self.assertEqual(core.dump_state(state), core.dump_state(state_again))
        self.assertTrue(data["FOUND"] and data["TR"] and data["ROADS"])   # the samples really gave rows

    def test_the_keyless_sources_do_not_move_within_a_day(self):
        """Shows, planned closures and tram notices must not depend on the minute of the run."""
        sources = [s for s in SOURCES if s.id in NO_KEY]
        self.assertEqual(len(sources), len(NO_KEY))
        start = at("2026-12-29T05:04")
        data, state = blank_data(), core.blank_state()
        run_sources(sources, data, state, start)
        first = core.key(data)
        for minutes in (15, 60, 360, 18 * 60):          # up to 23:04, the same UK day
            run_sources(sources, data, state, start + minutes * M)
            self.assertEqual(core.key(data), first, f"changed after {minutes} minutes with the same feeds")

    def test_within_the_hour_nothing_moves_even_with_live_rail_trouble(self):
        """Live rows roll forward on the hour only: the :04, :19, :34 and :49 runs give the same file."""
        data, state = blank_data(), core.blank_state()
        run_sources(SOURCES, data, state, at("2026-12-29T12:04"))
        self.assertTrue(blocked(data))
        first, first_state = core.key(data), core.dump_state(state)
        for minute in (19, 34, 49, 59):
            run_sources(SOURCES, data, state, at("2026-12-29T12:%02d" % minute))
            self.assertEqual(core.key(data), first, minute)
            self.assertEqual(core.dump_state(state), first_state, minute)
        # At the next hour the open alert's end moves on by exactly one hour, and it is still one row.
        before = blocked(data)
        run_sources(SOURCES, data, state, at("2026-12-29T13:04"))
        after = blocked(data)
        self.assertEqual((len(before), len(after)), (1, 1))
        self.assertEqual((before[0][1], after[0][1]), ("2026-12-29 14:00", "2026-12-29 15:00"))
        self.assertEqual(before[0][:1] + before[0][2:], after[0][:1] + after[0][2:])

    def test_a_rolling_end_sits_on_the_hour_one_to_two_hours_ahead(self):
        """places.rolling_end: the one place every live source gets its moving end time from."""
        for minute, end in ((0, "13:00"), (1, "14:00"), (4, "14:00"), (34, "14:00"), (59, "14:00"), (60, "14:00"), (61, "15:00")):
            now = at("2026-12-29T12:00") + minute * M
            self.assertEqual(places.rolling_end(now), "2026-12-29 " + end, minute)
        # A real end time from the feed is used when it comes sooner, and never passed.
        now = at("2026-12-29T12:04")
        self.assertEqual(places.rolling_end(now, at("2026-12-29T13:10")), "2026-12-29 13:10")
        self.assertEqual(places.rolling_end(now, at("2026-12-29T18:00")), "2026-12-29 14:00")
        # Summer time: the hour is the UK clock's hour, and midnight rolls the date.
        self.assertEqual(places.rolling_end(at("2027-06-30T21:34")), "2027-07-01 00:00")


class LiveAlertsGoAway(unittest.TestCase):

    def test_a_live_rail_alert_ends_within_two_hours_of_the_last_check(self):
        """If the updater stops, an open-ended rail alert must run out by itself within two hours,
        and must last long enough (an hour) to survive a couple of late or missed runs."""
        raw = live_rail_sample().encode("utf-8")
        src = RailIncidents()
        ends = set()
        for minute in range(0, 60):
            now = at("2026-12-29T12:00") + minute * M
            rows = [r for r in src.parse(raw, now)["TR"] if "All lines blocked" in r[4]]
            self.assertEqual(len(rows), 1)
            left = (core.from_uk(rows[0][1][:10], rows[0][1][11:]) - now).total_seconds() / 60
            self.assertGreaterEqual(left, 60, now)
            self.assertLessEqual(left, 120, now)
            ends.add(rows[0][1])
        self.assertEqual(ends, {"2026-12-29 13:00", "2026-12-29 14:00"})   # one change in the hour, not one per check

    def test_every_live_source_rolls_its_rows_on_the_hour_only(self):
        """Trains, cancelled-train boards and trams: what each makes is the same at :04, :19, :34 and :49."""
        for src in (s for s in SOURCES if s.group == "live"):
            raw = src.sample()
            first = src.parse(raw, at("2026-12-29T12:04"))
            for minute in (19, 34, 49):
                again = src.parse(raw, at("2026-12-29T12:%02d" % minute))
                for slot in ("TR", "ROADS"):
                    self.assertEqual(again.get(slot), first.get(slot), f"{src.id} at :{minute}")

    def test_when_the_feed_clears_it_the_alert_goes_at_the_next_run(self):
        text = live_rail_sample()
        src = RailIncidents()
        data, state = blank_data(), core.blank_state()
        run_sources([Fixed(src, text.encode("utf-8"))], data, state, at("2026-12-29T11:34"))
        self.assertEqual(len(blocked(data)), 1)
        cleared = text.replace("<Summary>All lines blocked between Stockport and Manchester Piccadilly</Summary>",
                               "<Summary>CLEARED: All lines blocked between Stockport and Manchester Piccadilly</Summary>")
        self.assertNotEqual(cleared, text)
        run_sources([Fixed(src, cleared.encode("utf-8"))], data, state, at("2026-12-29T11:49"))
        self.assertEqual(blocked(data), [])

    def test_when_the_rail_feed_fails_the_alert_is_gone_once_its_end_time_passes(self):
        src = RailIncidents()
        data, state = blank_data(), core.blank_state()
        good = at("2026-12-29T11:34")
        run_sources([Fixed(src, live_rail_sample().encode("utf-8"))], data, state, good)
        row = blocked(data)[0]
        end = core.from_uk(row[1][:10], row[1][11:])
        down = Fixed(src, IOError("HTTP 503 from the feed"))
        for i in range(1, 12):
            now = good + 15 * i * M
            run_sources([down], data, state, now)
            if now >= end:
                self.assertEqual(blocked(data), [], now)
                break
            self.assertEqual(blocked(data), [row])        # kept, unchanged, while it is still in date
        else:
            self.fail("the alert never ran out")
        self.assertEqual(state["sources"]["rail_incidents"]["health"], "failing")

    def test_live_road_closures_go_within_ninety_minutes_of_the_feed_failing(self):
        src = NhLive()
        raw = src.sample()
        published = core.parse_iso(json.loads(raw)["D2Payload"]["publicationTime"])
        data, state = blank_data(), core.blank_state()
        run_sources([Fixed(src, raw)], data, state, published)
        self.assertTrue(data["ROADS"], "the sample gives live closures at the moment it was published")
        down = Fixed(src, IOError("HTTP 503 from the feed"))
        gone_after = None
        for i in range(1, 9):
            run_sources([down], data, state, published + 15 * i * M)
            if not data["ROADS"]:
                gone_after = 15 * i
                break
        self.assertIsNotNone(gone_after)
        self.assertLessEqual(gone_after, 90)

    def test_a_road_feed_that_repeats_an_old_reply_is_not_believed_for_ever(self):
        src = NhLive()
        raw = src.sample()
        published = core.parse_iso(json.loads(raw)["D2Payload"]["publicationTime"])
        data, state = blank_data(), core.blank_state()
        run_sources([Fixed(src, raw)], data, state, published)
        self.assertTrue(data["ROADS"])
        run_sources([Fixed(src, raw)], data, state, published + D.timedelta(hours=6, minutes=15))
        self.assertEqual(data["ROADS"], [])


class NoSecondCopyOfAHandMadeRow(unittest.TestCase):

    def test_the_new_year_tram_closure_is_not_added_beside_the_hand_made_row(self):
        hand = ["2026-12-31 21:00", "2027-01-01 01:15", "deansgate nq picc", 0.2,
                "No trams through St Peter's Square after 21:00"]
        data, state = blank_data(), core.blank_state()
        data["TR"] = [list(hand)]
        now = at("2026-12-29T03:35")
        wanted = BodsTrams().parse(BodsTrams().sample(), now)["TR"]
        self.assertTrue(any(r[0] == "2026-12-31 21:00" for r in wanted), "the sample holds the New Year closure")
        run_sources([BodsTrams()], data, state, now)
        self.assertEqual(data["TR"], [hand])

    def test_a_show_already_listed_by_hand_under_a_shorter_name_is_not_added_again(self):
        hand = ["Hits Out of Hell, Stockport Plaza", "stock", "2027-01-09", "22:00", 0.4, 0, "Mersey Square, Stockport"]
        data, state = blank_data(), core.blank_state()
        data["FOUND"] = [list(hand)]
        run_sources([StockportPlaza()], data, state, at("2026-12-29T03:35"))
        on_the_day = [r for r in data["FOUND"] if r[2] == "2027-01-09" and r[1] == "stock"]
        self.assertEqual(on_the_day, [hand])
        self.assertGreater(len(data["FOUND"]), 10)        # the rest of the programme still came in


if __name__ == "__main__":
    unittest.main()
