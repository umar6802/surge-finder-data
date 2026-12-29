"""Keys and addresses never reach a saved or printed line, and the owner hears when a feed stays down.

Covers the last safety net (run._safe), the one function every source fetches with (base.get), where
a redirect may lead, and the once-a-day health check (auto/health.py). Each test names the review
finding it comes from. Every key here is made up. No network and no real clock: the opener is
replaced and the time is fixed.
"""
import contextlib
import datetime as D
import email.message
import gzip
import http.client
import io
import json
import os
import tempfile
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from unittest import mock

from . import base, core, health, run
from .test_core import base as small_file
from .test_sys_safety_sequences import Feed, at

NOW = at("2026-12-29T12:00")
KEY = "Zq9a1b2c3d4e5f60718293a4b5c6d7e8"
ODD_KEY = "Ab+/Cd==Zq9a1b2c3d4e5f607+/="          # travels percent-encoded inside an address


def pieces(key, n=8):
    """Every run of n characters of the key: none of them may be left behind."""
    return {key[i:i + n] for i in range(len(key) - n + 1)}


class Masking(unittest.TestCase):
    """KP-3: run._safe and the two places it is used."""

    def test_every_form_of_a_key_is_masked(self):
        for stored in (KEY, KEY + "\n", "  " + KEY + " ", ODD_KEY, ODD_KEY + "\r\n"):
            env = {"SOME_API_KEY": stored, "PATH": "/usr/bin", "GROUP": "live"}
            k = stored.strip()
            for shown in (k, stored, urllib.parse.quote(k, safe=""), urllib.parse.quote_plus(k)):
                out = run._safe(f"HTTP 401 for https://feed.example/v1?api_key={shown}&size=20", env)
                self.assertEqual(out.replace(" ", "").replace("\n", "").replace("\r", ""),
                                 "HTTP401forhttps://feed.example/v1?api_key=***&size=20", repr(stored))

    def test_only_secret_looking_names_are_masked_and_short_values_are_left(self):
        env = {"GROUP": "daily-group", "MY_TOKEN": "abc", "FEED_SECRET": "s3cr3t-value", "DB_PASSWORD": "hunter2hunter2"}
        out = run._safe("daily-group abc s3cr3t-value hunter2hunter2", env)
        self.assertEqual(out, "daily-group abc *** ***")

    def one_run(self, feed, env):
        data, state, log = small_file(), core.blank_state(), []
        with mock.patch.object(run, "SOURCES", [feed]):
            summary, notes = run.run(data, state, "all", None, False, NOW, env=env, log=log.append)
        return "\n".join(str(x) for x in log) + core.dump_state(state) + "\n".join(notes) + "; ".join(summary), state

    def test_a_key_across_the_300_character_cut_is_masked_before_the_cut(self):
        """The error is cut to 300 characters for state.json. Cutting first left most of the key in place."""
        for pad in range(270, 300, 3):
            text = "x" * pad + " https://feed.example/v1?api_key=" + KEY
            for error in (IOError(text), RuntimeError(text)):            # RuntimeError also prints a traceback
                everything, state = self.one_run(Feed("feed", error), {"FEED_API_KEY": KEY + "\n"})
                self.assertEqual(state["sources"]["feed"]["health"], "failing")
                self.assertLessEqual(len(state["sources"]["feed"]["error"]), 300)
                for piece in pieces(KEY):
                    self.assertNotIn(piece, everything, f"pad {pad}: part of the key was saved or printed")

    def test_a_note_from_a_source_is_masked_too(self):
        """Notes go into the public state.json like errors do (found while testing KP-3: they were not masked)."""
        for stored, shown in ((KEY, KEY), (ODD_KEY + "\n", urllib.parse.quote(ODD_KEY, safe=""))):
            note = "left out, the reply pointed at https://feed.example/next?api_key=" + shown + " " + "y" * 200
            everything, state = self.one_run(Feed("feed", {"TR": [], "_notes": [note]}), {"FEED_API_KEY": stored})
            self.assertEqual(state["sources"]["feed"]["health"], "ok")
            self.assertIn("api_key=***", everything)
            for piece in pieces(shown):
                self.assertNotIn(piece, everything)


class Reply(io.BytesIO):
    """A reply as the opener hands it back: readable, with headers, usable in a with-block."""

    def __init__(self, body=b"", headers=None, fail=None):
        super().__init__(body)
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.fail = fail

    def read(self, n=-1):
        if self.fail:
            raise self.fail
        return super().read(n)


URL = "https://api.feed.example/v1/siri-sx/?api_key=" + KEY + "&size=200"
HEADERS = {"x-apikey": KEY, "X-Auth-Token": KEY}


