import json
from unittest.mock import patch

import pytest
from django.core.cache import cache

from routing.providers import ProviderError


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()


def post(client, body):
    return client.post("/api/routes/", data=json.dumps(body), content_type="application/json")


@pytest.mark.django_db
@pytest.mark.parametrize(
    "body",
    [
        {},
        {"start": "Dallas, TX"},
        {"start": True, "finish": "LA"},
        {"start": "Dallas", "finish": "LA", "extra": 1},
        {"start": {"latitude": 43.6532, "longitude": -79.3832}, "finish": "Dallas"},
        {"start": {"latitude": float("nan"), "longitude": -96}, "finish": "Dallas"},
        {"start": "Dallas", "finish": "LA", "initial_fuel_gallons": 51},
        {"start": "Dallas", "finish": "LA", "initial_fuel_gallons": True},
        {"start": "Dallas", "finish": "LA", "initial_fuel_gallons": "NaN"},
    ],
)
def test_invalid_input_never_calls_providers(client, body):
    with patch("routing.views.Geocoder.geocode") as geocode:
        response = post(client, body)
    assert response.status_code == 400
    assert "error" in response.json()
    geocode.assert_not_called()


@pytest.mark.django_db
def test_provider_failure_is_stable_502(client):
    with patch("routing.views.Geocoder.geocode", side_effect=ProviderError("unavailable")):
        response = post(
            client, {"start": "123 Example Road, Dallas, TX", "finish": "Los Angeles, CA"}
        )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "provider_unavailable"


@pytest.mark.django_db
def test_malformed_json(client):
    response = client.post("/api/routes/", data="{bad", content_type="application/json")
    assert response.status_code == 400


@pytest.mark.django_db
def test_huge_coordinate_is_invalid_input(client):
    response = post(client, {"start": {"latitude": 10**500, "longitude": -96}, "finish": "Dallas"})
    assert response.status_code == 400


@pytest.mark.django_db
def test_coordinate_route_skips_geocoding(client):
    body = {
        "start": {"latitude": 32.7767, "longitude": -96.797},
        "finish": {"latitude": 30.2672, "longitude": -97.7431},
    }
    with (
        patch("routing.views.Geocoder.geocode") as geocode,
        patch("routing.views.plan_route", return_value={"metadata": {}}),
    ):
        response = post(client, body)
    assert response.status_code == 200
    geocode.assert_not_called()
    assert response.json()["metadata"]["geocoding_api_calls"] == 0


@pytest.mark.django_db
def test_known_city_route_skips_geocoding(client):
    with (
        patch("routing.views.Geocoder.geocode") as geocode,
        patch("routing.views.plan_route", return_value={"metadata": {}}) as plan,
    ):
        response = post(client, {"start": "Chicago, IL", "finish": "Los Angeles, CA"})
    assert response.status_code == 200
    geocode.assert_not_called()
    assert plan.call_args.args[0].label == "Chicago, IL, USA"
    assert response.json()["metadata"]["geocoding_api_calls"] == 0


@pytest.mark.django_db
def test_health_and_map(client):
    assert client.get("/api/health/").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/api/schema/").json()["openapi"] == "3.1.0"


def test_map_sends_origin_referrer_for_osm_tiles(client):
    response = client.get("/")
    # OSM requires a Referer on browser tile requests. Sending only the origin
    # identifies the site without disclosing page paths or query parameters.
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    html = response.content.decode()
    assert "https://tile.openstreetmap.org/{z}/{x}/{y}.png" in html
    assert "{s}.tile.openstreetmap.org" not in html
