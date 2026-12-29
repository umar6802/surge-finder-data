"""No key may ever reach anything that is printed or saved. Checked from the outside in.

Every source that takes a key is given a made-up one. Then the one place where Python opens
a web address is made to fail in each way it really can, and every failure is stuffed with
the whole request (address and headers, so the key is in there). After a full run through
auto.run the key must not be in the log, in state.json (its "error" and "notes" are public),
in data.json, in the commit message or in anything raised.

Each key is tried in three forms: plain, with a stray line break after it (how a pasted
secret often arrives) and with + / = in it (so it travels percent-encoded in an address).

No network and no clock: the opener is replaced and the time is fixed.

Every kind of failure is tried on every source that takes a key. base.get words every error
itself (site name and kind of problem only), and run._safe() masks whatever a source lets
through, in each form a key can take. auto/test_sys_rules_keys.py tests those two directly.
"""
import contextlib
import copy
import datetime as D
import email.message
import http.client
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

from . import base, core, run
from .src_nh_live import _NoRedirect
from .test_core import base as small_file

HERE = os.path.dirname(os.path.abspath(__file__))
NOW = D.datetime(2026, 12, 29, 12, 0, tzinfo=core.UTC)

# source id -> the secret it reads
KEYED = {
    "rail_incidents": "RAIL_INCIDENTS_KEY",
    "rail_boards": "RAIL_BOARDS_KEY",
    "nh_live": "NH_API_KEY",
    "ticketmaster": "TICKETMASTER_KEY",
    "football_fixtures": "FOOTBALL_DATA_KEY",
    "bods_trams": "BODS_API_KEY",
}


def _plain(name):
    # Made up. Letters and digits only, so every source accepts its shape.
    return (name[:2] + "Zq9" + "a1b2c3d4e5f60718293a4b5c6d7e8f90")[:32]


SHAPES = {
    "plain": _plain,
    "line break after it": lambda name: _plain(name) + "\n",
    "with + / =": lambda name: "Ab+/Cd==" + _plain(name)[:20] + "+/=",
}
# football-data.org keys are letters and digits; any other shape is refused before a request is made.
ONLY_PLAIN_SHAPED = {"football_fixtures": ("plain", "line break after it")}

# The football source reads four files without a key first. Those must arrive, so that the
# requests that fail are the ones carrying the key.
NO_KEY_REPLIES = {
    "en.1.json": "football_en1.json", "en.2.json": "football_en2.json",
    "getmatchdata/pl": "football_oldb_pl.json", "getmatchdata/ucl": "football_oldb_ucl.json",
}


