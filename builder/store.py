"""Append-only monthly files. SQLite commits publish one verified forecast at a time."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import fcntl
import json
import os
import shutil
import sqlite3


from . import events as eventdata
from .topology import HISTORY
import numpy as np

LIMIT = 50_000_000_000
RESERVE = 10_000_000_000
FIRST = datetime(2014, 8, 11, 21, tzinfo=timezone.utc)
FMT = "%Y-%m-%dT%H:00Z"
DAYS = json.loads((HISTORY / "event_days.json").read_text())
# Verified on NOAA's AWS and Google Cloud mirrors, 2026-12-23.
# A newly encountered 404 is never enough to declare an hour unavailable.
SOURCE_GAPS = json.loads((HISTORY / "source_gaps.json").read_text())
STEP = timedelta(hours=1)


def stamp(dt=None):
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def schedule(start, end):
    """Union of regular F03 timestamps and complete event days in the requested window."""
    if start > end:
        raise ValueError(
            "Start must be at or before the end of the requested interval."
        )
    t = max(start, FIRST)
    while t <= end:
        utc = t.strftime(FMT)
        if t.hour % 6 == 3 or utc[:10] in DAYS:
            yield utc
        t += STEP


@contextmanager
def connect(root):
    """One writer per directory. Never overwrite unrelated monthly files."""
    root.mkdir(parents=True, exist_ok=True)
    index = root / "archive.sqlite"
    for p in root.iterdir():
        if p.is_symlink():
            raise ValueError(f"Unexpected link in output directory: {p}")
    if not index.exists() and any(p.name != "writer.lock" for p in root.iterdir()):
        raise ValueError("Choose an empty directory or a complete native archive.")
    with (root / "writer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                "Another writer is already active in this directory."
            ) from exc
        db = sqlite3.connect(index, timeout=15)
        try:
            db.row_factory = sqlite3.Row
            if db.execute(
                "SELECT count(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]:
                names = [r[1] for r in db.execute("PRAGMA table_info(frames)")]
                if names != [
                    "utc",
                    "init",
                    "baseline",
                    "event",
                    "offset",
                    "size",
                    "stats",
                    "transfer",
                    "created",
                ]:
                    raise ValueError("Not a supported native archive.")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS frames(utc TEXT PRIMARY KEY,init TEXT,baseline INTEGER,event INTEGER,
              offset INTEGER,size INTEGER,stats TEXT,transfer INTEGER,created TEXT);
            CREATE TABLE IF NOT EXISTS failures(utc TEXT PRIMARY KEY,attempts INTEGER,retry REAL,message TEXT);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
            """)
            yield db
        finally:
            db.close()


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))


def get(db, key, default=None):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def usage(root):
    return sum(p.stat().st_size for p in root.iterdir() if p.is_file())


def validate(root, db, geo, features):
    """Check the existing index and bound every published file span before resuming."""
    schema = get(db, "schema", None)
    if schema is not None and json.loads(schema) != json.loads(json.dumps(features)):
        raise ValueError("Unexpected archive schema.")
    size = 2 * (len(features) + 1) * len(geo["lat"])
    occupied = {}
    for t, offset, n in db.execute(
        "SELECT utc,offset,size FROM frames ORDER BY substr(utc,1,7),offset"
    ):
        month = datetime.strptime(t, FMT).strftime("%Y-%m")
        if n != size or offset != occupied.get(month, 0):
            raise ValueError("Invalid frame layout for " + month)
        occupied[month] = offset + size
    for month, minimum in occupied.items():
        if (root / (month + ".bin")).stat().st_size < minimum:
            raise ValueError("Truncated monthly data for " + month)
    grid = root / "geometry.npz"
    if not grid.exists():
        if occupied:
            raise ValueError("Missing geometry.npz")
        staging = root / "geometry.tmp.npz"
        np.savez_compressed(staging, **geo)
        staging.replace(grid)
    with np.load(grid, allow_pickle=False) as old:
        if any(not np.array_equal(old[k], geo[k]) for k in ("lat", "lon", "state")):
            raise ValueError("Existing geometry does not match the sampled grid.")


