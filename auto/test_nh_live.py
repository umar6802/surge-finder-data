"""Checks the live motorway closures source against its invented sample. No network is used.

    cd <repo> && python3 -m unittest auto.test_nh_live -v
"""
import copy
import datetime as D
import json
import re
import unittest
from unittest import mock

from . import core, places
from . import src_nh_live as nh
from .src_nh_live import NhLive

# The moment the sample says it was published: Monday 28 December 2026, noon (UK time = UTC in winter).
NOW = D.datetime(2026, 12, 28, 12, 0, tzinfo=core.UTC)
TAIL = " (live closure, check before you set off)"

# Every row's last day is the day of the run, whatever end time the feed gives (the M60 one ends 01:30 next morning).
M60 = ["M60 anticlockwise closed between J13 and J12" + TAIL, 53.49, -2.38, 5, "2026-12-28", "2026-12-28"]
M6 = ["M6 northbound closed between J31 and J31A" + TAIL, 53.78, -2.64, 5, "2026-12-28", "2026-12-28"]
LINK = ["Link road from M62 J10 westbound to M6 J21A northbound closed" + TAIL, 53.43, -2.56, 5, "2026-12-28", "2026-12-28"]
M62 = ["M62 eastbound closed between J10 and J11" + TAIL, 53.43, -2.53, 5, "2026-12-28", "2026-12-28"]

_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def doc():
    return json.loads(NhLive().sample())


def raw(d):
    return json.dumps(d).encode()


def rows(d, now=NOW):
    return NhLive().parse(raw(d), now)["ROADS"]


def texts(d, now=NOW):
    return [r[0] for r in rows(d, now)]


def situation(d, sign):
    """The situation whose id starts with this text."""
    return next(s for s in d["D2Payload"]["situation"] if s["idG"].startswith(sign))


def record(d, sign):
    return situation(d, sign)["situationRecord"][0]["sitRoadOrCarriagewayOrLaneManagement"]


def place(d, sign):
    """The single stretch of a one-place record."""
    return record(d, sign)["locationReference"]["locLinearLocation"]


def moved(d, new_now):
    """The same sample with every time moved so that it was 'published' at new_now."""
    shift = new_now - NOW

    def walk(x):
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v) for v in x]
        if isinstance(x, str) and _STAMP.fullmatch(x):
            return (core.parse_iso(x) + shift).strftime("%Y-%m-%dT%H:%M:%SZ")
        return x
    return walk(d)


def closure(n, lat, lng):
    """One more live, fully shut stretch for tests that need many."""
    s = copy.deepcopy(situation(doc(), "signs/M6-4821B"))
    s["idG"] = f"signs/A{n}-0001A"
    loc = s["situationRecord"][0]["sitRoadOrCarriagewayOrLaneManagement"]["locationReference"]["locLinearLocation"]
    loc["gmlLineString"]["locGmlLineString"]["posList"] = f"{lat} {lng} {lat + 0.002} {lng + 0.002}"
    loc["supplementaryPositionalDescription"]["locationDescription"] = f"A{n} northbound between J1 and J2"
    return s


class Rows(unittest.TestCase):
    def test_sample_gives_exactly_these_rows_nearest_first(self):
        out = NhLive().parse(NhLive().sample(), NOW)
        self.assertEqual(out, {"ROADS": [M60, M6, LINK, M62]})

    def test_every_row_passes_the_site_checks(self):
        today = core.uk(NOW).date()
        got = rows(doc())
        self.assertTrue(got)
        for r in got:
            self.assertTrue(core.ROW_OK["ROADS"](r, today), r)
            self.assertLessEqual(len(r[0]), 140)
            self.assertTrue(places.in_box(r[1], r[2]), r)
            self.assertEqual(r[3], 5)

    def test_same_input_same_output(self):
        d = doc()
        first = NhLive().parse(raw(d), NOW)
        self.assertEqual(first, NhLive().parse(raw(d), NOW))
        # The order of the feed, and how it is cut into pages, must not matter either.
        back = copy.deepcopy(d)
        back["D2Payload"]["situation"].reverse()
        self.assertEqual(first, NhLive().parse(raw(back), NOW))
        a, b = copy.deepcopy(d), copy.deepcopy(d)
        a["D2Payload"]["situation"] = d["D2Payload"]["situation"][:4]
        b["D2Payload"]["situation"] = d["D2Payload"]["situation"][4:]
        self.assertEqual(first, NhLive().parse({"page1": raw(a), "page2": raw(b)}, NOW))

    def test_two_signs_for_one_closure_make_one_row(self):
        d = doc()
        said = [place(d, sign)["supplementaryPositionalDescription"]["locationDescription"]
                for sign in ("signs/M62-2371A", "signs/M62-2389A")]
        self.assertEqual(said, ["M62 eastbound between J10 and J11"] * 2)
        self.assertEqual(texts(d).count(M62[0]), 1)
        # With one of the two signs gone the row is the same closure, only its middle moves a little.
        d["D2Payload"]["situation"].remove(situation(d, "signs/M62-2389A"))
        self.assertEqual([r for r in rows(d) if r[0] == M62[0]], [[M62[0], 53.43, -2.55, 5, "2026-12-28", "2026-12-28"]])

    def test_message_has_no_clock_time_and_does_not_change_between_runs(self):
        d = doc()
        later = NOW + D.timedelta(minutes=10)
        self.assertEqual(rows(d), rows(d, later))
        for t in texts(d):
            self.assertIsNone(re.search(r"\d:\d\d|\d(am|pm)\b", t), t)

    def test_healthy_but_quiet_feed_gives_no_rows(self):
        d = doc()
        d["D2Payload"]["situation"] = []
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": []})
        del d["D2Payload"]["situation"]
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": []})

    def test_at_most_five_rows_nearest_to_an_area_centre_first(self):
        d = doc()
        spots = [(11, 53.47, -2.25), (12, 53.40, -2.98), (13, 53.76, -2.70), (14, 53.59, -2.30),
                 (15, 53.39, -2.60), (16, 53.82, -3.05), (17, 53.30, -2.75), (18, 53.90, -2.10)]
        d["D2Payload"]["situation"] = [closure(*s) for s in spots]
        out = NhLive().parse(raw(d), NOW)
        self.assertEqual(len(out["ROADS"]), 5)
        self.assertIn(nh.NOTE_MANY, out["_notes"])
        gaps = [min(places.miles((r[1], r[2]), c) for c in places.ZONE_LL.values()) for r in out["ROADS"]]
        self.assertEqual(gaps, sorted(gaps))
        self.assertLess(gaps[-1], 1.0)
        # The two far out in the country are the ones dropped.
        self.assertFalse([t for t in (r[0] for r in out["ROADS"]) if t.startswith(("A17 ", "A18 "))])


