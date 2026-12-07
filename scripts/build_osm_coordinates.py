#!/usr/bin/env python3
"""Build a conservative, reproducible OPIS-to-OSM coordinate lookup offline.

Run with --source PATH for each cached Overpass response. --download explicitly
refreshes the two public-source queries; this is never part of a route request.
The output contains locations, never fabricated city-centre coordinates.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ENDPOINT = "https://ovp.dresel.systems/api-na/interpreter"
QUERIES = [
    '[out:json][timeout:90];nwr["amenity"="fuel"]'
    '["brand"~"Pilot|Flying J|Love|TravelCenters|Petro",i]'
    "(24,-125,50,-66);out center tags;",
    "[out:json][timeout:110];nwr"
    '["brand"~"^Pilot$|^Flying J$|^Love.?s$|^TA$|^Petro$|TravelCenters",i]'
    "(24,-125,50,-66);out center tags;",
]
TRUSTED_GLOBAL_STORE_IDS = {"loves", "pilot", "flyingj", "ta", "petro"}
US_STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN "
    "MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA "
    "WA WV WI WY".split()
)
BRAND_ALIASES = {
    "loves": "loves",
    "lovestravelstop": "loves",
    "lovestravelstops": "loves",
    "lovescountrystore": "loves",
    "pilot": "pilot",
    "pilotexpress": "pilot",
    "pilottravelcenter": "pilot",
    "pilottravelcenters": "pilot",
    "flyingj": "flyingj",
    "flyingjtravelplaza": "flyingj",
    "flyingjtravelcenter": "flyingj",
    "flyingjtravelcenters": "flyingj",
    "petro": "petro",
    "petrostoppingcenter": "petro",
    "travelcentersofamerica": "ta",
    "ta": "ta",
    "tatravelcenter": "ta",
    "circlek": "circlek",
    "kwiktrip": "kwiktrip",
    "kwikstar": "kwikstar",
    "speedway": "speedway",
    "caseys": "caseys",
    "caseysgeneralstore": "caseys",
    "quiktrip": "quiktrip",
    "7eleven": "7eleven",
    "quarles": "quarles",
    "allsups": "allsups",
    "allsupsconveniencestore": "allsups",
    "maverik": "maverik",
    "maverikcountrystore": "maverik",
    "racetrac": "racetrac",
    "roadranger": "roadranger",
    "one9": "one9",
    "shell": "shell",
    "quickfuel": "quickfuel",
    "stripes": "stripes",
    "sheetz": "sheetz",
    "kumgo": "kumgo",
    "cefco": "cefco",
    "marathon": "marathon",
    "chevron": "chevron",
    "rutters": "rutters",
    "exxon": "exxon",
    "mobil": "mobil",
    "bp": "bp",
}


def normalize(value):
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def brand(value):
    base = re.split(r"\s*#", value or "", maxsplit=1)[0]
    normalized = normalize(base)
    if normalized in BRAND_ALIASES:
        return BRAND_ALIASES[normalized]
    # TA's CSV rows often contain a city instead of a store number.
    if re.match(r"^TA\s+", value or "", re.I):
        return "ta"
    return None


def csv_number(row):
    match = re.search(r"#\s*(\d+)", row["Truckstop Name"])
    return int(match.group(1)) if match else None


def osm_number(element, chain):
    tags = element.get("tags", {})
    # A highway road's ref is a road number, not a station identifier.
    if not (
        tags.get("amenity") == "fuel"
        or tags.get("shop") == "convenience"
        or tags.get("highway") == "services"
    ):
        return None
    for key in ("ref", f"ref:{chain}", "store_number"):
        value = tags.get(key, "")
        if re.fullmatch(r"\d+", value):
            return int(value)
    for key in ("name", "official_name", "alt_name"):
        match = re.search(r"#\s*(\d+)", tags.get(key, ""))
        if match:
            return int(match.group(1))
    for key in ("website", "contact:website"):
        url = tags.get(key, "")
        if chain == "loves" and "loves.com/locations/" in url:
            match = re.search(r"(?:/locations/(\d+)|[-/](\d+))/?(?:[?#].*)?$", url)
            if match:
                return int(match.group(1) or match.group(2))
        if chain in {"pilot", "flyingj"} and "pilot" in url:
            match = re.search(r"/stores/(\d+)", url)
            if match:
                return int(match.group(1))
    return None


def coordinate(element):
    point = element if "lat" in element else element.get("center", {})
    return point.get("lat"), point.get("lon")


def distance_miles(first, second):
    lat1, lon1 = coordinate(first)
    lat2, lon2 = coordinate(second)
    lat_scale = math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lat1 - lat2) * 69.0, (lon1 - lon2) * 69.0 * lat_scale)


def best_candidate(candidates):
    """Reject distant identity conflicts; prefer actual fuel/HGV features."""
    if any(distance_miles(a, b) > 1 for a in candidates for b in candidates):
        return None

    def priority(element):
        tags = element.get("tags", {})
        return (
            tags.get("fuel:HGV_diesel") == "yes",
            tags.get("amenity") == "fuel" and tags.get("hgv") in {"yes", "only", "designated"},
            tags.get("highway") == "services",
            tags.get("amenity") == "fuel",
            tags.get("shop") == "convenience",
            element["type"],
            element["id"],
        )

    return max(candidates, key=priority) if candidates else None


def load_sources(paths, download):
    sources = [json.loads(Path(path).read_text()) for path in paths]
    if download:
        for query in QUERIES:
            url = ENDPOINT + "?" + urllib.parse.urlencode({"data": query})
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "FuelRouteAssessment/1.0 (offline station coordinate enrichment)"
                },
            )
            with urllib.request.urlopen(request, timeout=180) as response:
                sources.append(json.load(response))
            time.sleep(1)
    if not sources:
        raise ValueError("Supply --source cached-overpass.json or explicitly --download")
    elements = {}
    timestamps = []
    for source in sources:
        if source.get("remark"):
            raise ValueError("Overpass returned a partial/error response: " + source["remark"])
        timestamps.append(source.get("osm3s", {}).get("timestamp_osm_base"))
        timestamps.extend(source.get("osm_timestamps", []))
        for element in source.get("elements", []):
            if all(isinstance(v, (float, int)) for v in coordinate(element)):
                elements[element["type"], element["id"]] = element
    return list(elements.values()), sorted({t for t in timestamps if t})


def build(rows, elements):
    by_number, by_city = defaultdict(list), defaultdict(list)
    csv_city_ids = defaultdict(set)
    for row in rows:
        if row["State"] not in US_STATES:
            continue
        chain = brand(row["Truckstop Name"])
        if chain:
            csv_city_ids[chain, normalize(row["City"]), row["State"]].add(row["OPIS Truckstop ID"])
    for element in elements:
        tags = element.get("tags", {})
        chain = brand(tags.get("brand", "")) or brand(tags.get("name", ""))
        if not chain:
            continue
        if not (
            tags.get("amenity") == "fuel"
            or tags.get("shop") == "convenience"
            or tags.get("highway") == "services"
        ):
            continue
        number = osm_number(element, chain)
        if number is not None:
            by_number[chain, number].append(element)
        city, state = normalize(tags.get("addr:city")), tags.get("addr:state", "")
        if city and re.fullmatch(r"[A-Z]{2}", state):
            by_city[chain, city, state].append(element)

    result, provenance, conflicts = {}, {}, set()
    for row in rows:
        if row["State"] not in US_STATES:
            continue
        chain, number = brand(row["Truckstop Name"]), csv_number(row)
        if not chain:
            continue
        candidates, method = [], "exact brand and store number"
        if number is not None:
            for element in by_number[chain, number]:
                tags = element["tags"]
                state = tags.get("addr:state")
                if state and state != row["State"]:
                    continue
                if (
                    not state
                    and chain not in TRUSTED_GLOBAL_STORE_IDS
                    and normalize(tags.get("addr:city")) != normalize(row["City"])
                ):
                    continue
                candidates.append(element)
        # Name/city matching must have exact city and state in both datasets,
        # one CSV physical station, and one unambiguous OSM station cluster.
        if not candidates:
            key = chain, normalize(row["City"]), row["State"]
            city_candidates = by_city[key]
            numbers = {osm_number(element, chain) for element in city_candidates} - {None}
            one_location = all(
                distance_miles(a, b) <= 0.25 for a in city_candidates for b in city_candidates
            )
            if len(csv_city_ids[key]) == 1 and len(numbers) <= 1 and one_location:
                if number is None or not numbers or numbers == {number}:
                    candidates = city_candidates
                    method = "unique exact brand, city and state"
        element = best_candidate(candidates)
        if element is None:
            continue
        opis_id = row["OPIS Truckstop ID"]
        latitude, longitude = coordinate(element)
        source = f"https://www.openstreetmap.org/{element['type']}/{element['id']}"
        value = {"latitude": latitude, "longitude": longitude, "source": source}
        if opis_id in result:
            old = result[opis_id]
            if math.hypot(old["latitude"] - latitude, old["longitude"] - longitude) > 0.02:
                conflicts.add(opis_id)
                continue
        result[opis_id] = value
        provenance[opis_id] = {
            "opis_id": opis_id,
            "csv_name": row["Truckstop Name"],
            "csv_city": row["City"],
            "csv_state": row["State"],
            "match": method,
            "osm_type": element["type"],
            "osm_id": element["id"],
            "source": source,
            "name": element["tags"].get("name"),
            "brand": element["tags"].get("brand"),
            "ref": element["tags"].get("ref"),
        }
    for opis_id in conflicts:
        result.pop(opis_id, None)
        provenance.pop(opis_id, None)
    return result, provenance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", default="fuel-prices-for-be-assessment.csv")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--output", default="data/station_coordinates.json")
    parser.add_argument("--provenance-output", default="data/station_coordinate_provenance.json")
    parser.add_argument("--snapshot-output", default="data/osm_truckstops.json")
    args = parser.parse_args()
    with open(args.csv, newline="") as handle:
        rows = list(csv.DictReader(handle))
    elements, timestamps = load_sources(args.source, args.download)
    result, provenance = build(rows, elements)
    retained = {(v["osm_type"], v["osm_id"]) for v in provenance.values()}
    snapshot = {
        "attribution": "© OpenStreetMap contributors",
        "license": "ODbL-1.0",
        "license_url": "https://www.openstreetmap.org/copyright",
        "osm_timestamps": timestamps,
        "query_endpoint": ENDPOINT,
        "queries": QUERIES,
        "elements": [e for e in elements if (e["type"], e["id"]) in retained],
    }
    for filename, value in [
        (args.output, result),
        (args.provenance_output, provenance),
        (args.snapshot_output, snapshot),
    ]:
        path = Path(filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "matched_unique_opis_ids": len(result),
                "csv_unique_opis_ids": len({r["OPIS Truckstop ID"] for r in rows}),
                "states": sorted({v["csv_state"] for v in provenance.values()}),
                "matching_methods": Counter(v["match"] for v in provenance.values()),
                "retained_osm_objects": len(retained),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
