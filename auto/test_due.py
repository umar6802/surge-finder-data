"""Which checks are due, given when the last run started."""
import contextlib
import datetime as D
import io
import unittest

from . import due as M

UTC = D.timezone.utc


def at(text):
    return D.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


class Due(unittest.TestCase):
    def test_ordinary_gap_is_live(self):
        self.assertEqual(M.due("2026-12-29T10:07Z", at("2026-12-29 10:23")), "live")

    def test_six_times_a_day_moment_inside_the_gap(self):
        self.assertEqual(M.due("2026-12-29T09:20Z", at("2026-12-29 09:36")), "slow")
        self.assertEqual(M.due("2026-12-29T09:26Z", at("2026-12-29 09:41")), "live")     # started exactly then: already done
        self.assertEqual(M.due("2026-12-29T09:11Z", at("2026-12-29 09:26")), "slow")     # lands exactly on it

    def test_once_a_day_moment_inside_the_gap(self):
        self.assertEqual(M.due("2026-12-29T04:30Z", at("2026-12-29 04:46")), "daily")
        self.assertEqual(M.due("2026-12-29T04:41Z", at("2026-12-29 04:57")), "live")

    def test_daily_wins_when_both_fall_in_the_gap(self):
        self.assertEqual(M.due("2026-12-29T04:00Z", at("2026-12-29 05:30")), "daily")

    def test_gap_across_midnight(self):
        self.assertEqual(M.due("2026-12-28T23:50Z", at("2026-12-29 00:06")), "live")
        self.assertEqual(M.due("2026-12-28T23:50Z", at("2026-12-29 01:30")), "slow")
        self.assertEqual(M.due("2026-12-28T23:50Z", at("2026-12-29 04:45")), "daily")

    def test_each_moment_is_caught_exactly_once_whatever_the_spacing(self):
        # A chain of runs with uneven gaps over three days: 3 daily checks, 18 six-a-day moments in all.
        for gaps in ((15,), (16, 14, 19), (7, 31, 15, 22), (58,), (125,)):
            now, since, seen = at("2026-12-29 00:00"), "2026-12-29T00:00Z", []
            i = 0
            while now < at("2027-01-01 00:00"):
                now += D.timedelta(minutes=gaps[i % len(gaps)])
                i += 1
                seen.append(M.due(since, now))
                since = M.stamp(now)
            self.assertEqual(seen.count("daily"), 3, gaps)
            # A six-a-day moment in the same gap as the daily one is covered by the daily check.
            self.assertIn(seen.count("slow") + seen.count("daily"), (18, 19, 20, 21), gaps)
            self.assertGreaterEqual(seen.count("slow"), 15, gaps)

    def test_no_time_or_an_odd_one_means_live_only(self):
        now = at("2026-12-29 04:45")
        for text in ("", " ", None, "yesterday", "2026-12-29", "2026-12-29 04:30", "2026-13-40T99:99Z",
                     "2026-12-29T04:30Z; rm -rf /", "$(date)", "2026-12-29T04:30:00Z"):
            self.assertEqual(M.due(text, now), "live", text)

    def test_a_time_in_the_future_means_live_only(self):
        self.assertEqual(M.due("2026-12-30T04:30Z", at("2026-12-29 04:45")), "live")

    def test_a_very_long_gap_means_everything(self):
        self.assertEqual(M.due("2026-12-27T12:00Z", at("2026-12-29 12:10")), "daily")

    def test_stamp_and_parse_agree(self):
        now = at("2026-12-29 07:55")
        self.assertEqual(M.stamp(now), "2026-12-29T07:55Z")
        self.assertEqual(M.parse(M.stamp(now)), now)

    def test_prints_one_word(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(M.main(["not a time"]), 0)
            self.assertEqual(M.main([]), 0)
            self.assertEqual(M.main(["2026-12-29T04:30Z", "2026-12-29T04:46Z"]), 0)
            self.assertEqual(M.main(["2026-12-29T04:41Z", "2026-12-29T04:57Z"]), 0)
            self.assertEqual(M.main(["2026-12-29T09:20Z", "2026-12-29T09:26Z"]), 0)
        self.assertEqual(out.getvalue(), "live\nlive\ndaily\nlive\nslow\n")


class Again(unittest.TestCase):
    """A failed six-a-day or once-a-day check is tried once more, and only once."""

    def test_a_first_failure_hands_the_old_time_on(self):
        self.assertEqual(M.again("2026-12-29T04:30Z", "2026-12-29T04:46Z"), "2026-12-29T04:30Z")
        self.assertEqual(M.again("2026-12-29T04:21Z", "2026-12-29T04:46Z"), "2026-12-29T04:21Z")

    def test_a_second_failure_in_a_row_moves_on(self):
        # The retry run starts about half an hour after the time it was handed.
        self.assertEqual(M.again("2026-12-29T04:30Z", "2026-12-29T05:02Z"), "")
        self.assertEqual(M.again("2026-12-29T04:30Z", "2026-12-29T04:56Z"), "")

    def test_the_whole_story(self):
        # 04:30 run hands on 04:30. The 04:46 run finds the daily checks due and fails.
        self.assertEqual(M.due("2026-12-29T04:30Z", at("2026-12-29 04:46")), "daily")
        kept = M.again("2026-12-29T04:30Z", "2026-12-29T04:46Z")
        # The 05:02 run is handed 04:30 again, so it tries the daily checks once more...
        self.assertEqual(M.due(kept, at("2026-12-29 05:02")), "daily")
        # ...and if that fails too, time moves on and the 05:18 run is back to the live checks.
        self.assertEqual(M.again(kept, "2026-12-29T05:02Z"), "")
        self.assertEqual(M.due("2026-12-29T05:02Z", at("2026-12-29 05:18")), "live")

    def test_odd_or_missing_times_move_on(self):
        for since, now in (("", "2026-12-29T04:46Z"), ("2026-12-29T04:30Z", ""), ("x", "y"),
                           ("2026-12-29T05:00Z", "2026-12-29T04:46Z"), (None, None)):
            self.assertEqual(M.again(since, now), "", (since, now))

    def test_prints_the_time_or_an_empty_line(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(M.main(["--again", "2026-12-29T04:30Z", "2026-12-29T04:46Z"]), 0)
            self.assertEqual(M.main(["--again", "2026-12-29T04:30Z", "2026-12-29T05:02Z"]), 0)
            self.assertEqual(M.main(["--again"]), 0)
        self.assertEqual(out.getvalue(), "2026-12-29T04:30Z\n\n\n")


if __name__ == "__main__":
    unittest.main()
