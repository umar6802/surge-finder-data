"""Checks the Ticketmaster source against its invented sample and a set of hand-built listings.

    cd surge-finder-data && python3 -m unittest auto.test_ticketmaster -v

Nothing here touches the network: the one test of fetch() swaps the web call for a fake.
"""
import datetime as D
import json
import unittest
import urllib.parse
from unittest import mock

from . import core
from . import src_ticketmaster as tm

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)
SRC = tm.Ticketmaster()

# Where the venues really are (latitude, longitude), plus two namesakes that are not ours.
PLACES = {
    "Co-op Live": ("Manchester", "53.4862", "-2.1997"),
    "AO Arena": ("Manchester", "53.4881", "-2.2437"),
    "M&S Bank Arena Liverpool": ("Liverpool", "53.3975", "-2.9915"),
    "O2 Apollo Manchester": ("Manchester", "53.4697", "-2.2226"),
    "O2 Victoria Warehouse Manchester": ("Manchester", "53.4647", "-2.2836"),
    "Etihad Stadium": ("Manchester", "53.4831", "-2.2004"),
    "Palace Theatre Manchester": ("Manchester", "53.4748", "-2.2412"),
    "Winter Gardens Blackpool": ("Blackpool", "53.8172", "-3.0508"),
    "Manchester Central": ("Manchester", "53.4762", "-2.2465"),
    "The Brass Kettle": ("Manchester", "53.4840", "-2.2360"),
    "Heaton Park": ("Manchester", "53.5335", "-2.2558"),
    "Emirates Old Trafford": ("Manchester", "53.4564", "-2.2868"),
    "Depot Mayfield": ("Manchester", "53.4755", "-2.2260"),
    "Liverpool Philharmonic Hall": ("Liverpool", "53.4010", "-2.9700"),
    "Music Room, Liverpool Philharmonic": ("Liverpool", "53.4010", "-2.9700"),
    "The Lowry": ("Salford", "53.4707", "-2.2960"),
    "The Lowry - Aldridge Studio": ("Salford", "53.4707", "-2.2960"),
    "The Bar at O2 Apollo Manchester": ("Manchester", "53.4697", "-2.2226"),
    "Palace Theatre": ("London", "51.5129", "-0.1297"),
    "Albert Halls": ("Bolton", "53.5780", "-2.4300"),
    # Venues with a source of their own: Ticketmaster rows are never made for these.
    "Albert Hall Manchester": ("Manchester", "53.4781", "-2.2478"),
    "The Bridgewater Hall": ("Manchester", "53.4753", "-2.2466"),
    "Stockport Plaza": ("Stockport", "53.4081", "-2.1614"),
    "Parr Hall": ("Warrington", "53.3893", "-2.5972"),
    "King George's Hall": ("Blackburn", "53.7493", "-2.4857"),
}
_count = [0]


def ev(name, venue="Co-op Live", day="2027-02-10", hm="19:00", seg="Music", genre="Rock", status="onsale",
       utc="auto", end=None, start=None, dates=None, place="auto", **extra):
    """One listing in the documented shape. hm is UK time; the world time is worked out to match."""
    _count[0] += 1
    s = {"localDate": day, "dateTBD": False, "dateTBA": False, "timeTBA": not hm, "noSpecificTime": False}
    if hm:
        s["localTime"] = hm + ":00"
        if utc == "auto":
            utc = core.from_uk(day, hm).strftime("%Y-%m-%dT%H:%M:%SZ")
        if utc:
            s["dateTime"] = utc
    s.update(start or {})
    d = {"start": s, "timezone": "Europe/London", "status": {"code": status}, "spanMultipleDays": False}
    if end:
        d["end"] = end
    d.update(dates or {})
    v = {"name": venue, "type": "venue"}
    if place == "auto":
        place = PLACES.get(venue)
    if place:
        v["city"] = {"name": place[0]}
        if place[1]:
            v["location"] = {"latitude": place[1], "longitude": place[2]}
    e = {"name": name, "type": "event", "id": "T%04d" % _count[0], "test": False, "dates": d,
         "classifications": [{"primary": True, "segment": {"name": seg}, "genre": {"name": genre},
                              "subGenre": {"name": genre}}],
         "_embedded": {"venues": [v]}}
    e.update(extra)
    return e


def page(events, number=0, total_pages=1, total=None):
    d = {"page": {"size": 200, "totalElements": len(events) if total is None else total,
                  "totalPages": total_pages, "number": number}}
    if events:
        d["_embedded"] = {"events": events}
    return json.dumps(d).encode()


# A healthy listing that is always there, so a test can show that only the other one was left out.
ANCHOR = ev("Anchor Band", "AO Arena", "2027-03-03", "18:30")
ANCHOR_ROW = ["Anchor Band, AO Arena", "vic", "2027-03-03", "22:45", 0.7, 0]


def rows(*events, now=NOW):
    """FOUND rows for these listings, without the anchor row."""
    out = SRC.parse([page([ANCHOR] + list(events))], now)["FOUND"]
    assert ANCHOR_ROW in out, out
    return [r for r in out if r != ANCHOR_ROW]


