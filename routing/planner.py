"""Compose local station selection with a bounded, road-verified itinerary."""

from decimal import ROUND_HALF_UP, Decimal

from routing.geometry import corridor_stations
from routing.optimizer import InfeasibleRoute, Station, optimize_fuel
from routing.providers import Coordinate, OSRMProvider

METERS_PER_MILE = Decimal("1609.344")
ASSUMPTIONS = [
    "50-gallon capacity, 10 miles per gallon, maximum 500 miles between fuel purchases.",
    "Starting fuel is owned inventory; its unknown purchase cost is excluded from trip fuel costs.",
    "US CSV prices are USD/gallon; duplicate station quotes use the minimum observed price.",
    "Purchases minimize cost for the returned route and included stations; "
    "this is not a global road-route optimum.",
    "Only stations with reliable coordinates participate; unlocated stations may be cheaper.",
    "Fuel stops are road-routed within the provider's 200-meter waypoint snapping radius.",
]


def rounded(value, places="0.01"):
    return str(Decimal(str(value)).quantize(Decimal(places), rounding=ROUND_HALF_UP))


def _miles(meters):
    return Decimal(str(meters)) / METERS_PER_MILE


def _road_meters(route):
    # Provider totals may be rounded independently; every actual road leg must
    # be consumed, including the final leg. Keep Decimal summation here.
    return sum((Decimal(str(meters)) for meters in route.legs_meters), Decimal(0))


def _verified_plan(route, selected, initial_fuel):
    progress = Decimal(0)
    verified_stations = []
    for station, meters in zip(selected, route.legs_meters):
        progress += _miles(meters)
        verified_stations.append(Station(str(station.opis_id), progress, station.price_per_gallon))
    return optimize_fuel(_miles(_road_meters(route)), verified_stations, initial_fuel)


def plan_route(start, finish, initial_fuel, stations, router=None):
    """One base-route call, one waypoint verification, at most one repair call.

    Candidate projection only guides selection. A success always uses provider
    road leg distances for capacity, consumption, purchases and displayed totals.
    """
    router = router or OSRMProvider()
    base = router.route([start, finish])
    base_miles = _miles(_road_meters(base))
    by_id = {str(station.opis_id): station for station in stations}
    candidates = []
    selected = []
    verified = base
    if base_miles <= initial_fuel * 10:
        fuel_plan = optimize_fuel(base_miles, [], initial_fuel)
    else:
        if not stations:
            raise InfeasibleRoute(
                "No stations with reliable coordinates are available for this trip."
            )
        candidates = corridor_stations(base, stations)
        try:
            proposed = optimize_fuel(base_miles, candidates, initial_fuel)
        except InfeasibleRoute as exc:
            raise InfeasibleRoute(
                "Located stations along this route cannot satisfy the fuel range. "
                "Try different endpoints or add reliable station coordinates."
            ) from exc
        selected = [by_id[purchase.station_id] for purchase in proposed.purchases]
        for attempt in range(2):
            if len(selected) > 48:
                raise InfeasibleRoute(
                    "The trip requires more stops than the routing provider supports."
                )
            waypoints = [start, *(Coordinate(s.latitude, s.longitude) for s in selected), finish]
            verified = router.route(waypoints)
            try:
                fuel_plan = _verified_plan(verified, selected, initial_fuel)
                break
            except InfeasibleRoute as exc:
                if attempt == 1:
                    raise InfeasibleRoute(
                        "Selected stations exceed the fuel range on actual roads."
                    ) from exc
                # One bounded repair: leave a 10% distance margin to account for
                # access roads, choose an alternate itinerary, then verify again.
                margin = Decimal("1.1")
                conservative = [
                    Station(s.id, s.distance_miles * margin, s.price_per_gallon) for s in candidates
                ]
                try:
                    repaired = optimize_fuel(base_miles * margin, conservative, initial_fuel)
                except InfeasibleRoute as repair_error:
                    raise InfeasibleRoute(
                        "No range-safe itinerary could be verified with the available stations."
                    ) from repair_error
                selected = [by_id[purchase.station_id] for purchase in repaired.purchases]
    purchases = []
    for purchase in fuel_plan.purchases:
        station = by_id[purchase.station_id]
        purchases.append(
            {
                "station_id": purchase.station_id,
                "name": station.name,
                "address": station.address,
                "city": station.city,
                "state": station.state,
                "latitude": station.latitude,
                "longitude": station.longitude,
                "coordinate_source": station.coordinate_source,
                "distance_miles": rounded(purchase.distance_miles),
                "gallons": rounded(purchase.gallons, "0.000001"),
                "price_per_gallon": str(purchase.price_per_gallon),
                "cost": rounded(purchase.cost),
                "arrival_fuel_gallons": rounded(purchase.arrival_fuel_gallons, "0.000001"),
                "departure_fuel_gallons": rounded(purchase.departure_fuel_gallons, "0.000001"),
            }
        )
    return {
        "route": {
            "type": "Feature",
            "geometry": verified.geometry,
            "properties": {
                "distance_miles": rounded(_miles(_road_meters(verified))),
                "base_distance_miles": rounded(base_miles),
            },
        },
        "fuel_stops": purchases,
        "summary": {
            "distance_miles": rounded(_miles(_road_meters(verified))),
            "duration_hours": rounded(Decimal(str(verified.duration_seconds)) / 3600),
            "total_fuel_cost_usd": rounded(fuel_plan.total_cost),
            "fuel_consumed_gallons": rounded(fuel_plan.fuel_consumed_gallons, "0.000001"),
            "fuel_purchased_gallons": rounded(
                sum((p.gallons for p in fuel_plan.purchases), Decimal(0)), "0.000001"
            ),
            "initial_fuel_gallons": rounded(initial_fuel, "0.000001"),
            "final_fuel_gallons": rounded(fuel_plan.final_fuel_gallons, "0.000001"),
            "stop_count": len(purchases),
        },
        # Some verified waypoints can require no purchase after recomputation;
        # keep them visible so geometry never silently includes unexplained visits.
        "route_waypoints": [
            {
                "station_id": str(s.opis_id),
                "name": s.name,
                "latitude": s.latitude,
                "longitude": s.longitude,
            }
            for s in selected
        ],
        "metadata": {
            "routing_api_calls": router.external_calls,
            "provider_cache_hits": router.cache_hits,
            "range_verified": True,
            "candidate_station_count": len(candidates),
            "assumptions": ASSUMPTIONS,
        },
    }
