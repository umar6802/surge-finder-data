"""Checks the Warehouse Project source against the saved calendar page and some hand-built ones."""
import datetime as D
import re
import unittest

from . import core
from . import src_warehouse_project as whp

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)    # the day the sample was saved
NYE = ["New Year's Eve: Defected + Glitterbox, Depot Mayfield", "picc", "2026-12-31", "04:00", 0.62, 1]


def at(y, mo, d, h=12, mi=0):
    return D.datetime(y, mo, d, h, mi, tzinfo=core.UTC)


def earlier(raw):
    """The saved page as it looked earlier in the season: nothing filed under past nights yet."""
    return raw.replace(b'<div class="historic-event">', b'<div class="was-historic-event">')


def night(date, name, time="21:00 &#8212; 04:00", venue="Depot Mayfield", before="", after="", historic=False):
    """One night in the page's own markup."""
    tp = f'<span class="tp">{before}</span>' if before else ""
    ts = f'<span class="ts">{after}</span>' if after else ""
    item = f'''<div class="calendar-item event-listing ">
    <div class="e-content">
        <div class="event-detail">
            <span class="date">{date}</span>
            <a href="https://thewarehouseproject.com/events/x/" aria-label="{name}, {date} - More info and tickets">
            <h3 class="title">
                {tp}
                {name}                {ts}
            </h3>
            </a>
            <p>SOMEONE<br />
SOMEONE ELSE</p>
        </div>
        <div class="venue-time">
            <span class="venue">{venue}</span>
            <span class="time">
                {time}                </span>
        </div>
        <div class="button-links"><a class="bordered-link c-onsale" href="https://example.com/">Buy Now</a></div>
    </div>
</div>
<div class="modal" id="modal-" aria-hidden="true"><div class="modal-outer"><iframe src=""></iframe></div></div>
'''
    return f'<div class="historic-event">\n{item}</div>\n' if historic else item


def calendar(*parts, title="Calendar | The Warehouse Project"):
    return ("<!DOCTYPE html>\n<html lang=\"en-GB\"><head><title>" + title + "</title></head><body>"
            '<div class="mw-container padded"><div class="column-set events-upcoming-listing">'
            + "".join(parts) + "</div></div></body></html>").encode()


def heading(month, year):
    return f'<h2 id="{month}-{year}" class="calendar-item anchor-date"><span>{month.title()}</span></h2>\n'


