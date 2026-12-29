"""Checks the Manchester Central source against the saved pages and some hand-built ones."""
import datetime as D
import re
import unittest
from unittest import mock

from . import core
from . import src_manchester_central as mc

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)    # the day the sample was saved
SHOWS = "Destinations: The Holiday & Travel Show + Caravan, Motorhome & Holiday Show, Manchester Central"


def at(y, mo, d, h=12, mi=0):
    return D.datetime(y, mo, d, h, mi, tzinfo=core.UTC)


def event(path, name, days, audience="Open to public", summary="A show for everyone.", category="Public Events"):
    """One event teaser in the page's own markup. days: (start, start in words, end, end in words)."""
    cats = (f'''<div class="field field--name-field-event-categories field--type-entity-reference field__items">
              <div class="field__item"><a href="/taxonomy/term/1" hreflang="en">{category}</a></div></div>'''
            if category else "")
    items = "".join(
        f'<div class="field__item"><time datetime="{a}" class="datetime">{ta}</time>\n'
        f'<time datetime="{b}" class="datetime">{tb}</time>\n</div>\n' for a, ta, b, tb in days)
    return f'''<div class="views-row"><article about="/events/{path}" class="node node--type-event node--view-mode-teaser">
  <div class="node__content"><div class="event-wrap"><a href="/events/{path}" class="field-group-link" hreflang="en">
  <div class="field field--name-field-image-anonymous field__item">  <img loading="lazy" src="/x.jpg" alt="" />
</div><div class="event-wrap-inner">
  <div class="field field--name-field-display-title field--type-string field--label-visually_hidden">
    <div class="field__label visually-hidden">Title</div>
    <div class="field__item"><h2><a href="/events/{path}" hreflang="en">{name}</a></h2></div></div>
  <div class="clearfix text-formatted field field--name-body field__item">{summary}</div>
  <div class="field field--name-field-smart-dates field--type-smartdate field--label-above">
    <div class="field__label">Dates</div><div class="field__items">{items}</div></div>
  </div></a></div>
  {cats}
  <div class="field field--name-field-privacy-status field--type-list-string field__item">{audience}</div>
  </div></article></div>'''


def page(*events, title="Upcoming Events | Manchester Central"):
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><title>" + title + "</title></head><body><main>"
            '<article about="/events" class="node node--type-page">' + "".join(events)
            + "</article></main></body></html>").encode()


def one_day(day, start, end, offset="+00:00", words=("", "")):
    return (f"{day}T{start}:00{offset}", words[0], f"{day}T{end}:00{offset}", words[1])


