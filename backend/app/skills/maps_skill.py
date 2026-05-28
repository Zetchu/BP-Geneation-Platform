"""
Maps skill — Google Places API.

For B2C / location-dependent BPs (real estate, retail, food, services),
the entrepreneur agent needs to scan the actual physical competitive
landscape. This skill exposes:

  - search_places_nearby(query, address_or_latlng, radius_m)
    → list of competing businesses near a location
  - get_place_details(place_id)
    → richer record (phone, website, hours, popularity)

Design notes:
  - We accept a freeform address string for convenience and geocode it
    server-side via Google Geocoding (one extra API call). Caller can
    also pass "lat,lng" directly to skip the geocode.
  - All calls are budget-counted by the maps quota; geocode counts as a
    maps call (it's the same billing surface).
  - Same fail-soft contract as web search: missing key → explicit error.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import settings
from app.services.search_budget_service import get_search_budget_service

logger = logging.getLogger(__name__)

GEOCODE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
NEARBY_URL = "https://maps.googleapis.com/maps/api/place/nearbysearch/json"
TEXT_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

# matches "lat,lng" — accept loose whitespace
_LATLNG_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class MapsError(Exception):
    """Surfaced upward to the tool wrapper as a clean error string."""


async def _check_budget(actor_key: str) -> None:
    allowed, used, limit = await get_search_budget_service().check_and_increment(
        actor_key=actor_key, kind="maps"
    )
    if not allowed:
        raise MapsError(
            f"Maps budget exhausted today ({used}/{limit} calls). Try tomorrow."
        )


async def _geocode(address: str, api_key: str) -> Tuple[float, float, str]:
    """Geocode a freeform address. Returns (lat, lng, formatted_address)."""
    try:
        async with httpx.AsyncClient(timeout=20.0) as c:
            r = await c.get(GEOCODE_URL, params={"address": address, "key": api_key})
        body = r.json()
    except httpx.HTTPError as e:
        raise MapsError(f"Geocoding network error: {e}") from e
    except ValueError as e:
        raise MapsError(f"Geocoding parse error: {e}") from e

    status = body.get("status")
    if status != "OK" or not body.get("results"):
        raise MapsError(
            f"Geocoding failed for '{address}' (status={status})."
        )
    top = body["results"][0]
    loc = top.get("geometry", {}).get("location", {})
    lat = loc.get("lat")
    lng = loc.get("lng")
    if lat is None or lng is None:
        raise MapsError(f"Geocoding returned no coords for '{address}'.")
    return float(lat), float(lng), top.get("formatted_address", address)


async def search_places_nearby(
    actor_key: str,
    query: str,
    address_or_latlng: str,
    radius_m: int = 5000,
    max_results: int = 10,
) -> Dict[str, Any]:
    """Search for places near a location. Returns
    `{location: {lat,lng,address}, results: [...]}`.

    Uses Nearby Search when the query is short (< 30 chars) and a keyword
    works; falls back to Text Search for richer queries (e.g. "specialty
    coffee with outdoor seating").
    """
    api_key = settings.google_places_api_key
    if not api_key:
        raise MapsError(
            "Maps search is not configured (GOOGLE_PLACES_API_KEY missing). "
            "Ask the user for the addresses they want to compare."
        )
    if not query or not query.strip():
        raise MapsError("Empty query.")
    if not address_or_latlng or not address_or_latlng.strip():
        raise MapsError("Empty address.")

    await _check_budget(actor_key)

    # Resolve location → (lat, lng)
    m = _LATLNG_RE.match(address_or_latlng)
    if m:
        lat, lng = float(m.group(1)), float(m.group(2))
        formatted = f"{lat},{lng}"
    else:
        # Geocoding is itself a paid call → second budget tick
        await _check_budget(actor_key)
        lat, lng, formatted = await _geocode(address_or_latlng, api_key)

    # Choose endpoint
    use_text = len(query) > 30 or any(w in query.lower() for w in ("with ", "near ", "best "))
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            if use_text:
                r = await c.get(
                    TEXT_URL,
                    params={
                        "query": f"{query} near {formatted}",
                        "location": f"{lat},{lng}",
                        "radius": radius_m,
                        "key": api_key,
                    },
                )
            else:
                r = await c.get(
                    NEARBY_URL,
                    params={
                        "keyword": query,
                        "location": f"{lat},{lng}",
                        "radius": radius_m,
                        "key": api_key,
                    },
                )
        body = r.json()
    except httpx.HTTPError as e:
        raise MapsError(f"Maps search network error: {e}") from e
    except ValueError as e:
        raise MapsError(f"Maps search parse error: {e}") from e

    status = body.get("status")
    if status not in ("OK", "ZERO_RESULTS"):
        raise MapsError(f"Maps API status={status}: {body.get('error_message','')}")

    results: List[Dict[str, Any]] = []
    for p in (body.get("results") or [])[:max_results]:
        results.append(
            {
                "place_id": p.get("place_id"),
                "name": p.get("name"),
                "address": p.get("vicinity") or p.get("formatted_address"),
                "rating": p.get("rating"),
                "user_ratings_total": p.get("user_ratings_total"),
                "price_level": p.get("price_level"),
                "types": p.get("types", [])[:5],
                "lat": (p.get("geometry") or {}).get("location", {}).get("lat"),
                "lng": (p.get("geometry") or {}).get("location", {}).get("lng"),
            }
        )
    return {
        "location": {"lat": lat, "lng": lng, "address": formatted},
        "results": results,
    }


async def get_place_details(actor_key: str, place_id: str) -> Dict[str, Any]:
    """Drill in on a specific place — phone, website, hours, popularity."""
    api_key = settings.google_places_api_key
    if not api_key:
        raise MapsError(
            "Maps is not configured (GOOGLE_PLACES_API_KEY missing)."
        )
    if not place_id:
        raise MapsError("Empty place_id.")

    await _check_budget(actor_key)

    fields = ",".join(
        [
            "name",
            "formatted_address",
            "international_phone_number",
            "website",
            "rating",
            "user_ratings_total",
            "price_level",
            "opening_hours",
            "types",
            "url",
            "business_status",
        ]
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.get(
                DETAILS_URL,
                params={"place_id": place_id, "fields": fields, "key": api_key},
            )
        body = r.json()
    except httpx.HTTPError as e:
        raise MapsError(f"Place details network error: {e}") from e
    except ValueError as e:
        raise MapsError(f"Place details parse error: {e}") from e

    status = body.get("status")
    if status != "OK":
        raise MapsError(
            f"Place details status={status}: {body.get('error_message','')}"
        )
    res = body.get("result", {})
    hours = (res.get("opening_hours") or {}).get("weekday_text") or []
    return {
        "place_id": place_id,
        "name": res.get("name"),
        "address": res.get("formatted_address"),
        "phone": res.get("international_phone_number"),
        "website": res.get("website"),
        "rating": res.get("rating"),
        "user_ratings_total": res.get("user_ratings_total"),
        "price_level": res.get("price_level"),
        "opening_hours_weekday_text": hours,
        "types": res.get("types", [])[:5],
        "google_maps_url": res.get("url"),
        "business_status": res.get("business_status"),
    }
