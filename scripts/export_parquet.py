"""Export and round-trip check complete monthly partitions from a native snapshot."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import sqlite3

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
FIELDS = json.loads((ROOT / "metadata/ingredients.json").read_text())
CODES = np.array(["unknown", "reported", "no_report"])
STEP = 16


def export(native, output, geometry, month, rows):
    n = len(geometry["lat"])
    shape = (len(FIELDS) + 1, n)
    size = 2 * shape[0] * n
    result = output / (month + ".parquet")
    tmp = result.with_suffix(".parquet.part")
    if result.exists():
        raise FileExistsError(result)
    blocks = np.memmap(
        native / (month + ".bin"),
        mode="r",
        dtype="<i2",
        shape=(max(row[4] for row in rows) // size + 1, *shape),
    )

    def batch(group):
        utc, init, base, event, offsets, sizes = zip(*group)
        if any(s != size or o < 0 or o % size for o, s in zip(offsets, sizes)):
            raise ValueError("Invalid frame location")
        a = blocks[np.array(offsets) // size]
        count = len(group)

        def times(values):
            ts = pa.array(
                [datetime.fromisoformat(t.replace("Z", "+00:00")) for t in values],
                type=pa.timestamp("us", tz="UTC"),
            )
            return ts.take(np.repeat(np.arange(count, dtype="int32"), n))

        data = dict(
            valid_time=times(utc),
            init_time=times(init),
            point_id=np.tile(np.arange(n, dtype="int32"), count),
            latitude=np.tile(geometry["lat"], count),
            longitude=np.tile(geometry["lon"], count),
            state=pa.concat_arrays([geometry["state"]] * count),
            baseline=np.repeat(np.asarray(base, bool), n),
            event_day=np.repeat(np.asarray(event, bool), n),
        )
        for i, f in enumerate(FIELDS):
            v = a[:, i, :].reshape(-1)
            data[f["key"]] = pa.array(
                v.astype(np.float32) / (10 if f["scale"] == 0.1 else 1),
                mask=v == -32768,
                type=pa.float32(),
            )
        labels = a[:, -1, :].reshape(-1)
        if labels.min() < 0 or labels.max() >= len(CODES):
            raise ValueError("Invalid report code")
        data["outcome"] = pa.array(CODES).take(labels)
        return pa.table(data)

    first = batch(rows[:STEP])
    with pq.ParquetWriter(
        tmp, first.schema, compression="zstd", compression_level=3
    ) as writer:
        writer.write_table(first)
        for start in range(STEP, len(rows), STEP):
            writer.write_table(batch(rows[start : start + STEP]))
    with pq.ParquetFile(tmp) as check:
        if check.metadata.num_rows != len(rows) * n:
            raise ValueError("Wrong row count")
        for i in range(check.num_row_groups):
            if not check.read_row_group(i, use_threads=False).equals(
                batch(rows[i * STEP : (i + 1) * STEP])
            ):
                raise ValueError(f"Round trip mismatch {month} group {i}")
    tmp.rename(result)
    print(month, len(rows) * n, result.stat().st_size, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path, default=Path("data/native"))
    parser.add_argument("--output", type=Path, default=Path("data/parquet"))
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=2)
    parser.add_argument("--month", help="Export just YYYY-MM")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with np.load(args.native / "geometry.npz", allow_pickle=False) as g:
        geo = dict(lat=g["lat"], lon=g["lon"], state=pa.array(g["state"]))
    db = sqlite3.connect(
        (args.native / "archive.sqlite").resolve().as_uri() + "?mode=ro", uri=True
    )
    groups = {}
    for row in db.execute(
        "SELECT utc,init,baseline,event,offset,size FROM frames ORDER BY utc"
    ):
        m = row[0][:7]
        if args.month is None or m == args.month:
            groups.setdefault(m, []).append(row)
    db.close()
    if not groups:
        parser.error("No matching frames")
    with ThreadPoolExecutor(args.workers) as pool:
        for task in [
            pool.submit(export, args.native, args.output, geo, m, r)
            for m, r in groups.items()
        ]:
            task.result()


if __name__ == "__main__":
    main()
