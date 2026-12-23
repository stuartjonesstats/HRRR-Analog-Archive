"""Reproduce the optional event-day set from bundled NOAA event starts."""

from collections import Counter, defaultdict
from pathlib import Path
import json
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from builder import events as eventdata  # noqa: E402


def choose():
    reasons = defaultdict(list)
    for d in ("2021-03-25", "2022-04-05", "2023-03-31", "2024-05-06"):
        reasons[d].append("Original case study")
    daily = defaultdict(Counter)
    with ZipFile(eventdata.ARCHIVE) as db:
        for day in db.namelist():
            if not "2014-08-12" <= day < "2026-01-01":
                continue
            for _, _, kind, y, x, *_ in json.loads(db.read(day)):
                if y is not None and 24 <= y <= 50 and -126 <= x <= -66:
                    daily[day[:4], kind][day] += 1
    for (_, kind), counts in sorted(daily.items()):
        for day in sorted(counts, key=lambda d: (-counts[d], d))[:2]:
            reasons[day].append(f"{eventdata.TYPES[kind]} · {counts[day]} starts")
    return dict(sorted(reasons.items()))


if __name__ == "__main__":
    days = choose()
    if days != json.loads((ROOT / "history/event_days.json").read_text()):
        raise SystemExit("Report-derived sample differs from the bundled calendar.")
    print(f"All {len(days)} selected UTC dates and selection reasons match.")
