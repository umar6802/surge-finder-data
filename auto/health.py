"""Exits with an error if a feed has been failing for over a day, so the owner gets one email a day.

    python3 -m auto.health auto/state.json
"""
import datetime as D
import json
import sys


def stale(state, now, hours=23):
    """Feeds that have been failing since about this time yesterday, or longer.

    23 hours, not 24: a once-a-day feed that failed yesterday and again today must be reported
    today even if today's run started a few minutes earlier in the hour than yesterday's.
    """
    out = []
    for sid, s in sorted(state.get("sources", {}).items()):
        since = s.get("failing_since") if isinstance(s, dict) else None
        if not since:
            continue
        try:
            began = D.datetime.strptime(since, "%Y-%m-%dT%H:%MZ").replace(tzinfo=D.timezone.utc)
        except (ValueError, TypeError):
            continue
        if (now - began).total_seconds() >= hours * 3600:
            out.append(f"{sid}: failing since {since}. {s.get('error', '')}"[:300])
    return out


def main(path):
    with open(path, encoding="utf-8") as f:
        state = json.load(f)
    bad = stale(state, D.datetime.now(D.timezone.utc))
    if bad:
        print("These feeds have been failing for over a day. Their last good rows are still on the site,")
        print("but nothing new is coming from them:")
        for line in bad:
            print(" -", line)
        return 1
    print("All feeds that are switched on have worked within the last day.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "auto/state.json"))
