"""Checks the planned motorway closures source against its saved sample and small made-up reports.

    python3 -m unittest auto.test_nh_planned -v
"""
import datetime as D
import io
import json
import unittest
import zipfile
from xml.sax.saxutils import escape

from . import core
from . import src_nh_planned as nh
from .src_nh_planned import NhPlanned

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)     # a Tuesday in winter (UK time = UTC)
SUMMER = D.datetime(2026, 7, 14, 10, 0, tzinfo=core.UTC)   # a Tuesday in British Summer Time (11:00 UK)

HEAD = ("Road number", "Direction", "Location", "Scheduled\nstart time", "Scheduled\nend time",
        "Closure details, including diversions")
LINE = [[-2.37, 53.485], [-2.35, 53.495]]                  # about a mile of the M60 near Worsley
MID = (53.49, -2.36)                                       # its middle
SCHEME = "M60 clockwise Jct 12 to Jct 13 - carriageway closure for drainage on behalf of National Highways"
WHERE = "M60 clockwise Jct 12 to Jct 13 carriageway closure"


def uk(y, m, d, hh=0, mm=0):
    """A UK wall-clock time, the way the report writes it."""
    return D.datetime(y, m, d, hh, mm)


def utc(y, m, d, hh=0, mm=0):
    return D.datetime(y, m, d, hh, mm, tzinfo=core.UTC)


def serial(t):
    """A date-time as an Excel number."""
    return repr((t - D.datetime(1899, 12, 30)) / D.timedelta(days=1))


def line(road, location, start, end, scheme=SCHEME, direction="Clockwise"):
    return (road, direction, location, start, end, "Overall Scheme Details: " + scheme)


def xlsx(rows, head=HEAD, days=1):
    """A small spreadsheet in the report's layout: a front page, then a table per day."""
    strings = []

    def cell(col, n, v):
        if v is None:
            return ""
        if isinstance(v, D.datetime):
            return f'<c r="{col}{n}"><v>{serial(v)}</v></c>'
        if isinstance(v, (int, float)):
            return f'<c r="{col}{n}"><v>{v}</v></c>'
        if v not in strings:
            strings.append(v)
        return f'<c r="{col}{n}" t="s"><v>{strings.index(v)}</v></c>'

    def sheet(lines):
        body = "".join(f'<row r="{n}">' + "".join(cell("ABCDEF"[i], n, v) for i, v in enumerate(vals)) + "</row>"
                       for n, vals in enumerate(lines, 1))
        return f'<worksheet xmlns="{nh._MAIN[1:-1]}"><sheetData>{body}</sheetData></worksheet>'

    sheets = [sheet([("Total closure report",)])]
    for d in range(days):
        table = [("Daily closure report",)] + ([head] if head else []) + (list(rows) if d == 0 else [])
        sheets.append(sheet(table))
    names = ["Front page"] + ["Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Monday"][:days]
    book = (f'<workbook xmlns="{nh._MAIN[1:-1]}" xmlns:r="{nh._DOCREL[1:-1]}"><sheets>'
            + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, 1))
            + "</sheets></workbook>")
    rels = (f'<Relationships xmlns="{nh._PKGREL[1:-1]}">'
            + "".join(f'<Relationship Id="rId{i}" Type="t" Target="worksheets/sheet{i}.xml"/>'
                      for i in range(1, len(sheets) + 1)) + "</Relationships>")
    shared = (f'<sst xmlns="{nh._MAIN[1:-1]}">' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/workbook.xml", book)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/sharedStrings.xml", shared)
        for i, s in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", s)
    return out.getvalue()


def feature(start, end, scheme=SCHEME, road="M60", coords=LINE):
    kind = "MultiLineString" if isinstance(coords[0][0], list) else "LineString"
    return {"type": "Feature", "geometry": {"type": kind, "coordinates": coords},
            "properties": {"description": scheme, "road_number": road,
                           "scheduledplannedstartdate": int(start.timestamp() * 1000),
                           "scheduledplannedenddate": int(end.timestamp() * 1000)}}


def geo(features):
    return json.dumps({"type": "FeatureCollection", "features": features}).encode()


def roads(rows, features, now=NOW):
    return NhPlanned().parse({"xlsx": xlsx(rows), "geo": geo(features)}, now)["ROADS"]


# One night next week, used by many tests: Monday 4 January 2027, 9pm to 6am.
NIGHT = (uk(2027, 1, 4, 21), uk(2027, 1, 5, 6))
NIGHT_UTC = (utc(2027, 1, 4, 21), utc(2027, 1, 5, 6))
# A closure elsewhere in England tonight: every real report has some, and they never match our area.
ELSEWHERE = line("M1", "M1 northbound Jct 13 entry slip road closure", uk(2026, 12, 29, 22), uk(2026, 12, 30, 5),
                 scheme="M1 northbound Jct 13 to Jct 14", direction="Northbound")
# The same for the other dates used below, so the report never looks out of date.
ELSEWHERE_OCT = line("M1", "M1 northbound Jct 13 entry slip road closure", uk(2026, 10, 26, 22), uk(2026, 10, 27, 5),
                     scheme="M1 northbound Jct 13 to Jct 14", direction="Northbound")
ELSEWHERE_JUL = line("M1", "M1 northbound Jct 13 entry slip road closure", uk(2026, 7, 16, 22), uk(2026, 7, 17, 5),
                     scheme="M1 northbound Jct 13 to Jct 14", direction="Northbound")