class Rows(unittest.TestCase):
    def setUp(self):
        self.src = whp.WarehouseProject()
        self.raw = self.src.sample()

    def found(self, raw, now):
        return self.src.parse(raw, now)["FOUND"]

    def test_sample_rows(self):
        # Saved on 29 December: every night but New Year's Eve is over.
        self.assertEqual(self.src.parse(self.raw, NOW), {"FOUND": [NYE]})

    def test_rows_earlier_in_the_season(self):
        rows = self.found(earlier(self.raw), at(2026, 12, 2))
        self.assertEqual(len(rows), 12)
        self.assertEqual(rows[:5], [
            ["Kneecap, Depot Mayfield", "picc", "2026-12-03", "23:00", 0.62, 1],
            ["Sammy Virji, Depot Mayfield", "picc", "2026-12-04", "03:00", 0.4, 1],
            ["FAC51 The Haçienda, Depot Mayfield", "picc", "2026-12-05", "03:00", 0.62, 1],
            ["Hit & Run, Depot Mayfield", "picc", "2026-12-10", "03:00", 0.4, 1],
            ["Tiësto, Depot Mayfield", "picc", "2026-12-11", "03:00", 0.62, 1],
        ])
        self.assertEqual(rows[-1], NYE)
        # A night that starts in the afternoon and ends at midnight: 00:00 on its start date.
        self.assertIn(["Rampa + &ME, Depot Mayfield", "picc", "2026-09-19", "00:00", 0.62, 1],
                      self.found(earlier(self.raw), at(2026, 9, 17)))

    def test_every_row_passes_the_site_checks(self):
        for now in (NOW, at(2026, 9, 17), at(2026, 10, 9, 23, 30), at(2026, 11, 1), at(2027, 1, 1, 3, 30)):
            today = core.uk(now).date()
            for raw in (self.raw, earlier(self.raw)):
                rows = self.found(raw, now)
                for r in rows:
                    self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
                    self.assertEqual(r[5], 1)       # only printed finish times are used
                    self.assertEqual(r[1], "picc")
                self.assertLessEqual(len(rows), 30)

    def test_cap_of_30_rows_keeps_the_soonest(self):
        rows = self.found(earlier(self.raw), at(2026, 9, 17))      # all 34 nights still to come
        self.assertEqual(len(rows), 30)
        self.assertEqual((rows[0][2], rows[-1][2]), ("2026-09-18", "2026-12-19"))
        self.assertEqual(rows, sorted(rows, key=lambda r: r[2]))

    def test_same_input_same_output(self):
        for now in (NOW, at(2026, 9, 17)):
            self.assertEqual(self.src.parse(earlier(self.raw), now), self.src.parse(earlier(self.src.sample()), now))

    def test_names_are_tidied_from_capitals(self):
        tidy = whp._tidy_case
        self.assertEqual(tidy("NEW YEAR\u2019S EVE: DEFECTED + GLITTERBOX"), "New Year's Eve: Defected + Glitterbox")
        self.assertEqual(tidy("THE STREETS \u2013 A GRAND DON\u2019T COME FOR FREE"), "The Streets \u2013 A Grand Don't Come for Free")
        self.assertEqual(tidy("20 YEARS OF THE WAREHOUSE PROJECT"), "20 Years of The Warehouse Project")
        self.assertEqual(tidy("KI/KI"), "KI/KI")
        self.assertEqual(tidy("RNB & SLOW JAMS"), "RNB & Slow Jams")
        self.assertEqual(tidy("XXL TECHNO MANCHESTER"), "XXL Techno Manchester")
        self.assertEqual(tidy("doof \u2013 HANNAH LAING"), "doof \u2013 Hannah Laing")
        self.assertEqual(tidy("Already Mixed Case"), "Already Mixed Case")

    def test_labels_are_not_part_of_the_name(self):
        raw = calendar(heading("december", 2026),
                       night("Thursday 31 December", "NEW YEAR&#8217;S EVE: DEFECTED + GLITTERBOX", before="FINAL TICKETS"),
                       night("Wednesday 30 December", "MORGAN SEATREE", "20:00 &#8212; 02:00", after="CONCOURSE ONLY"))
        self.assertEqual(self.found(raw, NOW), [
            ["Morgan Seatree, Depot Mayfield", "picc", "2026-12-30", "02:00", 0.4, 1],     # smaller room, lower weight
            NYE,
        ])


