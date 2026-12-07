# Route & Refuel

A Django API and map interface for US driving routes with fuel purchases planned around a 50-gallon tank, 10 MPG, and a 500-mile maximum range. The API returns the road route, fuel stops, gallons purchased, cost, and provider-call counts.

## Run locally

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/getting-started/installation/). Django is pinned to 6.1.4; `uv.lock` fixes the dependency resolution.

From the repository root:

```bash
uv sync --frozen
uv run python manage.py migrate
uv run python manage.py import_fuel_prices
uv run python manage.py import_station_coordinates data/station_coordinates.json
uv run python manage.py runserver 127.0.0.1:8000
```

Open [the map](http://127.0.0.1:8000/). Both imports are atomic and idempotent. Reimporting prices preserves coordinates for unchanged locations; a corrected address/city/state clears them until the station is re-enriched. Outbound internet access is needed for uncached road routes, fallback address searches, and browser map tiles; no paid API key is required. Recognized `City, ST` endpoint names resolve locally.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /` | Route form, map, fuel summary, and stops |
| `POST /api/routes/` | Plan a trip from JSON input |
| `GET /api/health/` | Service status and current station-coordinate coverage |
| `GET /api/schema/` | OpenAPI 3.1 request contract |

```bash
curl -sS http://127.0.0.1:8000/api/routes/ \
  -H 'Content-Type: application/json' \
  -d '{"start":"Chicago, IL","finish":"Los Angeles, CA","initial_fuel_gallons":50}'
```

Each endpoint accepts a US address/city string or a coordinate object:

```json
{
  "start": {"latitude": 32.7767, "longitude": -96.7970},
  "finish": {"latitude": 30.2672, "longitude": -97.7431},
  "initial_fuel_gallons": 50
}
```

Exact `City, ST` queries use an offline GeoNames lookup, normalizing accents, whitespace, and case. A unique match supplies a representative city endpoint. Ambiguous, unrecognized, or street-address queries fall back to cached Nominatim; full state names and unsupported formats also use that fallback. Explicit coordinate objects skip endpoint lookup.

`initial_fuel_gallons` is optional, defaults to 50, and accepts 0–50 gallons. Starting fuel is already-owned inventory: its acquisition cost is excluded from `total_fuel_cost_usd`. A short trip can therefore cost $0 in additional fuel while still consuming fuel.

A successful response contains:

- `route`: a GeoJSON Feature with the verified driving geometry.
- `fuel_stops`: station details, road progress, gallons, price, cost, and arrival/departure fuel.
- `summary`: distance, duration, purchased/consumed/remaining fuel, total purchase cost, and stop count. Decimal quantities are JSON strings; counts and coordinates are numbers.
- `route_waypoints`: selected station visits, including any visit that needs no purchase after road verification.
- `metadata`: routing/geocoding call counts, cache hits, range verification, coverage, and assumptions.

Errors use `{"error":{"code":"...","message":"..."}}`: 400 for invalid input, 422 when available stations cannot support a range-safe plan, 502 for provider failures, and 405 for unsupported methods. The JSON calculation endpoint is public and stateless; authentication and CSRF tokens are not required for API clients. The browser form also sends its CSRF token.

Import [the Postman collection](postman/collection.json) and [local environment](postman/environment.json). Run requests in collection order to verify the repeated-request cache assertions.

## How the plan is built

1. Resolve exact city/state endpoints locally, fall back to Nominatim for other address queries if needed, then request the base road route from OSRM.
2. Search local geolocated stations within a three-mile route corridor. A grid index and projection onto route segments estimate progress for candidate selection.
3. Compute minimum-cost purchases for those ordered candidates: buy enough to reach the next cheaper reachable station; otherwise fill only as much as the remaining journey needs, up to capacity.
4. Route through the selected station waypoints and recompute purchases using actual road-leg distances. If road access makes the plan infeasible, try one conservative repair and verify again; otherwise return 422.

The purchase optimizer uses exact `Decimal` arithmetic, sorting in O(n log n), and a monotonic stack plus linear simulation. Its minimum-cost guarantee applies to the stations included in the final selected route. The corridor selection and road route are bounded heuristics; the result is not a global minimum across every road and station.

A short route covered by starting fuel needs one routing request. Longer trips normally use two, with at most three on a repair. Recognized city/state and coordinate trips use zero external geocoding requests, so typical uncached trips need only 1–3 external calls. `metadata.routing_api_calls` counts actual outbound routing requests; cache hits consume none. Fallback address searches can separately add up to two geocoding requests. Leaflet assets and browser map tiles are additional browser traffic and do not count toward routing calls.

## Data and limits

The supplied CSV contains 8,151 rows. Importing the 50 US states and DC retains 6,626 unique US stations, excludes 620 Canadian rows, and combines 905 duplicate US rows. Whitespace is normalized; the first name is retained; the minimum observed quote is selected per OPIS ID. Conflicting locations for an ID are rejected. The file supplies no timestamp, fuel grade, currency, or unit metadata, so US quotes are assumed USD per US gallon and are not represented as current market prices.

The CSV supplies no coordinates and mostly describes highway exits/intersections. Station coordinates are imported separately with provenance; city centroids are not substituted. The bundled coordinate snapshot covers 1,175 of the 6,626 US stations across 44 states. See [coordinate sources and matching limitations](data/COORDINATES.md). Check `/api/health/` for current located/missing counts after imports. Unlocated or unmatched stations are excluded and could offer cheaper or necessary stops; unsupported trips fail explicitly.

Coordinates are accepted as `{ "OPIS_ID": { "latitude": 36.5, "longitude": -95.5, "source": "source reference" } }`, or CSV with `opis_id,latitude,longitude,source`. Imports reject missing provenance, nonfinite values, obvious regional errors, unknown IDs, and sources marked approximate/centroid. These checks do not independently prove station identity or exact access.

The separate offline city dataset contains 21,024 GeoNames populated places in the 50 states and DC. Its representative city coordinates locate named trip endpoints; they are never used to geocode fuel stations. See [city source, exact-match rules, and CC BY 4.0 attribution](data/CITIES.md). Names can be missing or ambiguous, and a city endpoint is not a precise street address.

Explicit coordinate endpoint validation uses a coarse Natural Earth 1:50m US land mask. Coastlines, borders, small islands, and shoreline roads can be misclassified; city/address inputs instead use their source's US identity. Road waypoints are checked against a 200-meter snapping radius, which does not certify a driveway, current opening hours, truck restrictions, traffic, or fuel availability. At most 48 station waypoints are supported per trip. Prices and consumption remain fixed assumptions.

## Providers and configuration

Defaults use the [public OSRM routing service](https://project-osrm.org/docs/v26.4.0/http), a bundled offline city lookup, and [Nominatim](https://operations.osmfoundation.org/policies/nominatim/) for fallback endpoint searches. Public services have no availability guarantee; treat them as assessment/demo dependencies. Nominatim results are cached and requests are spaced at least one second apart. Neither city lookup nor Nominatim is used to geocode the station file.

| Environment variable | Default / use |
| --- | --- |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` |
| `GEOCODER_BASE_URL` | `https://nominatim.openstreetmap.org`; fallback endpoint searches |
| `HTTP_USER_AGENT` | Identifies this assessment; set an application name and contact for deployment |
| `ROUTE_CACHE_SECONDS` | `86400` seconds; file cache in `.route_cache/` |
| `DJANGO_DEBUG` | `1` locally; set `0` for deployment |
| `DJANGO_SECRET_KEY` | Set a private value when debug is disabled |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts, default `localhost,127.0.0.1,testserver` |

The file-lock rate limiter coordinates processes sharing the same host/filesystem. It does not coordinate multiple hosts or isolated container filesystems. For production, use dedicated/self-hosted routing and geocoding, a shared limiter/cache, application rate limits, HTTPS, and a managed database. The map loads Leaflet 1.9.4 and [OpenStreetMap tiles](https://operations.osmfoundation.org/policies/tiles/); OSM attribution and a map-correction link are displayed. The page uses `strict-origin-when-cross-origin` so browser tile requests identify the site without exposing page paths or query strings. Preserve this referrer policy when deploying; suppressing the cross-origin referrer can cause blocked tiles.

## Verify and demonstrate

```bash
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run ruff check .
uv run pytest -q
```

Tests use local fixtures and mocked HTTP responses; they do not require public providers. Coverage includes 42 optimizer cases, including 350 generated routes compared against an independent exhaustive inventory oracle, imports, offline city resolution, geometry, provider failures/cache behavior, the routing-call budget, road verification, and API validation. Live outputs depend on current provider responses and coordinate coverage.

### Live smoke run

One-off local measurements on 2026-12-07 using real providers, the bundled station coordinates, and the offline city lookup. Timing depends on cache state, network, and provider conditions; these measurements do not establish a latency SLA.

| Request | Miles | Fuel stops | Additional fuel cost | Elapsed | Routing calls | Geocoding calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chicago → Los Angeles, coordinates | 2,026.16 | 8 | $512.02 | 2.754 s | 2 | 0 |
| Chicago → Los Angeles, offline city lookup | 2,026.75 | 8 | $512.22 | 3.277 s | 2 | 0 |
| Same city-name request, cached | 2,026.75 | 8 | $512.22 | 0.268 s | 0 | 0 |
| Dallas → Austin, coordinates | 194.62 | 0 | $0.00 | 1.083 s | 1 | 0 |

The cached city request reported two provider-cache hits. The short route finished with 30.537567 gallons from its initial 50. The final city-route response is saved in [the example JSON](examples/chicago-to-los-angeles.json). City and coordinate inputs can resolve to different road endpoints, explaining distance/cost differences.

## Docker

```bash
docker build -t route-refuel .
docker run --rm -p 8000:8000 \
  -e DJANGO_SECRET_KEY='replace-with-a-long-random-secret' \
  -e DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1' \
  -e HTTP_USER_AGENT='RouteRefuel/1.0 (your-contact@example.com)' \
  route-refuel
```

The image installs frozen runtime dependencies, migrates/imports the bundled data at startup, and runs Gunicorn as an unprivileged user. `PORT`, `WEB_CONCURRENCY`, and `GUNICORN_TIMEOUT` default to 8000, 2, and 120. The bundled SQLite database/cache live inside the container and are ephemeral unless storage is arranged; each start safely repeats the imports.

Container build validation remains incomplete: the build environment denied image-registry DNS/network access to `registry-1.docker.io`. The Docker image has not been run here.

OSM-derived data is subject to [OpenStreetMap attribution and ODbL terms](https://www.openstreetmap.org/copyright); see the coordinate provenance file. GeoNames endpoint data is attributed under [CC BY 4.0](data/CITIES.md). The Natural Earth boundary is [public domain](https://www.naturalearthdata.com/about/terms-of-use/). The assessment CSV is provided input, with no redistribution license supplied here.