class Sample(unittest.TestCase):
    """The saved real report and map layer, fetched on 29 December 2026."""

    def setUp(self):
        self.src = NhPlanned()
        self.out = self.src.parse(self.src.sample(), NOW)
        self.rows = self.out["ROADS"]

    def test_exact_rows(self):
        self.assertEqual(self.rows, [
            ["M65 westbound closed at J1 between the exit and entry slip roads overnight Mon 4 Jan, 9pm to 5am",
             53.716, -2.661, 5, "2027-01-04", "2027-01-05"],
            ["M65 eastbound closed J7 to J8 overnight Mon 4 Jan, 9pm to 5am",
             53.774, -2.361, 6, "2027-01-04", "2027-01-05"],
            ["M57 J1 northbound entry and southbound exit slip roads closed day and night until 31 Jan",
             53.401, -2.811, 6, "2026-01-01", "2027-01-31"],
            ["M62 eastbound J20 exit slip road closed overnight Mon 4 Jan, 9pm to 6am",
             53.586, -2.162, 3, "2027-01-04", "2027-01-05"],
            ["M602 J2 entry and exit slip roads closed eastbound and westbound overnight Mon 4 Jan, 9pm to 6am",
             53.486, -2.327, 3, "2027-01-04", "2027-01-05"],
            ["M56 eastbound link road to A34 northbound closed overnight Mon 4 Jan, 9pm to 6am",
             53.399, -2.231, 3, "2027-01-04", "2027-01-05"],
            ["M6 J25 northbound exit and southbound entry slip roads closed overnight Mon 4 Jan, 9pm to 6am",
             53.508, -2.66, 4, "2027-01-04", "2027-01-05"],
            ["M65 eastbound J3 exit slip road closed overnight Mon 4 Jan, 9pm to 5am",
             53.716, -2.568, 5, "2027-01-04", "2027-01-05"],
        ])

    def test_every_row_passes_the_site_checks(self):
        today = core.uk(NOW).date()
        self.assertTrue(self.rows)
        for r in self.rows:
            self.assertTrue(core.ROW_OK["ROADS"](r, today), r)
            self.assertTrue(nh.places.in_box(r[1], r[2]), r)
            self.assertLessEqual(len(r[0]), 140)
            self.assertRegex(r[0], r"\d(am|pm)|midnight|midday|day and night", r)   # the hours are in the words
        self.assertLessEqual(len(self.rows), nh.MAX_ROWS)

    def test_same_input_same_output(self):
        again = NhPlanned().parse(NhPlanned().sample(), NOW)
        self.assertEqual(core.key(self.out), core.key(again))

    def test_every_row_reaches_an_area_the_site_covers(self):
        from . import places
        for r in self.rows:
            nearest = min(places.miles((r[1], r[2]), p) for p in places.ZONE_LL.values())
            self.assertLessEqual(nearest, r[3], r)
            self.assertLessEqual(r[3], 6, r)

    def test_closures_outside_our_area_are_left_out(self):
        text = " ".join(r[0] for r in self.rows)
        for road in ("M1 ", "M25", "A38", "M69", "M6 southbound J17", "J34", "J28"):
            self.assertNotIn(road, text)

    def test_slip_roads_inside_a_closed_stretch_are_not_repeated(self):
        # The report lists M65 J7 entry and J8 exit slips as well as the J7 to J8 carriageway.
        self.assertEqual([r[0] for r in self.rows if "M65 eastbound" in r[0] and ("J7" in r[0] or "J8" in r[0])],
                         ["M65 eastbound closed J7 to J8 overnight Mon 4 Jan, 9pm to 5am"])

    def test_row_on_a_different_road_from_its_scheme_is_left_out(self):
        # "A666 Southbound Jct 3 entry slip" sits under an M61 scheme: the point would be a guess.
        self.assertFalse([r for r in self.rows if "A666" in r[0]])
        self.assertEqual(self.out["_notes"], ["left out, not on the same road as its works scheme: "
                                              "A666 Southbound Jct 3 entry slip road closure"])

    def test_hand_made_row_about_the_same_slip_roads_wins(self):
        data = {"ROADS": [["M57 junction 1 slip roads are closed until 31 January. Allow extra time",
                           53.397, -2.803, 6, "2026-09-02", "2027-01-31"]]}
        before = core.key(data["ROADS"][0])
        state, notes = core.blank_state(), []
        core.apply_list(data, state, "nh_planned", "ROADS", self.rows, NOW, notes)
        self.assertEqual(core.key(data["ROADS"][0]), before)
        self.assertEqual(len(data["ROADS"]), len(self.rows))          # one hand-made + ours without the M57 row
        self.assertFalse([r for r in state["sources"]["nh_planned"]["rows"]["ROADS"] if r[0].startswith("M57")])

    def test_later_in_the_week_finished_nights_go(self):
        # Monday 4 January, 8am: Sunday night's A56 closure is over, Monday night's are still to come.
        rows = NhPlanned().parse(NhPlanned().sample(), utc(2027, 1, 4, 8))["ROADS"]
        self.assertFalse([r for r in rows if r[0].startswith("A56")])
        self.assertTrue([r for r in rows if r[0].startswith("M65 eastbound closed J7 to J8")])

    def test_old_report_is_refused(self):
        with self.assertRaises(core.Bad):
            NhPlanned().parse(NhPlanned().sample(), utc(2027, 1, 20, 12))


