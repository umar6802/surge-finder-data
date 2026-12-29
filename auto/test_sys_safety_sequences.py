"""Whole runs of the updater (auto.run.main) taking turns with hand edits of the kind the daily check makes.

Everything here uses small made-up feeds, a temporary folder and a fixed clock: no network, no real time.
Each test pins a promise from auto/README.md: hand-made rows are never lost or changed, a row taken
out by hand stays out, nothing is doubled, finished rows go, and a damaged file is never written over.
"""
import contextlib
import copy
import datetime as D
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from . import core
from . import run as runner
from .base import Source
from .test_core import base


def at(text):
    return D.datetime.fromisoformat(text).replace(tzinfo=core.UTC)


class Feed(Source):
    """A made-up feed. `rows` is {slot: rows}, a function of the time giving that, or an Exception to raise."""

    def __init__(self, id, rows, group="live", drop_after_failing=None, needs=()):
        self.id, self.label, self.group, self.rows = id, id, group, rows
        self.drop_after_failing, self.needs = drop_after_failing, needs

    def fetch(self, env):
        return b""

    def parse(self, raw, now):
        rows = self.rows(now) if callable(self.rows) else self.rows
        if isinstance(rows, Exception):
            raise rows
        return copy.deepcopy(rows)


def daily_check(data, changes, today):
    """The same edits the daily script makes, for the parts these tests use."""
    data = copy.deepcopy(data)
    gone = {tuple(x) for x in changes.get("remove", [])}
    found = [e for e in data["FOUND"] if (e[0], e[2]) not in gone]
    have = {(e[0], e[2]) for e in found}
    for e in changes.get("add", []):
        if (e[0], e[2]) not in have:
            found.append(e)
            have.add((e[0], e[2]))
    week_ago = (D.date.fromisoformat(today) - D.timedelta(days=7)).isoformat()
    data["FOUND"] = sorted((e for e in found if e[2] >= week_ago), key=lambda e: (e[2], e[0]))
    data["MOVED"].update(changes.get("moved", {}))
    data["KO"].update(changes.get("ko", {}))
    for v in changes.get("cups", []):
        data["CUPS"] = [c for c in data["CUPS"] if c[:3] != v[:3]] + [v]
    for v in changes.get("uncup", []):
        data["CUPS"] = [c for c in data["CUPS"] if c[:3] != v]
    for v in changes.get("roads", []):
        data["ROADS"] = [c for c in data["ROADS"] if c[0] != v[0]] + [v]
    for v in changes.get("untrain", []):
        data["TR"] = [t for t in data["TR"] if [t[0], t[4]] != v]
    for v in changes.get("trains", []):
        if v not in data["TR"]:
            data["TR"].append(v)
    day_before = (D.date.fromisoformat(today) - D.timedelta(days=1)).isoformat()
    data["ROADS"] = [c for c in data["ROADS"] if c[5] >= day_before]
    data["TR"] = [c for c in data["TR"] if c[1][:10] >= day_before]
    data["STAMP"] = today + "T02:08Z"
    data["UPDATED"] = today
    return data


SHOW = ["Elbow, Albert Hall", "deansgate", "2027-01-16", "23:00", 0.4, 0]
TRAIN = ["2027-01-01 05:00", "2027-01-01 10:15", "warr", 0.15, "Buses replace trains between Warrington and Liverpool until 10:15"]
ROAD = ["M65 eastbound closed J7 to J8 overnight Mon 4 Jan, 9pm to 5am", 53.774, -2.361, 6, "2027-01-04", "2027-01-05"]
CUP = ["Manchester City FC", "Real Madrid", "2027-02-17", "20:00", "Champions League"]
KO_KEY, MOVED_KEY = "2027-03-13|Burnley FC", "2027-03-06|Bolton Wanderers FC"


