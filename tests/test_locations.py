import json
import tempfile
from importlib import import_module
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch


class OfflineCityTests(TestCase):
    def resolver(self):
        try:
            module = import_module("routing.locations")
        except ModuleNotFoundError:
            self.fail("The exact offline US city resolver has not been implemented")
        return module

    def test_chicago_and_los_angeles_resolve_to_city_representative_coordinates(self):
        resolve = self.resolver().resolve_us_city
        chicago = resolve("Chicago, IL")
        los_angeles = resolve("Los Angeles, CA")
        self.assertIsNotNone(chicago)
        self.assertAlmostEqual(chicago[0], 41.85, delta=0.1)
        self.assertAlmostEqual(chicago[1], -87.65, delta=0.1)
        self.assertEqual(chicago[2], "Chicago, IL, USA")
        self.assertIsNotNone(los_angeles)
        self.assertAlmostEqual(los_angeles[0], 34.05, delta=0.1)
        self.assertAlmostEqual(los_angeles[1], -118.24, delta=0.1)

    def test_normalizes_case_accents_and_whitespace_without_fuzzy_matching(self):
        resolve = self.resolver().resolve_us_city
        self.assertEqual(resolve("  lós   angeles , ca  "), resolve("Los Angeles, CA"))
        self.assertIsNone(resolve("Chicgo, IL"))

    def test_rejects_non_us_and_non_city_queries(self):
        resolve = self.resolver().resolve_us_city
        for query in [
            "Toronto, ON",
            "Chicago",
            "Chicago, Illinois",
            "123 Main Street, IL",
            "Chicago, IL, USA",
            "Chicago, IL 60601",
            "",
            "Unknown Place, ZZ",
        ]:
            with self.subTest(query=query):
                self.assertIsNone(resolve(query))

    def test_ambiguous_city_name_returns_none_instead_of_selecting_population(self):
        module = self.resolver()
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "cities.json"
            source.write_text(
                json.dumps(
                    {
                        "cities": [
                            [1, "Example City", "IL", 35.0, -97.0],
                            [2, "Example City", "IL", 36.0, -97.0],
                            [1, "Example City", "IL", 35.0, -97.0],
                        ]
                    }
                )
            )
            module._city_index.cache_clear()
            try:
                with patch.object(module, "CITY_FILE", source):
                    self.assertIsNone(module.resolve_us_city("Example City, IL"))
            finally:
                module._city_index.cache_clear()

    def test_runtime_requires_no_network(self):
        resolve = self.resolver().resolve_us_city
        with patch("urllib.request.urlopen", side_effect=AssertionError("No network allowed")):
            self.assertIsNotNone(resolve("Chicago, IL"))