class Times(unittest.TestCase):
    def test_summer_time_row(self):
        # The report says 21:00 UK time; the map layer says 20:00 UTC. Same moment in July.
        rows = roads([line("M60", WHERE, uk(2026, 7, 14, 21), uk(2026, 7, 15, 6))],
                     [feature(utc(2026, 7, 14, 20), utc(2026, 7, 15, 5))], SUMMER)
        self.assertEqual(rows, [["M60 clockwise closed J12 to J13 overnight Tue 14 Jul, 9pm to 6am",
                                 MID[0], MID[1], 5, "2026-07-14", "2026-07-15"]])
        self.assertTrue(core.ROW_OK["ROADS"](rows[0], core.uk(SUMMER).date()))

    def test_summer_time_join_uses_uk_time_for_the_report(self):
        report = [line("M60", WHERE, uk(2026, 7, 14, 22), uk(2026, 7, 14, 23))]
        # 21:00-22:00 UTC is 22:00-23:00 in the UK: the same hour, so it joins.
        rows = roads(report, [feature(utc(2026, 7, 14, 21), utc(2026, 7, 14, 22))], SUMMER)
        self.assertEqual([r[0] for r in rows], ["M60 clockwise closed J12 to J13 Tue 14 Jul, 10pm to 11pm"])
        # 22:00-23:00 UTC is an hour later in the UK: a different closure, so nothing is published.
        self.assertEqual(roads(report, [feature(utc(2026, 7, 14, 22), utc(2026, 7, 14, 23))], SUMMER), [])

    def test_winter_join(self):
        report = [line("M60", WHERE, uk(2026, 12, 29, 21), uk(2026, 12, 29, 22))]
        self.assertEqual(len(roads(report, [feature(utc(2026, 12, 29, 21), utc(2026, 12, 29, 22))])), 1)
        self.assertEqual(roads(report, [feature(utc(2026, 12, 29, 20), utc(2026, 12, 29, 21))]), [])

    def test_summer_time_current_closure_is_not_dropped_early(self):
        # 00:30 UTC on 15 July is 01:30 in the UK: a closure until 06:00 UK is still on.
        rows = roads([line("M60", WHERE, uk(2026, 7, 14, 21), uk(2026, 7, 15, 6))],
                     [feature(utc(2026, 7, 14, 20), utc(2026, 7, 15, 5))], utc(2026, 7, 15, 0, 30))
        self.assertEqual([r[4:] for r in rows], [["2026-07-14", "2026-07-15"]])
        # 05:30 UTC is 06:30 in the UK: finished.
        self.assertEqual(roads([line("M60", WHERE, uk(2026, 7, 14, 21), uk(2026, 7, 15, 6)),
                                line("M60", WHERE, uk(2026, 7, 16, 21), uk(2026, 7, 17, 6), scheme="Another scheme")],
                               [feature(utc(2026, 7, 14, 20), utc(2026, 7, 15, 5))], utc(2026, 7, 15, 5, 30)), [])

    def test_one_minute_to_the_hour_is_read_as_the_hour(self):
        # The report writes 04:59:59 for 5am.
        rows = roads([line("M60", WHERE, uk(2027, 1, 4, 20, 59), uk(2027, 1, 5, 4, 59))],
                     [feature(utc(2027, 1, 4, 21), utc(2027, 1, 5, 5))])
        self.assertEqual([r[0] for r in rows], ["M60 clockwise closed J12 to J13 overnight Mon 4 Jan, 9pm to 5am"])

    def test_excel_numbers(self):
        self.assertEqual(nh._local_time("46391.875", False), uk(2027, 1, 4, 21))
        self.assertEqual(nh._local_time("46362.999305555597", False), uk(2026, 12, 7, 0, 0))   # 23:59 on the 6th
        self.assertEqual(nh._local_time("44929", True), uk(2027, 1, 4) + D.timedelta(days=0))  # 1904 calendar
        for bad in (None, "", "soon", "12", "999999"):
            self.assertIsNone(nh._local_time(bad, False))

    def test_wording_of_hours(self):
        now = uk(2026, 12, 29, 12)
        w = lambda *nights: nh.when(list(nights), now)
        self.assertEqual(w((uk(2027, 1, 4, 21), uk(2027, 1, 5, 6))), "overnight Mon 4 Jan, 9pm to 6am")
        self.assertEqual(w((uk(2027, 1, 4, 21, 30), uk(2027, 1, 5, 5, 30))), "overnight Mon 4 Jan, 9:30pm to 5:30am")
        self.assertEqual(w((uk(2027, 1, 4, 10), uk(2027, 1, 4, 15))), "Mon 4 Jan, 10am to 3pm")
        self.assertEqual(w((uk(2027, 1, 4, 20), uk(2027, 1, 5, 0))), "Mon 4 Jan, 8pm to midnight")
        self.assertEqual(w((uk(2027, 1, 4, 0), uk(2027, 1, 4, 5))), "early Mon 4 Jan, midnight to 5am")
        self.assertEqual(w((uk(2027, 1, 4, 9), uk(2027, 1, 4, 12))), "Mon 4 Jan, 9am to midday")
        self.assertEqual(w((uk(2027, 1, 4, 21), uk(2027, 1, 5, 6)), (uk(2027, 1, 5, 21), uk(2027, 1, 6, 6)),
                           (uk(2027, 1, 6, 21), uk(2027, 1, 7, 6))), "each night Mon 4 to Wed 6 Jan, 9pm to 6am")
        self.assertEqual(w((uk(2026, 12, 31, 21), uk(2027, 1, 1, 6)), (uk(2027, 1, 1, 21), uk(2027, 1, 2, 6))),
                         "each night Thu 31 Dec to Fri 1 Jan, 9pm to 6am")
        # Long closures.
        self.assertEqual(w((uk(2026, 9, 2, 20), uk(2027, 1, 31, 6))), "day and night until 31 Jan")
        self.assertEqual(w((uk(2026, 9, 2, 20), uk(2026, 12, 31, 5))), "until 5am Thu 31 Dec")
        self.assertEqual(w((uk(2026, 9, 2, 20), uk(2027, 1, 1, 0))), "until the end of Thu 31 Dec")
        self.assertEqual(w((uk(2027, 1, 1, 21), uk(2027, 1, 4, 5))), "from 9pm Fri 1 Jan until 5am Mon 4 Jan")
        self.assertEqual(w((uk(2027, 1, 4, 21), uk(2027, 3, 31, 5))), "day and night from 9pm Mon 4 Jan until 31 Mar")
        self.assertEqual(w((uk(2026, 9, 2, 20), uk(2028, 6, 1, 6))), "day and night until 1 Jun 2028")
        # A far-off end at midnight (the report writes 23:59): the last closed day is the one before.
        self.assertEqual(w((uk(2026, 9, 2, 20), uk(2027, 2, 1, 0))), "day and night until the end of 31 Jan")
        self.assertEqual(w((uk(2026, 9, 2, 20), uk(2028, 1, 1, 0))), "day and night until the end of 31 Dec 2027")


    def test_night_the_clocks_go_back(self):
        # Sunday 25 October 2026: 9pm Saturday is 20:00 UTC, 6am Sunday is 06:00 UTC.
        report = [line("M60", WHERE, uk(2026, 10, 24, 21), uk(2026, 10, 25, 6)), ELSEWHERE_OCT]
        feats = [feature(utc(2026, 10, 24, 20), utc(2026, 10, 25, 6))]
        want = [["M60 clockwise closed J12 to J13 overnight Sat 24 Oct, 9pm to 6am",
                 MID[0], MID[1], 5, "2026-10-24", "2026-10-25"]]
        self.assertEqual(roads(report, feats, utc(2026, 10, 24, 10)), want)
        self.assertEqual(roads(report, feats, utc(2026, 10, 25, 5, 30)), want)      # 05:30 UK, still closed
        self.assertEqual(roads(report, feats, utc(2026, 10, 25, 6, 30)), [])        # 06:30 UK, over
        # A map feature for the hour before (19:00 to 20:00 UTC, which ends at 9pm UK) is another closure.
        self.assertEqual(roads(report, [feature(utc(2026, 10, 24, 19), utc(2026, 10, 24, 20))],
                               utc(2026, 10, 24, 10)), [])

    def test_night_the_clocks_go_forward(self):
        # Sunday 28 March 2027: 9pm Saturday is 21:00 UTC, 6am Sunday is 05:00 UTC.
        report = [line("M60", WHERE, uk(2027, 3, 27, 21), uk(2027, 3, 28, 6))]
        feats = [feature(utc(2027, 3, 27, 21), utc(2027, 3, 28, 5))]
        want = [["M60 clockwise closed J12 to J13 overnight Sat 27 Mar, 9pm to 6am",
                 MID[0], MID[1], 5, "2027-03-27", "2027-03-28"]]
        self.assertEqual(roads(report, feats, utc(2027, 3, 27, 10)), want)
        self.assertEqual(roads(report, feats, utc(2027, 3, 28, 4, 30)), want)       # 05:30 UK, still closed
        self.assertEqual(roads(report + [line("M60", WHERE, uk(2027, 3, 29, 21), uk(2027, 3, 30, 6), scheme="x")],
                               feats, utc(2027, 3, 28, 5, 30)), [])                 # 06:30 UK, over

    def test_summer_time_today_is_the_uk_day(self):
        # 23:30 UTC on 14 July is already 15 July in the UK, so the week runs 15 to 21 July.
        late = utc(2026, 7, 14, 23, 30)
        rows = roads([line("M60", WHERE, uk(2026, 7, 21, 21), uk(2026, 7, 22, 6))],
                     [feature(utc(2026, 7, 21, 20), utc(2026, 7, 22, 5))], late)
        self.assertEqual(rows, [["M60 clockwise closed J12 to J13 overnight Tue 21 Jul, 9pm to 6am",
                                 MID[0], MID[1], 5, "2026-07-21", "2026-07-22"]])
        self.assertTrue(core.ROW_OK["ROADS"](rows[0], core.uk(late).date()))
        self.assertEqual(roads([line("M60", WHERE, uk(2026, 7, 22, 21), uk(2026, 7, 23, 6)), ELSEWHERE_JUL],
                               [feature(utc(2026, 7, 22, 20), utc(2026, 7, 23, 5))], late), [])
        # The night in progress keeps its start day, and its last day is the UK day it ends.
        rows = roads([line("M60", WHERE, uk(2026, 7, 14, 21), uk(2026, 7, 15, 6))],
                     [feature(utc(2026, 7, 14, 20), utc(2026, 7, 15, 5))], late)
        self.assertEqual([r[4:] for r in rows], [["2026-07-14", "2026-07-15"]])
        self.assertTrue(core.ROW_OK["ROADS"](rows[0], core.uk(late).date()))

    def test_closure_running_past_midday_is_not_called_overnight(self):
        # "overnight, 8pm to 2pm" would be misread, so both days are spelled out.
        now = uk(2026, 12, 29, 12)
        self.assertEqual(nh.when([(uk(2027, 1, 2, 20), uk(2027, 1, 3, 14))], now),
                         "from 8pm Sat 2 Jan until 2pm Sun 3 Jan")
        self.assertEqual(nh.when([(uk(2027, 1, 2, 20), uk(2027, 1, 3, 11, 30))], now),
                         "overnight Sat 2 Jan, 8pm to 11:30am")
        self.assertEqual(nh.when([(uk(2027, 1, 2, 2), uk(2027, 1, 2, 18))], now), "early Sat 2 Jan, 2am to 6pm")
        # Two such closures on following days are not merged into "each night".
        report = [line("M60", WHERE, uk(2027, 1, d, 20), uk(2027, 1, d + 1, 14)) for d in (2, 3)]
        feats = [feature(utc(2027, 1, d, 20), utc(2027, 1, d + 1, 14)) for d in (2, 3)]
        self.assertEqual([r[0] for r in roads(report, feats)],
                         ["M60 clockwise closed J12 to J13 from 8pm Sat 2 Jan until 2pm Sun 3 Jan",
                          "M60 clockwise closed J12 to J13 from 8pm Sun 3 Jan until 2pm Mon 4 Jan"])

    def test_early_morning_closure_is_on_its_own_day(self):
        rows = roads([line("M60", WHERE, uk(2027, 1, 4, 0), uk(2027, 1, 4, 5))],
                     [feature(utc(2027, 1, 4, 0), utc(2027, 1, 4, 5))])
        self.assertEqual(rows, [["M60 clockwise closed J12 to J13 early Mon 4 Jan, midnight to 5am",
                                 MID[0], MID[1], 5, "2027-01-04", "2027-01-04"]])

    def test_closure_ending_at_midnight_ends_that_day(self):
        rows = roads([line("M60", WHERE, uk(2026, 12, 29, 20), uk(2026, 12, 29, 23, 59))],
                     [feature(utc(2026, 12, 29, 20), utc(2026, 12, 30, 0))], utc(2026, 12, 29, 23, 50))
        self.assertEqual(rows, [["M60 clockwise closed J12 to J13 Tue 29 Dec, 8pm to midnight",
                                 MID[0], MID[1], 5, "2026-12-29", "2026-12-29"]])