def feeds():
    return [
        Feed("trains", {"TR": [TRAIN]}, group="live"),
        Feed("roads", {"ROADS": [ROAD]}, group="slow"),
        Feed("football", {"KO": {KO_KEY: "12:30"}, "MOVED": {MOVED_KEY: ["2027-03-07", "14:00"]}, "CUPS": [CUP]}, group="daily"),
        Feed("venue", {"FOUND": [SHOW]}, group="daily"),
    ]


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_path = os.path.join(self.tmp.name, "data.json")
        self.state_path = os.path.join(self.tmp.name, "auto", "state.json")
        self.write(base())

    def write(self, data):
        with open(self.data_path, "w", encoding="utf-8") as f:
            f.write(core.dump(data))

    def text(self):
        with open(self.data_path, encoding="utf-8") as f:
            return f.read()

    def data(self):
        return json.loads(self.text())

    def state_text(self):
        with open(self.state_path, encoding="utf-8") as f:
            return f.read()

    def state(self):
        return json.loads(self.state_text())

    def go(self, when, sources, group="all"):
        """One real run of auto.run.main at a fixed time. Returns its exit code."""
        with mock.patch.object(core, "utcnow", lambda: at(when)), mock.patch.object(runner, "SOURCES", sources), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = runner.main(["--group", group, "--data", self.data_path, "--state", self.state_path])
        self.out = out.getvalue()
        return code

    def hand_made(self):
        """Every row and entry in the file that no updater owns, plus the parts no updater may touch."""
        data = self.data()
        state = self.state() if os.path.exists(self.state_path) else core.blank_state()
        out = {}
        for slot in core.LIST_SLOTS:
            auto = core.owned_keys(state, slot)
            out[slot] = [core.key(r) for r in data[slot] if core.key(r) not in auto]
        for slot in core.DICT_SLOTS:
            auto = core.owned_items(state, slot)
            out[slot] = {k: v for k, v in data[slot].items() if auto.get(k) != v}
        out["protected"] = {k: core.key(data[k]) for k in core.PROTECTED if k in data}
        return out

    def assert_kept(self, before):
        data = self.data()
        for slot in core.LIST_SLOTS:
            now = [core.key(r) for r in data[slot]]
            self.assertEqual([k for k in now if k in set(before[slot])], before[slot], f"{slot}: hand-made rows lost or reordered")
        for slot in core.DICT_SLOTS:
            for k, v in before[slot].items():
                self.assertEqual(data[slot].get(k), v, f"{slot} {k}: hand-made entry changed")
        self.assertEqual({k: core.key(data[k]) for k in before["protected"]}, before["protected"])

    def assert_state_matches_file(self):
        data, state = self.data(), self.state()
        for sid, s in state["sources"].items():
            for slot, rows in s["rows"].items():
                if isinstance(rows, list):
                    for r in rows:
                        self.assertIn(r, data[slot], f"{sid} says it owns a {slot} row that is not in the file")
                else:
                    for k, v in rows.items():
                        self.assertEqual(data[slot].get(k), v, f"{sid} says it owns {slot} {k}")


