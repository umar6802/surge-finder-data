"""Checks the Parr Hall reader against the saved page and small made-up pages."""
import datetime as D
import unittest

from . import core
from .src_parr_hall import ParrHall

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)
GO = "Parr Hall, Warrington"


def article(title, when, kind="music", venue="parr-hall", label="", price="from \u00a320.00", button="Buy tickets"):
    """One show in the page's own markup. `price` is the line above the date, `button` the words on the button."""
    return (f'<div class="event-item X"><div class="event-item-inner">'
            f'<article role="article" class="cf post-1 event_post_type type-event_post_type status-publish hentry '
            f'event_cat_type-{kind} event_cat_venue-{venue}"><header>{label}'
            f'<h2 class="eventTitle eventTitle--hidden"><a href="//parrhall.culturewarrington.org/whats-on/x/" >{title}</a></h2>'
            f'</header><section><h4><a href="#">{price}</a></h4><h3>{when}</h3></section>'
            f'<footer><a class="btn" href="#">{button}</a></footer></article></div></div>')


def page(articles):
    """A whole page, padded with far-off shows so it looks like the full programme."""
    pad = "".join(article(f"Padding {i}", "Fri 12 Nov 2027, 7:30PM") for i in range(6))
    return ('<!DOCTYPE html><html><body><div id="event-grid">' + "".join(articles) + pad + "</div></body></html>").encode()


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = ParrHall()
        self.out = self.src.parse(self.src.sample(), NOW)
        self.rows = self.out["FOUND"]
        self.names = {(r[0], r[2]) for r in self.rows}

    def test_exact_rows(self):
        self.assertEqual(self.rows[:3], [
            # comedy: start plus 2 hours 30
            ["Tinderella - Two Big Balls One Happy Ending!, Parr Hall", "warr", "2027-01-14", "22:00", 0.38, 0, GO],
            # everything else: start plus 2 hours 35
            ["Luke Combs UK By Candlelight With String Orchestra, Parr Hall", "warr", "2027-01-29", "22:05", 0.38, 0, GO],
            ["Queen Of The Night - A Tribute To Whitney Houston, Parr Hall", "warr", "2027-02-04", "22:05", 0.38, 0, GO],
        ])
        self.assertIn(["Gary Delaney - Gary On Laughing, Parr Hall", "warr", "2027-03-20", "22:30", 0.38, 0, GO], self.rows)  # 8:00PM
        self.assertEqual(len(self.rows), 18)

    def test_two_day_run_with_one_time_gives_both_days(self):
        # "Thu 01 Apr 2027 - Fri 02 Apr 2027, 7:30PM"
        for day in ("2027-04-01", "2027-04-02"):
            self.assertIn(["Murder Trial Tonight V - Death in the Family, Parr Hall", "warr", day, "22:05", 0.38, 0, GO], self.rows)

    def test_every_row_passes_the_file_checks(self):
        today = core.uk(NOW).date()
        for r in self.rows:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, "the page never publishes a finish time")
        self.assertEqual(self.rows, sorted(self.rows, key=lambda r: (r[2], r[3], r[0])))
        self.assertNotIn("_notes", self.out)

    def test_left_out(self):
        text = " | ".join(r[0] for r in self.rows)
        for word in ("Aladdin",              # pantomime run with a jumble of times
                     "Winter Showcase",      # 12:30PM
                     "Ministry Of Science",  # 3:30PM
                     "Katzeye",              # 4:00PM
                     "Jimmy Carr",           # two houses the same evening
                     "NBHD",                 # Victoria Park, not the hall
                     "Troy Hawke"):          # 30 April, a day past the 120
            self.assertNotIn(word, text)
        self.assertEqual(max(r[2] for r in self.rows), "2027-04-17")

    def test_same_input_same_output(self):
        self.assertEqual(core.key(self.out), core.key(ParrHall().parse(self.src.sample(), NOW)))

    def test_summer_time_day_boundary(self):
        # Saturday 3 July 2027, 7:30PM. At 00:30 BST on the 3rd (still the 2nd in UTC) it is today's show.
        rows = self.src.parse(self.src.sample(), D.datetime(2027, 7, 2, 23, 30, tzinfo=core.UTC))["FOUND"]
        self.assertEqual(rows[0], ["The Drifters, Parr Hall", "warr", "2027-07-03", "22:05", 0.38, 0, GO])
        # At 00:30 BST on the 4th (still the 3rd in UTC) it is over.
        rows = self.src.parse(self.src.sample(), D.datetime(2027, 7, 3, 23, 30, tzinfo=core.UTC))["FOUND"]
        self.assertNotIn("2027-07-03", [r[2] for r in rows])


