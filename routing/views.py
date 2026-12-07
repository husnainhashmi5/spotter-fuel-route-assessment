import json
from decimal import Decimal, InvalidOperation

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_GET

from routing.data import data_quality_summary, get_candidate_stations
from routing.geometry import is_in_usa
from routing.locations import resolve_us_city
from routing.optimizer import InfeasibleRoute
from routing.planner import plan_route
from routing.providers import Coordinate, Geocoder, ProviderError


def error_response(code, message, status=400):
    return JsonResponse({"error": {"code": code, "message": message}}, status=status)


@ensure_csrf_cookie
@require_GET
def index(request):
    return render(request, "routing/index.html")


def _validate_location(value, field):
    if isinstance(value, str):
        value = " ".join(value.split())
        if not 2 <= len(value) <= 250:
            raise ValueError(f"{field} must contain 2 to 250 characters.")
        return value
    if isinstance(value, dict) and set(value) == {"latitude", "longitude"}:
        if any(
            isinstance(value[key], bool) or not isinstance(value[key], (int, float))
            for key in value
        ):
            raise ValueError(f"{field} coordinates must be numeric.")
        lat, lon = value["latitude"], value["longitude"]
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not is_in_usa(lat, lon):
            raise ValueError(
                f"{field} coordinates must be within the USA. "
                "For coastal or border locations, use a US address instead."
            )
        return Coordinate(lat, lon)
    raise ValueError(f"{field} must be a US address or an object with latitude and longitude.")


def _parse_input(request):
    if request.content_type != "application/json":
        raise ValueError("Content-Type must be application/json.")
    if int(request.META.get("CONTENT_LENGTH") or 0) > 8192:
        raise ValueError("Request body is too large.")
    try:
        if len(request.body) > 8192:
            raise ValueError("Request body is too large.")
        payload = json.loads(request.body)
    except RequestDataTooBig:
        raise ValueError("Request body is too large.") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("Request body must be valid JSON.") from None
    if not isinstance(payload, dict):
        raise ValueError("Request body must be a JSON object.")
    if set(payload) - {"start", "finish", "initial_fuel_gallons"}:
        raise ValueError("Allowed fields are start, finish, and initial_fuel_gallons.")
    if not {"start", "finish"} <= payload.keys():
        raise ValueError("Both start and finish are required.")
    start = _validate_location(payload["start"], "start")
    finish = _validate_location(payload["finish"], "finish")
    raw_fuel = payload.get("initial_fuel_gallons", 50)
    try:
        if isinstance(raw_fuel, bool) or not isinstance(raw_fuel, (int, float, str)):
            raise InvalidOperation
        if len(str(raw_fuel)) > 30:
            raise InvalidOperation
        fuel = Decimal(str(raw_fuel))
        if not fuel.is_finite() or not 0 <= fuel <= 50:
            raise InvalidOperation
        if fuel.as_tuple().exponent < -6:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        raise ValueError(
            "initial_fuel_gallons must be between 0 and 50 with at most 6 decimals."
        ) from None
    return start, finish, fuel


def _resolve_location(value, geocoder):
    if isinstance(value, Coordinate):
        return value
    city = resolve_us_city(value)
    return Coordinate(*city) if city else geocoder.geocode(value)


# A public stateless calculation API: no sessions, credentials or state changes.
# JSON-only bodies prevent cross-origin simple form requests. The map sends CSRF
# too, but CLI clients such as Postman can call this public endpoint directly.
@csrf_exempt
def routes(request):
    if request.method != "POST":
        response = error_response("method_not_allowed", "Use POST for route planning.", 405)
        response["Allow"] = "POST"
        return response
    try:
        start, finish, initial = _parse_input(request)
        geocoder = Geocoder()
        start = _resolve_location(start, geocoder)
        finish = _resolve_location(finish, geocoder)
        result = plan_route(start, finish, initial, get_candidate_stations())
        result["metadata"]["geocoding_api_calls"] = geocoder.external_calls
        result["metadata"]["provider_cache_hits"] = (
            result["metadata"].get("provider_cache_hits", 0) + geocoder.cache_hits
        )
        result["metadata"]["coverage"] = data_quality_summary()
        result["locations"] = {
            "start": {
                "latitude": start.latitude,
                "longitude": start.longitude,
                "label": start.label,
            },
            "finish": {
                "latitude": finish.latitude,
                "longitude": finish.longitude,
                "label": finish.label,
            },
        }
        return JsonResponse(result)
    except ValueError as exc:
        if isinstance(exc, InfeasibleRoute):
            return error_response("route_infeasible", str(exc), 422)
        return error_response("invalid_input", str(exc), 400)
    except ProviderError as exc:
        return error_response("provider_unavailable", str(exc), 502)


@require_GET
def health(request):
    return JsonResponse({"status": "ok", "coverage": data_quality_summary()})


@require_GET
def schema(request):
    location = {
        "oneOf": [
            {"type": "string", "minLength": 2, "maxLength": 250, "examples": ["Dallas, TX"]},
            {
                "type": "object",
                "required": ["latitude", "longitude"],
                "additionalProperties": False,
                "properties": {"latitude": {"type": "number"}, "longitude": {"type": "number"}},
            },
        ]
    }
    return JsonResponse(
        {
            "openapi": "3.1.0",
            "info": {"title": "US Fuel Route API", "version": "1.0.0"},
            "paths": {
                "/api/routes/": {
                    "post": {
                        "summary": "Plan a road-verified US route and fuel purchases",
                        "requestBody": {
                            "required": True,
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["start", "finish"],
                                        "additionalProperties": False,
                                        "properties": {
                                            "start": location,
                                            "finish": location,
                                            "initial_fuel_gallons": {
                                                "type": "number",
                                                "minimum": 0,
                                                "maximum": 50,
                                                "default": 50,
                                            },
                                        },
                                    }
                                }
                            },
                        },
                        "responses": {
                            "200": {
                                "description": "GeoJSON route, fuel_stops, summary and metadata"
                            },
                            "400": {"description": "Invalid input or location outside the USA"},
                            "422": {"description": "No range-safe plan with available stations"},
                            "502": {"description": "Routing/geocoding provider unavailable"},
                        },
                    }
                }
            },
        }
    )
