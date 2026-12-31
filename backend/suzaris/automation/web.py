"""Weather and encyclopedia lookups from public APIs that need no key."""

from __future__ import annotations

import httpx

from .platform_base import AutomationError

HEADERS = {"User-Agent": "SUZARIS-desktop-assistant/1.0"}
WEATHER = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "foggy", 48: "foggy with frost",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow",
    73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers", 82: "heavy showers",
    85: "snow showers", 86: "heavy snow showers", 95: "a thunderstorm", 96: "a thunderstorm with hail",
    99: "a thunderstorm with heavy hail",
}


async def _get(url: str, params: dict) -> dict:
    try:
        async with httpx.AsyncClient(timeout=10, headers=HEADERS, follow_redirects=True) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise AutomationError("I couldn't reach the online service for that. Check the connection.") from error


async def weather(place: str, units: str) -> dict:
    found = (await _get("https://geocoding-api.open-meteo.com/v1/search", {"name": place, "count": 1}))\
        .get("results")
    if not found:
        raise AutomationError(f"I couldn't find a place called {place}.")
    spot = found[0]
    imperial = units == "imperial"
    params = {
        "latitude": spot["latitude"], "longitude": spot["longitude"], "timezone": "auto", "forecast_days": 4,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "temperature_unit": "fahrenheit" if imperial else "celsius",
        "wind_speed_unit": "mph" if imperial else "kmh",
    }
    report = await _get("https://api.open-meteo.com/v1/forecast", params)
    now, daily = report["current"], report["daily"]
    return {
        "place": ", ".join(filter(None, (spot["name"], spot.get("country")))),
        "unit": "°F" if imperial else "°C",
        "temperature": round(now["temperature_2m"]),
        "feels_like": round(now["apparent_temperature"]),
        "humidity": now["relative_humidity_2m"],
        "wind": f"{round(now['wind_speed_10m'])} {'mph' if imperial else 'km/h'}",
        "sky": WEATHER.get(now["weather_code"], "unsettled"),
        "days": [
            {"date": date, "sky": WEATHER.get(code, "unsettled"), "high": round(high), "low": round(low),
             "rain_chance": rain}
            for date, code, high, low, rain in zip(
                daily["time"], daily["weather_code"], daily["temperature_2m_max"], daily["temperature_2m_min"],
                daily["precipitation_probability_max"])
        ],
    }


async def encyclopedia(topic: str) -> dict:
    api = "https://en.wikipedia.org/w/api.php"
    data = await _get(api, {
        "action": "query", "format": "json", "generator": "search", "gsrsearch": topic, "gsrlimit": 3,
        "prop": "extracts|info", "exintro": 1, "explaintext": 1, "exchars": 1200, "exlimit": 3, "inprop": "url",
    })
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 9))
    if not pages:
        raise AutomationError(f"I found no article about {topic}.")
    return {"articles": [{"title": p["title"], "summary": p.get("extract", ""), "url": p.get("fullurl", "")}
                         for p in pages]}