class Rows(unittest.TestCase):
    def setUp(self):
        self.src = mc.ManchesterCentral()
        self.raw = self.src.sample()

    def found(self, raw, now):
        return self.src.parse(raw, now)["FOUND"]

    def test_sample_rows(self):
        self.assertEqual(self.found(self.raw, NOW), [
            ["The Manchester Motor Show, Manchester Central", "deansgate", "2027-01-09", "16:00", 0.45, 1],
            ["The Manchester Motor Show, Manchester Central", "deansgate", "2027-01-10", "15:00", 0.45, 1],
            [SHOWS, "deansgate", "2027-01-14", "16:30", 0.45, 1],
            [SHOWS, "deansgate", "2027-01-15", "16:30", 0.45, 1],
            [SHOWS, "deansgate", "2027-01-16", "16:30", 0.45, 1],
            [SHOWS, "deansgate", "2027-01-17", "16:00", 0.45, 1],
            ["A Place in the Sun Live Manchester, Manchester Central", "deansgate", "2027-02-26", "16:00", 0.45, 1],
            ["A Place in the Sun Live Manchester, Manchester Central", "deansgate", "2027-02-27", "16:00", 0.45, 1],
            ["AnimeCon Manchester, Manchester Central", "deansgate", "2027-02-27", "18:00", 0.45, 1],
        ])

    def test_every_row_passes_the_site_checks(self):
        for now in (NOW, at(2027, 1, 20), at(2027, 3, 1), at(2027, 3, 30)):
            today = core.uk(now).date()
            rows = self.found(self.raw, now)
            for r in rows:
                self.assertTrue(core.ROW_OK["FOUND"](r, today), r)
                self.assertEqual(r[5], 1)          # only published closing times are used
            self.assertLessEqual(len(rows), 40)

    def test_same_input_same_output(self):
        first = self.src.parse(self.raw, NOW)
        self.assertEqual(first, self.src.parse(self.src.sample(), NOW))
        # The page order in the dictionary does not matter, and one page may be passed bare.
        swapped = {"page1": self.raw["page1"], "page0": self.raw["page0"]}
        self.assertEqual(first, self.src.parse(swapped, NOW))
        self.assertEqual(first, self.src.parse(self.raw["page0"], NOW))
        self.assertEqual(self.found(self.raw, NOW), sorted(self.found(self.raw, NOW), key=lambda r: (r[2], r[3])))

    def test_only_the_next_60_days(self):
        days = [r[2] for r in self.found(self.raw, NOW)]
        self.assertEqual(max(days), "2027-02-27")              # 60 days after 29 December
        self.assertNotIn("2027-02-28", days)
        later = self.found(self.raw, at(2027, 1, 1))
        # Interchange is filed under "Conferences" on the page, so it carries the lower weight.
        self.assertIn(["Interchange 2027, Manchester Central", "deansgate", "2027-03-02", "17:30", 0.35, 1], later)
        self.assertNotIn("2027-03-03", [r[2] for r in later])

    def test_shows_that_close_together_share_one_row(self):
        rows = self.found(self.raw, NOW)
        self.assertEqual([r[0] for r in rows if r[2] == "2027-01-14"], [SHOWS])
        # Different closing times on one day are different crowds: two rows.
        self.assertEqual([r[3] for r in rows if r[2] == "2027-02-27"], ["16:00", "18:00"])

    def test_same_event_on_two_pages_is_used_once(self):
        raw = {"page0": self.raw["page0"], "page1": self.raw["page0"]}
        self.assertEqual(self.found(raw, NOW), self.found(self.raw, NOW))

    def test_evening_talk(self):
        rows = self.found(self.raw, at(2027, 3, 1))
        self.assertIn(["An Evening with Gabor Mate in Manchester: The Myth of Normal, Manchester Central",
                       "deansgate", "2027-03-13", "21:30", 0.45, 1], rows)


