"""Checks the cancelled-trains source: right rows, right times, and silence when unsure."""
import datetime as D
import json
import os
import unittest
from unittest import mock

from . import core, places
from . import src_rail_boards as rb

SRC = rb.RailBoards()
# The moment the saved sample pretends to have been fetched: 23:10 on a winter Tuesday.
NOW = D.datetime(2026, 12, 29, 23, 10, tzinfo=core.UTC)
# A summer evening, 18:05 UK time, when UK clocks are an hour ahead of UTC.
SUMMER = D.datetime(2026, 7, 14, 17, 5, tzinfo=core.UTC)

# Lime Street has 8 of 11 cancelled. The others have 4 of 4, 4 of 8 and 5 of 12: only a few trains each.
SAMPLE_ROWS = [
    ["2026-12-29 23:00", "2026-12-30 01:00", "lime", 0.2,
     "Most trains from Liverpool Lime Street cancelled in the next 2 hours (National Rail)"],
    ["2026-12-29 23:00", "2026-12-30 01:00", "bburn", 0.12,
     "A few trains from Blackburn cancelled in the next 2 hours, nearly all of those due (National Rail)"],
    ["2026-12-29 23:00", "2026-12-30 01:00", "pstn pcity", 0.12,
     "A few trains from Preston cancelled in the next 2 hours, about half of those due (National Rail)"],
    ["2026-12-29 23:00", "2026-12-30 01:00", "picc", 0.12,
     "A few trains from Manchester Piccadilly cancelled in the next 2 hours, about a third of those due (National Rail)"],
]


def few(name, share, span="in the next 2 hours"):
    """The line for a station with fewer than 6 cancelled trains."""
    return f"A few trains from {name} cancelled {span}, {share} of those due (National Rail)"


def stamp(when):
    """A board time the way the feed writes it: UK time, seven decimal places, with the offset."""
    t = core.uk(when)
    off = t.strftime("%z")
    return t.strftime("%Y-%m-%dT%H:%M:%S") + ".1234567" + off[:3] + ":" + off[3:]


def trains(when, total, cancelled, every=10, first=5):
    """`total` departures `every` minutes apart from `first` minutes after `when`; the first `cancelled` are cancelled."""
    out = []
    for i in range(total):
        t = core.uk(when + D.timedelta(minutes=first + i * every))
        gone = i < cancelled
        out.append({"std": t.strftime("%H:%M"), "etd": "Cancelled" if gone else "On time", "isCancelled": gone,
                    "operator": "Northern", "serviceType": "train", "serviceID": f"T{i}",
                    "destination": [{"locationName": "Leeds", "crs": "LDS"}]})
    return out


def board(crs, when, services=None, **extra):
    b = {"generatedAt": stamp(when), "locationName": places.STATIONS[crs][0], "crs": crs,
         "platformAvailable": True, "areServicesAvailable": True}
    if services:
        b["trainServices"] = services
    b.update(extra)
    return json.dumps(b).encode()


def boards(when, **special):
    """All twelve stations with 8 healthy trains each, except the ones given."""
    raw = {crs: board(crs, when, trains(when, 8, 0)) for crs in rb.STATION_CODES}
    raw.update(special)
    return raw


def rows(raw, now):
    return SRC.parse(raw, now)["TR"]


def readings(text):
    """The moments a written UK time can mean: (as the updater reads it, as the site reads it).

    They differ only in the hour that comes round twice when the clocks go back:
    core.from_uk takes the first one, the site's own sum takes the second.
    """
    first = core.from_uk(text[:10], text[11:])
    second = first + D.timedelta(hours=1)
    return first, second if core.uk_stamp(second) == text else first


def texts(raw, now):
    return [r[4] for r in rows(raw, now)]


class Sample(unittest.TestCase):
    def test_exact_rows(self):
        out = SRC.parse(SRC.sample(), NOW)
        self.assertEqual(out["TR"], SAMPLE_ROWS)
        # The saved error page for Warrington Central is reported, not fatal.
        self.assertEqual(out["_notes"], ["board left out: WAC is not a board"])

    def test_rows_pass_the_site_checks(self):
        today = core.uk(NOW).date()
        got = rows(SRC.sample(), NOW)
        self.assertTrue(got)
        for r in got:
            self.assertTrue(core.ROW_OK["TR"](r, today), r)
            self.assertIn("train", r[4])
            self.assertIn("National Rail", r[4])
            self.assertLessEqual(len(r[4]), 140)

    def test_rows_merge_into_a_file(self):
        data, state, notes = {"TR": [["2026-12-31 08:00", "2026-12-31 18:00", "picc vic", 0.16, "Rail strike"]]}, core.blank_state(), []
        added, gone = core.apply_list(data, state, SRC.id, "TR", rows(SRC.sample(), NOW), NOW, notes)
        self.assertEqual((added, gone), (4, 0))
        self.assertEqual(data["TR"][0][4], "Rail strike")
        self.assertEqual(data["TR"][1:], SAMPLE_ROWS)

    def test_same_input_same_output(self):
        a = SRC.parse(SRC.sample(), NOW)
        b = SRC.parse(SRC.sample(), NOW)
        self.assertEqual(core.key(a), core.key(b))
        # The order the boards arrive in makes no difference.
        raw = SRC.sample()
        backwards = dict(reversed(list(raw.items())))
        self.assertEqual(core.key(SRC.parse(backwards, NOW)), core.key(a))

    def test_sample_can_be_replayed_at_any_time(self):
        # A --samples run happens long after the sample was made: same lines, today's times.
        got = rows(SRC.sample(), SUMMER)
        self.assertEqual([r[2:] for r in got], [r[2:] for r in SAMPLE_ROWS])
        self.assertEqual({(r[0], r[1]) for r in got}, {("2026-07-14 18:00", "2026-07-14 20:00")})

    def test_sample_is_small_and_has_no_secrets(self):
        path = os.path.join(rb.HERE, "samples", SRC.sample_file)
        self.assertLess(os.path.getsize(path), 150_000)
        with open(path, encoding="utf-8") as f:
            text = f.read().lower()
        for word in ("apikey", "x-api", "token", "password", "@"):
            self.assertNotIn(word, text)


