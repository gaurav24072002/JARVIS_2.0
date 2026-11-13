"""JARVIS maps MCP server — distances, routes, and geocoding (keyless).

Run under stdio by the JARVIS core (app/services/mcp_client.py), or standalone:
    python mcp-servers/maps/server.py "Delhi" "Mumbai" drive

Tools:
    geocode(place)                          — latitude/longitude for a place name
    measure_distance(origin, destination,   — distance + travel time between two
                     mode)                        places (drive / bike / foot / flight)

Keyless by design:
    - Nominatim (OpenStreetMap)  for geocoding
    - OSRM public router         for road/bike/foot distances + route geometry
    - local Haversine            for "flight" (straight-line) distance

Every tool returns a JSON string: the executor parses it, speaks the `text`
field aloud, and forwards the coordinates/route to the dashboard's map widget.
"""
import json
import math
import os
import sys

import httpx
from mcp.server.fastmcp import FastMCP

# Nominatim + OSRM both require an identifiable User-Agent.
UA = os.getenv("MAPS_USER_AGENT", "JARVIS-butler/1.0 (personal assistant; +local)")
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OSRM = "https://router.project-osrm.org/route/v1/{profile}/{coords}"

mcp = FastMCP("jarvis-maps")


def _get(url: str, params: dict | None = None, timeout: int = 12) -> httpx.Response:
    headers = {"User-Agent": UA, "Accept": "application/json"}
    return httpx.get(url, params=params, headers=headers, timeout=timeout)


def _geocode(place: str) -> tuple[float, float, str]:
    place = (place or "").strip()
    if not place:
        raise ValueError("No place was named, sir — I cannot measure a distance to nothing.")
    r = _get(NOMINATIM, params={"q": place, "format": "jsonv2", "limit": 1})
    if r.status_code != 200:
        raise ValueError("The geocoder is unreachable at the moment, sir.")
    data = r.json()
    if not data:
        raise ValueError(f"I could not find a place called “{place}”, sir.")
    d = data[0]
    return float(d["lat"]), float(d["lon"]), d.get("display_name", place)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _route_osrm(lat1: float, lon1: float, lat2: float, lon2: float, profile: str):
    """Return {distance_km, duration_min, route} or None if OSRM is unavailable."""
    coords = f"{lon1},{lat1};{lon2},{lat2}"
    url = OSRM.format(profile=profile, coords=coords)
    r = _get(url, params={"overview": "full", "geometries": "geojson", "steps": "false"})
    if r.status_code != 200:
        return None
    data = r.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        return None
    route = data["routes"][0]
    return {
        "distance_km": route["distance"] / 1000.0,
        "duration_min": route["duration"] / 60.0,
        "route": route.get("geometry", {}).get("coordinates", []),
    }


def _mode_norm(mode: str) -> str:
    m = (mode or "").strip().lower()
    if m in ("flight", "fly", "air", "straight", "straight-line", "airline", "plane"):
        return "flight"
    if m in ("walk", "walking", "foot", "on foot", "pedestrian"):
        return "foot"
    if m in ("bike", "cycling", "cycle", "bicycle"):
        return "bike"
    # car / drive / vehicle / auto / road / bus / (default) all take the road.
    return "drive"


def _est_duration_min(km: float, mode: str) -> float:
    speeds = {"drive": 85.0, "foot": 4.8, "bike": 14.0, "flight": 640.0}
    return km / speeds[mode] * 60.0


def _downsample(route: list, max_pts: int = 500) -> list:
    """Keep `route` (a [lon, lat] list) under ~max_pts evenly spaced points.

    OSRM's `overview=full` geometry can carry thousands of vertices; the map
    looks identical with a few hundred, and the SSE frame stays small."""
    n = len(route)
    if n <= max_pts:
        return route
    step = (n - 1) / (max_pts - 1)
    out = [route[round(i * step)] for i in range(max_pts)]
    out[-1] = route[-1]  # always keep the true endpoint
    return out


def _fmt_km(km: float) -> str:
    if km < 1:
        return f"{int(round(km * 1000))} metres"
    return f"{km:,.0f} kilometres"


def _fmt_duration(mins: float) -> str:
    mins = int(round(mins))
    h, m = divmod(mins, 60)
    if h and m:
        return f"roughly {h} hours and {m} minutes"
    if h:
        return f"roughly {h} hours"
    return f"roughly {mins} minutes"


def _payload(text: str, mode: str, distance_km: float, duration_min: float,
             origin: dict, destination: dict, route: list) -> str:
    return json.dumps({
        "text": text,
        "mode": mode,
        "distance_km": round(distance_km, 1),
        "duration_min": round(duration_min, 1),
        "origin": origin,
        "destination": destination,
        "route": route,
    })


@mcp.tool()
def geocode(place: str) -> str:
    """Geocode a place name into latitude/longitude (for maps)."""
    lat, lon, label = _geocode(place)
    pt = {"label": label, "lat": lat, "lon": lon}
    return _payload(f"{label} — located.", "drive", 0.0, 0.0, pt, pt, [])


@mcp.tool()
def measure_distance(origin: str, destination: str, mode: str = "drive") -> str:
    """Distance and travel time between two places. mode: drive|bike|foot|flight."""
    olat, olon, olabel = _geocode(origin)
    dlat, dlon, dlabel = _geocode(destination)
    origin_pt = {"label": olabel, "lat": olat, "lon": olon}
    dest_pt = {"label": dlabel, "lat": dlat, "lon": dlon}
    # Spoken text uses the user's own (short) names — the full OSM display
    # names are kept for the map pins, but they are clunky to hear aloud.
    osay = (origin or "").strip() or olabel
    dsay = (destination or "").strip() or dlabel
    m = _mode_norm(mode)
    line_km = _haversine_km(olat, olon, dlat, dlon)

    if m == "flight":
        distance_km, duration_min = line_km, _est_duration_min(line_km, "flight")
        route = [[olon, olat], [dlon, dlat]]
        text = (f"{osay} to {dsay} is about {_fmt_km(line_km)} in a straight line — "
                f"a roughly {duration_min / 60.0:.1f}-hour flight, sir.")
        return _payload(text, "flight", distance_km, duration_min, origin_pt, dest_pt, route)

    # Road-based (drive / bike / foot): ask OSRM, fall back to an estimate.
    road = _route_osrm(olat, olon, dlat, dlon, m)
    if road:
        distance_km = road["distance_km"]
        duration_min = road["duration_min"]
        route = _downsample(road["route"]) or [[olon, olat], [dlon, dlat]]
    else:
        distance_km = line_km * 1.3
        duration_min = _est_duration_min(distance_km, m)
        route = [[olon, olat], [dlon, dlat]]

    verb = {"drive": "by road", "foot": "on foot", "bike": "by bike"}[m]
    text = (f"{osay} to {dsay} is about {_fmt_km(distance_km)} {verb}, "
            f"{_fmt_duration(duration_min)}, sir.")
    return _payload(text, m, distance_km, duration_min, origin_pt, dest_pt, route)


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        # Standalone self-test: python mcp-servers/maps/server.py "Delhi" "Mumbai" [mode]
        mode = sys.argv[3] if len(sys.argv) > 3 else "drive"
        print(measure_distance(sys.argv[1], sys.argv[2], mode))
    else:
        # No args = JARVIS core launched this: serve MCP over stdio.
        mcp.run()
