# Rebuild the HRRR archive

Run these commands in the repository root on macOS or Linux with Python 3.10 or later. The builder uses POSIX file locking. It works without a Weatherdesk installation, a GitHub token or NOAA credentials.

## Environment

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install "numpy>=1.26" "eccodes>=2.38" "pyproj>=3.6" "matplotlib>=3.8"
python -m eccodes selfcheck
```

The build needs the ecCodes native library. If the Python distribution does not include a working library for your system, install [ecCodes](https://github.com/ecmwf/eccodes-python) and repeat the self-check. The release frame test used NumPy 2.5.5, eccodes Python 2.51.0, pyproj 3.8.0 and Matplotlib 3.11.2.

## Start with one forecast

```sh
python scripts/build_from_noaa.py --output data/rebuilt --plan
python scripts/build_from_noaa.py --output data/rebuilt --start 2014-10-13T04:00Z --limit 1
```

The first command reports scheduled, stored and missing hours without contacting NOAA or writing files. The second retrieves one three-hour forecast valid at 04 UTC. A frame contains 24,317 points, 14 fields and one outcome code each. Its packed size is 729,510 bytes. The first request uses the [US Atlas state polygons](https://github.com/topojson/us-atlas) bundled under [their original license](../history/US-Atlas-LICENSE) to generate the sampled grid.

## Reproduce the snapshot

A complete rebuild can transfer **350 GB or more** from NOAA and retain about **14.13 GB** of native files. Allow additional space for Python and any Parquet exports. The writer enforces a 50 GB output budget and a 10 GB free disk reserve. Use an empty directory for a new build, or resume the same output directory.

```sh
python scripts/build_from_noaa.py --output data/rebuilt
```

The default destination is `data/native`. An explicit output such as `data/rebuilt` keeps your copy of a release unchanged. The build ends at the [snapshot cutoff](../metadata/snapshot.json). Limit the period with inclusive UTC dates or exact hours, for example `--start 2023-03-01 --end 2023-03-31`. A date without an hour includes that entire UTC day. The schedule includes 03, 09, 15 and 21 UTC, plus every hour on the [65 event days](../history/event_days.json). Shared slots count once.

The decoder retrieves indexed byte ranges from [NOAA HRRR on AWS](https://registry.opendata.aws/noaa-hrrr-pds/). It requests the surface file first, then pressure and native files if the object is missing or the required fields fail validation. Every accepted frame has the same initialization, valid hour, levels and three-hour forecast lead as requested. No neighboring hour replaces a missing frame. The CIN decoder takes the magnitude of negative values and maps positive values within half a GRIB packing step of zero to zero. Larger positive values fail validation. Bulk shear magnitudes use NOAA UPP wind-difference components [as calculated by CALHEL](https://github.com/NOAA-EMC/UPP/blob/develop/sorc/ncep_post.fd/CALHEL.f#L303-L314).

The [19 verified source gaps](../history/source_gaps.json) are skipped by default. Use `--retry-gaps` to recheck them. Additional failures are recorded in the SQLite `failures` table. Interrupted runs can resume with the same command. Only indexed frames count as complete. The writer checks the grid, schema and file extents before appending and retries uncommitted hours. It stops after six consecutive network failures. Do not modify files or run a download into the same destination while a build is active.

Archive digests are specific to published artifacts. SQLite bookkeeping, arrival order, runtime libraries and upstream data availability can change between builds. For reproducibility, compare the decoded cells by UTC time and grid index. A rebuild can place identical frames at different offsets within a monthly file.

## Incremental updates

```sh
python scripts/update_archive.py --output data/rebuilt --plan
python scripts/update_archive.py --output data/rebuilt
```

The updater needs an existing native index. It checks the entire historical schedule, fills missing slots and extends the archive through six hours before the current UTC time. Use `--start` and `--end` to narrow the range when maintaining a subset. The updater does not schedule itself. New observations after the end of 2025 retain **unknown** outcome coverage. The event-day calendar stays fixed.

To export the rebuilt or updated archive, install PyArrow and choose a separate Parquet destination.

```sh
python -m pip install pyarrow
python scripts/export_parquet.py --native data/rebuilt --output data/rebuilt-parquet
```

## Report evidence

The [NCEI Storm Events index and conservative inland mask](../history/events.md) are bundled as `history/events.zip`. This keeps the outcome definitions fixed. Verify the 65-day calendar using `python scripts/check_event_days.py`. It selects the two dates with the most geolocated reports per hazard and year in the study window, breaks ties by date, and merges four study dates. The ranking uses 24–50° N and 126–66° W starting August 12, 2014. Event dates are deliberately oversampled.

For an optional independent reconstruction of the report index, run the following commands.

```sh
python -m pip install pillow scipy
python scripts/build_events.py
```

This downloads annual NCEI details files from 2013 through 2026, including boundary years, and verifies pinned SHA-256 checksums. It writes `data/events/events.zip` without replacing the bundled copy. Some historical revisions may no longer be available. The supplied index retains the pinned event data in that case.
