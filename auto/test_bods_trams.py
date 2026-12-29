"""Checks the Metrolink tram source: right rows, right UK times, and every "leave it out" rule."""
import datetime as D
import io
import unittest
import zipfile
from xml.sax.saxutils import escape

from . import core
from . import src_bods_trams as mod
from .src_bods_trams import BodsTrams

NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)        # a Tuesday in winter (UK time = UTC)
SUMMER = D.datetime(2027, 6, 15, 10, 0, tzinfo=core.UTC)      # British Summer Time (UK time = UTC + 1)

NYE_ROW = ["2026-12-31 21:00", "2027-01-01 02:00", "deansgate vic nq picc", 0.2,
           "No trams between Deansgate-Castlefield and Exchange Square/Market Street/Piccadilly Gardens"]


def record(summary="Bury Line - Planned Closure",
           description="Due to engineering work, no trams will run between Whitefield and Bury.",
           periods=(("2026-12-30T05:00:00.000Z", "2026-12-31T01:00:00.000Z"),),
           mode="tram", who="TfGM", planned="true", reason="<MiscellaneousReason>maintenanceWork</MiscellaneousReason>",
           edited="2026-12-29T09:00:00.000Z", stops=(), progress="open", advice="", window=""):
    """One disruption record in the feed's own layout."""
    spans = "".join(
        f"<ValidityPeriod><StartTime>{a}</StartTime>" + (f"<EndTime>{b}</EndTime>" if b else "") + "</ValidityPeriod>"
        for a, b in periods)
    points = "".join(
        f"<AffectedStopPoint><StopPointRef>9400ZZMAXXX</StopPointRef><StopPointName>{escape(s)}</StopPointName>"
        "</AffectedStopPoint>" for s in stops)
    modes = "".join(f"<AffectedNetwork><VehicleMode>{m}</VehicleMode><AllLines/></AffectedNetwork>" for m in mode.split())
    return (
        "<PtSituationElement><CreationTime>2026-12-01T10:00:00Z</CreationTime>"
        f"<ParticipantRef>{who}</ParticipantRef><SituationNumber>x</SituationNumber><Version>1</Version>"
        f"<VersionedAtTime>{edited}</VersionedAtTime><Progress>{progress}</Progress>{spans}{window}{reason}"
        f"<Planned>{planned}</Planned><Summary>{escape(summary)}</Summary><Description>{escape(description)}</Description>"
        "<Consequences><Consequence><Condition>unknown</Condition><Severity>normal</Severity><Affects>"
        f"<Networks>{modes}</Networks>" + (f"<StopPoints>{points}</StopPoints>" if points else "") +
        "</Affects>" + (f"<Advice><Details>{escape(advice)}</Details></Advice>" if advice else "") +
        "</Consequence></Consequences></PtSituationElement>")


# A plain TfGM bus record, so every made-up feed looks like the real one.
BUS = record("Market Street, Manchester - Bus Stop Closure", "The bus stop on Market Street will be closed.",
             mode="bus", periods=(("2026-02-09T00:00:00.000Z", "2027-02-09T23:59:00.000Z"),))


def feed(*records, stamp="2026-12-29T11:58:00.000Z", filler=BUS):
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Siri version="2.0" xmlns="http://www.siri.org.uk/siri"><ServiceDelivery>'
        f"<ResponseTimestamp>{stamp}</ResponseTimestamp><ProducerRef>DepartmentForTransport</ProducerRef>"
        f"<SituationExchangeDelivery><ResponseTimestamp>{stamp}</ResponseTimestamp><Situations>"
        + filler + "".join(records) +
        "</Situations></SituationExchangeDelivery></ServiceDelivery></Siri>").encode("utf-8")


def rows(*records, now=NOW, **kw):
    return BodsTrams().parse(feed(*records, **kw), now)["TR"]


NIGHT = (("2026-12-31T21:00:00.000Z", "2027-01-01T02:00:00.000Z"),)     # one evening: Thursday 31 December


def message(description, summary="Metrolink - Service Update", **kw):
    """The message published for one record with this wording, or None if it is left out."""
    kw.setdefault("periods", NIGHT)
    got = rows(record(summary, description, **kw))
    return got[0][4] if got else None


class Sample(unittest.TestCase):
    def setUp(self):
        self.src = BodsTrams()
        self.raw = self.src.sample()

    def test_identity(self):
        self.assertEqual((self.src.id, self.src.label, self.src.group, self.src.needs),
                         ("bods_trams", "Metrolink trams", "live", ()))

    def test_sample_is_small_and_public(self):
        self.assertLess(len(self.raw), 150_000)
        for secret in (b"Signature", b"X-Amz", b"api_key", b"Expires="):
            self.assertNotIn(secret, self.raw)

    def test_exact_rows(self):
        # 14 real records: one tram closure, seven lift notices, bus records, a test entry, an expired one.
        self.assertEqual(self.src.parse(self.raw, NOW), {"TR": [NYE_ROW]})

    def test_rules_hold_even_if_every_record_were_a_tram(self):
        # The sample's bus records include a live test entry, one whose dates have all passed, stop
        # closures and diversions. Marked as TfGM trams, none of them may turn into a row.
        raw = self.raw.replace(b"<VehicleMode>bus</VehicleMode>", b"<VehicleMode>tram</VehicleMode>")
        raw = raw.replace(b"<ParticipantRef>Merseytravel</ParticipantRef>", b"<ParticipantRef>TfGM</ParticipantRef>")
        self.assertIn(b"EMS Test Entry", raw)
        self.assertIn(b"2026-03-14T23:59:00.000Z", raw)
        self.assertEqual(self.src.parse(raw, NOW)["TR"], [NYE_ROW])

    def test_rows_pass_the_site_checks(self):
        today = core.uk(NOW).date()
        for r in self.src.parse(self.raw, NOW)["TR"]:
            self.assertTrue(core.ROW_OK["TR"](r, today), r)
            self.assertIn("tram", r[4].lower())

    def test_hand_made_row_for_the_same_closure_is_matched(self):
        # The daily check wrote this closure by hand in other words. The shared rule must see it is the
        # same one, so the site does not show it twice.
        hand = ["2026-12-31 21:00", "2027-01-01 01:15", "deansgate nq picc", 0.2,
                "No trams through St Peter's Square after 21:00"]
        self.assertTrue(core.same_tr(hand, NYE_ROW))
        self.assertTrue(core.same_tr(NYE_ROW, hand))
        # Another line, or the same stretch on another night, is a different closure.
        self.assertFalse(core.same_tr(["2026-12-31 21:00", "2027-01-01 01:15", "bury", 0.2, "No trams to Bury"], NYE_ROW))
        self.assertFalse(core.same_tr(["2026-12-30 21:00", "2026-12-31 01:15", "deansgate nq picc", 0.2,
                                       "No trams through St Peter's Square after 21:00"], NYE_ROW))
        # A train row at the same place and time is not a tram closure.
        self.assertFalse(core.same_tr(["2026-12-31 21:00", "2027-01-01 01:15", "deansgate picc", 0.2,
                                       "No trains between Deansgate and Piccadilly"], NYE_ROW))

    def test_same_input_same_output(self):
        a, b = self.src.parse(self.raw, NOW), self.src.parse(self.raw, NOW)
        self.assertEqual(core.key(a), core.key(b))

    def test_still_shown_while_under_way(self):
        during = D.datetime(2026, 12, 31, 23, 30, tzinfo=core.UTC)
        self.assertEqual(self.src.parse(self.raw, during)["TR"], [NYE_ROW])

    def test_gone_once_over(self):
        after = D.datetime(2027, 1, 1, 2, 0, tzinfo=core.UTC)
        self.assertEqual(self.src.parse(self.raw, after)["TR"], [])

    def test_not_shown_more_than_a_week_ahead(self):
        early = D.datetime(2026, 12, 24, 20, 0, tzinfo=core.UTC)
        self.assertEqual(self.src.parse(self.raw, early)["TR"], [])

    def test_accepts_text_as_well_as_bytes(self):
        self.assertEqual(self.src.parse(self.raw.decode("utf-8"), NOW)["TR"], [NYE_ROW])


