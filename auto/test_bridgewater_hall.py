"""Checks for the Bridgewater Hall source. No network: the saved pages and small made-up pages only.

The saved pages (samples/bridgewater_hall_1.html to _3.html) are the venue's real what's-on
pages of 29 December 2026 with scripts, menus, pictures and the footer removed.
"""
import datetime as D
import unittest

from . import core
from . import src_bridgewater_hall as mod
from .src_bridgewater_hall import BridgewaterHall, MAX_ROWS, when

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)      # a winter Tuesday
SUMMER = D.datetime(2027, 7, 1, 12, 0, tzinfo=core.UTC)     # British Summer Time
GO = "Bridgewater Hall, Manchester"


def item(name, when_text, where="The Bridgewater Hall", sub="", label="", book="Book Tickets"):
    """One event block in the page's own layout."""
    place = f'''<p class="c-event-item__meta-item c-event-item__location">
                <i class="fas fa-map-marker-alt" aria-hidden="true"></i> {where}  </p>''' if where else ""
    note = f'<p class="c-label-note c-event-item__limited"><span><i class="fas"></i> {label}</span></p>' if label else ""
    return f'''
    <div class="c-event-item o-media">
      <figure class="c-event-item__img o-media__img fig"><a href="#"><img width="480" src="x.jpg" alt="{name}" /></a></figure>
      <div class="c-event-item__body o-media__body">
        <div class="c-event-item__heading-wrap">
          <h3 class="c-event-item__heading"><a href="https://www.bridgewater-hall.co.uk/whats-on/x/">{name}</a></h3>
          <div class="c-event-item__subheading">{sub}</div>
        </div>
        <div class="c-event-item__meta">
          <p class="c-event-item__meta-item c-event-item__datetime">{when_text}</p>
          {place}
        </div>
        <div class="c-event-item__cta">
          <a class="c-btn c-btn--primary c-btn--ghost" href="#">More Info</a>
          <a class="c-btn c-btn--book" href="#">{book}</a>
          {note}
        </div>
      </div>
    </div>'''


def page(*items, pages=1):
    """A what's-on page. pages: how many pages the listing says it has in all."""
    links = "".join(f'<a class="page-numbers" href="https://www.bridgewater-hall.co.uk/whats-on/page/{n}/">{n}</a>'
                    for n in range(2, pages + 1))
    return ('<!DOCTYPE html><html lang="en-GB"><head><title>What\'s on</title></head><body><main>'
            '<section class="c-event-listings"><div class="o-max">' + "".join(items) +
            '<div class="c-pagination"><span class="page-numbers current">1</span>' + links + '</div>'
            '</div></section></main></body></html>').encode()


def rows(*items, now=NOW):
    return BridgewaterHall().parse({"1": page(*items)}, now)["FOUND"]


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = BridgewaterHall()
        self.raw = self.src.sample()
        self.out = self.src.parse(self.raw, NOW)

    def test_three_pages_saved(self):
        self.assertEqual(sorted(self.raw), ["1", "2", "3"])
        self.assertEqual([len(mod.read_page(self.raw[n])) for n in "123"], [10, 10, 10])

    def test_exact_rows(self):
        found = self.out["FOUND"]
        # 17 concerts pass the other rules; two of them are films with live orchestra and are left out.
        self.assertEqual(len(found), 15)
        # Start plus 2 hours 15: 7.30pm, 8pm and 2pm starts.
        self.assertEqual(found[:3], [
            ["Hallé Orchestra - The Name's Bond, James Bond!, Bridgewater Hall", "deansgate", "2026-12-29", "21:45", 0.45, 0, GO],
            ["New Year's Eve 2026: Simply The Best, Bridgewater Hall", "deansgate", "2026-12-31", "22:15", 0.45, 0, GO],
            ["Snow White, Bridgewater Hall", "deansgate", "2027-01-02", "16:15", 0.45, 0, GO],
        ])
        # Two shows on one day, far enough apart to both stand.
        self.assertIn(["Snow White, Bridgewater Hall", "deansgate", "2027-01-02", "16:15", 0.45, 0, GO], found)
        self.assertIn(["The Nutcracker, Bridgewater Hall", "deansgate", "2027-01-02", "19:45", 0.45, 0, GO], found)
        self.assertEqual(found[-1], ["The Drifters, Bridgewater Hall", "deansgate", "2027-01-31", "21:45", 0.45, 0, GO])

    def test_rows_pass_the_site_checks(self):
        today = core.uk(NOW).date()
        for r in self.out["FOUND"]:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, "the page never gives a finish time")

    def test_left_out_of_the_sample(self):
        names = " | ".join(r[0] for r in self.out["FOUND"])
        for gone in ("George Robarts",        # 1pm Manchester Midday Music recital
                     "Sasha Canter",          # the same series
                     "Organ Tour", "Building Tour",
                     "Play The Organ",        # 2pm and 5.30pm sessions, not concerts
                     "Leila Josefowicz",      # at Hallé St Peter's, not in the hall
                     "606 Years of Reverb",   # at Manchester Cathedral
                     "Be Hear Now",
                     "Emeli Sand",            # pop concert with support acts: no fair estimate
                     "How to Train Your Dragon",   # film with live orchestra, 30 December 5pm
                     "There Will Be Blood",        # film with live orchestra, 30 January 8pm
                     "Legend of Korra"):      # last day on page 3 of 16: the rest of that day may be on page 4
            self.assertNotIn(gone, names)

    def test_sorted_and_capped(self):
        found = self.out["FOUND"]
        self.assertEqual(found, sorted(found, key=lambda r: (r[2], r[3], r[0])))
        self.assertLessEqual(len(found), MAX_ROWS)

    def test_same_input_same_output(self):
        self.assertEqual(core.key(self.out), core.key(self.src.parse(self.raw, NOW)))
        backwards = {n: self.raw[n] for n in ("3", "2", "1")}
        self.assertEqual(core.key(self.out), core.key(self.src.parse(backwards, NOW)))