def get_with(outcome):
    """base.get with the opener replaced: `outcome` is raised if it is an error, else returned as the reply."""
    def opener(self, req, data=None, timeout=None):
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome
    with mock.patch.object(urllib.request.OpenerDirector, "open", opener):
        return base.get(URL, headers=HEADERS, timeout=1)


class OnlyIOError(unittest.TestCase):
    """KPV-2: base.get promises IOError, and only IOError, with the site's name and the kind of problem."""
    request_line = f"GET /v1/siri-sx/?api_key={KEY}&size=200 HTTP/1.1"

    def assert_plain(self, error, expected):
        self.assertIs(type(error), OSError)                              # IOError itself, not one of Python's own kinds
        self.assertEqual(str(error), expected)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)                             # the original, which may hold the address, is not kept

    def test_failures_while_connecting_or_reading(self):
        half = gzip.compress(b"hello " * 500)[:40]
        cases = {
            "reset before the reply": (ConnectionResetError(54, "Connection reset by peer"), "could not read api.feed.example: ConnectionResetError"),
            "closed without answering": (http.client.RemoteDisconnected("Remote end closed connection without response"),
                                         "could not read api.feed.example: RemoteDisconnected"),
            "status line repeats the request": (http.client.BadStatusLine(self.request_line), "could not read api.feed.example: BadStatusLine"),
            "header line too long": (http.client.LineTooLong("header line"), "could not read api.feed.example: LineTooLong"),
            "too many headers": (http.client.HTTPException("got more than 100 headers"), "could not read api.feed.example: HTTPException"),
            "bad address": (http.client.InvalidURL(f"nonnumeric port in {URL}"), "could not read api.feed.example: InvalidURL"),
            "bad header": (ValueError("Invalid header value " + KEY), "bad address or header for api.feed.example"),
            "refused": (urllib.error.URLError(ConnectionRefusedError(61, "refused " + URL)), "could not reach api.feed.example: ConnectionRefusedError"),
            "name not found": (urllib.error.URLError("no host given " + URL), "could not reach api.feed.example: str"),
            "HTTP 503": (urllib.error.HTTPError(URL, 503, "Unavailable " + URL, email.message.Message(), None), "HTTP 503 from api.feed.example"),
            "timed out": (TimeoutError("timed out " + URL), "api.feed.example took too long to answer"),
            "something unheard of": (RuntimeError(URL), "could not read api.feed.example: RuntimeError"),
            "short body": (Reply(fail=http.client.IncompleteRead(b"abc", 997)), "could not read api.feed.example: IncompleteRead"),
            "reset while reading": (Reply(fail=ConnectionResetError(54, "Connection reset by peer")),
                                    "could not read api.feed.example: ConnectionResetError"),
            "says gzip but is not": (Reply(b"hello", {"Content-Encoding": "gzip"}), "could not read api.feed.example: BadGzipFile"),
            "gzip cut short": (Reply(half), "could not read api.feed.example: EOFError"),
        }
        for name, (outcome, expected) in cases.items():
            with self.subTest(failure=name):
                with self.assertRaises(Exception) as caught:
                    get_with(outcome)
                self.assert_plain(caught.exception, expected)
                for part in (KEY, "api_key", "siri-sx", "size=200", "https://", "x-apikey"):
                    self.assertNotIn(part, str(caught.exception))

    def test_a_reply_that_is_too_large_is_refused_plainly(self):
        for body in (b"x" * 2001, gzip.compress(b"x" * 9000)):
            with mock.patch.object(urllib.request.OpenerDirector, "open", lambda self, req, data=None, timeout=None: Reply(body)):
                with self.assertRaises(IOError) as caught:
                    base.get(URL, headers=HEADERS, limit=2000)
            self.assert_plain(caught.exception, "reply from api.feed.example is too large")

    def test_a_good_reply_comes_back_whole_gzipped_or_not(self):
        for reply in (Reply(b'{"ok": 1}'), Reply(gzip.compress(b'{"ok": 1}'), {"Content-Encoding": "gzip"}), Reply(gzip.compress(b'{"ok": 1}'))):
            self.assertEqual(get_with(reply), b'{"ok": 1}')

    def test_an_address_that_cannot_be_read_names_no_part_of_itself(self):
        with self.assertRaises(IOError) as caught:
            base.get("https://[not-an-address/?api_key=" + KEY)
        self.assertIs(type(caught.exception), OSError)
        self.assertNotIn(KEY[:8], str(caught.exception))

    def test_such_a_failure_is_an_ordinary_failed_feed_with_no_traceback_in_the_log(self):
        """run.py prints a traceback for anything that is not IOError or core.Bad. These must not be that."""
        class Fetching(Feed):
            def fetch(self, env):
                return get_with(http.client.BadStatusLine(OnlyIOError.request_line))
        data, state, log = small_file(), core.blank_state(), []
        with mock.patch.object(run, "SOURCES", [Fetching("feed", {"TR": []})]):
            run.run(data, state, "all", None, False, NOW, env={"FEED_KEY": KEY}, log=log.append)
        self.assertEqual(state["sources"]["feed"]["error"], "OSError: could not read api.feed.example: BadStatusLine")
        self.assertEqual(len(log), 1, log)
        self.assertNotIn("Traceback", log[0])


