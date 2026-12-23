"""Indexed NOAA surface GRIB2 ingredients for the 18 km sampled environment archive.

Each archive sample is one native 3 km HRRR point. The first sampled index
is 3, then every sixth grid cell. Bulk wind differences follow NOAA UPP CALHEL.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from functools import lru_cache
import json
from threading import Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import eccodes as ec
import numpy as np
from pyproj import Proj
from .topology import HISTORY, _lines

BASE = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com"
FORMAT = "%Y-%m-%dT%H:00Z"
STRIDE = 6
_GRID_LOCK = Lock()
FEATURES = (
    ("cape", "Surface CAPE", "J/kg"),
    ("cin", "Surface |CIN|", "J/kg"),
    ("dew", "2 m dew point", "°F"),
    ("shear6", "0–6 km shear", "kt"),
    ("srh1", "0–1 km SRH", "m²/s²"),
    ("srh3", "0–3 km SRH", "m²/s²"),
    ("temp", "2 m temperature", "°F"),
    ("pwat", "Precipitable water", "mm"),
    ("li", "500–1000 hPa lifted index", "K"),
    ("shear1", "0–1 km shear", "kt"),
    ("cape90", "90 hPa layer CAPE", "J/kg"),
    ("cin90", "90 hPa layer |CIN|", "J/kg"),
    ("cape180", "180 hPa layer CAPE", "J/kg"),
    ("cin180", "180 hPa layer |CIN|", "J/kg"),
)
FIELDS = {
    "cape": ("CAPE", "surface"),
    "cin": ("CIN", "surface"),
    "dew": ("DPT", "2 m above ground"),
    "srh1": ("HLCY", "1000-0 m above ground"),
    "srh3": ("HLCY", "3000-0 m above ground"),
    "u6": ("VUCSH", "0-6000 m above ground"),
    "v6": ("VVCSH", "0-6000 m above ground"),
    "temp": ("TMP", "2 m above ground"),
    "pwat": ("PWAT", "entire atmosphere"),
    "li": ("LFTX", "500-1000 mb"),
    "u1": ("VUCSH", "0-1000 m above ground"),
    "v1": ("VVCSH", "0-1000 m above ground"),
    "cape90": ("CAPE", "90-0 mb above ground"),
    "cin90": ("CIN", "90-0 mb above ground"),
    "cape180": ("CAPE", "180-0 mb above ground"),
    "cin180": ("CIN", "180-0 mb above ground"),
}


def _sections(index, stamp, lead):
    rows = [line.split(":") for line in index.splitlines()]
    names = {v: k for k, v in FIELDS.items()}
    found = {}
    for a, b in zip(rows, rows[1:]):
        if len(a) < 6 or a[2] != "d=" + stamp or a[5] != f"{lead} hour fcst":
            continue
        k = names.get((a[3], a[4].split(" (")[0]))
        if k is None:
            continue
        if k in found:
            raise ValueError("Ambiguous field " + k)
        start, end = int(a[1]), int(b[1])
        if not 0 <= start < end <= 1024**3 or end - start > 8 * 1024**2:
            raise ValueError("Invalid forecast message bounds.")
        found[k] = (start, end)
    if set(found) != set(FIELDS):
        raise ValueError(
            "Unavailable model fields: " + ", ".join(sorted(set(FIELDS) - set(found)))
        )
    blocks = []
    for k, (start, end) in sorted(found.items(), key=lambda item: item[1]):
        if (
            blocks
            and blocks[-1][-1][2] == start
            and end - blocks[-1][0][1] <= 12 * 1024**2
        ):
            blocks[-1].append((k, start, end))
        else:
            blocks.append([(k, start, end)])
    return blocks


def _range(url, block):
    start, end = block[0][1], block[-1][2]
    req = Request(url, headers={"Range": f"bytes={start}-{end - 1}"})
    with urlopen(req, timeout=35) as response:
        if response.status != 206 or not response.headers.get(
            "Content-Range", ""
        ).startswith(f"bytes {start}-{end - 1}/"):
            raise ValueError("NOAA did not return requested range.")
        data = response.read(end - start + 1)
        if len(data) != end - start:
            raise ValueError("Incomplete NOAA response.")
    return data


def states(lon, lat):
    from matplotlib.path import Path as Polygon

    data = json.loads((HISTORY / "states-10m.json").read_text())
    arcs = _lines()
    points = np.column_stack((lon, lat))
    labels = np.full(len(lat), "", dtype="<U22")
    for state in data["objects"]["states"]["geometries"]:
        polygons = state["arcs"] if state["type"] == "MultiPolygon" else [state["arcs"]]
        for polygon in polygons:
            mask = np.ones(len(lat), dtype=bool)
            for i, ring in enumerate(polygon):
                coords = []
                for a in ring:
                    coords.extend(arcs[a] if a >= 0 else arcs[~a][::-1])
                inside = Polygon(coords).contains_points(points)
                mask &= ~inside if i else inside
            labels[mask] = state["properties"]["name"]
    return labels


def grid(spec):
    nx, ny, radius, lat1, lat2, lov, lad, lon0, lat0, dx, dy = spec
    proj = Proj(proj="lcc", R=radius, lat_1=lat1, lat_2=lat2, lon_0=lov, lat_0=lad)
    x0, y0 = proj(lon0, lat0)
    jj, ii = np.mgrid[STRIDE // 2 : ny : STRIDE, STRIDE // 2 : nx : STRIDE]
    jj, ii = jj.ravel(), ii.ravel()
    lon, lat = proj(x0 + dx * ii, y0 + dy * jj, inverse=True)
    state = states(lon, lat)
    keep = state != ""
    return (jj * nx + ii)[keep], dict(
        lat=np.round(lat[keep], 5), lon=np.round(lon[keep], 5), state=state[keep]
    )


ORIGIN = (237.280472, 21.138123)
LEGACY_ORIGIN = (237.28, 21.138)


def normalize_grid(spec):
    # The first HRRR archive format rounds the first grid point to 0.001 deg.
    # This offset is ~51 m, far below half a 3 km cell. Retain the same indices.
    if spec[7:9] == LEGACY_ORIGIN:
        spec = spec[:7] + ORIGIN + spec[9:]
    expected = (1799, 1059, 6371229, 38.5, 38.5, 262.5, 38.5, *ORIGIN, 3000, 3000)
    if spec != expected:
        raise ValueError("Unexpected native HRRR grid")
    return spec


@lru_cache(maxsize=1)
def _lattice():
    ids, geo = grid((1799, 1059, 6371229, 38.5, 38.5, 262.5, 38.5, *ORIGIN, 3000, 3000))
    for a in geo.values():
        a.flags.writeable = False
    return ids, geo


def geometry():
    with _GRID_LOCK:
        return dict(_lattice()[1])


def _inhibition(values, binary_scale, decimal_scale):
    # GRIB stores multiples of this step relative to a field-specific reference.
    # Zero may decode slightly positive when it falls between packed values.
    step = 2.0**binary_scale * 10.0 ** (-decimal_scale)
    if values.max() > step / 2 + 1e-6:
        raise ValueError(
            "Unexpected positive inhibition beyond GRIB rounding precision."
        )
    return np.maximum(0.0, -values)


def _read(init, product):
    dt = datetime.strptime(init, FORMAT)
    stamp = dt.strftime("%Y%m%d%H")
    if init != dt.strftime(FORMAT) or stamp < "2014081118":
        raise ValueError("Invalid initialization or missing early HRRR fields.")
    lead = 3
    url = f"{BASE}/hrrr.{stamp[:8]}/conus/hrrr.t{stamp[8:]}z.{product}f03.grib2"
    with urlopen(url + ".idx", timeout=16) as f:
        idx = f.read(512 * 1024)
    blocks = _sections(idx.decode(), stamp, lead)
    transferred = len(idx)
    geospec = None
    vals = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        for block, data in zip(
            blocks, pool.map(lambda block: _range(url, block), blocks)
        ):
            transferred += len(data)
            offset = block[0][1]
            for k, start, end in block:
                msg = data[start - offset : end - offset]
                if (
                    msg[:4] != b"GRIB"
                    or int.from_bytes(msg[8:16], "big") != len(msg)
                    or msg[-4:] != b"7777"
                ):
                    raise ValueError("Invalid GRIB2 envelope")
                gid = ec.codes_new_from_message(msg)
                try:

                    def read(key):
                        return ec.codes_get(gid, key)

                    if (
                        read("dataDate") * 100 + read("dataTime") // 100 != int(stamp)
                        or read("endStep") != lead
                        or read("stepType") != "instant"
                        or read("gridType") != "lambert"
                        or read("scanningMode") != 64
                    ):
                        raise ValueError("Unexpected forecast metadata.")
                    spec = tuple(
                        map(
                            read,
                            (
                                "Nx",
                                "Ny",
                                "radius",
                                "Latin1InDegrees",
                                "Latin2InDegrees",
                                "LoVInDegrees",
                                "LaDInDegrees",
                                "longitudeOfFirstGridPointInDegrees",
                                "latitudeOfFirstGridPointInDegrees",
                                "DxInMetres",
                                "DyInMetres",
                            ),
                        )
                    )
                    spec = normalize_grid(spec)
                    if geospec is None:
                        geospec = spec
                        with _GRID_LOCK:
                            ids, _ = _lattice()
                    elif geospec != spec:
                        raise ValueError("Forecast grid changed between fields.")
                    v = ec.codes_get_values(gid)[ids]
                    if read("bitmapPresent"):
                        v[v == read("missingValue")] = np.nan
                    if not np.isfinite(v).all() or np.abs(v).max() > 1e5:
                        raise ValueError(f"Invalid {k} data.")
                    if k.startswith("cin"):
                        v = _inhibition(
                            v, read("binaryScaleFactor"), read("decimalScaleFactor")
                        )
                    vals[k] = v
                finally:
                    ec.codes_release(gid)
    for layer in ("6", "1"):
        if "u" + layer in vals:
            u, v = vals.pop("u" + layer), vals.pop("v" + layer)
            if max(np.abs(u).max(), np.abs(v).max()) > 160:
                raise ValueError("Unexpected wind shear.")
            vals["shear" + layer] = np.hypot(u, v) * 3600 / 1852
    for key in vals:
        if key in ("dew", "temp"):
            vals[key] = (vals[key] - 273.15) * 1.8 + 32
    return {
        k: np.round(vals[k], 1).astype(np.float32) for k, *_ in FEATURES if k in vals
    }, transferred


def fetch(init):
    """Return HRRR F03 geometry, sampled feature vectors and successful payload bytes."""
    # Same run, lead, levels and validation. Never borrow a nearby hour.
    for product in ("wrfsfc", "wrfprs", "wrfnat"):
        try:
            data, nbytes = _read(init, product)
        except (ValueError, HTTPError) as exc:
            if product == "wrfnat" or (isinstance(exc, HTTPError) and exc.code != 404):
                raise
            continue
        if product != "wrfsfc":
            data["_product"] = product
        return geometry(), data, nbytes
