"""What the public page needs from every automatic row. The page cannot be changed.

These checks are a small port of the page's own script (how it reads FOUND, TR, ROADS,
CUPS, MOVED, KO and HOL0), run over everything the updaters make from the saved samples.
What they pin:
  - an area code the page does not know, or a cup game whose home club is not one of the
    page's eight clubs, stops the page's script, so neither may ever be written;
  - the page reads an event's finish as UK clock time on the row's date, or on the next
    morning when the finish is 06:00 or earlier, in winter and in summer time;
  - the page only shows a train or tram line on a suggestion when it says "train" or "tram";
  - venue pages that only give a start time never raise a "crowd leaving" card by themselves.
No network and no clock: every run here uses the saved samples and a fixed time.
"""
import datetime as D
import re
import unittest
from zoneinfo import ZoneInfo

from . import core, places, run as runner, src_ticketmaster, src_warehouse_project
from .sources import SOURCES
from .src_football import CLUBS

UK = ZoneInfo("Europe/London")
NOW = D.datetime(2026, 12, 29, 3, 10, tzinfo=core.UTC)
KEYS = {k: "x" * 12 for s in SOURCES for k in s.needs}

# The 34 area ids in the page's list of areas, in the page's order.
PAGE_AREAS = ("deansgate sq tc salf wyth heaton fallow bury warr stock alt bolton roch wigan nq picc vic ot etihad "
              "concert lime dock anfield hd walton wirral lpl haydock pcity pstn deep bburn burn bpool").split()
# The eight clubs the page gives an area to. A cup row for any other home club stops the page.
PAGE_CLUBS = {"Manchester United FC", "Manchester City FC", "Liverpool FC", "Everton FC", "Bolton Wanderers FC",
              "Preston North End FC", "Blackburn Rovers FC", "Burnley FC"}
# How the page decides an event is football, rugby or racing (its calendar labels it from the name alone).
PAGE_SPORT = re.compile(
    r"^(Wigan Athletic|Stockport County|Blackpool|Rochdale|Oldham Athletic|Tranmere Rovers) v |Women v "
    r"|^(Wigan Warriors|St Helens|Warrington Wolves|Leigh Leopards|Sale Sharks) v |rugby:"
    r"|Haydock Park.*(day|Day|races|race )|Aintree Racecourse")
# The page shows a reason on a suggestion only if it matches this.
PAGE_EXTRA = re.compile(r"train|tram|rain likely", re.I)
MAJOR = 0.65


def page_ts(day, hm):
    """The page's toTs(): a UK date and clock time as a moment (aware UTC datetime)."""
    g = D.datetime.strptime(f"{day}T{hm}", "%Y-%m-%dT%H:%M").replace(tzinfo=core.UTC)
    wall = g.astimezone(UK).replace(tzinfo=core.UTC)
    return g - (wall - g)


def page_end(row):
    """When the page thinks a FOUND row ends: the next morning if the finish is 06:00 or earlier."""
    day = row[2]
    if row[3] <= "06:00":
        day = (D.date.fromisoformat(day) + D.timedelta(days=1)).isoformat()
    return page_ts(day, row[3])


def page_card(row):
    """'major', 'crowd' or '' : does the page make a suggestion card from this FOUND row?"""
    size, sure = row[4], row[5]
    if not (size >= 0.5 or (sure and size >= 0.41)) or "disagree" in row[0]:
        return ""
    return "major" if size >= MAJOR else "crowd"


def sample_run(now=NOW):
    """Everything every source makes from its saved sample, on an empty file."""
    data = {slot: [] for slot in core.LIST_SLOTS}
    data.update({slot: {} for slot in core.DICT_SLOTS})
    state = core.blank_state()
    log = []
    runner.run(data, state, "all", None, True, now, env=KEYS, log=log.append)
    return data, state, log