class Redirects(unittest.TestCase):
    """KP-8: where base.get lets a redirect lead, and what it carries there."""
    KEYS = {"x-apikey": "RAZq9a1b2c3d4e5f6", "X-Auth-Token": "FOZq9a1b2c3d4e5f6", "Ocp-Apim-Subscription-Key": "NHZq9a1b2c3d4e5f6"}

    def follow(self, old, new):
        req = urllib.request.Request(old, headers=dict(self.KEYS, **{"User-Agent": base.AGENT}))
        nxt = base._CarefulRedirect().redirect_request(req, None, 302, "Found", email.message.Message(), new)
        return None if nxt is None else {k.lower(): v for k, v in nxt.header_items()}

    def test_never_to_plain_http_or_anything_else_that_is_not_https(self):
        for new in ("http://api1.raildata.org.uk/a", "http://elsewhere.example/a", "ftp://api1.raildata.org.uk/a",
                    "HTTP://api1.raildata.org.uk/a", "file:///etc/hostname"):
            with self.subTest(to=new):
                self.assertIsNone(self.follow("https://api1.raildata.org.uk/a", new))

    def test_key_headers_are_dropped_on_another_site_or_another_port(self):
        for new in ("https://api1.raildata.org.uk:8443/a", "https://elsewhere.example/a", "https://raildata.org.uk/a",
                    "https://api1.raildata.org.uk.elsewhere.example/a", "https://api1.raildata.org.uk@elsewhere.example/a",
                    "https://elsewhere.example:443/a"):
            with self.subTest(to=new):
                self.assertEqual(self.follow("https://api1.raildata.org.uk/a", new), {"user-agent": base.AGENT})

    def test_key_headers_stay_on_the_same_site_and_port(self):
        for old, new in (("https://api1.raildata.org.uk/a", "https://api1.raildata.org.uk/b"),
                         ("https://api1.raildata.org.uk/a", "https://API1.raildata.org.uk/b"),
                         ("https://api1.raildata.org.uk:8443/a", "https://api1.raildata.org.uk:8443/b")):
            sent = self.follow(old, new)
            self.assertEqual(sent["x-apikey"], self.KEYS["x-apikey"])
            self.assertEqual(sent["x-auth-token"], self.KEYS["X-Auth-Token"])
            self.assertEqual(sent["ocp-apim-subscription-key"], self.KEYS["Ocp-Apim-Subscription-Key"])

    def through_get(self, location):
        """base.get against a made-up server that answers the first request with a redirect."""
        seen = []

        class Server(urllib.request.HTTPSHandler):
            def https_open(self, req):
                seen.append((req.full_url, {k.lower(): v for k, v in req.header_items()}))
                headers = email.message.Message()
                if len(seen) == 1:
                    headers["Location"] = location
                reply = urllib.response.addinfourl(io.BytesIO(b"" if len(seen) == 1 else b"fine"), headers, req.full_url,
                                                   302 if len(seen) == 1 else 200)
                reply.msg = "Found" if len(seen) == 1 else "OK"
                return reply

            def http_open(self, req):
                raise AssertionError("a request went out over plain http")

        opener = urllib.request.build_opener(base._CarefulRedirect, Server)
        with mock.patch.object(base, "_OPENER", opener):
            try:
                return base.get("https://api1.raildata.org.uk/a", headers=self.KEYS), seen
            except IOError as e:
                return e, seen

    def test_base_get_refuses_a_redirect_to_http_and_says_so_plainly(self):
        out, seen = self.through_get("http://api1.raildata.org.uk/a?next=1")
        self.assertIs(type(out), OSError)
        self.assertEqual(str(out), "HTTP 302 from api1.raildata.org.uk")
        self.assertEqual(len(seen), 1)                                   # nothing was sent anywhere else

    def test_base_get_follows_to_another_https_site_without_the_keys(self):
        out, seen = self.through_get("https://downloads.example/file")
        self.assertEqual(out, b"fine")
        self.assertEqual(seen[0][1]["x-apikey"], self.KEYS["x-apikey"])
        self.assertEqual(seen[1][0], "https://downloads.example/file")
        for name in self.KEYS:
            self.assertNotIn(name.lower(), seen[1][1])
        self.assertEqual(seen[1][1]["user-agent"], base.AGENT)