class ReadingTheDate(unittest.TestCase):
    def test_good(self):
        self.assertEqual(when("Thursday 31 December 2026 8.00pm"), ("2026-12-31", "20:00"))
        self.assertEqual(when("Wednesday 6 January 2027 1.00pm"), ("2027-01-06", "13:00"))
        self.assertEqual(when("Friday 22 January 2027 11.15am"), ("2027-01-22", "11:15"))
        self.assertEqual(when("Saturday 10 July 2027 12.00pm"), ("2027-07-10", "12:00"))     # noon
        self.assertEqual(when("Sunday 3 January 2027 12.30am"), ("2027-01-03", "00:30"))     # just after midnight
        self.assertEqual(when("  Saturday  10 July 2027\n 7:30 PM "), ("2027-07-10", "19:30"))
        self.assertEqual(when("Saturday 10 July 2027 7pm"), ("2027-07-10", "19:00"))

    def test_bad(self):
        for text in ("", "Coming soon", "Saturday 10 July 2027", "10 July 2027 7.30pm",
                     "Friday 10 July 2027 7.30pm",            # 10 July 2027 is a Saturday
                     "Sunday 31 February 2027 7.30pm",
                     "Saturday 10 Juli 2027 7.30pm", "Saturday 10 July 2027 19.30",
                     "Saturday 10 July 2027 13.30pm", "Saturday 10 July 2027 7.75pm",
                     "Saturday 10 - Sunday 11 July 2027 7.30pm"):
            self.assertIsNone(when(text), text)


class Times(unittest.TestCase):
    def test_winter(self):
        self.assertEqual(rows(item("Winter Concert", "Thursday 14 January 2027 7.30pm")),
                         [["Winter Concert, Bridgewater Hall", "deansgate", "2027-01-14", "21:45", 0.45, 0, GO]])

    def test_summer_time(self):
        # The page shows UK clock time all year, so a July 7.30pm concert is still 19:30 to 21:45.
        self.assertEqual(rows(item("Summer Prom", "Saturday 10 July 2027 7.30pm"), now=SUMMER),
                         [["Summer Prom, Bridgewater Hall", "deansgate", "2027-07-10", "21:45", 0.45, 0, GO]])

    def test_today_is_the_uk_day(self):
        # 23:30 UTC on 9 July is already 10 July in Manchester.
        late = D.datetime(2027, 7, 9, 23, 30, tzinfo=core.UTC)
        got = rows(item("Yesterday", "Friday 9 July 2027 7.30pm"), item("Today", "Saturday 10 July 2027 7.30pm"),
                   item("Last day", "Sunday 7 November 2027 3.00pm"), item("Too far", "Monday 8 November 2027 7.30pm"),
                   now=late)
        self.assertEqual([(r[0], r[2], r[3]) for r in got],
                         [("Today, Bridgewater Hall", "2027-07-10", "21:45"),
                          ("Last day, Bridgewater Hall", "2027-11-07", "17:15")])

    def test_matinee(self):
        self.assertEqual(rows(item("Viennese New Year", "Saturday 9 January 2027 3.00pm")),
                         [["Viennese New Year, Bridgewater Hall", "deansgate", "2027-01-09", "17:15", 0.45, 0, GO]])