def factors(features):
    return np.array([1.0 if name.startswith("cape") else 0.1 for name, *_ in features])


def labels(geometry, utc):
    lat, lon = geometry["lat"], geometry["lon"]
    if int(utc[:4]) > 2025:
        return np.zeros(len(lat), dtype="<i2")
    rows, gap = eventdata._window(utc)
    out = np.zeros(len(lat), dtype="<i2")
    if not gap:
        x = np.rint((lon + 126) * 20).astype(int)
        y = np.rint((lat - 23) * 20).astype(int)
        mask = np.frombuffer(eventdata._mask(), dtype=np.uint8).reshape(561, 1221)
        out[mask[y, x] == 1] = 2
    # Start points only. Use the haversine distance inside the bounding box.
    for y, x, *_ in rows:
        pos = np.flatnonzero((np.abs(lat - y) <= 0.37) & (np.abs(lon - x) <= 0.6))
        if len(pos):
            a = (
                np.sin(np.radians(lat[pos] - y) / 2) ** 2
                + np.cos(np.radians(lat[pos]))
                * np.cos(np.radians(y))
                * np.sin(np.radians(lon[pos] - x) / 2) ** 2
            )
            out[pos[a <= np.sin(eventdata.RADIUS_KM / 12742.0176) ** 2]] = 1
    return out


def pack(geometry, fields, features, utc):
    n = len(geometry["lat"])
    block = np.full((len(features) + 1, n), -32768, dtype="<i2")
    stats = {}
    for i, ((key, *_), step) in enumerate(zip(features, factors(features))):
        v = np.asarray(fields[key], dtype=float)
        if v.shape != (n,):
            raise ValueError("Unexpected shape for " + key)
        valid = np.isfinite(v)
        if not valid.any():
            raise ValueError("No samples for " + key)
        scaled = np.rint(v[valid] / step)
        if np.abs(scaled).max() > 32767:
            raise ValueError("Outside packed range for " + key)
        block[i, valid] = scaled
        values = scaled * step
        stats[key] = [len(values), float(values.sum()), float(np.square(values).sum())]
    block[-1] = labels(geometry, utc)
    return block, stats


def commit(root, db, utc, init, payload, features):
    geo, fields, transfer = payload
    block, stats = pack(geo, fields, features, utc)
    if "_product" in fields:
        stats["_product"] = fields["_product"]
    schema = json.dumps(features)
    if json.loads(get(db, "schema", schema)) != json.loads(schema):
        raise ValueError("Incompatible field schema.")
    if (
        usage(root) + block.nbytes + 5000000 > LIMIT
        or shutil.disk_usage(root).free < RESERVE + block.nbytes
    ):
        raise OSError("Archive limit or disk reserve reached.")
    if db.execute("SELECT 1 FROM frames WHERE utc=?", (utc,)).fetchone():
        return
    path = root / (utc[:7] + ".bin")
    # Recover only a final unpublished block after interruption.
    offset = db.execute(
        "SELECT coalesce(max(offset+size),0) FROM frames WHERE utc>=? AND utc<?",
        (utc[:7], utc[:7] + "Z"),
    ).fetchone()[0]
    if path.is_symlink() or (path.exists() and path.stat().st_nlink > 1):
        raise ValueError("Refusing to modify a linked monthly file.")
    with path.open("a+b") as f:
        if f.tell() > offset + block.nbytes:
            raise OSError("Unexpected unindexed data in " + str(path))
        if f.tell() < offset:
            raise OSError("Truncated archive file: " + path.name)
        f.truncate(offset)
        f.write(block.tobytes())
        f.flush()
        os.fsync(f.fileno())
    with db:
        put(db, "schema", schema)
        db.execute(
            "INSERT INTO frames VALUES(?,?,?,?,?,?,?,?,?)",
            (
                utc,
                init,
                int(utc[11:13]) % 6 == 3,
                utc[:10] in DAYS,
                offset,
                block.nbytes,
                json.dumps(stats),
                transfer,
                stamp(),
            ),
        )
        db.execute("DELETE FROM failures WHERE utc=?", (utc,))
        put(db, "updated", stamp())