class Sample(unittest.TestCase):
    def setUp(self):
        self.out = SRC.parse(SRC.sample(), NOW)
        self.rows = self.out["FOUND"]

    def test_exact_rows(self):
        self.assertEqual(self.rows, [
            # the next six and a half weeks, soonest first
            ["Northern Static, Co-op Live", "etihad", "2027-01-08", "22:45", 0.72, 0],
            ["Marlowe & Finch, O2 Apollo", "picc", "2027-01-21", "22:45", 0.5, 0],
            ["Juniper & The Tide, M&S Bank Arena", "dock", "2027-01-30", "22:45", 0.65, 0],
            ["Basketball: Mersey Mariners v Tyne Comets, M&S Bank Arena", "dock", "2027-02-06", "18:00", 0.3, 0],
            ["Dev Malik: Slightly Overdressed, AO Arena", "vic", "2027-02-12", "22:30", 0.7, 0],
            # after that, the biggest venues first
            ["The Lowlands, Etihad Stadium", "etihad", "2027-06-26", "22:30", 0.95, 0],
            ["Saffron Kings, Co-op Live", "etihad", "2027-05-14", "22:45", 0.72, 0],
            ["Juniper & The Tide, Co-op Live", "etihad", "2027-07-09", "22:45", 0.72, 0],
            ["Hargreaves v Okoro boxing, AO Arena", "vic", "2027-03-20", "23:00", 0.7, 0],
            ["Harbour Lights Orchestra, AO Arena", "vic", "2027-03-27", "22:45", 0.7, 0],
            ["Northern Darts Masters, AO Arena", "vic", "2027-06-12", "22:45", 0.7, 0],
            ["Signal Fires, O2 Victoria Warehouse", "ot", "2027-02-27", "23:00", 0.52, 0],
            ["The Paper Kingdom, Liverpool Empire", "lime", "2027-04-09", "22:05", 0.52, 0, "Liverpool Empire, Lime Street"],
            ["Sister Meridian, O2 Victoria Warehouse", "ot", "2027-10-02", "23:00", 0.52, 0],
            ["The Seaside Variety Show, Winter Gardens", "bpool", "2027-02-13", "22:05", 0.5, 0, "Winter Gardens, Blackpool"],
            ["The Clockmaker's Daughter, Palace Theatre", "picc", "2027-02-20", "22:05", 0.5, 0,
             "Palace Theatre, Oxford Street, Manchester"],
            ["Halcyon Drive, O2 Apollo", "picc", "2027-04-17", "22:45", 0.5, 0],
            ["The Seaside Variety Show, Winter Gardens", "bpool", "2027-08-14", "22:05", 0.5, 0, "Winter Gardens, Blackpool"],
            ["Ember & Oak with the Dockside Strings, Liverpool Philharmonic Hall", "concert", "2027-03-11", "21:45", 0.42, 0,
             "Philharmonic Hall, Hope Street, Liverpool"],
            ["Lanterns & Lullabies, Blackpool Grand", "bpool", "2027-03-21", "16:35", 0.38, 0, "Grand Theatre, Blackpool"],
            ["Paper Lanterns, O2 Academy Liverpool", "lime", "2027-02-19", "22:45", 0.35, 0],
            ["Basketball: Manchester Meteors v Tyne Comets, AO Arena", "vic", "2027-09-18", "19:30", 0.3, 0],
        ])
        self.assertNotIn("_notes", self.out)

    def test_every_row_passes_the_site_checks(self):
        today = core.uk(NOW).date()
        self.assertTrue(self.rows)
        for r in self.rows:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, r)            # no finish time in the sample is a published one

    def test_what_the_sample_leaves_out(self):
        names = " | ".join(r[0] for r in self.rows)
        for gone in ("VIP", "Platinum", "Parking", "Hospitality", "Open Mic", "Cinder Road", "Violet Hour",
                     "Night Shift", "Manchester City", "Brass Band", "Quiet Machines", "Winter Sessions",
                     "Weekend Ticket", "Glass Harbour", "Model Railway", "TEST EVENT", "support", "Netball",
                     "Sea Shanty", "Tea Dance", "Summer Darts", "special guests", "Anniversary Tour",
                     "Boxing Day Hangover"):
            self.assertNotIn(gone, names)
        # One row each for the listing sent twice, the show with extras, and the matinee-and-evening day.
        for once in ("Halcyon Drive", "Northern Static", "Clockmaker", "Sister Meridian"):
            self.assertEqual(names.count(once), 1, once)

    def test_same_answer_every_time(self):
        self.assertEqual(core.key(SRC.parse(SRC.sample(), NOW)), core.key(self.out))
        # The order the pages and listings arrive in makes no difference.
        back = []
        for body in reversed(SRC.sample()):
            d = json.loads(body)
            d["_embedded"]["events"].reverse()
            back.append(json.dumps(d).encode())
        self.assertEqual(SRC.parse(back, NOW)["FOUND"], self.rows)

    def test_sample_is_safe_to_publish(self):
        text = b"".join(SRC.sample()).decode().lower()
        for word in ("apikey", "api_key", "signature", "token", "@"):
            self.assertNotIn(word, text)
        self.assertLess(len(text), 150_000)

    def test_club_night_from_last_night(self):
        # At 1am the club night that began yesterday is still on, and its end time is a published one.
        late = SRC.parse(SRC.sample(), D.datetime(2026, 12, 29, 1, 0, tzinfo=core.UTC))["FOUND"]
        self.assertEqual(late[0], ["Boxing Day Hangover Club, O2 Victoria Warehouse", "ot", "2026-12-28", "03:00", 0.52, 1])
        self.assertTrue(core.ok_found(late[0], D.date(2026, 12, 29)))
        # The maintainer is told that a finish time was taken on trust from the listing.
        self.assertEqual(SRC.parse(SRC.sample(), D.datetime(2026, 12, 29, 1, 0, tzinfo=core.UTC))["_notes"], [tm.LISTED_END])
        self.assertFalse(any(r[0].startswith("Paper Lanterns, O2 Apollo") for r in late))   # over by 22:45 yesterday


class Times(unittest.TestCase):
    def test_winter_time(self):
        e = ev("Curtain Up", "Palace Theatre Manchester", "2027-01-15", "19:30", seg="Arts & Theatre", genre="Theatre")
        self.assertEqual(e["dates"]["start"]["dateTime"], "2027-01-15T19:30:00Z")
        self.assertEqual(rows(e), [["Curtain Up, Palace Theatre", "picc", "2027-01-15", "22:05", 0.5, 0,
                                    "Palace Theatre, Oxford Street, Manchester"]])

    def test_summer_time(self):
        # In July the UK is an hour ahead of world time. The row must use the UK clock: 14:30 + 2h35 = 17:05.
        e = ev("Curtain Up", "Palace Theatre Manchester", "2027-07-15", "14:30", seg="Arts & Theatre", genre="Theatre")
        self.assertEqual(e["dates"]["start"]["dateTime"], "2027-07-15T13:30:00Z")
        self.assertEqual(rows(e), [["Curtain Up, Palace Theatre", "picc", "2027-07-15", "17:05", 0.5, 0,
                                    "Palace Theatre, Oxford Street, Manchester"]])

    def test_summer_end_time_is_uk_time(self):
        end = {"localDate": "2027-07-16", "localTime": "02:00:00", "dateTime": "2027-07-16T01:00:00Z"}
        e = ev("Summer Rave", "O2 Victoria Warehouse Manchester", "2027-07-15", "21:00", end=end)
        self.assertEqual(rows(e), [["Summer Rave, O2 Victoria Warehouse", "ot", "2027-07-15", "02:00", 0.52, 1]])

    def test_times_that_disagree_are_left_out(self):
        # 19:00 UK in July is 18:00 world time, not 19:00.
        self.assertEqual(rows(ev("Glass Harbour", day="2027-07-17", hm="19:00", utc="2027-07-17T19:00:00Z")), [])
        self.assertEqual(rows(ev("Glass Harbour", day="2027-07-17", hm="19:00", utc="2027-07-18T18:00:00Z")), [])
        self.assertEqual(rows(ev("Glass Harbour", day="2027-07-17", hm="19:00", utc="not a time")), [])
        # No world time given at all is fine: the local time is what the venue published.
        self.assertEqual(len(rows(ev("Glass Harbour", day="2027-07-17", hm="19:00", utc=None))), 1)

    def test_venue_in_another_time_zone(self):
        self.assertEqual(rows(ev("Far Away", dates={"timezone": "America/New_York"})), [])

    def test_impossible_world_time_is_left_out_quietly(self):
        # A date at the very edge of the calendar cannot be turned into UK time; that must not stop the run.
        for utc in ("9999-12-31T23:59:59-23:00", "0001-01-01T00:00:00+23:00"):
            self.assertEqual(rows(ev("Edge Of Time", day="2027-07-17", hm="19:00", utc=utc)), [], utc)

    def test_uk_day_not_world_day_decides_what_is_past(self):
        # 23:30 world time on 30 June is 00:30 on 1 July in the UK (summer time).
        listings = [ev("Last Night", "AO Arena", "2027-06-30", "19:00"),              # over at 22:45 yesterday, UK time
                    ev("Still Going", "O2 Victoria Warehouse Manchester", "2027-06-30", "21:00",
                       end={"localDate": "2027-07-01", "localTime": "03:00:00", "dateTime": "2027-07-01T02:00:00Z"}),
                    ev("Tonight", "AO Arena", "2027-07-01", "19:00")]
        got = SRC.parse([page(listings)], D.datetime(2027, 6, 30, 23, 30, tzinfo=core.UTC))["FOUND"]
        self.assertEqual(got, [["Still Going, O2 Victoria Warehouse", "ot", "2027-06-30", "03:00", 0.52, 1],
                               ["Tonight, AO Arena", "vic", "2027-07-01", "22:45", 0.7, 0]])
        # An hour earlier it is still 30 June in the UK, and that evening's show is still listed.
        got = SRC.parse([page(listings)], D.datetime(2027, 6, 30, 22, 30, tzinfo=core.UTC))["FOUND"]
        self.assertEqual(got, [["Last Night, AO Arena", "vic", "2027-06-30", "22:45", 0.7, 0],
                               ["Still Going, O2 Victoria Warehouse", "ot", "2027-06-30", "03:00", 0.52, 1],
                               ["Tonight, AO Arena", "vic", "2027-07-01", "22:45", 0.7, 0]])
        # And at 03:00 UK time (02:00 world time) the club night is over too.
        got = SRC.parse([page(listings)], D.datetime(2027, 7, 1, 2, 0, tzinfo=core.UTC))["FOUND"]
        self.assertEqual(got, [["Tonight, AO Arena", "vic", "2027-07-01", "22:45", 0.7, 0]])

    def test_show_starting_late_runs_into_the_next_morning(self):
        # Curtain-up at 22:00 plus 2h35 is 00:35: the row keeps the start date and the site reads 00:35 as next morning.
        e = ev("Late Cabaret", "Palace Theatre Manchester", "2027-03-27", "22:00", seg="Arts & Theatre", genre="Theatre")
        self.assertEqual(rows(e), [["Late Cabaret, Palace Theatre", "picc", "2027-03-27", "00:35", 0.5, 0,
                                    "Palace Theatre, Oxford Street, Manchester"]])
        # The night the clocks go forward (28 March 2027): still plain UK clock times.
        e = ev("Clocks Change", "AO Arena", "2027-03-28", "18:30")
        self.assertEqual(e["dates"]["start"]["dateTime"], "2027-03-28T17:30:00Z")
        self.assertEqual(rows(e), [["Clocks Change, AO Arena", "vic", "2027-03-28", "22:45", 0.7, 0]])


