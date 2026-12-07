from unittest import TestCase

from scripts.build_osm_coordinates import brand, build, osm_number


def price_row(name="PILOT TRAVEL CENTERS #123", opis_id="7", state="OK"):
    return {
        "OPIS Truckstop ID": opis_id,
        "Truckstop Name": name,
        "City": "Example Town",
        "State": state,
    }


def station(osm_id=1, latitude=35.0, longitude=-97.0, **tags):
    return {
        "type": "node",
        "id": osm_id,
        "lat": latitude,
        "lon": longitude,
        "tags": {
            "brand": "Pilot",
            "name": "Pilot",
            "amenity": "fuel",
            "addr:city": "Example Town",
            "addr:state": "OK",
            **tags,
        },
    }


class CoordinateBuilderTests(TestCase):
    def test_brand_and_number_match_uses_actual_coordinate(self):
        result, provenance = build([price_row()], [station(ref="00123")])
        self.assertEqual(result["7"]["latitude"], 35.0)
        self.assertEqual(result["7"]["longitude"], -97.0)
        self.assertEqual(result["7"]["source"], "https://www.openstreetmap.org/node/1")
        self.assertEqual(provenance["7"]["match"], "exact brand and store number")
        self.assertEqual(brand("Pilot Travel Center #123"), "pilot")

    def test_wrong_state_cannot_match_even_with_same_store_number(self):
        result, _ = build([price_row()], [station(ref="123", **{"addr:state": "TX"})])
        self.assertEqual(result, {})

    def test_conflicting_numbered_stations_more_than_two_miles_apart_rejected(self):
        result, _ = build(
            [price_row()],
            [station(ref="123"), station(osm_id=2, latitude=35.1, ref="123")],
        )
        self.assertEqual(result, {})

    def test_duplicate_osm_features_at_one_station_merge_and_prefer_hgv(self):
        result, _ = build(
            [price_row()],
            [
                station(ref="123"),
                station(osm_id=2, latitude=35.001, ref="123", hgv="only"),
            ],
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result["7"]["source"], "https://www.openstreetmap.org/node/2")

    def test_equally_ranked_osm_features_choose_same_result_in_any_input_order(self):
        elements = [
            station(osm_id=1, ref="123"),
            station(osm_id=2, latitude=35.001, ref="123"),
        ]
        first = build([price_row()], elements)
        reversed_order = build([price_row()], list(reversed(elements)))
        self.assertEqual(first, reversed_order)

    def test_unique_city_and_state_fallback_matches_one_physical_station(self):
        result, provenance = build([price_row()], [station()])
        self.assertIn("7", result)
        self.assertEqual(provenance["7"]["match"], "unique exact brand, city and state")

    def test_city_fallback_rejects_two_csv_stations(self):
        result, _ = build([price_row(), price_row("PILOT #456", opis_id="8")], [station()])
        self.assertEqual(result, {})

    def test_city_fallback_rejects_two_separate_osm_stations(self):
        result, _ = build([price_row()], [station(), station(osm_id=2, latitude=35.01)])
        self.assertEqual(result, {})

    def test_city_fallback_rejects_a_conflicting_known_store_number(self):
        result, _ = build([price_row()], [station(ref="456")])
        self.assertEqual(result, {})

    def test_canadian_price_rows_omitted(self):
        result, _ = build([price_row(state="BC")], [station(ref="123", **{"addr:state": "BC"})])
        self.assertEqual(result, {})

    def test_road_reference_cannot_be_treated_as_store_number(self):
        self.assertIsNone(osm_number(station(ref="I-35"), "pilot"))
        road = station(ref="123", highway="motorway")
        road["tags"].pop("amenity")
        self.assertIsNone(osm_number(road, "pilot"))
        self.assertEqual(build([price_row()], [road])[0], {})

    def test_chain_locator_url_can_identify_store_without_numeric_ref(self):
        element = station(brand="Love's", website="https://www.loves.com/locations/123")
        result, _ = build([price_row("LOVES TRAVEL STOP #123")], [element])
        self.assertIn("7", result)
