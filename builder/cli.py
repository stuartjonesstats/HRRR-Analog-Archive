"""Command-line NOAA backfill and update driver."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
from urllib.error import HTTPError

from . import fields, store

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "data" / "native"


def parse_time(value, *, end=False):
    if len(value) == 10:
        value += "T23:00Z" if end else "T00:00Z"
    return datetime.strptime(value, store.FMT).replace(tzinfo=timezone.utc)


def snapshot_end():
    metadata = json.loads((ROOT / "metadata/snapshot.json").read_text())
    return parse_time(metadata["last_utc"])


def completed(db):
    return {r[0] for r in db.execute("SELECT utc FROM frames")}


def select(start, end, existing, include_gaps=False, limit=None):
    plan = list(store.schedule(start, end))
    missing = [utc for utc in plan if utc not in existing]
    known = [t for t in missing if t in store.SOURCE_GAPS]
    todo = [t for t in missing if include_gaps or t not in store.SOURCE_GAPS]
    print(
        f"{len(plan):,} scheduled, {len(plan) - len(missing):,} already stored, "
        f"{len(known):,} verified gaps, {len(todo[:limit]):,} to attempt.",
        flush=True,
    )
    return todo[:limit]


def build(
    root, start, end, *, limit=None, include_gaps=False, plan_only=False, update=False
):
    index = root / "archive.sqlite"
    if update and not index.is_file():
        raise ValueError(
            "Update requires an existing native archive. Use build_from_noaa.py to create one."
        )
    if plan_only:
        existing = set()
        if index.is_file():
            db = sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                existing = completed(db)
            finally:
                db.close()
        select(start, end, existing, include_gaps, limit)
        return 0
    with store.connect(root) as db:
        if store.get(db, "paused", False):
            raise ValueError("Archive marked paused. Use a separate working copy.")
        todo = select(start, end, completed(db), include_gaps, limit)
        if not todo:
            return 0
        store.validate(root, db, fields.geometry(), fields.FEATURES)
        failures = consecutive = saved = 0
        for utc in todo:
            init = (parse_time(utc) - 3 * store.STEP).strftime(store.FMT)
            try:
                payload = fields.fetch(init)
            except (OSError, ValueError, RuntimeError) as exc:
                failures += 1
                # One absent object is not evidence of a network outage.
                offline = isinstance(exc, OSError) and not (
                    isinstance(exc, HTTPError) and exc.code == 404
                )
                consecutive = consecutive + 1 if offline else 0
                message = f"{utc} {type(exc).__name__}: {exc}"[:240]
                with db:
                    db.execute(
                        """INSERT INTO failures(utc,attempts,retry,message) VALUES(?,1,0,?)
                    ON CONFLICT(utc) DO UPDATE SET attempts=attempts+1,retry=0,message=excluded.message""",
                        (utc, message),
                    )
                print(message, file=sys.stderr, flush=True)
                if consecutive >= 6:
                    print(
                        "Stopping after six consecutive network errors.",
                        file=sys.stderr,
                    )
                    break
                continue
            # Local data-integrity or disk failures must stop the writer.
            store.commit(root, db, utc, init, payload, fields.FEATURES)
            consecutive = 0
            saved += 1
            if saved == 1 or saved % 20 == 0:
                print(
                    f"Committed {utc} ({saved + failures:,}/{len(todo):,} attempted)",
                    flush=True,
                )
        print(f"Saved {saved:,} forecasts. Failed {failures:,}. Output {root}")
        if failures:
            print("Rerun to retry outstanding hours.", file=sys.stderr)
            return 1
    return 0


def main(update=False):
    parser = argparse.ArgumentParser(
        description="Update an existing native archive."
        if update
        else "Build the native HRRR archive from NOAA. A full run can transfer about 350 GB or more."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Native archive (default data/native in repository)",
    )
    parser.add_argument("--start", help="First UTC date or timestamp (inclusive)")
    parser.add_argument("--end", help="Last UTC date or timestamp (inclusive)")
    parser.add_argument(
        "--limit", type=int, help="Maximum number of outstanding hours to attempt"
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Print counts without writing or fetching data",
    )
    parser.add_argument(
        "--retry-gaps",
        action="store_true",
        help="Also attempt the verified source gaps",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    try:
        start = parse_time(args.start) if args.start else store.FIRST
        cutoff = (
            datetime.now(timezone.utc) - 6 * store.STEP if update else snapshot_end()
        )
        end = min(parse_time(args.end, end=True), cutoff) if args.end else cutoff
        if end < store.FIRST or start > end:
            raise ValueError("No overlap with the supported time range.")
        return build(
            args.output.expanduser().resolve(),
            start,
            end,
            limit=args.limit,
            include_gaps=args.retry_gaps,
            plan_only=args.plan,
            update=update,
        )
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print("Interrupted. Rerun the command to resume.", file=sys.stderr)
        return 130
