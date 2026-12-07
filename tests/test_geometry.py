from decimal import Decimal
from types import SimpleNamespace

import pytest

from routing.geometry import corridor_stations, is_in_usa
from routing.providers import Route


def test_country_check_rejects_canada_and_mexico():
    assert is_in_usa(32.7767, -96.797)
    assert is_in_usa(21.3099, -157.8581)
    assert is_in_usa(61.2181, -149.9003)
    assert not is_in_usa(43.6532, -79.3832)
    assert not is_in_usa(19.4326, -99.1332)
    assert not is_in_usa(0, 0)


def test_projection_uses_road_distance_annotations():
    # Geometrically equal segments, very different provider road lengths.
    route = Route(
        {"type": "LineString", "coordinates": [[-100, 35], [-99, 35], [-98, 35]]},
        160934.4,
        100,
        [160934.4],
        [32186.88, 128747.52],
    )
    station = SimpleNamespace(
        opis_id="1", latitude=35, longitude=-98.5, price_per_gallon=Decimal("3")
    )
    far = SimpleNamespace(opis_id="2", latitude=37, longitude=-98.5, price_per_gallon=Decimal("2"))
    result = corridor_stations(route, [station, far], corridor_miles=2)
    assert len(result) == 1
    assert abs(result[0].distance_miles - Decimal("60")) < Decimal("0.01")


def test_zero_length_route_has_no_corridor_stations():
    route = Route({"type": "LineString", "coordinates": [[-100, 35], [-100, 35]]}, 0, 0, [0], [])
    assert corridor_stations(route, []) == []


def test_inconsistent_degenerate_geometry_is_rejected():
    route = Route(
        {"type": "LineString", "coordinates": [[-100, 35], [-100, 35]]}, 1000, 100, [1000], []
    )
    with pytest.raises(ValueError):
        corridor_stations(route, [])
