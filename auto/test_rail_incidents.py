"""Checks the train disruption source against a hand-made sample and small made-up feeds.

    python3 -m unittest auto.test_rail_incidents -v

No network and no clock: every test passes its own fixed time.
"""
import datetime as D
import re
import unittest
from xml.sax.saxutils import escape

from . import core
from . import src_rail_incidents as M

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)          # Tuesday, winter time
SUMMER = D.datetime(2027, 6, 15, 14, 0, tzinfo=core.UTC)        # Tuesday 15:00 in the UK, summer time

HEAD = ('<?xml version="1.0" encoding="utf-8"?>\n<Incidents xmlns="http://nationalrail.co.uk/xml/incident" '
        'xmlns:com="http://nationalrail.co.uk/xml/common">')
NAMES = {"NT": "Northern", "TP": "TransPennine Express", "VT": "Avanti West Coast", "ME": "Merseyrail",
         "AW": "Transport for Wales", "EM": "East Midlands Railway", "XC": "CrossCountry"}
_count = [0]


def inc(summary, start, end=None, planned=True, ops=("NT",), routes="", changed="2026-12-29T11:30:00.000Z",
        cleared=None, number=None):
    """One made-up incident in the feed's layout."""
    _count[0] += 1
    number = number or "TEST%028d" % _count[0]
    x = ["<PtIncident>", "<CreationTime>2026-12-01T09:00:00.000Z</CreationTime>"]
    if changed:
        x.append(f"<ChangeHistory><com:ChangedBy>NRE CMS Editor</com:ChangedBy><com:LastChangedDate>{changed}</com:LastChangedDate></ChangeHistory>")
    x.append(f"<IncidentNumber>{number}</IncidentNumber><Version>20261229113000</Version>")
    x.append(f"<ValidityPeriod><com:StartTime>{start}</com:StartTime>")
    if end:
        x.append(f"<com:EndTime>{end}</com:EndTime>")
    x.append(f"</ValidityPeriod><Planned>{'true' if planned else 'false'}</Planned>")
    x.append(f"<Summary>{escape(summary)}</Summary><Description>{escape('<p>Made up.</p>')}</Description>")
    x.append("<Affects><Operators>")
    for o in ops:
        x.append(f"<AffectedOperator><OperatorRef>{o}</OperatorRef><OperatorName>{NAMES.get(o, 'Another Operator')}</OperatorName></AffectedOperator>")
    x.append(f"</Operators><RoutesAffected>{escape('<p>' + routes + '</p>')}</RoutesAffected></Affects>")
    if cleared is not None:
        x.append(f"<ClearedIncident>{'true' if cleared else 'false'}</ClearedIncident>")
    x.append("<IncidentPriority>2</IncidentPriority></PtIncident>")
    return "".join(x)


def filler(n):
    """Incidents in other parts of the country, so a made-up feed is as full as a real one has to be."""
    return [inc(f"Buses replace trains between Guildford and Havant on Sunday {i + 1} March", "2027-03-01T00:00:00.000+00:00",
                "2027-03-01T23:59:00.000+00:00", ops=("SW",), routes="South Western Railway between London Waterloo and Portsmouth Harbour",
                number="FILL%028d" % i) for i in range(n)]


def feed(*incidents, pad=None):
    pad = M.MIN_INCIDENTS if pad is None else pad
    return (HEAD + "".join(incidents) + "".join(filler(pad)) + "</Incidents>").encode()


def day(d, hm="00:00", offset="+00:00"):
    return f"{d}T{hm}:00.000{offset}"


def rows(raw, now=NOW):
    return M.RailIncidents().parse(raw, now)["TR"]


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = M.RailIncidents()
        self.raw = self.src.sample()
        self.rows = self.src.parse(self.raw, NOW)["TR"]

    def test_exact_rows(self):
        self.assertEqual(self.rows, [
            # live, worst first
            ["2026-12-29 10:41", "2026-12-29 13:00", "stock picc", 0.2,
             "Trains: All lines blocked between Stockport and Manchester Piccadilly"],
            ["2026-12-29 11:05", "2026-12-29 13:00", "concert wirral", 0.12,
             "Trains: Major disruption between Liverpool Central and Hooton expected until 13:00"],
            # planned, in the order they start
            ["2026-11-02 05:00", "2027-01-01 23:59", "pstn pcity", 0.1,
             "Tunnel repairs: buses replace trains between Ormskirk and Preston until further notice"],
            ["2026-12-19 05:00", "2027-01-01 23:59", "bburn burn", 0.13,
             "Line closed: buses replace trains between Blackburn and Burnley Manchester Road from Saturday 19 December to Sunday 24 January"],
            ["2026-12-29 22:00", "2026-12-30 02:00", "wigan bolton", 0.15,
             "Buses replace late night Northern trains between Wigan Wallgate and Bolton from Monday 28 to Wednesday 30 December"],
            ["2026-12-30 22:00", "2026-12-31 02:00", "wigan bolton", 0.15,
             "Buses replace late night Northern trains between Wigan Wallgate and Bolton from Monday 28 to Wednesday 30 December"],
            ["2026-12-31 04:30", "2026-12-31 08:00", "picc stock", 0.15,
             "Buses replace early morning Transport for Wales trains between Manchester Piccadilly and Stockport on Thursday 31 December"],
            ["2026-12-31 05:00", "2026-12-31 23:59", "vic bpool wigan roch lime pstn pcity", 0.13,
             "Trains: Industrial action will affect Northern services on Thursday 31 December"],
            # "on Thursday nights until further notice": only the Thursday, though the feed's dates run for months
            ["2026-12-31 22:00", "2027-01-01 02:00", "concert lime wirral", 0.15,
             "Buses replace late night Merseyrail trains between Liverpool Central and Hooton on Thursday nights until further notice"],
            ["2027-01-01 05:00", "2027-01-01 10:15", "warr lime", 0.15,
             "Buses replace trains between Warrington Central and Liverpool Lime Street until 10:15 on Friday 1 January"],
        ])

    def test_every_row_passes_the_site_checks(self):
        today = core.uk(NOW).date()
        self.assertTrue(self.rows)
        self.assertLessEqual(len(self.rows), M.MAX_ROWS)
        for r in self.rows:
            self.assertTrue(core.ROW_OK["TR"](r, today), r)
            self.assertRegex(r[4], r"(?i)train|tram")
            self.assertLessEqual(len(r[2].split()), M.MAX_ZONES)
            self.assertNotRegex(r[4], r"[<>\n]")

    def test_left_out(self):
        text = " | ".join(r[4] for r in self.rows)
        for words in ("Blackpool North",          # cleared flag, and work more than four days ahead
                      "CLEARED", "Wigan North Western",
                      "Rochdale",                 # stale live incident, and a timetable that is only amended
                      "London Liverpool Street", "Cambridge",
                      "Hexham",                   # one of our operators, far away
                      "Crewe",                    # near us, operator not on the list
                      "Northallerton",            # far away, on a route that starts here
                      "Guildford", "Perth",
                      "Lifts",                    # live, in Manchester, but not about trains running
                      "Bolton and Blackburn",     # two Sundays, neither of them in the next four days
                      "Bury St Edmunds", "Radcliffe", "Dearne",     # names that only look like ours
                      "Pwllheli", "Euston",       # our operators, somewhere else
                      "Newquay", "Sheerness", "Girvan"):            # other operators, this week
            self.assertNotIn(words, text)

    def test_sample_is_as_full_as_the_parser_insists(self):
        self.assertGreaterEqual(self.raw.count(b"<PtIncident>"), M.MIN_INCIDENTS)

    def test_work_on_two_separate_sundays_shows_on_those_days_only(self):
        # In the sample the feed's dates run from 27 December to 3 January, but the words name two Sundays.
        saturday = self.src.parse(self.raw, D.datetime(2027, 1, 2, 12, 0, tzinfo=core.UTC))["TR"]
        got = [r for r in saturday if "Bolton and Blackburn" in r[4]]
        self.assertEqual(got, [["2027-01-03 05:00", "2027-01-03 23:59", "bolton bburn", 0.1,
                                "Buses replace trains between Bolton and Blackburn on Sunday 27 December and Sunday 3 January"]])

    def test_duplicate_incident_number_gives_one_row(self):
        self.assertEqual(self.raw.count(b"5A17C0DE00000000000000000000A001"), 2)
        self.assertEqual(len([r for r in self.rows if "All lines blocked" in r[4]]), 1)

    def test_same_input_same_output(self):
        again = self.src.parse(self.raw, NOW)["TR"]
        self.assertEqual(core.key(self.rows), core.key(again))
        # The order of incidents in the file makes no difference either.
        head, *parts = re.split(r"(?=<PtIncident>)", self.raw.decode().replace("</Incidents>", ""))
        shuffled = (head + "".join(reversed(parts)) + "</Incidents>").encode()
        self.assertEqual(core.key(self.rows), core.key(self.src.parse(shuffled, NOW)["TR"]))

    def test_no_notes_when_nothing_to_say(self):
        self.assertNotIn("_notes", self.src.parse(self.raw, NOW))

    def test_sample_is_small_and_made_up(self):
        self.assertLess(len(self.raw), 150_000)
        self.assertIn(b"invented", self.raw)
        self.assertNotIn(b"apikey", self.raw.lower())

    def test_rows_run_out(self):
        # A week later nothing in the sample is live or coming up, except the long closures.
        later = self.src.parse(self.raw, NOW + D.timedelta(days=7))["TR"]
        self.assertEqual([r[4][:14] for r in later], ["Tunnel repairs", "Line closed: b", "Buses replace "])
        self.assertEqual(later[0][1], "2027-01-08 23:59")
        self.assertEqual(later[2][:2], ["2027-01-07 22:00", "2027-01-08 02:00"])      # the next Thursday night