class LeftOut(unittest.TestCase):
    def test_cancelled_and_postponed(self):
        for status in ("canceled", "cancelled", "postponed", "", "something new"):
            self.assertEqual(rows(ev("Cinder Road", status=status)), [], status)
        self.assertEqual(rows(ev("Cinder Road", dates={"status": None})), [])
        # Sometimes only the name says so.
        for name in ("CANCELLED - Cinder Road", "Cinder Road (Postponed)", "Cinder Road - Canceled", "Cinder Road: POSTPONED - new date TBC"):
            self.assertEqual(rows(ev(name, "AO Arena", status="offsale")), [], name)

    def test_sold_out_and_moved_shows_stay(self):
        for status in ("onsale", "offsale", "rescheduled"):
            self.assertEqual(rows(ev("Cinder Road", status=status)),
                             [["Cinder Road, Co-op Live", "etihad", "2027-02-10", "22:45", 0.72, 0]], status)

    def test_date_not_announced(self):
        self.assertEqual(rows(ev("Winter Sessions", start={"dateTBA": True})), [])
        self.assertEqual(rows(ev("Winter Sessions", start={"dateTBD": True})), [])
        self.assertEqual(rows(ev("Winter Sessions", day="soon", utc=None)), [])
        self.assertEqual(rows(ev("Winter Sessions", day="2027-02-30", utc=None)), [])
        self.assertEqual(rows(ev("Winter Sessions", start={"localDate": None}, utc=None)), [])

    def test_time_not_announced(self):
        # Arena and stadium concerts end at a known time whatever the doors; smaller rooms are left out.
        for kw in ({"hm": None}, {"start": {"timeTBA": True}}, {"start": {"noSpecificTime": True}}):
            self.assertEqual(rows(ev("Saffron Kings", "Co-op Live", **kw)),
                             [["Saffron Kings, Co-op Live", "etihad", "2027-02-10", "22:45", 0.72, 0]], kw)
            self.assertEqual(rows(ev("Saffron Kings", "Etihad Stadium", **kw)),
                             [["Saffron Kings, Etihad Stadium", "etihad", "2027-02-10", "22:30", 0.95, 0]], kw)
            self.assertEqual(rows(ev("Saffron Kings", "O2 Apollo Manchester", **kw)), [], kw)
            self.assertEqual(rows(ev("Saffron Kings", "Palace Theatre Manchester", seg="Arts & Theatre", genre="Theatre", **kw)), [], kw)
            # A stage show at an arena has no safe default either.
            self.assertEqual(rows(ev("Ice Spectacular", "Co-op Live", seg="Arts & Theatre", genre="Ice Shows", **kw)), [], kw)
        self.assertEqual(rows(ev("Saffron Kings", "Co-op Live", start={"localTime": "7pm"})),
                         [["Saffron Kings, Co-op Live", "etihad", "2027-02-10", "22:45", 0.72, 0]])
        # A start in the small hours is a filler value or a mistake, so the listing is not used at all.
        self.assertEqual(rows(ev("Saffron Kings", "Co-op Live", hm="00:00")), [])
        self.assertEqual(rows(ev("Saffron Kings", "Etihad Stadium", hm="08:30")), [])
        self.assertEqual(rows(ev("Late Filler", "Palace Theatre Manchester", hm="23:59", seg="Arts & Theatre", genre="Theatre")), [])

    def test_sport(self):
        self.assertEqual(rows(ev("Manchester City v Riverside Albion", "Etihad Stadium", hm="15:00", seg="Sports", genre="Football")), [])
        self.assertEqual(rows(ev("Super Cup Netball", "AO Arena", seg="Sports", genre="Netball")), [])
        self.assertEqual(rows(ev("Cage Warriors 200", "AO Arena", seg="Sports", genre="Martial Arts")), [])
        # The four kept sports are kept at arenas only, and only with a start time.
        self.assertEqual(rows(ev("Summer Darts Open", "Winter Gardens Blackpool", seg="Sports", genre="Darts")), [])
        self.assertEqual(rows(ev("Big Fight Night", "Etihad Stadium", seg="Sports", genre="Boxing")), [])
        self.assertEqual(rows(ev("Big Fight Night", "AO Arena", hm=None, seg="Sports", genre="Boxing")), [])
        self.assertEqual(rows(ev("Big Fight Night", "AO Arena", hm="13:00", seg="Sports", genre="Boxing")), [])
        self.assertEqual(rows(ev("Late Tip", "AO Arena", hm="21:00", seg="Sports", genre="Basketball")), [])

    def test_kept_sport(self):
        self.assertEqual(rows(ev("Hargreaves vs. Okoro", "AO Arena", hm="17:00", seg="Sports", genre="Boxing")),
                         [["Hargreaves v Okoro boxing, AO Arena", "vic", "2027-02-10", "23:00", 0.7, 0]])
        self.assertEqual(rows(ev("Friday Night Boxing", "M&S Bank Arena Liverpool", hm="18:00", seg="Sports", genre="Boxing")),
                         [["Friday Night Boxing, M&S Bank Arena", "dock", "2027-02-10", "23:00", 0.65, 0]])
        self.assertEqual(rows(ev("Slam Tour Live", "Co-op Live", hm="19:30", seg="Sports", genre="Wrestling")),
                         [["Slam Tour Live wrestling, Co-op Live", "etihad", "2027-02-10", "22:45", 0.72, 0]])
        self.assertEqual(rows(ev("Northern Darts Masters", "AO Arena", hm="19:00", seg="Sports", genre="Darts")),
                         [["Northern Darts Masters, AO Arena", "vic", "2027-02-10", "22:45", 0.7, 0]])
        self.assertEqual(rows(ev("Mersey Mariners Basketball v Tyne Comets", "M&S Bank Arena Liverpool", hm="16:00", seg="Sports", genre="Basketball")),
                         [["Mersey Mariners Basketball v Tyne Comets, M&S Bank Arena", "dock", "2027-02-10", "18:00", 0.3, 0]])
        # The sport is read from the name only when the listing gives no kind of sport at all.
        self.assertEqual(rows(ev("Champions Darts Night", "AO Arena", seg="Sports", genre="Undefined")),
                         [["Champions Darts Night, AO Arena", "vic", "2027-02-10", "22:45", 0.7, 0]])
        self.assertEqual(rows(ev("Football Legends v Darts Legends", "AO Arena", seg="Sports", genre="Football")), [])

    def test_extras_that_repeat_the_main_show(self):
        for name in ("Northern Static - VIP Packages", "Northern Static: Official Platinum Tickets",
                     "Northern Static | Premium Seats", "Co-op Live Car Parking - Northern Static",
                     "Northern Static - Hospitality", "Northern Static Ticket Upgrade", "Northern Static - Suite Hire",
                     "Northern Static Meet & Greet", "Northern Static - Early Entry", "Northern Static Pre-Show Dining",
                     "Northern Static Official Afterparty", "Northern Static (Wheelchair & Companion Tickets)",
                     "Northern Static - Coach Travel", "Northern Static Add-On"):
            self.assertEqual(rows(ev(name, "AO Arena", "2027-04-01")), [], name)
        up = ev("Northern Static", "AO Arena", "2027-04-01")
        for kind in ("Upsell", "Parking", "Transportation", "Nonticket", "Donation"):
            up["classifications"][0]["type"] = {"name": kind}
            self.assertEqual(rows(up), [], kind)
        # Words that only look like extras are fine.
        self.assertEqual(len(rows(ev("Hotel California: The Tribute", "AO Arena", "2027-04-01"))), 1)
        self.assertEqual(len(rows(ev("The Nutcracker Suite", "AO Arena", "2027-04-01"))), 1)

    def test_unknown_venues_and_namesakes(self):
        self.assertEqual(rows(ev("Open Mic Night", "The Brass Kettle")), [])
        self.assertEqual(rows(ev("West End Musical", "Palace Theatre", seg="Arts & Theatre", genre="Theatre")), [])   # London
        self.assertEqual(rows(ev("Brass Band Gala", "Albert Halls")), [])                                             # Bolton
        self.assertEqual(rows(ev("Wedding Fair", "The Lowry Hotel", seg="Arts & Theatre", genre="Comedy",
                                 place=PLACES["The Lowry"])), [])
        # No map position: the town has to be the right one.
        self.assertEqual(len(rows(ev("Curtain Up", "Palace Theatre", place=("Manchester", None, None), seg="Arts & Theatre", genre="Theatre"))), 1)
        self.assertEqual(rows(ev("Curtain Up", "Palace Theatre", place=("London", None, None), seg="Arts & Theatre", genre="Theatre")), [])
        self.assertEqual(rows(ev("Curtain Up", "Palace Theatre", place=None, seg="Arts & Theatre", genre="Theatre")), [])
        self.assertEqual(rows(ev("Curtain Up", "Palace Theatre", place=("Manchester", "0", "0"), seg="Arts & Theatre", genre="Theatre"))[0][1], "picc")

    def test_side_rooms_do_not_get_the_main_hall_weight(self):
        self.assertEqual(rows(ev("Main Hall", "Liverpool Philharmonic Hall", hm="19:30")),
                         [["Main Hall, Liverpool Philharmonic Hall", "concert", "2027-02-10", "21:45", 0.42, 0,
                           "Philharmonic Hall, Hope Street, Liverpool"]])
        self.assertEqual(rows(ev("Small Room", "Music Room, Liverpool Philharmonic", hm="19:30")), [])
        self.assertEqual(len(rows(ev("Big Play", "The Lowry", hm="19:30", seg="Arts & Theatre", genre="Theatre"))), 1)
        self.assertEqual(rows(ev("Tiny Play", "The Lowry - Aldridge Studio", hm="19:30", seg="Arts & Theatre", genre="Theatre")), [])
        self.assertEqual(rows(ev("Acoustic Set", "The Bar at O2 Apollo Manchester")), [])
        # An arena or stadium weight is only for the arena or stadium itself.
        at = lambda venue, like: rows(ev("Saffron Kings", venue, place=PLACES[like]))
        for venue, like in (("The Point at Emirates Old Trafford", "Emirates Old Trafford"),
                            ("M&S Bank Arena Auditorium", "M&S Bank Arena Liverpool"),
                            ("Exhibition Centre Liverpool at M&S Bank Arena", "M&S Bank Arena Liverpool"),
                            ("Co-op Live - Bentley Record Room", "Co-op Live"),
                            ("Heaton Park Golf Centre", "Heaton Park"),
                            ("Etihad Stadium - Tunnel Club", "Etihad Stadium")):
            self.assertEqual(at(venue, like), [], venue)
        for venue, like, label in (("Co-op Live, Manchester", "Co-op Live", "Co-op Live"),
                                   ("AO Arena (formerly Manchester Arena)", "AO Arena", "AO Arena"),
                                   ("The M&S Bank Arena", "M&S Bank Arena Liverpool", "M&S Bank Arena"),
                                   ("Emirates Old Trafford Cricket Ground", "Emirates Old Trafford", "Emirates Old Trafford"),
                                   ("Etihad Stadium Manchester", "Etihad Stadium", "Etihad Stadium")):
            self.assertEqual([r[0] for r in at(venue, like)], ["Saffron Kings, " + label], venue)

    def test_stadiums_and_parks_are_for_concerts_only(self):
        # A light trail or a comedy night must never be given a stadium concert's weight of 0.9 or more.
        self.assertEqual(rows(ev("Park Lights Trail", "Heaton Park", hm="16:30", seg="Arts & Theatre", genre="Miscellaneous Theatre")), [])
        self.assertEqual(rows(ev("Big Laughs", "Etihad Stadium", hm=None, seg="Arts & Theatre", genre="Comedy")), [])
        self.assertEqual(rows(ev("Proms in the Ground", "Emirates Old Trafford", hm="18:00", seg="Arts & Theatre", genre="Classical")), [])
        self.assertEqual(rows(ev("Park Headliner", "Heaton Park", "2027-07-03", "14:00")),
                         [["Park Headliner, Heaton Park", "heaton", "2027-07-03", "22:30", 0.95, 0]])

    def test_club_spaces_need_a_listed_end_time(self):
        self.assertEqual(rows(ev("Immersive Thing", "Depot Mayfield", hm="19:00", seg="Arts & Theatre", genre="Theatre")), [])
        self.assertEqual(rows(ev("Warehouse Night", "Depot Mayfield", hm="19:00")), [])
        end = {"localDate": "2027-02-11", "localTime": "04:00:00", "dateTime": "2027-02-11T04:00:00Z"}
        self.assertEqual(rows(ev("Warehouse Night", "Depot Mayfield", hm="20:00", end=end)),
                         [["Warehouse Night, Depot Mayfield", "picc", "2027-02-10", "04:00", 0.62, 1]])

    def test_club_nights_and_all_day_events(self):
        self.assertEqual(rows(ev("Night Shift", "O2 Victoria Warehouse Manchester", hm="22:00")), [])
        self.assertEqual(rows(ev("Night Shift", "Co-op Live", hm="21:00")), [])
        self.assertEqual(rows(ev("All Dayer", "O2 Victoria Warehouse Manchester", hm="13:00")), [])
        self.assertEqual(rows(ev("All Dayer", "AO Arena", hm="15:30")), [])
        self.assertEqual(rows(ev("Weekend Ticket", dates={"spanMultipleDays": True})), [])
        # A stadium opens its gates early but the show still ends late in the evening.
        self.assertEqual(rows(ev("The Lowlands", "Etihad Stadium", "2027-06-26", "14:00")),
                         [["The Lowlands, Etihad Stadium", "etihad", "2027-06-26", "22:30", 0.95, 0]])

    def test_unclear_type(self):
        for seg, genre in (("Miscellaneous", "Hobby/Special Interest Expos"), ("Film", "Family"), ("Undefined", "Undefined"),
                           ("Arts & Theatre", "Fine Art"), ("Arts & Theatre", "Multimedia")):
            self.assertEqual(rows(ev("Model Railway Show", "Winter Gardens Blackpool", hm="10:00", seg=seg, genre=genre)), [], seg)
        # The same listing labelled as a play is a row, so it was the type that kept the others out.
        self.assertEqual(len(rows(ev("Model Railway Show", "Winter Gardens Blackpool", hm="10:00", seg="Arts & Theatre",
                                     genre="Theatre"))), 1)
        none = ev("No Label")
        del none["classifications"]
        self.assertEqual(rows(none), [])
        # If a lot of the listings are like that, the maintainer is told.
        out = SRC.parse([page([ANCHOR, none, ev("No Label 2", seg="Miscellaneous")])], NOW)
        self.assertEqual(out["FOUND"], [ANCHOR_ROW])
        self.assertEqual(out["_notes"], [tm.NO_TYPE])

    def test_dates_out_of_range(self):
        self.assertEqual(rows(ev("Long Ago", day="2026-12-20")), [])
        self.assertEqual(rows(ev("Last Night", day="2026-12-28")), [])              # ended 22:45 yesterday
        self.assertEqual(len(rows(ev("Tonight", day="2026-12-29"))), 1)
        self.assertEqual(len(rows(ev("Far Off", day="2027-10-25"))), 1)             # day 300
        self.assertEqual(rows(ev("Too Far Off", day="2027-10-26")), [])
        self.assertEqual(rows(ev("Test Listing", test=True)), [])

    def test_club_night_from_yesterday_goes_once_it_is_over(self):
        end = {"localDate": "2026-12-29", "localTime": "03:00:00"}
        e = ev("Late One", "O2 Victoria Warehouse Manchester", "2026-12-28", "21:00", end=end)
        at = lambda h, m=0: rows(e, now=D.datetime(2026, 12, 29, h, m, tzinfo=core.UTC))
        self.assertEqual(at(2, 59), [["Late One, O2 Victoria Warehouse", "ot", "2026-12-28", "03:00", 0.52, 1]])
        self.assertEqual(at(3), [])
        self.assertEqual(at(12), [])