class Clocks(unittest.TestCase):
    """The page prints UK clock times. The row keeps the start date even when the night ends next morning."""

    def setUp(self):
        self.src = whp.WarehouseProject()
        self.raw = earlier(self.src.sample())

    def days(self, now):
        return [r[2] for r in self.src.parse(self.raw, now)["FOUND"]]

    def test_summer_time_night_in_progress(self):
        # Friday 9 October 2026, 20:00 to 04:00, in British Summer Time: it ends at 03:00 UTC.
        row = ["Worried About Henry, Depot Mayfield", "picc", "2026-10-09", "04:00", 0.62, 1]
        half_past_midnight = at(2026, 10, 9, 23, 30)              # 00:30 on the 10th in Manchester
        self.assertEqual(core.uk_stamp(half_past_midnight), "2026-10-10 00:30")
        rows = self.src.parse(self.raw, half_past_midnight)["FOUND"]
        self.assertEqual(rows[0], row)
        self.assertTrue(core.ROW_OK["FOUND"](row, core.uk(half_past_midnight).date()))
        self.assertEqual(self.days(at(2026, 10, 10, 2, 30))[0], "2026-10-09")    # 03:30 UK: still going
        # 04:30 and 06:59 UK: over, but the crowd is still leaving, so the row stays.
        for later in (at(2026, 10, 10, 3, 30), at(2026, 10, 10, 5, 59)):
            rows = self.src.parse(self.raw, later)["FOUND"]
            self.assertEqual(rows[0], row)
            self.assertTrue(core.ROW_OK["FOUND"](rows[0], D.date(2026, 10, 10)))
        self.assertEqual(self.days(at(2026, 10, 10, 6, 0))[0], "2026-10-10")     # 07:00 UK: three hours on, gone

    def test_winter_night_in_progress(self):
        # New Year's Eve, 21:00 to 04:00 GMT.
        self.assertEqual(self.src.parse(self.raw, at(2027, 1, 1, 3, 30))["FOUND"], [NYE])
        # The daily run is at 04:41 UTC, 41 minutes after this finish: the row must still be there.
        self.assertEqual(self.src.parse(self.raw, at(2027, 1, 1, 4, 41))["FOUND"], [NYE])
        self.assertTrue(core.ROW_OK["FOUND"](NYE, D.date(2027, 1, 1)))
        self.assertEqual(self.src.parse(self.raw, at(2027, 1, 1, 6, 59))["FOUND"], [NYE])
        self.assertEqual(self.src.parse(self.raw, at(2027, 1, 1, 7, 0)), {"FOUND": []})
        # A 04:30 finish in winter (27 November), 11 minutes before the daily run.
        rows = self.src.parse(self.raw, at(2026, 11, 28, 4, 41))["FOUND"]
        self.assertEqual(rows[0], ["20 Years of The Warehouse Project, Depot Mayfield", "picc", "2026-11-27", "04:30", 0.62, 1])
        self.assertEqual(rows[1][2], "2026-11-28")

    def test_night_the_clocks_go_back(self):
        # Saturday 24 October 2026, 21:00 to 03:00. Summer time ends at 2am on the 25th, so
        # the printed 03:00 is 03:00 GMT. The row keeps the printed times.
        self.assertEqual(whp._end_moment(D.date(2026, 10, 24), "21:00", "03:00"), at(2026, 10, 25, 3, 0))
        rows = self.src.parse(self.raw, at(2026, 10, 24, 12))["FOUND"]
        self.assertEqual(rows[0], ["Duke Dumont, Depot Mayfield", "picc", "2026-10-24", "03:00", 0.62, 1])
        self.assertEqual(self.days(at(2026, 10, 25, 5, 59))[0], "2026-10-24")
        self.assertEqual(self.days(at(2026, 10, 25, 6, 0))[0], "2026-10-30")

    def test_end_moment(self):
        day = D.date(2026, 10, 9)
        self.assertEqual(whp._end_moment(day, "20:00", "04:00"), at(2026, 10, 10, 3, 0))      # summer
        self.assertEqual(whp._end_moment(D.date(2026, 12, 31), "21:00", "04:00"), at(2027, 1, 1, 4, 0))
        self.assertEqual(whp._end_moment(D.date(2026, 12, 3), "19:00", "23:00"), at(2026, 12, 3, 23, 0))
        self.assertEqual(whp._end_moment(D.date(2026, 9, 19), "16:00", "00:00"), at(2026, 9, 19, 23, 0))
        self.assertIsNone(whp._end_moment(day, "21:00", "08:00"))     # 08:00 would be read as the same morning
        self.assertIsNone(whp._end_moment(day, "02:00", "05:00"))     # which night?
        self.assertIsNone(whp._end_moment(day, "10:00", "05:00"))     # 19 hours is not one night

    def test_season_over_is_healthy_and_empty(self):
        self.assertEqual(self.src.parse(self.raw, at(2027, 2, 1)), {"FOUND": []})
        self.assertEqual(self.src.parse(self.src.sample(), at(2027, 2, 1)), {"FOUND": []})