class TakingTurnsWithTheDailyCheck(Case):
    def test_hand_made_rows_survive_a_week_of_runs(self):
        src = feeds()
        day = D.date(2026, 12, 29)
        for n in range(10):
            today = day.isoformat()
            changes = {"add": [[f"Hand show {n}, Parr Hall", "warr", "2027-02-%02d" % (n + 1), "22:00", 0.38, 0]],
                       "trains": [[f"{today} 22:45", f"{today} 23:45", "bolton", 0.1, f"Late trains changed, night {n}"]]}
            self.write(daily_check(self.data(), changes, today))
            for clock, group in (("02:19", "live"), ("04:41", "daily"), ("09:26", "slow"), ("09:34", "live"), ("23:49", "live")):
                before = self.hand_made()
                self.assertEqual(self.go(f"{today}T{clock}", src, group), 0, self.out)
                self.assert_kept(before)
                text = self.text()
                self.assertEqual(text, core.dump(json.loads(text)))          # still the daily script's layout
                self.assertGreaterEqual(len(self.data()["FOUND"]), 100)
            self.assert_state_matches_file()
            day += D.timedelta(days=1)
        data = self.data()
        self.assertEqual(len([r for r in data["FOUND"] if r[0].startswith("Hand show")]), 10)
        self.assertNotIn(TRAIN, data["TR"])     # it ended on 1 January
        self.assertNotIn(ROAD, data["ROADS"])   # it ended on 5 January
        self.assertIn(SHOW, data["FOUND"])

    def test_a_second_run_with_nothing_new_writes_nothing(self):
        self.assertEqual(self.go("2026-12-29T12:00", feeds()), 0)
        first, first_state = self.text(), self.state_text()
        self.assertEqual(self.go("2026-12-29T12:15", feeds()), 0)
        self.assertIn("No change.", self.out)
        self.assertEqual(self.text(), first)                                  # same STAMP too
        self.assertEqual(self.state_text(), first_state)

    def test_rows_the_daily_check_removes_stay_out_and_are_forgotten_later(self):
        src = feeds()
        self.go("2026-12-29T04:41", src)
        for row, slot in ((SHOW, "FOUND"), (TRAIN, "TR"), (ROAD, "ROADS"), (CUP, "CUPS")):
            self.assertIn(row, self.data()[slot])
        changes = {"remove": [[SHOW[0], SHOW[2]]], "untrain": [[TRAIN[0], TRAIN[4]]], "uncup": [CUP[:3]]}
        edited = daily_check(self.data(), changes, "2026-12-30")
        edited["ROADS"] = [r for r in edited["ROADS"] if r != ROAD]
        self.write(edited)
        for when in ("2026-12-30T04:41", "2026-12-30T09:26", "2026-12-31T04:41"):
            before = self.hand_made()
            self.assertEqual(self.go(when, src), 0, self.out)
            self.assert_kept(before)
            data = self.data()
            for row, slot in ((SHOW, "FOUND"), (TRAIN, "TR"), (ROAD, "ROADS"), (CUP, "CUPS")):
                self.assertNotIn(row, data[slot], f"{slot}: a row removed by hand came back")
            self.assert_state_matches_file()
        held = {sid: s["hidden"] for sid, s in self.state()["sources"].items() if s["hidden"]}
        # The removed rows themselves are remembered, once each (not once per run).
        self.assertEqual(held, {"football": {"CUPS": [{"row": CUP}]}, "roads": {"ROADS": [{"row": ROAD}]},
                                "trains": {"TR": [{"row": TRAIN}]}, "venue": {"FOUND": [{"row": SHOW}]}})
        # The feeds stop listing them. They are remembered for three more days, in case a feed only missed a turn...
        quiet = [Feed(s.id, {k: ({} if isinstance(v, dict) else []) for k, v in s.rows.items()}, s.group) for s in src]
        self.go("2027-01-01T04:41", quiet)
        held = {sid: s["hidden"] for sid, s in self.state()["sources"].items() if s["hidden"]}
        self.assertEqual(sorted(held), ["football", "roads", "trains", "venue"])
        for h in held.values():
            for entries in h.values():
                self.assertEqual([e["gone"] for e in entries], ["2027-01-01T04:41Z"])    # when the feed stopped listing it
        self.go("2027-01-03T04:41", quiet[:1] + src[1:])             # ...and here three of them list their rows again
        for row, slot in ((SHOW, "FOUND"), (ROAD, "ROADS"), (CUP, "CUPS")):
            self.assertNotIn(row, self.data()[slot], f"{slot}: a row removed by hand came back after a quiet day")
        held = {sid: s["hidden"] for sid, s in self.state()["sources"].items() if s["hidden"]}
        self.assertEqual(sorted(held), ["football", "roads", "venue"])       # the train row ended on 1 January: forgotten
        # Off the feeds for more than three days: nothing about them is kept.
        for when in ("2027-01-04T04:41", "2027-01-07T04:41"):
            self.go(when, quiet)
        held = {sid: s["hidden"] for sid, s in self.state()["sources"].items() if s["hidden"]}
        self.assertEqual(sorted(held), ["football", "venue"])                # the road row ended on 5 January
        self.go("2027-01-08T04:41", quiet)
        self.assertEqual([s["hidden"] for s in self.state()["sources"].values() if s["hidden"]], [])

    def test_a_row_the_daily_check_corrects_is_not_doubled(self):
        src = feeds()
        self.go("2026-12-29T04:41", src)
        show = SHOW[:3] + ["22:30"] + SHOW[4:]
        train = [TRAIN[0], "2027-01-01 11:00", TRAIN[2], TRAIN[3], "Buses replace Warrington to Liverpool trains until 11:00"]
        road = ROAD[:5] + ["2027-01-06"]
        cup = CUP[:3] + ["17:45", CUP[4]]
        changes = {"remove": [[SHOW[0], SHOW[2]]], "add": [show], "untrain": [[TRAIN[0], TRAIN[4]]], "trains": [train],
                   "roads": [road], "cups": [cup]}
        self.write(daily_check(self.data(), changes, "2026-12-30"))
        for when in ("2026-12-30T04:41", "2026-12-31T04:41"):
            before = self.hand_made()
            self.assertEqual(self.go(when, src), 0, self.out)
            self.assert_kept(before)
            data = self.data()
            self.assertEqual([r for r in data["FOUND"] if r[0] == SHOW[0]], [show])
            self.assertEqual([r for r in data["TR"] if r[0] == TRAIN[0]], [train])
            self.assertEqual([r for r in data["ROADS"] if r[0] == ROAD[0]], [road])
            self.assertEqual([r for r in data["CUPS"] if r[:3] == CUP[:3]], [cup])
            self.assert_state_matches_file()

    def test_a_hand_row_for_the_same_show_replaces_the_automatic_one(self):
        src = feeds()
        self.go("2026-12-29T04:41", src)
        hand = ["Elbow: Audio Vertigo tour at the Albert Hall", "deansgate", "2027-01-16", "22:45", 0.4, 1]
        self.write(daily_check(self.data(), {"add": [hand]}, "2026-12-30"))
        self.go("2026-12-30T04:41", src)
        self.assertEqual([r for r in self.data()["FOUND"] if r[2] == "2027-01-16" and "Elbow" in r[0]], [hand])
        self.assertEqual(self.state()["sources"]["venue"]["rows"]["FOUND"], [])

    def test_hand_made_kick_offs_win_over_the_feed(self):
        src = feeds()
        self.go("2026-12-29T04:41", src)
        self.assertEqual(self.data()["KO"][KO_KEY], "12:30")
        changes = {"ko": {KO_KEY: "15:00"}, "moved": {MOVED_KEY: ["2027-03-06", "12:30"]}}
        self.write(daily_check(self.data(), changes, "2026-12-30"))
        for when in ("2026-12-30T04:41", "2026-12-31T04:41"):
            self.go(when, src)
            data = self.data()
            self.assertEqual(data["KO"][KO_KEY], "15:00")
            self.assertEqual(data["MOVED"][MOVED_KEY], ["2027-03-06", "12:30"])
        owned = self.state()["sources"]["football"]["rows"]
        self.assertEqual((owned["KO"], owned["MOVED"]), ({}, {}))
        # Even with the feed gone quiet, the hand-made values are not taken out as if they were the updater's.
        self.go("2027-01-01T04:41", [Feed("football", {"KO": {}, "MOVED": {}, "CUPS": []}, group="daily")])
        self.assertEqual(self.data()["KO"][KO_KEY], "15:00")
        self.assertEqual(self.data()["MOVED"][MOVED_KEY], ["2027-03-06", "12:30"])