class Times(unittest.TestCase):
    def test_winter_times_are_unchanged(self):
        got = rows(record())
        self.assertEqual(got, [["2026-12-30 05:00", "2026-12-31 01:00", "bury", 0.2,
                                "No trams between Whitefield and Bury"]])

    def test_summer_times_move_one_hour(self):
        # 04:30 UTC on 19 June is 05:30 in the UK; 23:00 UTC on 20 June is midnight on the 21st.
        r = record(periods=(("2027-06-19T04:30:00.000Z", "2027-06-20T23:00:00.000Z"),), edited="2027-06-10T09:00:00Z")
        got = rows(r, now=SUMMER, stamp="2027-06-15T09:59:00.000Z")
        self.assertEqual(got, [["2027-06-19 05:30", "2027-06-21 00:00", "bury", 0.2,
                                "No trams between Whitefield and Bury"]])
        self.assertTrue(core.ok_tr(got[0], core.uk(SUMMER).date()))

    def test_offset_times_are_understood(self):
        r = record(periods=(("2027-06-19T05:30:00+01:00", "2027-06-21T00:00:00+01:00"),))
        got = rows(r, now=SUMMER, stamp="2027-06-15T09:59:00.000Z")
        self.assertEqual(got[0][:2], ["2027-06-19 05:30", "2027-06-21 00:00"])

    def test_times_with_no_zone_are_not_trusted(self):
        self.assertEqual(rows(record(periods=(("2026-12-30T05:00:00", "2026-12-31T01:00:00"),))), [])

    def test_several_date_ranges(self):
        nights = [(f"2026-12-{d}T21:00:00.000Z", f"2026-12-{d + 1}T05:00:00.000Z") for d in (27, 28, 29, 30)]
        nights += [("2027-01-02T21:00:00.000Z", "2027-01-03T05:00:00.000Z"),
                   ("2027-01-03T21:00:00.000Z", "2027-01-04T05:00:00.000Z"),
                   ("2027-01-20T21:00:00.000Z", "2027-01-21T05:00:00.000Z")]
        got = rows(record(periods=nights))
        # Nights already over are dropped, then the next three only.
        self.assertEqual([r[:2] for r in got], [["2026-12-29 21:00", "2026-12-30 05:00"],
                                                ["2026-12-30 21:00", "2026-12-31 05:00"],
                                                ["2027-01-02 21:00", "2027-01-03 05:00"]])

    def test_planned_closure_under_way_keeps_its_real_end(self):
        r = record(periods=(("2026-12-27T05:00:00.000Z", "2027-01-10T23:59:00.000Z"),))
        self.assertEqual(rows(r)[0][:2], ["2026-12-27 05:00", "2027-01-10 23:59"])

    def test_end_date_too_far_off_is_not_believed(self):
        self.assertEqual(rows(record(periods=(("2026-12-27T05:00:00.000Z", "2027-06-30T23:59:00.000Z"),))), [])
        self.assertEqual(rows(record(periods=(("2026-12-27T05:00:00.000Z", "3202-01-10T23:59:00.000Z"),))), [])

    def test_start_date_too_long_ago_is_not_believed(self):
        # 2016 typed for 2026, or the year 202: without this the closure would be shown as already under way.
        self.assertEqual(rows(record(periods=(("2016-12-30T05:00:00.000Z", "2026-12-31T01:00:00.000Z"),))), [])
        self.assertEqual(rows(record(periods=(("0202-12-30T05:00:00.000Z", "2026-12-31T01:00:00.000Z"),))), [])
        self.assertEqual(rows(record(periods=(("0001-01-01T00:00:00+05:00", "2026-12-31T01:00:00.000Z"),))), [])
        # One bad range does not spoil a good one in the same record, or another record.
        both = (("0202-12-30T05:00:00.000Z", "2026-12-31T01:00:00.000Z"), ("2026-12-30T05:00:00.000Z", "2026-12-31T01:00:00.000Z"))
        self.assertEqual([r[:2] for r in rows(record(periods=both))], [["2026-12-30 05:00", "2026-12-31 01:00"]])

    def test_open_ended_record_with_an_odd_start_cannot_stop_the_source(self):
        odd = record("Bury Line - Disruption", "There is currently no service between Whitefield and Bury.",
                     periods=(("0202-12-29T10:40:00.000Z", ""),), planned="false", edited="2026-12-29T10:41:00.000Z")
        got = rows(odd, record("Altrincham Line", "No trams between Timperley and Altrincham."))
        self.assertEqual([r[4] for r in got], ["No trams between Timperley and Altrincham"])

    def test_backwards_range_is_dropped(self):
        self.assertEqual(rows(record(periods=(("2026-12-31T05:00:00.000Z", "2026-12-30T05:00:00.000Z"),))), [])