class HealthCheck(unittest.TestCase):
    """auto/health.py: quiet while every feed works, exit 1 with a plain list once one has been down a day."""
    NOW = at("2026-12-30T04:42")

    def run_main(self, state):
        class Clock(D.datetime):
            @classmethod
            def now(cls, tz=None):
                return HealthCheck.NOW
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(state if isinstance(state, str) else json.dumps(state))
            out = io.StringIO()
            with mock.patch.object(health, "D", types.SimpleNamespace(datetime=Clock, timezone=D.timezone)), \
                    contextlib.redirect_stdout(out):
                code = health.main(path)
        return code, out.getvalue()

    def test_quiet_when_every_feed_is_fine_or_only_just_failing(self):
        state = {"version": 1, "sources": {
            "bods_trams": {"health": "ok", "rows": {}, "hidden": {}},
            "nh_live": {"health": "needs key", "rows": {}, "hidden": {}},
            "parr_hall": {"health": "failing", "failing_since": "2026-12-30T04:41Z", "error": "OSError: HTTP 503 from parrhall.example"},
            "bods_trams_2": {"health": "failing", "failing_since": "2026-12-29T09:34Z", "error": "OSError: bods took too long"},
        }}
        self.assertEqual(health.stale(state, self.NOW), [])
        code, out = self.run_main(state)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "All feeds that are switched on have worked within the last day.")
        self.assertEqual(self.run_main(core.dump_state(core.blank_state()))[0], 0)

    def test_exit_1_with_a_plain_list_after_a_day(self):
        state = {"version": 1, "sources": {
            "stockport_plaza": {"health": "failing", "failing_since": "2026-12-28T04:41Z", "error": "OSError: HTTP 403 from stockportplaza.example"},
            "bods_trams": {"health": "ok"},
            "albert_hall": {"health": "failing", "failing_since": "2026-12-29T04:30Z", "error": "Bad: the page has no shows"},
        }}
        code, out = self.run_main(state)
        self.assertEqual(code, 1)
        lines = out.strip().splitlines()
        self.assertEqual(lines[2:], [
            " - albert_hall: failing since 2026-12-29T04:30Z. Bad: the page has no shows",
            " - stockport_plaza: failing since 2026-12-28T04:41Z. OSError: HTTP 403 from stockportplaza.example"])
        self.assertIn("failing for over a day", lines[0])
        self.assertNotIn("Traceback", out)

    def test_a_daily_feed_that_failed_yesterday_and_again_today_is_reported_today(self):
        """Yesterday's daily run started three minutes late (04:44), today's on time (04:41, this check at 04:42).
        That is 23 hours 58 minutes: with a 24-hour rule the owner would not hear until tomorrow."""
        state = {"sources": {"albert_hall": {"health": "failing", "failing_since": "2026-12-29T04:44Z"}}}
        self.assertEqual(len(health.stale(state, self.NOW)), 1)
        # A live feed that broke two hours ago is not news yet.
        state = {"sources": {"bods_trams": {"health": "failing", "failing_since": "2026-12-30T02:34Z"}}}
        self.assertEqual(health.stale(state, self.NOW), [])

    def test_odd_entries_never_stop_the_check(self):
        state = {"sources": {"a": None, "b": {"failing_since": "yesterday"}, "c": {"failing_since": 5}, "d": {},
                             "e": {"failing_since": "2026-12-01T00:00Z"}}}
        self.assertEqual(health.stale(state, self.NOW), ["e: failing since 2026-12-01T00:00Z. "])
        self.assertEqual(health.stale({}, self.NOW), [])

    def test_the_list_comes_from_what_a_real_run_writes(self):
        """Two real runs of the updater a day apart with one feed down, then the check."""
        down = Feed("venue", IOError("HTTP 503 from venue.example"), group="daily")
        fine = Feed("trains", {"TR": []})
        state, data = core.blank_state(), small_file()
        for when in ("2026-12-29T04:41", "2026-12-30T04:41"):
            with mock.patch.object(run, "SOURCES", [down, fine]):
                run.run(data, state, "daily", None, False, at(when), env={}, log=lambda *_: None)
        self.assertEqual(health.stale(state, at("2026-12-29T04:42")), [])
        self.assertEqual(health.stale(state, self.NOW), ["venue: failing since 2026-12-29T04:41Z. OSError: HTTP 503 from venue.example"])
        # It works again: the next check is quiet.
        down.rows = {"FOUND": []}
        with mock.patch.object(run, "SOURCES", [down, fine]):
            run.run(data, state, "daily", None, False, at("2026-12-31T04:41"), env={}, log=lambda *_: None)
        self.assertEqual(health.stale(state, at("2026-12-31T04:42")), [])


if __name__ == "__main__":
    unittest.main()