class LeftOut(unittest.TestCase):
    GOOD = item("Hallé Orchestra - Good Concert", "Thursday 14 January 2027 7.30pm")

    def only_good(self, *others):
        self.assertEqual([r[0] for r in rows(self.GOOD, *others)], ["Hallé Orchestra - Good Concert, Bridgewater Hall"])

    def test_other_rooms_and_buildings(self):
        self.only_good(item("Chamber Concert", "Saturday 23 January 2027 7.30pm", where="Hallé St Peter's"))
        self.only_good(item("Reverb", "Saturday 30 January 2027 7.30pm", where="Manchester Cathedral"))
        self.only_good(item("Recital", "Saturday 30 January 2027 7.30pm", where="The Bridgewater Hall Foyer"))
        self.only_good(item("No place given", "Saturday 30 January 2027 7.30pm", where=""))

    def test_tours_recitals_and_sessions(self):
        self.only_good(item("Public Organ Tour", "Tuesday 19 January 2027 2.30pm"))
        self.only_good(item("Public Building Tours", "Sunday 31 January 2027 3.15pm"))
        self.only_good(item("Play The Organ", "Tuesday 19 January 2027 5.30pm"))
        self.only_good(item("A Baritone", "Wednesday 6 January 2027 2.00pm", sub="<strong>Songs | Manchester Midday Music</strong>"))
        self.only_good(item("Pre-concert talk", "Thursday 21 January 2027 6.30pm"))
        self.only_good(item("Singing Workshop", "Saturday 23 January 2027 2.00pm"))
        # A concert tour is not a building tour.
        got = rows(item("Some Singer - The Farewell Tour", "Friday 22 January 2027 7.30pm"))
        self.assertEqual(len(got), 1)

    def test_too_early_or_too_late_in_the_day(self):
        self.only_good(item("Schools Concert", "Friday 15 January 2027 11.00am"))
        self.only_good(item("Lunch Recital", "Friday 15 January 2027 1.00pm"))
        self.only_good(item("Late Thing", "Friday 15 January 2027 9.00pm"))
        self.only_good(item("Midnight Thing", "Friday 15 January 2027 12.00am"))
        self.assertEqual(len(rows(item("Matinee", "Friday 15 January 2027 1.30pm"))), 1)

    def test_called_off(self):
        self.only_good(item("Big Concert", "Friday 15 January 2027 7.30pm", label="Cancelled"))
        self.only_good(item("Big Concert", "Friday 15 January 2027 7.30pm", book="Postponed"))
        self.only_good(item("Big Concert - RESCHEDULED", "Friday 15 January 2027 7.30pm"))
        self.only_good(item("Big Concert", "Friday 15 January 2027 7.30pm", sub="This event has been cancelled"))
        # Sold out or nearly full is not called off.
        self.assertEqual(len(rows(item("Big Concert", "Friday 15 January 2027 7.30pm", book="Sold Out"))), 1)
        self.assertEqual(len(rows(item("Big Concert", "Friday 15 January 2027 7.30pm", label="Limited Availability"))), 1)

    def test_pop_concert_with_support(self):
        self.only_good(item("A Pop Star", "Thursday 28 January 2027 7.00pm", sub="Plus support from Somebody"))
        self.only_good(item("A Pop Star", "Thursday 28 January 2027 7.00pm", sub="with special guests"))

    def test_film_with_live_orchestra(self):
        # The film sets the length, and the page does not give it, so there is no fair finish.
        self.only_good(item("Hallé Orchestra - There Will Be Blood in Concert", "Saturday 30 January 2027 8.00pm"))
        self.only_good(item("The Legend of Korra In Concert", "Monday 1 February 2027 7.30pm"))
        self.only_good(item("STAR WARS IN CONCERT: A New Hope", "Monday 1 February 2027 7.30pm"))
        self.only_good(item("Home Alone in&nbsp;Concert", "Monday 1 February 2027 7.30pm"))
        # Only the whole phrase counts, and only in the name.
        for name in ("Sinfonia in Concertante Style", "Violin Concerto in D", "Elgar in Manchester: A Concert"):
            self.assertEqual(len(rows(item(name, "Monday 1 February 2027 7.30pm"))), 1, name)
        self.assertEqual(len(rows(item("Hallé Orchestra", "Monday 1 February 2027 7.30pm", sub="Together in concert again"))), 1)
        # The film night is still in the hall: a matinee whose estimate runs into it is left out as before.
        got = rows(item("Matinee", "Saturday 16 January 2027 3.00pm"), item("A Film in Concert", "Saturday 16 January 2027 5.00pm"))
        self.assertEqual(got, [])

    def test_outside_the_next_120_days(self):
        self.only_good(item("Past", "Monday 28 December 2026 7.30pm"))
        self.only_good(item("Day 121", "Thursday 29 April 2027 7.30pm"))
        self.assertEqual(len(rows(self.GOOD, item("Tonight", "Tuesday 29 December 2026 7.30pm"))), 2)
        self.assertEqual(len(rows(self.GOOD, item("Day 120", "Wednesday 28 April 2027 7.30pm"))), 2)

    def test_next_event_starts_before_the_estimate(self):
        # 3pm plus 2 hours 15 is 5.15pm, but something else starts in the hall at 5pm.
        got = rows(item("Matinee", "Saturday 16 January 2027 3.00pm"), item("Evening", "Saturday 16 January 2027 5.00pm"))
        self.assertEqual([r[0] for r in got], ["Evening, Bridgewater Hall"])
        # In another building it changes nothing.
        got = rows(item("Matinee", "Saturday 16 January 2027 3.00pm"),
                   item("Elsewhere", "Saturday 16 January 2027 5.00pm", where="Manchester Cathedral"))
        self.assertEqual([r[0] for r in got], ["Matinee, Bridgewater Hall"])

    def test_same_event_on_two_pages(self):
        one = item("Hallé Orchestra - Good Concert", "Thursday 14 January 2027 7.30pm")
        out = BridgewaterHall().parse({"1": page(one, self.GOOD, pages=2), "2": page(one, pages=2)}, NOW)
        self.assertEqual(len(out["FOUND"]), 1)

    def test_last_day_of_a_cut_off_list(self):
        # The listing has 16 pages and only one was read. Its last day (Saturday) may continue
        # on the next page, for all we know with a 5pm event, so Saturday is left out for now.
        thursday = item("Thursday Concert", "Thursday 14 January 2027 7.30pm")
        matinee = item("Matinee", "Saturday 16 January 2027 3.00pm")
        out = BridgewaterHall().parse({"1": page(thursday, matinee, pages=16)}, NOW)
        self.assertEqual([r[0] for r in out["FOUND"]], ["Thursday Concert, Bridgewater Hall"])
        # Once every page of the listing has been read, nothing is held back.
        out = BridgewaterHall().parse({"1": page(thursday, pages=2), "2": page(matinee, pages=2)}, NOW)
        self.assertEqual([r[0] for r in out["FOUND"]], ["Thursday Concert, Bridgewater Hall", "Matinee, Bridgewater Hall"])
        # The last day is judged on every event listed, not only those in the main hall.
        elsewhere = item("Elsewhere", "Sunday 17 January 2027 11.00am", where="Manchester Cathedral")
        out = BridgewaterHall().parse({"1": page(thursday, matinee, elsewhere, pages=16)}, NOW)
        self.assertEqual([r[0] for r in out["FOUND"]], ["Thursday Concert, Bridgewater Hall", "Matinee, Bridgewater Hall"])

    def test_odd_blocks_are_skipped(self):
        other = item("Other Concert", "Thursday 21 January 2027 7.30pm")
        got = rows(self.GOOD, other, item("Wrong weekday", "Monday 15 January 2027 7.30pm"),
                   item("Season on sale soon", "Dates to be announced"))
        self.assertEqual([r[0] for r in got], ["Hallé Orchestra - Good Concert, Bridgewater Hall",
                                               "Other Concert, Bridgewater Hall"])


