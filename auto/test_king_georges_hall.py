"""Checks the King George's Hall reader against the saved page and small made-up pages."""
import datetime as D
import unittest

from . import core
from .src_king_georges_hall import KingGeorgesHall

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)
GO = "King George's Hall, Blackburn"
KGH = ("king-georges-hall", "King George's Hall")


def tile(title, when, month, cat="music", venue=KGH, extra="", badge=""):
    """One show in the page's own markup. `when` is the text as typed, e.g. 'Fri 22 Jan 2027 / 7:30pm Start'.

    `badge` is the corner label the page puts on some shows ("Sold Out", "Cancelled").
    """
    when = when.replace(" / ", ' <span class="sep">/</span> ')
    badge = f'<div class="badge">{badge}</div>' if badge else ""
    return (f'<div class="tile {venue[0]} link {cat}" data-cat-titles="{cat.title()}" data-cats="{cat}" '
            f'data-venue="{venue[0]}" data-month="{month}">{badge}<div class="details">'
            f'<h4 class="tile-title"><a href="https://bwdvenues.com/whats-on/x/">{title}</a><br />'
            f'<span class="subtitle">Presented by Someone</span></h4><div class="date-venue">'
            f'<div class="date">{when}</div><div class="venue">{venue[1]}</div></div></div>{extra}'
            f'<div class="buttons"><div class="button more"><a href="#">Book Now</a></div></div></div>')


def page(tiles):
    """A whole page, padded with far-off shows so it looks like the full programme."""
    pad = "".join(tile(f"Padding {i}", "Thu 27 Apr 2028 / 7:30pm Start", "202804", "comedy") for i in range(6))
    return ('<!DOCTYPE html><html><body><div class="tiles productions">' + "".join(tiles) + pad + "</div></body></html>").encode()


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = KingGeorgesHall()
        self.out = self.src.parse(self.src.sample(), NOW)
        self.rows = self.out["FOUND"]

    def test_exact_rows(self):
        self.assertEqual(self.rows[:2], [
            ["An Evening with Jimmy Anderson, King George's Hall", "bburn", "2027-01-22", "22:05", 0.38, 0, GO],
            ["An Evening of Burlesque Cabaret, King George's Hall", "bburn", "2027-01-23", "22:05", 0.38, 0, GO],
        ])
        # comedy, "7:30pm Start": plus 2 hours 30
        self.assertIn(["Scott Bennett, King George's Hall", "bburn", "2027-02-27", "22:00", 0.38, 0, GO], self.rows)
        # "Tue 23 Feb 2027 / 7:30pm" with no label is read as a start time
        self.assertIn(["Sir Steve Redgrave, King George's Hall", "bburn", "2027-02-23", "22:05", 0.38, 0, GO], self.rows)
        # "7:00pm Doors" is a standing gig: the gig rule, not curtain-up plus 2 hours 35
        self.assertEqual(self.rows[-1], ["Gabrielle, King George's Hall", "bburn", "2027-04-20", "22:45", 0.38, 0, GO])
        # 28 shows pass the other rules; three share an evening with another event and one is early comedy.
        self.assertEqual(len(self.rows), 24)

    def test_evenings_with_two_events_on_the_saved_page(self):
        # Sat 30 Jan: a band at 7:30pm and the soul night at 8:30pm. Sat 6 Feb: wrestling at 7pm and
        # a tribute at 7:30pm. The page does not say which room each is in, so nothing is shown for either.
        days = [r[2] for r in self.rows]
        self.assertNotIn("2027-01-30", days)
        self.assertNotIn("2027-02-06", days)
        # "Jack Whitehall", Mon 22 Mar 2027 / 6:00pm Start: comedy at an hour that may be doors or an early house.
        self.assertNotIn("2027-03-22", days)

    def test_cancelled_badge_on_the_saved_page(self):
        # "Queenz", Wed 10 Mar 2027 / 7:30pm Start, carries <div class="badge">Cancelled</div> on the real page.
        self.assertIn(b'<div class="badge">Cancelled</div>', self.src.sample()["1"])
        self.assertNotIn("Queenz", " | ".join(r[0] for r in self.rows))
        self.assertNotIn("2027-03-10", [r[2] for r in self.rows])

    def test_sold_out_badge_on_the_saved_page_is_still_a_show(self):
        # "Gary Delaney", Fri 12 Mar 2027, is badged "Sold Out": the crowd still comes.
        self.assertIn(["Gary Delaney, King George's Hall", "bburn", "2027-03-12", "22:00", 0.38, 0, GO], self.rows)

    def test_two_named_days_give_two_rows(self):
        # "Fri 19th & Sat 20th March 2027 / 7:30pm Start"
        for day in ("2027-03-19", "2027-03-20"):
            self.assertIn(["Paul Smith, King George's Hall", "bburn", day, "22:00", 0.38, 0, GO], self.rows)

    def test_every_row_passes_the_file_checks(self):
        today = core.uk(NOW).date()
        for r in self.rows:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, "the page never publishes a finish time")
            self.assertTrue(r[0].endswith(", King George's Hall"), r)
        self.assertEqual(self.rows, sorted(self.rows, key=lambda r: (r[2], r[3], r[0])))
        self.assertNotIn("_notes", self.out)

    def test_left_out(self):
        text = " | ".join(r[0] for r in self.rows)
        for word in ("Wizard of Oz",          # "Fri 11 Dec - 31 Dec 2026 / Various Times"
                     "Don Banks",             # Derwent Hall, and 2:00pm
                     "Factory Floor",         # Blackburn Museum
                     "Kantos",                # Blackburn Museum
                     "Soul Night",            # club night
                     "90s Club Night",        # club night
                     "Go Sing",               # community run
                     "Indiepalooza",          # music billed to start at 6:30pm
                     "Darrell Smith",         # same evening as the soul night
                     "American Wrestling",    # same evening as The King's Voice
                     "King's Voice",
                     "Jack Whitehall",        # comedy billed to start at 6pm
                     "Romesh"):               # 29 April, a day past the 120
            self.assertNotIn(word, text)
        self.assertEqual(max(r[2] for r in self.rows), "2027-04-20")

    def test_same_input_same_output(self):
        self.assertEqual(core.key(self.out), core.key(KingGeorgesHall().parse(self.src.sample(), NOW)))

    def test_bytes_or_pages_are_both_accepted(self):
        one = self.src.sample()["1"]
        self.assertEqual(self.src.parse(one, NOW), self.out)

    def test_summer_time_day_boundary(self):
        # Saturday 3 July 2027, 7:30pm Start. At 00:30 BST on the 3rd (still the 2nd in UTC) it is today's show.
        rows = self.src.parse(self.src.sample(), D.datetime(2027, 7, 2, 23, 30, tzinfo=core.UTC))["FOUND"]
        self.assertEqual(rows[0], ["Pink Floydian, King George's Hall", "bburn", "2027-07-03", "22:05", 0.38, 0, GO])
        # At 00:30 BST on the 4th (still the 3rd in UTC) it is over.
        rows = self.src.parse(self.src.sample(), D.datetime(2027, 7, 3, 23, 30, tzinfo=core.UTC))["FOUND"]
        self.assertNotIn("2027-07-03", [r[2] for r in rows])