class OwnSource(unittest.TestCase):
    """Venues read from their own what's-on page are left to that source."""
    VENUES = (("Albert Hall Manchester", "albert_hall"), ("The Bridgewater Hall", "bridgewater_hall"),
              ("Manchester Central", "manchester_central"), ("Stockport Plaza", "stockport_plaza"),
              ("Parr Hall", "parr_hall"), ("King George's Hall", "king_georges_hall"))

    def test_the_list(self):
        self.assertEqual(tm.OWN_SOURCE, {key for _, key in self.VENUES})
        # Each of them really has a source of its own. If one is ever removed, take the venue off the list too.
        from .sources import SOURCES
        self.assertLessEqual(tm.OWN_SOURCE, {s.id for s in SOURCES})
        # Depot Mayfield stays with us, but only with a listed end time (see test_club_spaces_need_a_listed_end_time).
        self.assertNotIn("depot_mayfield", tm.OWN_SOURCE)

    def test_no_row_at_a_venue_with_its_own_source(self):
        end = {"localDate": "2027-02-10", "localTime": "22:15:00", "dateTime": "2027-02-10T22:15:00Z"}
        for venue, key in self.VENUES:
            listings = [ev("Evening Gig", venue, hm="19:00"),
                        ev("Evening Play", venue, hm="19:30", seg="Arts & Theatre", genre="Theatre"),
                        ev("Funny Night", venue, hm="20:00", seg="Arts & Theatre", genre="Comedy"),
                        ev("Timed Gig", venue, "2027-02-11", "19:00", end=dict(end, localDate="2027-02-11",
                                                                                dateTime="2027-02-11T22:15:00Z"))]
            for e in listings:
                self.assertEqual(tm._known_venue(e["_embedded"]["venues"][0]), key, venue)   # it is recognised...
            self.assertEqual(rows(*listings), [], venue)                                     # ...and left alone
            # Without the rule these would have been rows, so it is the rule that keeps them out.
            # (A gig at Manchester Central with no listed end never had a fair guess anyway.)
            with mock.patch.object(tm, "OWN_SOURCE", frozenset()):
                self.assertEqual([len(rows(e)) for e in listings],
                                 [0 if key == "manchester_central" else 1, 1, 1, 1], venue)

    def test_shows_the_venue_source_leaves_out_do_not_come_back(self):
        # The two cases from the review: a club night at the Albert Hall listed with 7pm doors, and a
        # Bridgewater Hall gig with support acts. Their own sources leave both out, having no fair finish time.
        club = ev("Soul Train House Party", "Albert Hall Manchester", "2027-03-06", "19:00")
        gig = ev("Marlowe & Finch plus special guests", "The Bridgewater Hall", "2027-01-28", "19:00")
        self.assertEqual(rows(club, gig), [])
        # What used to be published for them: rough guesses of 23:00 and 21:15.
        with mock.patch.object(tm, "OWN_SOURCE", frozenset()):
            self.assertEqual(rows(club, gig), [
                ["Marlowe & Finch, Bridgewater Hall", "deansgate", "2027-01-28", "21:15", 0.45, 0, "Bridgewater Hall, Manchester"],
                ["Soul Train House Party, Albert Hall", "deansgate", "2027-03-06", "23:00", 0.4, 0]])

    def test_such_a_venue_still_counts_as_one_we_know(self):
        # A reply holding only these venues is a healthy reply with nothing for us, not a broken one.
        only = [ev("Evening Gig", "Parr Hall"), ev("Evening Play", "Stockport Plaza", seg="Arts & Theatre", genre="Theatre")]
        self.assertEqual(SRC.parse([page(only)], NOW), {"FOUND": []})
        with self.assertRaises(core.Bad):
            SRC.parse([page([ev("Open Mic Night", "The Brass Kettle")])], NOW)
        # Their listings are not ours to judge, so they never set off the "many listings have no usable type" note.
        out = SRC.parse([page([ANCHOR] + [ev("Trade Fair %d" % i, "Manchester Central", hm="10:00", seg="Miscellaneous")
                                          for i in range(5)])], NOW)
        self.assertEqual(out, {"FOUND": [ANCHOR_ROW]})

    def test_other_venues_are_untouched(self):
        self.assertEqual(rows(ev("Evening Gig", "O2 Apollo Manchester", hm="19:00")),
                         [["Evening Gig, O2 Apollo", "picc", "2027-02-10", "22:45", 0.5, 0]])


