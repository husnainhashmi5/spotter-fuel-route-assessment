from unittest.mock import patch

import httpx
import pytest
from django.core.cache import cache

from routing.providers import Coordinate, Geocoder, OSRMProvider, ProviderError


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()


def client_for(payload, status=200):
    return httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    )


def test_route_uses_one_call_and_reuses_cache():
    payload = {
        "code": "Ok",
        "waypoints": [
            {"distance": 1, "location": [-97, 32]},
            {"distance": 2, "location": [-96, 33]},
        ],
        "routes": [
            {
                "distance": 1000,
                "duration": 100,
                "geometry": {"type": "LineString", "coordinates": [[-97, 32], [-96, 33]]},
                "legs": [{"distance": 1000, "annotation": {"distance": [1000]}}],
            }
        ],
    }
    provider = OSRMProvider(client_for(payload))
    points = [Coordinate(32, -97), Coordinate(33, -96)]
    with patch("routing.providers.public_service_slot"):
        route = provider.route(points)
        again = provider.route(points)
    assert route.distance_meters == 1000
    assert route.legs_meters == [1000]
    assert again.geometry == route.geometry
    assert provider.external_calls == 1
    assert provider.cache_hits == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"code": "NoRoute"},
        {"code": "Ok", "routes": []},
        {"code": "Ok", "routes": [{"distance": -1}]},
    ],
)
def test_bad_route_is_provider_error(payload):
    with patch("routing.providers.public_service_slot"), pytest.raises(ProviderError):
        OSRMProvider(client_for(payload)).route([Coordinate(32, -97), Coordinate(33, -96)])


def test_network_timeout_is_provider_error():
    def timeout(request):
        raise httpx.ReadTimeout("timeout", request=request)

    client = httpx.Client(transport=httpx.MockTransport(timeout))
    with patch("routing.providers.public_service_slot"), pytest.raises(ProviderError):
        OSRMProvider(client).route([Coordinate(32, -97), Coordinate(33, -96)])


def test_text_geocoding_is_us_restricted_and_cached():
    payload = [
        {
            "lat": "32.7767",
            "lon": "-96.7970",
            "display_name": "Dallas, Texas",
            "address": {"country_code": "us"},
        }
    ]
    provider = Geocoder(client_for(payload))
    with patch("routing.providers.public_service_slot"):
        point = provider.geocode("Dallas, TX")
        assert provider.geocode("Dallas, TX") == point
    assert point.latitude == 32.7767
    assert provider.external_calls == 1
    assert provider.cache_hits == 1


def test_foreign_geocode_is_rejected():
    provider = Geocoder(
        client_for([{"lat": "43.65", "lon": "-79.38", "address": {"country_code": "ca"}}])
    )
    with patch("routing.providers.public_service_slot"), pytest.raises(ValueError, match="USA"):
        provider.geocode("Toronto")


@pytest.mark.parametrize(
    "payload",
    [
        [None],
        [{"address": None}],
        [{"lat": "999", "lon": "-96", "address": {"country_code": "us"}}],
        [{"lat": True, "lon": -96, "address": {"country_code": "us"}}],
    ],
)
def test_malformed_geocoder_response_is_provider_error(payload):
    with patch("routing.providers.public_service_slot"), pytest.raises(ProviderError):
        Geocoder(client_for(payload)).geocode("Dallas")


@pytest.mark.parametrize("snap_distance", [999999, float("nan"), -1])
def test_invalid_snapping_evidence_is_rejected(snap_distance):
    payload = {
        "code": "Ok",
        "waypoints": [
            {"distance": snap_distance, "location": [-97, 32]},
            {"distance": 2, "location": [-96, 33]},
        ],
        "routes": [
            {
                "distance": 1000,
                "duration": 100,
                "geometry": {"type": "LineString", "coordinates": [[-97, 32], [-96, 33]]},
                "legs": [{"distance": 1000, "annotation": {"distance": [1000]}}],
            }
        ],
    }
    with patch("routing.providers.public_service_slot"), pytest.raises(ProviderError):
        OSRMProvider(client_for(payload)).route([Coordinate(32, -97), Coordinate(33, -96)])


def test_upstream_huge_coordinate_is_provider_error():
    payload = {
        "code": "Ok",
        "routes": [{"geometry": {"type": "LineString", "coordinates": [[10**400, 32], [-96, 33]]}}],
    }
    with patch("routing.providers.public_service_slot"), pytest.raises(ProviderError):
        OSRMProvider(client_for(payload)).route([Coordinate(32, -97), Coordinate(33, -96)])
