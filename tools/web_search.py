"""Real-time web search, URL reader/scraper, weather lookup, and Wikipedia summary."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

import httpx

from core.logger import get_logger
from tools import ToolDefinition, ToolRegistry

logger = get_logger("tools.web")

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}


def _search_tavily(query: str, api_key: str, max_results: int) -> list[dict[str, str]]:
    resp = httpx.post(
        "https://api.tavily.com/search",
        json={
            "api_key": api_key,
            "query": query,
            "max_results": max_results,
            "include_answer": False,
        },
        timeout=15.0,
    )
    resp.raise_for_status()
    data = resp.json()
    results = []
    for item in data.get("results", []):
        results.append(
            {
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("content", "")[:400],
            }
        )
    return results


def _search_ddgs(query: str, max_results: int) -> list[dict[str, str]]:
    try:
        from ddgs import DDGS
    except ImportError:
        from duckduckgo_search import DDGS  # type: ignore[no-redef]

    results: list[dict[str, str]] = []
    with DDGS() as ddgs:
        for item in ddgs.text(query, max_results=max_results):
            results.append(
                {
                    "title": item.get("title", ""),
                    "url": item.get("href") or item.get("url") or "",
                    "snippet": (item.get("body") or "")[:400],
                }
            )
    return results


def _extract_readable_text(html: str, max_chars: int = 6000) -> tuple[str, str]:
    """Extract page title and clean main body text from HTML."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        stripped = re.sub(r"<[^>]+>", " ", html)
        return "", re.sub(r"\s+", " ", stripped).strip()[:max_chars]

    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.string.strip() if soup.title and soup.title.string else ""
    for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav", "aside"]):
        tag.decompose()
    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+", " ", text)
    return title, text[:max_chars]