class LeftOut(unittest.TestCase):
    def setUp(self):
        self.src = mc.ManchesterCentral()
        self.raw = self.src.sample()

    def found(self, raw, now):
        return self.src.parse(raw, now)["FOUND"]

    def test_2359_is_not_a_closing_time(self):
        # The awards dinner on 25 February is listed 18:30 to 23:59.
        rows = self.found(self.raw, at(2027, 1, 20))
        self.assertNotIn("2027-02-25", [r[2] for r in rows])
        self.assertIn("2027-02-26", [r[2] for r in rows])
        raw = page(event("fair", "Winter Fair", [one_day("2027-01-05", "10:00", "23:59")]),
                   event("expo", "Model Rail Expo", [one_day("2027-01-05", "10:00", "17:00")]))
        out = self.src.parse(raw, NOW)
        self.assertEqual(out["FOUND"], [["Model Rail Expo, Manchester Central", "deansgate", "2027-01-05", "17:00", 0.45, 1]])
        self.assertEqual(out["_notes"], ["Winter Fair on 2027-01-05: no closing time published (page shows 10:00 to 23:59)"])

    def test_private_dinner_left_out_but_trade_show_kept(self):
        dinner = [one_day("2027-01-21", "18:30", "23:00")]
        private = page(event("a", "North West Property Awards", dinner, "Trade / professional only"),
                       event("b", "Northern Builders Exhibition", [one_day("2027-01-21", "09:00", "17:00")],
                             "Trade / professional only"))
        self.assertEqual(self.found(private, NOW),
                         [["Northern Builders Exhibition, Manchester Central", "deansgate", "2027-01-21", "17:00", 0.35, 1]])
        by_summary = page(event("a", "Insider Night", dinner, "Trade / professional only", "Our annual gala dinner."),
                          event("b", "Model Rail Expo", [one_day("2027-01-22", "10:00", "17:00")]))
        self.assertEqual([r[2] for r in self.found(by_summary, NOW)], ["2027-01-22"])
        # The same evening, when the page says it is open to the public, is a real crowd.
        public = page(event("a", "North West Property Awards", dinner, "Open to public"))
        self.assertEqual(self.found(public, NOW),
                         [["North West Property Awards, Manchester Central", "deansgate", "2027-01-21", "23:00", 0.45, 1]])

    def test_same_long_block_every_day_is_left_out(self):
        # Snooker is listed 13:00 to 23:00 on each of its 8 days: a filler, not a finish.
        out = self.src.parse(self.raw, at(2027, 3, 20))
        self.assertEqual(out["FOUND"], [])
        self.assertEqual(out["_notes"], ["Tour Championship Snooker: the same 13:00-23:00 block on all 8 days "
                                         "is not a real finish time, so it is left out"])
        # A three-day exhibition with ordinary opening hours is kept.
        rows = self.found(self.raw, at(2027, 2, 1))
        sun = [r[2:4] for r in rows if r[0].startswith("A Place in the Sun")]
        self.assertEqual(sun, [["2027-02-26", "16:00"], ["2027-02-27", "16:00"], ["2027-02-28", "16:00"]])
        # Two long days that close in the early evening are ordinary opening hours.
        two = page(event("a", "Comic Weekend", [one_day("2027-01-09", "09:00", "19:30"), one_day("2027-01-10", "09:00", "19:30")]))
        self.assertEqual([r[3] for r in self.found(two, NOW)], ["19:30", "19:30"])

    def test_long_block_that_runs_late_is_left_out_however_few_days_are_listed(self):
        # If the page only lists the snooker days that are left, the last two days must not
        # turn into "closes 23:00" rows.
        page2 = self.raw["page1"]
        listed = re.findall(rb'<div class="field__item"><time datetime="2027-0[34]-\d\dT13:00.*?</div>', page2, re.S)
        self.assertEqual(len(listed), 8)
        for gone in listed[:6]:
            page2 = page2.replace(gone, b"")
        out = self.src.parse({"page0": self.raw["page0"], "page1": page2}, at(2027, 4, 4, 9))
        self.assertEqual(out["FOUND"], [])
        self.assertEqual(out["_notes"], [
            "Tour Championship Snooker on 2027-04-04: no closing time published (page shows 13:00 to 23:00)",
            "Tour Championship Snooker on 2027-04-05: no closing time published (page shows 13:00 to 23:00)"])
        # One day, 12:00 to 22:30: ten and a half hours running late is sessions, not a closing time.
        raw = page(event("a", "Darts Night", [one_day("2027-01-09", "12:00", "22:30")]),
                   event("b", "Late Talk", [one_day("2027-01-09", "19:00", "22:30")]),
                   event("c", "Long Fair", [one_day("2027-01-10", "09:00", "21:30")]),
                   event("d", "Long Ball", [("2027-01-11T17:00:00+00:00", "", "2027-01-12T03:00:00+00:00", "")]))
        self.assertEqual([r[0:4] for r in self.found(raw, NOW)], [
            ["Late Talk, Manchester Central", "deansgate", "2027-01-09", "22:30"],
            ["Long Fair, Manchester Central", "deansgate", "2027-01-10", "21:30"]])

    def test_all_day_and_many_day_blocks_are_left_out(self):
        raw = page(event("a", "All Day Thing", [one_day("2027-01-05", "00:00", "23:00")]),
                   event("b", "One Long Block", [("2027-01-06T10:00:00+00:00", "", "2027-01-08T16:00:00+00:00", "")]),
                   event("c", "Backwards", [one_day("2027-01-07", "17:00", "10:00")]),
                   event("d", "Model Rail Expo", [one_day("2027-01-08", "10:00", "17:00")]))
        self.assertEqual([r[0] for r in self.found(raw, NOW)], ["Model Rail Expo, Manchester Central"])

    def test_evening_that_runs_past_midnight_keeps_its_start_date(self):
        raw = page(event("a", "Winter Ball", [("2027-01-09T19:00:00+00:00", "", "2027-01-10T01:00:00+00:00", "")]))
        self.assertEqual(self.found(raw, NOW), [["Winter Ball, Manchester Central", "deansgate", "2027-01-09", "01:00", 0.45, 1]])
        self.assertTrue(core.ROW_OK["FOUND"](self.found(raw, NOW)[0], core.uk(NOW).date()))
        # Still listed while it is running at half past midnight and while people leave,
        # gone three hours after it has finished.
        self.assertEqual(len(self.found(raw, at(2027, 1, 10, 0, 30))), 1)
        self.assertEqual(len(self.found(raw, at(2027, 1, 10, 3, 59))), 1)
        self.assertTrue(core.ROW_OK["FOUND"](self.found(raw, at(2027, 1, 10, 3, 59))[0], D.date(2027, 1, 10)))
        self.assertEqual(self.found(raw, at(2027, 1, 10, 4, 0)), [])
        # Ending at 08:00 the next day would be read by the site as 08:00 the same day: left out.
        late = page(event("a", "All Nighter", [("2027-01-09T19:00:00+00:00", "", "2027-01-10T08:00:00+00:00", "")]))
        self.assertEqual(self.found(late, NOW), [])

    def test_cancelled_left_out(self):
        raw = page(event("a", "CANCELLED: Model Rail Expo", [one_day("2027-01-05", "10:00", "17:00")]),
                   event("b", "Craft Fair (postponed)", [one_day("2027-01-06", "10:00", "17:00")]),
                   event("c", "Cat Show", [one_day("2027-01-07", "10:00", "17:00")]))
        self.assertEqual([r[0] for r in self.found(raw, NOW)], ["Cat Show, Manchester Central"])
        # The same words in the short description count too.
        raw = page(event("a", "Model Rail Expo", [one_day("2027-01-05", "10:00", "17:00")],
                         summary="This event has been cancelled. Ticket holders will be contacted."),
                   event("c", "Cat Show", [one_day("2027-01-07", "10:00", "17:00")]))
        self.assertEqual([r[0] for r in self.found(raw, NOW)], ["Cat Show, Manchester Central"])

    def test_day_that_has_closed_stays_three_hours_then_goes(self):
        # The Motor Show closes at 16:00 on 9 January. The row must not vanish while people are leaving.
        self.assertIn("2027-01-09", [r[2] for r in self.found(self.raw, at(2027, 1, 9, 12))])
        self.assertIn("2027-01-09", [r[2] for r in self.found(self.raw, at(2027, 1, 9, 16, 5))])
        self.assertIn("2027-01-09", [r[2] for r in self.found(self.raw, at(2027, 1, 9, 18, 59))])
        after = [r[2] for r in self.found(self.raw, at(2027, 1, 9, 19))]
        self.assertNotIn("2027-01-09", after)
        self.assertIn("2027-01-10", after)

    def test_conferences_and_trade_shows_weigh_less(self):
        day = [one_day("2027-01-21", "09:00", "17:00")]
        def weights(*events):
            return [r[4] for r in self.found(page(*events), NOW)]
        self.assertEqual(weights(event("a", "Rail Summit", day, "Open to public", category="Conferences")), [0.35])
        self.assertEqual(weights(event("a", "Print Expo", day, "Open to public", category="Trade Exhibitions")), [0.35])
        self.assertEqual(weights(event("a", "Print Expo", day, "Trade / professional only", category="Public Events")), [0.35])
        self.assertEqual(weights(event("a", "Cat Show", day, "Open to public", category="Public Events")), [0.45])
        self.assertEqual(weights(event("a", "Cat Show", day, "Open to public", category="")), [0.45])
        self.assertEqual(weights(event("a", "Cat Show", day, "", category="")), [0.45])
        # A public show sharing the day and closing time with a conference is still a public crowd.
        both = page(event("a", "Rail Summit", day, category="Conferences"), event("b", "Cat Show", day))
        self.assertEqual(self.found(both, NOW),
                         [["Rail Summit + Cat Show, Manchester Central", "deansgate", "2027-01-21", "17:00", 0.45, 1]])

    def test_name_with_damaged_letters_is_left_out(self):
        raw = page(event("a", "Caf\xe9 Fair", [one_day("2027-01-05", "10:00", "17:00")]),
                   event("b", "Cat Show", [one_day("2027-01-06", "10:00", "17:00")]),
                   event("c", "Dog Show", [one_day("2027-01-07", "10:00", "17:00")]))
        damaged = raw.replace("Caf\xe9".encode(), b"Caf\xe9")       # the letter as one wrong byte
        self.assertEqual([r[0] for r in self.found(raw, NOW)][0], "Caf\xe9 Fair, Manchester Central")
        self.assertEqual([r[0] for r in self.found(damaged, NOW)],
                         ["Cat Show, Manchester Central", "Dog Show, Manchester Central"])

    def test_cap_of_40_rows_keeps_the_soonest(self):
        start = D.date(2027, 1, 1)
        days = [one_day((start + D.timedelta(days=i)).isoformat(), "10:00", "17:00" if i % 2 else "16:00") for i in range(50)]
        rows = self.found(page(event("a", "Very Long Fair", days)), NOW)
        self.assertEqual(len(rows), 40)
        self.assertEqual((rows[0][2], rows[-1][2]), ("2027-01-01", "2027-02-09"))