class Live(unittest.TestCase):
    def test_end_moves_forward_and_stops_at_the_real_end(self):
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False, cleared=False),
                   inc("Disruption between Blackburn and Preston", day("2026-12-29", "11:00"), day("2026-12-29", "12:40"), planned=False))
        self.assertEqual(rows(raw), [
            # Checked at 12:00: an hour on, rounded up to the hour. The second has a real end sooner.
            ["2026-12-29 09:15", "2026-12-29 13:00", "bolton pstn pcity", 0.2, "No trains between Bolton and Preston"],
            ["2026-12-29 11:00", "2026-12-29 12:40", "bburn pstn pcity", 0.08, "Trains: Disruption between Blackburn and Preston"],
        ])
        later = rows(raw, NOW + D.timedelta(minutes=45))
        self.assertEqual([r[1] for r in later], ["2026-12-29 14:00"])    # 12:45 plus an hour, rounded up; the second one has ended

    def test_end_changes_once_an_hour_and_leaves_one_to_two_hours(self):
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False, cleared=False))
        ends = []
        for quarter in range(4 * 6):                                     # 12:00 to 17:45, a check every 15 minutes
            at = NOW + D.timedelta(minutes=15 * quarter)
            end = rows(raw, at)[0][1]
            left = core.from_uk(end[:10], end[11:]) - at
            self.assertTrue(D.timedelta(hours=1) <= left < D.timedelta(hours=2), (at, end))
            if end not in ends:
                ends.append(end)
        self.assertEqual([e[11:] for e in ends], ["13:00", "14:00", "15:00", "16:00", "17:00", "18:00", "19:00"])
        # Every check from a minute past the hour to the next hour gives the same end.
        for minutes in (1, 4, 19, 34, 49, 59, 60):
            self.assertEqual(rows(raw, NOW + D.timedelta(minutes=minutes))[0][1], "2026-12-29 14:00", minutes)
        self.assertEqual(rows(raw, NOW + D.timedelta(minutes=61))[0][1], "2026-12-29 15:00")

    def test_only_what_is_happening_now(self):
        gone = [
            inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False, cleared=True),
            inc("CLEARED: No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False),
            inc("cleared - disruption between Bolton and Preston", day("2026-12-29", "09:15"), planned=False),
            inc("Lines reopened: disruption between Bolton and Preston", day("2026-12-29", "09:15"), planned=False),
            # not started yet
            inc("No trains between Bolton and Preston", day("2026-12-29", "12:30"), planned=False),
            # ended a minute ago
            inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), day("2026-12-29", "11:59"), planned=False),
            # open ended and untouched for more than a day
            inc("No trains between Bolton and Preston", day("2026-12-27", "09:15"), planned=False, changed="2026-12-28T11:59:00.000Z"),
            # open ended with no record of when it was last changed
            inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False, changed=None),
        ]
        for one in gone:
            self.assertEqual(rows(feed(one)), [], one)
        # An old incident with a real end time still to come is kept (a long closure after a landslip, say).
        kept = inc("No trains between Bolton and Preston", day("2026-12-01", "09:15"), day("2027-01-20", "23:59"),
                   planned=False, changed="2026-12-02T08:00:00.000Z")
        self.assertEqual(rows(feed(kept)), [["2026-12-01 09:15", "2026-12-30 04:00", "bolton pstn pcity", 0.2,
                                             "No trains between Bolton and Preston"]])
        # Touched 23 hours ago: still fresh.
        fresh = inc("No trains between Bolton and Preston", day("2026-12-28", "09:15"), planned=False, changed="2026-12-28T13:00:00.000Z")
        self.assertEqual(len(rows(feed(fresh))), 1)

    def test_standing_closure_changes_once_a_day_not_every_hour(self):
        # Unplanned, already a day old, with a published end more than a day away.
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-01", "09:15"), day("2027-01-20", "23:59"),
                       planned=False, changed="2026-12-02T08:00:00.000Z"))
        ends = []
        for quarter in range(4 * 48):
            got = rows(raw, D.datetime(2026, 12, 29, 0, 0, tzinfo=core.UTC) + D.timedelta(minutes=15 * quarter))
            self.assertEqual(len(got), 1)
            if got[0][1] not in ends:
                ends.append(got[0][1])
        self.assertEqual(ends, ["2026-12-29 04:00", "2026-12-30 04:00", "2026-12-31 04:00"])     # 192 runs, 3 different rows
        # The end always leaves at least two hours, so a late run never finds the row already finished.
        self.assertEqual(rows(raw, D.datetime(2026, 12, 29, 2, 0, tzinfo=core.UTC))[0][1], "2026-12-29 04:00")
        self.assertEqual(rows(raw, D.datetime(2026, 12, 29, 2, 15, tzinfo=core.UTC))[0][1], "2026-12-30 04:00")
        # In its first day, and in its last, it is an ordinary live incident with a short moving end.
        young = feed(inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), day("2027-01-20", "23:59"), planned=False))
        self.assertEqual(rows(young)[0][1], "2026-12-29 13:00")
        ending = feed(inc("No trains between Bolton and Preston", day("2026-12-01", "09:15"), day("2026-12-30", "06:15"), planned=False))
        self.assertEqual(rows(ending)[0][1], "2026-12-29 13:00")
        # The real end is never passed: at 05:30 the moving end would be 07:00.
        self.assertEqual(rows(ending, D.datetime(2026, 12, 30, 5, 30, tzinfo=core.UTC))[0][1], "2026-12-30 06:15")

    def test_across_midnight(self):
        # 23:50 on the 29th: the moving end is on the 30th, and the row still passes the site's checks.
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-29", "22:10"), planned=False, changed="2026-12-29T23:40:00.000Z"))
        late = D.datetime(2026, 12, 29, 23, 50, tzinfo=core.UTC)
        self.assertEqual(rows(raw, late), [["2026-12-29 22:10", "2026-12-30 01:00", "bolton pstn pcity", 0.2,
                                            "No trains between Bolton and Preston"]])
        after = D.datetime(2026, 12, 30, 0, 10, tzinfo=core.UTC)
        got = rows(raw, after)
        self.assertEqual(got[0][:2], ["2026-12-29 22:10", "2026-12-30 02:00"])
        self.assertTrue(core.ROW_OK["TR"](got[0], core.uk(after).date()))

    def test_notices_that_are_not_about_trains_running(self):
        for summary in ("Lifts out of order at Manchester Piccadilly",
                        "Ticket machines not working at Bolton",
                        "Problems with the Northern website affecting customers at Preston",
                        "Ticket office closed at Stockport",
                        "No first class service on trains between Manchester Piccadilly and London Euston"):
            self.assertEqual(rows(feed(inc(summary, day("2026-12-29", "09:15"), planned=False))), [], summary)

    def test_estimate_that_ran_out_hours_ago(self):
        one = feed(inc("Disruption between Bolton and Preston expected until 10:00", day("2026-12-29", "09:00"), planned=False,
                       changed="2026-12-29T09:30:00.000Z"))
        self.assertEqual(len(rows(one)), 1)                                       # 12:00, two hours over: still shown
        self.assertEqual(rows(one, NOW + D.timedelta(hours=1, minutes=1)), [])    # 13:01
        # "until 01:00" written at 23:30 means one o'clock the next morning.
        night = feed(inc("Disruption between Bolton and Preston expected until 01:00", day("2026-12-28", "23:00"), planned=False,
                         changed="2026-12-28T23:30:00.000Z"))
        self.assertEqual(len(rows(night, D.datetime(2026, 12, 29, 3, 0, tzinfo=core.UTC))), 1)
        self.assertEqual(rows(night, D.datetime(2026, 12, 29, 4, 1, tzinfo=core.UTC)), [])
        # "until the end of the day" is about the day it was written.
        eod = feed(inc("Disruption between Bolton and Preston until the end of the day", day("2026-12-28", "15:00"), planned=False,
                       changed="2026-12-28T20:00:00.000Z"))
        self.assertEqual(len(rows(eod, D.datetime(2026, 12, 29, 1, 0, tzinfo=core.UTC))), 1)
        self.assertEqual(rows(eod), [])
        # A real end time from the feed is trusted over the words.
        ended = feed(inc("Disruption between Bolton and Preston expected until 08:00", day("2026-12-29", "07:00"),
                         day("2026-12-29", "18:00"), planned=False, changed="2026-12-29T07:30:00.000Z"))
        self.assertEqual(len(rows(ended)), 1)

    def test_notice_published_early_waits_for_its_day(self):
        strike = inc("Industrial action will affect Northern services on Thursday 31 December", day("2026-12-08", "10:00"),
                     day("2026-12-31", "23:59"), planned=False, routes="Northern between Manchester Victoria and Blackburn")
        self.assertEqual(rows(feed(strike)), [])
        on_the_day = rows(feed(strike), D.datetime(2026, 12, 31, 9, 0, tzinfo=core.UTC))
        self.assertEqual(on_the_day, [["2026-12-08 10:00", "2026-12-31 10:00", "vic bburn", 0.2,
                                       "Trains: Industrial action will affect Northern services on Thursday 31 December"]])
        # "until Wednesday" is about today as well.
        until = inc("Disruption between Bolton and Preston until Wednesday 30 December", day("2026-12-29", "09:15"), planned=False)
        self.assertEqual(len(rows(feed(until))), 1)
        # A day that has gone by.
        old = inc("Disruption between Bolton and Preston on Sunday 27 December", day("2026-12-27", "09:15"), planned=False)
        self.assertEqual(rows(feed(old)), [])


