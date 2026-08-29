"""Open-Meteo weather data for Taiwan's six municipalities."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx

from .cache import ResilientCache


WEATHER_CACHE_TTL_SECONDS = 10 * 60
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
CITIES: tuple[tuple[str, float, float], ...] = (
    ("台北市", 25.0330, 121.5654),
    ("新北市", 25.0120, 121.4657),
    ("桃園市", 24.9937, 121.3010),
    ("台中市", 24.1477, 120.6736),
    ("台南市", 22.9997, 120.2270),
    ("高雄市", 22.6273, 120.3014),
)

WEATHER_CODES: dict[int, tuple[str, str]] = {
    0: ("☀️", "晴天"),
    1: ("🌤️", "晴時多雲"),
    2: ("⛅", "多雲時晴"),
    3: ("☁️", "多雲"),
    45: ("🌫️", "霧"),
    48: ("🌫️", "霧淞"),
    51: ("🌦️", "毛毛雨"),
    53: ("🌦️", "毛毛雨"),
    55: ("🌧️", "強毛毛雨"),
    56: ("🌧️", "凍毛毛雨"),
    57: ("🌧️", "強凍毛毛雨"),
    61: ("🌧️", "雨"),
    63: ("🌧️", "中雨"),
    65: ("🌧️", "大雨"),
    66: ("🌧️", "凍雨"),
    67: ("🌧️", "強凍雨"),
    71: ("❄️", "小雪"),
    73: ("❄️", "中雪"),
    75: ("❄️", "大雪"),
    77: ("❄️", "冰粒"),
    80: ("🌦️", "陣雨"),
    81: ("🌧️", "強陣雨"),
    82: ("🌧️", "豪雨"),
    85: ("🌨️", "陣雪"),
    86: ("🌨️", "強陣雪"),
    95: ("⛈️", "雷雨"),
    96: ("⛈️", "雷雨伴冰雹"),
    99: ("⛈️", "強雷雨伴冰雹"),
}


class WeatherService:
    """Fetch all six locations in one Open-Meteo request."""

    def __init__(
        self,
        *,
        cache_ttl_seconds: int = WEATHER_CACHE_TTL_SECONDS,
        http_client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        self._cache: ResilientCache[dict[str, Any]] = ResilientCache(cache_ttl_seconds)
        self._http_client_factory = http_client_factory or (
            lambda: httpx.Client(timeout=12.0, follow_redirects=True)
        )

    def get_weather(self) -> dict[str, Any]:
        try:
            cached = self._cache.get_or_refresh(self._fetch_weather)
        except Exception:
            return {
                "cities": [],
                "updated_at": _now_iso(),
                "is_stale": False,
                "status": "unavailable",
                "message": "天氣資料暫時無法取得。",
                "source": "Open-Meteo",
            }

        payload = cached.value
        payload["is_stale"] = cached.is_stale
        if cached.is_stale:
            payload["status"] = "stale"
            payload["message"] = "資料更新延遲，顯示上一份成功天氣資料。"
        return payload

    def health_state(self) -> str:
        return self._cache.health_state()

    def _fetch_weather(self) -> dict[str, Any]:
        params = {
            "latitude": ",".join(str(city[1]) for city in CITIES),
            "longitude": ",".join(str(city[2]) for city in CITIES),
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "Asia/Taipei",
            "forecast_days": 1,
        }
        with self._http_client_factory() as client:
            response = client.get(OPEN_METEO_URL, params=params)
            response.raise_for_status()
            raw = response.json()

        rows = raw if isinstance(raw, list) else [raw]
        if len(rows) != len(CITIES):
            raise RuntimeError("Open-Meteo 回傳城市數量不完整")

        cities: list[dict[str, Any]] = []
        for (city, _, _), row in zip(CITIES, rows, strict=True):
            if not isinstance(row, dict):
                raise RuntimeError("Open-Meteo 回傳格式不正確")
            current = row.get("current") or {}
            daily = row.get("daily") or {}
            code = _integer(current.get("weather_code"))
            icon, text = WEATHER_CODES.get(code, ("🌤️", "天氣資訊"))
            cities.append(
                {
                    "city": city,
                    "temperature": _number(current.get("temperature_2m")),
                    "humidity": _integer(current.get("relative_humidity_2m")),
                    "apparent_temperature": _number(current.get("apparent_temperature")),
                    "weather_code": code,
                    "weather_icon": icon,
                    "weather_text": text,
                    "temp_max": _daily_number(daily, "temperature_2m_max"),
                    "temp_min": _daily_number(daily, "temperature_2m_min"),
                    "rain_probability": _daily_integer(daily, "precipitation_probability_max"),
                    "data_timestamp": current.get("time"),
                    "updated_at": _now_iso(),
                }
            )

        return {
            "cities": cities,
            "updated_at": _now_iso(),
            "is_stale": False,
            "status": "ok",
            "source": "Open-Meteo Forecast API",
        }


def _daily_number(daily: dict[str, Any], key: str) -> float | None:
    values = daily.get(key)
    return _number(values[0] if isinstance(values, list) and values else None)


def _daily_integer(daily: dict[str, Any], key: str) -> int | None:
    values = daily.get(key)
    return _integer(values[0] if isinstance(values, list) and values else None)


def _number(value: Any) -> float | None:
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _now_iso() -> str:
    return datetime.now(ZoneInfo("Asia/Taipei")).isoformat()