class Tonight(unittest.TestCase):
    """A show stays in our rows until it is over, so the updater never has to guess why a row went missing."""
    SHOW = ev("Tonight's Band", "Co-op Live", "2026-12-29", "19:00")
    ROW = ["Tonight's Band, Co-op Live", "etihad", "2026-12-29", "22:45", 0.72, 0]

    def at(self, day, h, m, *listings):
        return rows(*listings, now=D.datetime(2026, 12, day, h, m, tzinfo=core.UTC))

    def test_listed_all_evening_and_gone_after_midnight(self):
        for h, m in ((9, 26), (17, 26), (19, 0), (21, 26), (22, 44), (22, 45), (23, 59)):
            self.assertEqual(self.at(29, h, m, self.SHOW), [self.ROW], (h, m))
        self.assertEqual(self.at(30, 0, 0, self.SHOW), [])
        self.assertEqual(self.at(30, 1, 26, self.SHOW), [])

    def test_called_off_on_the_day_goes_at_once(self):
        # The feed still lists the show, marked cancelled: our rows drop it at that very run.
        off = ev("Tonight's Band", "Co-op Live", "2026-12-29", "19:00", status="cancelled")
        renamed = ev("CANCELLED - Tonight's Band", "Co-op Live", "2026-12-29", "19:00")
        for e in (off, renamed):
            self.assertEqual(self.at(29, 17, 26, e), [])

    def test_the_search_starts_at_midnight_yesterday_uk_time(self):
        asked = []

        def get(url, **kw):
            asked.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)))
            return page([ANCHOR])

        for now, start, end in (
                (D.datetime(2026, 12, 29, 21, 26, tzinfo=core.UTC), "2026-12-28T00:00:00Z", "2027-10-26T21:26:00Z"),
                # 00:30 on 1 July in Britain: yesterday is 30 June, and its midnight is 23:00 UTC on the 29th.
                (D.datetime(2027, 6, 30, 23, 30, tzinfo=core.UTC), "2027-06-29T23:00:00Z", "2028-04-26T23:30:00Z")):
            del asked[:]
            with mock.patch.object(core, "utcnow", return_value=now), mock.patch.object(tm, "get", get), \
                    mock.patch.object(tm.time, "sleep"):
                SRC.fetch({"TICKETMASTER_KEY": "k" * 32})
            self.assertEqual({q["startDateTime"] for q in asked}, {start})
            self.assertEqual({q["endDateTime"] for q in asked}, {end})
            self.assertEqual(len(asked), 3)


