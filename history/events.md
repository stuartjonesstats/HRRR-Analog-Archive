# NOAA Storm Events outcome data

This archive uses [NOAA NCEI Storm Events](https://www.ncei.noaa.gov/stormevents/) [annual details tables](https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/) released 2026-03-23 for 2013–2015 and 2026-11-19 for 2016–2026. The [bulk format documentation](https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/Storm-Data-Bulk-csv-Format.pdf) describes event fields and units. The bundled archive is an independently processed subset.

The searchable valid times span 2014 through 2025 UTC. There are 333,872 event rows beginning during these UTC years. These comprise 209,153 thunderstorm wind, 107,091 hail and 17,628 tornado rows. The archive also stores one January 1, 2026 row to handle windows crossing midnight on the last day. Wind speeds are in knots, hail diameters in inches and tornado ratings follow the source. All magnitudes count. These include smaller hail and estimated wind gusts.

Each match requires the recorded start point within 40 km by great-circle distance and the start time at or after the historical HRRR valid hour but before three hours later. The fixed offset encoded in CZ_TIMEZONE converts local standard time to UTC. Event ID identifies an NCEI row. An event spanning several counties may yield several segments. Counts describe rows, not independent storms.

A missing report does not prove storm failure. Storms may go unreported. Tracks can enter the search radius after starting elsewhere. Marine entries and other hazards are excluded. Nineteen eligible records lack start coordinates. Any time window overlapping one of those rows is ineligible for a negative match anywhere. Missing archive dates and read failures are also unknown.

Only inland points can be labeled no report. A conservative coverage mask uses the largest contiguous US land polygon from the bundled [US Atlas 1:10m state topology](https://github.com/topojson/us-atlas). Its 0.05° grid requires at least 45 km from the sampled national boundary and coastline, allowing for rounding and boundary point spacing. This is an approximate edge screen, not an assessment of reporting quality. Positive records remain eligible near boundaries, so coastal results have an additional sampling bias.

The [optional event reconstruction](../docs/rebuilding.md) verifies SHA-256 checksums of pinned source files and uses adjacent local years as boundary guards. If NCEI has replaced a source file, use the bundled report index.
