"""JARVIS weather MCP server (OpenWeatherMap).

Run under stdio by the JARVIS core (app/services/mcp_client.py), or standalone:
    OPENWEATHER_API_KEY=... python mcp-servers/weather/server.py

Tools:
    get_current_weather(city)      — conditions right now
    get_forecast(city, days=1)     — daily high/low/summary for the next N days

Returns plain, speakable text (JARVIS reads it aloud).
"""
import json
import os
import sys

import httpx
from mcp.server.fastmcp import FastMCP

API_KEY = os.getenv("OPENWEATHER_API_KEY", "").strip()
DEFAULT_CITY = os.getenv("JARVIS_DEFAULT_CITY", "").strip()
UNITS = os.getenv("WEATHER_UNITS", "metric").strip().lower()

BASE = "https://api.openweathermap.org"

mcp = FastMCP("jarvis-weather")


def _api_get(path: str, params: dict) -> dict:
    """OpenWeatherMap GET with clean, speakable errors (never raw HTTP text)."""
    params = dict(params)
    params.setdefault("appid", API_KEY)
    try:
        r = httpx.get(f"{BASE}{path}", params=params, timeout=10)
    except httpx.HTTPError as e:
        raise ValueError("The weather service could not be reached (network problem).") from e
    if r.status_code == 401:
        raise ValueError("The weather API key was rejected. Please check OPENWEATHER_API_KEY, sir.")
    if r.status_code != 200:
        raise ValueError(f"The weather service returned an error (code {r.status_code}).")
    return r.json()


def _geocode(city: str) -> tuple[float, float, str]:
    data = _api_get("/geo/1.0/direct", {"q": city, "limit": 1})
    if not data:
        raise ValueError(f"City not found: {city}")
    return float(data[0]["lat"]), float(data[0]["lon"]), data[0]["name"]


def _describe(cod: int) -> str:
    return {
        200: "thunderstorm", 201: "thunderstorm", 210: "thunderstorm with lightning",
        300: "drizzle", 500: "light rain", 501: "rain", 502: "heavy rain",
        503: "showering rain", 600: "light snow", 601: "snow", 602: "heavy snow",
        701: "mist", 711: "fog", 741: "haze", 761: "squelch", 762: "sand",
        781: "tornado", 800: "clear skies", 801: "a few clouds",
        802: "scattered clouds", 803: "broken clouds", 804: "overcast clouds",
    }.get(cod, "mixed conditions")


@mcp.tool()
def get_current_weather(city: str = "") -> str:
    """Current weather: temperature, feels-like, humidity, wind, and conditions for a city."""
    if not API_KEY:
        raise ValueError("OpenWeatherMap API key is not configured (OPENWEATHER_API_KEY).")
    city = (city or DEFAULT_CITY or "").strip()
    if not city:
        raise ValueError("No city given and no default city is configured (JARVIS_DEFAULT_CITY).")
    lat, lon, name = _geocode(city)
    d = _api_get("/data/2.5/weather", {"lat": lat, "lon": lon, "units": UNITS})
    w = d["weather"][0]
    unit = "C" if UNITS == "metric" else "F"
    return (f"{name} right now: {w['main'].lower()}, {d['main']['temp']} degrees {unit}, "
            f"feels like {d['main']['feels_like']} degrees. "
            f"Humidity {d['main']['humidity']} percent, wind {d['wind']['speed']} meters per second.")


@mcp.tool()
def get_forecast(city: str = "", days: int = 1) -> str:
    """Daily forecast (high, low, conditions) for the next 1-5 days."""
    if not API_KEY:
        raise ValueError("OpenWeatherMap API key is not configured (OPENWEATHER_API_KEY).")
    city = (city or DEFAULT_CITY or "").strip()
    if not city:
        raise ValueError("No city given and no default city is configured (JARVIS_DEFAULT_CITY).")
    days = max(1, min(int(days or 1), 5))
    lat, lon, name = _geocode(city)
    d = _api_get("/data/2.5/forecast", {"lat": lat, "lon": lon, "units": UNITS})

    # Group the 3-hourly blocks into calendar days.
    from datetime import datetime, timezone
    by_day = {}
    for item in d.get("list", []):
        day = datetime.fromtimestamp(item["dt"], tz=timezone.utc).strftime("%A")
        slot = by_day.setdefault(day, {"tmin": 1e9, "tmax": -1e9, "desc": "", "date": ""})
        slot["tmin"] = min(slot["tmin"], item["main"]["temp_min"])
        slot["tmax"] = max(slot["tmax"], item["main"]["temp_max"])
        slot["desc"] = _describe(item["weather"][0]["id"])
        slot["date"] = item["dt_txt"][:10]

    unit = "C" if UNITS == "metric" else "F"
    lines = [f"{name} — next {days} day(s):"]
    for day, s in list(by_day.items())[:days]:
        lines.append(f"{day}: {s['desc']}, {round(s['tmin'])} to {round(s['tmax'])} degrees {unit}.")
    return "\n".join(lines) if lines else "No forecast data for that city."


if __name__ == "__main__":
    if len(sys.argv) > 1:
        # Standalone self-test: python mcp-servers/weather/server.py "Delhi"
        city = sys.argv[1]
        print(get_current_weather(city))
        print()
        print(get_forecast(city, 3))
    else:
        # No args = JARVIS core launched this: serve MCP over stdio.
        mcp.run()
