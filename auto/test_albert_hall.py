"""Checks for the Albert Hall source. No network: the saved sample and small made-up replies only.

The saved sample (samples/albert_hall.json) is the venue's real reply of 29 December 2026
with the marketing text, pictures and ticket links blanked out.
"""
import datetime as D
import json
import unittest

from . import core
from .src_albert_hall import AlbertHall, DAYS_AHEAD, MAX_ROWS

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)      # a winter Tuesday
SUMMER = D.datetime(2027, 6, 1, 12, 0, tzinfo=core.UTC)     # British Summer Time


def ev(title, start, types=("Gigs",), **extra):
    """One listing in the venue's layout."""
    e = {"ID": 1, "post_title": title, "post_type": "event", "event_start": start,
         "event_type": [{"term_id": 9, "name": t, "slug": t.lower()} for t in types],
         "event_venue": None, "event_buy_text": "Book Tickets", "event_availability": "on-sale",
         "event_is_sold_out": False}
    e.update(extra)
    return e


def reply(*events, last_page=1):
    return json.dumps({"data": list(events), "meta": {"current_page": 1, "last_page": last_page,
                                                     "per_page": 1000, "total": len(events)},
                       "filters": {}}).encode()


# A gig too far ahead to give a row. The source refuses a list with no gig in it at all,
# so the small made-up replies carry this one.
ANCHOR = ev("Far-off gig", "2029-06-01T19:00:00")


def rows(*events, now=NOW):
    return AlbertHall().parse(reply(*events, ANCHOR), now)["FOUND"]


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = AlbertHall()
        self.out = self.src.parse(self.src.sample(), NOW)

    def test_exact_rows(self):
        found = self.out["FOUND"]
        # 29 evening shows pass the other rules; two of them are comedy and are left out.
        self.assertEqual(len(found), 27)
        # Gigs: 23:00, like the hand-made rows.
        self.assertEqual(found[0], ["The Milk Carton Kids, Albert Hall", "deansgate", "2027-01-16", "23:00", 0.4, 0])
        self.assertEqual({r[3] for r in found}, {"23:00"})
        self.assertIn(["Jake Bugg, Albert Hall", "deansgate", "2027-02-06", "23:00", 0.4, 0], found)
        self.assertIn(["Jake Bugg, Albert Hall", "deansgate", "2027-02-07", "23:00", 0.4, 0], found)
        self.assertIn(["Café del Mar Classical, Albert Hall", "deansgate", "2027-04-11", "23:00", 0.4, 0], found)
        self.assertEqual(found[-1], ["Deryck Whibley, Albert Hall", "deansgate", "2027-04-27", "23:00", 0.4, 0])

    def test_rows_pass_the_site_checks(self):
        today = core.uk(NOW).date()
        for r in self.out["FOUND"]:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, "the venue never publishes a finish time")

    def test_left_out_of_the_sample(self):
        names = " | ".join(r[0] for r in self.out["FOUND"])
        for gone in ("Stephen Lynch",         # comedy, 15 January: the listed time is doors
                     "Matt Mathews",          # comedy, 17 March
                     "Joel Corry",            # club night, 9pm
                     "Fool's Paradise",       # daytime club event
                     "Craig Charles",         # club night that starts at 7pm
                     "La Discoth",            # club night
                     "Orna Guralnik",         # book launch: no fair finish estimate
                     "Sophie McCartney",      # starts at noon
                     "Hope of the States",    # promoted by the venue but held in another room
                     "Ninajirachi",           # early and late show on one evening
                     "Rebecca Black"):        # 1 May: more than 120 days away
            self.assertNotIn(gone, names)

    def test_sorted_by_day_and_within_the_window(self):
        found = self.out["FOUND"]
        self.assertEqual(found, sorted(found, key=lambda r: (r[2], r[3], r[0])))
        self.assertLessEqual(len(found), MAX_ROWS)
        last = (core.uk(NOW).date() + D.timedelta(days=DAYS_AHEAD)).isoformat()
        self.assertTrue(all("2026-12-29" <= r[2] <= last for r in found))

    def test_same_input_same_output(self):
        raw = self.src.sample()
        again = self.src.parse(raw, NOW)
        self.assertEqual(core.key(self.out), core.key(again))
        doc = json.loads(raw)
        doc["data"].reverse()
        self.assertEqual(core.key(self.out), core.key(self.src.parse(json.dumps(doc).encode(), NOW)))