class Times(unittest.TestCase):
    def test_summer_day_is_the_uk_day_not_the_utc_day(self):
        # 23:30 UTC on 30 June is already 00:30 on 1 July in Britain.
        now = D.datetime(2027, 6, 30, 23, 30, tzinfo=core.UTC)
        got = {r[0]: r for r in rows(moved(doc(), now), now)}
        self.assertEqual(got[M6[0]][4:], ["2027-07-01", "2027-07-01"])
        self.assertEqual(got[M62[0]][4:], ["2027-07-01", "2027-07-01"])

    def test_an_end_after_uk_midnight_still_gives_today_only(self):
        now = D.datetime(2027, 7, 1, 12, 0, tzinfo=core.UTC)   # 13:00 British Summer Time
        d = moved(doc(), now)
        # 23:20 UTC on 1 July is 00:20 on 2 July in Britain; 22:20 UTC is 23:20 the same evening.
        for end in ("2027-07-01T23:20:00Z", "2027-07-01T22:20:00Z"):
            record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]["overallEndTime"] = end
            got = {r[0]: r for r in rows(d, now)}
            self.assertEqual(got[M6[0]][4:], ["2027-07-01", "2027-07-01"], end)

    def test_last_day_is_today_with_or_without_an_end(self):
        got = {r[0]: r for r in rows(doc())}
        self.assertEqual(got[M60[0]][4:], ["2026-12-28", "2026-12-28"])   # ends 01:30 on the 29th
        self.assertEqual(got[M6[0]][4:], ["2026-12-28", "2026-12-28"])    # no end known
        self.assertEqual(got[M62[0]][4:], ["2026-12-28", "2026-12-28"])   # ends in a quarter of an hour
        for r in rows(doc()):
            self.assertEqual(r[4:], ["2026-12-28", "2026-12-28"], r)

    def test_a_far_off_end_still_runs_out_today(self):
        d = doc()
        record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]["overallEndTime"] = "2027-01-09T06:00:00Z"
        got = {r[0]: r for r in rows(d)}
        self.assertEqual(got[M6[0]][4:], ["2026-12-28", "2026-12-28"])

    def test_end_decides_to_the_minute(self):
        d = doc()
        span = record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]
        span["overallEndTime"] = "2026-12-28T12:01:00Z"
        self.assertIn(M6[0], texts(d))
        span["overallEndTime"] = "2026-12-28T12:00:00Z"
        self.assertNotIn(M6[0], texts(d))

    def test_the_sample_can_never_look_live_later_on(self):
        # The sample is invented. Run at any later time it must give nothing at all.
        for hours in (2, 7, 14, 24, 24 * 30):
            out = NhLive().parse(NhLive().sample(), NOW + D.timedelta(hours=hours))
            self.assertEqual(out["ROADS"], [], hours)
        # Even without the "old reply" rule, each closure has ended or gone quiet by itself.
        d = doc()
        d["D2Payload"]["publicationTime"] = "2026-12-29T02:00:00Z"
        self.assertEqual(rows(d, D.datetime(2026, 12, 29, 2, 0, tzinfo=core.UTC)), [])