class Clocks(unittest.TestCase):
    """Times on the page carry their own offset and are turned into UK time."""

    def setUp(self):
        self.src = mc.ManchesterCentral()
        self.now = at(2027, 6, 1)

    def found(self, raw, now=None):
        return self.src.parse(raw, now or self.now)["FOUND"]

    def test_summer_time_offset(self):
        raw = page(event("a", "Summer Comic Con", [one_day("2027-06-12", "10:00", "17:00", "+01:00",
                                                          ("Saturday June 12th 2027 10:00am", "5:00pm"))]))
        self.assertEqual(self.found(raw), [["Summer Comic Con, Manchester Central", "deansgate", "2027-06-12", "17:00", 0.45, 1]])

    def test_summer_time_given_in_utc_is_converted(self):
        # 16:00 UTC in June is 5pm in Manchester, and the page's own words agree.
        raw = page(event("a", "Summer Comic Con", [one_day("2027-06-12", "09:00", "16:00", "+00:00",
                                                          ("Saturday June 12th 2027 10:00am", "5:00pm"))]))
        self.assertEqual([r[2:4] for r in self.found(raw)], [["2027-06-12", "17:00"]])
        z = page(event("a", "Summer Comic Con", [("2027-06-12T09:00:00Z", "", "2027-06-12T16:00:00Z", "")]))
        self.assertEqual([r[2:4] for r in self.found(z)], [["2027-06-12", "17:00"]])

    def test_summer_evening_that_crosses_midnight_in_uk_time_only(self):
        # 18:00 to 23:30 UTC on 12 June is 7pm to half past midnight in Manchester:
        # the row keeps the 12th and says 00:30, which the site reads as the next morning.
        raw = page(event("a", "Summer Ball", [("2027-06-12T18:00:00+00:00", "Saturday June 12th 2027 7:00pm",
                                               "2027-06-12T23:30:00+00:00", "12:30am")]))
        self.assertEqual(self.found(raw), [["Summer Ball, Manchester Central", "deansgate", "2027-06-12", "00:30", 0.45, 1]])
        # 23:30 UTC on the 12th is already the 13th in Manchester.
        late = page(event("a", "Night Market", [("2027-06-12T23:30:00+00:00", "", "2027-06-13T03:00:00+00:00", "")]))
        self.assertEqual(self.found(late), [])       # starts 00:30: not an evening, so left out
        day = mc._day(mc._read_page(late)[1][0]["days"][0])
        self.assertEqual((day["day"], day["start"], day["finish"]), ("2027-06-13", "00:30", "04:00"))
        # The last night of summer time: 22:30 UTC on 30 October 2027 is 23:30 BST, and
        # 01:30 UTC on the 31st is 01:30 GMT after the clocks go back.
        change = page(event("a", "Autumn Ball", [("2027-10-30T18:00:00+00:00", "", "2027-10-31T01:30:00+00:00", "")]))
        self.assertEqual(self.found(change, at(2027, 10, 1)),
                         [["Autumn Ball, Manchester Central", "deansgate", "2027-10-30", "01:30", 0.45, 1]])

    def test_sample_summer_time_event_reads_as_uk_time(self):
        # The saved page 2 lists snooker at 13:00+01:00 to 23:00+01:00 from 29 March (clocks go forward on the 28th).
        events = mc._read_page(self.src.sample()["page1"])[1]
        day = mc._day(events[0]["days"][0])
        self.assertEqual((day["day"], day["start"], day["finish"]), ("2027-03-29", "13:00", "23:00"))
        self.assertEqual(core.uk_stamp(day["ends"]), "2027-03-29 23:00")
        self.assertEqual(day["ends"], D.datetime(2027, 3, 29, 22, 0, tzinfo=core.UTC))

    def test_words_and_machine_time_disagree(self):
        # The words say 5pm but the machine time works out at 6pm UK time: not trusted, left out.
        bad = event("a", "Summer Comic Con", [one_day("2027-06-12", "10:00", "17:00", "+00:00",
                                                     ("Saturday June 12th 2027 11:00am", "5:00pm"))])
        good = [event(c, f"Fair {c}", [one_day("2027-06-13", "10:00", "17:00", "+01:00")]) for c in "bc"]
        self.assertEqual([r[0] for r in self.found(page(bad, *good))],
                         ["Fair b + Fair c, Manchester Central"])
        wrong_day = event("a", "Summer Comic Con", [one_day("2027-06-12", "10:00", "17:00", "+01:00",
                                                           ("Sunday June 13th 2027 10:00am", "5:00pm"))])
        self.assertEqual(len(self.found(page(wrong_day, *good))), 1)
        # If most of the page is like that, the whole reply is refused.
        with self.assertRaises(core.Bad):
            self.src.parse(page(bad), self.now)

    def test_winter_words_agree_in_the_sample(self):
        events = mc._read_page(self.src.sample()["page0"])[1]
        self.assertEqual(len(events), 8)
        self.assertTrue(all(mc._day(g) for e in events for g in e["days"]))
        self.assertEqual(mc._printed_clock("Saturday January 9th 2027 10:00am"), "10:00")
        self.assertEqual(mc._printed_clock("12:30am"), "00:30")
        self.assertEqual(mc._printed_clock("12:00pm"), "12:00")
        self.assertEqual(mc._printed_day("Saturday January 9th 2027 10:00am"), "2027-01-09")