class Where(unittest.TestCase):
    def one(self, summary, routes="", ops=("NT",), now=NOW):
        return rows(feed(inc(summary, day("2026-12-29", "09:15"), planned=False, ops=ops, routes=routes)), now)

    def test_operator_must_be_ours(self):
        self.assertEqual(self.one("No trains between Bolton and Preston", ops=("LN", "GR")), [])
        for op in sorted(M.OPERATORS):
            self.assertEqual(len(self.one("No trains between Bolton and Preston", ops=("GR", op))), 1, op)

    def test_place_must_be_ours(self):
        self.assertEqual(self.one("No trains between Hexham and Carlisle", "Northern between Newcastle and Carlisle"), [])

    def test_london_liverpool_street_is_not_liverpool(self):
        self.assertEqual(self.one("No trains between London Liverpool Street and Cambridge", ops=("XC",)), [])
        # Even when the summary names no place and only the routes do.
        self.assertEqual(self.one("Industrial action will affect CrossCountry services",
                                  "CrossCountry to / from London Liverpool Street", ops=("XC",)), [])

    def test_problem_elsewhere_on_a_route_from_here_is_left_out(self):
        self.assertEqual(self.one("No trains between York and Northallerton",
                                  "TransPennine Express between Liverpool Lime Street / Manchester Airport and Newcastle", ops=("TP",)), [])
        self.assertEqual(self.one("Disruption at Lockerbie", "TransPennine Express between Manchester Airport and Edinburgh", ops=("TP",)), [])

    def test_a_name_with_no_at_or_between_in_front_is_still_somewhere_else(self):
        for summary, routes, ops in (
                ("Storm Amy affecting Wales", "Transport for Wales between Manchester Piccadilly and Cardiff Central", ("AW",)),
                ("Huddersfield station closed", "Northern between Manchester Victoria and Huddersfield", ("NT",)),
                ("Disruption to Calder Valley services", "Northern between Manchester Victoria and Leeds", ("NT",))):
            self.assertEqual(self.one(summary, routes, ops), [], summary)
        # A notice for the whole operator still takes its places from the routes.
        got = self.one("Major disruption to Northern services", "Northern between Manchester Victoria and Leeds")
        self.assertEqual([r[2:] for r in got], [["vic", 0.12, "Trains: Major disruption to Northern services"]])

    def test_summary_places_win_over_routes(self):
        got = self.one("No trains between Preston and Lancaster", "Northern between Manchester Airport and Barrow-in-Furness")
        self.assertEqual(got[0][2], "pstn pcity")

    def test_operator_wide_notice_uses_the_routes(self):
        got = self.one("Industrial action at TransPennine Express: no trains today",
                       "TransPennine Express between Liverpool Lime Street and Manchester Victoria / Manchester Airport", ops=("TP",))
        self.assertEqual(got[0][2], "lime vic wyth")
        self.assertEqual(got[0][3], 0.2)

    def test_look_alike_station_names(self):
        self.assertEqual(self.one("No trains between Southend Victoria and Bury St Edmunds", ops=("XC",)), [])
        self.assertEqual(self.one("No trains between London Victoria and Preston Park", ops=("XC",)), [])
        self.assertEqual(self.one("No trains between Bolton-upon-Dearne and Radcliffe (Notts)"), [])
        self.assertEqual(self.one("No trains between Leigh-on-Sea and Eccles Road", ops=("EM",)), [])
        self.assertEqual(self.one("Disruption at Bolton-le-Sands level crossing", "Northern between Lancaster and Barrow-in-Furness"), [])
        self.assertEqual(self.one("No trains between Bristol Temple Meads and Ashton Gate", ops=("XC",)), [])
        self.assertEqual(self.one("No trains at Burnley Manchester Road")[0][2], "burn")
        self.assertEqual(self.one("No trains at Manchester Victoria")[0][2], "vic")

    def test_at_most_eight_areas(self):
        got = self.one("No Northern trains today", "Northern between Manchester Piccadilly / Manchester Victoria / Stockport / Bolton / "
                       "Wigan Wallgate / Warrington Central / Rochdale / Blackburn / Burnley / Blackpool North / Preston and Leeds")
        self.assertEqual(got[0][2], "picc vic stock bolton wigan warr roch bburn")

    def test_strike_with_no_place_is_noted_not_guessed(self):
        raw = feed(inc("Industrial action will affect Northern services on Thursday 31 December", day("2026-12-31"),
                       day("2026-12-31", "23:59"), routes="All Northern routes"))
        out = M.RailIncidents().parse(raw, NOW)
        self.assertEqual(out["TR"], [])
        self.assertEqual(out["_notes"], ["a strike notice names no place of ours, so it was left out: "
                                         "Industrial action will affect Northern services on Thursday 31 December"])
        # A strike that is plainly somewhere else is not worth a note.
        raw = feed(inc("Industrial action in Scotland on Thursday 31 December", day("2026-12-31"),
                       day("2026-12-31", "23:59"), ops=("XC",), routes="CrossCountry between Manchester Piccadilly and Edinburgh"))
        self.assertEqual(M.RailIncidents().parse(raw, NOW), {"TR": []})


