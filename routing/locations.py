"""Exact offline city endpoints; never a source of fuel-station coordinates."""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

US_STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN "
    "MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA "
    "WA WV WI WY".split()
)
CITY_FILE = Path(__file__).resolve().parent.parent / "data" / "us_cities.json"


def _normalized_name(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    unaccented = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(unaccented.casefold().split())


@lru_cache(maxsize=1)
def _city_index() -> dict[str, tuple[float, float, str] | None]:
    index = {}
    identities = {}
    for geoname_id, name, state, latitude, longitude in json.loads(
        CITY_FILE.read_text(encoding="utf-8")
    )["cities"]:
        key = f"{_normalized_name(name)},{state.lower()}"
        if key in index and index[key] is None:
            continue
        if key in identities and identities[key] != geoname_id:
            index[key] = None
        else:
            identities[key] = geoname_id
            index[key] = (latitude, longitude, f"{name}, {state}, USA")
    return index


def resolve_us_city(query: str) -> tuple[float, float, str] | None:
    """Resolve only an exact, unambiguous ``city, XX`` US city name locally."""
    if not isinstance(query, str):
        return None
    match = re.fullmatch(r"\s*([^,]+?)\s*,\s*([A-Za-z]{2})\s*", query)
    if not match or match.group(2).upper() not in US_STATES:
        return None
    name = _normalized_name(match.group(1))
    if not name:
        return None
    return _city_index().get(f"{name},{match.group(2).lower()}")
