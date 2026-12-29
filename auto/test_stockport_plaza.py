"""Checks the Stockport Plaza reader against the saved page and small made-up pages."""
import datetime as D
import unittest

from . import core
from .src_stockport_plaza import StockportPlaza

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)
GO = "Mersey Square, Stockport"


def block(title, when, cats=("music",), blurb=""):
    """One show in the page's own markup. `blurb` is the short description the live page prints under it."""
    links = "".join(f'<a class="rounded filter active" href="/whats-on/type/{c}"><span></span>{c.title()}</a>' for c in cats)
    blurb = f"<p><p>{blurb}</p>\n</p>" if blurb else ""
    return (f'<div class="event box-shadow"><div class="eventDetails" style="height: 363px;">'
            f'<p class="title"><a href="https://stockportplaza.co.uk/whats-on/x/">{title}</a></p>'
            f'<p class="date">{when}</p><div class="filterRow">{links}</div>{blurb}'
            f'<div class="ctaContainer"><a href="#">More</a></div></div></div>')


def page(months):
    """A whole page: [(month heading, [blocks])]. Padded with films so it looks like the full programme."""
    body = ""
    for heading, blocks in months:
        body += f'<div class="calendarDivider clearfix"><p class="monthName">{heading}<span></span></p></div>'
        body += '<div class="eventsContainer three-col">' + "".join(blocks) + "</div>"
    pad = "".join(block(f"Film: Padding {i} (Cert U)", "Friday 8th January at 11.00am", ("film",)) for i in range(10))
    body += '<div class="calendarDivider clearfix"><p class="monthName">January 2027<span></span></p></div>' + pad
    return f"<!DOCTYPE html><html><body><article class=\"mainContent\">{body}</article></body></html>".encode()


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = StockportPlaza()
        self.out = self.src.parse(self.src.sample(), NOW)
        self.rows = self.out["FOUND"]
        self.names = {(r[0], r[2]) for r in self.rows}

    def test_exact_rows(self):
        self.assertEqual(self.rows[0], ["Hits Out of Hell: The Legend of Meat Loaf, Stockport Plaza", "stock",
                                        "2027-01-09", "22:05", 0.4, 0, GO])
        self.assertIn(["Gary Delaney: Gary On Laughing, Stockport Plaza", "stock", "2027-01-17", "22:05", 0.4, 0, GO], self.rows)
        # 7.45pm and 8.00pm starts
        self.assertIn(["THE BLOW MONKEYS plus ALTERED IMAGES, Stockport Plaza", "stock", "2027-04-24", "22:20", 0.4, 0, GO], self.rows)
        self.assertIn(["Romesh Ranganathan Will Change Your Life, Stockport Plaza", "stock", "2027-04-28", "22:35", 0.4, 0, GO], self.rows)
        # "Tuesday 16th and Wednesday 17th March at 7.30pm" is two evenings
        for day in ("2027-03-16", "2027-03-17"):
            self.assertIn(["James Phelan - The Man Who Was Magic, Stockport Plaza", "stock", day, "22:05", 0.4, 0, GO], self.rows)
        self.assertEqual(len(self.rows), 46)

    def test_every_row_passes_the_file_checks(self):
        today = core.uk(NOW).date()
        for r in self.rows:
            self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
            self.assertEqual(r[5], 0, "the page never publishes a finish time")
        self.assertLessEqual(len(self.rows), 60)
        self.assertEqual(self.rows, sorted(self.rows, key=lambda r: (r[2], r[3], r[0])))
        self.assertNotIn("_notes", self.out)

    def test_matinee_and_evening_gives_the_evening_only(self):
        # "Monday 26th April at 1.00pm & 7.00pm and Tuesday 27th April at 1.00pm"
        self.assertIn(["Macbeth, Stockport Plaza", "stock", "2027-04-26", "21:35", 0.4, 0, GO], self.rows)
        self.assertNotIn(("Macbeth, Stockport Plaza", "2027-04-27"), self.names)

    def test_left_out(self):
        text = " | ".join(r[0] for r in self.rows)
        for word in ("Film", "Cert", "NT Live", "Tour -", "Cancelled", "Luke Combs", "Jack And The Beanstalk",
                     "Shrek", "Dear Zoo", "Katzeye", "Coffee Morning", "Plaza Experience", "Adults Only"):
            self.assertNotIn(word, text)
        # presenter in front of the name is dropped
        self.assertIn(("Count Arthur Strong - And It's Goodnight From Me!, Stockport Plaza", "2027-04-25"), self.names)

    def test_only_the_next_120_days(self):
        self.assertEqual(max(r[2] for r in self.rows), "2027-04-28")     # 29 December + 120 days
        self.assertNotIn("TWO, Stockport Plaza", [r[0] for r in self.rows])  # 29 April

    def test_same_input_same_output(self):
        again = StockportPlaza().parse(self.src.sample(), NOW)
        self.assertEqual(core.key(self.out), core.key(again))

    def test_summer_time_day_boundary(self):
        # Sunday 4 July 2027, 7.30pm. At 23:59 BST that day it is still listed...
        before = D.datetime(2027, 7, 4, 22, 59, tzinfo=core.UTC)
        rows = self.src.parse(self.src.sample(), before)["FOUND"]
        self.assertEqual(rows[0], ["The Simon And Garfunkel Story, Stockport Plaza", "stock", "2027-07-04", "22:05", 0.4, 0, GO])
        # ...and at 00:01 BST on the 5th (still the 4th in UTC) it has gone.
        after = D.datetime(2027, 7, 4, 23, 1, tzinfo=core.UTC)
        rows = self.src.parse(self.src.sample(), after)["FOUND"]
        self.assertNotIn("2027-07-04", [r[2] for r in rows])