class LeftOut(unittest.TestCase):
    """Each rule for leaving a closure out."""

    def test_sample_cases(self):
        got = " | ".join(texts(doc()))
        self.assertNotIn("M56", got)    # a lane closure, the road is open
        self.assertNotIn("M61", got)    # ended three hours ago, still listed as active
        self.assertNotIn("M1 ", got)    # East Midlands
        self.assertNotIn("M602", got)   # broken list of points
        self.assertNotIn("M62 westbound", got)   # the lane closure beside the shut link road

    def test_lane_closure_is_not_a_full_closure(self):
        d = doc()
        cw = place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["carriageway"][0]
        cw["carriagewayExtensionG"]["impactOnCarriageway"] = {"numberOfLanesRestricted": 3, "numberOfOperationalLanes": 1}
        self.assertNotIn(M6[0], texts(d))

    def test_an_open_lane_beats_the_counts(self):
        d = doc()
        cw = place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["carriageway"][0]
        cw["lane"][3]["laneExtensionG"]["impactOnLanes"]["impactExtensionG"]["lanesStatus"] = "open"
        self.assertNotIn(M6[0], texts(d))

    def test_no_lane_counts_means_left_out_with_a_note(self):
        d = doc()
        cw = place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["carriageway"][0]
        del cw["carriagewayExtensionG"]["impactOnCarriageway"]["numberOfOperationalLanes"]
        self.assertNotIn(M6[0], texts(d))
        record(d, "signs/M6-4821B")["roadOrCarriagewayOrLaneManagementType"]["value"] = "roadClosed"
        out = NhLive().parse(raw(d), NOW)
        self.assertNotIn(M6[0], [r[0] for r in out["ROADS"]])
        self.assertIn(nh.NOTE_COUNTS, out["_notes"])
        # No lane details at all is not enough either.
        del place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["carriageway"]
        self.assertNotIn(M6[0], texts(d))

    def test_ended_closure_listed_as_active(self):
        d = doc()
        self.assertEqual(record(d, "signs/M61-3310B")["validity"]["validityStatus"], "active")
        self.assertEqual(record(d, "signs/M61-3310B")["validity"]["validityTimeSpecification"]["overallEndTime"], "2026-12-28T09:00:00Z")
        self.assertFalse([t for t in texts(d) if "M61" in t])
        # Had it still been running it would have been shown, so the end time is what kept it out.
        record(d, "signs/M61-3310B")["validity"]["validityTimeSpecification"]["overallEndTime"] = "2026-12-28T13:00:00Z"
        self.assertTrue([t for t in texts(d) if "M61" in t])

    def test_not_started_yet(self):
        d = doc()
        record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]["overallStartTime"] = "2026-12-28T12:05:00Z"
        self.assertNotIn(M6[0], texts(d))

    def test_planned_and_suspended(self):
        for status in ("planned", "suspended", "something new"):
            d = doc()
            record(d, "signs/M62-2371A")["validity"]["validityStatus"] = status
            record(d, "signs/M62-2389A")["validity"]["validityStatus"] = status
            self.assertNotIn(M62[0], texts(d), status)

    def test_no_end_and_not_heard_of_for_ninety_minutes(self):
        self.assertEqual(nh.FRESH, D.timedelta(minutes=90))

        def heard(at):
            d = doc()
            r = record(d, "signs/M6-4821B")
            r["validity"]["validityTimeSpecification"]["overallStartTime"] = "2026-12-28T05:00:00Z"
            r["situationRecordVersionTime"] = at
            situation(d, "signs/M6-4821B")["situationVersionTime"] = at
            return M6[0] in texts(d)

        self.assertFalse(heard("2026-12-28T05:30:00Z"))
        self.assertFalse(heard("2026-12-28T09:00:00Z"))   # three hours: the old six-hour rule let this through
        self.assertFalse(heard("2026-12-28T10:29:59Z"))
        self.assertTrue(heard("2026-12-28T10:30:00Z"))    # ninety minutes to the second
        # A fresh update brings it back.
        self.assertTrue(heard("2026-12-28T11:30:00Z"))

    def test_no_end_but_started_in_the_last_ninety_minutes(self):
        # A new closure counts from its start, even if the record carries no later update.
        for start, shown in (("2026-12-28T10:30:00Z", True), ("2026-12-28T10:29:59Z", False)):
            d = doc()
            r = record(d, "signs/M6-4821B")
            r["validity"]["validityTimeSpecification"]["overallStartTime"] = start
            del r["situationRecordVersionTime"]
            del situation(d, "signs/M6-4821B")["situationVersionTime"]
            self.assertEqual(M6[0] in texts(d), shown, start)

    def test_a_closure_with_an_end_time_is_not_held_to_the_ninety_minutes(self):
        # The end time decides for these, however long ago they were last touched.
        d = doc()
        r = record(d, "000231")
        r["validity"]["validityTimeSpecification"]["overallStartTime"] = "2026-12-28T04:00:00Z"
        r["situationRecordVersionTime"] = "2026-12-28T04:00:00Z"
        situation(d, "000231")["situationVersionTime"] = "2026-12-28T04:00:00Z"
        self.assertIn(M60[0], texts(d))

    def test_time_spec_status_needs_an_end_time(self):
        d = doc()
        span = record(d, "000231")["validity"]["validityTimeSpecification"]
        self.assertIn(M60[0], texts(d))
        del span["overallEndTime"]
        self.assertNotIn(M60[0], texts(d))

    def test_outside_the_area(self):
        d = doc()
        self.assertFalse([t for t in texts(d) if t.startswith("M1 ")])
        # Just over the southern edge of the box.
        place(d, "signs/M6-4821B")["gmlLineString"]["locGmlLineString"]["posList"] = "53.20 -2.40 53.22 -2.41"
        self.assertNotIn(M6[0], texts(d))

    def test_bad_points(self):
        for pos in ("53.4829 -2.3200 53.4826", "", "53.48,-2.32 53.49,-2.33", "north west", "-2.64 53.77 -2.65 53.78",
                    "53.77 -2.64 0 0", None, 53.77):
            d = doc()
            place(d, "signs/M6-4821B")["gmlLineString"]["locGmlLineString"]["posList"] = pos
            self.assertNotIn(M6[0], texts(d), pos)
            self.assertIn(M60[0], texts(d))   # one bad record does not stop the others
        d = doc()
        del record(d, "000231")["locationReference"]["locPointLocation"]["pointByCoordinates"]["pointCoordinates"]["longitude"]
        self.assertNotIn(M60[0], texts(d))

    def test_points_scattered_across_the_country(self):
        d = doc()
        place(d, "signs/M6-4821B")["gmlLineString"]["locGmlLineString"]["posList"] = "53.30 -2.90 53.90 -2.10"
        self.assertNotIn(M6[0], texts(d))

    def test_exercise_messages(self):
        d = doc()
        situation(d, "signs/M6-4821B")["headerInformation"]["informationStatus"] = "test"
        self.assertNotIn(M6[0], texts(d))

    def test_contraflow(self):
        d = doc()
        record(d, "signs/M6-4821B")["roadOrCarriagewayOrLaneManagementExtensionG"] = {"hasContraFlow": True}
        self.assertNotIn(M6[0], texts(d))

    def test_place_that_cannot_be_said_clearly(self):
        for words in ("", "northbound between J31 and J31A", "M6 northbound hard shoulder between J31 and J31A",
                      "M6 northbound between " + "a very long place name " * 6, None, 31):
            d = doc()
            place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["locationDescription"] = words
            got = texts(d)
            self.assertEqual(got, [M60[0], LINK[0], M62[0]], words)

    def test_old_reply_gives_nothing_and_says_so(self):
        d = doc()
        # Six hours is only how far back the question looks. A reply is believed for ninety minutes.
        for stamp in ("2026-12-28T05:59:00Z", "2026-12-28T09:00:00Z", "2026-12-28T10:29:59Z"):
            d["D2Payload"]["publicationTime"] = stamp
            self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [], "_notes": [nh.NOTE_OLD]}, stamp)
        d["D2Payload"]["publicationTime"] = "2026-12-28T10:30:00Z"
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]})
        self.assertEqual(nh.NOTE_OLD, "the reply was published more than 90 minutes ago, so no live closures were taken from it")

    def test_the_same_old_reply_sent_again_and_again_runs_out(self):
        # A stuck feed: the very same reply at every 15-minute run. Believed up to 90 minutes, then nothing.
        d = doc()
        record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]["overallEndTime"] = "2026-12-29T06:00:00Z"
        shown = [M6[0] in texts(d, NOW + D.timedelta(minutes=m)) for m in range(0, 121, 15)]
        self.assertEqual(shown, [True] * 7 + [False] * 2)   # 12:00 to 13:30 yes; 13:45 and 14:00 no

    def test_more_pages_than_we_read_is_noted(self):
        out = NhLive().parse({"page1": NhLive().sample(), "more": b"1"}, NOW)
        self.assertEqual(out["ROADS"], [M60, M6, LINK, M62])
        self.assertEqual(out["_notes"], [nh.NOTE_PAGES])


