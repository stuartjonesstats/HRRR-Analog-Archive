"""Summarize systematic coverage in one or more monthly Parquet files."""

import argparse
from pathlib import Path

import duckdb


def open_archive(path):
    """Create a view over the files on disk. No large in-memory DataFrame."""
    path = Path(path)
    files = sorted(path.glob("????-??.parquet")) if path.is_dir() else [path]
    if not files or not all(p.is_file() for p in files):
        raise ValueError(f"No monthly Parquet files at {path}. See docs/download.md.")
    db = duckdb.connect()
    db.execute("SET TimeZone = 'UTC'")
    db.read_parquet([str(p) for p in files]).create_view("archive")
    return db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default="data/parquet")
    args = parser.parse_args()
    try:
        db = open_archive(args.path)
    except ValueError as exc:
        parser.error(str(exc))
    with db:
        db.sql("""
            SELECT year(valid_time) AS utc_year,
                   count(DISTINCT valid_time) AS forecast_hours,
                   count(*) AS point_hours,
                   count(*) FILTER (WHERE outcome = 'reported') AS reported,
                   count(*) FILTER (WHERE outcome = 'no_report') AS no_report,
                   count(*) FILTER (WHERE outcome = 'unknown') AS unknown
            FROM archive WHERE baseline
            GROUP BY utc_year ORDER BY utc_year
        """).show()
    print(
        "Counts describe grid points at forecast hours. One event may label many points."
    )


if __name__ == "__main__":
    main()