class AreasAndClubs(unittest.TestCase):
    def test_area_codes_are_exactly_the_pages(self):
        self.assertEqual(sorted(core.ZONES), sorted(PAGE_AREAS))
        self.assertLessEqual(core.EVENT_ZONES, set(PAGE_AREAS))

    def test_every_place_points_at_a_known_area(self):
        for key, v in places.VENUES.items():
            self.assertIn(v["zone"], core.EVENT_ZONES, key)
        for name, t in places.TEAMS.items():
            self.assertIn(t[0], core.EVENT_ZONES, name)
        for code, (_, zone) in places.STATIONS.items():
            self.assertIn(zone, PAGE_AREAS, code)
        for name, zones in places._NAMES:
            self.assertLessEqual(set(zones.split()), set(PAGE_AREAS), name)

    def test_football_clubs_are_exactly_the_pages(self):
        self.assertEqual(set(CLUBS), PAGE_CLUBS)


class ClockTimes(unittest.TestCase):
    def test_winter_and_summer_finishes_read_back_as_written(self):
        for day in ("2027-01-15", "2027-07-10"):
            row = places.found_row("Test Act", "coop_live", day, "19:00")
            end = page_end(row).astimezone(UK)
            self.assertEqual((end.strftime("%Y-%m-%d"), end.strftime("%H:%M")), (day, row[3]))

    def test_a_finish_after_midnight_is_read_as_the_next_morning(self):
        row = places.found_row("Test Night", "depot_mayfield", "2026-12-31", "21:00", finish="04:00")
        self.assertEqual(row[2:4], ["2026-12-31", "04:00"])
        self.assertEqual(page_end(row), core.from_uk("2027-01-01", "04:00"))
        # A late kick-off: the row keeps the day of the game and the page moves the finish on.
        row = places.fixture_row("Sale Sharks", "Visitors", "2027-01-10", "22:30")
        self.assertEqual(row[2:4], ["2027-01-10", "00:15"])
        self.assertEqual(page_end(row), core.from_uk("2027-01-11", "00:15"))

    def test_a_finish_the_page_would_put_on_the_wrong_day_is_never_made(self):
        # Past 06:00 the next morning the page would read the time as the same day, hours before the start.
        day = D.date(2026, 12, 31)
        self.assertEqual(src_warehouse_project._end_moment(day, "21:00", "06:00"), core.from_uk("2027-01-01", "06:00"))
        self.assertIsNone(src_warehouse_project._end_moment(day, "21:00", "06:30"))
        ends = {"localDate": "2027-01-01", "localTime": "07:00:00"}
        self.assertIsNone(src_ticketmaster._real_end({"end": ends}, "2026-12-31", "21:00"))
        ends = {"localDate": "2027-01-01", "localTime": "03:00:00"}
        self.assertEqual(src_ticketmaster._real_end({"end": ends}, "2026-12-31", "21:00"), "03:00")

    def test_a_show_with_women_v_in_its_name_is_not_filed_under_football(self):
        # The page labels any name containing "Women v " as football (review S8). Only fixture rows may say it.
        for act in ("GB Women v France Women: basketball international", "Mamma Mia Sing-along: Women v Men quiz night"):
            row = places.found_row(act, "ao_arena", "2027-03-06", "19:00")
            self.assertNotRegex(row[0], PAGE_SPORT, row)
            self.assertIn("Women vs ", row[0])
        # A real fixture keeps the page's own spelling, which the page needs to find the club.
        self.assertRegex(places.fixture_row("Sale Sharks", "Bath Rugby", "2027-03-06", "15:00")[0], PAGE_SPORT)

    def test_train_times_read_back_in_summer_time(self):
        start = D.datetime(2027, 6, 15, 9, 10, tzinfo=core.UTC)      # 10:10 UK
        end = D.datetime(2027, 6, 15, 23, 30, tzinfo=core.UTC)       # 00:30 UK the next day
        row = places.tr_row(start, end, ["picc"], "No trains from Manchester Piccadilly")
        self.assertEqual(row[:2], ["2027-06-15 10:10", "2027-06-16 00:30"])
        self.assertEqual(page_ts(*row[0].split(" ")), start)
        self.assertEqual(page_ts(*row[1].split(" ")), end)


class SampleRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.state, cls.log = sample_run()
        cls.rows = {s.id: cls.state["sources"][s.id].get("rows", {}) for s in SOURCES}

    def test_every_source_ran(self):
        failed = [line for line in self.log if "FAILED" in line or "skipped" in line]
        self.assertEqual(failed, [])
        self.assertGreater(len(self.data["FOUND"]), 100)
        self.assertGreater(len(self.data["TR"]), 3)
        self.assertGreater(len(self.data["ROADS"]), 3)

    def test_events_have_the_shape_and_area_the_page_reads(self):
        for e in self.data["FOUND"]:
            self.assertIn(len(e), (6, 7), e)
            self.assertTrue(all(isinstance(x, str) for x in e[:4]), e)     # the page drops the row otherwise
            self.assertIn(e[1], PAGE_AREAS, e)                             # an unknown area stops the page
            self.assertIsInstance(e[4], (int, float))
            self.assertIn(e[5], (0, 1))
            end = page_end(e).astimezone(UK)
            self.assertEqual(end.strftime("%H:%M"), e[3], e)
            next_day = (D.date.fromisoformat(e[2]) + D.timedelta(days=1)).isoformat()
            self.assertEqual(end.strftime("%Y-%m-%d"), next_day if e[3] <= "06:00" else e[2], e)

    def test_train_and_tram_lines_are_ones_the_page_will_show(self):
        for t in self.data["TR"]:
            self.assertEqual(len(t), 5, t)
            self.assertLessEqual(set(t[2].split(" ")), set(PAGE_AREAS), t)
            self.assertLess(page_ts(*t[0].split(" ")), page_ts(*t[1].split(" ")), t)
            self.assertRegex(t[4], PAGE_EXTRA, t)
            self.assertTrue(0.05 <= t[3] <= 0.3, t)                        # the scale the hand-made lines use

    def test_road_lines_have_a_point_a_distance_and_days_in_order(self):
        for r in self.data["ROADS"]:
            self.assertEqual(len(r), 6, r)
            self.assertTrue(all(isinstance(x, (int, float)) for x in r[1:4]), r)
            self.assertLessEqual(r[4], r[5], r)
            # The page shows the line at any hour of those days, so the words must carry the hours or say it is live.
            self.assertRegex(r[0], r"\d(am|pm)|midnight|midday|until |live closure", r)

    def test_football_entries_only_name_the_pages_clubs(self):
        wanted = self.rows["football_fixtures"]
        self.assertGreater(len(wanted["CUPS"]) + len(wanted["KO"]) + len(wanted["MOVED"]), 10)
        for c in self.data["CUPS"]:
            self.assertEqual(len(c), 5, c)
            self.assertIn(c[0], PAGE_CLUBS, c)                             # any other home club stops the page
            self.assertTrue(core.is_hm(c[3]), c)
        for slot in ("KO", "MOVED"):
            for k in self.data[slot]:
                self.assertIn(k.split("|", 1)[1], PAGE_CLUBS, k)
        for v in self.data["MOVED"].values():
            self.assertTrue(core.is_day(v[0]) and core.is_hm(v[1]), v)

    def test_bank_holidays_are_plain_text_by_date(self):
        self.assertGreater(len(self.data["HOL0"]), 3)
        for k, v in self.data["HOL0"].items():
            self.assertTrue(core.is_day(k) and isinstance(v, str), (k, v))

    def test_show_names_are_not_read_as_football_rugby_or_racing(self):
        for sid, rows in self.rows.items():
            if sid == "sale_sharks":
                continue
            for e in rows.get("FOUND", []):
                self.assertNotRegex(e[0], PAGE_SPORT, (sid, e))

    def test_start_time_only_venue_pages_never_raise_a_card(self):
        # Their finishes are estimates and their halls are small: the page lists them, but a
        # "crowd leaving" card needs weight 0.5, or 0.41 with a published finish.
        for sid in ("albert_hall", "bridgewater_hall", "stockport_plaza", "parr_hall", "king_georges_hall"):
            rows = self.rows[sid]["FOUND"]
            self.assertGreater(len(rows), 5, sid)
            for e in rows:
                self.assertEqual(e[5], 0, (sid, e))
                self.assertEqual(page_card(e), "", (sid, e))

    def test_a_major_card_only_comes_from_an_arena_or_stadium_listing(self):
        big = {v["label"] for v in places.VENUES.values() if v["kind"] in ("arena", "stadium")}
        for sid, rows in self.rows.items():
            for e in rows.get("FOUND", []):
                if page_card(e) == "major":
                    self.assertEqual(sid, "ticketmaster", e)
                    self.assertIn(e[0].rsplit(", ", 1)[-1], big, e)


if __name__ == "__main__":
    unittest.main()