class LeftOut(unittest.TestCase):
    def setUp(self):
        self.src = whp.WarehouseProject()
        self.raw = self.src.sample()
        self.good = night("Thursday 31 December", "NEW YEAR&#8217;S EVE: DEFECTED + GLITTERBOX")

    def found(self, *parts, now=NOW):
        return self.src.parse(calendar(*parts), now)["FOUND"]

    def test_no_finish_time(self):
        out = self.src.parse(calendar(heading("december", 2026), self.good,
                                      night("Wednesday 30 December", "KALUKI", "21:00"),
                                      night("Tuesday 29 December", "SOLOMUN", "")), NOW)
        self.assertEqual(out["FOUND"], [NYE])
        self.assertEqual(out["_notes"], ["Kaluki on 2026-12-30: no finish time on the page, so it is left out",
                                         "Solomun on 2026-12-29: no finish time on the page, so it is left out"])

    def test_times_that_are_not_one_night(self):
        rows = self.found(heading("december", 2026), self.good,
                          night("Wednesday 30 December", "ALL NIGHTER", "21:00 &#8212; 08:00"),
                          night("Wednesday 30 December", "SMALL HOURS", "02:00 &#8212; 05:00"),
                          night("Wednesday 30 December", "EARLY SHOW", "19:00 &#8212; 23:00"))
        self.assertEqual(rows, [["Early Show, Depot Mayfield", "picc", "2026-12-30", "23:00", 0.62, 1], NYE])

    def test_finish_to_be_confirmed(self):
        # Words where the times should be mean "not published yet": left out, and the page is still healthy.
        out = self.src.parse(calendar(heading("december", 2026),
                                      night("Thursday 31 December", "NEW YEAR&#8217;S EVE", "TBC"),
                                      night("Wednesday 30 December", "KALUKI", "Times to be announced")), NOW)
        self.assertEqual(out["FOUND"], [])
        self.assertEqual(out["_notes"], ["Kaluki on 2026-12-30: no finish time on the page, so it is left out",
                                         "New Year's Eve on 2026-12-31: no finish time on the page, so it is left out"])

    def test_twelve_hour_clock_is_not_guessed(self):
        # "9:00 - 4:00" or "10:00 - 4:00" could only be evening times by guessing. Nothing is guessed.
        rows = self.found(heading("december", 2026), self.good,
                          night("Wednesday 30 December", "KALUKI", "9:00 &#8212; 4:00"),
                          night("Wednesday 30 December", "SOLOMUN", "10:00 &#8212; 4:00"))
        self.assertEqual(rows, [NYE])

    def test_name_with_damaged_letters_is_left_out(self):
        raw = calendar(heading("december", 2026), self.good, night("Wednesday 30 December", "TI\xcbSTO"))
        self.assertEqual(self.src.parse(raw, NOW)["FOUND"][0][0], "Ti\xebsto, Depot Mayfield")
        damaged = raw.replace("TI\xcbSTO".encode(), b"TI\xcbSTO")      # the letter as one wrong byte
        self.assertEqual(self.src.parse(damaged, NOW)["FOUND"], [NYE])

    def test_concourse_named_in_the_venue_line(self):
        rows = self.found(heading("december", 2026),
                          night("Wednesday 30 December", "KALUKI", venue="Depot Mayfield - Concourse"))
        self.assertEqual(rows, [["Kaluki, Depot Mayfield", "picc", "2026-12-30", "04:00", 0.4, 1]])

    def test_other_venues(self):
        rows = self.found(heading("december", 2026), self.good,
                          night("Wednesday 30 December", "KALUKI", venue="Platt Fields Park"),
                          night("Wednesday 30 December", "SOLOMUN", venue="Albert Hall"),
                          night("Wednesday 30 December", "OVERMONO", venue=""))
        self.assertEqual(rows, [NYE])

    def test_cancelled_postponed_or_moved(self):
        rows = self.found(heading("december", 2026), self.good,
                          night("Wednesday 30 December", "KALUKI", before="CANCELLED"),
                          night("Wednesday 30 December", "SOLOMUN", after="POSTPONED"),
                          night("Wednesday 30 December", "OVERMONO - RESCHEDULED"),
                          night("Wednesday 30 December", "TIESTO", after="MOVED TO 2 JANUARY"))
        self.assertEqual(rows, [NYE])

    def test_year_comes_from_the_heading_and_must_fit_the_weekday(self):
        # 31 December 2026 is a Thursday.
        self.assertEqual(self.found(heading("december", 2026), self.good), [NYE])
        self.assertEqual(self.found(heading("december", 2026), self.good,
                                    night("Friday 31 December", "WRONG WEEKDAY")), [NYE])
        # A heading for the wrong year does not fit the weekday: left out rather than guessed.
        with self.assertRaises(core.Bad):
            self.found(heading("december", 2027), self.good)
        self.assertEqual(self.found(heading("december", 2026), self.good, heading("december", 2027),
                                    night("Thursday 30 December", "NEXT YEAR")), [NYE])

    def test_year_without_a_heading_comes_from_the_weekday(self):
        no_headings = re.sub(rb'<h2 id="[a-z]+-\d{4}" class="calendar-item anchor-date">.*?</h2>', b"", self.raw, flags=re.S)
        self.assertNotIn(b"anchor-date", no_headings)
        for now in (NOW, at(2026, 9, 17), at(2026, 12, 2)):
            self.assertEqual(self.src.parse(earlier(no_headings), now), self.src.parse(earlier(self.raw), now))
        # New Year's Day 2027 is a Friday; the same words with the wrong weekday fit no year nearby.
        self.assertEqual(self.found(night("Friday 1 January", "KALUKI")),
                         [["Kaluki, Depot Mayfield", "picc", "2027-01-01", "04:00", 0.62, 1]])
        self.assertEqual(self.found(self.good, night("Monday 1 January", "KALUKI")), [NYE])
        # A year printed on the page is used, and still has to fit the weekday.
        self.assertEqual(self.found(night("Friday 1 January 2027", "KALUKI"))[0][2], "2027-01-01")
        self.assertEqual(self.found(self.good, night("Friday 1 January 2028", "KALUKI")), [NYE])

    def test_filed_under_past_nights_but_dated_ahead(self):
        # On 8 October the saved page (from late December) files the autumn nights as past.
        # That clash means the dates cannot be trusted, so they are left out.
        self.assertEqual(self.src.parse(self.raw, at(2026, 10, 8))["FOUND"], [NYE])
        self.assertEqual(len(self.src.parse(earlier(self.raw), at(2026, 10, 8))["FOUND"]), 28)

    def test_too_far_ahead(self):
        self.assertEqual(self.found(heading("december", 2026), self.good, now=at(2026, 1, 15)), [])


