# Station coordinate sources

`station_coordinates.json` contains **1,175 actual station locations in 44 US
states**, matched to the assessment CSV's 6,626 unique US OPIS station IDs. The
remaining 5,451 US stations have no checked-in coordinates. They remain in the
price database and are excluded from route matching until accurate coordinates
are supplied. No station uses a city-centre placeholder.

Coverage by OSM brand: Love's 536, Pilot 378, Flying J 168, TA 57, Petro 36.
The CSV's historical prices remain the source of all prices; OSM supplies only
location and identity information. The coordinate snapshot does not establish
current opening status, current prices, or truck-specific road accessibility.

## Provenance and licence

- Source: **© OpenStreetMap contributors**.
- Licence: [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).
- Attribution and licence explanation: <https://www.openstreetmap.org/copyright>.
- `osm_truckstops.json` retains the 1,175 source OSM objects used in the lookup,
  including original tags and node coordinates or way/relation centres. The
  retained extract and derived coordinate lookup are available under ODbL 1.0.
- `station_coordinate_provenance.json` records the OPIS ID, CSV identity,
  matching method, OSM object ID, name, brand, reference, and permanent OSM URL
  for each location.
- Source database timestamps: **2026-12-06T21:21:20Z** and
  **2026-12-07T08:38:13Z**. Retrieved December 7, 2026.

The checked-in snapshot contains only retained source objects, not the complete
national query results. Keep the licence notice and attribution with redistributed
coordinate files. Display OpenStreetMap attribution on the route map.

## Conservative matching rules

The builder normalizes a small explicit set of brand aliases. It never performs
fuzzy text matching or uses a station's OPIS ID as its chain store number.

1. **Exact brand and chain store number: 1,117 stations.** A CSV `#number` must
   match a numeric OSM store reference, a numbered business name, or a supported
   chain locator URL. A road's highway reference is never treated as a store
   identifier. State tags must agree when present. Love's, Pilot, Flying J, TA,
   and Petro use chain-wide store identifiers; for other supported brands,
   an absent OSM state requires an exact city match.
2. **Unique brand, city and state: 58 stations.** Both sources must have an exact
   normalized city and state, one unique CSV physical station, and OSM features
   within 0.25 miles of each other. Conflicting known store numbers prevent a
   match. This is a documented identity inference rather than a numbered-ID match.
3. Multiple OSM representations of one property can match one station. Conflicting
   numbered locations more than one mile apart are rejected. The selected
   feature prefers HGV diesel/fuel facilities and the main travel-stop property.
   A way/relation centre is the centre of an actual mapped station property,
   rather than the centre of its municipality.
4. Canadian rows are omitted. Ambiguous or unmatched stations remain unlocated.

OSM is community-maintained data. Source IDs and matching methods make the
associations reviewable; the lookup is not a claim of independently surveyed
entrance coordinates. Fuel stop detours still require route-provider validation.

## Reproduce without network access

From the repository root:

```bash
.venv/bin/python scripts/build_osm_coordinates.py \
  --source data/osm_truckstops.json \
  --output /tmp/station_coordinates.json \
  --provenance-output /tmp/station_coordinate_provenance.json \
  --snapshot-output /tmp/osm_truckstops.json
```

The checked-in snapshot reproduces the coordinate lookup exactly. The standard
library builder makes no external requests unless `--download` is passed.

## Refresh the public source explicitly

```bash
.venv/bin/python scripts/build_osm_coordinates.py --download
```

The script makes two offline preprocessing queries, using a unique application
User-Agent. Public Overpass servers are best effort; refresh may fail or produce
different coverage as OSM changes. It is never called during a route request.

Endpoints used for the initial snapshot:

- <https://overpass-api.de/api/interpreter> (fuel features)
- <https://ovp.dresel.systems/api-na/interpreter> (North America travel-stop sites)
- [OSM's public instance listing](https://wiki.openstreetmap.org/wiki/Overpass_API#Public_Overpass_API_instances)

The refresh command currently uses the North America endpoint for both queries.
Queries are supplied in the URL-encoded `data` parameter:

```overpass
[out:json][timeout:90];
nwr["amenity"="fuel"]
  ["brand"~"Pilot|Flying J|Love|TravelCenters|Petro",i]
  (24,-125,50,-66);
out center tags;
```

```overpass
[out:json][timeout:110];
nwr["brand"~"^Pilot$|^Flying J$|^Love.?s$|^TA$|^Petro$|TravelCenters",i]
  (24,-125,50,-66);
out center tags;
```

The second query intentionally includes main travel-stop sites and convenience
stores: those often contain the chain store IDs missing from individual pump
features. The builder only considers fuel facilities, branded convenience stores,
and highway service sites.
