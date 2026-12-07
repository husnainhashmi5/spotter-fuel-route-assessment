import random
from decimal import Decimal, localcontext

import pytest


def test_starting_fuel_is_inventory_not_an_unpriced_purchase():
    from routing.optimizer import optimize_fuel

    plan = optimize_fuel(Decimal("125"), [])

    assert plan.purchases == []
    assert plan.total_cost == Decimal("0")
    assert plan.fuel_consumed_gallons == Decimal("12.5")
    assert plan.final_fuel_gallons == Decimal("37.5")


def test_zero_distance_needs_no_fuel_even_with_an_empty_tank():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("0"), [Station("origin", Decimal("0"), Decimal("4"))], Decimal("0")
    )

    assert plan.purchases == []
    assert plan.total_cost == plan.fuel_consumed_gallons == plan.final_fuel_gallons == 0


def test_exactly_500_miles_is_reachable_without_a_purchase():
    from routing.optimizer import optimize_fuel

    plan = optimize_fuel(Decimal("500"), [])

    assert plan.total_cost == 0
    assert plan.final_fuel_gallons == 0


def test_a_real_origin_station_allows_an_empty_start():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("600"),
        [
            Station("origin", Decimal("0"), Decimal("4")),
            Station("cheap", Decimal("300"), Decimal("3")),
        ],
        Decimal("0"),
    )

    assert [(p.station_id, p.gallons) for p in plan.purchases] == [
        ("origin", Decimal("30")),
        ("cheap", Decimal("30")),
    ]
    assert plan.total_cost == Decimal("210")
    assert plan.final_fuel_gallons == 0


def test_buys_only_enough_to_reach_a_cheaper_station():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("1000"),
        [
            Station("unneeded", Decimal("200"), Decimal("6")),
            Station("bridge", Decimal("400"), Decimal("5")),
            Station("cheap", Decimal("600"), Decimal("2")),
        ],
    )

    assert [(p.station_id, p.gallons) for p in plan.purchases] == [
        ("bridge", Decimal("10")),
        ("cheap", Decimal("40")),
    ]
    assert plan.total_cost == Decimal("130")
    assert plan.final_fuel_gallons == 0


def test_fills_before_more_expensive_stations_but_does_not_buy_excess_for_finish():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("1200"),
        [
            Station("cheap", Decimal("400"), Decimal("4")),
            Station("expensive", Decimal("800"), Decimal("5")),
        ],
    )

    assert [p.gallons for p in plan.purchases] == [Decimal("40"), Decimal("30")]
    assert plan.total_cost == Decimal("310")
    assert plan.final_fuel_gallons == 0


def test_equal_prices_do_not_change_the_minimum_cost():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("1000"),
        [
            Station("first", Decimal("400"), Decimal("3")),
            Station("second", Decimal("600"), Decimal("3")),
        ],
    )

    assert plan.total_cost == Decimal("150")
    assert sum((p.gallons for p in plan.purchases), Decimal("0")) == Decimal("50")


def test_same_progress_uses_cheapest_station_with_id_as_a_stable_tie_breaker():
    from routing.optimizer import Station, optimize_fuel

    stations = [
        Station("b", Decimal("400"), Decimal("2")),
        Station("a", Decimal("400"), Decimal("2")),
        Station("c", Decimal("400"), Decimal("3")),
    ]

    for ordered in (stations, list(reversed(stations))):
        plan = optimize_fuel(Decimal("800"), ordered)
        assert [p.station_id for p in plan.purchases] == ["a"]
        assert plan.total_cost == Decimal("60")


def test_preserves_fractional_gallons_and_unrounded_cost():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("750.125"),
        [Station("fractional", Decimal("400.075"), Decimal("3.719"))],
    )

    purchase = plan.purchases[0]
    assert purchase.distance_miles == Decimal("400.075")
    assert purchase.arrival_fuel_gallons == Decimal("9.9925")
    assert purchase.gallons == Decimal("25.0125")
    assert purchase.departure_fuel_gallons == Decimal("35.005")
    assert purchase.cost == plan.total_cost == Decimal("93.0214875")
    assert plan.fuel_consumed_gallons == Decimal("75.0125")
    assert plan.final_fuel_gallons == 0


def test_decimal_cost_is_exact_and_independent_of_the_callers_precision():
    from routing.optimizer import Station, optimize_fuel

    with localcontext() as context:
        context.prec = 6
        plan = optimize_fuel(
            Decimal("750.00000000000000000000000001"),
            [Station("precise", Decimal("400"), Decimal("3.1234567890123456789"))],
        )

    assert plan.purchases[0].gallons == Decimal("25.000000000000000000000000001")
    assert plan.total_cost == Decimal("78.0864197253086419725000000031234567890123456789")
    assert plan.final_fuel_gallons == 0


def test_supports_partial_starting_fuel():
    from routing.optimizer import Station, optimize_fuel

    plan = optimize_fuel(
        Decimal("400"),
        [Station("reachable", Decimal("100"), Decimal("4"))],
        Decimal("12.5"),
    )

    assert plan.purchases[0].arrival_fuel_gallons == Decimal("2.5")
    assert plan.purchases[0].gallons == Decimal("27.5")
    assert plan.total_cost == Decimal("110")