class ReviewerCases(unittest.TestCase):
    """Cases added at review: more ways a record can look like a closure and not be one."""

    def test_only_closure_kinds_are_used(self):
        for kind in ("laneClosures", "roadClosed", "carriagewayClosures", "LANECLOSURES"):
            d = doc()
            record(d, "signs/M6-4821B")["roadOrCarriagewayOrLaneManagementType"]["value"] = kind
            self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]}, kind)
        for kind in ("other", "intermittentShortTermClosures", "narrowLanes", "useOfSpecifiedLanesOrCarriagewaysAllowed", None, 7):
            d = doc()
            record(d, "signs/M6-4821B")["roadOrCarriagewayOrLaneManagementType"]["value"] = kind
            self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, LINK, M62], "_notes": [nh.NOTE_KIND]}, kind)
        d = doc()
        del record(d, "signs/M6-4821B")["roadOrCarriagewayOrLaneManagementType"]
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, LINK, M62], "_notes": [nh.NOTE_KIND]})
        # A lane-only record of an unknown kind is nothing to tell anyone about.
        d = doc()
        record(d, "signs/M56-7141A")["roadOrCarriagewayOrLaneManagementType"]["value"] = "other"
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]})

    def test_notes_are_only_about_our_own_area(self):
        # The feed covers all of England. Oddities elsewhere must not come and go in the maintainer's notes.
        d = doc()
        record(d, "signs/M1-2634A")["roadOrCarriagewayOrLaneManagementType"]["value"] = "other"
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]})
        record(d, "signs/M1-2634A")["roadOrCarriagewayOrLaneManagementType"]["value"] = "roadClosed"
        ways = place(d, "signs/M1-2634A")["supplementaryPositionalDescription"]["carriageway"]
        del ways[0]["carriagewayExtensionG"]
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]})
        d = doc()
        place(d, "signs/M1-2634A")["supplementaryPositionalDescription"]["carriageway"][0]["carriageway"] = {"value": "slipRoads"}
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]})

    def test_advice_and_maybes_are_not_closures(self):
        for field, value in (("complianceOption", "advisory"), ("probabilityOfOccurrence", "riskOf"),
                             ("probabilityOfOccurrence", "improbable")):
            d = doc()
            record(d, "signs/M6-4821B")[field] = value
            self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, LINK, M62]}, value)
        # The values the documented examples use are all fine, and so is leaving them out.
        for field, value in (("complianceOption", "mandatory"), ("probabilityOfOccurrence", "certain"),
                             ("probabilityOfOccurrence", "probable")):
            d = doc()
            record(d, "signs/M6-4821B")[field] = value
            self.assertEqual(rows(d), [M60, M6, LINK, M62], value)
        d = doc()
        for name in ("complianceOption", "probabilityOfOccurrence"):
            record(d, "signs/M6-4821B").pop(name, None)
        self.assertEqual(rows(d), [M60, M6, LINK, M62])

    def test_slip_road_described_like_the_main_road_is_left_out(self):
        # The feed marks it as a slip road, but the words would make us say the M6 itself is shut.
        for kind in ({"value": "slipRoads"}, {"value": "entrySlipRoad"}, {"value": "connectingCarriageway"},
                     {"value": "extendedG", "extendedValueG": "linkRoad"}, {"value": "roundabout"}):
            d = doc()
            place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["carriageway"][0]["carriageway"] = kind
            self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, LINK, M62], "_notes": [nh.NOTE_SIDE]}, kind)
        # A record that lists the main carriageway as well (both fully shut) is still the main road shut.
        d = doc()
        ways = place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["carriageway"]
        slip = copy.deepcopy(ways[0])
        slip["carriageway"] = {"value": "slipRoads"}
        ways.append(slip)
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [M60, M6, LINK, M62]})
        # Said plainly, a shut slip road is published in the feed's own words.
        d = doc()
        where = place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]
        where["carriageway"][0]["carriageway"] = {"value": "slipRoads"}
        where["locationDescription"] = "M6 northbound exit slip at J31"
        self.assertEqual(rows(d)[1], ["M6 northbound exit slip at J31 closed" + TAIL, 53.78, -2.64, 5, "2026-12-28", "2026-12-28"])
        # The sample's own link road is the documented case: marked slipRoads and described as a link road.
        got = doc()["D2Payload"]["situation"]
        link = next(s for s in got if s["idG"] == "signs/M62-2360B")["situationRecord"][0]["sitRoadOrCarriagewayOrLaneManagement"]
        first = link["locationReference"]["locLocationGroupByList"]["locationContainedInGroup"][0]["locLinearLocation"]
        self.assertEqual(first["supplementaryPositionalDescription"]["carriageway"][0]["carriageway"], {"value": "slipRoads"})
        self.assertIn(LINK, rows(doc()))

    def test_reply_dated_in_the_future_gives_nothing_and_says_so(self):
        # A feed that stamps UK summer time as if it were UTC is an hour ahead: none of its end times can be trusted.
        d = doc()
        d["D2Payload"]["publicationTime"] = "2026-12-28T13:00:00Z"
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [], "_notes": [nh.NOTE_AHEAD]})
        d["D2Payload"]["publicationTime"] = "2026-12-28T12:16:00Z"
        self.assertEqual(NhLive().parse(raw(d), NOW), {"ROADS": [], "_notes": [nh.NOTE_AHEAD]})
        # A few minutes either way is only two clocks disagreeing a little.
        d["D2Payload"]["publicationTime"] = "2026-12-28T12:15:00Z"
        self.assertEqual(rows(d), [M60, M6, LINK, M62])
        d["D2Payload"]["publicationTime"] = "2026-12-28T11:40:00Z"
        self.assertEqual(rows(d), [M60, M6, LINK, M62])

    def test_times_at_the_edge_of_the_calendar_do_not_crash(self):
        # These used to stop the whole source with an OverflowError.
        for stamp in ("9999-12-31T23:59:59-05:00", "0001-01-01T00:00:00+05:00"):
            for name in ("overallStartTime", "overallEndTime"):
                d = doc()
                record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"][name] = stamp
                self.assertEqual(rows(d), [M60, LINK, M62], (name, stamp))
            d = doc()
            record(d, "signs/M6-4821B")["situationRecordVersionTime"] = stamp
            situation(d, "signs/M6-4821B")["situationVersionTime"] = stamp
            self.assertEqual(rows(d), [M60, M6, LINK, M62], stamp)
            d = doc()
            d["D2Payload"]["publicationTime"] = stamp
            with self.assertRaises(core.Bad):
                NhLive().parse(raw(d), NOW)
        # A real far-off end is fine: the row still runs out today.
        d = doc()
        record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]["overallEndTime"] = "9999-12-31T23:59:59Z"
        self.assertEqual({r[0]: r for r in rows(d)}[M6[0]][4:], ["2026-12-28", "2026-12-28"])

    def test_absurdly_nested_reply_is_bad_not_a_crash(self):
        with self.assertRaises(core.Bad):
            NhLive().parse(b'{"D2Payload":' + b"[" * 200_000, NOW)
        with self.assertRaises(core.Bad):
            NhLive().parse(b'{"D2Payload":' + b"[" * 200_000 + b"]" * 200_000 + b"}", NOW)
        # Cut off half way through, as a dropped connection leaves it.
        whole = NhLive().sample()
        with self.assertRaises(core.Bad):
            NhLive().parse(whole[:len(whole) // 2], NOW)

    def test_vague_or_lane_wording_is_left_out(self):
        for said in ("M6", "M6 northbound", "M6 near Preston", "M6 northbound between J31 and J31A lane 1 closed",
                     "M6 northbound between J31 and J31A lanes 1 and 2", "M6 northbound between J31 and J31A two lanes closed",
                     "M6 northbound between J31 and J31A lane closure", "M6 northbound between J31 and J31A now open",
                     "M6 northbound reopened between J31 and J31A"):
            self.assertIsNone(nh.message(said), said)
            d = doc()
            place(d, "signs/M6-4821B")["supplementaryPositionalDescription"]["locationDescription"] = said
            self.assertEqual(texts(d), [M60[0], LINK[0], M62[0]], said)
        # Place names that merely contain those letters are fine.
        self.assertEqual(nh.message("A5036 southbound between Park Lane and Openshaw Road"),
                         "A5036 southbound closed between Park Lane and Openshaw Road" + TAIL)

    def test_day_changes_at_uk_midnight_in_winter(self):
        before = D.datetime(2026, 12, 28, 23, 59, tzinfo=core.UTC)
        after = D.datetime(2026, 12, 29, 0, 0, tzinfo=core.UTC)
        self.assertEqual({r[0]: r for r in rows(moved(doc(), before), before)}[M6[0]][4:], ["2026-12-28", "2026-12-28"])
        self.assertEqual({r[0]: r for r in rows(moved(doc(), after), after)}[M6[0]][4:], ["2026-12-29", "2026-12-29"])

    def test_a_closure_that_runs_past_midnight(self):
        # Closed from 23:20 on the 28th until 00:40 on the 29th. The feed is fresh at every run.
        def at(day, h, m):
            now = D.datetime(2026, 12, day, h, m, tzinfo=core.UTC)
            d = moved(doc(), now)
            span = record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]
            span["overallStartTime"], span["overallEndTime"] = "2026-12-28T23:20:00Z", "2026-12-29T00:40:00Z"
            return [r for r in rows(d, now) if r[0] == M6[0]]

        tonight = [M6[0], 53.78, -2.64, 5, "2026-12-28", "2026-12-28"]
        morning = [M6[0], 53.78, -2.64, 5, "2026-12-29", "2026-12-29"]
        # Before midnight the row's last day is the 28th, never the 29th, although the closure ends on the 29th.
        self.assertEqual(at(28, 23, 45), [tonight])
        self.assertEqual(at(28, 23, 59), [tonight])
        # After midnight, while the closure lasts, the row is built again for the new day.
        self.assertEqual(at(29, 0, 0), [morning])
        self.assertEqual(at(29, 0, 39), [morning])
        self.assertEqual(at(29, 0, 40), [])

    def test_the_updater_swaps_last_nights_row_for_todays_and_never_keeps_both(self):
        text, lat, lng = M6[0], 53.78, -2.64
        tonight = [text, lat, lng, 5, "2026-12-28", "2026-12-28"]
        morning = [text, lat, lng, 5, "2026-12-29", "2026-12-29"]
        hand = ["A580 closed at Lowton for resurfacing", 53.48, -2.57, 3, "2026-12-20", "2027-01-10"]
        data, state, notes = {"ROADS": [hand]}, {"sources": {}}, []
        core.apply_list(data, state, "nh_live", "ROADS", [tonight], D.datetime(2026, 12, 28, 23, 49, tzinfo=core.UTC), notes)
        self.assertEqual(data["ROADS"], [hand, tonight])
        # If the updater stopped here, the site would drop the row by itself at midnight: its last day is over.
        self.assertTrue(core.ok_road(tonight, D.date(2026, 12, 28)))
        self.assertFalse(core.ok_road(tonight, D.date(2026, 12, 29)))
        # The first run after midnight, closure still in force.
        core.apply_list(data, state, "nh_live", "ROADS", [morning], D.datetime(2026, 12, 29, 0, 4, tzinfo=core.UTC), notes)
        self.assertEqual(data["ROADS"], [hand, morning])
        # And once the feed says it is over, it goes at the next run.
        core.apply_list(data, state, "nh_live", "ROADS", [], D.datetime(2026, 12, 29, 0, 19, tzinfo=core.UTC), notes)
        self.assertEqual(data["ROADS"], [hand])
        self.assertEqual(notes, [])

    def test_the_night_the_clocks_go_forward(self):
        # Sunday 28 March 2027: 00:30 UTC is still 00:30 in Britain, but 23:30 UTC that evening is 00:30 on the 29th.
        now = D.datetime(2027, 3, 28, 0, 30, tzinfo=core.UTC)
        d = moved(doc(), now)
        span = record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]
        # An end on the next UK day, the same evening, or written with a +01:00 offset: the last day is today each time.
        for end in ("2027-03-28T23:30:00Z", "2027-03-28T22:30:00Z", "2027-03-29T00:30:00+01:00"):
            span["overallEndTime"] = end
            self.assertEqual({r[0]: r for r in rows(d, now)}[M6[0]][4:], ["2027-03-28", "2027-03-28"], end)
        # A time written with a +01:00 offset is the same moment as its UTC form: over at 23:30 UTC, not before.
        late = D.datetime(2027, 3, 28, 23, 29, tzinfo=core.UTC)        # 00:29 on the 29th, British Summer Time
        d = moved(doc(), late)
        record(d, "signs/M6-4821B")["validity"]["validityTimeSpecification"]["overallEndTime"] = "2027-03-29T00:30:00+01:00"
        self.assertEqual({r[0]: r for r in rows(d, late)}[M6[0]][4:], ["2027-03-29", "2027-03-29"])
        self.assertNotIn(M6[0], texts(d, late + D.timedelta(minutes=1)))

    def test_junk_anywhere_gives_checked_rows_or_bad_and_never_a_crash(self):
        import random
        junk = [None, "", "x", 0, 1, -1, 1e308, float("nan"), float("inf"), [], {}, [None], {"a": 1}, True, False,
                "9999-12-31T23:59:59-05:00", "0001-01-01T00:00:00+05:00", "2026-12-28T12:00:00", "<b>M6</b>",
                "M6 " * 100, "closed", 53.4, "53.4 -2.5", ["a", "b"]]

        def paths(x, p=()):
            if p:
                yield p
            for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
                yield from paths(v, p + (k,))

        base = doc()
        every = list(paths(base))
        rnd = random.Random(20261228)
        today = core.uk(NOW).date()
        allowed = {M60[0], M6[0], LINK[0], M62[0], "M61 northbound closed between J5 and J6" + TAIL,
                   "M602 eastbound closed between J2 and J3" + TAIL, "M1 northbound closed between J24 and J25" + TAIL}
        for _ in range(1500):
            d = copy.deepcopy(base)
            for _ in range(rnd.choice((1, 1, 2, 4))):
                p = rnd.choice(every)
                try:
                    at = d
                    for k in p[:-1]:
                        at = at[k]
                    if rnd.random() < 0.25:
                        del at[p[-1]]
                    else:
                        at[p[-1]] = rnd.choice(junk)
                except (KeyError, IndexError, TypeError):
                    pass
            try:
                out = NhLive().parse(raw(d), NOW)
            except core.Bad:
                continue
            self.assertLessEqual(set(out), {"ROADS", "_notes"})
            self.assertLessEqual(len(out["ROADS"]), nh.MAX_ROWS)
            for r in out["ROADS"]:
                self.assertTrue(core.ROW_OK["ROADS"](r, today), r)
                # Junk never invents a place: every message is one the sample's own words can make.
                self.assertIn(r[0], allowed)


