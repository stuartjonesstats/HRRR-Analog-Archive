"""Offline checks of the packed columns and published manifest."""

import csv
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from scripts import export_parquet as export
from builder.fields import FEATURES


class ParquetTest(unittest.TestCase):
    def test_release_catalog(self):
        meta = export.ROOT / "metadata"
        manifest = json.loads((meta / "manifest.json").read_text())
        snapshot = json.loads((meta / "snapshot.json").read_text())
        parquet = {
            a["name"][:7]: a["rows"]
            for a in manifest["assets"]
            if a["format"] == "parquet"
        }
        native = {a["name"] for a in manifest["assets"] if a["format"] == "native"}
        self.assertEqual(
            native, {m + ".bin" for m in parquet} | {"archive.sqlite", "geometry.npz"}
        )
        self.assertEqual(len(parquet), snapshot["months"])
        self.assertEqual(sum(parquet.values()), snapshot["rows"])
        with (meta / "coverage.csv").open() as f:
            records = list(csv.DictReader(f))
        self.assertEqual({r["month"]: int(r["point_hours"]) for r in records}, parquet)
        for r in records:
            self.assertEqual(
                int(r["forecasts"]) * snapshot["points_per_frame"],
                sum(int(r[key]) for key in ("reported", "no_report", "unknown")),
            )
        self.assertEqual([f["key"] for f in export.FIELDS], [f[0] for f in FEATURES])

    def test_packed_fields_and_outcomes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            geo = dict(
                lat=np.array([35.0, 36.0, 37.0]),
                lon=np.array([-92.0, -91.0, -90.0]),
                state=pa.array(["Arkansas"] * 3),
            )
            blocks = np.zeros((2, 15, 3), dtype="<i2")
            blocks[1, 0, :] = [350, 100, 0]
            blocks[1, 1, :] = [123, 25, -32768]
            blocks[1, -1, :] = [0, 1, 2]
            blocks.tofile(root / "2023-03.bin")
            size = blocks[0].nbytes
            rows = [
                ("2023-03-01T03:00Z", "2023-03-01T00:00Z", 1, 0, size, size),
                ("2023-03-01T09:00Z", "2023-03-01T06:00Z", 1, 0, 0, size),
            ]
            export.export(root, root, geo, "2023-03", rows)
            t = pq.read_table(root / "2023-03.parquet")
            self.assertEqual(
                t["outcome"].to_pylist()[:3], ["unknown", "reported", "no_report"]
            )
            self.assertEqual(t["cape"].to_pylist(), [350, 100, 0, 0, 0, 0])
            self.assertAlmostEqual(t["cin"][0].as_py(), 12.3, places=5)
            self.assertIsNone(t["cin"][2].as_py())
            self.assertEqual(t["valid_time"].type.tz, "UTC")
            with self.assertRaises(FileExistsError):
                export.export(root, root, geo, "2023-03", rows)