class Rules(unittest.TestCase):
    def found(self, tiles, now=NOW):
        return KingGeorgesHall().parse(page(tiles), now)["FOUND"]

    def test_times_are_uk_wall_clock_in_winter_and_summer(self):
        now = D.datetime(2027, 3, 20, 12, 0, tzinfo=core.UTC)
        rows = self.found([tile("Winter Band", "Sat 27 Mar 2027 / 7:30pm Start", "202703"),
                           tile("Clocks Change Comic", "Sun 28 Mar 2027 / 8:00pm Start", "202703", "comedy"),
                           tile("Summer Gig", "Sat 12 Jun 2027 / 7pm Doors", "202706"),
                           tile("Summer Talk", "Sun 13th June 2027 / 7.45pm start", "202706", "spoken-word")], now)
        self.assertEqual(rows, [
            ["Winter Band, King George's Hall", "bburn", "2027-03-27", "22:05", 0.38, 0, GO],
            ["Clocks Change Comic, King George's Hall", "bburn", "2027-03-28", "22:30", 0.38, 0, GO],
            ["Summer Gig, King George's Hall", "bburn", "2027-06-12", "22:45", 0.38, 0, GO],
            ["Summer Talk, King George's Hall", "bburn", "2027-06-13", "22:20", 0.38, 0, GO],
        ])

    def test_matinee_and_evening_gives_the_evening_only(self):
        rows = self.found([tile("Two Shows", "Sat 9 Jan 2027 / 3pm & 7:30pm Start", "202701", "comedy")])
        self.assertEqual(rows, [["Two Shows, King George's Hall", "bburn", "2027-01-09", "22:00", 0.38, 0, GO]])

    def test_left_out_rules(self):
        # Each case sits on its own evening (16 January), a week after the show that is kept,
        # so it is left out for its own reason and not for sharing an evening.
        keep = tile("Keep Me", "Sat 9 Jan 2027 / 7:30pm Start", "202701")
        when = "Sat 16 Jan 2027 / 7:30pm Start"
        cases = {
            "Darwen Library Theatre": tile("Darwen Show", when, "202701", venue=("darwen-library-theatre", "Darwen Library Theatre")),
            "museum": tile("Museum Recital", when, "202701", venue=("blackburn-museum", "Blackburn Museum")),
            "venue text disagrees": tile("Mixed Up", when, "202701", venue=("king-georges-hall", "Darwen Library Theatre")),
            "club night": tile("Soul Night", "Sat 16 Jan 2027 / 8:30pm Start", "202701", "club-nights"),
            "community": tile("Let's Go Sing!", "Sat 16 Jan 2027 / 6:00pm Start", "202701", "community"),
            "film": tile("Film: The Third Man (Cert PG)", when, "202701", "variety"),
            "tour": tile("Backstage Tour", "Sat 16 Jan 2027 / 6:00pm Start", "202701", "variety"),
            "workshop": tile("Dance Workshop", "Sat 16 Jan 2027 / 6:00pm Start", "202701", "dance"),
            "cancelled": tile("Big Band - CANCELLED", when, "202701"),
            "postponed": tile("Big Band (Postponed)", when, "202701"),
            "cancelled badge": tile("Big Band", when, "202701", badge="Cancelled"),
            "postponed badge": tile("Big Band", when, "202701", badge="Postponed"),
            "rescheduled badge": tile("Big Band", when, "202701", badge="Rescheduled"),
            "cancelled in the date": tile("Big Band", "Sat 16 Jan 2027 / CANCELLED", "202701"),
            "run": tile("Panto", "Fri 11 Dec - 31 Dec 2026 / Various Times", "202612", "family"),
            "run with a time": tile("Choir Course", "Mon 4 Jan - 20 Jan 2027 / 6:00pm Start", "202701"),
            "daytime": tile("Dinosaurs Live", "Sat 16 Jan 2027 / 2:00pm start", "202701", "family"),
            "two evening houses": tile("Jimmy Carr", "Sat 16 Jan 2027 / 7:00pm & 9:30pm Start", "202701", "comedy"),
            "early music bill": tile("Indie All Dayer", "Sat 16 Jan 2027 / 6:30pm Start", "202701"),
            "early comedy": tile("Early Comic", "Sat 16 Jan 2027 / 6:00pm Start", "202701", "comedy"),
            "early comedy doors": tile("Early Comic", "Sat 16 Jan 2027 / 6:30pm Doors", "202701", "comedy"),
            "late doors": tile("Late Gig", "Sat 16 Jan 2027 / 9:00pm Doors", "202701"),
            "no time": tile("Mystery", "Sat 16 Jan 2027", "202701"),
            "wrong weekday": tile("Typo", "Mon 16 Jan 2027 / 7:30pm Start", "202701"),
            "month tag disagrees": tile("Wrong Month", when, "202702"),
            "too far ahead": tile("Far Away", "Thu 29 Apr 2027 / 7:30pm Start", "202704"),
            "already gone": tile("Yesterday", "Mon 28 Dec 2026 / 7:30pm Start", "202612"),
        }
        for why, t in cases.items():
            self.assertEqual(self.found([keep, t]), [["Keep Me, King George's Hall", "bburn", "2027-01-09", "22:05", 0.38, 0, GO]], why)

    def test_comedy_and_music_from_seven(self):
        rows = self.found([tile("Seven Comic", "Sat 9 Jan 2027 / 7:00pm Start", "202701", "comedy"),
                           tile("Seven Band", "Sat 16 Jan 2027 / 7:00pm Start", "202701"),
                           tile("Early Doors Band", "Sat 23 Jan 2027 / 6:30pm Doors", "202701")])
        self.assertEqual(rows, [["Seven Comic, King George's Hall", "bburn", "2027-01-09", "21:30", 0.38, 0, GO],
                                ["Seven Band, King George's Hall", "bburn", "2027-01-16", "21:35", 0.38, 0, GO],
                                ["Early Doors Band, King George's Hall", "bburn", "2027-01-23", "22:45", 0.38, 0, GO]])

    def test_two_events_on_one_evening_are_both_left_out(self):
        # The page does not say which room a show is in, so with two events in the building
        # that evening nobody can say when either crowd leaves.
        other = tile("Other Night", "Sat 16 Jan 2027 / 7:30pm Start", "202701")
        kept = [["Other Night, King George's Hall", "bburn", "2027-01-16", "22:05", 0.38, 0, GO]]
        band = tile("Band", "Sat 9 Jan 2027 / 7:30pm Start", "202701")
        seconds = {
            "another show": tile("Wrestling", "Sat 9 Jan 2027 / 7:00pm Start", "202701", "family"),
            "club night": tile("Soul Night", "Sat 9 Jan 2027 / 8:30pm Start", "202701", "club-nights"),
            "film": tile("Film: The Third Man (Cert PG)", "Sat 9 Jan 2027 / 7:30pm Start", "202701", "variety"),
            "early music bill": tile("Indie All Dayer", "Sat 9 Jan 2027 / 6:30pm Start", "202701"),
            "a show with a matinee too": tile("Magic", "Sat 9 Jan 2027 / 2pm & 7pm Start", "202701", "family"),
            "the second day of a two-day show": tile("Comic", "Fri 8th & Sat 9th January 2027 / 8pm Start", "202701", "comedy"),
            "the same name at another time": tile("Band", "Sat 9 Jan 2027 / 9:30pm Start", "202701"),
        }
        for why, t in seconds.items():
            rows = [r for r in self.found([band, t, other]) if r[2] == "2027-01-09"]
            self.assertEqual(rows, [], why)
        # The other day of the two-day show stands, and so does every other evening.
        rows = self.found([band, seconds["the second day of a two-day show"], other])
        self.assertEqual(rows, [["Comic, King George's Hall", "bburn", "2027-01-08", "22:30", 0.38, 0, GO]] + kept)

    def test_what_does_not_count_as_a_second_event(self):
        band = tile("Band", "Sat 9 Jan 2027 / 7:30pm Start", "202701")
        row = [["Band, King George's Hall", "bburn", "2027-01-09", "22:05", 0.38, 0, GO]]
        when = "Sat 9 Jan 2027 / 7:30pm Start"
        not_seconds = {
            "cancelled badge": tile("Big Band", when, "202701", badge="Cancelled"),
            "cancelled in the name": tile("Big Band - CANCELLED", when, "202701"),
            "postponed club night": tile("Soul Night (Postponed)", "Sat 9 Jan 2027 / 8:30pm Start", "202701", "club-nights"),
            "the same show listed twice": band,
            "another building": tile("Darwen Show", when, "202701", venue=("darwen-library-theatre", "Darwen Library Theatre")),
            "venue text disagrees": tile("Mixed Up", when, "202701", venue=("king-georges-hall", "Darwen Library Theatre")),
            "daytime": tile("Dinosaurs Live", "Sat 9 Jan 2027 / 2:00pm start", "202701", "family"),
            "the evening before": tile("Friday Show", "Fri 8 Jan 2027 / 7:30pm Start", "202701"),
        }
        for why, t in not_seconds.items():
            rows = [r for r in self.found([band, t]) if r[2] == "2027-01-09"]
            self.assertEqual(rows, row, why)

    def test_other_badges_do_not_hide_a_show(self):
        rows = self.found([tile("Full House", "Sat 9 Jan 2027 / 7:30pm Start", "202701", badge="Sold Out"),
                           tile("Nearly Full", "Sun 10 Jan 2027 / 7:30pm Start", "202701", badge="Last Few Tickets")])
        self.assertEqual(rows, [["Full House, King George's Hall", "bburn", "2027-01-09", "22:05", 0.38, 0, GO],
                                ["Nearly Full, King George's Hall", "bburn", "2027-01-10", "22:05", 0.38, 0, GO]])

    def test_words_after_the_last_show_do_not_count_against_it(self):
        # The last show on the page is followed by the footer. "Cancelled" down there is not about the show.
        raw = page([tile("Keep Me", "Sat 9 Jan 2027 / 7:30pm Start", "202701")]).replace(b"</body>", b"", 1)
        last = tile("Last Show", "Sun 10 Jan 2027 / 7:30pm Start", "202701").encode()
        raw = raw.replace(b"</div></html>", last + b"</div><footer><p>Refunds for cancelled shows</p>"
                          b'<div class="tile-notice">Workshop news</div></footer></body></html>')
        self.assertIn(b"Refunds for cancelled shows", raw)
        rows = KingGeorgesHall().parse(raw, NOW)["FOUND"]
        self.assertEqual([r[0] for r in rows], ["Keep Me, King George's Hall", "Last Show, King George's Hall"])

    def test_odd_dates_are_reported(self):
        out = KingGeorgesHall().parse(page([tile("Typo", "Mon 9 Jan 2027 / 7:30pm Start", "202701")]), NOW)
        self.assertEqual(out["_notes"], ["date not understood, left out: Typo: Mon 9 Jan 2027 / 7:30pm Start"])

    def test_today_is_kept(self):
        rows = self.found([tile("Tonight", "Tue 29 Dec 2026 / 7:30pm Start", "202612")])
        self.assertEqual([r[0] for r in rows], ["Tonight, King George's Hall"])

    def test_several_pages_are_read_together(self):
        # "Page One Show" is on both pages: one show and one row, not two events on one evening.
        one = page([tile("Page One Show", "Sat 9 Jan 2027 / 7:30pm Start", "202701")])
        two = page([tile("Page Two Show", "Sat 16 Jan 2027 / 7:30pm Start", "202701"),
                    tile("Page One Show", "Sat 9 Jan 2027 / 7:30pm Start", "202701")])
        rows = KingGeorgesHall().parse({"1": one, "2": two}, NOW)["FOUND"]
        self.assertEqual([(r[0], r[2]) for r in rows], [("Page One Show, King George's Hall", "2027-01-09"),
                                                         ("Page Two Show, King George's Hall", "2027-01-16")])

    def test_no_more_than_sixty_rows(self):
        first = D.date(2027, 1, 1)
        tiles = []
        for i in range(70):
            d = first + D.timedelta(days=i)
            tiles.append(tile(f"Show {i:02d}", d.strftime(f"%a {d.day} %b %Y / 7:30pm Start"), d.strftime("%Y%m")))
        rows = self.found(tiles)
        self.assertEqual(len(rows), 60)
        self.assertEqual(rows[-1][2], "2027-03-01")

    def test_text_is_made_safe(self):
        rows = self.found([tile("Rock &amp; Roll <b>Night</b> &#8211; Live", "Sat 9 Jan 2027 / 7:30pm Start", "202701")])
        self.assertEqual(rows[0][0], "Rock & Roll Night - Live, King George's Hall")
        self.assertTrue(core.ROW_OK["FOUND"](rows[0], core.uk(NOW).date()))


