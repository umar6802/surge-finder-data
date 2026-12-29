"""Prints a short plain summary of what a test run would change.

    python3 -m auto.report before.json after.json state.json run.log
"""
import json
import sys

from . import core


def main(before_path, after_path, state_path, log_path):
    before = json.load(open(before_path, encoding="utf-8"))
    after = json.load(open(after_path, encoding="utf-8"))
    state = json.load(open(state_path, encoding="utf-8"))
    out = ["## Test run", "", "```", open(log_path, encoding="utf-8").read().strip()[:6000], "```", ""]
    for slot in core.LIST_SLOTS:
        b = {core.key(r) for r in before.get(slot, [])}
        new = [r for r in after.get(slot, []) if core.key(r) not in b]
        a = {core.key(r) for r in after.get(slot, [])}
        gone = [r for r in before.get(slot, []) if core.key(r) not in a]
        if new or gone:
            out.append(f"### {slot}: {len(new)} added, {len(gone)} removed")
            out += ["```"] + [("+ " + core.key(r))[:400] for r in new[:60]]
            out += [("- " + core.key(r))[:400] for r in gone[:20]] + ["```", ""]
    for slot in core.DICT_SLOTS:
        new = {k: v for k, v in after.get(slot, {}).items() if before.get(slot, {}).get(k) != v}
        if new:
            out += [f"### {slot}: {len(new)} added or changed", "```", json.dumps(new, ensure_ascii=False)[:2000], "```", ""]
    out.append("### Sources")
    for sid, s in sorted(state.get("sources", {}).items()):
        n = sum(len(v) for v in s.get("rows", {}).values())
        out.append(f"- {sid}: {s.get('health', '?')}, {n} rows" + (f" ({s['error']})" if s.get("error") else ""))
    for n in state.get("notes", []):
        out.append(f"- note: {n}")
    print("\n".join(out))


if __name__ == "__main__":
    main(*sys.argv[1:5])