class Planned(unittest.TestCase):
    def one(self, summary, first, last, now=NOW, offset="+00:00", **kw):
        return rows(feed(inc(summary, day(first, offset=offset), day(last, "23:59", offset), **kw)), now)

    def test_needs_real_loss_of_service(self):
        for summary in ("Amended late night Northern services between Bolton and Preston",
                        "Amended service between Bolton and Preston",
                        "Changes to trains between Bolton and Preston",
                        "No change to trains between Bolton and Preston",
                        "Ticket office closed at Bolton",
                        "Bolton station car park closure"):
            self.assertEqual(self.one(summary, "2026-12-30", "2026-12-30"), [], summary)
        for summary in ("Buses replace trains between Bolton and Preston",
                        "No trains between Bolton and Preston",
                        "No Northern or TransPennine Express trains at Bolton",
                        "Line closed between Bolton and Preston",
                        "Strike: trains between Bolton and Preston affected",
                        "Industrial action to affect trains at Bolton",
                        "Trains not running between Bolton and Preston",
                        "Reduced service between Bolton and Preston",
                        "Reduced Northern trains at Bolton"):
            self.assertEqual(len(self.one(summary, "2026-12-30", "2026-12-30")), 1, summary)

    def test_only_the_next_four_days(self):
        s = "Buses replace trains between Bolton and Preston"
        self.assertEqual(len(self.one(s, "2027-01-01", "2027-01-01")), 1)
        self.assertEqual(self.one(s, "2027-01-03", "2027-01-03"), [])        # too far ahead
        self.assertEqual(self.one(s, "2026-12-27", "2026-12-28"), [])        # finished
        self.assertEqual(self.one(s, "2026-12-30", "2026-12-29"), [])        # dates the wrong way round
        no_end = inc(s, day("2026-12-30"))
        self.assertEqual(rows(feed(no_end)), [])

    def test_late_night_one_row_a_night_at_most_three(self):
        got = self.one("Buses replace late night trains between Bolton and Preston", "2026-12-27", "2027-01-08")
        self.assertEqual([r[:2] for r in got], [["2026-12-29 22:00", "2026-12-30 02:00"], ["2026-12-30 22:00", "2026-12-31 02:00"],
                                                ["2026-12-31 22:00", "2027-01-01 02:00"]])
        self.assertEqual({r[3] for r in got}, {0.15})
        # At one in the morning last night's row is still running.
        early = self.one("Buses replace late night trains between Bolton and Preston", "2026-12-27", "2027-01-08",
                         now=D.datetime(2026, 12, 29, 1, 0, tzinfo=core.UTC))
        self.assertEqual(early[0][:2], ["2026-12-28 22:00", "2026-12-29 02:00"])
        self.assertEqual(len(early), 3)

    def test_early_morning_and_evening(self):
        got = self.one("Buses replace early morning trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 04:30", "2026-12-30 08:00"])
        got = self.one("Buses replace evening trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 19:00", "2026-12-31 01:00"])
        got = self.one("Buses replace Wednesday morning trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 05:00", "2026-12-30 12:00"])
        got = self.one("Buses replace afternoon trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 12:00", "2026-12-30 18:00"])
        # "The last trains" are late at night, "the first train" early in the morning.
        got = self.one("Buses replace the last two trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 22:00", "2026-12-31 02:00"])
        got = self.one("Buses replace the first train from Bolton to Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 04:30", "2026-12-30 08:00"])
        got = self.one("Buses replace first and last trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual([r[:2] for r in got], [["2026-12-30 04:30", "2026-12-30 08:00"], ["2026-12-30 22:00", "2026-12-31 02:00"]])
        # "First" in a company name is not a time of day: this is the whole day.
        got = self.one("No First TransPennine Express trains between Bolton and Preston", "2026-12-30", "2026-12-30", ops=("TP",))
        self.assertEqual(got[0][:2], ["2026-12-30 05:00", "2026-12-30 23:59"])
        got = self.one("Buses replace late night / early morning trains between Bolton and Preston", "2026-12-29", "2026-12-31")
        self.assertEqual([r[:2] for r in got], [["2026-12-29 22:00", "2026-12-30 02:00"], ["2026-12-30 04:30", "2026-12-30 08:00"],
                                                ["2026-12-30 22:00", "2026-12-31 02:00"]])

    def test_clock_times_in_the_words(self):
        got = self.one("Buses replace trains between Bolton and Preston until 09:25 on Friday 1 January", "2027-01-01", "2027-01-01")
        self.assertEqual(got[0][:4], ["2027-01-01 05:00", "2027-01-01 09:25", "bolton pstn pcity", 0.15])
        got = self.one("No trains between Bolton and Preston from 21:00 on Wednesday 30 December", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 21:00", "2026-12-30 23:59"])
        got = self.one("No trains between Bolton and Preston after 9.30 each day", "2026-12-30", "2026-12-31")
        self.assertEqual([r[:2] for r in got], [["2026-12-30 09:30", "2026-12-30 23:59"], ["2026-12-31 09:30", "2026-12-31 23:59"]])
        got = self.one("No trains between Bolton and Preston between 10:00 and 15:30", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 10:00", "2026-12-30 15:30"])
        got = self.one("No trains between Bolton and Preston until midday", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 05:00", "2026-12-30 12:00"])
        got = self.one("Buses replace late night trains between Bolton and Preston from 23:10", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 23:10", "2026-12-31 02:00"])
        # From Saturday evening to Sunday lunchtime: one row, nothing after the work ends.
        got = self.one("No trains between Bolton and Preston from 21:00 on Wednesday 30 until 12:00 on Thursday 31 December",
                       "2026-12-30", "2026-12-31")
        self.assertEqual([r[:2] for r in got], [["2026-12-30 21:00", "2026-12-31 12:00"]])

    def test_twelve_hour_clock_times(self):
        got = self.one("No trains between Bolton and Preston after 9pm on Wednesday 30 December", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 21:00", "2026-12-30 23:59"])
        got = self.one("No trains between Bolton and Preston until 9.30 am on Wednesday 30 December", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 05:00", "2026-12-30 09:30"])
        got = self.one("No trains between Bolton and Preston from 12:15pm", "2026-12-30", "2026-12-30")
        self.assertEqual(got[0][:2], ["2026-12-30 12:15", "2026-12-30 23:59"])
        got = self.one("No trains between Bolton and Preston until 12am", "2026-12-30", "2026-12-30")
        self.assertEqual(got, [])                               # "until 00:00" says nothing useful
        # Times this cannot place are left out, not shown all day.
        for summary in ("No trains between Bolton and Preston until midnight",
                        "No trains between Bolton and Preston after 2130 hrs",
                        "No trains between Bolton and Preston after 13pm"):
            self.assertEqual(self.one(summary, "2026-12-30", "2026-12-30"), [], summary)

    def test_two_spells_on_different_days_are_not_joined_up(self):
        # Joined up, this would claim no trains through the night of the 30th, when they are running.
        s = "Buses replace trains between Bolton and Preston until 09:25 on Wednesday 30 and after 21:00 on Thursday 31 December"
        self.assertEqual(self.one(s, "2026-12-30", "2026-12-31"), [])
        # The other way round is one spell: from the evening to the next morning.
        s = "Buses replace trains between Bolton and Preston after 21:00 on Wednesday 30 and until 09:25 on Thursday 31 December"
        self.assertEqual([r[:2] for r in self.one(s, "2026-12-30", "2026-12-31")], [["2026-12-30 21:00", "2026-12-31 09:25"]])

    def test_clock_times_past_midnight_stay_inside_the_work(self):
        # One day of work: the row stops at the end of that day.
        got = self.one("No trains between Bolton and Preston before 09:00 and after 21:00", "2026-12-30", "2026-12-30")
        self.assertEqual([r[:2] for r in got], [["2026-12-30 21:00", "2026-12-30 23:59"]])
        # Several days: each night runs into the next morning, but not past the last day.
        got = self.one("No trains between Bolton and Preston between 22:30 and 05:30", "2026-12-29", "2026-12-31")
        self.assertEqual([r[:2] for r in got], [["2026-12-29 22:30", "2026-12-30 05:30"], ["2026-12-30 22:30", "2026-12-31 05:30"]])

    def test_one_named_train_is_left_out(self):
        for summary in ("The 23:28 Bolton to Preston train will not run",
                        "Buses replace the 05:20 Preston to Colne train",
                        "No 25:00 trains between Bolton and Preston until 99:99"):
            self.assertEqual(self.one(summary, "2026-12-30", "2026-12-30"), [], summary)

    def test_whole_days_are_one_row_at_a_lower_weight(self):
        got = self.one("Buses replace trains between Bolton and Preston", "2026-12-30", "2026-12-30")
        self.assertEqual(got, [["2026-12-30 05:00", "2026-12-30 23:59", "bolton pstn pcity", 0.1,
                                "Buses replace trains between Bolton and Preston"]])
        got = self.one("No trains between Bolton and Preston", "2026-12-20", "2027-02-14")
        self.assertEqual(got[0][:4], ["2026-12-20 05:00", "2027-01-01 23:59", "bolton pstn pcity", 0.13])
        # The end only moves once a day, so the public file does not change every 15 minutes.
        for hours in (0, 5, 11):
            again = self.one("No trains between Bolton and Preston", "2026-12-20", "2027-02-14", now=NOW + D.timedelta(hours=hours))
            self.assertEqual(again[0][1], "2027-01-01 23:59")
        self.assertEqual(self.one("No trains between Bolton and Preston", "2026-12-20", "2027-02-14",
                                  now=NOW + D.timedelta(hours=12))[0][1], "2027-01-02 23:59")
        # Work that ends inside the four days ends on its own last day.
        self.assertEqual(self.one("No trains between Bolton and Preston", "2026-12-20", "2026-12-30")[0][1], "2026-12-30 23:59")
        # An end written as midnight at the start of the last day still means the whole of that day.
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-30"), day("2026-12-31")))
        self.assertEqual(rows(raw)[0][:2], ["2026-12-30 05:00", "2026-12-31 23:59"])

    def test_only_the_days_the_words_name(self):
        saturday = D.datetime(2027, 1, 2, 12, 0, tzinfo=core.UTC)
        # Two Sundays a week apart: the feed's dates cover the week between, the words do not.
        got = self.one("Buses replace trains between Bolton and Preston on Sunday 3 and Sunday 10 January", "2027-01-03", "2027-01-10",
                       now=saturday)
        self.assertEqual([r[:4] for r in got], [["2027-01-03 05:00", "2027-01-03 23:59", "bolton pstn pcity", 0.1]])
        got = self.one("Buses replace trains between Bolton and Preston on Sunday 3, 10 and 17 January", "2027-01-03", "2027-01-17",
                       now=saturday)
        self.assertEqual([r[:2] for r in got], [["2027-01-03 05:00", "2027-01-03 23:59"]])
        # Every Sunday for months.
        s = "Buses replace trains between Bolton and Preston on Sundays until 28 February"
        self.assertEqual(self.one(s, "2026-12-06", "2027-02-28"), [])                 # Tuesday: no Sunday in the next four days
        self.assertEqual([r[:2] for r in self.one(s, "2026-12-06", "2027-02-28", now=saturday)], [["2027-01-03 05:00", "2027-01-03 23:59"]])
        # Monday to Thursday nights, asked on a Friday: nothing on Friday, Saturday or Sunday night.
        got = self.one("Buses replace late night trains between Bolton and Preston on Monday to Thursday nights until Thursday 28 January",
                       "2026-12-07", "2027-01-28", now=D.datetime(2027, 1, 8, 12, 0, tzinfo=core.UTC))
        self.assertEqual([r[:2] for r in got], [["2027-01-11 22:00", "2027-01-12 02:00"]])
        # ... and on a Tuesday the next three of those nights.
        got = self.one("Buses replace late night trains between Bolton and Preston on Monday to Thursday nights until Thursday 28 January",
                       "2026-12-07", "2027-01-28", now=D.datetime(2027, 1, 5, 12, 0, tzinfo=core.UTC))
        self.assertEqual([r[0] for r in got], ["2027-01-05 22:00", "2027-01-06 22:00", "2027-01-07 22:00"])
        got = self.one("Buses replace trains between Bolton and Preston at weekends until Sunday 31 January", "2026-12-05", "2027-01-31",
                       now=D.datetime(2027, 1, 1, 12, 0, tzinfo=core.UTC))
        self.assertEqual([r[:2] for r in got], [["2027-01-02 05:00", "2027-01-02 23:59"], ["2027-01-03 05:00", "2027-01-03 23:59"]])
        # Named holidays.
        got = self.one("No trains between Bolton and Preston on Boxing Day and New Year's Day", "2026-12-26", "2027-01-01")
        self.assertEqual([r[:4] for r in got], [["2027-01-01 05:00", "2027-01-01 23:59", "bolton pstn pcity", 0.13]])
        # Words and dates that do not agree: left out.
        self.assertEqual(self.one("No trains between Bolton and Preston on Sunday 3 January", "2026-12-30", "2026-12-30"), [])
        # Hours in the words are used on the named day only.
        got = self.one("Buses replace trains between Bolton and Preston until 09:25 on Friday 1 January", "2026-12-27", "2027-01-01")
        self.assertEqual([r[:2] for r in got], [["2027-01-01 05:00", "2027-01-01 09:25"]])

    def test_a_run_of_days_is_not_narrowed(self):
        for s in ("No trains between Bolton and Preston from Monday 28 December to Friday 1 January",
                  "No trains between Bolton and Preston between Monday 28 December and Friday 1 January",
                  "No trains between Bolton and Preston Monday 28 December - Friday 1 January",
                  "No trains between Bolton and Preston until Friday 1 January",
                  "No trains between Bolton and Preston from Christmas Eve to New Year's Day",
                  # every day named one by one
                  "No trains between Bolton and Preston on Monday 28, Tuesday 29, Wednesday 30, Thursday 31 December and Friday 1 January"):
            self.assertEqual([r[:2] for r in self.one(s, "2026-12-28", "2027-01-01")], [["2026-12-28 05:00", "2027-01-01 23:59"]], s)
        # "A Sunday timetable" is a kind of timetable, not a day.
        got = self.one("Reduced service between Bolton and Preston: a Sunday timetable will run on Wednesday 30 December",
                       "2026-12-30", "2026-12-30")
        self.assertEqual([r[:4] for r in got], [["2026-12-30 05:00", "2026-12-30 23:59", "bolton pstn pcity", 0.08]])

    def test_whole_day_row_at_midnight(self):
        s = "No trains between Bolton and Preston on Wednesday 30 December"
        last_minute = D.datetime(2026, 12, 30, 23, 58, tzinfo=core.UTC)
        self.assertEqual([r[:2] for r in self.one(s, "2026-12-30", "2026-12-30", now=last_minute)], [["2026-12-30 05:00", "2026-12-30 23:59"]])
        self.assertEqual(self.one(s, "2026-12-30", "2026-12-30", now=last_minute + D.timedelta(minutes=2)), [])

    def test_real_clock_times_from_the_feed_are_used(self):
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-30", "22:30"), day("2026-12-31", "05:15")))
        self.assertEqual(rows(raw), [["2026-12-30 22:30", "2026-12-31 05:15", "bolton pstn pcity", 0.2,
                                      "No trains between Bolton and Preston"]])
        # ... also when the words name the day the work starts on.
        raw = feed(inc("No trains between Bolton and Preston on Wednesday 30 December", day("2026-12-30", "22:30"), day("2026-12-31", "05:15")))
        self.assertEqual([r[:2] for r in rows(raw)], [["2026-12-30 22:30", "2026-12-31 05:15"]])


class SummerTime(unittest.TestCase):
    def test_live_times_are_uk_clock_times(self):
        # 13:20 UTC is 14:20 in the UK in June, whichever way the feed writes it.
        for start in ("2027-06-15T14:20:00.000+01:00", "2027-06-15T13:20:00.000Z"):
            raw = feed(inc("No trains between Bolton and Preston", start, "2027-06-15T15:40:00.000+01:00", planned=False,
                           changed="2027-06-15T13:40:00.000Z"))
            self.assertEqual(rows(raw, SUMMER), [["2027-06-15 14:20", "2027-06-15 15:40", "bolton pstn pcity", 0.2,
                                                  "No trains between Bolton and Preston"]])
        # No end time: 14:00 UTC is 15:00 UK, plus an hour.
        raw = feed(inc("No trains between Bolton and Preston", "2027-06-15T14:20:00.000+01:00", planned=False,
                       changed="2027-06-15T13:40:00.000Z"))
        self.assertEqual(rows(raw, SUMMER)[0][1], "2027-06-15 16:00")

    def test_planned_days_are_uk_days(self):
        got = rows(feed(inc("Buses replace late night trains between Bolton and Preston",
                            day("2027-06-15", offset="+01:00"), day("2027-06-16", "23:59", "+01:00"))), SUMMER)
        self.assertEqual([r[:2] for r in got], [["2027-06-15 22:00", "2027-06-16 02:00"], ["2027-06-16 22:00", "2027-06-17 02:00"]])
        # The same two days written in UTC (23:00 the evening before) are still the 15th and 16th.
        got2 = rows(feed(inc("Buses replace late night trains between Bolton and Preston",
                             "2027-06-14T23:00:00.000Z", "2027-06-16T22:59:00.000Z")), SUMMER)
        self.assertEqual([r[:2] for r in got2], [r[:2] for r in got])
        # Whole days written as UTC days in summer (01:00 to 00:59 UK time) are still just the 15th and 16th.
        got3 = rows(feed(inc("Buses replace late night trains between Bolton and Preston",
                             "2027-06-15T00:00:00.000Z", "2027-06-16T23:59:00.000Z")), SUMMER)
        self.assertEqual([r[:2] for r in got3], [r[:2] for r in got])
        whole3 = rows(feed(inc("No trains between Bolton and Preston", "2027-06-16T00:00:00.000Z", "2027-06-16T23:59:00.000Z")), SUMMER)
        self.assertEqual([r[:4] for r in whole3], [["2027-06-16 05:00", "2027-06-16 23:59", "bolton pstn pcity", 0.13]])
        whole = rows(feed(inc("No trains between Bolton and Preston", day("2027-06-16", offset="+01:00"),
                              day("2027-06-16", "23:59", "+01:00"))), SUMMER)
        self.assertEqual(whole[0][:2], ["2027-06-16 05:00", "2027-06-16 23:59"])
        # Just after midnight UK time (23:30 UTC) last night's row is still on.
        late = rows(feed(inc("Buses replace late night trains between Bolton and Preston",
                             day("2027-06-15", offset="+01:00"), day("2027-06-15", "23:59", "+01:00"))),
                    D.datetime(2027, 6, 15, 23, 30, tzinfo=core.UTC))
        self.assertEqual([r[:2] for r in late], [["2027-06-15 22:00", "2027-06-16 02:00"]])
        for r in got + whole + late:
            self.assertTrue(core.ROW_OK["TR"](r, core.uk(SUMMER).date()), r)


    def test_the_nights_the_clocks_change(self):
        # Clocks go forward at 01:00 on Sunday 28 March 2027 and back at 02:00 on Sunday 31 October 2027.
        for first, now, want in (
                ("2027-03-27", D.datetime(2027, 3, 27, 12, 0, tzinfo=core.UTC), ["2027-03-27 22:00", "2027-03-28 02:00"]),
                ("2027-10-30", D.datetime(2027, 10, 30, 11, 0, tzinfo=core.UTC), ["2027-10-30 22:00", "2027-10-31 02:00"])):
            offset = "+00:00" if first.startswith("2027-03") else "+01:00"
            got = rows(feed(inc("Buses replace late night trains between Bolton and Preston", day(first, offset=offset),
                                day(first, "23:59", offset))), now)
            self.assertEqual([r[:2] for r in got], [want])
            self.assertTrue(core.ROW_OK["TR"](got[0], core.uk(now).date()))
        # A live incident that starts in summer time and is read after the clocks went back.
        raw = feed(inc("No trains between Bolton and Preston", "2027-10-31T00:30:00.000+01:00", planned=False,
                       changed="2027-10-31T01:30:00.000Z"))
        self.assertEqual(rows(raw, D.datetime(2027, 10, 31, 2, 0, tzinfo=core.UTC))[0][:2], ["2027-10-31 00:30", "2027-10-31 03:00"])


class Words(unittest.TestCase):
    def test_message_is_the_summary_as_written(self):
        got = rows(feed(inc("  Buses replace trains  between Bolton &amp; Preston ", day("2026-12-30"), day("2026-12-30", "23:59"))))
        self.assertEqual(got[0][4], "Buses replace trains between Bolton & Preston")

    def test_train_is_always_in_the_message(self):
        got = rows(feed(inc("Line closed between Bolton and Preston", day("2026-12-30"), day("2026-12-30", "23:59"))))
        self.assertEqual(got[0][4], "Trains: Line closed between Bolton and Preston")

    def test_long_summary_is_cut_at_a_word(self):
        long = ("Major programme of improvements: buses replace trains between Bolton and Preston, and between Blackburn and "
                "Burnley Manchester Road from Saturday 9 January to Friday 5 February")
        got = rows(feed(inc(long, day("2026-12-30"), day("2026-12-30", "23:59"))))
        self.assertEqual(got[0][4], "Major programme of improvements: buses replace trains between Bolton and Preston, and between "
                                    "Blackburn and Burnley Manchester Road from...")
        self.assertLessEqual(len(got[0][4]), 140)
        # With "Trains: " in front it still fits.
        long2 = "Line closed " + "between Bolton and Preston and " * 6 + "Blackburn"
        msg = rows(feed(inc(long2, day("2026-12-30"), day("2026-12-30", "23:59"))))[0][4]
        self.assertTrue(msg.startswith("Trains: Line closed") and msg.endswith("...") and len(msg) <= 140, msg)

    def test_markup_never_reaches_the_site(self):
        got = rows(feed(inc("<b>No trains</b> between Bolton and <i>Preston</i>", day("2026-12-30"), day("2026-12-30", "23:59"))))
        self.assertEqual(got[0][4], "No trains between Bolton and Preston")


class Ranking(unittest.TestCase):
    def test_cap_of_ten_live_first(self):
        planned = [inc(f"Buses replace trains between Bolton and Preston, work {i:02d}", day("2026-12-30"), day("2026-12-30", "23:59"))
                   for i in range(12)]
        live = [inc("Disruption between Wigan Wallgate and Bolton", day("2026-12-29", "10:00"), planned=False),
                inc("No trains between Stockport and Manchester Piccadilly", day("2026-12-29", "11:00"), planned=False)]
        got = rows(feed(*planned, *live))
        self.assertEqual(len(got), 10)
        self.assertEqual([r[4] for r in got[:2]], ["No trains between Stockport and Manchester Piccadilly",
                                                   "Trains: Disruption between Wigan Wallgate and Bolton"])
        self.assertEqual([r[4][-2:] for r in got[2:]], ["%02d" % i for i in range(8)])

    def test_live_ties_newest_first(self):
        got = rows(feed(inc("No trains between Bolton and Preston", day("2026-12-29", "08:00"), planned=False),
                        inc("No trains between Rochdale and Manchester Victoria", day("2026-12-29", "11:00"), planned=False),
                        inc("Disruption at Stockport", day("2026-12-29", "11:30"), planned=False)))
        self.assertEqual([r[0][11:] for r in got], ["11:00", "08:00", "11:30"])


class BadInput(unittest.TestCase):
    def bad(self, raw):
        with self.assertRaises(core.Bad):
            M.RailIncidents().parse(raw, NOW)

    def test_not_the_feed(self):
        self.bad(b"")
        self.bad(b"   \n")
        self.bad(None)
        self.bad("<Incidents/>")                                   # text, not bytes
        self.bad(b"<!DOCTYPE html><html><head><title>Sign in</title></head><body>Please sign in</body></html>")
        self.bad(b"<html><body><h1>503 Service Unavailable</h1></body></html>")
        self.bad(b'{"error": "Invalid ApiKey"}')
        self.bad(b"Unauthorized")
        self.bad(feed()[:-40])                                      # cut off part way
        self.bad(feed().replace(b"Incidents", b"Stations"))         # another feed
        self.bad(b'<?xml version="1.0"?><!DOCTYPE Incidents [<!ENTITY a "aaaa">]><Incidents>&a;</Incidents>')

    def test_suspiciously_empty(self):
        self.bad((HEAD + "</Incidents>").encode())
        self.bad(feed(pad=M.MIN_INCIDENTS - 1))
        self.assertEqual(rows(feed(pad=M.MIN_INCIDENTS)), [])       # healthy, just nothing for us

    def test_odd_records(self):
        good = inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False)
        odd = [inc("No trains between Bolton and Preston", "yesterday", planned=False),
               inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), "soon", planned=False),
               inc("", day("2026-12-29", "09:15"), planned=False),
               inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False).replace("<Planned>false</Planned>", ""),
               inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False).replace("IncidentNumber", "Number")]
        # A few odd records are skipped quietly.
        self.assertEqual(len(rows(feed(good, *odd))), 1)
        # Mostly odd records means the feed has changed.
        self.bad(feed(good, *odd * 12, pad=M.MIN_INCIDENTS - 10))

    def test_impossible_dates_skip_one_record_not_the_whole_feed(self):
        good = inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False)
        for odd in (inc("No trains between Wigan Wallgate and Bolton", "0001-01-01T00:00:00.000+00:00", planned=False),
                    inc("No trains between Wigan Wallgate and Bolton", "0001-01-01T00:00:00.000+00:00", "9999-12-31T23:59:00.000+00:00"),
                    inc("No trains between Wigan Wallgate and Bolton", "9999-12-31T23:59:59.000-05:00", planned=False)):
            self.assertEqual([r[4] for r in rows(feed(good, odd))], ["No trains between Bolton and Preston"])
        # An end date far in the future is only a long closure.
        far = inc("No trains between Wigan Wallgate and Bolton", day("2026-12-29"), "9999-12-31T23:59:59.000+00:00")
        self.assertEqual(rows(feed(far)), [["2026-12-29 05:00", "2027-01-01 23:59", "wigan bolton", 0.13,
                                            "No trains between Wigan Wallgate and Bolton"]])

    def test_two_copies_of_one_incident(self):
        def copy(summary, version, cleared=False):
            return inc(summary, day("2026-12-29", "09:15"), planned=False, number="SAMEINCIDENT", cleared=cleared).replace(
                "<Version>20261229113000</Version>", f"<Version>{version}</Version>")
        old = copy("No trains between Bolton and Preston", "20261229100000")
        new = copy("Disruption between Bolton and Preston", "20261229113000")
        for raw in (feed(old, new), feed(new, old)):                 # the newer copy, whichever comes first
            self.assertEqual([r[4] for r in rows(raw)], ["Trains: Disruption between Bolton and Preston"])
        # Same version, but one copy says it is over: it is over, whichever comes first.
        over = copy("No trains between Bolton and Preston", "20261229100000", cleared=True)
        for raw in (feed(old, over), feed(over, old)):
            self.assertEqual(rows(raw), [])
        # Same version and two different summaries: always the same choice.
        other = copy("Major disruption between Bolton and Preston", "20261229100000")
        self.assertEqual(rows(feed(old, other)), rows(feed(other, old)))

    def test_byte_order_mark_is_fine(self):
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False))
        self.assertEqual(rows(b"\xef\xbb\xbf" + raw), rows(raw))

    def test_namespace_prefix_does_not_matter(self):
        raw = feed(inc("No trains between Bolton and Preston", day("2026-12-29", "09:15"), planned=False))
        plain = raw.replace(b' xmlns="http://nationalrail.co.uk/xml/incident"', b"").replace(b"com:", b"").replace(
            b' xmlns:com="http://nationalrail.co.uk/xml/common"', b"")
        self.assertEqual(rows(plain), rows(raw))
        self.assertEqual(len(rows(raw)), 1)