class BadReplies(unittest.TestCase):
    def setUp(self):
        self.src = mc.ManchesterCentral()
        self.raw = self.src.sample()

    def bad(self, raw):
        with self.assertRaises(core.Bad):
            self.src.parse(raw, NOW)

    def test_not_the_page(self):
        self.bad(b"")
        self.bad(b'{"events": []}')
        self.bad({})
        self.bad({"page1": self.raw["page1"]})
        self.bad(b"<!DOCTYPE html><html><head><title>403 Forbidden</title></head><body><h1>Forbidden</h1></body></html>")
        self.bad(b"<html><head><title>Just a moment...</title></head><body>Checking your browser</body></html>")
        # A good first page with an error page behind it is refused too.
        self.bad({"page0": self.raw["page0"], "page1": b"<html><head><title>Error</title></head><body></body></html>"})

    def test_no_events_on_the_first_page(self):
        self.bad(page())

    def test_no_events_on_a_later_page(self):
        # A later page is only asked for when the first links to it, so an empty one is not normal.
        self.bad({"page0": self.raw["page0"], "page1": page()})

    def test_page_cut_short(self):
        # A reply that stops half way must not quietly lose shows, or days of a show.
        whole = self.raw["page0"]
        for part in (0.3, 0.5, 0.8, 0.97):
            self.bad({"page0": whole[:int(len(whole) * part)]})
        # Page 2 cut after two snooker days would otherwise slip past the "same block every day" rule.
        page2 = self.raw["page1"]
        cut = page2[:page2.find(b"2027-03-31T13:00")]
        with self.assertRaises(core.Bad):
            self.src.parse({"page0": whole, "page1": cut}, at(2027, 3, 20))

    def test_unexpected_types(self):
        for raw in (None, 5, [self.raw["page0"]], {"page0": None}, {"page0": [self.raw["page0"]]}, {"page0": 5}):
            self.bad(raw)
        # Text instead of bytes is fine.
        as_text = {k: v.decode() for k, v in self.raw.items()}
        self.assertEqual(self.src.parse(as_text, NOW), self.src.parse(self.raw, NOW))

    def test_layout_changed(self):
        # The dates field renamed, or the times no longer machine-readable.
        self.bad({"page0": self.raw["page0"].replace(b"field--name-field-smart-dates", b"field--name-field-when")})
        self.bad({"page0": self.raw["page0"].replace(b"<time datetime=", b"<time data-when=")})
        self.bad({"page0": self.raw["page0"].replace(b"+00:00", b" nonsense")})

    def test_one_odd_event_is_skipped_quietly(self):
        odd = event("odd", "Odd One", [("soon", "", "later", "")])
        good = [event(c, f"Fair {c}", [one_day("2027-01-0%d" % i, "10:00", "17:00")]) for i, c in enumerate("abc", 5)]
        rows = self.src.parse(page(odd, *good), NOW)["FOUND"]
        self.assertEqual([r[0] for r in rows], ["Fair a, Manchester Central", "Fair b, Manchester Central", "Fair c, Manchester Central"])

    def test_page_with_events_all_beyond_60_days_is_healthy(self):
        raw = page(event("a", "Far Off Fair", [one_day("2027-06-12", "10:00", "17:00", "+01:00")]))
        self.assertEqual(self.src.parse(raw, NOW), {"FOUND": []})


