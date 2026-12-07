#!/usr/bin/env python3
"""Extract US populated places from the official GeoNames cities500 archive."""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from routing.locations import US_STATES


def build(source: Path, output: Path):
    payload = source.read_bytes()
    cities = []
    with zipfile.ZipFile(source) as archive:
        source_date = "-".join(
            str(x).zfill(2) for x in archive.getinfo("cities500.txt").date_time[:3]
        )
        for line in archive.read("cities500.txt").decode("utf-8").splitlines():
            fields = line.split("\t")
            if (
                fields[8] == "US"
                and fields[10] in US_STATES
                and fields[6] == "P"
                and fields[7] in {"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC"}
            ):
                cities.append(
                    [int(fields[0]), fields[1], fields[10], float(fields[4]), float(fields[5])]
                )
    data = {
        "source": "https://download.geonames.org/export/dump/cities500.zip",
        "source_date": source_date,
        "source_sha256": hashlib.sha256(payload).hexdigest(),
        "attribution": "GeoNames, licensed under Creative Commons Attribution 4.0",
        "license": "https://creativecommons.org/licenses/by/4.0/",
        "columns": ["geoname_id", "city_name", "us_state", "latitude", "longitude"],
        "cities": sorted(cities, key=lambda city: (city[2], city[1], city[0])),
    }
    output.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"Wrote {len(cities)} city records from GeoNames source date {source_date}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/us_cities.json"))
    args = parser.parse_args()
    build(args.source, args.output)
