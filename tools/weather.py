import json
import re
import urllib.error
import urllib.parse
import urllib.request

WMO_DESCRIPTIONS = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "foggy",
    48: "foggy",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    80: "rain showers",
    81: "rain showers",
    82: "heavy rain showers",
    95: "thunderstorm",
}

def weather(
    city: str,
    country: str | None = None,
) -> dict:
    """
    Get the current weather for a city.

    Use this tool whenever the user asks about current weather,
    temperature, humidity, or weather conditions.

    Args:
        city: City name, for example "Buenos Aires".
        country: Optional country name, for example "Argentina".
    """

    return get_weather(city, country)

def _get_json(url: str, timeout: float = 8.0) -> dict:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "jarvis-assistant/1.0"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _describe_weather(code: int) -> str:
    return WMO_DESCRIPTIONS.get(code, "variable conditions")


def _geocode(city: str, country: str | None = None) -> dict | None:
    query = city if not country else f"{city}, {country}"
    params = urllib.parse.urlencode(
        {
            "name": query,
            "count": 1,
            "language": "en",
            "format": "json",
        }
    )
    data = _get_json(f"https://geocoding-api.open-meteo.com/v1/search?{params}")
    results = data.get("results") or []
    if not results:
        if country:
            return None
        params = urllib.parse.urlencode(
            {
                "name": city,
                "count": 1,
                "language": "en",
                "format": "json",
            }
        )
        data = _get_json(f"https://geocoding-api.open-meteo.com/v1/search?{params}")
        results = data.get("results") or []
    return results[0] if results else None


def get_weather(city: str, country: str | None = None) -> dict:
    location = _geocode(city, country)
    if location is None:
        raise LookupError(f"I couldn't find weather data for {city!r}.")

    params = urllib.parse.urlencode(
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code",
            "timezone": "auto",
        }
    )
    forecast = _get_json(f"https://api.open-meteo.com/v1/forecast?{params}")
    current = forecast.get("current") or {}

    place = location["name"]
    if location.get("admin1") and location["admin1"] != place:
        place = f"{place}, {location['admin1']}"
    if location.get("country"):
        place = f"{place}, {location['country']}"

    temp = current.get("temperature_2m")
    feels = current.get("apparent_temperature")
    humidity = current.get("relative_humidity_2m")
    code = int(current.get("weather_code", -1))
    conditions = _describe_weather(code)

    speech = f"It's {round(temp)} degrees in {location['name']}, {conditions}."
    detail_lines = [
        f"[tool:weather] {place}",
        f"  Temperature: {temp}°C (feels like {feels}°C)",
        f"  Humidity: {humidity}%",
        f"  Conditions: {conditions}",
        "  Source: Open-Meteo",
    ]

    return {
        "speech": speech,
        "detail": "\n".join(detail_lines),
        "location": place,
        "temperature_c": temp,
        "conditions": conditions,
    }
