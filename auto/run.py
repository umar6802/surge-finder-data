"""Runs the automatic updaters and rewrites data.json only if something really changed.

    python3 -m auto.run --group live        # every 15 minutes: trains, trams, live road closures
    python3 -m auto.run --group slow        # six times a day: the above plus fixtures and planned closures
    python3 -m auto.run --group daily       # once a day: everything, including venue listings
    python3 -m auto.run --group all --dry-run
    python3 -m auto.run --only bank_holidays --samples   # use saved sample files, no network

Exit code 0 means fine (changed or not). Exit code 1 means nothing was written
because a whole-file check failed. A single source failing is not an error:
its last good rows are kept.
"""
import argparse
import copy
import json
import os
import sys
import traceback
import urllib.parse

from . import core
from .sources import SOURCES


# Each timer also runs everything quicker than itself.
# More automatic rows than this missing at once is taken as an older copy of the file coming back
# (the daily check never removes more than 25 rows in one go).
ROLLED_BACK = 25

GROUPS = {"live": ("live",), "slow": ("live", "slow"), "daily": ("live", "slow", "daily"),
          "all": ("live", "slow", "daily")}


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        if default is None:
            raise
        return default


def run(data, state, group="all", only=None, samples=False, now=None, env=None, cache_dir=None, log=print):
    """Apply every due source to data and state in place. Returns (lines for the commit message, notes)."""
    now = now or core.utcnow()
    env = os.environ if env is None else env
    summary, notes = [], []
    known = {s.id for s in SOURCES}
    if not only:
        # A source that has been switched off or renamed must not leave rows behind that nobody looks after.
        for sid in sorted(set(state.get("sources", {})) - known):
            cleared = core.clear_source(data, state, sid)
            del state["sources"][sid]
            log(f"- {sid}: no longer used, {cleared} rows cleared")
            if cleared:
                summary.append(f"{sid} (no longer used): {cleared} rows cleared")
    if not only:
        # Live alerts that the cloud check has not confirmed again in time: it may have stopped running.
        stale = core.drop_stale_live(data, now)
        if stale:
            log(f"- live check: {stale} live alerts not confirmed for {core.LIVE_STALE_HOURS} hours, cleared")
            summary.append(f"live check: {stale} old live alerts cleared")
    # Dozens of our rows missing at once means an older copy of the file was saved over a newer one.
    lost = core.missing_rows(data, state, now)
    rolled_back = lost > ROLLED_BACK
    if rolled_back:
        log(f"- {lost} automatic rows are missing at once: treating the file as an older copy and putting them back")
        notes.append(f"all: {lost} automatic rows went missing at once, so they were put back rather than treated as removed by hand")
    for src in SOURCES:
        if only and src.id not in only:
            continue
        if not only and src.group not in GROUPS[group]:
            continue
        st = core.src_state(state, src.id)
        missing = [k for k in src.needs if not env.get(k)]
        if missing and not samples:
            log(f"- {src.id}: skipped, waiting for {', '.join(missing)}")
            if st.get("health") != "needs key":
                st["health"] = "needs key"
            st.pop("error", None)
            st.pop("failing_since", None)
            cleared = core.clear_source(data, state, src.id)   # a key was taken away: don't leave old rows behind
            if cleared:
                summary.append(f"{src.label}: {cleared} rows cleared")
            continue
        try:
            raw = src.sample() if samples else _fetch(src, env, cache_dir)
            wanted = src.parse(raw, now)
            # Notes are saved in the public state.json too, so they are masked like error messages (before the cut).
            own_notes = [f"{src.id}: {core.clean(_safe(str(n), env), 200)}" for n in wanted.pop("_notes", [])[:8]]
            added = gone = 0
            # Work on copies and swap them in only if every part of this source passed,
            # so a source that fails half-way changes nothing at all.
            d2, s2 = copy.deepcopy(data), copy.deepcopy(state)
            for slot, rows in wanted.items():
                if slot in core.LIST_SLOTS:
                    a, g = core.apply_list(d2, s2, src.id, slot, rows, now, own_notes, rolled_back, src.keep_tonight)
                elif slot in core.DICT_SLOTS:
                    a, g = core.apply_dict(d2, s2, src.id, slot, rows, now, own_notes)
                else:
                    raise core.Bad(f"{src.id}: unknown slot {slot}")
                added += a
                gone += g
            data.clear()
            data.update(d2)
            state.clear()
            state.update(s2)
            st = core.src_state(state, src.id)
            notes.extend(own_notes)
            st["health"] = "ok"
            st.pop("error", None)
            st.pop("failing_since", None)
            log(f"- {src.id}: ok, {added} added, {gone} removed")
            if added or gone:
                summary.append(f"{src.label}: {added} added, {gone} removed")
        except Exception as e:  # one bad source must never stop the others
            dropped = core.keep_last_good(data, state, src.id, now)
            msg = _safe(f"{type(e).__name__}: {e}", env)[:300]
            since = st.get("failing_since")
            if not since:
                since = st["failing_since"] = now.strftime("%Y-%m-%dT%H:%MZ")
            stale = (now - core.parse_iso(since)).total_seconds() / 60
            if src.drop_after_failing is not None and stale >= src.drop_after_failing:
                dropped += core.clear_source(data, state, src.id)
            log(f"- {src.id}: FAILED, kept last good data ({dropped} old rows cleared). {msg}")
            if not isinstance(e, (core.Bad, IOError)):
                log(_safe(traceback.format_exc(limit=4), env)[:1500])
            if st.get("health") != "failing":
                st["health"] = "failing"
                st["error"] = msg
            if dropped:
                summary.append(f"{src.label}: {dropped} finished rows cleared")
    return summary, notes