class Times(unittest.TestCase):
    def test_winter(self):
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00")),
                         [["Band, Albert Hall", "deansgate", "2027-01-20", "23:00", 0.4, 0]])
        # Any doors time from 6pm to 8pm gives the same finish.
        self.assertEqual(rows(ev("Band", "2027-01-20T19:30:00")),
                         [["Band, Albert Hall", "deansgate", "2027-01-20", "23:00", 0.4, 0]])

    def test_summer_time(self):
        # Times without a zone are already UK clock time, summer or winter.
        row = [["Band, Albert Hall", "deansgate", "2027-06-05", "23:00", 0.4, 0]]
        self.assertEqual(rows(ev("Band", "2027-06-05T19:30:00"), now=SUMMER), row)
        # If the venue ever sends a zone, it is honoured: 17:30 UTC is 18:30 in Manchester in June,
        # inside the 6pm to 8pm doors window. Read as plain 17:30 it would be left out as too early.
        for start in ("2027-06-05T17:30:00Z", "2027-06-05T17:30:00+00:00", "2027-06-05T18:30:00+01:00"):
            self.assertEqual(rows(ev("Band", start), now=SUMMER), row, start)
            # The time printed on the page is the Manchester one.
            self.assertEqual(rows(ev("Band", start, event_start_time="6.30PM"), now=SUMMER), row, start)
            self.assertEqual(rows(ev("Band", start, event_start_time="5.30PM"), now=SUMMER), [], start)
        # 19:30 UTC is 20:30 in Manchester: past the latest doors time, though plain 19:30 would pass.
        self.assertEqual(rows(ev("Band", "2027-06-05T19:30:00Z"), now=SUMMER), [])

    def test_today_is_the_uk_day(self):
        # 23:30 UTC on 4 June is already 5 June in Manchester.
        late = D.datetime(2027, 6, 4, 23, 30, tzinfo=core.UTC)
        got = rows(ev("Yesterday", "2027-06-04T19:00:00"), ev("Today", "2027-06-05T19:00:00"),
                   ev("Last day", "2027-10-03T19:00:00"), ev("Too far", "2027-10-04T19:00:00"), now=late)
        self.assertEqual([r[0] for r in got], ["Today, Albert Hall", "Last day, Albert Hall"])

    def test_midnight_boundary(self):
        # One minute into 1 February UK time (00:01 GMT): the gig of 31 January is yesterday's.
        just_after = D.datetime(2027, 2, 1, 0, 1, tzinfo=core.UTC)
        got = rows(ev("Last night", "2027-01-31T19:00:00"), ev("Tonight", "2027-02-01T19:00:00"), now=just_after)
        self.assertEqual(got, [["Tonight, Albert Hall", "deansgate", "2027-02-01", "23:00", 0.4, 0]])
        # One minute before midnight it is still today's.
        just_before = D.datetime(2027, 1, 31, 23, 59, tzinfo=core.UTC)
        got = rows(ev("Last night", "2027-01-31T19:00:00"), ev("Tonight", "2027-02-01T19:00:00"), now=just_before)
        self.assertEqual([r[2] for r in got], ["2027-01-31", "2027-02-01"])
        # A zoned time is moved to the UK day and clock: 04:00 on the 6th in Tokyo is 8pm on the 5th here.
        self.assertEqual(rows(ev("Zoned", "2027-06-06T04:00:00+09:00"), now=SUMMER),
                         [["Zoned, Albert Hall", "deansgate", "2027-06-05", "23:00", 0.4, 0]])

    def test_printed_time_must_agree(self):
        ok = ev("Band", "2027-01-20T19:00:00", event_start_date="Wed 20.01.27", event_start_time="7.00PM")
        self.assertEqual(len(rows(ok)), 1)
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", event_start_time="8.00PM")), [])
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", event_start_date="Thu 21.01.27")), [])