class LiveAlerts(unittest.TestCase):
    OPEN = (("2026-12-29T10:40:00.000Z", ""),)

    def test_no_end_date_gets_a_short_moving_end(self):
        r = record("Bury Line - Disruption", "There is currently no service between Whitefield and Bury.",
                   periods=self.OPEN, planned="false", edited="2026-12-29T10:41:00.000Z")
        # Checked at 12:00: an hour on is 13:00, which is already on the hour.
        self.assertEqual(rows(r), [["2026-12-29 10:40", "2026-12-29 13:00", "bury", 0.2,
                                    "No trams between Whitefield and Bury"]])
        # Checked at 13:35: an hour on is 14:35, rounded up to 15:00. The end has moved on,
        # so the alert lasts only while it is still reported.
        later = NOW + D.timedelta(minutes=95)
        self.assertEqual(rows(r, now=later, stamp="2026-12-29T13:33:00.000Z")[0][:2],
                         ["2026-12-29 10:40", "2026-12-29 15:00"])

    def test_live_alert_changes_once_an_hour_and_ends_within_two_hours(self):
        # Every open page reloads when the public file changes, so the row must not move at every check.
        r = record("Bury Line - Disruption", "There is currently no service between Whitefield and Bury.",
                   periods=self.OPEN, planned="false", edited="2026-12-29T10:41:00.000Z")
        ends = {}
        for minutes in (4, 19, 34, 49, 60, 64, 79, 94, 109, 120, 124):
            now = NOW + D.timedelta(minutes=minutes)
            got = rows(r, now=now)
            self.assertEqual(len(got), 1, minutes)
            ends[minutes] = got[0][1]
            left = core.from_uk(got[0][1][:10], got[0][1][11:]) - now
            self.assertTrue(D.timedelta(minutes=60) <= left <= D.timedelta(minutes=120), (minutes, got[0][1]))
        self.assertEqual(ends, {4: "2026-12-29 14:00", 19: "2026-12-29 14:00", 34: "2026-12-29 14:00",
                                49: "2026-12-29 14:00", 60: "2026-12-29 14:00",
                                64: "2026-12-29 15:00", 79: "2026-12-29 15:00", 94: "2026-12-29 15:00",
                                109: "2026-12-29 15:00", 120: "2026-12-29 15:00",
                                124: "2026-12-29 16:00"})

    def test_no_end_date_and_not_edited_lately_is_left_out(self):
        r = record(periods=self.OPEN, planned="false", edited="2026-12-27T11:59:00.000Z")
        self.assertEqual(rows(r), [])
        self.assertEqual(len(rows(record(periods=self.OPEN, planned="false", edited="2026-12-27T12:01:00.000Z"))), 1)

    def test_entered_a_moment_after_the_run_began(self):
        # The run's clock is read before the fetch, so a record can be a few minutes "in the future".
        r = record("Bury Line - Disruption", "There is currently no service between Whitefield and Bury.",
                   periods=(("2026-12-29T12:03:00.000Z", ""),), planned="false", edited="2026-12-29T12:04:10.000Z")
        self.assertEqual(rows(r, stamp="2026-12-29T12:05:00.000Z"),
                         [["2026-12-29 12:03", "2026-12-29 13:00", "bury", 0.2, "No trams between Whitefield and Bury"]])
        # Further ahead than that is not a live alert.
        r = record(periods=(("2026-12-29T12:03:00.000Z", ""),), planned="false", edited="2026-12-29T12:20:00.000Z")
        self.assertEqual(rows(r), [])

    def test_no_end_date_and_no_edit_time_is_left_out(self):
        self.assertEqual(rows(record(periods=self.OPEN, planned="false", edited="")), [])

    def test_no_end_date_and_not_started_is_left_out(self):
        r = record(periods=(("2026-12-30T05:00:00.000Z", ""),), edited="2026-12-29T10:41:00.000Z")
        self.assertEqual(rows(r), [])

    def test_stale_feed_drops_live_alerts_but_keeps_planned_ones(self):
        live = record("Eccles Line - Disruption", "No service between MediaCityUK and Eccles.",
                      periods=self.OPEN, planned="false", edited="2026-12-29T10:41:00.000Z")
        out = BodsTrams().parse(feed(live, record(), stamp="2026-12-29T07:00:00.000Z"), NOW)
        self.assertEqual([r[4] for r in out["TR"]], ["No trams between Whitefield and Bury"])
        self.assertTrue(any("time stamp" in n for n in out["_notes"]))

    def test_unplanned_with_end_time_runs_out_early(self):
        r = record(periods=(("2026-12-29T10:40:00.000Z", "2026-12-29T23:00:00.000Z"),), planned="false")
        self.assertEqual(rows(r)[0][:2], ["2026-12-29 10:40", "2026-12-29 13:00"])
        # The feed's own end is used when it comes sooner.
        r = record(periods=(("2026-12-29T10:40:00.000Z", "2026-12-29T12:45:00.000Z"),), planned="false")
        self.assertEqual(rows(r)[0][:2], ["2026-12-29 10:40", "2026-12-29 12:45"])

    def test_summer_live_alert(self):
        r = record(periods=(("2027-06-15T09:10:00.000Z", ""),), planned="false", edited="2027-06-15T09:12:00.000Z")
        got = rows(r, now=SUMMER, stamp="2027-06-15T09:59:00.000Z")
        # 10:00 UTC is 11:00 UK time in summer, so the end an hour on is 12:00.
        self.assertEqual(got[0][:2], ["2027-06-15 10:10", "2027-06-15 12:00"])
        # Checked at 11:20 UK time: an hour on is 12:20, rounded up to 13:00.
        got = rows(r, now=SUMMER + D.timedelta(minutes=20), stamp="2027-06-15T10:19:00.000Z")
        self.assertEqual(got[0][:2], ["2027-06-15 10:10", "2027-06-15 13:00"])


class LeftOut(unittest.TestCase):
    def test_baseline_is_published(self):
        self.assertEqual(len(rows(record())), 1)

    def test_bus_records(self):
        self.assertEqual(rows(record(mode="bus")), [])
        self.assertEqual(rows(record(mode="")), [])

    def test_other_publishers(self):
        self.assertEqual(rows(record(who="Merseytravel")), [])
        self.assertEqual(rows(record(who="WYCA")), [])

    def test_lift_faults(self):
        lift = "<EquipmentReason>liftFailure</EquipmentReason>"
        self.assertEqual(rows(record(reason=lift)), [])
        self.assertEqual(rows(record(reason="<EquipmentReason>escalatorFailure</EquipmentReason>")), [])
        # Also by title, in case the reason is entered wrongly.
        self.assertEqual(rows(record(summary="Bury Tram Stop - Lift out of service")), [])

    def test_test_entries(self):
        self.assertEqual(rows(record(summary="EMS Test Entry - Summary")), [])
        self.assertEqual(rows(record(summary="TEST - please ignore")), [])
        self.assertEqual(rows(record(summary="Testing the new system")), [])
        self.assertEqual(rows(record(summary="TEST2 Bury line")), [])
        self.assertEqual(rows(record(summary="Bury line test_entry")), [])
        self.assertEqual(rows(record(summary="Bury line (tested)")), [])
        # A word that merely contains "test" is not a test entry.
        self.assertEqual(len(rows(record(summary="City centre protest - Bury line"))), 1)

    def test_expired_records(self):
        self.assertEqual(rows(record(periods=(("2026-03-09T00:01:00.000Z", "2026-03-14T23:59:00.000Z"),))), [])
        self.assertEqual(rows(record(periods=(("2026-12-28T05:00:00.000Z", "2026-12-29T12:00:00.000Z"),))), [])

    def test_more_than_a_week_ahead(self):
        self.assertEqual(rows(record(periods=(("2027-01-05T12:00:00.000Z", "2027-01-06T12:00:00.000Z"),))), [])
        self.assertEqual(len(rows(record(periods=(("2027-01-05T11:59:00.000Z", "2027-01-06T12:00:00.000Z"),)))), 1)

    def test_closed_or_draft_records(self):
        self.assertEqual(rows(record(progress="closed")), [])
        self.assertEqual(rows(record(progress="draft")), [])
        self.assertEqual(len(rows(record(progress="published"))), 1)

    def test_publication_window(self):
        over = "<PublicationWindow><StartTime>2026-12-01T00:00:00Z</StartTime><EndTime>2026-12-29T11:00:00Z</EndTime></PublicationWindow>"
        not_yet = "<PublicationWindow><StartTime>2026-12-29T18:00:00Z</StartTime></PublicationWindow>"
        typo = "<PublicationWindow><StartTime>2026-12-01T00:00:00Z</StartTime><EndTime>3202-02-14T23:59:00.000Z</EndTime></PublicationWindow>"
        self.assertEqual(rows(record(window=over)), [])
        self.assertEqual(rows(record(window=not_yet)), [])
        self.assertEqual(len(rows(record(window=typo))), 1)

    def test_vague_notices(self):
        for text in (
            "Trams may be busier than usual. Please allow extra time for your journey.",
            "Minor delays on the Bury line due to an earlier tram fault.",
            "Services may be suspended at short notice between Whitefield and Bury.",
            "There are no changes to tram services between Whitefield and Bury.",
            "No trams will be affected between Whitefield and Bury.",
            "Trams will not run to the usual timetable between Whitefield and Bury.",
            "The car park at Whitefield tram stop is closed.",
            "The ticket office at Bury is closed.",
        ):
            self.assertIsNone(message(text), text)

    def test_all_clear_notices(self):
        for text in (
            "Trams are now running again between Whitefield and Bury after the earlier suspension.",
            "Services have resumed between Whitefield and Bury and are no longer suspended.",
            "The Bury line has reopened following the closure.",
        ):
            self.assertIsNone(message(text), text)
        self.assertIsNone(message("No trams between Whitefield and Bury.", summary="Bury line - service resumed"))
        self.assertIsNone(message("No trams between Whitefield and Bury.", summary="Bury line - good service"))

    def test_no_known_area(self):
        out = BodsTrams().parse(feed(record("Sale Line Works", "No trams will run between Sale and Brooklands.")), NOW)
        self.assertEqual(out["TR"], [])
        self.assertEqual(out["_notes"], ["left out tram notice 'Sale Line Works': could not tell which area it is in"])

    def test_vague_notice_is_noted_for_the_maintainer(self):
        out = BodsTrams().parse(feed(record("Bury Line Update", "Trams may be busier than usual.")), NOW)
        self.assertEqual(out["TR"], [])
        self.assertEqual(out["_notes"],
                         ["left out tram notice 'Bury Line Update': it does not plainly say trams are not running"])

    def test_mixed_bus_and_tram_notice_must_name_trams(self):
        self.assertIsNone(message("There will be no service between Whitefield and Bury.", mode="bus tram"))
        self.assertEqual(message("There will be no tram service between Whitefield and Bury.", mode="bus tram"),
                         "No trams between Whitefield and Bury")

    def test_odd_records_are_skipped_quietly(self):
        odd = "<PtSituationElement><ParticipantRef>TfGM</ParticipantRef></PtSituationElement>"
        self.assertEqual(len(rows(record(), odd)), 1)