def register_web_tools(registry: ToolRegistry) -> None:
    """Register web search, webpage reader, weather, and Wikipedia tools."""
    settings = registry.settings
    memory = registry.memory

    def web_search(query: str, max_results: int = 0) -> dict[str, Any]:
        limit = max(1, min(10, max_results or settings.search_max_results))
        try:
            if settings.tavily_api_key:
                results = _search_tavily(query, settings.tavily_api_key, limit)
                provider = "tavily"
            else:
                results = _search_ddgs(query, limit)
                provider = "ddgs"
        except httpx.HTTPError as exc:
            return {"ok": False, "error": f"Network error during search (are you offline?): {exc}"}
        except ImportError:
            return {"ok": False, "error": "Install `ddgs` package or configure TAVILY_API_KEY."}
        except Exception as exc:
            return {"ok": False, "error": f"Web search failed: {exc}"}

        if not results:
            return {"ok": True, "provider": provider, "query": query, "results": [], "message": "No results found."}

        memory.cache_search_results(query, results)
        numbered = [
            {"index": i, **item} for i, item in enumerate(results, start=1)
        ]
        return {"ok": True, "provider": provider, "query": query, "results": numbered}

    def read_webpage(url: str, max_chars: int = 4500) -> dict[str, Any]:
        target_url = url.strip()
        if not target_url.startswith(("http://", "https://")):
            target_url = f"https://{target_url}"
        try:
            resp = httpx.get(target_url, headers=HTTP_HEADERS, follow_redirects=True, timeout=15.0)
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "")
            if "text/html" in content_type or "<html" in resp.text[:500].lower():
                title, text = _extract_readable_text(resp.text, max_chars=max(500, min(10000, max_chars)))
            else:
                title, text = "", resp.text[:max_chars]
            return {
                "ok": True,
                "url": str(resp.url),
                "title": title,
                "content": text,
            }
        except httpx.HTTPError as exc:
            return {"ok": False, "error": f"Could not fetch webpage '{target_url}': {exc}"}

    def get_weather(city: str = "") -> dict[str, Any]:
        target_city = city.strip() or str(memory.get_preference("home_city", settings.home_city))
        try:
            # Open-Meteo geocoding + forecast (fast, keyless, reliable)
            geo = httpx.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": target_city, "count": 1, "language": "en"},
                timeout=10.0,
            )
            geo.raise_for_status()
            places = geo.json().get("results") or []
            if not places:
                return {"ok": False, "error": f"City '{target_city}' not found."}

            place = places[0]
            lat, lon = place["latitude"], place["longitude"]
            resolved_name = ", ".join(
                p for p in [place.get("name"), place.get("country")] if p
            )
            wx = httpx.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
                    "daily": "temperature_2m_max,temperature_2m_min",
                    "timezone": "auto",
                    "forecast_days": 1,
                },
                timeout=10.0,
            )
            wx.raise_for_status()
            data = wx.json()
            curr = data.get("current", {})
            daily = data.get("daily", {})
            wmo_codes = {
                0: "Clear sky",
                1: "Mainly clear",
                2: "Partly cloudy",
                3: "Overcast",
                45: "Foggy",
                48: "Depositing rime fog",
                51: "Light drizzle",
                53: "Moderate drizzle",
                55: "Dense drizzle",
                61: "Slight rain",
                63: "Moderate rain",
                65: "Heavy rain",
                71: "Light snow",
                73: "Moderate snow",
                75: "Heavy snow",
                80: "Rain showers",
                95: "Thunderstorm",
            }
            code = curr.get("weather_code", -1)
            return {
                "ok": True,
                "location": resolved_name,
                "condition": wmo_codes.get(code, f"Code {code}"),
                "temperature_c": curr.get("temperature_2m"),
                "feels_like_c": curr.get("apparent_temperature"),
                "humidity_percent": curr.get("relative_humidity_2m"),
                "wind_kmh": curr.get("wind_speed_10m"),
                "high_c": (daily.get("temperature_2m_max") or [None])[0],
                "low_c": (daily.get("temperature_2m_min") or [None])[0],
            }
        except httpx.HTTPError as exc:
            return {"ok": False, "error": f"Weather lookup failed (check internet connection): {exc}"}

    def wiki_lookup(topic: str) -> dict[str, Any]:
        encoded = quote(topic.strip().replace(" ", "_"))
        try:
            resp = httpx.get(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}",
                headers={"User-Agent": "JarvisDesktopAssistant/1.0"},
                follow_redirects=True,
                timeout=10.0,
            )
            if resp.status_code == 404:
                return {"ok": False, "error": f"No Wikipedia article found for '{topic}'."}
            resp.raise_for_status()
            data = resp.json()
            return {
                "ok": True,
                "title": data.get("title", topic),
                "description": data.get("description", ""),
                "summary": (data.get("extract") or "")[:1200],
                "url": data.get("content_urls", {}).get("desktop", {}).get("page", ""),
            }
        except httpx.HTTPError as exc:
            return {"ok": False, "error": f"Wikipedia lookup failed: {exc}"}

    registry.register(
        ToolDefinition(
            name="web_search",
            description="Search the live internet for real-time news, prices, facts, scores, or links. Results are numbered and cached so open_search_result can open them.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query."},
                    "max_results": {"type": "integer", "description": "Number of results (1-10)."},
                },
                "required": ["query"],
            },
            handler=web_search,
        )
    )
    registry.register(
        ToolDefinition(
            name="read_webpage",
            description="Fetch and extract readable text from a specific webpage URL for summarization or Q&A.",
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to read."},
                    "max_chars": {"type": "integer", "description": "Maximum characters to extract.", "default": 4500},
                },
                "required": ["url"],
            },
            handler=read_webpage,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_weather",
            description="Get current weather and today's high/low for a city (defaults to user's saved home city).",
            parameters={
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "City name. Leave blank to use home city."}
                },
            },
            handler=get_weather,
        )
    )
    registry.register(
        ToolDefinition(
            name="wiki_lookup",
            description="Fetch a concise Wikipedia summary for a topic, person, place, or concept.",
            parameters={
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Wikipedia topic to look up."}
                },
                "required": ["topic"],
            },
            handler=wiki_lookup,
        )
    )