class Reply(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.status = 200


def whole_request(req):
    return f"{req.full_url} {dict(req.header_items())!r}"


def failing_opener(kind, key_forms):
    """Stands in for urllib's opener. Every request that carries the key fails in the given way."""
    def opener(self, req, data=None, timeout=None):
        said = whole_request(req)
        if not any(k in said for k in key_forms):
            for part, name in NO_KEY_REPLIES.items():
                if part in req.full_url:
                    with open(os.path.join(HERE, "samples", name), "rb") as f:
                        return Reply(f.read())
        if kind == "HTTP error":
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized " + said, email.message.Message(), None)
        if kind == "could not connect (text)":
            raise urllib.error.URLError("refused " + said)
        if kind == "could not connect (error)":
            raise urllib.error.URLError(OSError("refused " + said))
        if kind == "bad header":
            raise ValueError("Invalid header value " + said)
        if kind == "timed out":
            raise TimeoutError(said)
        if kind == "bad address":
            raise http.client.InvalidURL("URL can't contain control characters. " + said)
        if kind == "bad reply":
            raise http.client.HTTPException(said)
        if kind == "unknown error":
            raise RuntimeError(said)
        if kind == "connection dropped":
            raise ConnectionResetError(104, said)
        if kind == "reply repeats the request as text":
            return Reply(("error: bad request " + said).encode())
        if kind == "reply repeats the request as JSON":
            return Reply(json.dumps({"fault": {"faultstring": said}, "message": said, "errors": [said],
                                     "_links": {"self": {"href": said}}}).encode())
        if kind == "reply repeats the request as XML":
            return Reply(("<?xml version='1.0'?><Error><Message>%s</Message></Error>"
                          % said.replace("&", "&amp;").replace("<", "&lt;")).encode())
        if kind == "reply repeats the request in a header":
            return Reply(b"{}", {"x-next": said, "Location": said})
        raise AssertionError(kind)
    return opener


EVERY_SOURCE = (
    "HTTP error", "could not connect (text)", "could not connect (error)", "bad header", "timed out",
    "bad address", "bad reply", "unknown error", "connection dropped",
    "reply repeats the request as text", "reply repeats the request as JSON",
    "reply repeats the request as XML", "reply repeats the request in a header",
)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def forms_of(key):
    """Every way the key could show up: as given, tidied, and percent-encoded."""
    k = key.strip()
    return {key, k, urllib.parse.quote(k, safe=""), urllib.parse.quote_plus(k)}


def one_run(sid, env, kind, key_forms):
    """A whole run of one source. Returns everything that would be printed or saved, by name."""
    data, state, log = small_file(), core.blank_state(), []
    with mock.patch.object(urllib.request.OpenerDirector, "open", failing_opener(kind, key_forms)), \
            mock.patch("time.sleep"), mock.patch.object(core, "utcnow", return_value=NOW):
        summary, notes = run.run(data, state, only=[sid], env=env, now=NOW, log=log.append)
    state["notes"] = notes
    return {
        "the log": "\n".join(str(line) for line in log),
        "state.json": core.dump_state(state),
        "data.json": json.dumps(data, ensure_ascii=False),
        "the commit message": "; ".join(summary),
        "the notes": "\n".join(notes),
    }, state


class NoKeyAnywhere(unittest.TestCase):
    def check(self, sid, kind):
        name = KEYED[sid]
        for shape in ONLY_PLAIN_SHAPED.get(sid, tuple(SHAPES)):
            key = SHAPES[shape](name)
            forms = forms_of(key)
            out, state = one_run(sid, {name: key}, kind, forms)
            for where, text in out.items():
                for form in forms:
                    self.assertNotIn(form, text, f"{sid}, key {shape}, {kind}: the key is in {where}")
            # The run noticed the failure and said so, rather than passing silently.
            self.assertEqual(state["sources"][sid]["health"], "failing", f"{sid}, {kind}")
            self.assertTrue(state["sources"][sid]["error"])

    def test_failures_every_source_must_keep_quiet_about(self):
        for sid in KEYED:
            for kind in EVERY_SOURCE:
                with self.subTest(source=sid, failure=kind):
                    self.check(sid, kind)

    def test_every_keyed_source_is_covered(self):
        # A new source that takes a key must be added to KEYED above.
        from .sources import SOURCES
        from .src_bods_trams import KEY_NAME as BODS_KEY
        from .src_football import KEY_NAME as FOOTBALL_KEY
        needed = {s.id: s.needs[0] for s in SOURCES if s.needs}
        needed.update({"bods_trams": BODS_KEY, "football_fixtures": FOOTBALL_KEY})   # optional keys
        self.assertEqual(needed, KEYED)

    def test_error_text_names_the_site_and_nothing_else_of_the_address(self):
        key = _plain("TICKETMASTER_KEY")
        url = "https://app.ticketmaster.com/discovery/v2/events.json?apikey=" + key + "&size=200"
        for kind in ("HTTP error", "could not connect (text)", "could not connect (error)", "bad header", "timed out",
                     "bad address", "bad reply", "unknown error", "connection dropped"):
            with self.subTest(failure=kind), \
                    mock.patch.object(urllib.request.OpenerDirector, "open", failing_opener(kind, {key})):
                with self.assertRaises(IOError) as caught:
                    base.get(url, headers={"x-apikey": key})
                text = str(caught.exception)
                self.assertIn("app.ticketmaster.com", text)
                for part in (key, "apikey", "discovery", "size=200", "?", "/", "x-"):
                    self.assertNotIn(part, text)
                # The original error (which holds the address) is not kept behind it in any way.
                self.assertIsNone(caught.exception.__cause__)
                self.assertIsNone(caught.exception.__context__)


class WholeProgram(unittest.TestCase):
    """The same through auto.run's main(), with every key set at once and every request failing."""

    def test_nothing_written_or_printed_holds_a_key(self):
        env = {name: _plain(name) + "\n" for name in KEYED.values()}
        forms = set().union(*(forms_of(v) for v in env.values()))
        with tempfile.TemporaryDirectory() as tmp:
            data_path, state_path, msg_path = (os.path.join(tmp, n) for n in ("data.json", "state.json", "msg"))
            with open(data_path, "w", encoding="utf-8") as f:
                f.write(core.dump(small_file()))
            before = _read(data_path)
            printed = io.StringIO()
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(urllib.request.OpenerDirector, "open", failing_opener("HTTP error", forms)), \
                    mock.patch("time.sleep"), mock.patch.object(core, "utcnow", return_value=NOW), \
                    contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
                code = run.main(["--group", "all", "--data", data_path, "--state", state_path,
                                 "--message-file", msg_path, "--cache-dir", os.path.join(tmp, "raw")])
            self.assertEqual(code, 0)
            saved = {"data.json": _read(data_path), "state.json": _read(state_path),
                     "the commit message": _read(msg_path), "what was printed": printed.getvalue()}
            # Nothing is kept in the saved-reply folder for a source that failed.
            kept = os.listdir(os.path.join(tmp, "raw")) if os.path.isdir(os.path.join(tmp, "raw")) else []
        self.assertEqual(kept, [])
        self.assertEqual(saved["data.json"], before)            # every source failed: the file is untouched
        state = json.loads(saved["state.json"])
        for sid in KEYED:
            self.assertEqual(state["sources"][sid]["health"], "failing")
        for where, text in saved.items():
            for form in forms:
                self.assertNotIn(form, text, f"a key is in {where}")
            # No address either: only site names are ever given.
            for part in ("https://", "apikey", "api_key"):
                self.assertNotIn(part, text, where)


class Redirects(unittest.TestCase):
    HEADERS = {"x-apikey": "RAZq9a1b2c3d4e5f6", "X-Auth-Token": "FOZq9a1b2c3d4e5f6",
               "Ocp-Apim-Subscription-Key": "NHZq9a1b2c3d4e5f6", "User-Agent": base.AGENT}

    def follow(self, old, new):
        req = urllib.request.Request(old, headers=self.HEADERS)
        nxt = base._CarefulRedirect().redirect_request(req, None, 302, "Found", email.message.Message(), new)
        return None if nxt is None else {k.lower(): v for k, v in nxt.header_items()}

    def test_a_redirect_to_plain_http_is_not_followed_at_all(self):
        self.assertIsNone(self.follow("https://api1.raildata.org.uk/a", "http://api1.raildata.org.uk/a"))

    def test_a_key_header_is_not_passed_to_another_site(self):
        for new in ("https://elsewhere.example/a", "https://raildata.org.uk/a", "https://api1.raildata.org.uk.elsewhere.example/a",
                    "https://api1.raildata.org.uk@elsewhere.example/a"):
            with self.subTest(to=new):
                sent = self.follow("https://api1.raildata.org.uk/a", new)
                self.assertEqual(sent, {"user-agent": base.AGENT})

    def test_a_key_header_stays_on_the_same_site(self):
        sent = self.follow("https://api1.raildata.org.uk/a", "https://api1.raildata.org.uk/b")
        self.assertEqual(sent["x-apikey"], self.HEADERS["x-apikey"])
        self.assertEqual(sent["x-auth-token"], self.HEADERS["X-Auth-Token"])

    def test_live_road_closures_follow_no_redirect_at_all(self):
        req = urllib.request.Request("https://api.data.nationalhighways.co.uk/roads/v2.0/closures", headers=self.HEADERS)
        self.assertIsNone(_NoRedirect().redirect_request(req, None, 302, "Found", email.message.Message(),
                                                         "https://api.data.nationalhighways.co.uk/elsewhere"))


if __name__ == "__main__":
    unittest.main()
