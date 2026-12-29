"""Try one source by itself and print what it would add. Writes nothing.

    python3 -m auto.try_source auto.src_bank_holidays BankHolidays            # real fetch
    python3 -m auto.try_source auto.src_bank_holidays BankHolidays --samples  # saved sample, no network
"""
import copy
import importlib
import json
import os
import sys

from . import core


def main(argv):
    mod, cls = argv[0], argv[1]
    samples = "--samples" in argv
    src = getattr(importlib.import_module(mod), cls)()
    now = core.utcnow()
    missing = [k for k in src.needs if not os.environ.get(k)]
    if missing and not samples:
        print("needs", missing, "- use --samples")
        return 2
    raw = src.sample() if samples else src.fetch(os.environ)
    wanted = src.parse(raw, now)
    for n in wanted.pop("_notes", []):
        print("note:", n)
    data = json.load(open("data.json", encoding="utf-8"))
    before = copy.deepcopy(data)
    state, notes = core.blank_state(), []
    for slot, rows in wanted.items():
        items = rows.items() if isinstance(rows, dict) else rows
        print(f"== {slot}: {len(rows)} from the source")
        for r in items:
            print("  ", core.key(r)[:300])
        fn = core.apply_list if slot in core.LIST_SLOTS else core.apply_dict
        print(f"== {slot}: added/removed against the live file:", fn(data, state, src.id, slot, rows, now, notes))
    for n in notes:
        print("note:", n)
    core.check_file(before, data, core.blank_state(), state, now)
    print("File checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
