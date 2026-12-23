"""Find past HRRR forecast analogs for a point in a downloaded forecast."""

import argparse
from datetime import datetime, timedelta, timezone
import math

from load_data import open_archive


# Relative weights on squared standardized differences. Experimental.
BALANCED = dict(
    cape=8,
    cin=4,
    dew=8,
    shear6=15,
    srh1=14,
    srh3=9,
    temp=3,
    pwat=4,
    li=3,
    shear1=10,
    cape90=8,
    cin90=6,
    cape180=5,
    cin180=3,
)


def find_neighbors(db, lat, lon, valid_time=None, k=8, profile="equal"):
    """Return a target and a list of earlier analogs. Query timestamps are UTC."""
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 1 <= k <= 100):
        raise ValueError("Check the coordinates and select k between 1 and 100.")
    if profile not in ("equal", "balanced"):
        raise ValueError("Choose equal or balanced.")
    if valid_time is None:
        valid_time = db.execute(
            "SELECT max(valid_time) FROM archive WHERE baseline"
        ).fetchone()[0]
    elif valid_time.tzinfo is None:
        raise ValueError("Include a time zone, e.g. 2023-03-31T21:00Z.")
    if valid_time is None:
        raise ValueError("No systematic forecast in these files.")
    valid_time = valid_time.astimezone(timezone.utc)
    # Sort by the haversine term, which increases with great-circle distance.
    cols = ", ".join(BALANCED)
    cursor = db.execute(
        f"""
        SELECT valid_time, init_time, point_id, latitude, longitude, state, {cols}
        FROM archive WHERE valid_time = ?
        ORDER BY sin(radians(latitude::DOUBLE - ?) / 2)^2
               + cos(radians(latitude::DOUBLE)) * cos(radians(?))
                 * sin(radians(longitude::DOUBLE - ?) / 2)^2,
                 point_id LIMIT 1
    """,
        [valid_time, lat, lat, lon],
    )
    row = cursor.fetchone()
    if not row:
        raise ValueError(f"Requested forecast is absent at {valid_time}.")
    target = dict(zip([c[0] for c in cursor.description], row))
    keys = [c for c in BALANCED if target[c] is not None and math.isfinite(target[c])]
    if not keys:
        raise ValueError("Target has no comparable ingredients.")

    # Exclude the whole target day and require at least 24 h separation.
    # Keep unknown outcomes. Ranking and scaling depend only on the ingredients.
    cutoff = valid_time - timedelta(hours=24)
    complete = " AND ".join(f"isfinite({c})" for c in keys)
    where = f"baseline AND valid_time <= ? AND {complete}"
    aggregates = ", ".join(f"stddev_pop({c}::DOUBLE)" for c in keys)
    scales = db.execute(
        f"SELECT {aggregates} FROM archive WHERE {where}", [cutoff]
    ).fetchone()
    usable = {c: sd for c, sd in zip(keys, scales) if sd and sd > 0}
    if not usable:
        raise ValueError("Download earlier data or choose a later target.")
    weights = {c: BALANCED[c] if profile == "balanced" else 1 for c in usable}
    factor = len(usable) / sum(weights.values())
    params = []
    terms = []
    for c, sd in usable.items():
        terms.append(f"((({c}::DOUBLE - ?) / ?) ^ 2) * ?")
        params.extend([target[c], sd, weights[c] * factor])
    cursor = db.execute(
        f"""
        SELECT valid_time, point_id, state, latitude, longitude, outcome,
               sqrt({" + ".join(terms)}) AS distance
        FROM archive WHERE {where}
        ORDER BY distance, valid_time, point_id LIMIT ?
    """,
        [*params, cutoff, k],
    )
    neighbors = [
        dict(zip([c[0] for c in cursor.description], r)) for r in cursor.fetchall()
    ]
    exact = sum(r["distance"] == 0 for r in neighbors)
    for r in neighbors:
        r["weight"] = float(r["distance"] == 0) if exact else 1 / r["distance"]
    total = sum(r["weight"] for r in neighbors)
    for r in neighbors:
        r["weight"] /= total
    return target, neighbors


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default="data/parquet")
    parser.add_argument("--lat", type=float, default=35.0)
    parser.add_argument("--lon", type=float, default=-91.25)
    parser.add_argument(
        "--valid", type=parse_time, help="UTC timestamp, e.g. 2023-03-31T21:00Z"
    )
    parser.add_argument("--profile", choices=("equal", "balanced"), default="equal")
    parser.add_argument("-k", type=int, default=8)
    args = parser.parse_args()
    try:
        with open_archive(args.path) as db:
            target, neighbors = find_neighbors(
                db, args.lat, args.lon, args.valid, args.k, args.profile
            )
    except ValueError as exc:
        parser.error(str(exc))
    print(
        f"Target {target['valid_time']:%Y-%m-%d %H:%MZ}  {target['state']}  "
        f"{target['latitude']:.3f}, {target['longitude']:.3f}  ({args.profile})"
    )
    print("Valid UTC          Point   Latitude Longitude  Distance  Weight  Outcome")
    for r in neighbors:
        print(
            f"{r['valid_time']:%Y-%m-%d %H:%MZ}  {r['point_id']:5d}   "
            f"{r['latitude']:7.3f}  {r['longitude']:8.3f}  {r['distance']:8.3f}  "
            f"{r['weight']:6.1%}  {r['outcome']}"
        )
    print(
        "Neighbor weights measure relative influence. Nearby points may share reports."
    )


if __name__ == "__main__":
    main()
