"""Exercise network behavior entirely with local fixtures."""

import argparse
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from scripts import download_archive as dl
from scripts import verify_archive as verify


def entry(key="parquet/2023-03.parquet", data=b"abcdef"):
    return dict(
        name=key.split("/")[-1],
        path=key,
        format=key.split("/")[0],
        bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def response(data, status=200, headers=None):
    stream = io.BytesIO(data)
    stream.status = status
    stream.headers = headers or {}
    return stream


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.asset = entry()
        self.manifest = dict(
            repository="owner/repo",
            tag="v1.0",
            assets=[
                self.asset,
                entry("parquet/2023-04.parquet"),
                entry("native/2023-04.bin"),
            ],
        )
        self.path = verify.destination(self.root, self.asset)
        self.path.parent.mkdir()
        self.part = self.path.with_name(self.path.name + ".part")
        self.release = dl.Release(self.manifest, "")
        self.release.opener = Mock()

    def test_selection(self):
        def selected(fmt="parquet", year=None, month=None):
            args = argparse.Namespace(format=fmt, year=year, month=month)
            return verify.select(args, self.manifest)

        self.assertEqual(len(selected("both")), 3)
        self.assertEqual(len(selected("native")), 1)
        self.assertEqual(len(selected(year="2023")), 2)
        self.assertEqual(selected(month="2023-03"), [self.asset])
        for args in [
            ("both", "2023"),
            ("parquet", "2020"),
            ("native", None, "2023-03"),
        ]:
            with self.assertRaises(ValueError):
                selected(*args)
        self.asset["path"] = "parquet/../../outside"
        with self.assertRaises(ValueError):
            selected()

    def test_resume(self):
        self.part.write_bytes(b"abc")
        self.release.opener.open.return_value = response(
            b"def", 206, {"Content-Range": "bytes 3-5/6"}
        )
        dl.download(self.release, self.asset, self.path)
        req = self.release.opener.open.call_args.args[0]
        self.assertEqual(
            req.full_url,
            "https://github.com/owner/repo/releases/download/v1.0/2023-03.parquet",
        )
        self.assertEqual(req.get_header("Range"), "bytes=3-")
        self.assertTrue(verify.matches(self.path, self.asset))
        self.assertFalse(self.part.exists())

    def test_full_response_and_wrong_offset(self):
        self.part.write_bytes(b"abc")
        self.release.opener.open.side_effect = [
            response(b"bcdef", 206, {"Content-Range": "bytes 1-5/6"}),
            response(b"abcdef"),
        ]
        with self.assertRaisesRegex(ValueError, "range"):
            dl.download(self.release, self.asset, self.path)
        self.assertEqual(self.part.read_bytes(), b"abc")
        dl.download(self.release, self.asset, self.path)
        self.assertEqual(self.path.read_bytes(), b"abcdef")

    @patch("scripts.download_archive.time.sleep")
    def test_truncated_then_corrupted(self, _):
        self.release.opener.open.side_effect = [
            response(b"abc"),
            response(b"def", 206, {"Content-Range": "bytes 3-5/6"}),
        ]
        dl.download(self.release, self.asset, self.path)
        self.assertEqual(self.path.read_bytes(), b"abcdef")
        self.release.opener.open.side_effect = [
            response(b"abcdef"[::-1]) for _ in range(4)
        ]
        other = self.path.with_name("test.parquet")
        with self.assertRaisesRegex(ValueError, "four attempts"):
            dl.download(self.release, self.asset, other)
        self.assertFalse(other.exists())

    def test_unauthorized(self):
        self.release.opener.open.side_effect = HTTPError(
            "hidden", 404, "missing", {}, None
        )
        with self.assertRaisesRegex(ValueError, "HTTP 404"):
            dl.download(self.release, self.asset, self.path)
        self.assertEqual(self.release.opener.open.call_count, 1)
        self.assertFalse(self.path.exists())

    def test_private_pagination_and_redirect(self):
        self.release.token = "sample"
        page = [dict(id=i, name=f"other{i}", state="uploaded") for i in range(100)]
        self.release.opener.open.side_effect = [
            response(b'{"id":22}'),
            response(json.dumps(page).encode()),
            response(b'[{"name":"2023-03.parquet","id":321,"state":"uploaded"}]'),
            response(b"def"),
        ]
        with self.release.open_asset(self.asset["name"], 3):
            pass
        calls = self.release.opener.open.call_args_list
        self.assertIn("page=2", calls[2].args[0].full_url)
        req = calls[-1].args[0]
        self.assertTrue(req.full_url.endswith("/releases/assets/321"))
        self.assertEqual(req.get_header("Authorization"), "Bearer sample")
        handler = dl.SecureRedirect()
        redir = handler.redirect_request(
            req, None, 302, "", {}, "https://asset.example.com/file"
        )
        self.assertIsNone(redir.get_header("Authorization"))
        self.assertEqual(redir.get_header("Range"), "bytes=3-")
        with self.assertRaises(ValueError):
            handler.redirect_request(
                req, None, 302, "", {}, "http://unsafe.example.com/file"
            )

    def test_existing_file_and_offline_verification(self):
        path = self.root / "manifest.json"
        path.write_text(json.dumps(self.manifest))
        argv = ["script", "--month", "2023-03", "--output", str(self.root)]
        with (
            patch("sys.argv", argv),
            patch.object(dl, "MANIFEST", path),
            patch.object(verify, "MANIFEST", path),
            patch.object(dl, "github_token") as auth,
        ):
            self.path.write_bytes(b"abcdef")
            self.assertEqual(dl.main(), 0)
            self.assertEqual(verify.main(), 0)
            self.path.write_bytes(b"uvwxyz")
            self.assertEqual(dl.main(), 1)
            self.assertEqual(verify.main(), 1)
            self.assertEqual(self.path.read_bytes(), b"uvwxyz")
            auth.assert_not_called()