class Merging(unittest.TestCase):
    def test_three_nights_in_a_row_become_one_row(self):
        report, feats = [], []
        for d in (4, 5, 6):
            report.append(line("M60", WHERE, uk(2027, 1, d, 21), uk(2027, 1, d + 1, 6)))
            feats.append(feature(utc(2027, 1, d, 21), utc(2027, 1, d + 1, 6)))
        self.assertEqual(roads(report, feats, utc(2027, 1, 3, 12)),
                         [["M60 clockwise closed J12 to J13 each night Mon 4 to Wed 6 Jan, 9pm to 6am",
                           MID[0], MID[1], 5, "2027-01-04", "2027-01-07"]])

    def test_a_gap_keeps_nights_apart(self):
        report, feats = [], []
        for d in (4, 5, 7):
            report.append(line("M60", WHERE, uk(2027, 1, d, 21), uk(2027, 1, d + 1, 6)))
            feats.append(feature(utc(2027, 1, d, 21), utc(2027, 1, d + 1, 6)))
        self.assertEqual([r[0] for r in roads(report, feats, utc(2027, 1, 3, 12))],
                         ["M60 clockwise closed J12 to J13 each night Mon 4 to Tue 5 Jan, 9pm to 6am",
                          "M60 clockwise closed J12 to J13 overnight Thu 7 Jan, 9pm to 6am"])

    def test_different_hours_are_not_merged(self):
        report = [line("M60", WHERE, uk(2027, 1, 4, 21), uk(2027, 1, 5, 6)),
                  line("M60", WHERE, uk(2027, 1, 5, 22), uk(2027, 1, 6, 5))]
        feats = [feature(utc(2027, 1, 4, 21), utc(2027, 1, 5, 6)), feature(utc(2027, 1, 5, 22), utc(2027, 1, 6, 5))]
        self.assertEqual(len(roads(report, feats, utc(2027, 1, 3, 12))), 2)

    def test_long_closure_repeated_on_every_sheet_is_one_row(self):
        row = line("M57", "M57 Southbound Jct 1 exit slip road closure", uk(2026, 9, 2, 20), uk(2027, 1, 31, 6),
                   scheme="M57 southbound J1 exit slip closure", direction="Southbound")
        nearly = line("M57", "M57 Southbound Jct 1 exit slip road closure", uk(2026, 9, 2, 19, 59), uk(2027, 1, 31, 6),
                      scheme="M57 southbound J1 exit slip closure", direction="Southbound")
        feats = [feature(utc(2026, 9, 2, 19), utc(2027, 1, 31, 6), scheme="M57 southbound J1 exit slip closure", road="M57")]
        self.assertEqual(roads([row, row, nearly, ELSEWHERE], feats),
                         [["M57 southbound J1 exit slip road closed day and night until 31 Jan",
                           MID[0], MID[1], 3, "2026-09-02", "2027-01-31"]])

    def test_slip_roads_at_one_junction_become_one_line(self):
        s = "M602 both directions Jct 2 - carriageway closure for construction"
        report = [line("M602", f"M602 {way} Jct 2 {slip} slip road closure", *NIGHT, scheme=s, direction=way)
                  for way in ("Eastbound", "Westbound") for slip in ("entry", "exit")]
        rows = roads(report, [feature(*NIGHT_UTC, scheme=s, road="M602")])
        self.assertEqual([r[0] for r in rows],
                         ["M602 J2 entry and exit slip roads closed eastbound and westbound overnight Mon 4 Jan, 9pm to 6am"])
        self.assertEqual(rows[0][3], 3)

    def test_both_directions_of_a_stretch_become_one_line(self):
        s = "M62 both directions J20 to J21 - carriageway closure for barriers"
        report = [line("M62", "M62 eastbound Jct 20 to Jct 21 carriageway closure", *NIGHT, scheme=s),
                  line("M62", "M62 westbound Jct 21 to Jct 20 carriageway closure", *NIGHT, scheme=s)]
        rows = roads(report, [feature(*NIGHT_UTC, scheme=s, road="M62")])
        self.assertEqual([r[0] for r in rows], ["M62 closed both ways J20 to J21 overnight Mon 4 Jan, 9pm to 6am"])

    def test_closed_stretch_swallows_its_own_slip_roads_only(self):
        s = "M65 Eastbound and Westbound Jct 7 to 8 - Carriageway Closure for Horticulture"
        report = [line("M65", "M65 eastbound Jct 7 to 8 carriageway closure", *NIGHT, scheme=s),
                  line("M65", "M65 Eastbound Jct 7 entry slip road closure", *NIGHT, scheme=s),
                  line("M65", "M65 westbound jct 8 entry slip road closure", *NIGHT, scheme=s)]
        self.assertEqual([r[0] for r in roads(report, [feature(*NIGHT_UTC, scheme=s, road="M65")])],
                         ["M65 eastbound closed J7 to J8 overnight Mon 4 Jan, 9pm to 6am",
                          "M65 westbound J8 entry slip road closed overnight Mon 4 Jan, 9pm to 6am"])

    def test_only_the_slip_roads_a_closed_stretch_shuts_are_dropped(self):
        s = "M65 Eastbound and Westbound Jct 6 to 9 - Carriageway Closure for Horticulture"
        slip = lambda j, kind: line("M65", f"M65 eastbound Jct {j} {kind} slip road closure", *NIGHT, scheme=s)
        stretch = line("M65", "M65 eastbound Jct 7 to 8 carriageway closure", *NIGHT, scheme=s)
        feats = [feature(*NIGHT_UTC, scheme=s, road="M65")]
        tail = " overnight Mon 4 Jan, 9pm to 6am"
        # The way on at the start and the way off at the end are part of the closed stretch.
        self.assertEqual([r[0] for r in roads([stretch, slip(7, "entry"), slip(8, "exit")], feats)],
                         ["M65 eastbound closed J7 to J8" + tail])
        # The way off before it, the way on after it, and a junction further along are closures of their own.
        self.assertEqual([r[0] for r in roads([stretch, slip(7, "exit")], feats)],
                         ["M65 eastbound closed J7 to J8" + tail, "M65 eastbound J7 exit slip road closed" + tail])
        self.assertEqual([r[0] for r in roads([stretch, slip(8, "entry")], feats)],
                         ["M65 eastbound closed J7 to J8" + tail, "M65 eastbound J8 entry slip road closed" + tail])
        self.assertEqual([r[0] for r in roads([stretch, slip(9, "exit")], feats)],
                         ["M65 eastbound closed J7 to J8" + tail, "M65 eastbound J9 exit slip road closed" + tail])
        # Different hours: the slip road is not swallowed either.
        other = line("M65", "M65 eastbound Jct 7 entry slip road closure", uk(2027, 1, 4, 20), uk(2027, 1, 5, 6), scheme=s)
        self.assertEqual(len(roads([stretch, other], feats)), 2)

    def test_slip_road_closed_one_way_is_never_called_both_directions(self):
        s = "M60 both directions Jct 12 - carriageway closure for construction"
        report = [line("M60", "M60 both directions Jct 12 exit slip road closure", *NIGHT, scheme=s),
                  line("M60", "M60 clockwise Jct 12 entry slip road closure", *NIGHT, scheme=s)]
        self.assertEqual(sorted(r[0] for r in roads(report, [feature(*NIGHT_UTC, scheme=s)])),
                         ["M60 J12 exit slip roads closed in both directions overnight Mon 4 Jan, 9pm to 6am",
                          "M60 clockwise J12 entry slip road closed overnight Mon 4 Jan, 9pm to 6am"])
        self.assertIsNone(nh.slips_text("M60", "J12", {("both directions", "exit"), ("clockwise", "entry")}))

    def test_closure_listed_under_two_schemes_is_found_through_either(self):
        # The first listing's scheme is not on the map; the second one's is. One row, not none.
        report = [line("M60", WHERE, *NIGHT, scheme="M60 clockwise Jct 12 to Jct 13 - a scheme that is not on the map"),
                  line("M60", WHERE, *NIGHT), line("M60", WHERE, *NIGHT)]
        self.assertEqual([r[0] for r in roads(report, [feature(*NIGHT_UTC)])],
                         ["M60 clockwise closed J12 to J13 overnight Mon 4 Jan, 9pm to 6am"])

    def test_order_of_the_map_features_does_not_matter(self):
        src = NhPlanned()
        raw = src.sample()
        doc = json.loads(raw["geo"])
        want = src.parse(raw, NOW)
        for step in (1, 7, 31):
            feats = doc["features"][::-1] if step == 1 else doc["features"][step:] + doc["features"][:step]
            again = src.parse({"xlsx": raw["xlsx"], "geo": json.dumps(dict(doc, features=feats)).encode()}, NOW)
            self.assertEqual(core.key(again), core.key(want))

    def test_point_is_the_middle_of_all_the_scheme_lines(self):
        two = [[[-2.40, 53.48], [-2.38, 53.48]], [[-2.34, 53.50], [-2.32, 53.50]]]
        rows = roads([line("M60", WHERE, *NIGHT)], [feature(*NIGHT_UTC, coords=two)])
        self.assertEqual(rows[0][1:3], [53.49, -2.36])