class Times(unittest.TestCase):
    def test_summer_time(self):
        # 18:05 in the UK. Trains at 18:10 ... 20:00 are 5 to 115 minutes ahead by the UK clock;
        # read by the UTC clock the last ones would look almost 3 hours ahead and be thrown away.
        raw = boards(SUMMER, MAN=board("MAN", SUMMER, trains(SUMMER, 12, 5)))
        self.assertIn("+01:00", json.loads(raw["MAN"])["generatedAt"])
        self.assertEqual(json.loads(raw["MAN"])["trainServices"][-1]["std"], "20:00")
        self.assertEqual(rows(raw, SUMMER), [
            ["2026-07-14 18:00", "2026-07-14 20:00", "picc", 0.12, few("Manchester Piccadilly", "about a third")]])
        # One fewer of the far-off trains counted would make it 5 of 11 = "about half": proof all 12 were read.
        self.assertEqual(rb._read_board("MAN", raw["MAN"], SUMMER)["trains"], 12)
        self.assertEqual(rb._read_board("MAN", raw["MAN"], SUMMER)["reach"], 115)

    def test_winter_time(self):
        when = D.datetime(2027, 1, 12, 8, 20, tzinfo=core.UTC)
        raw = boards(when, BON=board("BON", when, trains(when, 8, 4)))
        self.assertEqual(rows(raw, when), [
            ["2027-01-12 08:00", "2027-01-12 10:00", "bolton", 0.12, few("Bolton", "about half")]])

    def test_past_midnight(self):
        # 23:40: trains after midnight are still "ahead", and the row ends tomorrow.
        # The end is the first hour mark at least an hour away: 00:40 rounded up to 01:00.
        when = D.datetime(2027, 1, 12, 23, 40, tzinfo=core.UTC)
        raw = boards(when, LIV=board("LIV", when, trains(when, 7, 6, every=10)))
        b = rb._read_board("LIV", raw["LIV"], when)
        self.assertEqual((b["trains"], b["cancelled"], b["reach"]), (7, 6, 65))
        self.assertEqual(rows(raw, when), [
            ["2027-01-12 23:00", "2027-01-13 01:00", "lime", 0.25,
             "Nearly all trains from Liverpool Lime Street cancelled in the next 2 hours (National Rail)"]])

    def test_a_late_train_still_to_leave_is_counted(self):
        when = D.datetime(2027, 1, 12, 0, 10, tzinfo=core.UTC)
        late = trains(when, 4, 3, first=-25)   # due 23:45 last night, 23:55, 00:05, 00:15
        self.assertEqual(late[0]["std"], "23:45")
        b = rb._read_board("WGN", board("WGN", when, late), when)
        self.assertEqual((b["trains"], b["cancelled"], b["reach"]), (4, 3, 5))

    def test_night_the_clocks_go_back(self):
        # 01:40 British Summer Time on 25 October 2026; clocks go back at 02:00.
        # An hour on is the second 01:40, so the end is 02:00 GMT: 80 real minutes away.
        # The hour mark before, 01:00, is written twice that night, so the start steps back to 00:00.
        when = D.datetime(2026, 10, 25, 0, 40, tzinfo=core.UTC)
        raw = boards(when, PRE=board("PRE", when, trains(when, 4, 3)))
        got = rows(raw, when)
        self.assertEqual(got, [["2026-10-25 00:00", "2026-10-25 02:00", "pstn pcity", 0.12, few("Preston", "most")]])
        self.assertEqual(readings("2026-10-25 02:00")[0] - when, D.timedelta(minutes=80))
        self.assertTrue(core.ROW_OK["TR"](got[0], core.uk(when).date()))

    def test_row_only_changes_on_the_hour(self):
        day = D.datetime(2026, 12, 29, tzinfo=core.UTC)
        seen = {}
        for minute in range(12 * 60, 14 * 60 + 1):
            when = day + D.timedelta(minutes=minute)
            raw = boards(when, MAN=board("MAN", when, trains(when, 12, 5)))
            got = rows(raw, when)
            self.assertEqual(len(got), 1, when)
            seen.setdefault(json.dumps(got[0]), []).append(minute)
            # The window opened within the last hour and closes one to two hours from now.
            r = got[0]
            since = (when - core.from_uk(r[0][:10], r[0][11:])).total_seconds() / 60
            left = (core.from_uk(r[1][:10], r[1][11:]) - when).total_seconds() / 60
            self.assertTrue(0 < since <= 60, since)
            self.assertTrue(60 <= left < 120, left)
        # The whole row, byte for byte, is the same from one minute past the hour to the next hour.
        line = few("Manchester Piccadilly", "about a third")
        self.assertEqual(list(seen), [
            json.dumps(["2026-12-29 11:00", "2026-12-29 13:00", "picc", 0.12, line]),
            json.dumps(["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.12, line]),
            json.dumps(["2026-12-29 13:00", "2026-12-29 15:00", "picc", 0.12, line])])
        self.assertEqual(list(seen.values()), [[720], list(range(721, 781)), list(range(781, 841))])

    def test_the_usual_run_times_in_one_hour_give_one_row(self):
        # The timer fires at about 4, 19, 34 and 49 minutes past, and GitHub often starts it late.
        # Fresh boards each time with the same share cancelled: the output is the same text every time.
        got = set()
        for minute in (4, 19, 27, 34, 49, 58):
            when = D.datetime(2026, 12, 29, 12, minute, tzinfo=core.UTC)
            raw = boards(when, MAN=board("MAN", when, trains(when, 24, 12, every=4)))
            got.add(json.dumps(SRC.parse(raw, when)))
        self.assertEqual(got, {json.dumps({"TR": [
            ["2026-12-29 12:00", "2026-12-29 14:00", "picc", 0.16,
             "About half of trains from Manchester Piccadilly cancelled in the next 2 hours (National Rail)"]]})})


class Bands(unittest.TestCase):
    def one(self, total, cancelled, crs="BON"):
        body = board(crs, NOW, trains(NOW, total, cancelled, every=max(1, 110 // total)))
        # Make sure the test board is read as written: every train counted, reaching past 90 minutes.
        b = rb._read_board(crs, body, NOW)
        self.assertEqual((b["trains"], b["cancelled"]), (total, cancelled))
        self.assertGreaterEqual(b["reach"], 90)
        got = rows(boards(NOW, **{crs: body}), NOW)
        return (got[0][4].split(" from ")[0], got[0][3]) if got else None

    def test_bands_and_weights(self):
        self.assertEqual(self.one(24, 8), ("About a third of trains", 0.12))
        self.assertEqual(self.one(24, 10), ("About a third of trains", 0.12))
        self.assertEqual(self.one(24, 11), ("About half of trains", 0.16))
        self.assertEqual(self.one(24, 14), ("About half of trains", 0.16))
        self.assertEqual(self.one(24, 15), ("Most trains", 0.2))
        self.assertEqual(self.one(24, 19), ("Most trains", 0.2))
        self.assertEqual(self.one(24, 20), ("Nearly all trains", 0.25))
        self.assertEqual(self.one(24, 24), ("Nearly all trains", 0.25))
        # Six cancelled trains is where the full wording and weight begin.
        self.assertEqual(self.one(12, 6), ("About half of trains", 0.16))
        self.assertEqual(self.one(12, 8), ("Most trains", 0.2))
        self.assertEqual(self.one(12, 12), ("Nearly all trains", 0.25))
        self.assertEqual(self.one(6, 6), ("Nearly all trains", 0.25))

    def test_exact_edges(self):
        self.assertEqual(self.one(20, 6), ("About a third of trains", 0.12))    # exactly 30%
        self.assertIsNone(self.one(27, 8))                                       # 29.6%
        self.assertEqual(self.one(24, 10), ("About a third of trains", 0.12))   # 41.7%
        self.assertEqual(self.one(19, 8), ("About half of trains", 0.16))       # 42.1%
        self.assertEqual(self.one(22, 13), ("About half of trains", 0.16))      # 59.1%
        self.assertEqual(self.one(20, 12), ("Most trains", 0.2))                # exactly 60%
        self.assertEqual(self.one(19, 15), ("Most trains", 0.2))                # 78.9%
        self.assertEqual(self.one(15, 12), ("Nearly all trains", 0.25))         # exactly 80%

    def test_row_stays_identical_inside_a_band(self):
        a = rows(boards(NOW, MAN=board("MAN", NOW, trains(NOW, 12, 4))), NOW)
        b = rows(boards(NOW, MAN=board("MAN", NOW, trains(NOW, 12, 5))), NOW)
        c = rows(boards(NOW, MAN=board("MAN", NOW, trains(NOW, 13, 5))), NOW)
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        # ...and later inside the same hour (23:10, 23:25, 23:55, 00:00), but not at 00:01.
        for minutes in (15, 45, 50):
            later = NOW + D.timedelta(minutes=minutes)
            d = rows(boards(later, MAN=board("MAN", later, trains(later, 12, 5))), later)
            self.assertEqual(json.dumps(a), json.dumps(d), minutes)
        later = NOW + D.timedelta(minutes=51)
        e = rows(boards(later, MAN=board("MAN", later, trains(later, 12, 5))), later)
        self.assertEqual([r[:2] for r in e], [["2026-12-30 00:00", "2026-12-30 02:00"]])
        self.assertEqual([r[2:] for r in e], [r[2:] for r in a])

    def test_preston_covers_station_and_city(self):
        got = rows(boards(NOW, PRE=board("PRE", NOW, trains(NOW, 8, 4))), NOW)
        self.assertEqual(got[0][2], "pstn pcity")

    def test_every_station_uses_its_own_area(self):
        raw = {crs: board(crs, NOW, trains(NOW, 8, 4)) for crs in rb.STATION_CODES}
        seen = {}
        # Only six rows come out at a time, so ask in two halves.
        for half in (rb.STATION_CODES[:6], rb.STATION_CODES[6:]):
            part = boards(NOW, **{c: raw[c] for c in half})
            for r in rows(part, NOW):
                seen[r[4]] = r[2]
        self.assertEqual(len(seen), 12)
        for crs in rb.STATION_CODES:
            name, zone = places.STATIONS[crs]
            msg = few(name, "about half")
            self.assertEqual(seen[msg], "pstn pcity" if crs == "PRE" else zone)
            self.assertTrue(set(seen[msg].split()) <= core.ZONES)


class FewTrains(unittest.TestCase):
    """Fewer than 6 cancelled trains never reach the strong wording or a weight above 0.12."""

    def one(self, total, cancelled, when=NOW, crs="BON"):
        body = board(crs, when, trains(when, total, cancelled, every=max(1, 110 // total)))
        b = rb._read_board(crs, body, when)
        self.assertEqual((b["trains"], b["cancelled"]), (total, cancelled))
        got = rows(boards(when, **{crs: body}), when)
        self.assertEqual(len(got), 1)
        return got[0][4], got[0][3]

    def test_three_early_trains_are_not_a_strike(self):
        # The case from the review: 04:34, and the only three trains (05:41, 06:02, 06:20) are all cancelled.
        when = D.datetime(2027, 1, 12, 4, 34, tzinfo=core.UTC)
        early = [dict(t, std=std) for t, std in zip(trains(when, 3, 3), ("05:41", "06:02", "06:20"))]
        got = rows(boards(when, BBN=board("BBN", when, early)), when)
        self.assertEqual(got, [["2027-01-12 04:00", "2027-01-12 06:00", "bburn", 0.12,
                                "A few trains from Blackburn cancelled in the next 2 hours, "
                                "nearly all of those due (National Rail)"]])
        self.assertNotIn("Nearly all trains", got[0][4])

    def test_weight_is_capped_whatever_the_share(self):
        self.assertEqual(self.one(3, 3), (few("Bolton", "nearly all"), 0.12))
        self.assertEqual(self.one(5, 5), (few("Bolton", "nearly all"), 0.12))
        self.assertEqual(self.one(6, 5), (few("Bolton", "nearly all"), 0.12))     # 83%
        self.assertEqual(self.one(4, 3), (few("Bolton", "most"), 0.12))           # 75%
        self.assertEqual(self.one(8, 5), (few("Bolton", "most"), 0.12))           # 62.5%
        self.assertEqual(self.one(8, 4), (few("Bolton", "about half"), 0.12))     # 50%
        self.assertEqual(self.one(7, 3), (few("Bolton", "about half"), 0.12))     # 42.9%
        self.assertEqual(self.one(12, 5), (few("Bolton", "about a third"), 0.12))  # 41.7%
        self.assertEqual(self.one(16, 5), (few("Bolton", "about a third"), 0.12))  # 31.3%

    def test_the_sixth_cancelled_train_brings_the_full_line(self):
        self.assertEqual(self.one(6, 5), (few("Bolton", "nearly all"), 0.12))
        self.assertEqual(self.one(6, 6), ("Nearly all trains from Bolton cancelled in the next 2 hours (National Rail)", 0.25))
        self.assertEqual(self.one(11, 5)[1], 0.12)
        self.assertEqual(self.one(11, 6), ("About half of trains from Bolton cancelled in the next 2 hours (National Rail)", 0.16))

    def test_no_row_with_few_trains_weighs_more_than_the_cap(self):
        for total in range(3, 30):
            for cancelled in range(3, min(total, 5) + 1):
                if cancelled * 100 >= 30 * total:
                    text, weight = self.one(total, cancelled)
                    self.assertEqual(weight, 0.12, (total, cancelled))
                    self.assertTrue(text.startswith("A few trains from Bolton cancelled "), text)

    def test_wording_is_steady_as_trains_leave_the_board(self):
        # The last trains of the night, all cancelled: 5, then 4, then 3 left on the board. One line throughout.
        self.assertEqual({self.one(n, n) for n in (5, 4, 3)}, {(few("Bolton", "nearly all"), 0.12)})

    def test_stations_with_many_cancelled_come_first(self):
        # Blackburn's three trains are all cancelled, but Bolton's 8 of 24 matter to more people.
        raw = boards(NOW, BBN=board("BBN", NOW, trains(NOW, 3, 3)),
                     BON=board("BON", NOW, trains(NOW, 24, 8, every=4)))
        self.assertEqual(rows(raw, NOW), [
            ["2026-12-29 23:00", "2026-12-30 01:00", "bolton", 0.12,
             "About a third of trains from Bolton cancelled in the next 2 hours (National Rail)"],
            ["2026-12-29 23:00", "2026-12-30 01:00", "bburn", 0.12, few("Blackburn", "nearly all")]])
        # With more than six stations to report, the ones with only a few cancelled trains are dropped first.
        many = {crs: board(crs, NOW, trains(NOW, 24, 8, every=4)) for crs in rb.STATION_CODES[:6]}
        raw = boards(NOW, BBN=board("BBN", NOW, trains(NOW, 3, 3)), **many)
        self.assertEqual(len(rows(raw, NOW)), 6)
        self.assertNotIn("Blackburn", " ".join(texts(raw, NOW)))


class LeftOut(unittest.TestCase):
    def none(self, **special):
        for crs, body in special.items():
            if crs in rb.STATION_CODES:
                # Guard against a test board that is quiet only because its trains were thrown away.
                listed = json.loads(body).get("trainServices") or []
                self.assertEqual(rb._read_board(crs, body, NOW)["trains"], len({s["serviceID"] for s in listed}))
        self.assertEqual(SRC.parse(boards(NOW, **special), NOW), {"TR": []})

    def test_healthy_boards_give_an_empty_list(self):
        # Still returns the slot, so yesterday's rows are cleared.
        self.assertEqual(SRC.parse(boards(NOW), NOW), {"TR": []})

    def test_fewer_than_three_cancelled(self):
        self.none(SPT=board("SPT", NOW, trains(NOW, 4, 2)))    # half, but only 2 trains
        self.none(SPT=board("SPT", NOW, trains(NOW, 2, 2)))    # all, but only 2 trains
        self.none(SPT=board("SPT", NOW, trains(NOW, 12, 1)))

    def test_under_thirty_percent(self):
        self.none(BON=board("BON", NOW, trains(NOW, 12, 3, every=8)))    # a quarter
        self.none(BON=board("BON", NOW, trains(NOW, 14, 4, every=8)))    # 28.6%
        self.none(BON=board("BON", NOW, trains(NOW, 17, 5, every=6)))    # 29.4%

    def test_empty_boards(self):
        self.none(BPN=board("BPN", NOW))                           # no list at all
        self.none(BPN=board("BPN", NOW, trainServices=None))
        self.none(BPN=board("BPN", NOW, trainServices=[]))

    def test_all_boards_empty_in_the_small_hours(self):
        when = D.datetime(2027, 1, 12, 3, 0, tzinfo=core.UTC)
        raw = {crs: board(crs, when) for crs in rb.STATION_CODES}
        self.assertEqual(SRC.parse(raw, when), {"TR": []})

    def test_replacement_buses_are_not_trains(self):
        buses = [dict(t, serviceType="bus") for t in trains(NOW, 5, 5)]
        self.none(WGN=board("WGN", NOW, trains(NOW, 8, 2), busServices=buses))

    def test_same_train_listed_twice_counts_once(self):
        t = trains(NOW, 8, 2)
        self.none(BBN=board("BBN", NOW, t + [dict(t[0]), dict(t[1])]))

    def test_cancelled_shown_only_in_the_time_column(self):
        t = trains(NOW, 8, 4)
        for s in t:
            del s["isCancelled"]
        self.assertEqual(texts(boards(NOW, BBN=board("BBN", NOW, t)), NOW), [few("Blackburn", "about half")])

    def test_odd_records_are_skipped(self):
        t = trains(NOW, 8, 3)                      # 3 of 8 would be "about a third"
        junk = ["text", {"etd": "Cancelled", "isCancelled": True},                   # no time
                {"std": "25:99", "etd": "Cancelled", "isCancelled": True},           # not a time
                {"std": "09:00", "etd": "Cancelled", "isCancelled": True},           # nowhere near the next 2 hours
                {"std": "23:30", "etd": "Cancelled", "isCancelled": "yes"}]          # flag is not true/false
        b = rb._read_board("MCO", board("MCO", NOW, t + junk), NOW)
        self.assertEqual((b["trains"], b["cancelled"]), (8, 3))

    def test_board_of_mostly_odd_records_is_not_used(self):
        junk = [{"etd": "Cancelled", "isCancelled": True}] * 5
        out = SRC.parse(boards(NOW, MCO=board("MCO", NOW, trains(NOW, 4, 0) + junk)), NOW)
        self.assertEqual(out, {"TR": [], "_notes": ["board left out: MCO has mostly unreadable trains"]})

    def test_unusable_boards(self):
        cancelled = trains(NOW, 8, 8)
        old = NOW - D.timedelta(minutes=45)
        cases = {
            "is out of date": board("MIA", old, trains(old, 8, 8)),
            "is for a different station": board("MAN", NOW, cancelled),
            "says train information is unavailable": board("MIA", NOW, cancelled, areServicesAvailable=False),
            "is not a board": b"<html><body><h1>503 Service Unavailable</h1></body></html>",
        }
        cases2 = {
            "is not a board": json.dumps({"fault": {"faultstring": "Rate limit quota violation"}}).encode(),
            "has no readable time": board("MIA", NOW, cancelled, generatedAt="yesterday"),
            "is not text": b"\xff\xfe\x00{",
        }
        for why, body in list(cases.items()) + list(cases2.items()):
            out = SRC.parse(boards(NOW, MIA=body), NOW)
            self.assertEqual(out, {"TR": [], "_notes": [f"board left out: MIA {why}"]}, why)
        for odd in ('{"generatedAt": 5}', "[]", "", '{"crs": "MIA"', "null"):
            out = SRC.parse(boards(NOW, MIA=odd.encode()), NOW)
            self.assertEqual(out, {"TR": [], "_notes": ["board left out: MIA is not a board"]}, odd)
        bad_list = board("MIA", NOW, trainServices={"service": cancelled})
        self.assertEqual(SRC.parse(boards(NOW, MIA=bad_list), NOW)["TR"], [])

    def test_board_made_in_the_future_is_not_used(self):
        ahead = NOW + D.timedelta(minutes=50)
        out = SRC.parse(boards(NOW, MIA=board("MIA", ahead, trains(ahead, 8, 8))), NOW)
        self.assertEqual(out["TR"], [])

    def test_board_a_few_minutes_old_is_used(self):
        # run.py fixes "now" at the start of a run; the board is fetched a little later.
        for shift in (-20, 4, 20):
            when = NOW + D.timedelta(minutes=shift)
            self.assertEqual(len(rows(boards(NOW, MIA=board("MIA", when, trains(when, 8, 8))), NOW)), 1, shift)

    def test_stations_we_do_not_cover_are_ignored(self):
        extra = json.dumps({"generatedAt": stamp(NOW), "locationName": "Leeds", "crs": "LDS",
                            "trainServices": trains(NOW, 8, 8)}).encode()
        self.none(LDS=extra)

    def test_missing_stations_are_fine_up_to_half(self):
        raw = boards(NOW, MAN=board("MAN", NOW, trains(NOW, 12, 5)))
        for crs in ("MCV", "MCO", "MIA", "SPT", "BON", "WGN"):
            del raw[crs]
        self.assertEqual(len(rows(raw, NOW)), 1)

    def test_cap_of_six_worst_first(self):
        mix = {"MAN": 4, "MCV": 9, "MCO": 6, "MIA": 12, "SPT": 4, "BON": 7, "WGN": 10, "WAC": 4, "LIV": 8}
        raw = boards(NOW, **{crs: board(crs, NOW, trains(NOW, 12, n, every=8)) for crs, n in mix.items()})
        self.assertEqual([t.replace(" cancelled in the next 2 hours (National Rail)", "") for t in texts(raw, NOW)], [
            "Nearly all trains from Manchester Airport",
            "Nearly all trains from Wigan North Western",
            "Most trains from Manchester Victoria",
            "Most trains from Liverpool Lime Street",
            "About half of trains from Manchester Oxford Road",
            "About half of trains from Bolton",
        ])
        self.assertEqual([r[3] for r in rows(raw, NOW)], [0.25, 0.25, 0.2, 0.2, 0.16, 0.16])


class CutShort(unittest.TestCase):
    """If the feed gives only the next few trains, never claim to know the next two hours."""

    def test_ten_trains_in_twenty_minutes_is_too_little(self):
        t = trains(NOW, 10, 5, every=2, first=2)      # reaches 20 minutes ahead
        out = SRC.parse(boards(NOW, MAN=board("MAN", NOW, t)), NOW)
        self.assertEqual(out["TR"], [])
        self.assertEqual(len(out["_notes"]), 1)
        self.assertIn("cut short", out["_notes"][0])

    def test_ten_trains_in_an_hour_says_an_hour(self):
        t = trains(NOW, 10, 5, every=6, first=6)      # reaches 60 minutes ahead
        self.assertEqual(rows(boards(NOW, BON=board("BON", NOW, t)), NOW), [
            ["2026-12-29 23:00", "2026-12-30 01:00", "bolton", 0.12,
             few("Bolton", "about half", "in the next hour or so")]])
        t = trains(NOW, 10, 6, every=6, first=6)      # six cancelled: the full wording
        self.assertEqual(rows(boards(NOW, BON=board("BON", NOW, t)), NOW), [
            ["2026-12-29 23:00", "2026-12-30 01:00", "bolton", 0.2,
             "Most trains from Bolton cancelled in the next hour or so (National Rail)"]])

    def test_ten_trains_across_two_hours_is_a_whole_board(self):
        t = trains(NOW, 10, 5, every=10, first=5)     # reaches 95 minutes ahead
        self.assertEqual(texts(boards(NOW, BON=board("BON", NOW, t)), NOW), [few("Bolton", "about half")])

    def test_a_full_board_of_fifty(self):
        t = trains(NOW, 50, 20, every=1, first=1)     # all 50 rows used up in 50 minutes
        self.assertEqual(texts(boards(NOW, MAN=board("MAN", NOW, t)), NOW),
                         ["About a third of trains from Manchester Piccadilly cancelled in the next hour or so (National Rail)"])
        t = trains(NOW, 50, 20, every=2, first=1)     # reaches 99 minutes ahead
        self.assertEqual(texts(boards(NOW, MAN=board("MAN", NOW, t)), NOW),
                         ["About a third of trains from Manchester Piccadilly cancelled in the next 2 hours (National Rail)"])

    def test_last_few_trains_of_the_night_are_a_whole_board(self):
        t = trains(NOW, 4, 3, every=10, first=5)      # only 4 listed, so nothing was cut
        self.assertEqual(texts(boards(NOW, BBN=board("BBN", NOW, t)), NOW), [few("Blackburn", "most")])

    def test_healthy_cut_boards_make_no_noise(self):
        t = trains(NOW, 10, 1, every=2, first=2)
        self.assertEqual(SRC.parse(boards(NOW, MAN=board("MAN", NOW, t)), NOW), {"TR": []})


class Refused(unittest.TestCase):
    def bad(self, raw, now=NOW):
        with self.assertRaises(core.Bad):
            SRC.parse(raw, now)

    def test_not_boards_at_all(self):
        for raw in (None, b"", b"<html>Sign in</html>", [], {}, "text"):
            self.bad(raw)

    def test_every_reply_is_an_error_page(self):
        page = b"<!DOCTYPE html><html><head><title>Access denied</title></head><body>Forbidden</body></html>"
        self.bad({crs: page for crs in rb.STATION_CODES})

    def test_every_reply_is_a_json_error(self):
        err = json.dumps({"error": "invalid_api_key", "message": "Invalid ApiKey"}).encode()
        self.bad({crs: err for crs in rb.STATION_CODES})

    def test_every_reply_is_empty(self):
        self.bad({crs: b"" for crs in rb.STATION_CODES})
        self.bad({crs: b"{}" for crs in rb.STATION_CODES})

    def test_fewer_than_half_usable(self):
        raw = boards(NOW)
        for crs in rb.STATION_CODES[:7]:
            raw[crs] = b"<html>502 Bad Gateway</html>"
        self.bad(raw)
        few = {crs: board(crs, NOW, trains(NOW, 8, 8)) for crs in rb.STATION_CODES[:5]}
        self.bad(few)

    def test_every_board_is_old(self):
        old = NOW - D.timedelta(hours=3)
        self.bad({crs: board(crs, old, trains(old, 8, 8)) for crs in rb.STATION_CODES})

    def test_error_never_quotes_the_reply(self):
        page = b"<html>secret-looking-text-0123456789</html>"
        with self.assertRaises(core.Bad) as c:
            SRC.parse({crs: page for crs in rb.STATION_CODES}, NOW)
        self.assertNotIn("secret", str(c.exception))
        self.assertIn("0 of 12", str(c.exception))

    def test_sample_without_its_recording_time(self):
        raw = SRC.sample()
        raw[rb.RECORDED] = b"not a time"
        self.bad(raw)
        # Without the marker the sample is just a set of very old boards.
        del raw[rb.RECORDED]
        self.bad(raw, SUMMER)


class Fetch(unittest.TestCase):
    """No network: base.get is swapped for a stand-in."""
    KEY = "k3y-THAT-must-never-leak-0123456789"

    def run_fetch(self, reply, env=None):
        calls = []

        def fake_get(url, headers=None, **kw):
            calls.append((url, dict(headers or {})))
            r = reply(url, len(calls))
            if isinstance(r, Exception):
                raise r
            return r

        env = {"RAIL_BOARDS_KEY": self.KEY} if env is None else env
        with mock.patch.object(rb, "get", fake_get):
            try:
                return SRC.fetch(env), calls, None
            except Exception as e:
                return None, calls, e

    def test_one_request_per_station_in_order(self):
        out, calls, err = self.run_fetch(lambda url, n: b"{}")
        self.assertIsNone(err)
        self.assertEqual(list(out), list(rb.STATION_CODES))
        self.assertEqual(len(calls), 12)
        self.assertEqual(calls[0][0], rb.URL + "/MAN?numRows=50&timeWindow=120")
        self.assertEqual(calls[-1][0], rb.URL + "/BPN?numRows=50&timeWindow=120")
        for url, headers in calls:
            self.assertTrue(url.startswith("https://api1.raildata.org.uk/"))
            self.assertNotIn(self.KEY, url)
            self.assertEqual(headers["x-apikey"], self.KEY)

    def test_address_can_be_changed_and_key_is_tidied(self):
        env = {"RAIL_BOARDS_KEY": "  " + self.KEY + "\n", "RAIL_BOARDS_URL": "https://example.org/boards/"}
        out, calls, err = self.run_fetch(lambda url, n: b"{}", env)
        self.assertIsNone(err)
        self.assertEqual(calls[1][0], "https://example.org/boards/MCV?numRows=50&timeWindow=120")
        self.assertEqual(calls[1][1]["x-apikey"], self.KEY)

    def test_no_key_or_unsafe_address_makes_no_request(self):
        for env in ({}, {"RAIL_BOARDS_KEY": "  "}, {"RAIL_BOARDS_KEY": self.KEY, "RAIL_BOARDS_URL": "http://example.org/x"},
                    {"RAIL_BOARDS_KEY": self.KEY, "RAIL_BOARDS_URL": "example.org/" + self.KEY}):
            out, calls, err = self.run_fetch(lambda url, n: b"{}", env)
            self.assertIsInstance(err, IOError)
            self.assertEqual(calls, [])
            self.assertNotIn(self.KEY, str(err))

    def test_a_few_failures_are_skipped(self):
        def reply(url, n):
            return IOError("HTTP 500 from api1.raildata.org.uk") if "/BON?" in url or "/LIV?" in url else b"{}"
        out, calls, err = self.run_fetch(reply)
        self.assertIsNone(err)
        self.assertEqual(len(calls), 12)             # each asked once, none asked twice
        self.assertEqual(list(out), [c for c in rb.STATION_CODES if c not in ("BON", "LIV")])

    def test_exactly_half_failing_is_still_allowed(self):
        out, calls, err = self.run_fetch(lambda url, n: IOError("HTTP 500 from x") if n % 2 else b"{}")
        self.assertIsNone(err)
        self.assertEqual(len(out), 6)

    def test_more_than_half_failing_gives_up_early(self):
        out, calls, err = self.run_fetch(lambda url, n: IOError("HTTP 500 from api1.raildata.org.uk"))
        self.assertIsInstance(err, IOError)
        self.assertEqual(len(calls), 7)              # stops as soon as the run cannot succeed
        self.assertIn("0 of 12", str(err))
        self.assertIn("HTTP 500", str(err))

    def test_refused_key_stops_at_once(self):
        for code in (401, 403, 429):
            out, calls, err = self.run_fetch(lambda url, n: IOError(f"HTTP {code} from api1.raildata.org.uk"))
            self.assertIsInstance(err, IOError)
            self.assertEqual(len(calls), 1, code)

    def test_told_to_slow_down_late_keeps_what_arrived(self):
        out, calls, err = self.run_fetch(lambda url, n: IOError("HTTP 429 from api1.raildata.org.uk") if n == 9 else b"{}")
        self.assertIsNone(err)
        self.assertEqual(len(calls), 9)              # the last three are not asked
        self.assertEqual(list(out), list(rb.STATION_CODES[:8]))

    def test_told_to_slow_down_early_fails(self):
        out, calls, err = self.run_fetch(lambda url, n: IOError("HTTP 429 from api1.raildata.org.uk") if n == 4 else b"{}")
        self.assertIsInstance(err, IOError)
        self.assertEqual(len(calls), 4)
        self.assertIn("3 of 12", str(err))

    def test_key_never_reaches_an_error_message(self):
        # A badly behaved error that quotes the request must not be repeated.
        def reply(url, n):
            return ValueError(f"Invalid header value b'{self.KEY}'")
        out, calls, err = self.run_fetch(reply)
        self.assertIsInstance(err, IOError)
        self.assertNotIn(self.KEY, str(err))
        self.assertIn("ValueError", str(err))

    def test_fetch_shape_matches_sample_shape(self):
        sample = SRC.sample()
        out, calls, err = self.run_fetch(lambda url, n: sample[url.split("/")[-1][:3]])
        self.assertIsNone(err)
        self.assertEqual(set(out), set(sample) - {rb.RECORDED})
        for v in list(out.values()) + list(sample.values()):
            self.assertIsInstance(v, bytes)
        # Fetched boards carry no recording time, so they are judged against the real clock.
        self.assertEqual(rows(out, NOW), SAMPLE_ROWS)
        with self.assertRaises(core.Bad):
            SRC.parse(out, NOW + D.timedelta(hours=2))

    def test_source_card(self):
        self.assertEqual((SRC.id, SRC.label, SRC.group, SRC.needs),
                         ("rail_boards", "Cancelled trains", "live", ("RAIL_BOARDS_KEY",)))
        self.assertEqual(len(rb.STATION_CODES), 12)
        for crs in rb.STATION_CODES:
            self.assertIn(crs, places.STATIONS)


class ReviewAdditions(unittest.TestCase):
    """Cases added at review: the date line in summer, both clock-change nights, odd replies, the address."""

    def test_just_after_midnight_in_summer(self):
        # 23:10 UTC on 14 July is 00:10 on 15 July in the UK. The row must carry the UK date.
        when = D.datetime(2026, 7, 14, 23, 10, tzinfo=core.UTC)
        raw = boards(when, LIV=board("LIV", when, trains(when, 8, 4)))
        self.assertEqual(json.loads(raw["LIV"])["trainServices"][0]["std"], "00:15")
        self.assertEqual(rows(raw, when), [
            ["2026-07-15 00:00", "2026-07-15 02:00", "lime", 0.12, few("Liverpool Lime Street", "about half")]])
        # On the stroke of midnight UK time the window opens at 23:00 the evening before
        # and closes at 01:00, the first hour mark at least an hour away.
        when = D.datetime(2026, 7, 14, 23, 0, tzinfo=core.UTC)
        raw = boards(when, LIV=board("LIV", when, trains(when, 8, 4)))
        got = rows(raw, when)
        self.assertEqual(got[0][:2], ["2026-07-14 23:00", "2026-07-15 01:00"])
        self.assertTrue(core.ROW_OK["TR"](got[0], core.uk(when).date()))

    def test_window_holds_the_present_on_clock_change_nights(self):
        # Check the written times minute by minute through the night the clocks go forward, the night
        # they go back, and New Year's Eve: as text, as the updater reads them and as the site reads them.
        for first in (D.datetime(2026, 3, 28, 22, 0, tzinfo=core.UTC), D.datetime(2026, 10, 24, 22, 0, tzinfo=core.UTC),
                      D.datetime(2026, 12, 31, 22, 0, tzinfo=core.UTC)):
            for minute in range(300):
                when = first + D.timedelta(minutes=minute)
                raw = boards(when, MAN=board("MAN", when, trains(when, 12, 5)))
                got = rows(raw, when)
                self.assertEqual(len(got), 1, when)
                r = got[0]
                self.assertTrue(core.ROW_OK["TR"](r, core.uk(when).date()), (when, r))
                self.assertLessEqual(r[0], core.uk_stamp(when), (when, r))
                self.assertLess(core.uk_stamp(when), r[1], (when, r))
                self.assertFalse(core._over("TR", r, when), (when, r))
                # The window has opened and not closed, whichever way a time written twice is read.
                self.assertLessEqual(max(readings(r[0])), when, (when, r))
                self.assertLess(when, min(readings(r[1])), (when, r))
                # The end is never more than two hours off as the updater reads it, and one to two hours
                # off as the site reads it. One exception, from places.rolling_end: an end at 01:00 BST
                # as the clocks go back is read by the site as 01:00 GMT, an hour later.
                self.assertLessEqual(readings(r[1])[0] - when, D.timedelta(hours=2), (when, r))
                left = (readings(r[1])[1] - when).total_seconds() / 60
                late = r[1] == "2026-10-25 01:00" and core.uk_stamp(when) < "2026-10-25 00:00"
                self.assertTrue(120 < left < 180 if late else 60 <= left <= 120, (when, r, left))

    def test_second_one_o_clock_when_clocks_go_back(self):
        # 01:00 GMT on 25 October 2026 comes an hour after 01:00 BST. The hour mark before it is that
        # 01:00 BST, which the site would read as 01:00 GMT, so the start is written "00:00".
        # The end is one real hour away.
        when = D.datetime(2026, 10, 25, 1, 0, tzinfo=core.UTC)
        raw = boards(when, PRE=board("PRE", when, trains(when, 8, 4)))
        self.assertEqual(rows(raw, when), [
            ["2026-10-25 00:00", "2026-10-25 02:00", "pstn pcity", 0.12, few("Preston", "about half")]])
        # A minute later the hour mark before is 01:00 GMT. Read either way it is not in the future.
        when = D.datetime(2026, 10, 25, 1, 1, tzinfo=core.UTC)
        raw = boards(when, PRE=board("PRE", when, trains(when, 8, 4)))
        self.assertEqual(rows(raw, when)[0][:2], ["2026-10-25 01:00", "2026-10-25 03:00"])

    def test_hour_before_the_clocks_go_back(self):
        # 00:30 BST: an hour on is 01:30 BST and the hour mark after that is 01:00 GMT, written
        # "01:00" like the 01:00 BST before it. The row is still good at 00:59 BST.
        when = D.datetime(2026, 10, 24, 23, 30, tzinfo=core.UTC)
        raw = boards(when, PRE=board("PRE", when, trains(when, 8, 4)))
        got = rows(raw, when)
        self.assertEqual(got[0][:2], ["2026-10-25 00:00", "2026-10-25 01:00"])
        self.assertFalse(core._over("TR", got[0], when + D.timedelta(minutes=29)))
        # On the stroke of 01:00 BST an end written "01:00" would read as already past, so it moves on an hour.
        when = D.datetime(2026, 10, 25, 0, 0, tzinfo=core.UTC)
        raw = boards(when, PRE=board("PRE", when, trains(when, 8, 4)))
        got = rows(raw, when)
        self.assertEqual(got[0][:2], ["2026-10-25 00:00", "2026-10-25 02:00"])
        self.assertFalse(core._over("TR", got[0], when))

    def test_night_the_clocks_go_forward(self):
        # 00:40 GMT on 28 March 2027; 01:00 becomes 02:00, so trains due "02:05" are 25 minutes away.
        when = D.datetime(2027, 3, 28, 0, 40, tzinfo=core.UTC)
        raw = boards(when, MIA=board("MIA", when, trains(when, 6, 3, every=15)))
        self.assertEqual([s["std"] for s in json.loads(raw["MIA"])["trainServices"]],
                         ["00:45", "02:00", "02:15", "02:30", "02:45", "03:00"])
        b = rb._read_board("MIA", raw["MIA"], when)
        self.assertEqual((b["trains"], b["cancelled"]), (6, 3))
        self.assertEqual(rows(raw, when), [
            ["2027-03-28 00:00", "2027-03-28 03:00", "wyth", 0.12, few("Manchester Airport", "about half")]])
        # The written end looks three hours off but 01:00 to 02:00 does not exist: it is 80 real minutes away.
        self.assertEqual(core.from_uk("2027-03-28", "03:00") - when, D.timedelta(minutes=80))

    def test_absurdly_nested_reply_is_one_bad_board_not_a_crash(self):
        deep = b'{"a":' * 100_000
        out = SRC.parse(boards(NOW, MAN=deep), NOW)
        self.assertEqual(out, {"TR": [], "_notes": ["board left out: MAN is not a board"]})
        with self.assertRaises(core.Bad):
            SRC.parse({crs: deep for crs in rb.STATION_CODES}, NOW)

    def test_run_time_without_a_zone_is_refused(self):
        with self.assertRaises(core.Bad):
            SRC.parse(boards(NOW), NOW.replace(tzinfo=None))
        with self.assertRaises(core.Bad):
            SRC.parse(boards(NOW), "2026-12-29 23:10")

    def test_spellings_of_train_and_uncertain_times(self):
        # A different spelling of "train", or none, still counts; a bus in the train list does not.
        for kind in ("Train", "TRAIN", 0, None):
            t = [dict(s, serviceType=kind) for s in trains(NOW, 8, 4)]
            b = rb._read_board("BON", board("BON", NOW, t), NOW)
            self.assertEqual((b["trains"], b["cancelled"]), (8, 4), kind)
        t = trains(NOW, 8, 4) + [dict(s, serviceType="bus", serviceID="B" + s["serviceID"]) for s in trains(NOW, 3, 3)]
        b = rb._read_board("BON", board("BON", NOW, t), NOW)
        self.assertEqual((b["trains"], b["cancelled"]), (8, 4))
        # The feed may add "*" to a time it is unsure of.
        t = [dict(s, std=s["std"] + "*", etd=s["etd"] + "*") for s in trains(NOW, 8, 4)]
        b = rb._read_board("BON", board("BON", NOW, t), NOW)
        self.assertEqual((b["trains"], b["cancelled"]), (8, 4))

    def test_board_with_details_reads_the_same(self):
        # If RAIL_BOARDS_URL points at the "with details" board, the extra calling points change nothing.
        plain = trains(NOW, 8, 4)
        detailed = [dict(s, subsequentCallingPoints=[{"callingPoint": [
            {"locationName": "Leeds", "crs": "LDS", "st": "23:59", "et": "Cancelled", "isCancelled": True}]}])
            for s in plain]
        self.assertEqual(rows(boards(NOW, BBN=board("BBN", NOW, detailed)), NOW),
                         rows(boards(NOW, BBN=board("BBN", NOW, plain)), NOW))
        # A stop further along being cancelled does not make the train cancelled here.
        healthy = [dict(s, subsequentCallingPoints=detailed[0]["subsequentCallingPoints"]) for s in trains(NOW, 8, 0)]
        self.assertEqual(rows(boards(NOW, BBN=board("BBN", NOW, healthy)), NOW), [])

    def test_station_closed_at_short_notice_is_left_out(self):
        closed = board("LIV", NOW, areServicesAvailable=False)
        out = SRC.parse(boards(NOW, LIV=closed), NOW)
        self.assertEqual(out, {"TR": [], "_notes": ["board left out: LIV says train information is unavailable"]})

    def test_every_possible_line_fits_and_names_trains(self):
        seen = set()
        for crs in rb.STATION_CODES:
            for band, (_, _, _, weight) in enumerate(rb.BANDS):
                for span in ("in the next 2 hours", "in the next hour or so"):
                    for is_few in (False, True):
                        msg = rb._line(band, is_few, places.STATIONS[crs][0], span)
                        self.assertEqual(core.clean(msg, 140), msg)
                        self.assertIn("trains", msg)
                        self.assertTrue(msg.endswith(" (National Rail)"), msg)
                        self.assertEqual(msg.startswith("A few trains from "), is_few, msg)
                        seen.add(msg)
                self.assertTrue(0.05 <= weight <= 0.3)
        self.assertEqual(len(seen), 12 * 4 * 2 * 2)
        self.assertEqual([b[3] for b in rb.BANDS], [0.25, 0.2, 0.16, 0.12])
        self.assertEqual((rb.MIN_CANCELLED, rb.FEW, rb.FEW_WEIGHT), (3, 6, 0.12))

    def test_sample_is_the_plain_board_and_marked_as_invented(self):
        with open(os.path.join(rb.HERE, "samples", SRC.sample_file), encoding="utf-8") as f:
            saved = json.load(f)
        self.assertTrue(saved["_about"].startswith("SYNTHETIC"))
        self.assertEqual(list(saved["boards"]), list(rb.STATION_CODES))
        self.assertNotIn("CallingPoints", json.dumps(saved))


class Address(unittest.TestCase):
    """The web address asked for, and what RAIL_BOARDS_URL may hold."""
    KEY = Fetch.KEY

    def fetch(self, url=None):
        env = {"RAIL_BOARDS_KEY": self.KEY}
        if url is not None:
            env["RAIL_BOARDS_URL"] = url
        calls = []

        def fake_get(u, headers=None, **kw):
            calls.append(u)
            return b"{}"

        with mock.patch.object(rb, "get", fake_get):
            try:
                SRC.fetch(env)
                return calls, None
            except Exception as e:
                return calls, e

    def test_default_is_the_plain_board_inside_the_documented_limits(self):
        calls, err = self.fetch()
        self.assertIsNone(err)
        self.assertEqual(calls[0], "https://api1.raildata.org.uk/1010-live-departure-board-dep1_2/LDBWS/api/20220120/"
                                   "GetDepartureBoard/MAN?numRows=50&timeWindow=120")
        self.assertLess(rb.ROWS_ASKED, 150)      # the documented limit for a plain board
        self.assertEqual(len(calls), len(set(calls)))

    def test_placeholder_from_the_documentation_is_dropped(self):
        for url in ("https://example.org/a/GetDepBoardWithDetails/{crs}", "https://example.org/a/GetDepBoardWithDetails/{CRS}/",
                    " https://example.org/a/GetDepBoardWithDetails// "):
            calls, err = self.fetch(url)
            self.assertIsNone(err, url)
            self.assertEqual(calls[2], "https://example.org/a/GetDepBoardWithDetails/MCO?numRows=50&timeWindow=120")

    def test_address_that_could_hide_a_key_is_refused_and_not_repeated(self):
        for url in ("https://example.org/boards?apikey=" + self.KEY, "https://user:" + self.KEY + "@example.org/boards",
                    "https://example.org/boards#" + self.KEY, "https://example.org/bo ards", "https://",
                    "HTTP://example.org/boards", "ftp://example.org/boards", "https://example.org/{crs}/boards"):
            calls, err = self.fetch(url)
            self.assertIsInstance(err, IOError, url)
            self.assertEqual(calls, [], url)
            self.assertNotIn(self.KEY, str(err))
            self.assertNotIn("example.org", str(err))


if __name__ == "__main__":
    unittest.main()
