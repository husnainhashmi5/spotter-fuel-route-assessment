import csv
import io
import json
import tempfile
from decimal import Decimal
from pathlib import Path

from django.apps import apps
from django.core.management import call_command, get_commands
from django.core.management.base import CommandError
from django.test import TestCase

HEADERS = [
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Rack ID",
    "Retail Price",
]


class StationDataTests(TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def write_prices(self, rows, filename="prices.csv"):
        path = Path(self.directory.name) / filename
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(HEADERS)
            writer.writerows(rows)
        return path

    def import_prices(self, rows):
        self.assertIn("import_fuel_prices", get_commands())
        path = self.write_prices(rows)
        call_command("import_fuel_prices", str(path), stdout=io.StringIO())
        return apps.get_model("routing", "FuelStation")

    def write_coordinates(self, content, suffix="json"):
        path = Path(self.directory.name) / ("coordinates." + suffix)
        if suffix == "json":
            path.write_text(json.dumps(content), encoding="utf-8")
        else:
            path.write_text(content, encoding="utf-8")
        return path

    def import_coordinates(self, path):
        self.assertIn("import_station_coordinates", get_commands())
        call_command("import_station_coordinates", str(path), stdout=io.StringIO())

    def test_price_import_normalizes_deduplicates_and_excludes_canada(self):
        station_model = self.import_prices(
            [
                ["7", "  First   name ", " I-44,   EXIT 283 ", "Big   Cabin ", "ok", "307", "3.20"],
                ["7", "Other name", "I-44, EXIT 283", "Big Cabin", "OK", "307", "3.00733333"],
                ["8", "Canadian", "HWY-1", "Calgary", "AB", "1", "2.00"],
                ["9", "Alaska", "US-1", "Anchorage", "AK", "1", "4.00"],
            ]
        )
        self.assertEqual(station_model.objects.count(), 2)
        station = station_model.objects.get(opis_id="7")
        self.assertEqual(station.name, "First name")
        self.assertEqual(station.address, "I-44, EXIT 283")
        self.assertEqual(station.city, "Big Cabin")
        self.assertEqual(station.state, "OK")
        self.assertEqual(station.price_per_gallon, Decimal("3.00733333"))
        self.assertEqual(station.price_observations, 2)
        self.assertIsNone(station.latitude)
        self.assertIsNone(station.longitude)

    def test_price_import_is_idempotent_and_preserves_coordinates(self):
        rows = [["7", "Station", "US-1", "Town", "OK", "1", "3.10"]]
        station_model = self.import_prices(rows)
        station_model.objects.filter(opis_id="7").update(
            latitude=36.0, longitude=-95.0, coordinate_source="verified fixture"
        )
        self.import_prices(rows)
        station = station_model.objects.get(opis_id="7")
        self.assertEqual(station_model.objects.count(), 1)
        self.assertEqual(station.price_observations, 1)
        self.assertEqual(station.latitude, 36.0)
        self.assertEqual(station.longitude, -95.0)
        self.assertEqual(station.coordinate_source, "verified fixture")

    def test_invalid_price_does_not_partially_write_import(self):
        station_model = self.import_prices(
            [
                ["7", "Existing", "US-1", "Town", "OK", "1", "3.10"],
            ]
        )
        invalid_path = self.write_prices(
            [
                ["7", "Changed", "US-1", "Town", "OK", "1", "2.10"],
                ["8", "Invalid", "US-2", "Town", "OK", "1", "NaN"],
            ]
        )
        with self.assertRaises(CommandError):
            call_command("import_fuel_prices", str(invalid_path), stdout=io.StringIO())
        self.assertEqual(station_model.objects.get(opis_id="7").name, "Existing")
        self.assertEqual(station_model.objects.get(opis_id="7").price_per_gallon, Decimal("3.10"))
        self.assertEqual(station_model.objects.count(), 1)

    def test_price_import_clears_stale_coordinates_when_location_changes(self):
        station_model = self.import_prices([["7", "Station", "US-1", "Town", "OK", "1", "3.10"]])
        station_model.objects.filter(opis_id="7").update(
            latitude=36.0, longitude=-95.0, coordinate_source="verified old location"
        )
        self.import_prices([["7", "Station", "US-2", "New Town", "OK", "1", "3.20"]])
        station = station_model.objects.get(opis_id="7")
        self.assertIsNone(station.latitude)
        self.assertIsNone(station.longitude)
        self.assertEqual(station.coordinate_source, "")
        self.assertEqual(station.address, "US-2")

    def test_conflicting_locations_for_same_station_are_rejected(self):
        self.assertIn("import_fuel_prices", get_commands())
        path = self.write_prices(
            [
                ["7", "Station", "US-1", "Town", "OK", "1", "3.10"],
                ["7", "Station", "US-2", "Town", "OK", "1", "3.00"],
            ]
        )
        with self.assertRaises(CommandError):
            call_command("import_fuel_prices", str(path), stdout=io.StringIO())
        self.assertEqual(apps.get_model("routing", "FuelStation").objects.count(), 0)

    def test_coordinate_json_import_and_candidate_filter(self):
        self.import_prices(
            [
                ["7", "Station", "US-1", "Town", "OK", "1", "3.10"],
                ["8", "Missing coords", "US-2", "Town", "OK", "1", "3.20"],
            ]
        )
        path = self.write_coordinates(
            {
                "7": {"latitude": 36.5, "longitude": -95.5, "source": "verified station"},
            }
        )
        self.import_coordinates(path)
        from routing.data import data_quality_summary, get_candidate_stations

        candidates = get_candidate_stations()
        self.assertIsInstance(candidates, list)
        self.assertEqual([station.opis_id for station in candidates], ["7"])
        self.assertEqual(candidates[0].coordinate_source, "verified station")
        self.assertEqual(data_quality_summary()["station_count"], 2)
        self.assertEqual(data_quality_summary()["geocoded_station_count"], 1)
        self.assertEqual(data_quality_summary()["stations_missing_coordinates"], 1)

    def test_coordinate_csv_import_is_idempotent(self):
        station_model = self.import_prices(
            [
                ["7", "Station", "US-1", "Town", "OK", "1", "3.10"],
            ]
        )
        path = self.write_coordinates(
            "opis_id,latitude,longitude,source\n7,36.5,-95.5,verified CSV\n", "csv"
        )
        self.import_coordinates(path)
        self.import_coordinates(path)
        station = station_model.objects.get(opis_id="7")
        self.assertEqual((station.latitude, station.longitude), (36.5, -95.5))
        self.assertEqual(station_model.objects.count(), 1)

    def test_invalid_coordinates_roll_back_entire_import(self):
        station_model = self.import_prices(
            [
                ["7", "Station", "US-1", "Town", "OK", "1", "3.10"],
                ["8", "Other", "US-2", "Town", "OK", "1", "3.20"],
            ]
        )
        for latitude, longitude in [(float("nan"), -95), (0, 0), (100, -95), (36, 20)]:
            with self.subTest(latitude=latitude, longitude=longitude):
                path = self.write_coordinates(
                    {
                        "7": {"latitude": 36, "longitude": -95, "source": "verified"},
                        "8": {"latitude": latitude, "longitude": longitude, "source": "verified"},
                    }
                )
                with self.assertRaises(CommandError):
                    self.import_coordinates(path)
                self.assertFalse(station_model.objects.filter(latitude__isnull=False).exists())

    def test_unknown_station_in_coordinates_is_rejected(self):
        self.import_prices([["7", "Station", "US-1", "Town", "OK", "1", "3.10"]])
        path = self.write_coordinates(
            {
                "missing": {"latitude": 36, "longitude": -95, "source": "verified"},
            }
        )
        with self.assertRaises(CommandError):
            self.import_coordinates(path)

    def test_coordinate_source_is_required(self):
        self.import_prices([["7", "Station", "US-1", "Town", "OK", "1", "3.10"]])
        path = self.write_coordinates({"7": {"latitude": 36, "longitude": -95}})
        with self.assertRaises(CommandError):
            self.import_coordinates(path)

    def test_coordinate_regions_include_alaska_and_hawaii(self):
        station_model = self.import_prices(
            [
                ["7", "Alaska", "US-1", "Anchorage", "AK", "1", "3.10"],
                ["8", "Hawaii", "US-2", "Honolulu", "HI", "1", "3.20"],
            ]
        )
        path = self.write_coordinates(
            {
                "7": {"latitude": 61.2, "longitude": -149.9, "source": "verified"},
                "8": {"latitude": 21.3, "longitude": -157.8, "source": "verified"},
            }
        )
        self.import_coordinates(path)
        self.assertEqual(station_model.objects.filter(latitude__isnull=False).count(), 2)

    def test_known_approximate_coordinate_sources_are_rejected(self):
        self.import_prices([["7", "Station", "US-1", "Town", "OK", "1", "3.10"]])
        path = self.write_coordinates(
            {
                "7": {"latitude": 36, "longitude": -95, "source": "city centroid"},
            }
        )
        with self.assertRaises(CommandError):
            self.import_coordinates(path)