class Wording(unittest.TestCase):
    def test_between(self):
        cases = {
            "To allow the event to take place safely, from 9pm until end of service on Thursday 31 December, no trams "
            "will operate between Deansgate-Castlefield and Exchange Square/Market Street/Piccadilly Gardens.":
                "No trams between Deansgate-Castlefield and Exchange Square/Market Street/Piccadilly Gardens",
            "Services are suspended between Whitefield and Bury due to a signalling fault.":
                "No trams between Whitefield and Bury",
            "Trams are not running between Timperley and Altrincham on Thursday 31 December.":
                "No trams between Timperley and Altrincham",
            "Services between Victoria and Rochdale Town Centre are suspended.":
                "No trams between Victoria and Rochdale Town Centre",
            "The line is closed between St. Peter's Square and Piccadilly Gardens. Please allow extra time.":
                "No trams between St Peter's Square and Piccadilly Gardens",
            "Due to a tram fault there is currently no service between Shaw and Crompton and Rochdale Town Centre.":
                "No trams between Shaw and Crompton and Rochdale Town Centre",
            "Due to a points failure trams cannot run between Victoria and Rochdale Town Centre.":
                "No trams between Victoria and Rochdale Town Centre",
            "Trams are unable to run between Wythenshawe Town Centre and Manchester Airport.":
                "No trams between Wythenshawe Town Centre and Manchester Airport",
            "Engineers are working on the track.\n\nNo Metrolink services will operate between Bury and Whitefield Thursday 31 December.":
                "No trams between Bury and Whitefield",
        }
        for text, want in cases.items():
            self.assertEqual(message(text), want, text)

    def test_replacement_buses(self):
        self.assertEqual(message("A replacement bus service will run between Whitefield and Bury."),
                         "Buses replace trams between Whitefield and Bury")
        got = rows(record("Bury Line Works", "A replacement bus service will run between Whitefield and Bury."))
        self.assertEqual(got[0][3], 0.15)
        # Buses on their own, with no stretch named, are too vague.
        self.assertIsNone(message("Replacement buses will be available from Bury."))

    def test_between_must_belong_to_the_closure(self):
        # The stretch named here is where the shuttle runs, not where trams have stopped.
        text = "Trams are not running to Manchester Airport, and a shuttle tram runs between Victoria and Piccadilly."
        got = rows(record("Airport Line", text))
        self.assertEqual(got[0][4], "No trams to Manchester Airport")
        self.assertEqual(got[0][2], "wyth")
        # The same with no comma to help.
        text = "Trams are not running to the Airport and a shuttle tram runs between Victoria and Piccadilly."
        self.assertEqual(message(text, summary="Manchester Airport Line"), "No trams to the Airport")
        # Nothing here says where there is no service, and the stretch named is about ticket checks: left out.
        self.assertIsNone(message("There is no service today and ticket checks continue between Victoria and Piccadilly."))
        # Words that do belong between the two are fine.
        self.assertEqual(message("The line is closed in both directions between Victoria and Bury."),
                         "No trams between Victoria and Bury")
        self.assertEqual(message("There is no service on the Bury line between Victoria and Bury."),
                         "No trams between Victoria and Bury")
        self.assertEqual(message("The line between Victoria and Bury will be closed."), "No trams between Victoria and Bury")
        self.assertEqual(message("Buses will replace trams between Victoria and Bury."),
                         "Buses replace trams between Victoria and Bury")
        self.assertEqual(message("No trams to Bury and Radcliffe."), "No trams to Bury and Radcliffe")

    def test_no_trams_to_somewhere(self):
        cases = {
            "From Thursday 31 December no trams will run to Bury or Radcliffe until Friday 1 January.":
                "No trams to Bury or Radcliffe",
            "There is no service on the Eccles line due to a power fault.": "No trams on the Eccles line",
            "No trams through St Peter's Square after 9pm.": "No trams through St Peter's Square",
            "There will be no trams between Cornbrook and the city centre, and customers should use Deansgate.":
                "No trams between Cornbrook and the city centre",
            "Services are suspended on the Eccles line due to a power fault.": "No trams on the Eccles line",
            "Trams will not run through to Bury.": "No trams through to Bury",
        }
        for text, want in cases.items():
            self.assertEqual(message(text), want, text)

    def test_publishers_own_sentence_as_a_last_resort(self):
        self.assertEqual(message("The Bury line is closed."), "Trams: The Bury line is closed")
        self.assertEqual(message("Altrincham tram stop is closed all day."), "Altrincham tram stop is closed all day")
        # No place the site knows in the sentence: left out.
        self.assertIsNone(message("There will be no trams.", summary="Service update"))

    def test_times_are_not_taken_for_places(self):
        self.assertEqual(message("There will be no trams on the Bury line between 9pm and 6am."),
                         "No trams on the Bury line")
        week = (("2027-01-04T05:00:00.000Z", "2027-01-09T01:00:00.000Z"),)       # Monday morning to Friday night
        self.assertEqual(message("No trams between Monday and Friday on the Bury line.", summary="Bury line", periods=week),
                         "No trams between Monday and Friday on the Bury line")
        self.assertIsNone(message("No trams between Monday and Friday.", summary="Service update", periods=week))

    def test_reasons_are_not_taken_for_places(self):
        # "suspended in the interest of safety" names no place, so the publisher's sentence is used instead.
        self.assertEqual(message("Bury line services are suspended in the interest of safety."),
                         "Trams: Bury line services are suspended in the interest of safety")
        self.assertEqual(message("Bury tram stop is closed to customers."), "Bury tram stop is closed to customers")

    def test_advice_text_is_read_too(self):
        r = record("Bury Line Works", "Essential track work is taking place.",
                   advice="No trams will run between Whitefield and Bury.")
        self.assertEqual(rows(r)[0][4], "No trams between Whitefield and Bury")

    def test_message_is_never_too_long(self):
        long_name = "Deansgate-Castlefield " * 8
        self.assertIsNone(message(f"No trams will run between {long_name}and Bury.", summary="Service update"))
        text = "No trams to Bury " + "and beyond the far end of the line " * 5 + "."
        got = message(text)
        self.assertTrue(got is None or len(got) <= 140)

    def test_markup_and_odd_characters_are_cleaned(self):
        got = message("<p>No trams will run between Whitefield\u00a0and Bury.</p>")
        self.assertEqual(got, "No trams between Whitefield and Bury")