def _safe(msg, env):
    """Never let a key leak into a log line or a saved error message.

    Masks every secret-looking value from the environment, as stored, stripped, and in the
    two forms it takes inside a web address.
    """
    for k, v in env.items():
        if not v or not any(t in k.upper() for t in ("KEY", "TOKEN", "SECRET", "PASS")):
            continue
        for form in {v, v.strip()}:
            if len(form) < 6:
                continue
            for shape in {form, urllib.parse.quote(form, safe=""), urllib.parse.quote_plus(form)}:
                msg = msg.replace(shape, "***")
    return msg


def _fetch(src, env, cache_dir):
    """Fetch once per run, even if saving has to be retried."""
    if not cache_dir:
        return src.fetch(env)
    import pickle
    path = os.path.join(cache_dir, src.id + ".pickle")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return pickle.load(f)
    raw = src.fetch(env)
    os.makedirs(cache_dir, exist_ok=True)
    with open(path, "wb") as f:
        pickle.dump(raw, f)
    return raw


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="all", choices=["live", "slow", "daily", "all"])
    ap.add_argument("--only", action="append")
    ap.add_argument("--samples", action="store_true", help="read saved sample files instead of the network")
    ap.add_argument("--dry-run", action="store_true", help="check everything but write nothing")
    ap.add_argument("--data", default="data.json")
    ap.add_argument("--state", default="auto/state.json")
    ap.add_argument("--cache-dir")
    ap.add_argument("--message-file", help="write a one-line commit message here when something changed")
    a = ap.parse_args(argv)
    if a.samples:
        a.dry_run = True   # sample files are for testing only and must never reach the real file

    now = core.utcnow()
    with open(a.data, encoding="utf-8") as f:
        text_before = f.read()
    before = json.loads(text_before)
    try:
        state_before = load(a.state, core.blank_state())
        if not isinstance(state_before, dict) or not isinstance(state_before.get("sources"), dict):
            raise ValueError("no list of sources in it")
        for sid, entry in state_before["sources"].items():
            if not isinstance(entry, dict) or not isinstance(entry.get("rows", {}), dict):
                raise ValueError(f"the entry for {sid} is not in the right shape")
    except (ValueError, TypeError) as e:
        print(f"STOP, nothing written: {a.state} is damaged ({str(e)[:120]}). Restore the last good copy with: "
              f"git checkout <an earlier commit> -- {a.state}  Do not delete it or empty it: it records which "
              f"rows are automatic.")
        return 1
    if not isinstance(before, dict):
        print("STOP, nothing written: data.json is not in the right shape.")
        return 1
    data, state = copy.deepcopy(before), copy.deepcopy(state_before)

    summary, notes = run(data, state, a.group, a.only, a.samples, now, cache_dir=a.cache_dir)
    # Keep the notes of sources that did not run this time (a 15-minute run must not wipe the daily ones).
    known = {s.id for s in SOURCES} | {"all"}
    ran = {s.id for s in SOURCES if (s.id in a.only if a.only else s.group in GROUPS[a.group])} | {"all"}
    kept = [n for n in state_before.get("notes", []) if isinstance(n, str) and n.split(":", 1)[0] in known - ran]
    notes = sorted(set(kept + notes))[:80]
    if state.get("notes", []) != notes:
        state["notes"] = notes

    try:
        changed = core.key(data) != core.key(before)
        if changed:
            data["STAMP"] = now.strftime("%Y-%m-%dT%H:%MZ")
        text = core.check_file(before, data, state_before, state, now)
    except core.Bad as e:
        print(f"STOP, nothing written: {e}")
        return 1
    state_text = core.dump_state(state)
    state_changed = state_text != core.dump_state(state_before)
    for n in notes:
        print(f"  note: {n}")
    if not changed and not state_changed:
        print("No change.")
        return 0
    msg = "Auto update: " + ("; ".join(summary) if summary else "status only")
    print(("Would write. " if a.dry_run else "") + msg[:200])
    if a.dry_run:
        return 0
    if changed:
        with open(a.data, "w", encoding="utf-8") as f:
            f.write(text)
    if state_changed:
        os.makedirs(os.path.dirname(a.state) or ".", exist_ok=True)
        with open(a.state, "w", encoding="utf-8") as f:
            f.write(state_text)
    if a.message_file:
        with open(a.message_file, "w", encoding="utf-8") as f:
            f.write(msg[:200] + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