class Rules(unittest.TestCase):
    def found(self, articles, now=NOW):
        return ParrHall().parse(page(articles), now)["FOUND"]

    def test_times_are_uk_wall_clock_in_winter_and_summer(self):
        now = D.datetime(2027, 3, 20, 12, 0, tzinfo=core.UTC)
        rows = self.found([article("Winter Band", "Sat 27 Mar 2027, 7:30PM"),
                           article("Clocks Change Comic", "Sun 28 Mar 2027, 8:00PM", "comedy"),
                           article("Summer Band", "Sat 12 Jun 2027, 7:00PM")], now)
        self.assertEqual(rows, [
            ["Winter Band, Parr Hall", "warr", "2027-03-27", "22:05", 0.38, 0, GO],
            ["Clocks Change Comic, Parr Hall", "warr", "2027-03-28", "22:30", 0.38, 0, GO],
            ["Summer Band, Parr Hall", "warr", "2027-06-12", "21:35", 0.38, 0, GO],
        ])

    def test_late_comedy_finishes_after_midnight_on_the_same_row_date(self):
        rows = self.found([article("Late Comic", "Sat 09 Jan 2027, 10:00PM", "comedy")])
        self.assertEqual(rows, [["Late Comic, Parr Hall", "warr", "2027-01-09", "00:30", 0.38, 0, GO]])
        self.assertTrue(core.ROW_OK["FOUND"](rows[0], core.uk(NOW).date()))

    def test_left_out_rules(self):
        keep = article("Keep Me", "Sat 09 Jan 2027, 7:30PM")
        cases = {
            "another venue": article("Pyramid Gig", "Sat 09 Jan 2027, 7:30PM", venue="pyramid"),
            "park festival": article("Weekender", "Sat 09 Jan 2027, 7:30PM", venue="victoria-park",
                                     label='<h3 class="venueLabel">At Victoria Park</h3>'),
            "film category": article("Brief Encounter", "Sat 09 Jan 2027, 7:30PM", "film"),
            "film in the name": article("Film: Brief Encounter (Cert PG)", "Sat 09 Jan 2027, 7:30PM", "variety"),
            "tour": article("Backstage Tour", "Sat 09 Jan 2027, 6:00PM", "variety"),
            "workshop": article("Drumming Workshop", "Sat 09 Jan 2027, 6:00PM", "family"),
            "cancelled": article("Big Band - CANCELLED", "Sat 09 Jan 2027, 7:30PM"),
            "postponed": article("Big Band (Postponed)", "Sat 09 Jan 2027, 7:30PM"),
            "cancelled on the button": article("Big Band", "Sat 09 Jan 2027, 7:30PM", button="Cancelled"),
            "postponed in the price line": article("Big Band", "Sat 09 Jan 2027, 7:30PM", price="POSTPONED - new date to follow"),
            "daytime": article("Dinosaurs Live", "Sat 09 Jan 2027, 3:30PM", "family"),
            "two evening houses": article("Jimmy Carr", "Sat 09 Jan 2027 - Sat 09 Jan 2027, 7:00PM - 9:30PM", "comedy"),
            "run with several times": article("Aladdin", "Wed 30 Dec 2026 - Sun 10 Jan 2027, 11:00AM - 1:30PM - 6:30PM", "family"),
            "long run": article("Exhibition", "Fri 01 Jan 2027 - Sun 31 Jan 2027, 7:30PM", "variety"),
            "club night": article("90s Rave", "Sat 09 Jan 2027, 9:00PM"),
            "early music bill": article("All Dayer", "Sat 09 Jan 2027, 6:00PM"),
            "no time": article("Mystery", "Sat 09 Jan 2027"),
            "wrong weekday": article("Typo", "Mon 09 Jan 2027, 7:30PM"),
            "too far ahead": article("Far Away", "Thu 29 Apr 2027, 7:30PM"),
            "already gone": article("Yesterday", "Mon 28 Dec 2026, 7:30PM"),
        }
        for why, a in cases.items():
            self.assertEqual(self.found([keep, a]), [["Keep Me, Parr Hall", "warr", "2027-01-09", "22:05", 0.38, 0, GO]], why)

    def test_sold_out_is_still_a_show(self):
        rows = self.found([article("Full House", "Sat 09 Jan 2027, 7:30PM", button="Sold out")])
        self.assertEqual(rows, [["Full House, Parr Hall", "warr", "2027-01-09", "22:05", 0.38, 0, GO]])

    def test_two_listings_on_one_evening_are_both_left_out(self):
        # One stage: an early and a late house written as two listings. Neither can run the usual length.
        rows = self.found([article("Comic (Early Show)", "Sat 09 Jan 2027, 6:30PM", "comedy"),
                           article("Comic (Late Show)", "Sat 09 Jan 2027, 9:00PM", "comedy"),
                           article("Comic", "Sun 10 Jan 2027, 7:30PM", "comedy")])
        self.assertEqual(rows, [["Comic, Parr Hall", "warr", "2027-01-10", "22:00", 0.38, 0, GO]])

    def test_matinee_listing_and_evening_listing_on_one_day_keeps_the_evening(self):
        rows = self.found([article("Dinosaurs Live", "Sat 09 Jan 2027, 2:00PM", "family"),
                           article("Tribute Band", "Sat 09 Jan 2027, 7:30PM")])
        self.assertEqual(rows, [["Tribute Band, Parr Hall", "warr", "2027-01-09", "22:05", 0.38, 0, GO]])

    def test_the_same_listing_twice_is_one_row(self):
        twice = article("Tribute Band", "Sat 09 Jan 2027, 7:30PM")
        self.assertEqual(self.found([twice, twice]), [["Tribute Band, Parr Hall", "warr", "2027-01-09", "22:05", 0.38, 0, GO]])

    def test_first_and_last_day_of_a_short_run(self):
        rows = self.found([article("Three Nights", "Wed 06 Jan 2027 - Fri 08 Jan 2027, 7:30PM", "comedy")])
        self.assertEqual([r[2] for r in rows], ["2027-01-06", "2027-01-08"])   # the middle day is not stated

    def test_odd_dates_are_reported(self):
        out = ParrHall().parse(page([article("Typo", "Mon 09 Jan 2027, 7:30PM")]), NOW)
        self.assertEqual(out["_notes"], ["date not understood, left out: Typo: Mon 09 Jan 2027, 7:30PM"])

    def test_today_is_kept(self):
        rows = self.found([article("Tonight", "Tue 29 Dec 2026, 7:30PM")])
        self.assertEqual([r[0] for r in rows], ["Tonight, Parr Hall"])

    def test_no_more_than_sixty_rows(self):
        first = D.date(2027, 1, 1)
        arts = [article(f"Show {i:02d}", (first + D.timedelta(days=i)).strftime("%a %d %b %Y, 7:30PM")) for i in range(70)]
        rows = self.found(arts)
        self.assertEqual(len(rows), 60)
        self.assertEqual(rows[-1][2], "2027-03-01")

    def test_text_is_made_safe(self):
        rows = self.found([article("Rock &amp; Roll <b>Night</b> &#8211; Live", "Sat 09 Jan 2027, 7:30PM")])
        self.assertEqual(rows[0][0], "Rock & Roll Night - Live, Parr Hall")
        self.assertTrue(core.ROW_OK["FOUND"](rows[0], core.uk(NOW).date()))


class Refuses(unittest.TestCase):
    def test_wrong_replies(self):
        for raw in (b"", b"<html><body><h1>502 Bad Gateway</h1></body></html>", b'{"events": []}',
                    b"<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>",
                    "text, not bytes", None, {"1": b"<html></html>"},
                    ('<html><body><div id="event-grid">' + article("Only One", "Sat 09 Jan 2027, 7:30PM") + "</div></body></html>").encode()):
            with self.assertRaises(core.Bad):
                ParrHall().parse(raw, NOW)

    def test_unreadable_dates(self):
        raw = ("<html><body>" + "".join(article(f"Show {i}", "09/01/2027 19:30") for i in range(8)) + "</body></html>").encode()
        with self.assertRaises(core.Bad):
            ParrHall().parse(raw, NOW)

    def test_a_healthy_page_with_nothing_soon_is_not_an_error(self):
        self.assertEqual(ParrHall().parse(page([]), NOW), {"FOUND": []})


if __name__ == "__main__":
    unittest.main()