class Tidying(unittest.TestCase):
    def test_long_names_lose_the_tour(self):
        long = "Harbour Lights Orchestra - The Twenty Years of Electric Dreams Anniversary Tour"
        self.assertEqual(rows(ev(long))[0][0], "Harbour Lights Orchestra, Co-op Live")
        self.assertEqual(rows(ev("Harbour Lights Orchestra: The Twenty Years of Electric Dreams Anniversary Tour"))[0][0],
                         "Harbour Lights Orchestra, Co-op Live")
        # 60 characters or fewer: left exactly as listed.
        self.assertEqual(rows(ev("Dev Malik: Slightly Overdressed"))[0][0], "Dev Malik: Slightly Overdressed, Co-op Live")
        self.assertEqual(rows(ev("Harbour Lights - Electric Dreams"))[0][0], "Harbour Lights - Electric Dreams, Co-op Live")

    def test_support_acts_are_dropped(self):
        for name in ("Marlowe & Finch plus special guests", "Marlowe & Finch + Support", "Marlowe & Finch with special guest Ada Wren",
                     "Marlowe & Finch & Guests", "Marlowe & Finch, plus support acts TBA", "Marlowe & Finch w/ special guests"):
            self.assertEqual(rows(ev(name))[0][0], "Marlowe & Finch, Co-op Live", name)
        self.assertEqual(rows(ev("An Evening with Ada Wren"))[0][0], "An Evening with Ada Wren, Co-op Live")

    def test_text_is_made_safe(self):
        r = rows(ev("  <b>Ada\u2019s</b>\n Big  Night  "))[0]
        self.assertEqual(r[0], "Ada's Big Night, Co-op Live")
        self.assertEqual(rows(ev("Marlowe &amp; Finch"))[0][0], "Marlowe & Finch, Co-op Live")
        r = rows(ev("Very Long Name " * 20))[0]
        self.assertLessEqual(len(r[0]), 120)
        self.assertTrue(core.ok_found(r, core.uk(NOW).date()))
        # The venue is not said twice.
        self.assertEqual(rows(ev("Christmas at Co-op Live"))[0][0], "Christmas at Co-op Live")

    def test_one_row_per_venue_per_evening(self):
        got = rows(ev("Sister Meridian + support", "AO Arena", "2027-05-05"), ev("Sister Meridian", "AO Arena", "2027-05-05", "18:00"),
                   ev("Sister Meridian: Extra Seats Released", "AO Arena", "2027-05-05", hm=None))
        self.assertEqual(got, [["Sister Meridian, AO Arena", "vic", "2027-05-05", "22:45", 0.7, 0]])
        # Matinee and evening of one show: the evening house is the row.
        kw = dict(venue="Palace Theatre Manchester", day="2027-05-06", seg="Arts & Theatre", genre="Theatre")
        got = rows(ev("The Clockmaker's Daughter", hm="19:30", **kw), ev("The Clockmaker's Daughter", hm="14:30", **kw))
        self.assertEqual([r[3] for r in got], ["22:05"])
        # Two different things at one venue, hours apart, are both real.
        got = rows(ev("Kids Show", hm="11:00", **kw), ev("Evening Play", hm="19:30", **kw))
        self.assertEqual(sorted(r[3] for r in got), ["13:35", "22:05"])
        # The same act at two venues on one night stays as two rows.
        self.assertEqual(len(rows(ev("Twin Act", "AO Arena", "2027-05-07"), ev("Twin Act", "Co-op Live", "2027-05-07"))), 2)

    def test_same_listing_twice(self):
        a = ev("Halcyon Drive", "O2 Apollo Manchester", "2027-04-17")
        out = SRC.parse([page([ANCHOR, a], 0, 2, 3), page([dict(a)], 1, 2, 3)], NOW)["FOUND"]
        self.assertEqual(out, [ANCHOR_ROW, ["Halcyon Drive, O2 Apollo", "picc", "2027-04-17", "22:45", 0.5, 0]])


class EndTimes(unittest.TestCase):
    def one(self, end, venue="Co-op Live", hm="18:30"):
        return rows(ev("Signal Fires", venue, "2027-03-01", hm, end=end))[0]

    def test_published_end_time(self):
        self.assertEqual(self.one({"localDate": "2027-03-01", "localTime": "22:15:00", "dateTime": "2027-03-01T22:15:00Z"}),
                         ["Signal Fires, Co-op Live", "etihad", "2027-03-01", "22:15", 0.72, 1])
        self.assertEqual(self.one({"localDate": "2027-03-01", "localTime": "23:00:00"})[3:6], ["23:00", 0.72, 1])
        # A venue with no published curfew: a late listed end is taken as it stands.
        self.assertEqual(self.one({"localDate": "2027-03-01", "localTime": "23:20:00"}, venue="O2 Apollo Manchester"),
                         ["Signal Fires, O2 Apollo", "picc", "2027-03-01", "23:20", 0.5, 1])

    def test_end_time_after_the_venue_curfew_is_left_out(self):
        # Co-op Live and AO Arena publish a 23:00 curfew. A listing that says later is wrong, or the
        # night is something unusual: either way neither time can be trusted, so there is no row.
        for end in ({"localDate": "2027-03-01", "localTime": "23:20:00"}, {"localDate": "2027-03-02", "localTime": "02:00:00"}):
            self.assertEqual(rows(ev("Signal Fires", "Co-op Live", "2027-03-01", "18:30", end=end)), [], end)
            self.assertEqual(rows(ev("Signal Fires", "AO Arena", "2027-03-01", "18:30", end=end)), [], end)

    def test_note_when_a_listed_end_time_is_used(self):
        end = {"localDate": "2027-03-01", "localTime": "22:15:00"}
        out = SRC.parse([page([ANCHOR, ev("Signal Fires", "Co-op Live", "2027-03-01", "18:30", end=end)])], NOW)
        self.assertEqual(out["_notes"], [tm.LISTED_END])
        self.assertNotIn("_notes", SRC.parse([page([ANCHOR])], NOW))

    def test_end_times_not_to_trust(self):
        guess = ["22:45", 0.72, 0]
        for end in ({"localDate": "2027-03-01", "localTime": "22:15:00", "approximate": True},
                    {"localDate": "2027-03-01", "localTime": "22:15:00", "noSpecificTime": True},
                    {"localDate": "2027-03-01", "localTime": "23:59:00"},            # a filler value
                    {"localDate": "2027-03-02", "localTime": "00:00:00"},
                    {"localDate": "2027-03-01", "localTime": "18:45:00"},            # a 15 minute show
                    {"localDate": "2027-03-03", "localTime": "22:00:00"},            # two days later
                    {"localDate": "2027-03-02", "localTime": "06:10:00"},            # next day, but after 6am
                    {"localDate": "2027-03-01", "localTime": "22:15:00", "dateTime": "2027-03-01T20:15:00Z"},
                    {"localTime": "22:15:00"}, {"localDate": "2027-03-01"}, "22:15", None):
            self.assertEqual(self.one(end)[3:6], guess, end)
        # No start time means no way to sanity-check the end.
        self.assertEqual(self.one({"localDate": "2027-03-01", "localTime": "22:15:00"}, hm=None)[3:6], guess)


