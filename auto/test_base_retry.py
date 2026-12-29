"""The one extra try that base.get can make: only for a site that was slow or out of reach."""
import email.message
import unittest
import urllib.error
import urllib.request
from unittest import mock

from . import base

URL = "https://feed.example/data?api_key=Zq9a1b2c3d4e5f60718293a4b5c6d7e8"


class Reply:
    def __init__(self, body):
        self.body, self.headers = body, email.message.Message()

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener(*outcomes):
    """Stands in for urllib's opener: gives each outcome in turn and counts the calls."""
    calls = []

    def fake(self, req, data=None, timeout=None):
        calls.append(req.full_url)
        out = outcomes[min(len(calls), len(outcomes)) - 1]
        if isinstance(out, Exception):
            raise out
        return Reply(out)
    return fake, calls


def http_error(code):
    return urllib.error.HTTPError(URL, code, "No", email.message.Message(), None)


class Retry(unittest.TestCase):
    def run_get(self, outcomes, **kw):
        fake, calls = opener(*outcomes)
        with mock.patch.object(urllib.request.OpenerDirector, "open", fake):
            try:
                return base.get(URL, **kw), calls
            except IOError as e:
                return e, calls

    def test_one_try_unless_asked(self):
        got, calls = self.run_get([TimeoutError("slow"), b"ok"])
        self.assertIsInstance(got, IOError)
        self.assertEqual(len(calls), 1)

    def test_slow_site_is_asked_once_more(self):
        got, calls = self.run_get([TimeoutError("slow"), b"ok"], tries=2)
        self.assertEqual(got, b"ok")
        self.assertEqual(len(calls), 2)

    def test_unreachable_site_is_asked_once_more(self):
        got, calls = self.run_get([urllib.error.URLError(OSError("refused")), b"ok"], tries=2)
        self.assertEqual(got, b"ok")
        self.assertEqual(len(calls), 2)

    def test_never_more_than_two_tries(self):
        got, calls = self.run_get([TimeoutError("slow")], tries=2)
        self.assertIsInstance(got, IOError)
        self.assertEqual(len(calls), 2)
        self.assertEqual(str(got), "feed.example took too long to answer")

    def test_a_site_that_says_no_is_not_asked_again(self):
        for code in (401, 403, 404, 429, 500, 503):
            with self.subTest(code=code):
                got, calls = self.run_get([http_error(code), b"ok"], tries=2)
                self.assertIsInstance(got, IOError)
                self.assertEqual(len(calls), 1)

    def test_a_bad_reply_is_not_asked_again(self):
        got, calls = self.run_get([b"x" * 50, b"ok"], tries=2, limit=10)
        self.assertIsInstance(got, IOError)
        self.assertEqual(len(calls), 1)

    def test_the_error_after_two_tries_names_only_the_site(self):
        got, _ = self.run_get([urllib.error.URLError("refused " + URL)], tries=2)
        self.assertIsInstance(got, IOError)
        for part in ("api_key", "Zq9a1b2c", "https://", "?", "/data"):
            self.assertNotIn(part, str(got))
        self.assertIsNone(got.__cause__)


if __name__ == "__main__":
    unittest.main()
