# Data dictionary

Each monthly file covers **valid times** in that UTC month. Match rows across files by `point_id` for a time series. Match on both `valid_time` and `point_id` for a unique row. Sort explicitly by time before computing changes. The [methodology](methodology.md) explains oversampling and outcome coverage.

## Parquet identifiers and flags

Times are UTC timestamps at microsecond resolution. Point IDs use signed 32-bit integers, coordinates use 64-bit floats, and sampling flags are booleans. State names and outcomes are strings.

| Column | Meaning |
|---|---|
| `valid_time` | UTC time when the forecast applies. The outcome window begins here. |
| `init_time` | UTC initialization, exactly three hours before `valid_time`. |
| `point_id` | Stable zero-based index into the 24,317 sampled points, from 0 through 24,316. |
| `latitude` | Geographic latitude in decimal degrees, positive north. |
| `longitude` | Geographic longitude in decimal degrees, negative west. |
| `state` | Full name from the state polygon covering the point. |
| `baseline` | True for the regular six-hourly schedule, including slots on event days. |
| `event_day` | True for all hours on the 65 dates selected for hourly sampling. |
| `outcome` | One of `reported`, `no_report` or `unknown`. See below. |

## Environmental measurements

All columns in this table are 32-bit floating-point values in the indicated units. AGL means above ground level. Layer depths in hPa refer to pressure depth above the surface. The numbers in `cape90` and `cape180` identify different layer diagnostics, not percentiles.

| Native row | Column | Unit | Definition and source |
|---:|---|---|---|
| 0 | `cape` | J/kg | Surface convective available potential energy (CAPE). |
| 1 | `cin` | J/kg | Surface convective inhibition (CIN), nonnegative magnitude. |
| 2 | `dew` | °F | 2 m dew point, DPT converted from K. |
| 3 | `shear6` | kt | Magnitude of 0–6 km AGL bulk wind difference. |
| 4 | `srh1` | m²/s² | 0–1 km AGL storm-relative helicity (HLCY), signed. |
| 5 | `srh3` | m²/s² | 0–3 km AGL storm-relative helicity (HLCY), signed. |
| 6 | `temp` | °F | 2 m air temperature, TMP converted from K. |
| 7 | `pwat` | mm | Total-column precipitable water (PWAT), water-equivalent depth. |
| 8 | `li` | K | 500–1000 hPa lifted index (LFTX), a signed temperature difference. |
| 9 | `shear1` | kt | Magnitude of 0–1 km AGL bulk wind difference. |
| 10 | `cape90` | J/kg | CAPE, 90–0 hPa layer above ground. |
| 11 | `cin90` | J/kg | CIN magnitude, 90–0 hPa layer above ground. |
| 12 | `cape180` | J/kg | CAPE, 180–0 hPa layer above ground. |
| 13 | `cin180` | J/kg | CIN magnitude, 180–0 hPa layer above ground. |

The three CIN fields store `max(0, -CIN)` after the builder checks for positive offsets beyond half a GRIB packing step. Higher values mean greater inhibition. Both shear values come from the vector magnitude of the VUCSH and VVCSH components, treated as bulk wind differences in m/s and converted to knots. For details on the model diagnostic see [NOAA UPP CALHEL](https://github.com/NOAA-EMC/UPP/blob/develop/sorc/ncep_post.fd/CALHEL.f#L303-L314). Directly subtracting winds at the nominal layer endpoints can yield a different value.

## Outcome

| Native code | Parquet label | Interpretation |
|---:|---|---|
| 0 | `unknown` | Coverage cannot support a label. Includes every 2026 forecast. |
| 1 | `reported` | At least one qualifying report starts within 40 km during the next three hours, including the valid time. |
| 2 | `no_report` | No matching start under the archive's inland and data coverage rules. This cannot establish that storms failed. |

Only tornadoes, hail and thunderstorm wind are included. The label gives neither hazard type nor event severity. The three-hour interval excludes its upper endpoint.

## Native representation

Use `archive.sqlite` to look up a forecast's `utc`, `init`, `baseline`, `event`, `offset` and `size` in the `frames` table. The `event` flag corresponds to `event_day`. Each offset is a byte address in the `YYYY-MM.bin` file named for the valid month. Frames may be appended out of order. Do not infer their dates from position.

A frame contains 729,510 bytes, stored as a 15 × 24,317 row-major array of little-endian signed 16-bit integers. Columns correspond to the `lat`, `lon` and `state` arrays in `geometry.npz`. Rows 0–13 use the order above. Remove missing values coded `-32768` before scaling. CAPE rows 0, 10 and 12 use whole J/kg. Divide the other measurement rows by 10. Row 14 holds the unscaled outcome codes. Packing precision does not imply measurement accuracy.

### Read a native frame

With the native files in `data/native`, run this example from the repository root with NumPy installed. It retrieves a single forecast and decodes the first sampled point. Use the [ingredient metadata](../metadata/ingredients.json) to interpret the printed measurements.

```python
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import numpy as np

root = Path("data/native")
valid = "2023-03-31T21:00Z"
uri = (root / "archive.sqlite").resolve().as_uri() + "?mode=ro"
with closing(sqlite3.connect(uri, uri=True)) as db:
    row = db.execute("SELECT offset FROM frames WHERE utc=?", [valid]).fetchone()
if row is None:
    raise ValueError("This hour is absent.")
with np.load(root / "geometry.npz", allow_pickle=False) as grid:
    n = len(grid["lat"])
    print(grid["lat"][0], grid["lon"][0], grid["state"][0])
frame = np.memmap(root / f"{valid[:7]}.bin", mode="r", dtype="<i2",
                  offset=row[0], shape=(15, n))
fields = json.loads(Path("metadata/ingredients.json").read_text())
for field, value in zip(fields, frame[:-1, 0]):
    print(field["key"], None if value == -32768 else round(int(value) * field["scale"], 1))
print("outcome", ("unknown", "reported", "no_report")[frame[-1, 0]])
```
