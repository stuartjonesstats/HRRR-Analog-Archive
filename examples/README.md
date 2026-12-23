# Explore the monthly Parquet files

From the repository root, install DuckDB and download one month using the [download instructions](../docs/download.md). The scripts below run on local files.

```sh
python -m pip install duckdb
python scripts/download_archive.py --format parquet --month 2023-03
python examples/load_data.py data/parquet/2023-03.parquet
python examples/historical_knn.py data/parquet/2023-03.parquet --valid 2023-03-31T21:00Z --lat 35 --lon -91.25
```

Each script also accepts a directory of months. With no path, both read all the monthly files under `data/parquet`. Start with a single month to bound the work. Results reflect only the files you load.

For an interactive walkthrough, install JupyterLab in the same environment, launch `jupyter lab` from the repository root and open [explore_dataset.ipynb](explore_dataset.ipynb). The notebook works with any complete month containing multiple baseline days.

## Reading the results

The coverage summary counts all baseline point-hours, including unknown outcomes. The KNN script takes the nearest sampled grid point to the requested latitude and longitude. Inspect the returned coordinates because the nearest point can be far away for an offshore or out-of-domain location. By default it uses the latest baseline hour in the input. Supply `--valid` to choose another available timestamp.

The KNN example uses baseline candidates at least 24 hours older than that target. It shows eight neighbors by default. Try `-k 12` or `--profile balanced` to examine sensitivity to the number of neighbors or ingredient weights. The [methodology](../docs/methodology.md) explains the weighting and why these results cannot establish event probabilities.