class Fetching(unittest.TestCase):
    """At most three requests, and no more than the 60 days need."""

    def fetch(self, now, pages):
        asked = []

        def fake_get(url, **kw):
            asked.append(url)
            return pages[len(asked) - 1]

        with mock.patch.object(mc, "get", fake_get), mock.patch.object(mc.time, "sleep", lambda s: None), \
                mock.patch.object(core, "utcnow", lambda: now):
            return mc.ManchesterCentral().fetch({}), asked

    def test_one_request_when_the_first_page_covers_60_days(self):
        raw = mc.ManchesterCentral().sample()
        got, asked = self.fetch(NOW, [raw["page0"], raw["page1"]])
        self.assertEqual(asked, [mc.URL])
        self.assertEqual(list(got), ["page0"])

    def test_second_page_when_needed_and_never_past_the_last(self):
        raw = mc.ManchesterCentral().sample()
        got, asked = self.fetch(at(2027, 2, 1), [raw["page0"], raw["page1"]])
        self.assertEqual(asked, [mc.URL, mc.URL + "?page=1"])
        self.assertEqual(got, raw)

    def test_long_show_at_the_foot_of_the_page_does_not_hide_the_next_page(self):
        # The last show on page 1 starts inside the 60 days and runs beyond them. Shows on
        # page 2 start later, but may still start inside the 60 days, so page 2 is asked for.
        start = D.date(2027, 2, 20)
        long_show = event("a", "Long Fair", [one_day((start + D.timedelta(days=i)).isoformat(), "10:00", "17:00")
                                             for i in range(12)])
        first = page(long_show + '<a href="?page=1">2</a>')
        second = page(event("b", "Cat Show", [one_day("2027-02-25", "10:00", "18:00")]))
        got, asked = self.fetch(NOW, [first, second])
        self.assertEqual(asked, [mc.URL, mc.URL + "?page=1"])
        self.assertIn(["Cat Show, Manchester Central", "deansgate", "2027-02-25", "18:00", 0.45, 1],
                      mc.ManchesterCentral().parse(got, NOW)["FOUND"])

    def test_page_not_in_date_order_is_not_trusted_to_be_the_end(self):
        far = event("a", "Far Fair", [one_day("2027-06-12", "10:00", "17:00", "+01:00")])
        near = event("b", "Near Fair", [one_day("2027-01-05", "10:00", "17:00")])
        got, asked = self.fetch(NOW, [page(far + near + '<a href="?page=1">2</a>'), page(near)])
        self.assertEqual(asked, [mc.URL, mc.URL + "?page=1"])
        # In date order and already past the 60 days: one request.
        got, asked = self.fetch(NOW, [page(near + far + '<a href="?page=1">2</a>'), page(near)])
        self.assertEqual(asked, [mc.URL])

    def test_note_when_the_list_runs_past_three_pages(self):
        near = [event(c, f"Fair {c}", [one_day("2027-01-0%d" % i, "10:00", "17:00")]) for i, c in enumerate("abc", 5)]
        pages = {"page%d" % i: page(near[i] + '<a href="?page=%d">next</a>' % (i + 1)) for i in range(3)}
        out = mc.ManchesterCentral().parse(pages, NOW)
        self.assertEqual(len(out["FOUND"]), 3)
        self.assertEqual(out["_notes"], ["the list runs past 3 pages inside the 60 days; later shows are not read"])

    def test_never_more_than_three(self):
        near = event("a", "Fair", [one_day("2027-01-05", "10:00", "17:00")])
        more = page(near + '<a href="?page=1">2</a><a href="?page=2">3</a><a href="?page=3">4</a><a href="?page=4">5</a>')
        got, asked = self.fetch(NOW, [more] * 6)
        self.assertEqual(asked, [mc.URL, mc.URL + "?page=1", mc.URL + "?page=2"])
        self.assertEqual(sorted(got), ["page0", "page1", "page2"])


if __name__ == "__main__":
    unittest.main()