class CertainHours(unittest.TestCase):
    """A closure for part of the day must never be shown all day."""
    WHOLE_DAY = (("2026-12-31T00:00:00.000Z", "2026-12-31T23:59:00.000Z"),)
    TEXT = "From 9pm until end of service, no trams will operate between Deansgate-Castlefield and Exchange Square."

    def test_clock_times_with_whole_day_dates_are_left_out(self):
        out = BodsTrams().parse(feed(record("New Year's Eve", self.TEXT, periods=self.WHOLE_DAY)), NOW)
        self.assertEqual(out["TR"], [])
        self.assertEqual(out["_notes"],
                         ["left out tram notice 'New Year's Eve': it is for certain hours but its dates cover whole days"])

    def test_clock_times_with_matching_dates_are_published(self):
        evening = (("2026-12-31T21:00:00.000Z", "2027-01-01T02:00:00.000Z"),)
        got = rows(record("New Year's Eve", self.TEXT, periods=evening))
        self.assertEqual(got, [["2026-12-31 21:00", "2027-01-01 02:00", "deansgate vic nq", 0.2,
                                "No trams between Deansgate-Castlefield and Exchange Square"]])

    def test_each_night_wording_anywhere_in_the_notice(self):
        text = "Work takes place each night this week. No trams will run between Whitefield and Bury while it does."
        week = (("2026-12-28T00:00:00.000Z", "2027-01-03T23:59:00.000Z"),)
        self.assertEqual(rows(record("Bury Line Works", text, periods=week)), [])
        # Entered night by night, the same notice is fine: only the short spans are used.
        mixed = week + (("2026-12-29T21:00:00.000Z", "2026-12-30T05:00:00.000Z"),)
        self.assertEqual([r[:2] for r in rows(record("Bury Line Works", text, periods=mixed))],
                         [["2026-12-29 21:00", "2026-12-30 05:00"]])

    def test_whole_day_closures_with_no_clock_times_are_published(self):
        text = "From Monday 28 December until Sunday 3 January, no trams will run between Whitefield and Bury."
        week = (("2026-12-28T00:00:00.000Z", "2027-01-03T23:59:00.000Z"),)
        self.assertEqual(rows(record("Bury Line Works", text, periods=week)),
                         [["2026-12-28 00:00", "2027-01-03 23:59", "bury", 0.2, "No trams between Whitefield and Bury"]])

    def test_start_and_end_of_service_go_with_whole_days(self):
        text = ("From start of service on Saturday 2 January until end of service on Sunday 10 January, "
                "no trams will run between Whitefield and Bury.")
        span = (("2027-01-02T05:00:00.000Z", "2027-01-11T01:00:00.000Z"),)
        self.assertEqual(rows(record("Bury Line Works", text, periods=span)),
                         [["2027-01-02 05:00", "2027-01-11 01:00", "bury", 0.2, "No trams between Whitefield and Bury"]])

    def test_clock_times_anywhere_in_the_notice_count(self):
        text = "Work will take place between 9pm and 5am. No trams will run between Whitefield and Bury."
        week = (("2026-12-28T00:00:00.000Z", "2027-01-03T23:59:00.000Z"),)
        self.assertEqual(rows(record("Bury Line Works", text, periods=week)), [])
        r = record("Bury Line Works", "No trams will run between Whitefield and Bury.", periods=week,
                   advice="The closure starts at 21:00.")
        self.assertEqual(rows(r), [])

    def test_opening_hours_in_the_small_print_do_not_count(self):
        text = ("No trams will run between Whitefield and Bury. For help call the contact centre. "
                "Lines are open from 7am to 8pm Monday to Friday.")
        week = (("2026-12-28T00:00:00.000Z", "2027-01-03T23:59:00.000Z"),)
        self.assertEqual(len(rows(record("Bury Line Works", text, periods=week))), 1)


class NamedDays(unittest.TestCase):
    """The feed's dates must agree with the days the notice names."""
    NOTE = ["left out tram notice 'Bury Line Works': its dates in the feed do not match the days it names"]

    def out(self, text, start, end, **kw):
        return BodsTrams().parse(feed(record("Bury Line Works", text, periods=((start, end),), **kw)), NOW)

    def test_dates_that_only_say_when_to_show_the_notice(self):
        # Another publisher in the real feed does this: shown from 23 December for work on the 31st.
        text = "On Thursday 31 December, no trams will run between Whitefield and Bury."
        out = self.out(text, "2026-12-23T12:57:00.000Z", "2026-12-31T23:59:00.000Z")
        self.assertEqual((out["TR"], out["_notes"]), ([], self.NOTE))

    def test_one_day_named_and_dates_for_that_day(self):
        text = "On Thursday 31 December, no trams will run between Whitefield and Bury."
        out = self.out(text, "2026-12-31T00:00:00.000Z", "2026-12-31T23:59:00.000Z")
        self.assertEqual(out["TR"], [["2026-12-31 00:00", "2026-12-31 23:59", "bury", 0.2,
                                      "No trams between Whitefield and Bury"]])
        # End of service after midnight still belongs to that day.
        out = self.out(text, "2026-12-31T05:00:00.000Z", "2027-01-01T01:30:00.000Z")
        self.assertEqual(len(out["TR"]), 1)

    def test_one_day_named_but_dates_run_on(self):
        text = "On Thursday 31 December, no trams will run between Whitefield and Bury."
        out = self.out(text, "2026-12-31T00:00:00.000Z", "2027-01-03T23:59:00.000Z")
        self.assertEqual((out["TR"], out["_notes"]), ([], self.NOTE))

    def test_from_and_until(self):
        text = "From Wednesday 30 December until Sunday 10 January no trams will run between Whitefield and Bury."
        self.assertEqual(len(self.out(text, "2026-12-30T05:00:00.000Z", "2027-01-10T23:59:00.000Z")["TR"]), 1)
        self.assertEqual(self.out(text, "2026-12-20T05:00:00.000Z", "2027-01-10T23:59:00.000Z")["TR"], [])
        self.assertEqual(self.out(text, "2026-12-30T05:00:00.000Z", "2027-01-20T23:59:00.000Z")["TR"], [])

    def test_from_a_day_with_no_end(self):
        text = "From Monday 28 December no trams will run between Whitefield and Bury until further notice."
        self.assertEqual(len(self.out(text, "2026-12-28T05:00:00.000Z", "2027-02-28T23:59:00.000Z")["TR"]), 1)
        self.assertEqual(self.out(text, "2026-12-21T05:00:00.000Z", "2027-02-28T23:59:00.000Z")["TR"], [])

    def test_until_a_day_with_no_start(self):
        text = "No trams will run between Whitefield and Bury until Friday 8 January."
        self.assertEqual(len(self.out(text, "2026-11-02T05:00:00.000Z", "2027-01-08T23:59:00.000Z")["TR"]), 1)
        self.assertEqual(self.out(text, "2026-11-02T05:00:00.000Z", "2027-01-20T23:59:00.000Z")["TR"], [])

    def test_year_is_the_nearest_one(self):
        # "2 January" read on 29 December 2026 means 2027.
        text = "On Saturday 2 January no trams will run between Whitefield and Bury."
        self.assertEqual(len(self.out(text, "2027-01-02T05:00:00.000Z", "2027-01-03T01:00:00.000Z")["TR"]), 1)
        text = "On Saturday 2 January 2027 no trams will run between Whitefield and Bury."
        self.assertEqual(len(self.out(text, "2027-01-02T05:00:00.000Z", "2027-01-03T01:00:00.000Z")["TR"]), 1)

    def test_days_elsewhere_in_the_notice_are_used_when_the_closure_names_none(self):
        text = "Thursday 31 December\nNo trams will run between Whitefield and Bury."
        self.assertEqual(self.out(text, "2026-12-23T12:57:00.000Z", "2026-12-31T23:59:00.000Z")["TR"], [])
        self.assertEqual(len(self.out(text, "2026-12-31T05:00:00.000Z", "2026-12-31T23:59:00.000Z")["TR"]), 1)

    def test_summer_day_boundary(self):
        # In summer the UK day starts at 23:00 UTC the evening before.
        text = "On Saturday 19 June no trams will run between Whitefield and Bury."
        r = record("Bury Line Works", text, periods=(("2027-06-18T23:00:00.000Z", "2027-06-19T23:30:00.000Z"),))
        got = rows(r, now=SUMMER, stamp="2027-06-15T09:59:00.000Z")
        self.assertEqual([x[:2] for x in got], [["2027-06-19 00:00", "2027-06-20 00:30"]])
        r = record("Bury Line Works", text, periods=(("2027-06-18T22:30:00.000Z", "2027-06-19T23:30:00.000Z"),))
        self.assertEqual(rows(r, now=SUMMER, stamp="2027-06-15T09:59:00.000Z"), [])


