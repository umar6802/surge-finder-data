"""Bank holidays for England and Wales, from GOV.UK (Open Government Licence v3.0).

The site already reads this list itself when it can. This keeps the saved copy in
data.json complete for the times it can't.
"""
import json

from . import core
from .base import Source, get

URL = "https://www.gov.uk/bank-holidays.json"


class BankHolidays(Source):
    id = "bank_holidays"
    label = "Bank holidays"
    group = "daily"
    sample_file = "bank_holidays.json"

    def fetch(self, env):
        return get(URL)

    def parse(self, raw, now):
        events = json.loads(raw)["england-and-wales"]["events"]
        if len(events) < 20:
            raise core.Bad("bank holiday list is too short")
        today = core.uk(now).date()
        out = {}
        for e in events:
            day, title = e["date"], core.clean(e["title"], 60)
            if not core.is_day(day) or not title:
                raise core.Bad(f"odd bank holiday entry: {e}")
            # Only days from last week to about sixteen months ahead are useful to the site.
            if core.day_in(day, today, -7, 500):
                out[day] = title
        if not out:
            raise core.Bad("no upcoming bank holidays in the list")
        return {"HOL0": out}
