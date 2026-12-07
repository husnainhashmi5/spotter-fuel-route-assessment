"""Local corridor search and a lightweight US land-boundary check."""

import json
import math
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from routing.optimizer import Station

METERS_PER_MILE = 1609.344
EARTH_RADIUS_METERS = 6371008.8


@lru_cache(maxsize=1)
def _us_polygons():
    data = json.loads(
        (Path(__file__).resolve().parent.parent / "data/us_boundary.geojson").read_text()
    )
    polygons = []
    for feature in data["features"]:
        geometry = feature["geometry"]
        polygons.extend(
            geometry["coordinates"]
            if geometry["type"] == "MultiPolygon"
            else [geometry["coordinates"]]
        )
    return polygons


def _inside_ring(x, y, ring):
    inside = False
    previous = ring[-1]
    for current in ring:
        x1, y1 = previous
        x2, y2 = current
        if ((y1 > y) != (y2 > y)) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
        previous = current
    return inside


def is_in_usa(latitude, longitude):
    """Natural Earth 1:50m land mask; coastal/border points can need address input."""
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        return False
    return any(
        _inside_ring(longitude, latitude, polygon[0])
        and not any(_inside_ring(longitude, latitude, hole) for hole in polygon[1:])
        for polygon in _us_polygons()
    )


def corridor_stations(route, stations, corridor_miles=3):
    """Grid-index station projections, interpolated against provider road annotations.

    Used for candidate selection only. Final purchases use waypoint route legs.
    Every segment is considered near a station (rather than sparse route samples).
    """
    coords = route.geometry["coordinates"]
    if route.distance_meters == 0:
        return []
    mid_lat = sum(p[1] for p in coords) / len(coords)
    xscale = EARTH_RADIUS_METERS * math.cos(math.radians(mid_lat)) * math.pi / 180
    yscale = EARTH_RADIUS_METERS * math.pi / 180
    points = [(p[0] * xscale, p[1] * yscale) for p in coords]
    lengths = route.segment_distances_meters
    if len(lengths) != len(points) - 1 or not math.isclose(
        sum(lengths), route.distance_meters, rel_tol=0.002, abs_tol=10
    ):
        lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
        geometry_total = sum(lengths)
        if geometry_total == 0:
            raise ValueError("Positive road distance requires nondegenerate route geometry.")
        lengths = [d * route.distance_meters / geometry_total for d in lengths]
    cumulative = [0.0]
    for distance in lengths:
        cumulative.append(cumulative[-1] + distance)
    radius = corridor_miles * METERS_PER_MILE
    cell = max(radius, 1000)
    grid = {}
    for index, (a, b) in enumerate(zip(points, points[1:])):
        for gx in range(
            math.floor((min(a[0], b[0]) - radius) / cell),
            math.floor((max(a[0], b[0]) + radius) / cell) + 1,
        ):
            for gy in range(
                math.floor((min(a[1], b[1]) - radius) / cell),
                math.floor((max(a[1], b[1]) + radius) / cell) + 1,
            ):
                grid.setdefault((gx, gy), []).append(index)
    found = []
    for station in stations:
        x, y = station.longitude * xscale, station.latitude * yscale
        best = None
        for index in grid.get((math.floor(x / cell), math.floor(y / cell)), []):
            a, b = points[index], points[index + 1]
            dx, dy = b[0] - a[0], b[1] - a[1]
            denominator = dx * dx + dy * dy
            fraction = (
                max(0, min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / denominator))
                if denominator
                else 0
            )
            offset = math.hypot(x - a[0] - fraction * dx, y - a[1] - fraction * dy)
            if offset <= radius and (best is None or offset < best[0]):
                progress = cumulative[index] + lengths[index] * fraction
                best = (offset, progress)
        if best is not None:
            progress = min(best[1], route.distance_meters) / METERS_PER_MILE
            found.append(
                Station(str(station.opis_id), Decimal(str(progress)), station.price_per_gallon)
            )
    return sorted(found, key=lambda station: (station.distance_miles, station.id))