class LooseDays(unittest.TestCase):
    """A closure that names a weekday, "this weekend" or "today" but no date must start on such a day."""
    WEEKEND = (("2027-01-02T05:00:00.000Z", "2027-01-04T01:00:00.000Z"),)        # Saturday morning to Sunday night
    FROM_NOW = (("2026-12-29T09:00:00.000Z", "2027-01-04T01:00:00.000Z"),)       # Tuesday: when the notice went up

    def test_this_weekend(self):
        text = "Trams won't be running between Eccles and MediaCityUK this weekend."
        self.assertEqual(rows(record("Eccles Line", text, periods=self.WEEKEND)),
                         [["2027-01-02 05:00", "2027-01-04 01:00", "sq", 0.2, "No trams between Eccles and MediaCityUK"]])
        out = BodsTrams().parse(feed(record("Eccles Line", text, periods=self.FROM_NOW)), NOW)
        self.assertEqual(out["TR"], [])
        self.assertEqual(out["_notes"],
                         ["left out tram notice 'Eccles Line': its dates in the feed do not match the days it names"])

    def test_a_weekday_on_its_own(self):
        text = "No trams will run between Whitefield and Bury on Sunday."
        sunday = (("2027-01-03T05:00:00.000Z", "2027-01-04T01:00:00.000Z"),)
        self.assertEqual(len(rows(record("Bury Line Works", text, periods=sunday))), 1)
        self.assertEqual(rows(record("Bury Line Works", text, periods=self.FROM_NOW)), [])
        # The small hours after the day named still belong to it.
        late = (("2027-01-04T00:30:00.000Z", "2027-01-04T05:00:00.000Z"),)
        self.assertEqual(len(rows(record("Bury Line Works", text, periods=late))), 1)

    def test_until_a_weekday_does_not_fix_the_start(self):
        text = "No trams will run between Whitefield and Bury until Sunday."
        self.assertEqual(len(rows(record("Bury Line Works", text, periods=self.FROM_NOW))), 1)

    def test_weekday_is_read_in_uk_time(self):
        # 23:30 UTC on Sunday 20 June is 00:30 on Monday in the UK.
        text = "No trams will run between Whitefield and Bury on Monday morning."
        r = record("Bury Line Works", text, periods=(("2027-06-20T23:30:00.000Z", "2027-06-21T11:00:00.000Z"),))
        got = rows(r, now=SUMMER, stamp="2027-06-15T09:59:00.000Z")
        self.assertEqual([x[:2] for x in got], [["2027-06-21 00:30", "2027-06-21 12:00"]])

    def test_today_and_tonight_do_not_go_with_several_days(self):
        text = "There will be no trams between Whitefield and Bury tonight."
        self.assertEqual(len(rows(record("Bury Line", text, periods=NIGHT))), 1)
        self.assertEqual(rows(record("Bury Line", text, periods=self.FROM_NOW)), [])

    def test_a_date_in_the_closure_is_checked_instead(self):
        text = "No trams will run between Whitefield and Bury on Saturday 2 and Sunday 3 January."
        self.assertEqual(len(rows(record("Bury Line Works", text, periods=self.WEEKEND))), 1)
        self.assertEqual(rows(record("Bury Line Works", text, periods=self.FROM_NOW)), [])
        text = "No trams will run between Whitefield and Bury on 2-3 January."
        self.assertEqual(len(rows(record("Bury Line Works", text, periods=self.WEEKEND))), 1)
        self.assertEqual(rows(record("Bury Line Works", text, periods=self.FROM_NOW)), [])


