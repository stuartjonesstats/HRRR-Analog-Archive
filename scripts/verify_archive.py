"""Offline verification and shared release selection. Requires Python 3.10+."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys

MANIFEST = Path(__file__).resolve().parents[1] / "metadata" / "manifest.json"
BLOCK = 1024 * 1024


def cli(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--format", choices=["parquet", "native", "both"], default="parquet"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data"),
        help="Parent of parquet/ and native/",
    )
    dates = parser.add_mutually_exclusive_group()
    dates.add_argument("--year", help="Select one Parquet year (YYYY)")
    dates.add_argument("--month", help="Select one Parquet month (YYYY-MM)")
    return parser


def select(args, manifest):
    if (args.year or args.month) and args.format != "parquet":
        raise ValueError(
            "Date filters require --format parquet. Native snapshots need the full index and data."
        )
    if args.year is not None and not re.fullmatch(r"[0-9]{4}", args.year):
        raise ValueError("Use YYYY for --year.")
    if args.month is not None and not re.fullmatch(
        r"[0-9]{4}-(0[1-9]|1[0-2])", args.month
    ):
        raise ValueError("Use YYYY-MM for --month.")
    chosen = []
    names, paths = set(), set()
    for asset in manifest["assets"]:
        name, key, kind = asset["name"], asset["path"], asset["format"]
        path = PurePosixPath(key)
        if (
            kind not in ("parquet", "native")
            or len(path.parts) < 2
            or path.parts[0] != kind
            or path.as_posix() != key
            or ".." in path.parts
            or "\\" in key
            or ":" in key
            or name in ("", ".", "..")
            or "/" in name
            or "\\" in name
            or name in names
            or key in paths
            or type(asset["bytes"]) is not int
            or asset["bytes"] <= 0
            or not re.fullmatch("[a-f0-9]{64}", asset["sha256"])
        ):
            raise ValueError(f"Invalid or duplicate manifest entry {key!r}.")
        names.add(name)
        paths.add(key)
        if args.format not in ("both", kind):
            continue
        if args.year and not path.name.startswith(args.year + "-"):
            continue
        if args.month and path.name != args.month + ".parquet":
            continue
        chosen.append(asset)
    if not chosen:
        raise ValueError(
            "The release has no matching assets. Check the date or format."
        )
    return chosen


def destination(root, asset):
    root = root.resolve()
    path = root / asset["path"]
    if not path.parent.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError(f"Unsafe target for {asset['path']}.")
    return path


def matches(path, asset):
    if not path.is_file() or path.stat().st_size != asset["bytes"]:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(BLOCK):
            digest.update(block)
    return digest.hexdigest() == asset["sha256"]


def main():
    args = cli(
        "Verify downloaded HRRR files against the bundled release manifest."
    ).parse_args()
    try:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assets = select(args, manifest)
        bad = 0
        for asset in assets:
            path = destination(args.output, asset)
            if not matches(path, asset):
                bad += 1
                reason = "Size or SHA-256 mismatch" if path.exists() else "Missing"
                print(f"{reason}  {path}", file=sys.stderr)
        print(
            f"Verified {len(assets) - bad}/{len(assets)} files for {manifest['tag']}."
        )
        return int(bad != 0)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Verification failed. {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