class Messages(unittest.TestCase):
    def test_wording(self):
        for said, want in (
            ("M62 eastbound between J10 and J12", "M62 eastbound closed between J10 and J12" + TAIL),
            ("M6 southbound between J14 and J13.", "M6 southbound closed between J14 and J13" + TAIL),
            ("A120 eastbound within the A131 (south) junction", "A120 eastbound closed within the A131 (south) junction" + TAIL),
            ("M60 clockwise between J12 and J13", "M60 clockwise closed between J12 and J13" + TAIL),
            ("A627(M) northbound between J1 and J2", "A627(M) northbound closed between J1 and J2" + TAIL),
            ("M6 northbound exit slip at J31", "M6 northbound exit slip at J31 closed" + TAIL),
            ("M6 northbound entry slip road closed at J31", "M6 northbound entry slip road closed at J31" + TAIL),
            ("link road from M62 J10 westbound\n to <b>M6</b> J21A northbound", "Link road from M62 J10 westbound to M6 J21A northbound closed" + TAIL),
        ):
            self.assertEqual(nh.message(said), want)

    def test_long_place_gets_the_short_ending_or_nothing(self):
        said = "A5036 southbound between the A59 Switch Island junction and the A5038 Netherton Way junction near Bootle"
        got = nh.message(said)
        self.assertEqual(got, "A5036 southbound closed between the A59 Switch Island junction and the A5038 "
                              "Netherton Way junction near Bootle (live closure)")
        self.assertLessEqual(len(got), 140)
        self.assertIsNone(nh.message(said + " and then on towards the Port of Liverpool"))
        self.assertIsNone(nh.message("somewhere with no road number"))


