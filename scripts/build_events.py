"""Build a compact NCEI report index and conservative inland mask for the F03 archive."""

import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
import re
import sys
from urllib.request import urlopen
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "events"
DEST = RAW / "events.zip"
URL = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
HASHES = {
    2013: "4fa4036ed1c7ea9a779d5a5841d18de08596c423920189a9e6173488d1a98260",
    2014: "410b457b1b9628cfd63292848a626482a88714c8bd8c45d56a0469f9de05d078",
    2015: "c4a5a24b8c69ad2b6b867790ce298f5b642a60516c9fce5550a8d2f67cd7bf2e",
    2016: "dfbc09a108a6b25e6bd70439521ad908337c6a93d8f0dd90f19bf9d233e38817",
    2017: "d52889d1a7c2d7ed735b8cd9822ea5799b7de1b16e3c32b2afdc32ecc0e8ff74",
    2018: "a78e6af4c2d1d611668ba91a184ada57bc0bd3198a85e7401ce483069105fca4",
    2019: "35ae6ee519ff19e057ada1f55e42e3e86a7faaeebee3e48390c82a36f639f939",
    2020: "7f154656d057a24e37fb4d67d1825b5ba6357387fa0b8057e0cc9e2335647738",
    2021: "152e89ea4fae613ebe7a572451fc147da4f996d4956118f6d5b9f5044d6b06c8",
    2022: "9dc456141499b46593c2598c05cf95bf4d4c19d24066368aacff61005bb2bdd1",
    2023: "731b7c9e73900a815f0352f65c469903976f1c971614963eb5cd37196d0b47a4",
    2024: "c8cd847ae2e0feaf6966b531e2d221cc0649f76393953ca3ba2d1443ff7a1cfb",
    2025: "dfa4627401446932774886035c4921f339ca74fe69d505bed319751553d739b9",
    2026: "dc9f5ada3c40a567a3035a01617c400135fbc4fa64ed79ab9f00aeff1169a237",
}
TYPES = ("Tornado", "Hail", "Thunderstorm Wind")
WIND = {
    "MG": "measured gust",
    "EG": "estimated gust",
    "MS": "measured sustained",
    "ES": "estimated sustained",
}


def utc(row):
    # NCEI stores local standard times and a signed offset, even in summer.
    local = datetime.strptime(
        row["BEGIN_YEARMONTH"] + row["BEGIN_DAY"].zfill(2) + row["BEGIN_TIME"].zfill(4),
        "%Y%m%d%H%M",
    )
    offset = re.fullmatch(r"[A-Z]+([+-]?\d+)", row["CZ_TIMEZONE"])
    if not offset:
        raise ValueError(row["CZ_TIMEZONE"])
    return local - timedelta(hours=int(offset[1]))


def detail(row):
    if row["EVENT_TYPE"] == "Tornado":
        return row["TOR_F_SCALE"] or "Unrated"
    if not row["MAGNITUDE"]:
        return "Magnitude unavailable"
    if row["EVENT_TYPE"] == "Hail":
        return f"{float(row['MAGNITUDE']):.2f} in"
    desc = WIND.get(row["MAGNITUDE_TYPE"])
    return f"{float(row['MAGNITUDE']):g} kt" + (" · " + desc if desc else "")


def inland_mask():
    """0.05 degree grid using the bundled US Atlas mainland coastline and border."""
    import numpy as np
    from PIL import Image, ImageDraw
    from scipy.spatial import cKDTree

    sys.path.insert(0, str(ROOT))
    from builder.topology import _lines

    lines = _lines()
    topo = json.loads((ROOT / "history/states-10m.json").read_text())
    polygons = topo["objects"]["nation"]["geometries"][0]["arcs"]
    outline = max(polygons, key=lambda p: len(p[0]))[0]
    points = [xy for i in outline for xy in (lines[i] if i >= 0 else lines[~i][::-1])]
    assert (
        points[0] == points[-1]
        and min(x for x, y in points) < -124
        and max(x for x, y in points) > -67
    )
    mask = Image.new("L", (1221, 561))
    ImageDraw.Draw(mask).polygon(
        [((x + 126) * 20, (y - 23) * 20) for x, y in points], fill=1
    )
    # Sample each coastline segment every <= 2 km. 5 km buffer covers up to
    # 3.94 km to a rounded cell center and 1 km to the nearest boundary sample.
    boundary = []
    for (x, y), (xx, yy) in zip(points, points[1:]):
        n = 1 + int(56 * ((x - xx) ** 2 + (y - yy) ** 2) ** 0.5)
        boundary.extend((x + (xx - x) * i / n, y + (yy - y) * i / n) for i in range(n))

    def xyz(lon, lat):
        x, y = np.radians(lon), np.radians(lat)
        return 6371.0088 * np.column_stack(
            [np.cos(x) * np.cos(y), np.sin(x) * np.cos(y), np.sin(y)]
        )

    tree = cKDTree(xyz(*zip(*boundary)))
    iy, ix = np.nonzero(mask)
    d, _ = tree.query(xyz(ix / 20 - 126, iy / 20 + 23), distance_upper_bound=45)
    m = np.zeros((561, 1221), dtype="uint8")
    m[iy, ix] = d >= 45
    return m.tobytes()


def rows():
    for year, digest in HASHES.items():
        revision = "20260323" if year <= 2015 else "20261119"
        file = RAW / f"StormEvents_details-ftp_v1.0_d{year}_c{revision}.csv.gz"
        if not file.exists():
            with urlopen(URL + file.name, timeout=120) as response:
                file.write_bytes(response.read())
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Unexpected contents in " + str(file))
        with gzip.open(file, "rt", encoding="latin1", newline="") as f:
            for row in csv.DictReader(f):
                if row["EVENT_TYPE"] in TYPES:
                    yield row


def build():
    RAW.mkdir(parents=True, exist_ok=True)
    DEST.parent.mkdir(parents=True, exist_ok=True)
    days = defaultdict(list)
    ids = set()
    counts = Counter()
    missing = 0
    for row in rows():
        start = utc(row)
        if not datetime(2014, 1, 1) <= start < datetime(2026, 1, 2):
            continue
        key = int(row["EVENT_ID"])
        if key in ids:
            raise ValueError("Duplicate event ID")
        ids.add(key)
        lat = float(row["BEGIN_LAT"] or 0)
        lon = float(row["BEGIN_LON"] or 0)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and lat and lon):
            lat = lon = None
            missing += 1
        location = (
            (row["BEGIN_LOCATION"] or row["CZ_NAME"]).title()
            + ", "
            + row["STATE"].title()
        )
        counts[row["EVENT_TYPE"]] += 1
        days[start.date()].append(
            [
                start.hour * 60 + start.minute,
                key,
                TYPES.index(row["EVENT_TYPE"]),
                lat,
                lon,
                location,
                detail(row),
            ]
        )
    print(counts, len(ids), "missing", missing)
    with ZipFile(DEST.with_suffix(".tmp"), "w") as db:
        db.writestr(ZipInfo("inland"), inland_mask(), compress_type=ZIP_DEFLATED)
        day = datetime(2014, 1, 1).date()
        while day <= datetime(2026, 1, 1).date():
            db.writestr(
                ZipInfo(day.isoformat()),
                json.dumps(sorted(days[day]), separators=(",", ":")),
                compress_type=ZIP_DEFLATED,
            )
            day += timedelta(days=1)
    DEST.with_suffix(".tmp").replace(DEST)


if __name__ == "__main__":
    build()
