"""NCEI Storm Events report starts. See history/events.md for coverage and limits."""

from datetime import datetime, timedelta
from functools import lru_cache
import json
from .topology import HISTORY
from zipfile import ZipFile

ARCHIVE = HISTORY / "events.zip"
RADIUS_KM = 40
WINDOW_HOURS = 3
TYPES = ("Tornado", "Hail", "Thunderstorm Wind")


@lru_cache(maxsize=1)
def _archive():
    return ZipFile(ARCHIVE)


@lru_cache(maxsize=1)
def _mask():
    mask = _archive().read("inland")
    if len(mask) != 1221 * 561:
        raise ValueError("Incomplete coverage mask.")
    return mask


@lru_cache(maxsize=32)
def _day(day):
    return json.loads(_archive().read(day.date().isoformat()))


@lru_cache(maxsize=96)
def _window(utc):
    if not isinstance(utc, str):
        raise ValueError("UTC time required.")
    start = datetime.fromisoformat(utc.replace("Z", "+00:00"))
    if start.utcoffset() != timedelta(0) or not 2014 <= start.year <= 2025:
        raise ValueError("UTC window outside coverage.")
    end = start + timedelta(hours=WINDOW_HOURS)
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = []
    gap = False
    while day < end:
        lo, hi = (start - day).total_seconds() / 60, (end - day).total_seconds() / 60
        for minute, key, kind, lat, lon, location, detail in _day(day):
            if lo <= minute < hi:
                if lat is None or lon is None:
                    gap = True
                else:
                    stamp = (day + timedelta(minutes=minute)).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                    rows.append((lat, lon, key, TYPES[kind], stamp, location, detail))
        day += timedelta(days=1)
    return rows, gap