class BadReplies(unittest.TestCase):
    def bad(self, raw, word):
        with self.assertRaises(core.Bad) as c:
            SRC.parse(raw, NOW)
        self.assertIn(word, str(c.exception))

    def test_nothing_or_not_json(self):
        self.bad([], "no Ticketmaster replies")
        self.bad(None, "no Ticketmaster replies")
        self.bad([b""], "not JSON")
        self.bad([b"<!DOCTYPE html><html><body><h1>503 Service Unavailable</h1></body></html>"], "not JSON")
        self.bad([page([ANCHOR]), b"<html>Too many requests</html>"], "reply 2 is not JSON")
        self.bad([None], "not JSON")

    def test_error_messages_from_the_service(self):
        self.bad([b'{"fault":{"faultstring":"Rate limit quota violation","detail":{"errorcode":"policies.ratelimit.QuotaViolation"}}}'], "error message")
        self.bad([b'{"errors":[{"code":"DIS1035","detail":"API Limits Exceeded","status":"400"}]}'], "error message")
        self.bad([b"[]"], "error message")
        self.bad([b'{"_embedded":{"events":[]}}'], "no page details")
        self.bad([b'{"page":{"size":200,"totalElements":"many","totalPages":1,"number":0}}'], "odd page details")
        self.bad([b'{"page":{"size":200,"totalElements":40,"totalPages":1,"number":0}}'], "lists none")
        self.bad([b'{"page":{"size":200,"totalElements":40,"totalPages":1,"number":0},"_embedded":{"events":{"a":1}}}'], "lists none")
        # A page past the end of a search has no list, which is fine; one with a broken list is not.
        self.bad([page([ANCHOR]), b'{"page":{"size":200,"totalElements":40,"totalPages":2,"number":3},"_embedded":[1]}'], "reply 2 says it has events")
        out = SRC.parse([page([ANCHOR]), b'{"page":{"size":200,"totalElements":40,"totalPages":2,"number":3}}'], NOW)
        self.assertEqual(out["FOUND"], [ANCHOR_ROW])

    def test_empty_is_not_healthy(self):
        # Greater Manchester always has listings, so a reply with none is a fault, not news.
        self.bad([page([]), page([]), page([])], "reply 1 is a search with nothing in it")
        # One place coming back empty must not wipe that place's rows while the others carry on.
        self.bad([page([ANCHOR]), page([]), page([ANCHOR])], "reply 2 is a search with nothing in it")
        self.bad([page([ANCHOR]), b'{"page":{"size":200,"totalElements":0,"totalPages":0,"number":0},"_embedded":{"events":[]}}'],
                 "reply 2 is a search with nothing in it")
        self.bad([page(["text", 7, None])], "venue we know")
        self.bad([page([ev("Open Mic Night", "The Brass Kettle"), ev("Quiz", "The Brass Kettle")])], "venue we know")

    def test_search_by_place_no_longer_working(self):
        # If the service ever ignores the place asked for, the reply is the whole country: refuse it.
        london = [ev(f"London Show {i}", "The Dome", "2027-02-%02d" % (i + 1), place=("London", "51.503", "0.003")) for i in range(12)]
        self.bad([page([ANCHOR] + london, 0, 30, 6000)], "12 of 13 Ticketmaster events are far from the three places")
        # A few strays, or listings with no map position at all, are fine.
        nowhere = [ev(f"No Position {i}", "Somewhere", place=("Leeds", None, None)) for i in range(5)]
        out = SRC.parse([page([ANCHOR, ev("Second Band", "AO Arena", "2027-03-04")] + london[:1] + nowhere)], NOW)
        self.assertEqual(len(out["FOUND"]), 2)

    def test_junk_values_never_crash_the_reader(self):
        junk = [None, 0, True, 1.5, "", "x", [], {}, [1], {"a": 1}, "9999-12-31T23:59:59-23:00", float("nan"), 10 ** 30, "A" * 5000]
        today = core.uk(NOW).date()
        for field in ("name", "id", "test", "dates", "classifications", "_embedded"):
            for j in junk:
                e = ev("Signal Fires", "AO Arena", "2027-03-01")
                e[field] = j
                out = SRC.parse([page([ANCHOR, ev("Second Band", "AO Arena", "2027-03-04"), e])], NOW)
                self.assertTrue(all(core.ok_found(r, today) for r in out["FOUND"]), (field, j))
        for part, field in (("start", "localDate"), ("start", "localTime"), ("start", "dateTime"), ("start", "timeTBA"),
                            ("status", "code"), ("end", "localTime"), ("end", "localDate"), ("end", "dateTime")):
            for j in junk:
                e = ev("Signal Fires", "AO Arena", "2027-03-01", end={"localDate": "2027-03-01", "localTime": "22:15:00"})
                e["dates"][part][field] = j
                out = SRC.parse([page([ANCHOR, e])], NOW)
                self.assertTrue(all(core.ok_found(r, today) for r in out["FOUND"]), (part, field, j))
        for field in ("name", "city", "location"):
            for j in junk:
                e = ev("Signal Fires", "AO Arena", "2027-03-01")
                e["_embedded"]["venues"][0][field] = j
                out = SRC.parse([page([ANCHOR, e])], NOW)
                self.assertTrue(all(core.ok_found(r, today) for r in out["FOUND"]), (field, j))

    def test_mostly_broken_listings(self):
        broken = [{"id": "x1"}, {"id": "x2", "name": "No venue", "dates": {"start": {}}}, {"id": "x3", "name": 7}, "text"]
        self.bad([page([ANCHOR] + broken)], "missing a name, venue or date")
        # A few odd ones among good ones are skipped quietly.
        out = SRC.parse([page([ANCHOR, ev("Second Band", "AO Arena", "2027-03-04")] + broken[:1])], NOW)
        self.assertEqual(len(out["FOUND"]), 2)

    def test_healthy_but_nothing_to_list(self):
        # Known venues are in the reply, but everything there is called off: an empty list is right.
        out = SRC.parse([page([ev("Cinder Road", status="canceled"), ev("Violet Hour", "AO Arena", status="postponed")])], NOW)
        self.assertEqual(out, {"FOUND": []})


class Limits(unittest.TestCase):
    def test_cap_keeps_the_nearest_and_the_biggest(self):
        start = D.date(2026, 12, 30)
        many = []
        for i in range(290):
            day = (start + D.timedelta(days=i)).isoformat()
            many.append(ev(f"Arena Act {i}", "Co-op Live", day))
            many.append(ev(f"Hall Act {i}", "O2 Apollo Manchester", day))
        out = SRC.parse([page(many)], NOW)
        got = out["FOUND"]
        self.assertEqual(len(got), tm.MAX_ROWS)
        self.assertEqual(out["_notes"], [tm.TOO_MANY])
        today = core.uk(NOW).date()
        self.assertTrue(all(core.ok_found(r, today) for r in got))
        self.assertEqual(len({core.key(r) for r in got}), tm.MAX_ROWS)
        edge = (today + D.timedelta(days=tm.NEAR_DAYS)).isoformat()
        near = [r for r in got if r[2] <= edge]
        self.assertEqual(len(near), 2 * tm.NEAR_DAYS)                              # every show in the next weeks, both venues
        self.assertEqual(sum(r[1] == "etihad" for r in got), 290)                  # every arena night
        self.assertEqual(got[0][:3], ["Arena Act 0, Co-op Live", "etihad", "2026-12-30"])
        # The small hall's furthest dates are what gets dropped.
        self.assertEqual(max(r[2] for r in got if r[1] == "picc"), (start + D.timedelta(days=209)).isoformat())

    def test_note_when_the_request_limit_cut_a_search_short(self):
        a, b = ev("Act A", "AO Arena", "2027-04-01"), ev("Act B", "AO Arena", "2027-04-02")
        cut = lambda pages: SRC.parse(pages, NOW).get("_notes")
        self.assertIsNone(cut([page([ANCHOR, a], 0, 2, 3), page([b], 1, 2, 3)]))
        self.assertEqual(cut([page([ANCHOR, a], 0, 2, 3)]), [tm.CUT_SHORT])                      # stopped after page 1 of 2
        self.assertEqual(cut([page([ANCHOR, a], 0, 3, 5), page([b], 0, 1, 1)]), [tm.CUT_SHORT])   # next area began early
        # Page 5 of many, then a fresh search from the last date: that is the normal way past the paging limit.
        deep = [page([ANCHOR if n == 0 else ev(f"Act {n}", "AO Arena", "2027-04-%02d" % (n + 3))], n, 9, 1700) for n in range(5)]
        self.assertIsNone(cut(deep + [page([b], 0, 1, 1)]))
        # ...unless fetch says it had to give up there.
        self.assertEqual(cut(deep + [page([b], 0, 1, 1), tm.STOPPED_EARLY]), [tm.CUT_SHORT])