class BadReplies(unittest.TestCase):
    def bad(self, data):
        with self.assertRaises(core.Bad):
            NhLive().parse(data, NOW)

    def test_not_the_feed(self):
        self.bad(b"")
        self.bad(b"   \n")
        self.bad(b"<!DOCTYPE html><html><body><h1>503 Service Unavailable</h1></body></html>")
        self.bad(b'<?xml version="1.0" encoding="UTF-8" ?><D2Payload><version>3.4</version></D2Payload>')
        self.bad(b"not json at all")
        self.bad(b"\xff\xfe\x00rubbish")
        self.bad(b"[]")
        self.bad(b"{}")
        self.bad(b'{"message": "Invalid Subscription Key"}')
        self.bad(b'{"D2Payload": []}')
        self.bad({})
        self.bad({"page1": "text, not bytes"})
        self.bad(None)

    def test_error_message_is_passed_on(self):
        with self.assertRaises(core.Bad) as e:
            NhLive().parse(b'{"message": "Rate limit is exceeded. Try again in 12 seconds"}', NOW)
        self.assertIn("Rate limit is exceeded", str(e.exception))

    def test_missing_required_parts(self):
        d = doc()
        del d["D2Payload"]["publicationTime"]
        self.bad(raw(d))
        d = doc()
        d["D2Payload"]["publicationTime"] = "yesterday"
        self.bad(raw(d))
        d = doc()
        d["D2Payload"]["situation"] = "none"
        self.bad(raw(d))
        # A bad second page spoils the whole reply.
        self.bad({"page1": NhLive().sample(), "page2": b"<html>Bad gateway</html>"})

    def test_most_records_unreadable(self):
        d = doc()
        for s in d["D2Payload"]["situation"]:
            for r in s["situationRecord"]:
                r["sitSomethingElse"] = r.pop("sitRoadOrCarriagewayOrLaneManagement")
        self.bad(raw(d))
        d = doc()
        for s in d["D2Payload"]["situation"]:
            del s["situationRecord"][0]["sitRoadOrCarriagewayOrLaneManagement"]["validity"]
        self.bad(raw(d))
        d = doc()
        d["D2Payload"]["situation"] = ["a", "b", "c", "d"]
        self.bad(raw(d))

    def test_a_few_odd_records_are_only_skipped(self):
        d = doc()
        del record(d, "signs/M56-7141A")["validity"]
        record(d, "signs/M1-2634A")["validity"]["validityTimeSpecification"]["overallEndTime"] = "soon"
        d["D2Payload"]["situation"].append("stray text")
        self.assertEqual(rows(d), [M60, M6, LINK, M62])