class NotReallyStopped(unittest.TestCase):
    """Wording that mentions "no trams", "suspended" or "closed" without saying trams have stopped."""

    def test_denials(self):
        for text in (
            "No trams are expected to be affected between Whitefield and Bury.",
            "No service between Whitefield and Bury is affected.",
            "Trams to Manchester Airport are running; no tram services on the Bury line are affected.",
            "Services will not be suspended between Whitefield and Bury.",
            "The Bury line is not closed.",
            "The Bury line isn't closed.",
            "There are no planned line closures on the Bury line.",
            "No trams will be cancelled between Whitefield and Bury.",
            "No service information is available at Bury.",
            "Market Street closure - Market Street tram stop remains open.",
        ):
            self.assertIsNone(message(text), text)

    def test_late_or_fewer_trams_are_not_no_trams(self):
        for text in (
            "Trams are not running on time on the Bury line.",
            "Trams are not running to timetable between Whitefield and Bury.",
            "Trams are not running as frequently between Whitefield and Bury.",
            "Trams will not run as often on the Bury line.",
            "Trams are not running every 6 minutes on the Bury line.",
            "Trams are not running at the usual frequency on the Bury line.",
            "Some services are not running between Whitefield and Bury.",
            "The first tram from Bury is suspended.",
            "The 05:30 tram from Bury will not run.",
            "The 05:30 service from Bury will not run.",
            "Evening services are suspended between Whitefield and Bury.",
            "Late night trams are not running between Whitefield and Bury.",
            "There will be no double trams on the Bury line.",
            "There is no direct service between Bury and Piccadilly.",
        ):
            self.assertIsNone(message(text), text)

    def test_something_else_is_suspended(self):
        for text in (
            "Ticket inspections are suspended on the Bury line.",
            "Contactless payment is suspended at Bury.",
            "Replacement bus services will not run between Whitefield and Bury.",
            "Engineers have suspended work on the Bury line.",
        ):
            self.assertIsNone(message(text), text)
        # A bus mentioned before the comma is the cause, not the thing that has stopped.
        self.assertEqual(message("Due to a bus on the tracks, trams are not running between Whitefield and Bury."),
                         "No trams between Whitefield and Bury")
        self.assertEqual(message("Metrolink has suspended services between Whitefield and Bury."),
                         "No trams between Whitefield and Bury")
        # "this morning" says when the fault was, not which trams.
        self.assertEqual(message("Due to a points failure this morning trams are not running between Victoria and Bury."),
                         "No trams between Victoria and Bury")

    def test_only_if(self):
        for text in (
            "If the strike goes ahead, there will be no trams between Whitefield and Bury.",
            "Should industrial action go ahead, no trams will run between Whitefield and Bury.",
            "Unless the fault is fixed, no trams will run between Whitefield and Bury.",
            "No trams would run between Whitefield and Bury under the proposed plan.",
            "Trams might not run between Whitefield and Bury.",
        ):
            self.assertIsNone(message(text), text)
        # The month of May is not the word "may".
        may = (("2027-05-01T04:00:00.000Z", "2027-05-02T00:30:00.000Z"),)
        r = record("Bury Line Works", "On Saturday 1 May no trams will run between Whitefield and Bury.", periods=may)
        got = rows(r, now=D.datetime(2027, 4, 28, 10, 0, tzinfo=core.UTC), stamp="2027-04-28T09:59:00.000Z")
        self.assertEqual(got, [["2027-05-01 05:00", "2027-05-02 01:30", "bury", 0.2, "No trams between Whitefield and Bury"]])

    def test_called_off(self):
        for text in (
            "The planned closure of the Bury line has been cancelled.",
            "The closure of the Bury line has been postponed.",
            "Strike action on the Bury line has been suspended.",
            "The strike has been called off. Previously: no trams will run between Whitefield and Bury.",
        ):
            self.assertIsNone(message(text), text)

    def test_an_update_saying_it_is_over_wins_over_older_lines(self):
        text = "UPDATE 14:10: services have resumed.\n\nEarlier: Trams are not running between Whitefield and Bury."
        self.assertIsNone(message(text))
        r = record("Bury Line", "Trams are not running between Whitefield and Bury.", advice="The line has now reopened.")
        self.assertEqual(rows(r), [])
        # Other lines running normally is not an all-clear for this one.
        self.assertEqual(message("No trams between Whitefield and Bury. All other lines are running normally."),
                         "No trams between Whitefield and Bury")

    def test_replacement_buses_denied(self):
        for text in (
            "There will be no tram replacement buses between Whitefield and Bury.",
            "No replacement buses will run between Whitefield and Bury.",
            "Buses will not replace trams between Whitefield and Bury.",
            "A bus replacement is not required between Whitefield and Bury.",
        ):
            self.assertIsNone(message(text), text)
        self.assertEqual(message("A replacement bus service is operating between Whitefield and Bury, serving all "
                                 "affected tram stops."), "Buses replace trams between Whitefield and Bury")

    def test_one_lines_trams_are_quoted_not_shortened(self):
        # Other lines still run to Victoria, so "No trams to Victoria" would be wrong.
        self.assertEqual(message("Airport line services are not running to Victoria."),
                         "Trams: Airport line services are not running to Victoria")
        self.assertEqual(message("Trams from Altrincham are not running to Piccadilly."),
                         "Trams from Altrincham are not running to Piccadilly")

    def test_each_clause_is_read_by_itself(self):
        self.assertEqual(message("The stop at Victoria is closed but trams run through without stopping."),
                         "Trams: The stop at Victoria is closed")
        self.assertEqual(message("Trams to Manchester Airport are not running; all other lines are unaffected."),
                         "Trams to Manchester Airport are not running")

    def test_quoted_clauses_are_short_and_say_one_thing(self):
        # Cut at the reason or the advice that follows.
        self.assertEqual(message("The Bury line is closed and customers are advised to allow extra time for journeys."),
                         "Trams: The Bury line is closed")
        self.assertEqual(message("Services on the Rochdale via Oldham line are suspended between Oldham Mumps and "
                                 "Rochdale Town Centre due to a tram fault."),
                         "Trams: Services on the Rochdale via Oldham line are suspended between Oldham Mumps and "
                         "Rochdale Town Centre")
        # Too long, or two statements in one: left out.
        self.assertIsNone(message("The Bury line is closed " + "for essential and very important engineering work " * 3 + "."))
        self.assertIsNone(message("The Bury line is closed and the Altrincham line is busy."))
        self.assertEqual(message("Shaw and Crompton tram stop is closed."), "Shaw and Crompton tram stop is closed")

    def test_one_closed_stop_weighs_less_than_a_closed_line(self):
        stop = rows(record("Exchange Square", "Exchange Square tram stop is closed due to building work nearby."))
        self.assertEqual(stop, [["2026-12-30 05:00", "2026-12-31 01:00", "vic nq", 0.1, "Exchange Square tram stop is closed"]])
        line = rows(record("Bury Line", "The Bury line is closed."))
        self.assertEqual(line, [["2026-12-30 05:00", "2026-12-31 01:00", "bury", 0.2, "Trams: The Bury line is closed"]])
        # "No trams" at a stop keeps the full weight.
        none = rows(record("Victoria", "There will be no trams from Victoria tram stop."))
        self.assertEqual(none[0][3:], [0.2, "No trams from Victoria tram stop"])

    def test_where_trams_do_run_is_not_quoted_as_a_closure(self):
        text = "Trams run between Radcliffe and Victoria only due to the closure of the line at Bury."
        self.assertIsNone(message(text))
        text = "Trams will run every 12 minutes during the closure of the Bury line."
        self.assertIsNone(message(text))


class Areas(unittest.TestCase):
    def zones(self, description, summary="Metrolink - Service Update", **kw):
        got = rows(record(summary, description, **kw))
        return got[0][2] if got else None

    def test_from_the_closure_itself(self):
        self.assertEqual(self.zones("No trams between Timperley and Altrincham."), "alt")
        self.assertEqual(self.zones("No trams between Eccles and MediaCityUK."), "sq")
        self.assertEqual(self.zones("No trams between Victoria and Bury."), "vic bury")

    def test_other_places_in_the_small_print_are_not_added(self):
        text = ("No trams will run between Whitefield and Bury. Tickets will be accepted on bus 135 from Piccadilly "
                "Gardens. Customers for Manchester Airport are not affected.")
        self.assertEqual(self.zones(text), "bury")

    def test_stop_names_and_title_help(self):
        self.assertEqual(self.zones("There is no service between Sale and Brooklands.",
                                    stops=("Timperley (Manchester Metrolink)", "Altrincham (Manchester Metrolink)")), "alt")
        self.assertEqual(self.zones("There is no service between Sale and Brooklands.",
                                    summary="Altrincham Line - Disruption"), "alt")

    def test_the_metrolink_suffix_is_not_the_city_centre(self):
        # "(Manchester Metrolink)" on a stop name must not add Piccadilly and Victoria.
        self.assertEqual(self.zones("No trams between Whitefield and Bury.",
                                    stops=("Bury (Manchester Metrolink)",)), "bury")
        self.assertEqual(self.zones("Trams towards Manchester are not running between Timperley and Altrincham."), "alt")

    def test_whole_network(self):
        got = rows(record("Industrial Action", "Due to industrial action there will be no Metrolink services on any line."))
        self.assertEqual(got, [["2026-12-30 05:00", "2026-12-31 01:00",
                                "deansgate nq picc vic ot etihad bury sq tc heaton alt roch", 0.2, "No trams on any line"]])
        self.assertEqual(self.zones("All lines are suspended due to severe weather."),
                         "deansgate nq picc vic ot etihad bury sq tc heaton alt roch")
        # "All other lines" running normally is not a network closure.
        self.assertEqual(self.zones("No trams between Whitefield and Bury; all other lines are unaffected."), "bury")
        # Without those words, a notice that names no place is left out.
        self.assertIsNone(self.zones("There will be no Metrolink services on Christmas Day."))

    def test_the_rest_of_the_notice_is_not_used(self):
        # Other sentences mostly say where to go instead, which is not where the trams have stopped.
        text = "There is no service between Sale and Brooklands. Please use Altrincham Interchange instead."
        self.assertIsNone(self.zones(text))
        text = "No trams will run between Sale and Brooklands. Tickets will be accepted on buses from Piccadilly Gardens."
        self.assertIsNone(self.zones(text))
        text = "There is no service between Sale and Brooklands. Manchester will be busy."
        self.assertIsNone(self.zones(text))

    def test_title_and_ticked_stops_come_before_other_places_in_the_closure(self):
        # The shuttle runs between Victoria and Piccadilly; the closure is on the Airport line.
        text = "Trams are not running to the Airport and a shuttle tram runs between Victoria and Piccadilly."
        self.assertEqual(self.zones(text, summary="Manchester Airport Line"), "wyth")

    def test_another_clause_that_says_trams_are_not_running_is_the_last_resort(self):
        text = "No trams will run between Sale and Brooklands. Replacement buses will run from Altrincham."
        self.assertEqual(self.zones(text), "alt")
        # A bare "Manchester" is too loose to place a closure.
        text = "No trams will run between Sale and Brooklands. Replacement buses will run from Manchester."
        self.assertIsNone(self.zones(text))

    def test_city_centre(self):
        self.assertEqual(self.zones("There will be no trams between Cornbrook and the city centre."),
                         "deansgate nq picc vic")
        self.assertEqual(self.zones("There are currently no trams running through Manchester city centre."),
                         "picc vic deansgate nq")