class BadReplies(unittest.TestCase):
    def setUp(self):
        self.src = whp.WarehouseProject()
        self.raw = self.src.sample()

    def bad(self, raw):
        with self.assertRaises(core.Bad):
            self.src.parse(raw, NOW)

    def test_not_the_page(self):
        self.bad(b"")
        self.bad(b'{"code":"rest_forbidden"}')
        self.bad(b"<!DOCTYPE html><html><head><title>403 Forbidden</title></head><body><h1>Forbidden</h1></body></html>")
        self.bad(b"<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>")
        self.bad(calendar(night("Thursday 31 December", "NYE"), title="ERROR: The request could not be satisfied"))

    def test_page_cut_short(self):
        # The coming nights are at the foot of the page, so a reply that stops early would
        # look like "nothing coming up" and the New Year's Eve row would be taken away.
        for part in (0.3, 0.5, 0.9, 0.97, 0.999):
            self.bad(self.raw[:int(len(self.raw) * part)])

    def test_unexpected_types(self):
        for raw in (None, 5, [self.raw], {"page": self.raw}):
            self.bad(raw)
        self.assertEqual(self.src.parse(self.raw.decode(), NOW), self.src.parse(self.raw, NOW))

    def test_layout_changed(self):
        # The nights are still on the page but under other class names.
        self.bad(self.raw.replace(b"calendar-item event-listing", b"cal-row"))
        self.bad(self.raw.replace(b'class="date"', b'class="when"'))
        self.bad(self.raw.replace(b'class="title"', b'class="heading"'))
        # Times printed another way.
        self.bad(re.sub(rb"(\d\d):00\s+&#8212; (\d\d):00", rb"\1pm til \2am", self.raw))

    def test_empty_calendar_between_seasons_is_healthy(self):
        out = self.src.parse(calendar(), NOW)
        self.assertEqual(out["FOUND"], [])
        self.assertEqual(out["_notes"], ["the calendar page lists no nights (normal between seasons)"])
        # ...but not if the page is some other page of the site.
        self.bad(calendar(title="The Warehouse Project"))

    def test_one_odd_night_is_skipped_quietly(self):
        raw = calendar(heading("december", 2026),
                       night("Thursday 31 December", "NEW YEAR&#8217;S EVE: DEFECTED + GLITTERBOX"),
                       night("Wednesday 30 December", "KALUKI", "19:00 &#8212; 23:00"),
                       night("Sometime soon", "MYSTERY"))
        self.assertEqual([r[2] for r in self.src.parse(raw, NOW)["FOUND"]], ["2026-12-30", "2026-12-31"])


if __name__ == "__main__":
    unittest.main()
