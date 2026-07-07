"""Geocoding of user input + walking routes for Going Home (spec §6, §7).

Route source: FOSSGIS OSRM foot profile (no API key). On any failure we degrade
to a straight-line corridor and say so — never silently (spec §7).
"""
import math

import requests
from geopy.geocoders import Nominatim

# Berlin sanity bounds — same as the pipeline (spec §4)
LAT_MIN, LAT_MAX, LON_MIN, LON_MAX = 52.3, 52.7, 13.0, 13.8

OSRM_URL = "https://routing.openstreetmap.de/routed-foot/route/v1/foot/{lon1},{lat1};{lon2},{lat2}"
# Photon (komoot) for autocomplete: free, OSM-based, typo-tolerant, and its
# usage terms allow search-as-you-type — Nominatim's policy explicitly does NOT.
PHOTON_URL = "https://photon.komoot.io/api/"

_geolocator = Nominatim(user_agent="finding_conan_going_home")
# Reused connection for autocomplete: a fresh TLS handshake to Photon costs
# ~1 s per request; a pooled session answers in ~250 ms (measured 2026-07-07).
_photon_session = requests.Session()
_photon_session.headers["User-Agent"] = "go-home-safe/1.0 (Berlin street-safety app)"


def geocode_berlin(text):
    """Resolve free-text input to (lat, lon, display_name) inside Berlin, else None."""
    loc = _geolocator.geocode(f"{text}, Berlin", timeout=10)
    if loc is None:
        return None
    if not (LAT_MIN <= loc.latitude <= LAT_MAX and LON_MIN <= loc.longitude <= LON_MAX):
        return "out_of_area"
    return loc.latitude, loc.longitude, loc.address


def photon_suggest(text, limit=6):
    """Berlin address suggestions for the search boxes: [(label, (lat, lon, label)), ...].

    Any failure returns [] — autocomplete must never break typing; the free-text
    Nominatim path still runs on submit.
    """
    if not text or len(text.strip()) < 3:
        return []
    try:
        # komoot's nginx 403s the default python-requests User-Agent (set on session)
        r = _photon_session.get(PHOTON_URL, timeout=5,
                                params={"q": text, "limit": limit, "lang": "de",
                                        "bbox": f"{LON_MIN},{LAT_MIN},{LON_MAX},{LAT_MAX}"})
        return parse_photon(r.json())
    except Exception:
        return []


def parse_photon(data):
    """Photon GeoJSON -> deduped [(label, (lat, lon, label)), ...] inside Berlin."""
    out, seen = [], set()
    for feat in data.get("features", []):
        props = feat.get("properties", {})
        lon, lat = (feat.get("geometry", {}).get("coordinates") or (None, None))[:2]
        if lat is None or not (LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX):
            continue
        name = props.get("name") or " ".join(
            p for p in (props.get("street"), props.get("housenumber")) if p)
        if not name:
            continue
        area = props.get("district") or props.get("city")
        label = f"{name}, {area}" if area and area != name else name
        if label in seen:
            continue
        seen.add(label)
        out.append((label, (lat, lon, label)))
    return out


def straight_corridor(start, end, n_points=30):
    """Fallback when routing is down: evenly interpolated straight line (lon,lat)."""
    (lat1, lon1), (lat2, lon2) = start, end
    return [(lon1 + (lon2 - lon1) * t / (n_points - 1),
             lat1 + (lat2 - lat1) * t / (n_points - 1)) for t in range(n_points)]


def walking_route(start, end):
    """Return (coords [(lon,lat)...], distance_m, fallback: bool).

    Tries OSRM foot routing; any failure (network, non-Ok, empty) → straight-line
    corridor with fallback=True so the UI can show the required notice.
    """
    (lat1, lon1), (lat2, lon2) = start, end
    try:
        r = requests.get(OSRM_URL.format(lon1=lon1, lat1=lat1, lon2=lon2, lat2=lat2),
                         params={"overview": "full", "geometries": "geojson"}, timeout=8)
        data = r.json()
        if data.get("code") == "Ok" and data.get("routes"):
            route = data["routes"][0]
            return route["geometry"]["coordinates"], route["distance"], False
    except Exception:
        pass
    coords = straight_corridor(start, end)
    dist = haversine_m(lat1, lon1, lat2, lon2)
    return coords, dist, True


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in meters (good enough at city scale)."""
    p = math.pi / 180
    a = (0.5 - math.cos((lat2 - lat1) * p) / 2
         + math.cos(lat1 * p) * math.cos(lat2 * p) * (1 - math.cos((lon2 - lon1) * p)) / 2)
    return 12_742_000 * math.asin(math.sqrt(a))
