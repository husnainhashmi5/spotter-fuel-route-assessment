"""Validated, repeatable local data imports. No request-time geocoding occurs here."""

import csv
import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Count, Q

from .models import FuelStation

US_STATES = frozenset(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
    "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)
PRICE_HEADERS = (
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Rack ID",
    "Retail Price",
)
PRICE_QUANTUM = Decimal("0.00000001")


def _normalize(value):
    return " ".join((value or "").split())


def _parse_price(value, line_number):
    try:
        price = Decimal(value)
        if (
            not price.is_finite()
            or price <= 0
            or price >= 100
            or price.quantize(PRICE_QUANTUM) != price
        ):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise CommandError(
            f"CSV line {line_number}: Retail Price must be positive, below 100, "
            "and have at most 8 decimal places."
        ) from None
    return price


def import_price_csv(path):
    """Upsert US records, preserving coordinates and taking the minimum quote per ID.

    The source does not identify quote dates or fuel grades. This is a cheapest
    observed quote policy, not a claim that the selected quote is the latest.
    Reimporting resets observation counts to the rows in the supplied file.
    """
    stations = {}
    source_rows = excluded_rows = 0
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = set(PRICE_HEADERS) - set(reader.fieldnames or ())
            if missing:
                raise CommandError("Missing CSV columns: " + ", ".join(sorted(missing)))
            for row in reader:
                source_rows += 1
                if None in row:
                    raise CommandError(f"CSV line {reader.line_num}: too many columns.")
                row = {key: _normalize(row.get(key)) for key in PRICE_HEADERS}
                state = row["State"].upper()
                if not state:
                    raise CommandError(f"CSV line {reader.line_num}: State is required.")
                if state not in US_STATES:
                    excluded_rows += 1
                    continue
                for field, value in row.items():
                    if not value:
                        raise CommandError(f"CSV line {reader.line_num}: {field} is required.")
                values = {
                    "opis_id": row["OPIS Truckstop ID"],
                    "name": row["Truckstop Name"],
                    "address": row["Address"],
                    "city": row["City"],
                    "state": state,
                    "price_per_gallon": _parse_price(row["Retail Price"], reader.line_num),
                    "price_observations": 1,
                }
                for field in ("opis_id", "name", "address", "city", "state"):
                    if len(values[field]) > FuelStation._meta.get_field(field).max_length:
                        raise CommandError(f"CSV line {reader.line_num}: {field} is too long.")
                station = stations.get(values["opis_id"])
                if station is None:
                    stations[values["opis_id"]] = FuelStation(**values)
                else:
                    if any(
                        getattr(station, field) != values[field]
                        for field in ("address", "city", "state")
                    ):
                        raise CommandError(
                            f"CSV line {reader.line_num}: station {station.opis_id} "
                            "has conflicting locations."
                        )
                    station.price_per_gallon = min(
                        station.price_per_gallon, values["price_per_gallon"]
                    )
                    station.price_observations += 1
    except (OSError, UnicodeError, csv.Error) as error:
        raise CommandError(f"Could not read fuel CSV: {error}") from error

    with transaction.atomic():
        existing = FuelStation.objects.in_bulk(stations, field_name="opis_id")
        for opis_id, station in stations.items():
            previous = existing.get(opis_id)
            if previous and all(
                getattr(previous, field) == getattr(station, field)
                for field in ("address", "city", "state")
            ):
                station.latitude = previous.latitude
                station.longitude = previous.longitude
                station.coordinate_source = previous.coordinate_source
            # A corrected/moved location must be geolocated again. Fresh model
            # defaults clear its old coordinate pair and provenance atomically.
        FuelStation.objects.bulk_create(
            list(stations.values()),
            batch_size=500,
            update_conflicts=True,
            unique_fields=["opis_id"],
            update_fields=[
                "name",
                "address",
                "city",
                "state",
                "price_per_gallon",
                "price_observations",
                "latitude",
                "longitude",
                "coordinate_source",
            ],
        )
    return {
        "source_rows": source_rows,
        "imported_stations": len(stations),
        "excluded_rows": excluded_rows,
        "duplicate_rows": source_rows - excluded_rows - len(stations),
    }


def _coordinate_records(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        if Path(path).suffix.lower() == ".json":
            payload = json.load(handle)
            if not isinstance(payload, dict):
                raise CommandError("Coordinate JSON must map OPIS IDs to coordinate objects.")
            for opis_id, values in payload.items():
                if not isinstance(values, dict):
                    raise CommandError(f"Coordinates for {opis_id} must be an object.")
                yield {**values, "opis_id": opis_id}
        else:
            reader = csv.DictReader(handle)
            required = {"opis_id", "latitude", "longitude", "source"}
            if not required.issubset(reader.fieldnames or ()):
                raise CommandError(
                    "Coordinate CSV requires opis_id,latitude,longitude,source columns."
                )
            for row in reader:
                if None in row:
                    raise CommandError(f"Coordinate CSV line {reader.line_num}: too many columns.")
                yield row


def _validate_coordinates(station, record):
    try:
        latitude = float(record["latitude"])
        longitude = float(record["longitude"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise CommandError(
            f"Station {station.opis_id}: latitude and longitude must be numbers."
        ) from None
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise CommandError(f"Station {station.opis_id}: coordinates must be finite.")
    if station.state == "AK":
        in_region = 50 <= latitude <= 72.5 and (
            -180 <= longitude <= -129 or 172 <= longitude <= 180
        )
    elif station.state == "HI":
        in_region = 18 <= latitude <= 23.5 and -161 <= longitude <= -154
    else:
        in_region = 24 <= latitude <= 50 and -125 <= longitude <= -66
    if not in_region:
        raise CommandError(
            f"Station {station.opis_id}: coordinates are outside its broad US region."
        )
    source = record.get("source")
    if not isinstance(source, str) or not _normalize(source):
        raise CommandError(f"Station {station.opis_id}: a coordinate source is required.")
    source = _normalize(source)
    if len(source) > 255:
        raise CommandError(f"Station {station.opis_id}: coordinate source is too long.")
    if "centroid" in source.lower() or "approx" in source.lower():
        raise CommandError(f"Station {station.opis_id}: approximate coordinates are not supported.")
    return latitude, longitude, source


def import_coordinate_file(path):
    """Import station-level coordinates with provenance, never city fallbacks.

    Broad geographic bounds catch obvious mistakes. They do not establish US
    country membership or prove coordinate accuracy; verify the source upstream.
    """
    try:
        records = {}
        for record in _coordinate_records(path):
            opis_id = record.get("opis_id")
            if not isinstance(opis_id, str) or not _normalize(opis_id):
                raise CommandError("Each coordinate record requires an opis_id.")
            opis_id = _normalize(opis_id)
            if opis_id in records:
                raise CommandError(f"Duplicate coordinate record for station {opis_id}.")
            records[opis_id] = record
    except (OSError, UnicodeError, csv.Error, json.JSONDecodeError) as error:
        raise CommandError(f"Could not read coordinates: {error}") from error
    with transaction.atomic():
        stations = FuelStation.objects.in_bulk(records, field_name="opis_id")
        unknown = set(records) - set(stations)
        if unknown:
            raise CommandError("Unknown station IDs: " + ", ".join(sorted(unknown)))
        for opis_id, record in records.items():
            station = stations[opis_id]
            station.latitude, station.longitude, station.coordinate_source = _validate_coordinates(
                station, record
            )
        FuelStation.objects.bulk_update(
            list(stations.values()),
            ["latitude", "longitude", "coordinate_source"],
            batch_size=500,
        )
    return len(stations)


def get_candidate_stations():
    """Return only stations with an imported coordinate pair, in stable ID order."""
    return list(FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False))


def data_quality_summary():
    counts = FuelStation.objects.aggregate(
        station_count=Count("pk"),
        geocoded_station_count=Count(
            "pk", filter=Q(latitude__isnull=False, longitude__isnull=False)
        ),
    )
    return {
        **counts,
        "stations_missing_coordinates": counts["station_count"] - counts["geocoded_station_count"],
        "price_policy": "Minimum observed quote per station, USD/gallon; dates unspecified.",
        "coordinate_policy": "Imported station coordinates only; unlocated stations excluded.",
    }
