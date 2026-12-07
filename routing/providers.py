"""Small cached adapters. Network calls are counted; no implicit retries."""

import fcntl
import hashlib
import json
import math
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from django.conf import settings
from django.core.cache import cache


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Coordinate:
    latitude: float
    longitude: float
    label: str = ""


@dataclass
class Route:
    geometry: dict
    distance_meters: float
    duration_seconds: float
    legs_meters: list[float]
    segment_distances_meters: list[float]


@contextmanager
def public_service_slot(service):
    """Serialize this host's public-service traffic and space it by >=1 second.

    For a multi-host deployment use a shared rate limiter and a dedicated provider.
    The lock is held only for rate spacing, never during the network request.
    """
    digest = hashlib.sha256(service.encode()).hexdigest()[:16]
    path = Path(tempfile.gettempdir()) / f"spotter-provider-{digest}.lock"
    with path.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.seek(0)
        previous = float(stream.read() or 0)
        delay = 1.05 - (time.time() - previous)
        if delay > 0:
            time.sleep(min(delay, 1.05))
        stream.seek(0)
        stream.truncate()
        stream.write(str(time.time()))
        stream.flush()
        fcntl.flock(stream, fcntl.LOCK_UN)
    yield


class CachedProvider:
    def __init__(self, client=None):
        self.client = client
        self.external_calls = 0
        self.cache_hits = 0

    def get_json(self, base, path, params):
        signature = json.dumps([base, path, params], sort_keys=True)
        key = "provider:v1:" + hashlib.sha256(signature.encode()).hexdigest()
        payload = cache.get(key)
        if payload is not None:
            self.cache_hits += 1
            return payload
        try:
            with public_service_slot(base):
                self.external_calls += 1
                kwargs = {
                    "params": params,
                    "timeout": settings.HTTP_TIMEOUT_SECONDS,
                    "headers": {"User-Agent": settings.HTTP_USER_AGENT},
                }
                if self.client is None:
                    response = httpx.get(base + path, **kwargs)
                else:
                    response = self.client.get(base + path, **kwargs)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError("The map provider is unavailable; please try again later.") from exc
        # Invalid responses are never cached by adapters (callers validate first).
        return payload

    def store_json(self, base, path, params, payload):
        signature = json.dumps([base, path, params], sort_keys=True)
        key = "provider:v1:" + hashlib.sha256(signature.encode()).hexdigest()
        cache.set(key, payload, settings.ROUTE_CACHE_SECONDS)


def _nonnegative(value):
    if isinstance(value, bool):
        raise ValueError("Invalid provider number")
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid provider number")
    return value


def _coordinate_pair(value):
    if (
        not isinstance(value, list)
        or len(value) != 2
        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in value)
    ):
        raise ValueError("Invalid coordinate pair")
    lon, lat = map(float, value)
    if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
        raise ValueError("Invalid coordinate pair")
    return lon, lat


def _separation_meters(a, b):
    # Spherical distance is sufficient to validate small provider snap offsets.
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    value = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 12742017.6 * math.asin(min(1, math.sqrt(value)))


class OSRMProvider(CachedProvider):
    def route(self, points):
        if not 2 <= len(points) <= 50:
            raise ProviderError("A route must contain between 2 and 50 waypoints.")
        coordinates = ";".join(f"{p.longitude:.6f},{p.latitude:.6f}" for p in points)
        path = f"/route/v1/driving/{coordinates}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "annotations": "distance",
            "steps": "false",
            "continue_straight": "false",
            "radiuses": ";".join("200" for _ in points),
        }
        base = settings.OSRM_BASE_URL
        payload = self.get_json(base, path, params)
        try:
            if payload.get("code") != "Ok":
                raise ValueError("No driving route found")
            raw = payload["routes"][0]
            geometry = raw["geometry"]
            if geometry["type"] != "LineString" or len(geometry["coordinates"]) < 2:
                raise ValueError("Invalid route geometry")
            coordinates = [_coordinate_pair(point) for point in geometry["coordinates"]]
            waypoints = payload["waypoints"]
            if len(waypoints) != len(points):
                raise ValueError("Invalid snapped waypoint count")
            snapped = []
            for original, waypoint in zip(points, waypoints):
                location = _coordinate_pair(waypoint["location"])
                if (
                    _nonnegative(waypoint["distance"]) > 200.5
                    or _separation_meters(location, (original.longitude, original.latitude)) > 201
                ):
                    raise ValueError("Waypoint is too far from its requested location")
                snapped.append(location)
            if (
                _separation_meters(coordinates[0], snapped[0]) > 5
                or _separation_meters(coordinates[-1], snapped[-1]) > 5
            ):
                raise ValueError("Geometry endpoints do not match snapped locations")
            legs = [_nonnegative(leg["distance"]) for leg in raw["legs"]]
            if len(legs) != len(points) - 1:
                raise ValueError("Invalid waypoint legs")
            total = _nonnegative(raw["distance"])
            if total > 0 and all(point == coordinates[0] for point in coordinates):
                raise ValueError("Degenerate route geometry")
            if abs(sum(legs) - total) > max(10, total * 0.001):
                raise ValueError("Inconsistent route distance")
            annotations = [
                _nonnegative(d)
                for leg in raw["legs"]
                for d in leg.get("annotation", {}).get("distance", [])
            ]
            result = Route(geometry, total, _nonnegative(raw["duration"]), legs, annotations)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            raise ProviderError("The routing provider returned no usable road route.") from exc
        self.store_json(base, path, params, payload)
        return result


class Geocoder(CachedProvider):
    """Endpoint searches only; never bulk-geocode the station dataset here."""

    def geocode(self, query):
        base = settings.GEOCODER_BASE_URL
        params = {
            "q": query,
            "format": "jsonv2",
            "countrycodes": "us",
            "addressdetails": 1,
            "limit": 1,
        }
        payload = self.get_json(base, "/search", params)
        try:
            if not isinstance(payload, list):
                raise ProviderError("The geocoder returned an invalid response.")
            if not payload:
                raise ValueError("Location not found in the USA.")
            raw = payload[0]
            if not isinstance(raw, dict) or not isinstance(raw.get("address"), dict):
                raise ProviderError("The geocoder returned an invalid response.")
            if raw["address"].get("country_code") != "us":
                raise ValueError("Both locations must be within the USA.")
            try:
                if isinstance(raw["lat"], bool) or isinstance(raw["lon"], bool):
                    raise ValueError("Boolean coordinates")
                lon, lat = _coordinate_pair([float(raw["lon"]), float(raw["lat"])])
            except (TypeError, ValueError, OverflowError) as exc:
                raise ProviderError("The geocoder returned invalid coordinates.") from exc
            label = raw.get("display_name", query)
            if not isinstance(label, str):
                raise ProviderError("The geocoder returned an invalid label.")
            point = Coordinate(lat, lon, label)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ProviderError("The geocoder returned an invalid response.") from exc
        self.store_json(base, "/search", params, payload)
        return point