class Rules(unittest.TestCase):
    def rows(self, months, now=NOW):
        return StockportPlaza().parse(page(months), now)

    def test_times_are_uk_wall_clock_in_winter_and_summer(self):
        now = D.datetime(2027, 3, 20, 12, 0, tzinfo=core.UTC)
        out = self.rows([("March 2027", [block("Winter Show", "Saturday 27th March at 7.30pm"),
                                         block("Clocks Change Show", "Sunday 28th March at 7.30pm")]),
                         ("June 2027", [block("Summer Show", "Saturday 12th June at 8pm", ("comedy",))])], now)
        self.assertEqual(out["FOUND"], [
            ["Winter Show, Stockport Plaza", "stock", "2027-03-27", "22:05", 0.4, 0, GO],
            ["Clocks Change Show, Stockport Plaza", "stock", "2027-03-28", "22:05", 0.4, 0, GO],
            ["Summer Show, Stockport Plaza", "stock", "2027-06-12", "22:35", 0.4, 0, GO],
        ])

    def test_year_comes_from_the_month_heading(self):
        now = D.datetime(2027, 12, 20, 12, 0, tzinfo=core.UTC)
        out = self.rows([("December 2027", [block("Old Year Show", "Thursday 30th December at 7.30pm")]),
                         ("January 2028", [block("New Year Show", "Friday 7th January at 7.30pm"),
                                           block("Wrong Weekday", "Monday 8th January at 7.30pm")])], now)
        self.assertEqual([(r[0], r[2]) for r in out["FOUND"]], [
            ("Old Year Show, Stockport Plaza", "2027-12-30"), ("New Year Show, Stockport Plaza", "2028-01-07")])
        # the weekday does not fit 2028 (or the year either side), so it is left out and reported
        self.assertEqual(out["_notes"], ["date not understood, left out: Wrong Weekday: Monday 8th January at 7.30pm"])

    def test_left_out_rules(self):
        keep = block("Keep Me", "Saturday 9th January at 7.30pm")
        cases = {
            "film category": block("Brief Encounter", "Saturday 9th January at 7.30pm", ("film",)),
            "film in the name": block("Film: Brief Encounter (Cert PG)", "Saturday 9th January at 7.30pm", ("theatre",)),
            "screening": block("On Screen: NT Live - Hamlet", "Saturday 9th January at 7.00pm", ("theatre",)),
            "tour": block("Behind The Scenes Tour - January 2027", "Saturday 9th January at 7.00pm", ("theatre",)),
            "workshop": block("Panto Workshop", "Saturday 9th January at 7.00pm", ("family",)),
            "small room": block("The Green Room: Jazz Trio", "Saturday 9th January at 8.00pm", ("green-room", "music")),
            "cancelled": block("Big Band - Cancelled", "Saturday 9th January at 7.30pm"),
            "postponed": block("Big Band", "Saturday 9th January at 7.30pm - POSTPONED"),
            # the live page's own wording for a cancelled show, under a name that looks normal
            "cancelled in the description": block("Big Band", "Saturday 9th January at 7.30pm", blurb=(
                "Unfortunately \u2018Big Band\u2019 which was due to appear at The Stockport Plaza on "
                "Saturday 9th January 2027 has been Cancelled.")),
            "postponed in the description": block("Big Band", "Saturday 9th January at 7.30pm",
                                                  blurb="This show has been postponed. A new date will follow."),
            "run with no times": block("Panto", "Friday 4th December 2026 to Sunday 3rd January 2027", ("family",)),
            "run with times": block("Play", "Tuesday 5th to Saturday 9th January - Evenings at 7.30pm", ("drama",)),
            "open-ended": block("Organ Morning", "Saturday 9th January from 11.00am"),
            "daytime": block("Dear Zoo Live!", "Saturday 9th January at 1.30pm", ("family",)),
            "two evening houses": block("Jimmy Carr", "Saturday 9th January at 7.00pm & 9.30pm", ("comedy",)),
            "no time": block("Mystery", "Saturday 9th January"),
            "too far ahead": block("Far Away", "Thursday 29th April at 7.30pm"),
        }
        for why, b in cases.items():
            months = [("January 2027", [keep, b])] if why != "too far ahead" else [("January 2027", [keep]), ("April 2027", [b])]
            out = self.rows(months)
            self.assertEqual(out["FOUND"], [["Keep Me, Stockport Plaza", "stock", "2027-01-09", "22:05", 0.4, 0, GO]], why)

    def test_an_ordinary_description_does_not_hide_a_show(self):
        out = self.rows([("January 2027", [block("Big Band", "Saturday 9th January at 7.30pm", blurb=(
            "Rescheduled from 2026 - original tickets remain valid. A night of swing classics."))])])
        self.assertEqual(out["FOUND"], [["Big Band, Stockport Plaza", "stock", "2027-01-09", "22:05", 0.4, 0, GO]])

    def test_words_after_a_show_do_not_count_against_it(self):
        # The last show under a heading is followed by adverts and the footer, which are not about it.
        raw = page([("January 2027", [block("Keep Me", "Saturday 9th January at 7.30pm")])])
        raw = raw.replace(b"</article>", b'<div class="promo"><p>Refunds for cancelled shows</p>'
                          b'<a href="/whats-on/type/film">Film</a></div></article>')
        last = block("Last Show", "Sunday 10th January at 7.30pm", ("comedy",)).encode()
        raw = raw.replace(b'<div class="promo">', last + b'<div class="promo">')
        self.assertIn(b"Refunds for cancelled shows", raw)
        out = StockportPlaza().parse(raw, NOW)
        self.assertEqual([r[0] for r in out["FOUND"]], ["Keep Me, Stockport Plaza", "Last Show, Stockport Plaza"])

    def test_two_listings_on_one_evening_are_both_left_out(self):
        # One stage: an early and a late house written as two listings. Neither can run the usual length.
        out = self.rows([("January 2027", [block("Comic (Early Show)", "Saturday 9th January at 6.30pm", ("comedy",)),
                                           block("Comic (Late Show)", "Saturday 9th January at 9.00pm", ("comedy",)),
                                           block("Comic", "Sunday 10th January at 7.30pm", ("comedy",))])])
        self.assertEqual(out["FOUND"], [["Comic, Stockport Plaza", "stock", "2027-01-10", "22:05", 0.4, 0, GO]])

    def test_matinee_listing_and_evening_listing_on_one_day_keeps_the_evening(self):
        # On the saved page: Macbeth at 1.00pm and Dr Jekyll & Mr Hyde at 7.00pm on Tuesday 27th April.
        rows = StockportPlaza().parse(StockportPlaza().sample(), NOW)["FOUND"]
        self.assertEqual([r for r in rows if r[2] == "2027-04-27"],
                         [["Dr Jekyll & Mr Hyde, Stockport Plaza", "stock", "2027-04-27", "21:35", 0.4, 0, GO]])

    def test_the_same_listing_under_two_months_is_one_row(self):
        twice = block("Big Band", "Saturday 9th January at 7.30pm")
        out = self.rows([("December 2026", [twice]), ("January 2027", [twice])])
        self.assertEqual(out["FOUND"], [["Big Band, Stockport Plaza", "stock", "2027-01-09", "22:05", 0.4, 0, GO]])

    def test_yesterday_is_left_out_and_today_is_kept(self):
        out = self.rows([("December 2026", [block("Yesterday", "Monday 28th December at 7.30pm"),
                                            block("Tonight", "Tuesday 29th December at 7.30pm")])])
        self.assertEqual([r[0] for r in out["FOUND"]], ["Tonight, Stockport Plaza"])

    def test_no_more_than_sixty_rows(self):
        first = D.date(2027, 1, 1)
        blocks = []
        for i in range(70):
            d = first + D.timedelta(days=i)
            blocks.append((d.strftime("%B %Y"), [block(f"Show {i:02d}", d.strftime(f"%A {d.day}th %B at 7.30pm"))]))
        rows = self.rows(blocks)["FOUND"]
        self.assertEqual(len(rows), 60)
        self.assertEqual(rows[-1][2], "2027-03-01")     # the nearest sixty are kept

    def test_text_is_made_safe(self):
        out = self.rows([("January 2027", [block("Rock &amp; Roll <b>Night</b> \u2013 Live", "Saturday 9th January at 7.30pm")])])
        self.assertEqual(out["FOUND"][0][0], "Rock & Roll Night - Live, Stockport Plaza")
        self.assertTrue(core.ROW_OK["FOUND"](out["FOUND"][0], core.uk(NOW).date()))


class Refuses(unittest.TestCase):
    def test_wrong_replies(self):
        src = StockportPlaza()
        for raw in (b"", b"<html><body><h1>503 Service Unavailable</h1></body></html>", b'{"error": "not found"}',
                    b"<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>",
                    "text, not bytes", None,
                    # shows but no month headings
                    b"<html><body>" + b"".join(block("A", "Saturday 9th January at 7.30pm").encode() for _ in range(12)) + b"</body></html>"):
            with self.assertRaises(core.Bad):
                src.parse(raw, NOW)

    def test_unreadable_dates(self):
        blocks = [block(f"Show {i}", "9/1/27 19:30") for i in range(12)]
        raw = ('<html><body><p class="monthName">January 2027</p>' + "".join(blocks) + "</body></html>").encode()
        with self.assertRaises(core.Bad):
            StockportPlaza().parse(raw, NOW)

    def test_a_healthy_page_with_nothing_soon_is_not_an_error(self):
        out = StockportPlaza().parse(page([]), NOW)     # only films
        self.assertEqual(out, {"FOUND": []})


if __name__ == "__main__":
    unittest.main()