class LeftOut(unittest.TestCase):
    def test_club_nights(self):
        self.assertEqual(rows(ev("Club", "2027-01-20T19:00:00", ("Club",))), [])
        self.assertEqual(rows(ev("Club gig", "2027-01-20T19:00:00", ("Club", "Gigs"))), [])
        self.assertEqual(rows(ev("Late", "2027-01-20T21:00:00")), [])
        self.assertEqual(rows(ev("Late doors", "2027-01-20T20:30:00")), [])
        self.assertEqual(len(rows(ev("Eight o'clock doors", "2027-01-20T20:00:00"))), 1)
        # However the venue words the label, a club event is a club event.
        self.assertEqual(rows(ev("Club gig", "2027-01-20T19:00:00", ("Club Nights", "Gigs"))), [])
        self.assertEqual(rows(ev("Club gig", "2027-01-20T19:00:00", ("Gigs", "Clubs"))), [])
        self.assertEqual(rows(ev("Later", "2027-01-20T22:30:00", ("Gigs", "Students"))), [])

    def test_daytime(self):
        self.assertEqual(rows(ev("Day party", "2027-01-20T14:00:00")), [])
        # Doors before 6pm: an early show or an all-dayer, so 23:00 would be a bad guess.
        self.assertEqual(rows(ev("Early doors", "2027-01-20T16:00:00")), [])
        self.assertEqual(rows(ev("Early doors", "2027-01-20T17:30:00")), [])
        self.assertEqual(rows(ev("Six o'clock doors", "2027-01-20T18:00:00")),
                         [["Six o'clock doors, Albert Hall", "deansgate", "2027-01-20", "23:00", 0.4, 0]])

    def test_comedy(self):
        # The listed time is doors, so the usual comedy estimate would be 30 to 45 minutes early.
        for start in ("12:00", "16:00", "18:00", "19:00", "19:30", "20:00", "22:30"):
            self.assertEqual(rows(ev("Comic", f"2027-01-20T{start}:00", ("Comedy",))), [], start)
        self.assertEqual(rows(ev("Comic", "2027-01-20T19:00:00", ("Comedy", "Students"))), [])
        self.assertEqual(rows(ev("Comic", "2027-01-20T19:00:00", ("Stand-up Comedy",))), [])
        self.assertEqual(rows(ev("Comic", "2027-01-20T19:00:00", ("Gigs", "Stand-up Comedy"))), [])
        # One show listed twice at the same hour, once as a gig and once as comedy: nobody can say which it is.
        for a, b in (("Act", "Zed"), ("Zed", "Act")):
            self.assertEqual(rows(ev(a, "2027-01-20T19:00:00"), ev(b, "2027-01-20T19:00:00", ("Comedy",))), [])
        # Comedy on another evening, in another room or called off changes nothing for a gig.
        row = [["Band, Albert Hall", "deansgate", "2027-01-20", "23:00", 0.4, 0]]
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00"), ev("Comic", "2027-01-21T19:00:00", ("Comedy",))), row)
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00"),
                              ev("Comic", "2027-01-20T19:00:00", ("Comedy",), event_venue="YES")), row)
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00"),
                              ev("Comic - CANCELLED", "2027-01-20T19:00:00", ("Comedy",))), row)
        # A late comedy show after a gig still means the gig ends early.
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00"), ev("Comic", "2027-01-20T22:30:00", ("Comedy",))), [])

    def test_other_kinds_of_event(self):
        for types in (("Book Launches",), ("Podcast Live",), ("Screenings",), ("Other",), ("AH Presents",),
                      ("Students",), (), ("Gigs", "Comedy")):
            self.assertEqual(rows(ev("Thing", "2027-01-20T19:00:00", types)), [], types)
        self.assertEqual(len(rows(ev("Thing", "2027-01-20T19:00:00", ("Gigs", "Students")))), 1)

    def test_shows_in_other_rooms(self):
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", event_venue="YES")), [])
        self.assertEqual(len(rows(ev("Band", "2027-01-20T19:00:00", event_venue="Albert Hall"))), 1)
        # "AH Presents" is the label for shows the venue promotes elsewhere, even with no room named.
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", ("Gigs", "AH Presents"))), [])
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", event_venue=["Gorilla"])), [])

    def test_called_off(self):
        self.assertEqual(rows(ev("Band - CANCELLED", "2027-01-20T19:00:00")), [])
        self.assertEqual(rows(ev("POSTPONED: Band", "2027-01-20T19:00:00")), [])
        self.assertEqual(rows(ev("Band (rescheduled)", "2027-01-20T19:00:00")), [])
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", event_availability="cancelled")), [])
        self.assertEqual(rows(ev("Band", "2027-01-20T19:00:00", event_buy_text="Postponed")), [])
        # Sold out is not called off.
        self.assertEqual(len(rows(ev("Band", "2027-01-20T19:00:00", event_availability="sold-out"))), 1)
        self.assertEqual(len(rows(ev("Band", "2027-01-20T19:00:00", event_availability="waiting-list"))), 1)

    def test_outside_the_next_120_days(self):
        self.assertEqual(rows(ev("Past", "2026-12-28T19:00:00")), [])
        self.assertEqual(len(rows(ev("Tonight", "2026-12-29T19:00:00"))), 1)
        self.assertEqual(len(rows(ev("Day 120", "2027-04-28T19:00:00"))), 1)
        self.assertEqual(rows(ev("Day 121", "2027-04-29T19:00:00")), [])

    def test_early_and_late_show(self):
        got = rows(ev("Act", "2027-04-10T18:00:00"), ev("Act", "2027-04-10T22:30:00"))
        self.assertEqual(got, [])
        # A club night after a gig also means the gig ends early, however late the club night starts,
        # and even when it is listed under the next day's date.
        self.assertEqual(rows(ev("Act", "2027-04-10T19:00:00"), ev("Club", "2027-04-10T23:00:00", ("Club",))), [])
        self.assertEqual(rows(ev("Act", "2027-04-10T19:00:00"), ev("Club", "2027-04-10T23:30:00", ("Club",))), [])
        self.assertEqual(rows(ev("Act", "2027-04-10T19:00:00"), ev("Club", "2027-04-11T00:30:00", ("Club",))), [])
        # The next evening's gig is a different night.
        got = rows(ev("Act", "2027-04-10T19:00:00"), ev("Next", "2027-04-11T19:00:00"))
        self.assertEqual([r[2] for r in got], ["2027-04-10", "2027-04-11"])
        # A show in another room, or a cancelled one, changes nothing.
        got = rows(ev("Act", "2027-04-10T19:00:00"), ev("Other", "2027-04-10T22:00:00", event_venue="YES"),
                   ev("Off - cancelled", "2027-04-10T22:30:00"))
        self.assertEqual(got, [["Act, Albert Hall", "deansgate", "2027-04-10", "23:00", 0.4, 0]])

    def test_listed_twice(self):
        got = rows(ev("Act One", "2027-01-20T19:00:00"), ev("Act One and friends", "2027-01-20T19:00:00"))
        self.assertEqual(got, [["Act One, Albert Hall", "deansgate", "2027-01-20", "23:00", 0.4, 0]])

    def test_odd_records_are_skipped(self):
        got = rows(ev("Good", "2027-01-20T19:00:00"), ev("Better", "2027-01-21T19:00:00"),
                   ev("Best", "2027-01-22T19:00:00"), ev("No time", "soon"), {"post_title": 5}, "text",
                   ev("No title", "2027-01-23T19:00:00", post_title=None), ev("Types", "2027-01-24T19:00:00", event_type="Gigs"))
        self.assertEqual([r[0] for r in got], ["Good, Albert Hall", "Better, Albert Hall", "Best, Albert Hall"])