class Tidy(unittest.TestCase):
    def test_names(self):
        got = rows(item("Mozart &amp; Friends: The Name&#8217;s <em>Amadeus</em>", "Thursday 14 January 2027 7.30pm"),
                   item("Christmas at The Bridgewater Hall", "Friday 15 January 2027 7.30pm"),
                   item("Very " * 60 + "Long", "Saturday 16 January 2027 7.30pm"))
        self.assertEqual(got[0][0], "Mozart & Friends: The Name's Amadeus, Bridgewater Hall")
        self.assertEqual(got[1][0], "Christmas at The Bridgewater Hall")
        self.assertLessEqual(len(got[2][0]), 120)
        for r in got:
            self.assertTrue(core.ROW_OK["FOUND"](r, core.uk(NOW).date()), r)

    def test_one_page_as_plain_bytes(self):
        out = BridgewaterHall().parse(page(LeftOut.GOOD), NOW)
        self.assertEqual(len(out["FOUND"]), 1)

    def test_cap(self):
        start = D.date(2027, 1, 1)
        many = []
        for i in range(80):
            d = start + D.timedelta(days=i)
            many.append(item(f"Concert {i}", f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')} 7.30pm"))
        got = rows(*many)
        self.assertEqual(len(got), MAX_ROWS)
        self.assertEqual((got[0][2], got[-1][2]), ("2027-01-01", "2027-03-01"))


class Broken(unittest.TestCase):
    def bad(self, raw):
        with self.assertRaises(core.Bad):
            BridgewaterHall().parse(raw, NOW)

    def test_not_the_page(self):
        self.bad(b"")
        self.bad(b"<!DOCTYPE html><html><body><h1>503 Service Unavailable</h1></body></html>")
        self.bad(b'{"data":[]}')
        self.bad(None)
        self.bad({})
        self.bad({"2": page(LeftOut.GOOD)})
        self.bad({"1": page(LeftOut.GOOD), "next": page(LeftOut.GOOD)})
        self.bad({1: page(LeftOut.GOOD)})

    def test_page_cut_short(self):
        # Half a page would quietly drop the events that did not arrive.
        whole = page(LeftOut.GOOD, item("Second Concert", "Friday 15 January 2027 7.30pm"))
        cut = whole[:whole.index(b"Second Concert")]
        self.bad({"1": cut})
        self.bad({"1": whole, "2": cut})
        for n in "123":
            real = BridgewaterHall().sample()[n]
            self.bad({"1": real[:len(real) // 2]})

    def test_page_with_no_events(self):
        self.bad({"1": page()})

    def test_a_later_page_is_broken(self):
        self.bad({"1": page(LeftOut.GOOD), "2": b"<html><body>Application error</body></html>"})
        self.bad({"1": page(LeftOut.GOOD), "2": page()})

    def test_mostly_unreadable(self):
        self.bad({"1": page(LeftOut.GOOD, item("A", "soon"), item("B", "later"))})

    def test_healthy_but_nothing_soon(self):
        self.assertEqual(rows(item("Far off", "Saturday 13 November 2027 7.30pm"),
                              item("Tour", "Friday 22 January 2027 11.15am", sub="Public Building Tour")), [])


class Fetching(unittest.TestCase):
    """fetch() must ask for three pages at most, and only for pages that exist."""

    def run_fetch(self, first_page):
        asked = []

        def fake_get(url, **kw):
            asked.append(url)
            return first_page if len(asked) == 1 else page(LeftOut.GOOD)

        real, mod.get = mod.get, fake_get
        try:
            return asked, BridgewaterHall().fetch({})
        finally:
            mod.get = real

    def test_three_pages_at_most(self):
        asked, raw = self.run_fetch(BridgewaterHall().sample()["1"])   # the real page links to 16 pages
        self.assertEqual(asked, ["https://www.bridgewater-hall.co.uk/whats-on/",
                                 "https://www.bridgewater-hall.co.uk/whats-on/page/2/",
                                 "https://www.bridgewater-hall.co.uk/whats-on/page/3/"])
        self.assertEqual(sorted(raw), ["1", "2", "3"])

    def test_short_listing(self):
        asked, raw = self.run_fetch(page(LeftOut.GOOD, pages=2))       # links to page 2 only
        self.assertEqual(len(asked), 2)
        asked, raw = self.run_fetch(page(LeftOut.GOOD))                # a single page
        self.assertEqual(len(asked), 1)
        self.assertEqual(sorted(raw), ["1"])

    def test_error_page_first_means_one_request_only(self):
        asked, raw = self.run_fetch(b"<html><body>Application error</body></html>")
        self.assertEqual(len(asked), 1)
        with self.assertRaises(core.Bad):
            BridgewaterHall().parse(raw, NOW)


if __name__ == "__main__":
    unittest.main()
