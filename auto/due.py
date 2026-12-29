"""Which group of checks is due.

Each run of the workflow starts the next one about 15 minutes later and hands it the time
it started. This works out, from that time and the time now, whether one of the
six-times-a-day or once-a-day moments has gone by in between, so the bigger checks happen
on time however late or early a run is.

Use: python3 -m auto.due "<when the last run started>" "<when this run started>"
Both times look like 2026-12-29T07:55Z. Prints one word: live, slow or daily.

     python3 -m auto.due --again "<when the last run started>" "<when this run started>"
After a failed bigger check: prints the time to hand on so it is tried once more, or nothing.
"""
import datetime as D
import re
import sys

UTC = D.timezone.utc
SLOW_AT = ((1, 26), (5, 26), (9, 26), (13, 26), (17, 26), (21, 26))   # hour, minute (UTC): six times a day
DAILY_AT = ((4, 41),)                                                   # once a day
TOO_OLD = D.timedelta(hours=30)   # a gap this long means runs were missed: check everything
_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\dZ")


def parse(text):
    """A time written as 2026-12-29T07:55Z, or None for anything else."""
    if not isinstance(text, str) or not _STAMP.fullmatch(text.strip()):
        return None
    try:
        return D.datetime.strptime(text.strip(), "%Y-%m-%dT%H:%MZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def stamp(now):
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


def _passed(times, since, now):
    """True if one of these times of day falls after `since` and no later than `now`."""
    day = since.date()
    while day <= now.date():
        for hour, minute in times:
            at = D.datetime(day.year, day.month, day.day, hour, minute, tzinfo=UTC)
            if since < at <= now:
                return True
        day += D.timedelta(days=1)
    return False


def due(since_text, now):
    """live, slow or daily. With no usable start time, only the live checks: a wrong or missing
    time must never set off the once-a-day reading of the venue pages again and again."""
    since = parse(since_text)
    if since is None or since > now:
        return "live"
    if now - since > TOO_OLD or _passed(DAILY_AT, since, now):
        return "daily"
    if _passed(SLOW_AT, since, now):
        return "slow"
    return "live"


AGAIN_WITHIN = D.timedelta(minutes=25)


def again(since_text, now_text):
    """The time to hand on after a failed six-a-day or once-a-day check, or "" to move on.

    Handing the old time on makes the next run try the same checks once more. That run starts about
    half an hour after the old time, which is past the limit here, so it cannot ask for a third go."""
    since, now = parse(since_text), parse(now_text)
    if since is None or now is None or not D.timedelta(0) <= now - since <= AGAIN_WITHIN:
        return ""
    return stamp(since)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--again":
        print(again(argv[1] if len(argv) > 1 else "", argv[2] if len(argv) > 2 else ""))
        return 0
    # The second word is the time this run started, written the same way. The run hands exactly that
    # text on to the next run, so the two never disagree about which minute it was.
    now = parse(argv[1]) if len(argv) > 1 else None
    print(due(argv[0] if argv else "", now or D.datetime.now(UTC)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