def test_does_not_mutate_the_station_input():
    from routing.optimizer import Station, optimize_fuel

    stations = [
        Station("later", Decimal("400"), Decimal("3")),
        Station("early", Decimal("100"), Decimal("8")),
    ]
    original = list(stations)

    optimize_fuel(Decimal("700"), stations)

    assert stations == original


@pytest.mark.parametrize(
    ("distance", "station_data", "initial"),
    [
        ("500.000001", [], "50"),
        ("600", [("late", "600", "3")], "50"),
        ("200", [("late", "100.000001", "3")], "10"),
        ("100", [("not-origin", "0.000001", "3")], "0"),
        ("1100", [("first", "400", "3"), ("too-far", "901", "2")], "50"),
        ("1100", [("first", "400", "3")], "50"),
    ],
)
def test_reports_infeasible_gaps(distance, station_data, initial):
    from routing.optimizer import InfeasibleRoute, Station, optimize_fuel

    stations = [
        Station(name, Decimal(position), Decimal(price)) for name, position, price in station_data
    ]

    with pytest.raises(InfeasibleRoute):
        optimize_fuel(Decimal(distance), stations, Decimal(initial))


@pytest.mark.parametrize(
    "distance",
    [
        Decimal("-0.1"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        1.0,
        "100",
    ],
)
def test_rejects_invalid_route_distances(distance):
    from routing.optimizer import optimize_fuel

    with pytest.raises(ValueError, match="distance_miles"):
        optimize_fuel(distance, [])


@pytest.mark.parametrize(
    "initial", [Decimal("-0.1"), Decimal("50.000001"), Decimal("NaN"), Decimal("Infinity"), 25.0]
)
def test_rejects_invalid_starting_fuel(initial):
    from routing.optimizer import optimize_fuel

    with pytest.raises(ValueError, match="initial_fuel_gallons"):
        optimize_fuel(Decimal("100"), [], initial)


@pytest.mark.parametrize(
    "progress", [Decimal("-1"), Decimal("101"), Decimal("NaN"), Decimal("Infinity"), 10.0]
)
def test_rejects_invalid_station_progress(progress):
    from routing.optimizer import Station, optimize_fuel

    with pytest.raises(ValueError, match="distance_miles"):
        optimize_fuel(Decimal("100"), [Station("invalid", progress, Decimal("3"))])


@pytest.mark.parametrize(
    "price",
    [Decimal("0"), Decimal("-1"), Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), 3.0],
)
def test_rejects_invalid_station_prices(price):
    from routing.optimizer import Station, optimize_fuel

    with pytest.raises(ValueError, match="price_per_gallon"):
        optimize_fuel(Decimal("100"), [Station("invalid", Decimal("0"), price)])


def _exhaustive_minimum_cost(distance_units, stations, initial_units):
    """Independent inventory DP: one fuel unit is 10 gallons / 100 miles.

    All generated distances and initial fuel are integral on this grid. An
    optimum exists on the same grid, so enumeration is exact for these cases.
    """
    prices_by_position = {}
    for _, position, price in stations:
        prices_by_position[position] = min(price, prices_by_position.get(position, price))
    inventories = {initial_units: Decimal("0")}
    previous_position = 0
    for position in sorted(set(prices_by_position) | {distance_units}):
        burned_units = position - previous_position
        arrivals = {
            fuel - burned_units: cost for fuel, cost in inventories.items() if fuel >= burned_units
        }
        if position == distance_units:
            return min(arrivals.values()) if arrivals else None
        inventories = {}
        price = prices_by_position[position]
        for fuel, cost in arrivals.items():
            for purchased_units in range(6 - fuel):
                after_purchase = fuel + purchased_units
                candidate_cost = cost + price * Decimal(purchased_units * 10)
                inventories[after_purchase] = min(
                    candidate_cost, inventories.get(after_purchase, candidate_cost)
                )
        previous_position = position
    raise AssertionError("The destination must be visited by the oracle")


def test_matches_exhaustive_inventory_oracle_for_many_small_routes():
    from routing.optimizer import InfeasibleRoute, Station, optimize_fuel

    rng = random.Random(20261207)
    for case_index in range(350):
        distance_units = rng.randrange(19)
        initial_units = rng.randrange(6)
        station_data = [
            (
                str(index),
                rng.randrange(distance_units + 1),
                Decimal(rng.randrange(1, 81)) / Decimal("10"),
            )
            for index in range(rng.randrange(10))
        ]
        expected_cost = _exhaustive_minimum_cost(distance_units, station_data, initial_units)
        stations = [
            Station(name, Decimal(position * 100), price) for name, position, price in station_data
        ]
        if expected_cost is None:
            with pytest.raises(InfeasibleRoute):
                optimize_fuel(Decimal(distance_units * 100), stations, Decimal(initial_units * 10))
            continue

        plan = optimize_fuel(Decimal(distance_units * 100), stations, Decimal(initial_units * 10))

        assert plan.total_cost == expected_cost, (
            f"Oracle disagreement in case {case_index}: {station_data}"
        )
        assert all(p.gallons > 0 for p in plan.purchases)
        assert all(
            0 <= p.arrival_fuel_gallons <= p.departure_fuel_gallons <= 50 for p in plan.purchases
        )
        assert sum((p.cost for p in plan.purchases), Decimal("0")) == plan.total_cost
        assert (
            Decimal(initial_units * 10)
            + sum((p.gallons for p in plan.purchases), Decimal("0"))
            - plan.fuel_consumed_gallons
            == plan.final_fuel_gallons
        )