class Fetch(unittest.TestCase):
    """fetch() with the web call and the pause swapped out, so no request is ever made."""
    KEY = "sEcReT+key/1234567890"

    def setUp(self):
        self.real = (tm.get, tm.time.sleep)
        self.urls, self.sleeps = [], []
        tm.time.sleep = self.sleeps.append
        clock = mock.patch.object(core, "utcnow", return_value=NOW)   # never the real clock
        clock.start()
        self.addCleanup(clock.stop)

    def tearDown(self):
        tm.get, tm.time.sleep = self.real

    def serve(self, total_pages_for):
        """A fake service: total_pages_for(latlong, startDateTime) says how many pages that search has."""
        def get(url, **kw):
            self.urls.append(url)
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            n = int(q["page"])
            day = D.datetime(2027, 1, 1, 19, 0, tzinfo=core.UTC) + D.timedelta(days=len(self.urls))
            e = ev("Act", "AO Arena", day.strftime("%Y-%m-%d"))
            return page([e], n, total_pages_for(q["latlong"], q["startDateTime"]), 999)
        tm.get = get

    def query(self, i):
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.urls[i]).query))

    def test_one_request_per_area_when_everything_fits(self):
        self.serve(lambda where, since: 1)
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(raw), 3)
        self.assertTrue(all(isinstance(b, bytes) for b in raw))
        self.assertEqual([self.query(i)["latlong"] for i in range(3)], ["53.48,-2.24", "53.41,-2.98", "53.82,-3.05"])
        self.assertEqual([self.query(i)["radius"] for i in range(3)], ["14", "8", "6"])
        q = self.query(0)
        self.assertTrue(self.urls[0].startswith("https://app.ticketmaster.com/discovery/v2/events.json?"))
        self.assertEqual((q["apikey"], q["countryCode"], q["size"], q["page"], q["sort"], q["unit"]),
                         (self.KEY, "GB", "200", "0", "date,asc", "miles"))
        # From midnight yesterday to 301 days ahead, in the form the service asks for.
        self.assertEqual((q["startDateTime"], q["endDateTime"]), ("2026-12-28T00:00:00Z", "2027-10-26T12:00:00Z"))
        self.assertEqual(self.sleeps, [tm.PAUSE, tm.PAUSE])          # a pause between requests, none before the first
        self.assertGreaterEqual(tm.PAUSE, 0.3)
        SRC.parse(raw, NOW)                                          # and what comes back is readable

    def test_paging_stays_inside_the_limits(self):
        self.serve(lambda where, since: 500)                         # far more than can ever be read
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(self.urls), sum(a[3] for a in tm.AREAS))
        self.assertLessEqual(len(self.urls), tm.MAX_CALLS)
        self.assertLess(tm.MAX_CALLS, 40)
        self.assertEqual(len(self.sleeps), len(self.urls) - 1)
        self.assertEqual(raw[-1], tm.STOPPED_EARLY)                  # fetch says it could not read everything
        self.assertEqual(len(raw), len(self.urls) + 1)
        for i in range(len(self.urls)):
            q = self.query(i)
            self.assertLess(int(q["size"]) * int(q["page"]), 1000)   # the documented deep-paging limit
        # After page 5 the next search starts from the last show seen, not from the beginning again.
        self.assertEqual([self.query(i)["page"] for i in range(7)], ["0", "1", "2", "3", "4", "0", "1"])
        self.assertGreater(self.query(5)["startDateTime"], self.query(4)["startDateTime"])
        self.assertEqual(self.query(5)["startDateTime"], "2027-01-06T19:00:00Z")
        self.assertEqual(SRC.parse(raw, NOW)["_notes"], [tm.CUT_SHORT])

    def test_no_marker_when_everything_was_read(self):
        self.serve(lambda where, since: 3)
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(self.urls), 9)
        self.assertNotIn(tm.STOPPED_EARLY, raw)
        self.assertNotIn("_notes", SRC.parse(raw, NOW))

    def test_stuck_paging_is_reported_even_on_the_last_page_allowed(self):
        # No listing gives a world time, so there is no "last show seen" to start a new search from.
        untimed = ev("Act", "AO Arena", "2027-03-05", utc=None)
        def get(url, **kw):
            self.urls.append(url)
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            return page([untimed], int(q["page"]), 9, 1700)
        tm.get = get
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        # Five pages for each place (fewer where the allowance is smaller), then it gives up.
        self.assertEqual(len(self.urls), sum(min(a[3], tm.LAST_PAGE + 1) for a in tm.AREAS))
        self.assertEqual([self.query(i)["page"] for i in range(6)], ["0", "1", "2", "3", "4", "0"])
        self.assertNotEqual(self.query(5)["latlong"], self.query(4)["latlong"])
        self.assertEqual(raw[-1], tm.STOPPED_EARLY)
        self.assertEqual(SRC.parse(raw, NOW)["_notes"], [tm.CUT_SHORT])
        # The marker alone is not a reply.
        with self.assertRaises(core.Bad):
            SRC.parse([tm.STOPPED_EARLY], NOW)

    def test_a_date_beyond_the_search_is_never_used_as_a_new_starting_point(self):
        # One listing with a nonsense date years ahead must not make the next search skip everything before it.
        odd = ev("Act", "AO Arena", "2031-01-01")
        def get(url, **kw):
            self.urls.append(url)
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            return page([ANCHOR, odd], int(q["page"]), 9, 1700)
        tm.get = get
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(self.urls), sum(min(a[3], tm.LAST_PAGE + 1) for a in tm.AREAS))
        self.assertEqual(len({self.query(i)["startDateTime"] for i in range(len(self.urls))}), 1)
        self.assertEqual(raw[-1], tm.STOPPED_EARLY)

    def test_an_empty_search_stops_the_run_and_is_refused(self):
        # Manchester answers, Liverpool comes back empty: no more requests, and parse keeps the last good rows.
        def get(url, **kw):
            self.urls.append(url)
            return page([ANCHOR]) if len(self.urls) == 1 else page([])
        tm.get = get
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(self.urls), 2)
        with self.assertRaises(core.Bad) as c:
            SRC.parse(raw, NOW)
        self.assertIn("reply 2 is a search with nothing in it", str(c.exception))

    def test_a_failed_request_fails_the_whole_fetch(self):
        # No retry and no half-read result: one failure and the run keeps its last good rows.
        def get(url, **kw):
            self.urls.append(url)
            if len(self.urls) == 2:
                raise IOError("HTTP 429 from app.ticketmaster.com")
            return page([ANCHOR])
        tm.get = get
        with self.assertRaises(IOError) as c:
            SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(self.urls), 2)
        self.assertIn("HTTP 429", str(c.exception))

    def test_a_reply_that_is_not_listings_stops_the_run(self):
        tm.get = lambda url, **kw: self.urls.append(url) or b"<html>maintenance</html>"
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertEqual(len(self.urls), 1)
        with self.assertRaises(core.Bad):
            SRC.parse(raw, NOW)

    def test_the_key_never_appears_in_an_error(self):
        for key in (self.KEY, "key with spaces & signs=1234"):
            def boom(url, **kw):
                raise ValueError(f"could not open {url} (key {key}) {urllib.parse.quote(key, safe='')} {urllib.parse.quote_plus(key)}")
            tm.get = boom
            with self.assertRaises(IOError) as c:
                SRC.fetch({"TICKETMASTER_KEY": key})
            msg = str(c.exception)
            self.assertNotIn(key, msg)
            self.assertNotIn(urllib.parse.quote(key, safe=""), msg)
            self.assertNotIn(urllib.parse.quote_plus(key), msg)
            self.assertNotIn("apikey", msg)
            self.assertIsNone(c.exception.__cause__)
            self.assertTrue(c.exception.__suppress_context__)

    def test_the_key_is_not_in_what_fetch_returns(self):
        self.serve(lambda where, since: 1)
        raw = SRC.fetch({"TICKETMASTER_KEY": self.KEY})
        self.assertNotIn(self.KEY.encode(), b"".join(raw))
        self.assertNotIn(self.KEY, json.dumps(SRC.parse(raw, NOW)))

    def test_stray_spaces_round_the_key_are_dropped(self):
        self.serve(lambda where, since: 1)
        SRC.fetch({"TICKETMASTER_KEY": " " + self.KEY + "\n"})
        self.assertEqual(self.query(0)["apikey"], self.KEY)

    def test_no_key_no_request(self):
        tm.get = lambda url, **kw: self.fail("must not be called")
        with self.assertRaises(KeyError):
            SRC.fetch({})


if __name__ == "__main__":
    unittest.main()