class LeftOut(unittest.TestCase):
    def one(self, location=WHERE, road="M60", start=NIGHT[0], end=NIGHT[1], scheme=SCHEME, feats=None, now=NOW):
        feats = [feature(*NIGHT_UTC)] if feats is None else feats
        return roads([line(road, location, start, end, scheme=scheme), ELSEWHERE], feats, now)

    def test_the_plain_case_is_published(self):
        self.assertEqual(self.one(), [["M60 clockwise closed J12 to J13 overnight Mon 4 Jan, 9pm to 6am",
                                       MID[0], MID[1], 5, "2027-01-04", "2027-01-05"]])

    def test_scheme_not_on_the_map(self):
        self.assertEqual(self.one(scheme="M60 clockwise Jct 12 to Jct 13 - carriageway closure for something else"), [])

    def test_scheme_on_the_map_but_another_night(self):
        self.assertEqual(self.one(feats=[feature(utc(2027, 1, 5, 21), utc(2027, 1, 6, 6))]), [])

    def test_scheme_on_another_road(self):
        other = "Both directions Jct 12 to Jct 13 - carriageway closure for drainage"
        self.assertEqual(self.one(feats=[feature(*NIGHT_UTC, road="M61", scheme=other)], scheme=other), [])
        # ...but a scheme that names the road in its text is fine, whatever the layer's road column says.
        self.assertEqual(len(self.one(feats=[feature(*NIGHT_UTC, road="M61")])), 1)

    def test_point_outside_our_area(self):
        cheshire = [[-2.37, 53.10], [-2.35, 53.11]]
        self.assertEqual(self.one(feats=[feature(*NIGHT_UTC, coords=cheshire)]), [])

    def test_scheme_too_spread_out_for_one_point(self):
        long_way = [[-2.70, 53.49], [-2.30, 53.49]]        # about 16 miles
        self.assertEqual(self.one(feats=[feature(*NIGHT_UTC, coords=long_way)]), [])

    def test_already_finished(self):
        self.assertEqual(self.one(start=uk(2026, 12, 28, 21), end=uk(2026, 12, 29, 6),
                                  feats=[feature(utc(2026, 12, 28, 21), utc(2026, 12, 29, 6))]), [])

    def test_more_than_a_week_away(self):
        feats = [feature(utc(2027, 1, 5, 21), utc(2027, 1, 6, 6))]
        self.assertEqual(self.one(start=uk(2027, 1, 5, 21), end=uk(2027, 1, 6, 6), feats=feats), [])
        # Monday 4 January is the seventh day from Tuesday 29 December: still in.
        self.assertEqual(len(self.one()), 1)

    def test_wording_that_is_not_a_full_closure_of_the_road(self):
        for location in ("M60 clockwise lay-by closure", "M60 clockwise Birch Services",
                         "M60 clockwise Jct 12 to Jct 13 lane closure", "M60 Jct 12 roundabout partial closure",
                         "M60 clockwise Jct 12 entry slip road closure from EA link road",
                         "Worsley Road closed", "M60 clockwise"):
            out = NhPlanned().parse({"xlsx": xlsx([line("M60", location, *NIGHT)]), "geo": geo([feature(*NIGHT_UTC)])}, NOW)
            self.assertEqual(out["ROADS"], [], location)
            # The maintainer is told, because this one did match a scheme in our area.
            self.assertEqual(len(out["_notes"]), 1, location)

    def test_wording_that_weakens_or_withdraws_the_closure(self):
        # None of these may be published as a plain full closure.
        for location in (WHERE + " CANCELLED", WHERE + " - cancelled", WHERE + " (cancelled)", "CANCELLED " + WHERE,
                         WHERE + " TBC", WHERE + " to be confirmed", WHERE + " (provisional)", WHERE + " standby night",
                         WHERE + " no longer required", WHERE + " - postponed", WHERE + " (weather permitting)",
                         WHERE + " - lane 3 only", WHERE + " (lanes 1 and 2 only)", WHERE + " with contraflow",
                         "M60 clockwise Jct 12 to Jct 13 lane 1 carriageway closure",
                         "M60 clockwise Jct 12 to Jct 13 narrow lanes carriageway closure",
                         "M60 clockwise Jct 12 to Jct 13 carriageway closure (rolling road block)",
                         "M60 clockwise Jct 12 exit slip road closure (nearside lane only)",
                         "M60 clockwise Jct 12 exit slip road closure - postponed",
                         "M60 clockwise Jct 12 exit slip road closure (see note)"):
            out = NhPlanned().parse({"xlsx": xlsx([line("M60", location, *NIGHT)]), "geo": geo([feature(*NIGHT_UTC)])}, NOW)
            self.assertEqual(out["ROADS"], [], location)
            self.assertEqual(len(out["_notes"]), 1, location)
            self.assertIsNone(nh.read_location(location), location)

    def test_details_too_vague_to_join(self):
        # Blank or one-word scheme details would match a blank or one-word map description.
        for scheme in ("", "-", "Roadworks", "M60 works"):
            self.assertEqual(self.one(scheme=scheme, feats=[feature(*NIGHT_UTC, scheme=scheme or "-")]), [], scheme)

    def test_road_column_disagrees_with_the_location(self):
        self.assertEqual(self.one(road="M62"), [])

    def test_message_too_long_is_dropped_not_cut(self):
        location = ("M60 clockwise Worsley Braided Interchange North End to Simister Island Interchange South End "
                    "carriageway closure")
        report, feats = [], []
        for d in (4, 5):
            report.append(line("M60", location, uk(2027, 1, d, 21, 30), uk(2027, 1, d + 1, 5, 30)))
            feats.append(feature(utc(2027, 1, d, 21, 30), utc(2027, 1, d + 1, 5, 30)))
        self.assertEqual(roads(report, feats, utc(2027, 1, 3, 12)), [])
        # One night of the same closure is short enough.
        one = roads(report[:1], feats, utc(2027, 1, 3, 12))
        self.assertEqual(len(one), 1)
        self.assertTrue(130 < len(one[0][0]) <= 140 and one[0][0].endswith("overnight Mon 4 Jan, 9:30pm to 5:30am"))

    def test_at_most_ten_rows_carriageways_first(self):
        report = [line("M60", f"M60 clockwise Jct {j} to Jct {j + 1} carriageway closure", *NIGHT) for j in range(1, 13)]
        report += [line("M60", f"M60 clockwise Jct {j} exit slip road closure", *NIGHT) for j in (20, 21, 22)]
        out = NhPlanned().parse({"xlsx": xlsx(report), "geo": geo([feature(*NIGHT_UTC)])}, NOW)
        self.assertEqual(len(out["ROADS"]), 10)
        self.assertTrue(all(r[3] == 5 for r in out["ROADS"]))
        self.assertIn("more than 10", out["_notes"][0])

    def test_sooner_then_nearer(self):
        far = [[-2.66, 53.50], [-2.65, 53.51]]            # M6 near Wigan, further from any area centre than Worsley
        s2 = "M6 northbound J25 to J26 - carriageway closure"
        report = [line("M60", WHERE, *NIGHT),
                  line("M6", "M6 northbound Jct 25 to Jct 26 carriageway closure", *NIGHT, scheme=s2),
                  line("M6", "M6 northbound Jct 25 to Jct 26 carriageway closure", uk(2027, 1, 3, 21), uk(2027, 1, 4, 5),
                       scheme=s2)]
        feats = [feature(*NIGHT_UTC), feature(*NIGHT_UTC, scheme=s2, road="M6", coords=far),
                 feature(utc(2027, 1, 3, 21), utc(2027, 1, 4, 5), scheme=s2, road="M6", coords=far)]
        self.assertEqual([r[0][:22] + r[4] for r in roads(report, feats)],
                         ["M6 northbound closed J2027-01-03", "M60 clockwise closed J2027-01-04",
                          "M6 northbound closed J2027-01-04"])

    def test_nothing_matching_is_a_healthy_empty_result(self):
        out = NhPlanned().parse({"xlsx": xlsx([line("M1", "M1 northbound Jct 13 entry slip road closure", *NIGHT,
                                                    scheme="M1 northbound Jct 13")]),
                                 "geo": geo([feature(*NIGHT_UTC)])}, NOW)
        self.assertEqual(out, {"ROADS": []})

    def test_closure_that_began_long_ago_and_ends_far_off(self):
        rows = self.one(location="M60 clockwise Jct 12 exit slip road closure", start=uk(2025, 5, 27, 5),
                        end=uk(2028, 6, 1, 6), feats=[feature(utc(2025, 5, 27, 4), utc(2028, 6, 1, 5))])
        self.assertEqual(rows, [["M60 clockwise J12 exit slip road closed day and night until 1 Jun 2028",
                                 MID[0], MID[1], 3, "2026-01-01", "2027-12-01"]])
        self.assertTrue(core.ROW_OK["ROADS"](rows[0], core.uk(NOW).date()))


