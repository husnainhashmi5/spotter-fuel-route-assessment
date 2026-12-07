# Offline US city endpoints

`us_cities.json` is a compact US-only extract from the official
[GeoNames cities500 dataset](https://download.geonames.org/export/dump/cities500.zip),
source archive dated **December 7, 2026**, retrieved the same day. It contains
21,024 populated-place records in the 50 US states and Washington, DC. Each row
retains its GeoNames ID, primary city name, state, latitude and longitude. The
source archive's SHA-256 is recorded in the JSON metadata.

**Attribution: GeoNames, licensed under
[Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/).**
The extract filters the country, state and populated-place feature codes and
removes unused source fields. [GeoNames' official data readme](https://download.geonames.org/export/dump/readme.txt)
documents the licence and WGS84 coordinate fields. The source includes cities
with population over 500 and administrative seats. The extract retains feature
codes PPL, PPLA, PPLA2, PPLA3, PPLA4 and PPLC; neighborhoods, historical places,
abandoned places and territories are excluded.

`routing.locations.resolve_us_city` resolves only an exact `city, XX` query,
where XX is a two-letter US state or DC code. It normalizes accents, whitespace
and case while retaining punctuation. If different GeoNames records share a
normalized name and state, the resolver returns `None`; it does not choose the
most populous record. Addresses, misspellings, province codes, full state names
and unsupported city names return `None`. The caller can then use its existing
geocoder. A cached in-memory index avoids repeated file reads, and runtime
lookup uses neither Django nor network requests.

These are **representative city endpoint coordinates**. They identify the place
a user names, and are suitable for routing between cities. They must never be
used as fuel-station coordinates. Fuel-station positions remain independently
sourced actual OSM station features in `station_coordinates.json`.

Rebuild after explicitly downloading the official source archive:

```bash
curl --fail --location \
  https://download.geonames.org/export/dump/cities500.zip \
  --output /tmp/cities500.zip
.venv/bin/python -m scripts.build_us_cities /tmp/cities500.zip
```

The builder reads the downloaded ZIP locally; source refresh never runs during
an API request. GeoNames supplies data as-is without guaranteeing completeness,
accuracy or timeliness. [About GeoNames](https://www.geonames.org/about.html).
