"""What every source has in common, and one careful way to fetch a web address."""
import gzip
import os
import socket
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
# Says honestly what this is and how often it calls. It carries no personal details.
AGENT = "data-updater/1.0 (scheduled job on GitHub Actions; official feeds every 15 minutes, venue what's-on pages once a day)"


class Source:
    id = ""          # short name, also used in auto/state.json
    label = ""       # plain words for commit messages
    group = "slow"   # "live": every 15 minutes. "slow": six times a day. "daily": once a day.
    needs = ()       # names of GitHub secrets this source cannot run without
    sample_file = "" # a saved reply in auto/samples, used by the tests
    # For live alerts: if the source has been failing for this many minutes, take its rows out
    # rather than leave an old alert showing. None means keep them until they run out by date.
    drop_after_failing = None
    # Some pages stop listing a show once it has started. For those, tonight's row is kept until the
    # crowd has gone. A feed that lists shows until they are over, and marks cancellations, sets this False.
    keep_tonight = True

    def fetch(self, env):
        """Return the raw reply (bytes, or a dict of them). May raise."""
        raise NotImplementedError

    def sample(self):
        with open(os.path.join(HERE, "samples", self.sample_file), "rb") as f:
            return f.read()

    def parse(self, raw, now):
        """Turn a raw reply into {slot: rows}. Must raise if the reply looks wrong."""
        raise NotImplementedError


_SECRET = ("key", "token", "auth", "secret", "password")


class _CarefulRedirect(urllib.request.HTTPRedirectHandler):
    """Follows redirects, but never to plain http, and never passes a key on to a different site."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, nxt = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if nxt.scheme != "https":
            return None
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and (old.hostname, old.port) != (nxt.hostname, nxt.port):
            for name in list(new.headers) + list(new.unredirected_hdrs):
                if any(t in name.lower() for t in _SECRET):
                    new.headers.pop(name, None)
                    new.unredirected_hdrs.pop(name, None)
        return new


_OPENER = urllib.request.build_opener(_CarefulRedirect)


def host_of(url):
    """Just the site name, for error messages. Never the path, query or any sign-in part."""
    try:
        return urllib.parse.urlsplit(url).hostname or "the site"
    except ValueError:
        return "the site"


def _get_once(url, headers, data, timeout, limit):
    """One try. Returns (body, None) or (None, problem, may_retry)."""
    h = {"User-Agent": AGENT, "Accept-Encoding": "gzip", "Accept": "*/*"}
    h.update(headers or {})
    site = host_of(url)
    problem, again = None, False
    try:
        req = urllib.request.Request(url, data=data, headers=h)
        with _OPENER.open(req, timeout=timeout) as r:
            body = r.read(limit + 1)
            if len(body) > limit:
                problem = f"reply from {site} is too large"
            else:
                if r.headers.get("Content-Encoding") == "gzip" or body[:2] == b"\x1f\x8b":
                    body = gzip.decompress(body)
                    if len(body) > limit * 4:
                        problem = f"reply from {site} is too large"
                if problem is None:
                    return body, None, False
    except urllib.error.HTTPError as e:
        problem = f"HTTP {e.code} from {site}"
        try:
            e.close()   # an error reply left open makes newer Pythons print a warning about it
        except Exception:
            pass
    except urllib.error.URLError as e:
        problem, again = f"could not reach {site}: {type(e.reason).__name__}", True
    except (socket.timeout, TimeoutError):
        problem, again = f"{site} took too long to answer", True
    except ValueError:
        problem = f"bad address or header for {site}"
    except Exception as e:   # reset connections, broken replies, bad gzip and the like
        problem = f"could not read {site}: {type(e).__name__}"
    return None, problem, again


def get(url, headers=None, data=None, timeout=25, limit=8_000_000, tries=1):
    """Fetch a web address. Raises IOError, and only IOError, on anything but a normal reply.

    The address and headers may hold a key, so neither is ever repeated in an error:
    every failure is reported by the site's name and the kind of problem only.

    tries=2 asks once more, straight away, if the site could not be reached or was too slow.
    A site that answers with an error is never asked twice.
    """
    for left in range(max(1, tries) - 1, -1, -1):
        body, problem, again = _get_once(url, headers, data, timeout, limit)
        if problem is None:
            return body
        if not (again and left):
            break
    raise IOError(problem)
