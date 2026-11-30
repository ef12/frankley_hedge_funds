"""Repeatable synthetic rows. All demo data is fictional."""
from datetime import date, timedelta

from .research import evidence

AS_OF = "2025-06-30"
TICKER = "DEMO"


def prices():
    result = []
    for offset in range(180):
        day = date(2025, 1, 2) + timedelta(days=offset)
        if day.weekday() < 5:
            close = 90 + offset / 10 + (offset % 40 if offset % 40 < 20 else 40 - offset % 40)
            result.append(dict(date=day.isoformat(), open=close - 0.25, close=close))
    return result


def filings():
    return [
        evidence("assets", 530_000_000, "2025-03-31", None),
        evidence("liabilities", 220_000_000, "2025-03-31", None),
        evidence("filing_excerpt", "Revenue depends on a limited number of customers.",
                 "2025-03-31", None),
    ]
