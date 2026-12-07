"""Minimum-cost fuel purchases along a fixed route.

Stations are treated as points on the route. Road access and station detours
must already be reflected in their supplied distances. Starting fuel is owned
inventory; its unknown acquisition price is not included in purchase cost.
"""

from dataclasses import dataclass
from decimal import Decimal, localcontext

MPG = Decimal("10")
TANK_GALLONS = Decimal("50")
MAX_RANGE_MILES = Decimal("500")
ZERO = Decimal("0")


@dataclass(frozen=True)
class Station:
    id: str
    distance_miles: Decimal
    price_per_gallon: Decimal


@dataclass(frozen=True)
class Purchase:
    station_id: str
    distance_miles: Decimal
    gallons: Decimal
    price_per_gallon: Decimal
    cost: Decimal
    arrival_fuel_gallons: Decimal
    departure_fuel_gallons: Decimal


@dataclass(frozen=True)
class FuelPlan:
    purchases: list[Purchase]
    total_cost: Decimal
    fuel_consumed_gallons: Decimal
    final_fuel_gallons: Decimal


class InfeasibleRoute(ValueError):
    """The available stations cannot be reached with the supplied fuel."""


def _require_finite_decimal(value: Decimal, field: str) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError(f"{field} must be a finite Decimal")


def optimize_fuel(
    distance_miles: Decimal,
    stations: list[Station],
    initial_fuel_gallons: Decimal = TANK_GALLONS,
) -> FuelPlan:
    """Return minimum purchase cost for these stations on this fixed route.

    Fuel is divisible, prices are positive, and consumption is constant. At a
    station, buy only enough to reach the first cheaper station within range.
    If there is none, fill the tank, limited by the fuel needed to finish. This
    exchange argument gives the minimum cost, but does not minimize stop count
    among equal-cost plans or choose a globally optimal road route.

    Sorting costs O(n log n); a monotonic stack finds the next cheaper station
    and the fuel simulation both take O(n). No quantities are rounded here.
    """
    _require_finite_decimal(distance_miles, "distance_miles")
    _require_finite_decimal(initial_fuel_gallons, "initial_fuel_gallons")
    if distance_miles < ZERO:
        raise ValueError("distance_miles must be nonnegative")
    if not ZERO <= initial_fuel_gallons <= TANK_GALLONS:
        raise ValueError("initial_fuel_gallons must be between 0 and 50")

    for station in stations:
        _require_finite_decimal(station.distance_miles, "station.distance_miles")
        _require_finite_decimal(station.price_per_gallon, "station.price_per_gallon")
        if not ZERO <= station.distance_miles <= distance_miles:
            raise ValueError("station.distance_miles must lie within the route")
        if station.price_per_gallon <= ZERO:
            raise ValueError("station.price_per_gallon must be positive")

    # Enough places for the smallest fuel/price unit and the largest possible
    # sum. This keeps finite input arithmetic exact even when a caller has
    # lowered the thread's Decimal precision.
    distances = [distance_miles, *(station.distance_miles for station in stations)]
    fuel_exponent = min(
        initial_fuel_gallons.as_tuple().exponent,
        *(value.as_tuple().exponent - 1 for value in distances),
    )
    largest_distance = max(2, *(value.adjusted() for value in distances))
    smallest_price_exponent = min(
        (station.price_per_gallon.as_tuple().exponent for station in stations),
        default=0,
    )
    largest_price = max((station.price_per_gallon.adjusted() for station in stations), default=0)
    precision = max(
        28,
        largest_distance - fuel_exponent + 3,
        3 + largest_price + len(str(len(stations) + 1)) - fuel_exponent - smallest_price_exponent,
    )
    with localcontext() as context:
        context.prec = precision
        return _build_plan(distance_miles, stations, initial_fuel_gallons)


def _build_plan(
    distance_miles: Decimal,
    stations: list[Station],
    initial_fuel_gallons: Decimal,
) -> FuelPlan:
    # A more expensive station at the same position can never improve cost.
    ordered: list[Station] = []
    for station in sorted(stations, key=lambda s: (s.distance_miles, s.price_per_gallon, s.id)):
        if not ordered or station.distance_miles != ordered[-1].distance_miles:
            ordered.append(station)

    # The destination has no purchase, and its free sentinel price prevents
    # buying fuel that would be left over merely because the tank has space.
    ordered = [station for station in ordered if station.distance_miles < distance_miles]
    ordered.append(Station("", distance_miles, ZERO))

    next_cheaper: list[int | None] = [None] * len(ordered)
    stack: list[int] = []
    for index in range(len(ordered) - 1, -1, -1):
        while stack and ordered[stack[-1]].price_per_gallon >= ordered[index].price_per_gallon:
            stack.pop()
        if stack:
            next_cheaper[index] = stack[-1]
        stack.append(index)

    purchases: list[Purchase] = []
    total_cost = ZERO
    fuel = initial_fuel_gallons
    position = ZERO
    for index, station in enumerate(ordered):
        leg_fuel = (station.distance_miles - position) / MPG
        if leg_fuel > fuel:
            raise InfeasibleRoute(
                f"Cannot reach mile {station.distance_miles} from mile {position}: "
                f"need {leg_fuel} gallons, have {fuel}"
            )
        fuel -= leg_fuel
        position = station.distance_miles
        if index == len(ordered) - 1:
            break

        target_fuel = min(TANK_GALLONS, (distance_miles - position) / MPG)
        cheaper_index = next_cheaper[index]
        if cheaper_index is not None:
            cheaper_distance = ordered[cheaper_index].distance_miles - position
            if cheaper_distance <= MAX_RANGE_MILES:
                target_fuel = cheaper_distance / MPG
        gallons = max(ZERO, target_fuel - fuel)
        if gallons > ZERO:
            cost = gallons * station.price_per_gallon
            purchases.append(
                Purchase(
                    station_id=station.id,
                    distance_miles=position,
                    gallons=gallons,
                    price_per_gallon=station.price_per_gallon,
                    cost=cost,
                    arrival_fuel_gallons=fuel,
                    departure_fuel_gallons=fuel + gallons,
                )
            )
            fuel += gallons
            total_cost += cost

    return FuelPlan(
        purchases=purchases,
        total_cost=total_cost,
        fuel_consumed_gallons=distance_miles / MPG,
        final_fuel_gallons=fuel,
    )