class Limits(unittest.TestCase):
    def test_at_most_six_rows_soonest_first(self):
        recs = [record(f"Closure {i}", "No trams will run between Whitefield and Bury.",
                       periods=((f"2026-12-30T{20 - i:02d}:00:00.000Z", "2026-12-31T23:00:00.000Z"),)) for i in range(9)]
        got = rows(*recs)
        self.assertEqual(len(got), 6)
        self.assertEqual([r[0] for r in got], [f"2026-12-30 {h:02d}:00" for h in (12, 13, 14, 15, 16, 17)])

    def test_order_in_the_feed_does_not_matter(self):
        a = record("One", "No trams between Whitefield and Bury.")
        b = record("Two", "No trams between Timperley and Altrincham.")
        c = record("Three", "No trams between Eccles and MediaCityUK.",
                   periods=(("2026-12-29T20:00:00.000Z", "2026-12-30T01:00:00.000Z"),))
        self.assertEqual(rows(a, b, c), rows(c, b, a))
        self.assertEqual([r[4] for r in rows(a, b, c)], ["No trams between Eccles and MediaCityUK",
                                                         "No trams between Timperley and Altrincham",
                                                         "No trams between Whitefield and Bury"])

    def test_same_closure_entered_twice_gives_one_row(self):
        self.assertEqual(len(rows(record("One"), record("Two"))), 1)

    def test_every_row_passes_the_site_checks(self):
        recs = [
            record(),
            record("Live", "No service between Eccles and MediaCityUK.", periods=(("2026-12-29T10:40:00.000Z", ""),),
                   planned="false", edited="2026-12-29T10:41:00.000Z"),
            record("Buses", "A replacement bus service will run between Timperley and Altrincham."),
            record("Long", "The Bury line is closed.", periods=(("2026-10-01T05:00:00.000Z", "2027-03-07T23:59:00.000Z"),)),
        ]
        got = rows(*recs)
        self.assertEqual(len(got), 4)
        today = core.uk(NOW).date()
        for r in got:
            self.assertTrue(core.ROW_OK["TR"](r, today), r)
            self.assertIn("tram", r[4].lower())
            self.assertLessEqual(len(r[4]), 140)
            self.assertTrue(set(r[2].split()) <= core.ZONES)


class BadReplies(unittest.TestCase):
    def bad(self, raw):
        with self.assertRaises(core.Bad):
            BodsTrams().parse(raw, NOW)

    def test_empty(self):
        self.bad(b"")
        self.bad(b"   \n")
        self.bad(None)

    def test_web_page(self):
        self.bad(b"<!DOCTYPE html><html><head><title>Sign in</title></head><body>Please log in</body></html>")
        self.bad(b"<html><body><h1>403 Forbidden</h1></body></html>")

    def test_not_xml(self):
        self.bad(b'{"error": "unauthorised"}')
        self.bad(b"PK\x03\x04 not unzipped")
        self.bad(b"<Siri><ServiceDelivery>")

    def test_wrong_document(self):
        self.bad(b"<?xml version='1.0'?><Error><Code>AccessDenied</Code></Error>")
        self.bad(b"<Siri xmlns='http://www.siri.org.uk/siri'><ServiceDelivery/></Siri>")
        self.bad(b"<Siri xmlns='http://www.siri.org.uk/siri'><ServiceDelivery><SituationExchangeDelivery/>"
                 b"</ServiceDelivery></Siri>")

    def test_document_type_is_refused(self):
        self.bad(b'<?xml version="1.0"?><!DOCTYPE Siri [<!ENTITY a "aaaa">]><Siri>&a;</Siri>')

    def test_document_type_is_refused_wherever_it_is(self):
        padding = b"<!-- " + b"x" * 5000 + b" -->"
        self.bad(b'<?xml version="1.0"?>' + padding + b'<!DOCTYPE Siri [<!ENTITY a "aaaa">]><Siri>&a;</Siri>')

    def test_cut_short(self):
        whole = feed(record())
        self.bad(whole[:len(whole) // 2])
        self.bad(whole[:-8])

    def test_wrong_types(self):
        self.bad({"sirisx.xml": b"<Siri/>"})
        self.bad(12345)
        self.bad(b"\xff\xfe\x00\x00 not xml at all")
        self.bad(b'<?xml version="1.0" encoding="no-such-encoding"?><Siri/>')

    def test_no_records(self):
        self.bad(feed(filler=""))

    def test_no_tfgm_records(self):
        self.bad(feed(record(who="Merseytravel"), filler=""))

    def test_mostly_odd_records(self):
        odd = "<PtSituationElement><ParticipantRef>TfGM</ParticipantRef></PtSituationElement>"
        self.bad(feed(odd, odd, odd))

    def test_healthy_feed_with_nothing_to_say_is_fine(self):
        self.assertEqual(BodsTrams().parse(feed(), NOW), {"TR": []})


class Fetching(unittest.TestCase):
    """No network: base.get is swapped for a stand-in."""

    def setUp(self):
        self.calls = []
        self.reply = feed(record())
        self._get = mod.get
        mod.get = self.fake_get

    def tearDown(self):
        mod.get = self._get

    def fake_get(self, url, **kw):
        self.calls.append(url)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def zipped(self, name="sirisx.xml", extra=None):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(name, feed(record()))
            if extra:
                z.writestr(extra, b"<x/>")
        return buf.getvalue()

    def test_without_a_key_the_bulk_file_is_unzipped(self):
        self.reply = self.zipped()
        raw = BodsTrams().fetch({})
        self.assertEqual(self.calls, ["https://data.bus-data.dft.gov.uk/disruptions/download/bulk_archive"])
        self.assertEqual(len(BodsTrams().parse(raw, NOW)["TR"]), 1)

    def test_with_a_key_the_api_is_used_once(self):
        raw = BodsTrams().fetch({"BODS_API_KEY": " abc123/+ "})
        self.assertEqual(self.calls, ["https://data.bus-data.dft.gov.uk/api/v1/siri-sx/?api_key=abc123%2F%2B"])
        self.assertEqual(len(BodsTrams().parse(raw, NOW)["TR"]), 1)

    def test_blank_key_means_no_key(self):
        BodsTrams().fetch({"BODS_API_KEY": "  "})
        self.assertEqual(self.calls, ["https://data.bus-data.dft.gov.uk/disruptions/download/bulk_archive"])

    def test_bad_zip(self):
        self.reply = b"PK\x03\x04 this is not a zip"
        with self.assertRaises(core.Bad):
            BodsTrams().fetch({})
        self.reply = self.zipped(extra="other.xml")
        with self.assertRaises(core.Bad):
            BodsTrams().fetch({})
        self.reply = self.zipped(name="readme.txt")
        with self.assertRaises(core.Bad):
            BodsTrams().fetch({})

    def test_errors_never_repeat_the_key_or_an_address(self):
        secret = "s3cretKEY12345"
        for err in (ValueError(f"bad address https://example.invalid/?api_key={secret}&Signature=zzz"),
                    RuntimeError(secret)):
            self.reply = err
            with self.assertRaises(IOError) as caught:
                BodsTrams().fetch({"BODS_API_KEY": secret})
            self.assertNotIn(secret, str(caught.exception))
            self.assertNotIn("Signature", str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)

    def test_network_errors_pass_through(self):
        self.reply = IOError("HTTP 403 from data.bus-data.dft.gov.uk")
        with self.assertRaises(IOError) as caught:
            BodsTrams().fetch({})
        self.assertEqual(str(caught.exception), "HTTP 403 from data.bus-data.dft.gov.uk")


if __name__ == "__main__":
    unittest.main()
