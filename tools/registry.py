from tools.weather import get_weather


def weather(
    city: str,
    country: str | None = None,
) -> dict:
    """
    Get the current weather for a city.

    Use this tool whenever the user asks about weather,
    temperature, humidity, or current weather conditions.

    Args:
        city: City name, for example "Buenos Aires".
        country: Optional country name, for example "Argentina".

    Returns:
        Current weather information for the requested city.
    """

    return get_weather(city, country)
