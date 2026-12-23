"""Check the published monthly coverage, or generate a new per-month CSV."""

import argparse
import csv
import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]


def audit(path):
    snapshot = json.loads((ROOT / "metadata/snapshot.json").read_text())
    n = snapshot["points_per_frame"]
    conn = duckdb.connect(config={"threads": 4})
    conn.execute("SET TimeZone = 'UTC'")
    expected = {
        a["name"]: a["rows"]
        for a in json.loads((ROOT / "metadata/manifest.json").read_text())["assets"]
        if a["format"] == "parquet"
    }
    rows = []
    for name, count in sorted(expected.items()):
        counts = conn.execute(
            """
            WITH hourly AS (
                SELECT valid_time, count(*) AS samples, count(DISTINCT point_id) AS sites,
                       min(point_id) AS first_id, max(point_id) AS last_id,
                       bool_and(valid_time - init_time = interval '3 hours'
                          AND strftime(valid_time, '%Y-%m') = ?
                          AND baseline = (hour(valid_time) IN (3,9,15,21))
                          AND (baseline OR event_day)) AS valid,
                       bool_and(baseline)::INT AS regular, bool_and(event_day)::INT AS event,
                       count(*) FILTER (WHERE outcome='reported') AS reported,
                       count(*) FILTER (WHERE outcome='no_report') AS no_report,
                       count(*) FILTER (WHERE outcome='unknown') AS unknown_count
                FROM read_parquet(?) GROUP BY valid_time
            )
            SELECT count(*) AS forecasts, sum(regular) AS baseline, sum(event) AS event_day,
                   sum(samples) AS point_hours, sum(reported) AS reported,
                   sum(no_report) AS no_report, sum(unknown_count) AS unknown_count,
                   bool_and(valid AND first_id=0 AND last_id=? AND samples=? AND sites=?
                            AND samples=reported+no_report+unknown_count) AS ok
            FROM hourly
        """,
            [name[:7], str(path / name), n - 1, n, n],
        ).fetchone()
        if not counts[-1] or counts[3] != count:
            raise ValueError(f"Invalid coverage in {name}")
        rows.append([name[:7], *counts[:-1]])
    conn.close()
    totals = [sum(col) for col in zip(*(r[1:] for r in rows))]
    if totals[:4] != [
        snapshot[key] for key in ("frames", "baseline", "event_frames", "rows")
    ]:
        raise ValueError("Coverage differs from the snapshot")
    print("Verified", len(rows), "months and", totals[3], "point-hours")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parquet", type=Path, default=Path("data/parquet"))
    parser.add_argument("--write", type=Path, help="Write coverage CSV to a new file")
    args = parser.parse_args()
    rows = audit(args.parquet)
    header = [
        "month",
        "forecasts",
        "baseline",
        "event_day",
        "point_hours",
        "reported",
        "no_report",
        "unknown",
    ]
    if args.write:
        with args.write.open("x", newline="") as file:
            csv.writer(file, lineterminator="\n").writerows([header, *rows])
    else:
        with (ROOT / "metadata/coverage.csv").open(newline="") as file:
            if list(csv.reader(file)) != [header, *[list(map(str, r)) for r in rows]]:
                raise ValueError(
                    "Monthly outcome counts differ from published coverage"
                )


if __name__ == "__main__":
    main()
