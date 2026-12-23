"""Offline tests of the NOAA builder and native update path."""

from contextlib import closing, redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import numpy as np

from builder import cli, fields, store


class BuilderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "sample"
        self.geo = dict(
            lat=np.array([35.0, 36.0]),
            lon=np.array([-92.0, -91.0]),
            state=np.array(["Arkansas", "Arkansas"]),
        )
        self.data = {k: np.array([29.0, 17.0]) for k, *_ in fields.FEATURES}
        self.payload = (self.geo, self.data, 100)
        self.start = cli.parse_time("2026-03-10T03:00Z")
        self.end = self.start + 6 * store.STEP
        for p in [
            patch.object(fields, "geometry", return_value=self.geo),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ]:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)

    def test_schedule_matches_release(self):
        expected = json.loads((cli.ROOT / "metadata/snapshot.json").read_text())
        times = list(store.schedule(store.FIRST, cli.snapshot_end()))
        self.assertEqual(len(times), expected["scheduled"])
        self.assertEqual(len(times), len(set(times)))
        self.assertEqual(len(set(times) - store.SOURCE_GAPS.keys()), expected["frames"])
        self.assertEqual(
            sum(t[:10] in store.DAYS for t in times), expected["event_frames"]
        )
        self.assertEqual(sum(t.startswith("2014-10-13") for t in times), 24)
        t = cli.parse_time("2014-12-18T03:00Z")
        self.assertEqual(cli.select(t, t, set()), [])
        self.assertEqual(cli.select(t, t, set(), True), ["2014-12-18T03:00Z"])

    def test_plan_does_not_write(self):
        self.assertEqual(cli.build(self.root, self.start, self.end, plan_only=True), 0)
        self.assertFalse(self.root.exists())
        with self.assertRaises(ValueError):
            cli.build(self.root, self.start, self.end, update=True)

    def test_resume_retry_and_update(self):
        with patch.object(
            fields, "fetch", side_effect=[TimeoutError(), self.payload, self.payload]
        ) as fetch:
            self.assertEqual(cli.build(self.root, self.start, self.end), 1)
            self.assertEqual(cli.build(self.root, self.start, self.end, update=True), 0)
            self.assertEqual(cli.build(self.root, self.start, self.end), 0)
            self.assertEqual(fetch.call_count, 3)
        with closing(sqlite3.connect(self.root / "archive.sqlite")) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM failures").fetchone()[0], 0
            )
            self.assertEqual(
                db.execute("SELECT init FROM frames ORDER BY utc").fetchall(),
                [("2026-03-10T00:00Z",), ("2026-03-10T06:00Z",)],
            )
            self.assertEqual(json.loads(store.get(db, "schema"))[0][0], "cape")
        self.assertEqual((self.root / "2026-03.bin").stat().st_size, 120)
        a = np.fromfile(self.root / "2026-03.bin", dtype="<i2").reshape(2, 15, 2)
        self.assertEqual(a[0, 0, 0], 29)
        self.assertEqual(a[0, 1, 0], 290)
        self.assertTrue((a[:, -1, :] == 0).all())

    def test_truncation_guard(self):
        with patch.object(fields, "fetch", return_value=self.payload) as fetch:
            cli.build(self.root, self.start, self.end, limit=1)
            path = self.root / "2026-03.bin"
            path.write_bytes(path.read_bytes()[:20])
            with self.assertRaisesRegex(ValueError, "Truncated monthly data"):
                cli.build(self.root, self.start, self.end)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(path.stat().st_size, 20)

    def test_no_other_files_or_parallel_writer(self):
        self.root.mkdir()
        (self.root / "unrelated").write_text("untouched")
        with self.assertRaises(ValueError):
            cli.build(self.root, self.start, self.end)
        self.assertEqual((self.root / "unrelated").read_text(), "untouched")
        with store.connect(self.root / "native"):
            with self.assertRaises(RuntimeError):
                with store.connect(self.root / "native"):
                    self.fail("second writer acquired the lock")

    def test_products_and_packing(self):
        missing = HTTPError("url", 404, "missing", {}, None)
        init = "2014-10-13T01:00Z"
        with patch.object(
            fields, "_read", side_effect=[missing, missing, (self.data, 200)]
        ) as read:
            self.assertEqual(fields.fetch(init)[1]["_product"], "wrfnat")
            self.assertEqual(
                [call.args for call in read.call_args_list],
                [(init, "wrfsfc"), (init, "wrfprs"), (init, "wrfnat")],
            )
        np.testing.assert_allclose(
            fields._inhibition(np.array([4.33, -15.67]), 1, -1), [0, 15.67]
        )
        with self.assertRaises(ValueError):
            fields._inhibition(np.array([4.33]), 0, 0)

    def test_inland_labels(self):
        geo = dict(
            lon=np.array([-91.0, -94.0, -95.0]), lat=np.array([34.0, 36.0, 40.0])
        )
        self.assertEqual(store.labels(geo, "2026-03-31T21:00Z").tolist(), [0, 0, 0])
        with patch.object(
            store.eventdata, "_window", return_value=([(34.0, -91.0)], False)
        ):
            self.assertEqual(store.labels(geo, "2023-03-31T21:00Z").tolist(), [1, 2, 2])
        with patch.object(
            store.eventdata, "_window", return_value=([(34.0, -91.0)], True)
        ):
            self.assertEqual(store.labels(geo, "2023-03-31T21:00Z").tolist(), [1, 0, 0])