class Wording(unittest.TestCase):
    def read(self, text):
        c = nh.read_location(text)
        if not c:
            return None
        if c["form"] == "slip":
            return nh.slips_text(c["name"], c["place"], {(c["way"], s) for s in c["slip"].split(" and ")})
        return nh.what(c)

    def test_real_wordings(self):
        for text, want in (
            ("M65 eastbound Jct 7 to 8 carriageway closure", "M65 eastbound closed J7 to J8"),
            ("M6 Southbound Jct 17 to 16 carriageway closure", "M6 southbound closed J17 to J16"),
            ("M25 Anti-clockwise Jct 16 to Jct 15 carriageway closure", "M25 anticlockwise closed J16 to J15"),
            ("M11 southbound Jct 7 to Jct 6 carriageway closure", "M11 southbound closed J7 to J6"),
            ("M42 southbound Jct 7a to 6 carriageway closure", "M42 southbound closed J7A to J6"),
            ("M32 northbound Jct 3 to 2 carriageway closed", "M32 northbound closed J3 to J2"),
            ("A64 westbound Askham to Tadcaster carriageway closure", "A64 westbound closed Askham to Tadcaster"),
            ("A36 both directions Alderbury to West Wellow - carriageway closure",
             "A36 closed both ways Alderbury to West Wellow"),
            ("A21 both directions carriageway closure Johns Cross to Baldslow",
             "A21 closed both ways Johns Cross to Baldslow"),
            ("A19 Northbound.  A139 Norton to A1027 Billingham Viaduct. Carriageway Closure.",
             "A19 northbound closed A139 Norton to A1027 Billingham Viaduct"),
            ("A120 eastbound Thremhall avenue carriageway closure", "A120 eastbound closed at Thremhall avenue"),
            ("M60 clockwise between Jct 12 and Jct 13 carriageway closure", "M60 clockwise closed J12 to J13"),
            ("M60 Clockwise Carriageway Closed from Junction 12 to Junction 13", "M60 clockwise closed J12 to J13"),
            ("M62 Westbound J21 exit slip road closed", "M62 westbound J21 exit slip road closed"),
            ("A56 Southbound Carriageway Closure between Bent Gate exit and entry slips",
             "A56 southbound closed at Bent Gate between the exit and entry slip roads"),
            ("M65 Westbound Jct 1 carriageway closure between exit and entry slip road closures",
             "M65 westbound closed at J1 between the exit and entry slip roads"),
            ("M11 Northbound Jct 6 between the exit and entry slip roads",
             "M11 northbound closed at J6 between the exit and entry slip roads"),
            ("A27 eastbound Clapham between exit and entry slip carrageway",
             "A27 eastbound closed at Clapham between the exit and entry slip roads"),
            ("M57 Southbound Jct 1 exit slip road closure", "M57 southbound J1 exit slip road closed"),
            ("M57 northbound jct 1 entry slip road closure", "M57 northbound J1 entry slip road closed"),
            ("M62 eastbound Jct 34 entry slip road closure 24/7", "M62 eastbound J34 entry slip road closed"),
            ("M6 northbound Jct 6 entry slip road closure (CB)", "M6 northbound J6 entry slip road closed"),
            ("A1(M) northbound Jct 8 exit slip road closure", "A1(M) northbound J8 exit slip road closed"),
            ("A38 northbound Claymills exit and entry slip road closure",
             "A38 northbound Claymills entry and exit slip roads closed"),
            ("A3 southbound Chalton entry slip road slip road closure", "A3 southbound Chalton entry slip road closed"),
            ("A19 Southbound.  A139 Norton to A1027 Billingham Viaduct. Entry Slip RoadClosure.",
             "A19 southbound A139 Norton to A1027 Billingham Viaduct entry slip road closed"),
            ("M56 Eastbound to A34 Northbound link road closure", "M56 eastbound link road to A34 northbound closed"),
            ("M6 northbound Jct 4 to M42 southbound link road closure",
             "M6 northbound J4 link road to M42 southbound closed"),
        ):
            self.assertEqual(self.read(text), want, text)

    def test_wordings_left_alone(self):
        for text in (
            "M6 southbound Sandbach Services", "A1 northbound lay-by closure", "A14 westbound Layby closure",
            "A50 westbound Derby services entry slip road closure",
            "A14 Brampton Hut roundabout partial closure between A141",
            "A30 Polyphant eastbound closing centre turn point with TVRS - 24/7 (Diversion to Kennards House and back)",
            "A282 Northbound Dartford Crossing West Tunnel closure",
            "M4 eastbound Jct 20 exit slip road to M5 southbound Jct 15 - carriageway closed",
            "M6 northbound Jct 6 entry slip road closure from EA link road (EB)",
            "M1 Southbound Jct 6 exit and entry slip road closure A405 Northbound M1 Jct 6 Roundabout North Quadrant closure",
            "A19 Northbound Entry Slip Closure at A184 Testos.", "M62 jct 6 roundabout closures", "", "M60",
            "M60 clockwise carriageway closure", "M60 clockwise between carriageway closure",
            "M60 clockwise between Jct 12 exit slip and Jct 13 entry slip carriageway closure",
            "M60 clockwise Jct 12 to Jct 13 carriageway closure - total closure of the exit",
            "M60 clockwise Jct 12 to Jct 13 carriageway closure (Diversion via A580)",
            "M60 clockwise Jct 12 carriageway closure and Jct 13 carriageway closure",
            "M60 clockwise Jct 12 to <b>Jct 13</b> carriageway closure" * 3,
        ):
            self.assertIsNone(self.read(text), text)

    def test_slip_roads_in_words(self):
        t = lambda pairs: nh.slips_text("M6", "J25", set(pairs))
        self.assertEqual(t([("northbound", "exit")]), "M6 northbound J25 exit slip road closed")
        self.assertEqual(t([("northbound", "exit"), ("northbound", "entry")]),
                         "M6 northbound J25 entry and exit slip roads closed")
        self.assertEqual(t([("northbound", "exit"), ("southbound", "entry")]),
                         "M6 J25 northbound exit and southbound entry slip roads closed")
        self.assertEqual(t([("northbound", "exit"), ("southbound", "exit")]),
                         "M6 J25 exit slip roads closed northbound and southbound")
        self.assertEqual(t([("both directions", "exit")]), "M6 J25 exit slip roads closed in both directions")