class Fetching(unittest.TestCase):
    """The request is built and paged correctly. Nothing here touches the network."""

    def setUp(self):
        self.real = nh._get_page
        self.calls = []
        clock = mock.patch.object(core, "utcnow", return_value=NOW)   # never the real clock
        clock.start()
        self.addCleanup(clock.stop)

    def tearDown(self):
        nh._get_page = self.real

    def serve(self, links):
        def fake(url, key):
            self.calls.append((url, key))
            return b"{}", links[len(self.calls) - 1]
        nh._get_page = fake

    def test_address(self):
        winter = D.datetime(2026, 12, 29, 12, 0, 30, tzinfo=core.UTC)
        self.assertEqual(nh.page_url(winter),
                         "https://api.data.nationalhighways.co.uk/roads/v2.0/closures?closureType=unplanned"
                         "&startDateTime=2026-12-29T06:00:30&endDateTime=2026-12-29T12:00:30")
        # In summer the start is six hours back in UTC and the end is "now" on a UK clock.
        summer = D.datetime(2027, 7, 1, 12, 0, tzinfo=core.UTC)
        self.assertEqual(nh.page_url(summer, "3").split("?")[1],
                         "closureType=unplanned&startDateTime=2027-07-01T06:00:00&endDateTime=2027-07-01T13:00:00&pageCursor=3")

    def test_cursor_is_taken_from_the_link_and_nothing_else(self):
        self.assertEqual(nh.next_cursor("https://api.data.nationalhighways.co.uk/roads/v2.0/closures?closureType=unplanned&pageCursor=2"), "2")
        self.assertEqual(nh.next_cursor("/roads/v2.0/closures?PageCursor=17&closureType=unplanned"), "17")
        self.assertEqual(nh.next_cursor("https://elsewhere.example/steal?pageCursor=5"), "5")
        self.assertEqual(nh.next_cursor(" 4 "), "4")
        self.assertEqual(nh.next_cursor("pageCursor=6&closureType=unplanned"), "6")
        for nothing in (None, "", "   ", "https://api.data.nationalhighways.co.uk/roads/v2.0/closures", "pageCursor=a b",
                        "https://x.example/?pageCursor=%0d%0aX-Evil:1", 7):
            self.assertIsNone(nh.next_cursor(nothing), nothing)

    def test_one_call_when_there_is_no_next_page(self):
        self.serve([None])
        got = NhLive().fetch({"NH_API_KEY": "0123456789abcdef0123456789abcdef"})
        self.assertEqual(got, {"page1": b"{}"})
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1], "0123456789abcdef0123456789abcdef")
        self.assertNotIn("0123456789abcdef", self.calls[0][0])   # the key is not in the address
        # The question still looks six hours back, although a reply is only believed for ninety minutes.
        self.assertEqual(nh.LOOK_BACK, D.timedelta(hours=6))
        self.assertEqual(self.calls[0][0], nh.URL + "?closureType=unplanned&startDateTime=2026-12-28T06:00:00"
                                                     "&endDateTime=2026-12-28T12:00:00")

    def test_follows_pages_but_never_more_than_four(self):
        self.serve(["https://api.data.nationalhighways.co.uk/roads/v2.0/closures?pageCursor=%d" % n for n in range(2, 12)])
        got = NhLive().fetch({"NH_API_KEY": "0123456789abcdef0123456789abcdef"})
        self.assertEqual(sorted(got), ["more", "page1", "page2", "page3", "page4"])
        self.assertEqual(len(self.calls), 4)
        self.assertEqual([("pageCursor=" in u, u.rsplit("=", 1)[1]) for u, _ in self.calls[1:]],
                         [(True, "2"), (True, "3"), (True, "4")])
        self.assertTrue(all(u.startswith(nh.URL + "?") for u, _ in self.calls))

    def test_a_next_link_we_cannot_read_is_noted_not_followed(self):
        self.serve(["https://api.data.nationalhighways.co.uk/roads/v2.0/closures?page=2"])
        got = NhLive().fetch({"NH_API_KEY": "0123456789abcdef0123456789abcdef"})
        self.assertEqual(sorted(got), ["page1", "unread"])
        self.assertEqual(len(self.calls), 1)
        out = NhLive().parse({"page1": NhLive().sample(), "unread": b"1"}, NOW)
        self.assertEqual(out, {"ROADS": [M60, M6, LINK, M62], "_notes": [nh.NOTE_LINK]})

    def test_stops_when_the_service_repeats_itself(self):
        self.serve(["x?pageCursor=2", "x?pageCursor=2", "x?pageCursor=2", "x?pageCursor=2"])
        got = NhLive().fetch({"NH_API_KEY": "0123456789abcdef0123456789abcdef"})
        self.assertEqual(sorted(got), ["page1", "page2"])

    def test_missing_or_odd_key_makes_no_call_and_is_never_repeated(self):
        self.serve([None])
        for key in ("", "   ", "short", "has a space in it 12345", "line\nbreak-0123456789abcdef"):
            with self.assertRaises(IOError) as e:
                NhLive().fetch({"NH_API_KEY": key})
            if key.strip():
                self.assertNotIn(key.strip(), str(e.exception))
        with self.assertRaises(IOError):
            NhLive().fetch({})
        self.assertEqual(self.calls, [])

    def test_real_request_against_a_stand_in_on_this_machine(self):
        """The real fetch code, pointed at a tiny server on this computer instead of the service."""
        import gzip
        import http.server
        import threading

        key = "0123456789abcdef0123456789abcdef"
        seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers.get("Ocp-Apim-Subscription-Key"),
                             self.headers.get("X-Response-MediaType")))
                if self.path == "/moved":
                    self.send_response(302)
                    self.send_header("Location", "/elsewhere")
                    self.end_headers()
                elif self.path == "/denied":
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"message":"Invalid Subscription Key"}')
                else:
                    body = gzip.compress(b'{"D2Payload":{}}')
                    self.send_response(200)
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("x-next", "/roads/v2.0/closures?pageCursor=2")
                    self.end_headers()
                    self.wfile.write(body)

            def log_message(self, *args):
                pass

        try:
            server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        except OSError:
            self.skipTest("cannot open a port on this machine")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            base = "http://127.0.0.1:%d" % server.server_port
            self.assertEqual(nh._get_page(base + "/ok", key), (b'{"D2Payload":{}}', "/roads/v2.0/closures?pageCursor=2"))
            self.assertEqual(seen[-1], ("/ok", key, "application/json"))
            for path, code in (("/moved", "302"), ("/denied", "401")):
                with self.assertRaises(IOError) as e:
                    nh._get_page(base + path, key)
                self.assertIn("HTTP " + code, str(e.exception))
                self.assertNotIn(key, str(e.exception))
                self.assertNotIn("127.0.0.1", str(e.exception))
            # The redirect was refused, so the key never went on to the second address.
            self.assertNotIn("/elsewhere", [p for p, _, _ in seen])
        finally:
            server.shutdown()
            server.server_close()

    def test_packed_reply_cannot_unpack_without_limit(self):
        import gzip
        self.assertEqual(nh._unpack(gzip.compress(b'{"D2Payload":{}}')), b'{"D2Payload":{}}')
        keep = nh.UNPACKED_LIMIT
        nh.UNPACKED_LIMIT = 1000
        try:
            self.assertEqual(len(nh._unpack(gzip.compress(b" " * 1000))), 1000)
            with self.assertRaises(IOError) as e:
                nh._unpack(gzip.compress(b" " * 1001))
            self.assertIn("too large", str(e.exception))
        finally:
            nh.UNPACKED_LIMIT = keep
        for broken in (b"\x1f\x8bnot really gzip", gzip.compress(NhLive().sample())[:2000]):
            with self.assertRaises(IOError):
                nh._unpack(broken)

    def test_class_details(self):
        s = NhLive()
        self.assertEqual((s.id, s.label, s.group, s.needs), ("nh_live", "Live motorway closures", "live", ("NH_API_KEY",)))
        # If the feed keeps failing, the updater clears these rows after an hour.
        self.assertEqual(s.drop_after_failing, 60)
        self.assertLess(len(s.sample()), 150_000)


if __name__ == "__main__":
    unittest.main()
