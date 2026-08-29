"""Offline tests for market, weather, and news dashboard services."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from services.market_service import MARKETS, MarketService
from services.news_service import _deduplicate_and_sort
from services.weather_service import WEATHER_CODES, WeatherService


TAIPEI = ZoneInfo("Asia/Taipei")


class _HistoryTicker:
    def __init__(self, *, intraday: pd.DataFrame, daily: pd.DataFrame) -> None:
        self.intraday = intraday
        self.daily = daily

    def history(self, *, period: str, interval: str, **_: object) -> pd.DataFrame:
        if period == "1d" and interval in {"1m", "2m", "5m"}:
            return self.intraday.copy()
        return self.daily.copy()


def test_intraday_market_uses_full_session_and_previous_daily_close() -> None:
    intraday = pd.DataFrame(
        {
            "Open": [100.0, 101.0, 103.0],
            "High": [102.0, 108.0, 105.0],
            "Low": [99.0, 100.0, 101.0],
            "Close": [101.0, 104.0, 103.0],
            "Volume": [10, 15, 20],
        },
        index=pd.DatetimeIndex(
            ["2026-08-28 09:00", "2026-08-28 09:01", "2026-08-28 09:02"],
            tz=TAIPEI,
        ),
    )
    daily = pd.DataFrame(
        {"Open": [95.0], "High": [101.0], "Low": [94.0], "Close": [100.0]},
        index=pd.DatetimeIndex(["2026-08-27"], tz=TAIPEI),
    )
    service = MarketService(
        ticker_factory=lambda _: _HistoryTicker(intraday=intraday, daily=daily),
        now=lambda _: datetime(2026, 8, 28, 9, 5, tzinfo=TAIPEI),
    )

    result = service._fetch_yahoo_market(MARKETS[0])

    assert result["price"] == 103.0
    assert result["open"] == 100.0
    assert result["high"] == 108.0
    assert result["low"] == 99.0
    assert result["previous_close"] == 100.0
    assert result["change"] == 3.0
    assert result["data_type"] == "intraday"
    assert result["interval"] == "1m"


def test_market_uses_recent_daily_row_when_intraday_is_empty() -> None:
    intraday = pd.DataFrame()
    daily = pd.DataFrame(
        {
            "Open": [90.0, 100.0],
            "High": [100.0, 110.0],
            "Low": [85.0, 98.0],
            "Close": [95.0, 105.0],
            "Volume": [200, 300],
        },
        index=pd.DatetimeIndex(["2026-08-26", "2026-08-27"], tz=TAIPEI),
    )
    service = MarketService(
        ticker_factory=lambda _: _HistoryTicker(intraday=intraday, daily=daily),
        now=lambda _: datetime(2026, 8, 29, 10, 0, tzinfo=TAIPEI),
    )

    result = service._fetch_yahoo_market(MARKETS[0])

    assert result["data_type"] == "daily"
    assert result["market_status"] == "closed"
    assert result["is_current_trading_day"] is False
    assert result["trading_date"] == "2026-08-27"
    assert result["previous_close"] == 95.0


class _FakeResponse:
    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return self.payload


class _FakeClient:
    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def __enter__(self) -> "_FakeClient":
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def get(self, *_: object, **__: object) -> _FakeResponse:
        return _FakeResponse(self.payload)


class _NoDataTicker:
    def history(self, **_: object) -> pd.DataFrame:
        return pd.DataFrame()


def test_tx_taifex_fallback_selects_normal_month_contract() -> None:
    taifex_rows = [
        {"Contract": "MTX", "ContractMonth": "202609", "LastPrice": "20000"},
        {
            "Contract": "TX",
            "ContractMonth(Week)": "202609",
            "Open": "25000",
            "High": "25150",
            "Low": "24800",
            "LastPrice": "25050",
            "Change": "200",
            "TotalVolume": "12345",
        },
        {"Contract": "TX", "ContractMonth": "202609W1", "LastPrice": "25040"},
    ]
    service = MarketService(
        ticker_factory=lambda _: _NoDataTicker(),
        http_client_factory=lambda: _FakeClient(taifex_rows),
        now=lambda _: datetime(2026, 8, 29, 10, 0, tzinfo=TAIPEI),
    )

    result = service._fetch_tx_market()

    assert result["symbol"] == "TX"
    assert result["contract"] == "202609"
    assert result["price"] == 25050.0
    assert result["previous_close"] == 24850.0
    assert result["source"] == "TAIFEX OpenAPI"


def test_weather_codes_are_user_friendly() -> None:
    assert WEATHER_CODES[0] == ("☀️", "晴天")
    assert WEATHER_CODES[61] == ("🌧️", "雨")
    assert WEATHER_CODES[95] == ("⛈️", "雷雨")


def test_weather_service_parses_six_locations_from_one_response() -> None:
    payload = [
        {
            "current": {
                "temperature_2m": 30.2,
                "relative_humidity_2m": 72,
                "apparent_temperature": 34.1,
                "weather_code": 2,
                "time": "2026-08-29T10:00",
            },
            "daily": {
                "temperature_2m_max": [32.0],
                "temperature_2m_min": [26.0],
                "precipitation_probability_max": [40],
            },
        }
        for _ in range(6)
    ]
    service = WeatherService(http_client_factory=lambda: _FakeClient(payload))

    result = service._fetch_weather()

    assert len(result["cities"]) == 6
    assert result["cities"][0]["weather_text"] == "多雲時晴"
    assert result["cities"][0]["rain_probability"] == 40


def test_news_deduplicates_titles_and_links_before_limiting() -> None:
    result = _deduplicate_and_sort(
        [
            {"title": "新消息", "link": "https://example.test/a", "_sort_timestamp": 3},
            {"title": "新消息", "link": "https://example.test/b", "_sort_timestamp": 2},
            {"title": "另一則", "link": "https://example.test/a", "_sort_timestamp": 1},
        ]
    )

    assert result == [{"title": "新消息", "link": "https://example.test/a"}]