class Broken(unittest.TestCase):
    """Anything that is not the real feed must stop the source, not empty it."""

    def setUp(self):
        self.good = NhPlanned().sample()

    def bad(self, raw, now=NOW):
        with self.assertRaises(core.Bad):
            NhPlanned().parse(raw, now)

    def test_wrong_shape(self):
        for raw in (None, b"", b"PK", {}, {"xlsx": self.good["xlsx"]}, {"geo": self.good["geo"]}, [1, 2]):
            self.bad(raw)

    def test_report_is_a_web_page_or_empty(self):
        for blob in (b"", b"<!DOCTYPE html><html><body>Service unavailable</body></html>", b"PK\x03\x04 not a zip",
                     None, "text", self.good["xlsx"][:5000]):
            self.bad({"xlsx": blob, "geo": self.good["geo"]})

    def test_report_is_some_other_zip(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("hello.txt", "hello")
        self.bad({"xlsx": out.getvalue(), "geo": self.good["geo"]})

    def test_report_without_its_tables(self):
        self.bad({"xlsx": xlsx([line("M60", WHERE, *NIGHT)], head=None), "geo": self.good["geo"]})
        other = ("Road", "Way", "Place", "From", "To", "Notes")
        self.bad({"xlsx": xlsx([line("M60", WHERE, *NIGHT)], head=other), "geo": self.good["geo"]})

    def test_report_with_no_closures_at_all(self):
        self.bad({"xlsx": xlsx([], days=7), "geo": self.good["geo"]})

    def test_report_where_most_lines_are_odd(self):
        odd = ("M60", "Clockwise", WHERE, "tonight", "tomorrow", "Overall Scheme Details: " + SCHEME)
        self.bad({"xlsx": xlsx([odd, odd, line("M60", WHERE, *NIGHT)]), "geo": geo([feature(*NIGHT_UTC)])})
        # One odd line among good ones is skipped quietly.
        rows = roads([odd, line("M60", WHERE, *NIGHT), line("M60", WHERE, *NIGHT)], [feature(*NIGHT_UTC)])
        self.assertEqual(len(rows), 1)

    def test_report_with_a_document_type_is_refused(self):
        blob = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(xlsx([line("M60", WHERE, *NIGHT)]))) as src, zipfile.ZipFile(blob, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == "xl/sharedStrings.xml":
                    data = b'<!DOCTYPE x [<!ENTITY a "aaaa">]>' + data
                dst.writestr(name, data)
        self.bad({"xlsx": blob.getvalue(), "geo": geo([feature(*NIGHT_UTC)])})

    def test_map_layer_is_a_web_page_or_an_error(self):
        for blob in (b"", b"<html><body>Bad gateway</body></html>", None, b"[]", b"{}",
                     b'{"error":{"code":400,"message":"Unable to complete operation."}}',
                     b'{"type":"FeatureCollection"}', b'{"type":"FeatureCollection","features":{}}'):
            self.bad({"xlsx": self.good["xlsx"], "geo": blob})

    def test_map_layer_nested_too_deep(self):
        self.bad({"xlsx": self.good["xlsx"], "geo": b"[" * 200_000})

    def test_map_layer_times_that_are_not_numbers(self):
        good = feature(*NIGHT_UTC)
        for value in (True, "1799096400000", None, [1], 1e400, -10 ** 17, 10 ** 30):
            odd = dict(good, properties=dict(good["properties"], scheduledplannedstartdate=value))
            feats, _ = nh.read_layer(json.dumps({"type": "FeatureCollection", "features": [good, good, good, odd]}).encode())
            self.assertEqual(len(feats), 3, value)

    def test_spreadsheet_that_unpacks_far_too_big(self):
        blob = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(xlsx([line("M60", WHERE, *NIGHT)]))) as src, \
                zipfile.ZipFile(blob, "w", zipfile.ZIP_DEFLATED) as dst:
            for name in src.namelist():
                dst.writestr(name, src.read(name))
            dst.writestr("xl/media/padding.bin", b"\0" * (nh._BOOK_LIMIT + 1))
        self.assertLess(len(blob.getvalue()), 200_000)
        self.bad({"xlsx": blob.getvalue(), "geo": geo([feature(*NIGHT_UTC)])})

    def test_spreadsheet_part_in_another_encoding_is_refused(self):
        blob = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(xlsx([line("M60", WHERE, *NIGHT)]))) as src, zipfile.ZipFile(blob, "w") as dst:
            for name in src.namelist():
                data = src.read(name)
                if name == "xl/sharedStrings.xml":
                    data = data.decode().encode("utf-16")
                dst.writestr(name, data)
        self.bad({"xlsx": blob.getvalue(), "geo": geo([feature(*NIGHT_UTC)])})

    def test_map_layer_empty(self):
        self.bad({"xlsx": self.good["xlsx"], "geo": geo([])})

    def test_map_layer_where_most_features_are_odd(self):
        odd = {"type": "Feature", "geometry": None, "properties": {"description": "x"}}
        self.bad({"xlsx": self.good["xlsx"], "geo": geo([odd, odd, feature(*NIGHT_UTC)])})
        # One odd feature among good ones is skipped quietly.
        rows = roads([line("M60", WHERE, *NIGHT)], [odd, feature(*NIGHT_UTC), feature(*NIGHT_UTC, scheme="Another")])
        self.assertEqual(len(rows), 1)

    def test_odd_features_are_skipped(self):
        good = feature(*NIGHT_UTC)
        feats, _ = nh.read_layer(geo([
            good, good, good, good, good, good,
            dict(good, geometry={"type": "Point", "coordinates": [-2.3, 53.4]}),
            dict(good, geometry={"type": "LineString", "coordinates": [[-2.3, 999]]}),
            dict(good, geometry={"type": "LineString", "coordinates": [["a", "b"]]}),
            dict(good, properties=dict(good["properties"], scheduledplannedstartdate=None)),
            dict(good, properties=dict(good["properties"], description=7)),
            "nonsense",
        ]))
        self.assertEqual(len(feats), 6)

    def test_reply_cut_short_is_noted(self):
        doc = json.loads(geo([feature(*NIGHT_UTC)]))
        doc["properties"] = {"exceededTransferLimit": True}
        out = NhPlanned().parse({"xlsx": xlsx([line("M60", WHERE, *NIGHT)]), "geo": json.dumps(doc).encode()}, NOW)
        self.assertEqual(len(out["ROADS"]), 1)
        self.assertIn("cut short", out["_notes"][0])

    def test_out_of_date_report(self):
        report = [line("M60", WHERE, uk(2026, 12, 20, 21), uk(2027, 6, 1, 6))]
        feats = geo([feature(utc(2026, 12, 20, 21), utc(2027, 6, 1, 5))])
        self.bad({"xlsx": xlsx(report), "geo": feats})
        # One line with a mistyped far-off start date does not make an old report look current.
        typo = line("M1", "M1 northbound Jct 13 entry slip road closure", uk(2099, 1, 4, 21), uk(2099, 1, 5, 6),
                    scheme="M1 northbound Jct 13 to Jct 14")
        self.bad({"xlsx": xlsx(report + [typo]), "geo": feats})
        # With a closure starting this week it is current, and the long closure is published.
        out = NhPlanned().parse({"xlsx": xlsx(report + [ELSEWHERE]), "geo": feats}, NOW)
        self.assertEqual([r[0] for r in out["ROADS"]], ["M60 clockwise closed J12 to J13 day and night until 1 Jun"])


