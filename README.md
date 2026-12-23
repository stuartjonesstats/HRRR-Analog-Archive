# HRRR Analog Archive

Search **470,460,999 forecast point-hours** over the contiguous United States. Each row pairs a three-hour HRRR forecast environment with a later NOAA Storm Events report match. Use the monthly Parquet files for analysis or the packed native files for indexed retrieval and incremental updates.

[Download the snapshot](https://github.com/stuartjonesstats/HRRR-Analog-Archive/releases/tag/v2026.12.23) · [Monthly coverage](metadata/coverage.csv) · [Data dictionary](docs/data_dictionary.md) · [Methodology](docs/methodology.md) · [Example notebook](examples/explore_dataset.ipynb)

## Try a month

With Git and Python 3.10 or later, run these commands in a terminal. No GitHub account is required. The March 2023 example downloads only one monthly file.

```sh
git clone https://github.com/stuartjonesstats/HRRR-Analog-Archive.git
cd HRRR-Analog-Archive
python3 -m venv .venv
source .venv/bin/activate
python -m pip install duckdb
python scripts/download_archive.py --anonymous --month 2023-03
python scripts/verify_archive.py --month 2023-03
python examples/load_data.py data/parquet/2023-03.parquet
```

Find eight earlier environments resembling a forecast in eastern Arkansas. The example searches baseline forecasts at least 24 hours older than the reference. No report label enters the distance calculation.

```sh
python examples/historical_knn.py data/parquet/2023-03.parquet --valid 2023-03-31T21:00Z --lat 35 --lon -91.25
```

See [the walkthrough](examples/README.md) for custom locations, additional months and the experimental Balanced Severe profile.

## Choose a format

| Format | Size in decimal GB | Contents | Command |
|---|---:|---|---|
| Parquet | 7.72 | 149 monthly tables, Zstandard compressed | `python scripts/download_archive.py` |
| Native | 14.13 | 149 packed monthly files, SQLite index and NumPy grid | `python scripts/download_archive.py --format native` |
| Both | 21.85 | The same observations in both formats | `python scripts/download_archive.py --format both` |

The [download and verification scripts](docs/download.md) use the Python standard library. They support interrupted transfers, check SHA-256 against the [release manifest](metadata/manifest.json) and skip verified files. Add `--year 2023` for a Parquet year or `--dry-run` to estimate a download. Data files are release assets. The source-code ZIP contains the tools and metadata only.

## Snapshot v2026.12.23

| Measure | Coverage |
|---|---|
| Valid times | August 11, 2014 at 21 UTC through December 23, 2026 at 03 UTC |
| Forecasts | 19,347 of 19,366 scheduled hours, with [19 documented gaps](history/source_gaps.json) |
| Grid | 24,317 points per forecast, approximately 18 km apart |
| Regular sample | 18,047 hours at 03, 09, 15 and 21 UTC |
| Event sample | All 24 hours on [65 selected dates](history/event_days.json), including 260 regular slots |
| Ingredients | 14 fields including CAPE, CIN magnitude, bulk shear, storm-relative helicity, temperature, dew point, precipitable water and lifted index |
| Outcome | Tornado, hail or thunderstorm wind report starts within 40 km in the next three hours |

**Use the baseline flag for regular sampling.** Event days were selected partly from report counts, so including the extra event hours biases the distribution toward active weather. Overlapping slots occur once.

**Keep unknown outcomes separate.** Report labels cover 2014–2025. All 2026 outcomes are unknown. Missing reports cannot establish storm failure. Several neighboring rows may describe the same storm. The archive does not provide calibrated severe weather probabilities.

## Build, extend and verify

The prebuilt release is the fastest starting point. A full [NOAA rebuild](docs/rebuilding.md) on macOS or Linux can transfer **350 GB or more**. Test one forecast in a separate directory first.

```sh
python -m pip install -r requirements.txt
python scripts/build_from_noaa.py --output data/rebuilt --start 2014-10-13T04:00Z --limit 1
python scripts/export_parquet.py --native data/rebuilt --output data/rebuilt-parquet
python -m unittest discover -s tests
```

Use `python scripts/audit_parquet.py` to validate the complete Parquet release against monthly coverage, including lead times, point IDs and outcome totals. For incremental native builds, see the [updater instructions](docs/rebuilding.md#incremental-updates). Updating changes the files and their hashes. Keep a clean snapshot separately if you need byte-for-byte reproduction.

## Sources and citation

This independent dataset transforms [NOAA HRRR forecasts](https://registry.opendata.aws/noaa-hrrr-pds/) and [NCEI Storm Events](https://www.ncei.noaa.gov/stormevents/) using [US Atlas](https://github.com/topojson/us-atlas) state geometry. NOAA does not endorse this project. The HRRR files are sampled and repacked, and the report labels are derived. See [source notes](history/events.md), [licensing](#licensing) and [citation metadata](CITATION.cff).

## Licensing

The [MIT License](LICENSE) applies to all original project software, examples, notebooks and documentation. Include the copyright and permission notice with copies or substantial portions.

Stuart Jones dedicates all rights he holds in the dataset, including its selection, arrangement, derived labels, metadata and database rights, under [CC0 1.0 Universal](LICENSE-DATA). You may use, modify and redistribute these contributions for any purpose, including commercial use. Citation is appreciated.

These grants include the previously released **v2026.12.23** source and all 300 data assets. They supersede the earlier reservation of rights in that snapshot. Third-party materials retain their own terms. Keep the [US Atlas notice](history/US-Atlas-LICENSE) with the bundled geometry. Please credit [NOAA HRRR](https://registry.opendata.aws/noaa-hrrr-pds/) and [NCEI Storm Events](https://www.ncei.noaa.gov/stormevents/) and identify the data as processed. Do not imply NOAA endorsement.