class Tidy(unittest.TestCase):
    def test_names(self):
        got = rows(ev("Guns &amp; Posies&#8217; <b>Big</b> Night", "2027-01-20T19:00:00"),
                   ev("Live at the Albert Hall", "2027-01-21T19:00:00"),
                   ev("x" * 300, "2027-01-22T19:00:00"))
        self.assertEqual(got[0][0], "Guns & Posies' Big Night, Albert Hall")
        self.assertEqual(got[1][0], "Live at the Albert Hall")
        self.assertLessEqual(len(got[2][0]), 120)
        for r in got:
            self.assertTrue(core.ROW_OK["FOUND"](r, core.uk(NOW).date()), r)

    def test_cap(self):
        start = D.date(2027, 1, 1)
        many = [ev(f"Band {i}", (start + D.timedelta(days=i)).isoformat() + "T19:00:00") for i in range(80)]
        got = rows(*many)
        self.assertEqual(len(got), MAX_ROWS)
        self.assertEqual(got[0][2], "2027-01-01")
        self.assertEqual(got[-1][2], "2027-03-01")

    def test_note_when_the_list_has_more_pages(self):
        out = AlbertHall().parse(reply(ev("Band", "2027-01-20T19:00:00"), last_page=2), NOW)
        self.assertEqual(len(out["_notes"]), 1)
        doc = json.loads(reply(ev("Band", "2027-01-20T19:00:00")))
        doc["meta"]["total"] = 57   # the venue says there are more events than it sent
        self.assertEqual(len(AlbertHall().parse(json.dumps(doc).encode(), NOW)["_notes"]), 1)
        self.assertNotIn("_notes", AlbertHall().parse(reply(ev("Band", "2027-01-20T19:00:00")), NOW))


