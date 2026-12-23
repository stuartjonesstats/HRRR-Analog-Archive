# How the archive was built

A row describes an environmental forecast at a sampled grid point, paired with a later report label. The unique key is `(valid_time, point_id)`. Start with the [data dictionary](data_dictionary.md) for units or [examples](../examples/README.md) for a query you can run locally.

## Forecast selection

The [December 2026 snapshot](../metadata/snapshot.json) begins at 21 UTC on August 11, 2014 and ends at 03 UTC on December 23, 2026. Both end dates are partial. Every forecast is a three-hour lead, also called F03. For example, a forecast valid at 03 UTC uses the 00 UTC initialization. This choice keeps lead time consistent across model runs. Treat forecasts before the [operational launch of HRRR](https://rapidrefresh.noaa.gov/hrrr/) on September 30, 2014 as experimental. The model and its input observations changed during the archive period.

| Selection | Parquet predicate | Forecast hours |
|---|---|---:|
| Regular schedule at 03, 09, 15 and 21 UTC | `baseline` | 18,047 |
| Hourly on 65 selected UTC dates | `event_day` | 1,560 |
| Hours on both schedules | `baseline AND event_day` | 260 |
| Additional event hours | `event_day AND NOT baseline` | 1,300 |
| Union, counting overlaps once | All rows | 19,347 |

The regular schedule gives each available slot the same sampling cadence. Use it for comparisons across the archive. The [event-day list](../history/event_days.json) includes the two busiest UTC dates per year and hazard by count of event starts, plus four case studies. The selection counts geolocated tornado, hail and thunderstorm wind starts from August 12, 2014 through December 31, 2025 in the box 24–50° N and 126–66° W. Earlier dates break ties. Overlapping selections count once. See the [selection script](../scripts/check_event_days.py).

**Avoid using the event flag as a predictor.** Report counts helped choose those dates. Restricting an evaluation to them or including all their extra hours can bias the result toward active weather.

## Model data and spatial sample

The source is the [NOAA HRRR archive](https://registry.opendata.aws/noaa-hrrr-pds/). The builder uses the GRIB2 index to request byte ranges for instantaneous fields. It checks the initialization, lead, field level and grid. The surface product is preferred. When necessary, pressure-level or native products can supply the same required diagnostics at the same initialization and lead. The [19 verified gaps](../history/source_gaps.json) have no rows. No other lead or adjacent forecast substitutes for a missing hour.

The CONUS grid is a 1,799 × 1,059 Lambert conformal grid with nominal 3 km spacing. Starting at zero-based index 3 on both axes, the builder keeps every sixth native grid point and retains centers inside the bundled [US Atlas](https://github.com/topojson/us-atlas) state polygons. This gives **24,317 points per forecast** at approximately 18 km projected spacing, for **470,460,999 point-hours**. Each point is a single native sample. No spatial averaging or interpolation is applied. Early files use a less precise grid origin. The builder recognizes that origin and uses common point indices and coordinates across the entire archive.

These samples can miss individual cells, coastlines and sharp gradients. A state label is a polygon assignment. Precise land cover or distance to a town requires separate geographic data.

## Report labels

The [NOAA NCEI Storm Events subset](../history/events.md) supplies tornado, hail and thunderstorm wind report start times and locations. All recorded magnitudes qualify. The label covers the three hours **starting at** forecast valid time, within 40 km of the sampled point by great-circle distance. A forecast valid at 21 UTC therefore uses starts from 21 UTC up to but excluding 00 UTC the following day.

1. For 2014–2025, any qualifying start with coordinates gives `reported`. This is a combined indicator across all three hazards.
2. Without a matching start, the point needs both inland coverage and a usable reporting window for `no_report`. A missing report location anywhere in the window prevents assigning a negative label. The inland mask screens points near the national boundary and coast.
3. Other cases receive `unknown`. This includes **every forecast valid in 2026**.

Coastal areas can have positive labels without comparable negative coverage. Removing unknowns from a denominator does not eliminate this bias. Reports can be missed, duplicate a storm across administrative boundaries or describe an event that starts outside the window. A single report often labels multiple points. Neither point counts nor report counts measure the number of independent storms.

## Example similarity search

[historical_knn.py](../examples/historical_knn.py) queries a single target point and ranks complete baseline rows at least 24 hours older. The time restriction keeps future forecasts and nearby time steps out of the candidate pool. It can still admit parts of the same long-lived weather system. The example uses the files you load, so adding years can change the scaling and the matches.

For each comparable ingredient, estimate its population standard deviation on those candidates. Omit constant ingredients. With *m* retained ingredients, divide each squared difference by the corresponding variance, multiply by its relative weight scaled so the *m* weights sum to *m*, then add the terms and take the square root.

The default profile gives all ingredients equal influence per standardized unit. The optional balanced profile assigns 52% to thermodynamic features and 48% to shear and helicity with all 14 fields present. This is an experimental choice with no demonstrated improvement in predictive skill. Correlation among the three CAPE fields, the three CIN fields and other diagnostics can emphasize shared information.

Only environmental measurements enter the distance. Report labels, including unknowns, are available for inspection after selection. Ties break by valid time and then point ID. The nearest eight rows share inverse-distance weights by default. If one or more selected rows match exactly, they divide all weight equally. The weights measure influence in this sample. They do not estimate the probability of a storm.

For verification, hold out entire episodes or contiguous time periods. Fit preprocessing on the training partition, account for incomplete outcome coverage, and compare with a baseline that uses the same geography and season. This archive alone provides no calibration or independent assessment of forecast skill.