class Fetching(unittest.TestCase):
    def test_spreadsheet_link_is_read_from_the_page(self):
        page = '<p><a class="btn" href="/media/b0xm3so4/7-day-closure-report.xlsx">Download</a></p>'
        self.assertEqual(nh.xlsx_link(page), "https://nationalhighways.co.uk/media/b0xm3so4/7-day-closure-report.xlsx")
        moved = "<a href='https://nationalhighways.co.uk/media/zzz999/7-day-closure-report.xlsx?v=2'>x</a>"
        self.assertEqual(nh.xlsx_link(moved), "https://nationalhighways.co.uk/media/zzz999/7-day-closure-report.xlsx?v=2")

    def test_closure_report_is_preferred(self):
        page = '<a href="/media/a/other.xlsx">a</a><a href="/media/b/7-day-closure-report.xlsx">b</a>'
        self.assertEqual(nh.xlsx_link(page), "https://nationalhighways.co.uk/media/b/7-day-closure-report.xlsx")

    def test_links_to_other_sites_are_not_followed(self):
        for page in ('<a href="https://example.com/7-day-closure-report.xlsx">x</a>',
                     '<a href="http://nationalhighways.co.uk/media/a/7-day-closure-report.xlsx">x</a>',
                     '<a href="//evil.example/7-day-closure-report.xlsx">x</a>',
                     "<html><body>Just a moment...</body></html>", ""):
            self.assertEqual(nh.xlsx_link(page), "", page)

    def test_map_query_covers_our_area_only(self):
        url = nh.layer_url()
        self.assertTrue(url.startswith("https://services-eu1.arcgis.com/"))
        self.assertIn("geometry=-3.2%2C53.25%2C-1.98%2C53.95", url)
        self.assertIn("f=geojson", url)

    def test_source_settings(self):
        src = NhPlanned()
        self.assertEqual((src.id, src.group, src.needs), ("nh_planned", "slow", ()))
        self.assertEqual(sorted(src.sample()), ["geo", "xlsx"])
        for blob in src.sample().values():
            self.assertLess(len(blob), 150_000)


if __name__ == "__main__":
    unittest.main()