class WhenThingsGoWrong(Case):
    def test_a_failing_feed_keeps_its_rows_until_they_run_out_and_others_carry_on(self):
        alert = ["2026-12-29 11:00", "2026-12-29 14:00", "picc", 0.2, "No trains between Piccadilly and Stockport"]
        trains = Feed("trains", {"TR": [alert]})
        roads = Feed("roads", {"ROADS": [ROAD]})
        self.go("2026-12-29T12:00", [trains, roads])
        trains.rows = IOError("could not reach the site")
        roads.rows = {"ROADS": []}
        self.assertEqual(self.go("2026-12-29T12:15", [trains, roads]), 0)
        self.assertIn(alert, self.data()["TR"])                # last good data stays
        self.assertNotIn(ROAD, self.data()["ROADS"])           # the feed that still works is still followed
        state = self.state()["sources"]
        self.assertEqual((state["trains"]["health"], state["roads"]["health"]), ("failing", "ok"))
        self.assertEqual(self.go("2026-12-29T14:15", [trains, roads]), 0)
        self.assertNotIn(alert, self.data()["TR"])             # over at 14:00, so it goes although the feed is still down
        self.assertEqual(self.data()["TR"], base()["TR"])
        self.assert_state_matches_file()

    def test_a_live_closure_does_not_outlive_a_dead_feed(self):
        closure = ["M60 clockwise closed J12 to J13 after a collision", 53.47, -2.36, 4, "2026-12-29", "2026-12-30"]
        live = Feed("live_roads", {"ROADS": [closure]}, drop_after_failing=60)
        self.go("2026-12-29T12:00", [live])
        live.rows = IOError("down")
        self.go("2026-12-29T12:15", [live])
        self.assertIn(closure, self.data()["ROADS"])
        self.go("2026-12-29T13:15", [live])
        self.assertNotIn(closure, self.data()["ROADS"])
        self.assertEqual(self.data()["ROADS"], base()["ROADS"])

    def test_a_feed_with_one_bad_row_changes_nothing(self):
        good = Feed("trains", {"TR": [TRAIN]})
        self.go("2026-12-29T12:00", [good])
        before = self.text()
        bad = Feed("trains", {"TR": [["2027-01-02 05:00", "2027-01-02 09:00", "mars", 0.15, "Buses replace trains"]]})
        self.assertEqual(self.go("2026-12-29T12:15", [bad]), 0)
        self.assertEqual(self.text(), before)
        self.assertEqual(self.state()["sources"]["trains"]["health"], "failing")

    def test_a_key_that_is_taken_away_clears_that_feeds_rows(self):
        name = "SYS_SAFETY_TEST_KEY_THAT_IS_NEVER_SET"
        with mock.patch.dict(os.environ, {name: "abcdefgh12345678"}):
            self.go("2026-12-29T12:00", [Feed("trains", {"TR": [TRAIN]}, needs=(name,))])
            self.assertIn(TRAIN, self.data()["TR"])
        with mock.patch.dict(os.environ):
            os.environ.pop(name, None)
            self.go("2026-12-29T12:15", [Feed("trains", {"TR": [TRAIN]}, needs=(name,))])
        self.assertEqual(self.data()["TR"], base()["TR"])
        self.assertEqual(self.state()["sources"]["trains"]["health"], "needs key")

    def test_two_feeds_reporting_the_same_trouble_give_one_row(self):
        a = Feed("a", {"TR": [TRAIN]})
        b = Feed("b", {"TR": [TRAIN]})
        self.go("2026-12-29T12:00", [a, b])
        self.assertEqual(self.data()["TR"].count(TRAIN), 1)
        a.rows = {"TR": []}
        self.go("2026-12-29T12:15", [a, b])
        self.assertEqual(self.data()["TR"].count(TRAIN), 1)    # the other feed still reports it
        b.rows = {"TR": []}
        self.go("2026-12-29T12:30", [a, b])
        self.assertEqual(self.data()["TR"], base()["TR"])

    def test_a_damaged_state_file_never_lets_data_json_be_written(self):
        for text in ("", '{"sources": {"tra', "[]", "{}", "null", '<<<<<<< HEAD\n{"version": 1, "sources": {}}\n',
                     '{"version": 1, "sources": []}', '{"version": 1, "sources": {"trains": 5}}',
                     '{"version": 1, "sources": {"trains": {"rows": []}}}'):
            os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
            with open(self.state_path, "w", encoding="utf-8") as f:
                f.write(text)
            before = self.text()
            code = self.go("2026-12-29T12:00", feeds())               # a plain message, not a Python error
            self.assertEqual(code, 1, repr(text))
            self.assertIn("STOP, nothing written", self.out)
            self.assertIn("Do not delete it", self.out)               # an emptied state file would orphan every automatic row
            self.assertEqual(self.text(), before, repr(text))
            self.assertEqual(self.state_text(), text)

    def test_a_damaged_data_file_is_left_alone(self):
        for damage in (lambda d: d["FOUND"].append(None), lambda d: d.update(CL=[]), lambda d: d.pop("STAMP"),
                       lambda d: d.update(FOUND=d["FOUND"][:40])):
            data = base()
            damage(data)
            self.write(data)
            if os.path.exists(self.state_path):
                os.remove(self.state_path)
            before = self.text()
            self.assertEqual(self.go("2026-12-29T12:00", feeds()), 1)
            self.assertIn("STOP, nothing written", self.out)
            self.assertEqual(self.text(), before)
            self.assertFalse(os.path.exists(self.state_path))


if __name__ == "__main__":
    unittest.main()