class Broken(unittest.TestCase):
    def bad(self, raw):
        with self.assertRaises(core.Bad):
            AlbertHall().parse(raw, NOW)

    def test_not_the_feed(self):
        self.bad(b"")
        self.bad(b"<!DOCTYPE html><html><body><h1>503 Service Unavailable</h1></body></html>")
        self.bad(b"[]")
        self.bad(b"null")
        self.bad(b'{"code":"rest_no_route","message":"No route was found","data":{"status":404}}')
        self.bad(b'{"data":{"0":{}},"meta":{}}')
        self.bad(None)

    def test_empty_list(self):
        self.bad(reply())

    def test_nested_too_deep_to_read(self):
        self.bad(b"[" * 100000 + b"]" * 100000)

    def test_no_gigs_marked(self):
        # If the venue renames or drops its "Gigs" label, club nights cannot be told from gigs:
        # better to fail and keep the last good rows than to quietly empty the list.
        self.bad(reply(ev("Band", "2027-01-20T19:00:00", ("Live Music",)), ev("Comic", "2027-01-21T19:00:00", ("Comedy",))))
        self.bad(reply(ev("Band", "2027-01-20T19:00:00", ()), ev("Other", "2027-01-21T19:00:00", event_type=None)))

    def test_mostly_unreadable(self):
        self.bad(reply(ev("Good", "2027-01-20T19:00:00"), {"x": 1}, {"y": 2}))
        self.bad(reply(ev("A", "tomorrow"), ev("B", "next week")))

    def test_healthy_but_nothing_soon(self):
        # A full list with nothing in the next 120 days is not an error.
        self.assertEqual(rows(ev("Far off", "2027-11-13T19:00:00"), ev("Further", "2027-12-10T19:00:00")), [])
        out = AlbertHall().parse(reply(ev("Far off", "2027-11-13T19:00:00")), NOW)
        self.assertEqual(out, {"FOUND": []})


if __name__ == "__main__":
    unittest.main()