class Fetch(unittest.TestCase):
    KEY = "sample-key-0123456789"

    def setUp(self):
        self.calls = []
        self.real_get = M.get
        M.get = lambda url, headers=None, **kw: self.calls.append((url, headers)) or b"<Incidents/>"

    def tearDown(self):
        M.get = self.real_get

    def test_one_request_with_the_key_in_a_header(self):
        self.assertEqual(M.RailIncidents().fetch({"RAIL_INCIDENTS_KEY": self.KEY + "\n"}), b"<Incidents/>")
        self.assertEqual(self.calls, [(M.URL, {"x-apikey": self.KEY})])
        self.assertNotIn(self.KEY, M.URL)

    def test_address_can_be_changed(self):
        M.RailIncidents().fetch({"RAIL_INCIDENTS_KEY": self.KEY, "RAIL_INCIDENTS_URL": "https://example.org/feed.xml"})
        self.assertEqual(self.calls[0][0], "https://example.org/feed.xml")

    def test_no_request_without_a_proper_key_or_address(self):
        for env in ({}, {"RAIL_INCIDENTS_KEY": ""}, {"RAIL_INCIDENTS_KEY": "two words in it"},
                    {"RAIL_INCIDENTS_KEY": self.KEY, "RAIL_INCIDENTS_URL": "http://example.org/feed.xml"},
                    {"RAIL_INCIDENTS_KEY": self.KEY, "RAIL_INCIDENTS_URL": "https://example.org/a b"},
                    # the keyless copy on National Rail's own site is not licensed for this
                    {"RAIL_INCIDENTS_KEY": self.KEY, "RAIL_INCIDENTS_URL": "https://internal.nationalrail.co.uk/xml/5.0/incidents.xml"},
                    {"RAIL_INCIDENTS_KEY": self.KEY, "RAIL_INCIDENTS_URL": "https://www.NationalRail.co.uk:443/x"}):
            with self.assertRaises(IOError) as c:
                M.RailIncidents().fetch(env)
            self.assertNotIn(self.KEY, str(c.exception))
        self.assertEqual(self.calls, [])

    def test_key_never_in_an_error(self):
        def boom(url, headers=None, **kw):
            raise ValueError("Invalid header value b'%s'" % headers["x-apikey"])
        M.get = boom
        with self.assertRaises(IOError) as c:
            M.RailIncidents().fetch({"RAIL_INCIDENTS_KEY": self.KEY})
        self.assertNotIn(self.KEY, str(c.exception))

    def test_settings(self):
        s = M.RailIncidents()
        self.assertEqual((s.id, s.label, s.group, s.needs), ("rail_incidents", "Train disruption", "live", ("RAIL_INCIDENTS_KEY",)))


if __name__ == "__main__":
    unittest.main()