class Refuses(unittest.TestCase):
    def test_wrong_replies(self):
        museum = ("blackburn-museum", "Blackburn Museum")
        for raw in (b"", b"<html><body><h1>503 Service Unavailable</h1></body></html>", b'{"events": []}',
                    b"<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>",
                    "text, not bytes", None, {}, {"1": "text"}, {"1": b"<html></html>"},
                    # a real-looking page with nothing for the hall at all
                    ("<html><body>" + "".join(tile(f"Talk {i}", "Sat 9 Jan 2027 / 3:00pm Start", "202701", venue=museum)
                                              for i in range(8)) + "</body></html>").encode()):
            with self.assertRaises(core.Bad):
                KingGeorgesHall().parse(raw, NOW)

    def test_a_bad_second_page_refuses_everything(self):
        with self.assertRaises(core.Bad):
            KingGeorgesHall().parse({"1": page([]), "2": b"<html><body>Error</body></html>"}, NOW)

    def test_a_short_last_page_is_fine(self):
        # If the site ever splits the list, its last page may hold only a show or two.
        two = ('<!DOCTYPE html><html><body><div class="tiles productions">'
               + tile("Page Two Show", "Sat 16 Jan 2027 / 7:30pm Start", "202701") + "</div></body></html>").encode()
        rows = KingGeorgesHall().parse({"1": page([]), "2": two}, NOW)["FOUND"]
        self.assertEqual(rows, [["Page Two Show, King George's Hall", "bburn", "2027-01-16", "22:05", 0.38, 0, GO]])
        # ...but a short FIRST page is still refused
        with self.assertRaises(core.Bad):
            KingGeorgesHall().parse({"1": two}, NOW)

    def test_unreadable_dates(self):
        raw = ("<html><body>" + "".join(tile(f"Show {i}", "09/01/2027 19:30", "202701") for i in range(8)) + "</body></html>").encode()
        with self.assertRaises(core.Bad):
            KingGeorgesHall().parse(raw, NOW)

    def test_a_healthy_page_with_nothing_soon_is_not_an_error(self):
        self.assertEqual(KingGeorgesHall().parse(page([]), NOW), {"FOUND": []})


if __name__ == "__main__":
    unittest.main()
