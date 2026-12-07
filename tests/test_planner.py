from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from routing.optimizer import InfeasibleRoute, Station
from routing.planner import plan_route
from routing.providers import Coordinate, Route


def road(miles, legs=None):
    legs = legs or [miles]
    return Route(
        {"type": "LineString", "coordinates": [[-100, 35], [-90, 35]]},
        miles * 1609.344,
        36000,
        [m * 1609.344 for m in legs],
        [],
    )


class StubRouter:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.external_calls = 0
        self.cache_hits = 0
        self.waypoint_counts = []

    def route(self, points):
        self.external_calls += 1
        self.waypoint_counts.append(len(points))
        return next(self.responses)


def station():
    return SimpleNamespace(
        opis_id="a",
        name="Real Station",
        address="I-40 Exit 1",
        city="Amarillo",
        state="TX",
        latitude=35.2,
        longitude=-101.8,
        price_per_gallon=Decimal("3"),
        coordinate_source="https://osm.org/node/1",
    )


def test_short_route_requires_only_one_provider_call():
    router = StubRouter([road(100)])
    result = plan_route(Coordinate(35, -100), Coordinate(35, -90), Decimal("50"), [], router)
    assert result["summary"]["total_fuel_cost_usd"] == "0.00"
    assert result["summary"]["final_fuel_gallons"] == "40.000000"
    assert result["fuel_stops"] == []
    assert router.external_calls == 1


def test_fuel_is_recomputed_using_verified_road_legs():
    router = StubRouter([road(800), road(820, [400, 420])])
    with patch(
        "routing.planner.corridor_stations",
        return_value=[Station("a", Decimal("390"), Decimal("3"))],
    ):
        result = plan_route(
            Coordinate(35, -100), Coordinate(35, -90), Decimal("50"), [station()], router
        )
    assert result["summary"]["total_fuel_cost_usd"] == "96.00"
    assert result["summary"]["distance_miles"] == "820.00"
    assert result["fuel_stops"][0]["distance_miles"] == "400.00"
    assert result["metadata"]["range_verified"] is True
    assert router.external_calls == 2


def test_unreachable_verified_route_never_returns_success_and_caps_calls():
    router = StubRouter([road(800), road(920, [510, 410]), road(920, [510, 410])])
    with (
        patch(
            "routing.planner.corridor_stations",
            return_value=[Station("a", Decimal("390"), Decimal("3"))],
        ),
        pytest.raises(InfeasibleRoute),
    ):
        plan_route(Coordinate(35, -100), Coordinate(35, -90), Decimal("50"), [station()], router)
    assert router.external_calls <= 3


def test_no_coordinates_for_long_route_returns_infeasible():
    router = StubRouter([road(800)])
    with pytest.raises(InfeasibleRoute):
        plan_route(Coordinate(35, -100), Coordinate(35, -90), Decimal("50"), [], router)


def test_provider_total_cannot_hide_overrange_final_leg():
    router = StubRouter([road(990), road(1000, [500, 500.5]), road(1000, [500, 500.5])])
    with (
        patch(
            "routing.planner.corridor_stations",
            return_value=[Station("a", Decimal("490"), Decimal("3"))],
        ),
        pytest.raises(InfeasibleRoute),
    ):
        plan_route(Coordinate(35, -100), Coordinate(35, -90), Decimal("50"), [station()], router)
