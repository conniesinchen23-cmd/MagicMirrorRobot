"""Latest-available market data for the six Magic Mirror market cards."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import math
import re
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
import yfinance as yf

from .cache import ResilientCache


MARKET_CACHE_TTL_SECONDS = 45
YAHOO_SOURCE = "Yahoo Finance / yfinance"
TAIFEX_SOURCE = "TAIFEX OpenAPI"
TAIFEX_DAILY_FUTURES_URL = "https://openapi.taifex.com.tw/v1/DailyMarketReportFut"


@dataclass(frozen=True)
class MarketDefinition:
    """Stable metadata for an index data source."""

    key: str
    name: str
    symbol: str
    yahoo_symbol: str
    timezone: str


MARKETS: tuple[MarketDefinition, ...] = (
    MarketDefinition("TAIEX", "TAIEX 台灣加權指數", "^TWII", "^TWII", "Asia/Taipei"),
    MarketDefinition("S&P 500", "S&P 500", "^GSPC", "^GSPC", "America/New_York"),
    MarketDefinition("NASDAQ", "NASDAQ Composite", "^IXIC", "^IXIC", "America/New_York"),
    MarketDefinition("Dow Jones", "Dow Jones Industrial Average", "^DJI", "^DJI", "America/New_York"),
    MarketDefinition("SOX", "Philadelphia Semiconductor Index / SOX", "^SOX", "^SOX", "America/New_York"),
)

MARKET_TICKERS = {market.key: market.symbol for market in MARKETS}
TX_MARKET = MarketDefinition(
    "TX",
    "台指期近月 TX",
    "TX",
    "WTX&",
    "Asia/Taipei",
)


class MarketDataUnavailable(RuntimeError):
    """Raised only when no market source produced any usable value."""


class MarketService:
    """Fetch Yahoo intraday candles with a per-service cache and TX fallback."""

    def __init__(
        self,
        *,
        cache_ttl_seconds: int = MARKET_CACHE_TTL_SECONDS,
        ticker_factory: Callable[[str], Any] | None = None,
        http_client_factory: Callable[[], httpx.Client] | None = None,
        now: Callable[[ZoneInfo], datetime] | None = None,
    ) -> None:
        self._cache: ResilientCache[dict[str, Any]] = ResilientCache(cache_ttl_seconds)
        self._ticker_factory = ticker_factory or yf.Ticker
        self._http_client_factory = http_client_factory or (
            lambda: httpx.Client(timeout=12.0, follow_redirects=True)
        )
        self._now = now or (lambda zone: datetime.now(zone))

    def get_markets(self) -> dict[str, Any]:
        """Return six independent cards, never letting one failed market crash all."""

        try:
            cached = self._cache.get_or_refresh(self._fetch_all)
        except Exception as exc:
            return {
                "markets": [
                    _unavailable_market(market, str(exc)) for market in (*MARKETS, TX_MARKET)
                ],
                "updated_at": _iso_now("Asia/Taipei"),
                "cached_at": None,
                "is_stale": False,
                "status": "unavailable",
                "error": "市場資料暫時無法取得。",
            }

        payload = cached.value
        payload["cached_at"] = _iso_taipei(cached.cached_at)
        payload["is_stale"] = cached.is_stale
        if cached.is_stale:
            for market in payload["markets"]:
                if market.get("status") == "ok":
                    market["is_stale"] = True
            payload["status"] = "stale"
            payload["error"] = "資料更新延遲，顯示上一份成功資料。"
        return payload

    def health_state(self) -> str:
        return self._cache.health_state()

    def _fetch_all(self) -> dict[str, Any]:
        definitions = (*MARKETS, TX_MARKET)
        results: dict[str, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=len(definitions), thread_name_prefix="mirror-market") as pool:
            futures = {
                pool.submit(self._fetch_market, market): market.key for market in definitions
            }
            for future in as_completed(futures):
                key = futures[future]
                market = next(item for item in definitions if item.key == key)
                try:
                    results[key] = future.result()
                except Exception as exc:
                    results[key] = _unavailable_market(market, str(exc))

        ordered = [results[market.key] for market in definitions]
        if not any(entry["status"] == "ok" for entry in ordered):
            raise MarketDataUnavailable("所有市場資料來源暫時無法取得")

        return {
            "markets": ordered,
            "updated_at": _iso_now("Asia/Taipei"),
            "cached_at": None,
            "is_stale": False,
            "status": "ok",
            "source": "Yahoo Finance / yfinance; TAIFEX OpenAPI fallback for TX",
        }

    def _fetch_market(self, market: MarketDefinition) -> dict[str, Any]:
        if market.key == "TX":
            return self._fetch_tx_market()
        return self._fetch_yahoo_market(market)

    def _fetch_tx_market(self) -> dict[str, Any]:
        try:
            return self._fetch_yahoo_market(TX_MARKET, contract=None)
        except Exception as yahoo_error:
            try:
                return self._fetch_taifex_tx()
            except Exception as taifex_error:
                return _unavailable_market(
                    TX_MARKET,
                    f"Yahoo: {yahoo_error}; TAIFEX: {taifex_error}",
                )

    def _fetch_yahoo_market(
        self,
        market: MarketDefinition,
        *,
        contract: str | None = None,
    ) -> dict[str, Any]:
        ticker = self._ticker_factory(market.yahoo_symbol)
        intraday, interval = _load_intraday_history(ticker)
        try:
            daily = _load_daily_history(ticker)
        except MarketDataUnavailable:
            # A current intraday value is still useful if Yahoo temporarily
            # fails to provide the historical series needed for prior close.
            daily = pd.DataFrame()

        if intraday is not None:
            snapshot = _build_intraday_snapshot(
                market,
                intraday,
                interval=interval,
                daily=daily,
                now=self._now,
                source=YAHOO_SOURCE,
                contract=contract,
            )
            if snapshot is not None:
                return snapshot

        if daily.empty:
            raise MarketDataUnavailable("Yahoo 沒有可用的盤中或最近交易日日線資料")
        return _build_daily_snapshot(
            market,
            daily,
            now=self._now,
            source=YAHOO_SOURCE,
            contract=contract,
        )

    def _fetch_taifex_tx(self) -> dict[str, Any]:
        with self._http_client_factory() as client:
            response = client.get(
                TAIFEX_DAILY_FUTURES_URL,
                headers={"Accept": "application/json", "User-Agent": "MagicMirrorRobot/1.0"},
            )
            response.raise_for_status()
            payload = response.json()

        rows = _taifex_rows(payload)
        now = self._now(ZoneInfo("Asia/Taipei"))
        candidate_rows: list[tuple[str, dict[str, Any]]] = []
        for row in rows:
            if _text_value(row, "Contract", "商品代號", "契約") != "TX":
                continue
            contract = _text_value(
                row,
                "ContractMonth",
                "ContractMonth(Week)",
                "Contract Month",
                "到期月份(週別)",
                "到期月份",
            )
            if not re.fullmatch(r"\d{6}", contract or ""):
                continue
            if _number_value(row, "LastPrice", "Last", "最後成交價") is None:
                continue
            candidate_rows.append((contract, row))

        if not candidate_rows:
            raise MarketDataUnavailable("TAIFEX 沒有可用的 TX 正常月契約")

        current_contract = now.strftime("%Y%m")
        candidate_rows.sort(key=lambda item: item[0])
        contract, row = next(
            (item for item in candidate_rows if item[0] >= current_contract),
            candidate_rows[0],
        )
        price = _number_value(row, "LastPrice", "Last", "最後成交價")
        if price is None or price <= 0:
            raise MarketDataUnavailable("TAIFEX TX 最後成交價無效")

        change = _number_value(row, "Change", "漲跌價", "漲跌")
        previous_close = _number_value(row, "PreviousClose", "前一日收盤價")
        if previous_close is None and change is not None:
            previous_close = price - change
        change = change if change is not None else _difference(price, previous_close)
        change_percent = _number_value(row, "ChangePercent", "%", "漲跌%", "漲跌幅")
        if change_percent is None:
            change_percent = _percent(change, previous_close)

        trading_date = _normalise_trading_date(
            _text_value(row, "Date", "TradingDate", "交易日期")
        ) or now.date().isoformat()
        return _market_record(
            TX_MARKET,
            price=price,
            previous_close=previous_close,
            change=change,
            change_percent=change_percent,
            open_price=_number_value(row, "Open", "開盤價"),
            high=_number_value(row, "High", "最高價"),
            low=_number_value(row, "Low", "最低價"),
            volume=_number_value(row, "Volume", "TotalVolume", "*合計成交量", "成交量"),
            trading_date=trading_date,
            data_timestamp=f"{trading_date}T00:00:00+08:00",
            market_status="closed",
            is_current_trading_day=False,
            data_type="daily",
            interval="daily",
            source=TAIFEX_SOURCE,
            contract=contract,
        )


def _load_intraday_history(ticker: Any) -> tuple[pd.DataFrame | None, str | None]:
    """Try the requested intraday ladder without confusing daily data for live data."""

    for interval in ("1m", "2m", "5m"):
        try:
            frame = ticker.history(
                period="1d", interval=interval, auto_adjust=False, prepost=False
            )
            clean = _normalise_history(frame)
            if clean is not None:
                return clean, interval
        except Exception:
            # The daily fallback is an expected path when Yahoo's intraday
            # endpoint is closed, delayed, or temporarily unavailable.
            continue
    return None, None


def _load_daily_history(ticker: Any) -> pd.DataFrame:
    try:
        frame = ticker.history(period="10d", interval="1d", auto_adjust=False, prepost=False)
    except Exception as exc:
        raise MarketDataUnavailable(f"無法取得日線資料：{exc}") from exc
    clean = _normalise_history(frame)
    if clean is None:
        raise MarketDataUnavailable("日線資料沒有有效 Close")
    return clean


def _normalise_history(frame: Any) -> pd.DataFrame | None:
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    result = frame.copy()
    if isinstance(result.columns, pd.MultiIndex):
        result.columns = [str(column[0]) for column in result.columns]
    if "Close" not in result.columns:
        return None
    result = result.dropna(subset=["Close"])
    result = result[pd.to_numeric(result["Close"], errors="coerce") > 0]
    return result if not result.empty else None


def _build_intraday_snapshot(
    market: MarketDefinition,
    intraday: pd.DataFrame,
    *,
    interval: str | None,
    daily: pd.DataFrame,
    now: Callable[[ZoneInfo], datetime],
    source: str,
    contract: str | None,
) -> dict[str, Any] | None:
    zone = ZoneInfo(market.timezone)
    latest_timestamp = _index_datetime(intraday.index[-1], zone)
    today = now(zone).date()
    if latest_timestamp.date() != today:
        return None

    latest = intraday.iloc[-1]
    price = _series_number(latest, "Close")
    if price is None:
        return None
    previous_close = _previous_close(daily, market.timezone, latest_timestamp.date())
    change = _difference(price, previous_close)
    status = "open" if _looks_open(latest_timestamp, now(zone)) else "closed"
    return _market_record(
        market,
        price=price,
        previous_close=previous_close,
        change=change,
        change_percent=_percent(change, previous_close),
        open_price=_first_number(intraday, "Open"),
        high=_max_number(intraday, "High"),
        low=_min_number(intraday, "Low"),
        volume=_sum_number(intraday, "Volume"),
        trading_date=latest_timestamp.date().isoformat(),
        data_timestamp=latest_timestamp.isoformat(),
        market_status=status,
        is_current_trading_day=True,
        data_type="intraday",
        interval=interval,
        source=source,
        contract=contract,
    )


def _build_daily_snapshot(
    market: MarketDefinition,
    daily: pd.DataFrame,
    *,
    now: Callable[[ZoneInfo], datetime],
    source: str,
    contract: str | None,
) -> dict[str, Any]:
    latest = daily.iloc[-1]
    price = _series_number(latest, "Close")
    if price is None:
        raise MarketDataUnavailable("最近交易日日線 Close 無效")
    zone = ZoneInfo(market.timezone)
    timestamp = _index_datetime(daily.index[-1], zone)
    previous_close = _series_number(daily.iloc[-2], "Close") if len(daily) >= 2 else None
    change = _difference(price, previous_close)
    return _market_record(
        market,
        price=price,
        previous_close=previous_close,
        change=change,
        change_percent=_percent(change, previous_close),
        open_price=_series_number(latest, "Open"),
        high=_series_number(latest, "High"),
        low=_series_number(latest, "Low"),
        volume=_series_number(latest, "Volume"),
        trading_date=timestamp.date().isoformat(),
        data_timestamp=timestamp.isoformat(),
        market_status="closed",
        is_current_trading_day=False,
        data_type="daily",
        interval="1d",
        source=source,
        contract=contract,
    )


def _market_record(
    market: MarketDefinition,
    *,
    price: float | None,
    previous_close: float | None,
    change: float | None,
    change_percent: float | None,
    open_price: float | None,
    high: float | None,
    low: float | None,
    volume: float | None,
    trading_date: str | None,
    data_timestamp: str | None,
    market_status: str,
    is_current_trading_day: bool,
    data_type: str,
    interval: str | None,
    source: str,
    contract: str | None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "name": market.name,
        "symbol": market.symbol,
        "price": _round_number(price),
        "previous_close": _round_number(previous_close),
        "change": _round_number(change),
        "change_percent": _round_number(change_percent),
        "open": _round_number(open_price),
        "high": _round_number(high),
        "low": _round_number(low),
        "volume": _round_number(volume, digits=0),
        "trading_date": trading_date,
        "data_timestamp": data_timestamp,
        "updated_at": _iso_now("Asia/Taipei"),
        "market_status": market_status,
        "is_current_trading_day": is_current_trading_day,
        "data_type": data_type,
        "interval": interval,
        "source": source,
        "status": "ok",
        "is_stale": False,
    }
    if market.key == "TX":
        record["contract"] = contract
    return record


def _unavailable_market(market: MarketDefinition, detail: str) -> dict[str, Any]:
    record = _market_record(
        market,
        price=None,
        previous_close=None,
        change=None,
        change_percent=None,
        open_price=None,
        high=None,
        low=None,
        volume=None,
        trading_date=None,
        data_timestamp=None,
        market_status="unknown",
        is_current_trading_day=False,
        data_type="unavailable",
        interval=None,
        source=YAHOO_SOURCE if market.key != "TX" else f"{YAHOO_SOURCE}; {TAIFEX_SOURCE}",
        contract=None,
    )
    record["status"] = "unavailable"
    record["error"] = "市場資料暫時無法取得。"
    record["detail"] = " ".join(detail.split())[:240]
    return record


def _previous_close(daily: pd.DataFrame, timezone_name: str, trading_date: date) -> float | None:
    zone = ZoneInfo(timezone_name)
    for position in range(len(daily) - 1, -1, -1):
        candidate_date = _index_datetime(daily.index[position], zone).date()
        if candidate_date < trading_date:
            return _series_number(daily.iloc[position], "Close")
    return None


def _index_datetime(value: Any, zone: ZoneInfo) -> datetime:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize(zone)
    else:
        timestamp = timestamp.tz_convert(zone)
    return timestamp.to_pydatetime()


def _looks_open(last_timestamp: datetime, now: datetime) -> bool:
    """Use only a recent same-session tick as an open-market signal.

    It deliberately avoids guessing pre-market or after-hours.  Yahoo can be
    delayed, so a 35-minute threshold is conservative while still truthful.
    """

    return last_timestamp.date() == now.date() and timedelta(0) <= now - last_timestamp <= timedelta(minutes=35)


def _series_number(series: Any, column: str) -> float | None:
    try:
        return _finite_float(series.get(column))
    except AttributeError:
        return None


def _first_number(frame: pd.DataFrame, column: str) -> float | None:
    if column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    return _finite_float(values.iloc[0]) if not values.empty else None


def _max_number(frame: pd.DataFrame, column: str) -> float | None:
    if column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    return _finite_float(values.max()) if not values.empty else None


def _min_number(frame: pd.DataFrame, column: str) -> float | None:
    if column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    return _finite_float(values.min()) if not values.empty else None


def _sum_number(frame: pd.DataFrame, column: str) -> float | None:
    if column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    return _finite_float(values.sum()) if not values.empty else None


def _finite_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _difference(price: float | None, previous_close: float | None) -> float | None:
    if price is None or previous_close is None:
        return None
    return price - previous_close


def _percent(change: float | None, previous_close: float | None) -> float | None:
    if change is None or previous_close in (None, 0):
        return None
    return (change / previous_close) * 100


def _round_number(value: float | None, *, digits: int = 2) -> float | None:
    return round(value, digits) if value is not None else None


def _iso_now(timezone_name: str) -> str:
    return datetime.now(ZoneInfo(timezone_name)).isoformat()


def _iso_taipei(value: datetime) -> str:
    return value.astimezone(ZoneInfo("Asia/Taipei")).isoformat()


def _taifex_rows(payload: Any) -> Iterable[dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in ("data", "Data", "rows", "result"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                return [row for row in candidate if isinstance(row, dict)]
    return []


def _text_value(row: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = row.get(key)
        if value is not None:
            text = str(value).strip()
            if text and text not in {"-", "--", "N/A"}:
                return text
    return None


def _number_value(row: dict[str, Any], *keys: str) -> float | None:
    text = _text_value(row, *keys)
    if text is None:
        return None
    cleaned = text.replace(",", "").replace("%", "")
    if cleaned.startswith("▲"):
        cleaned = cleaned[1:]
    elif cleaned.startswith("▼"):
        cleaned = f"-{cleaned[1:]}"
    return _finite_float(cleaned)


def _normalise_trading_date(value: str | None) -> str | None:
    """Convert TAIFEX's YYYYMMDD value to the API's ISO date convention."""

    if value and re.fullmatch(r"\d{8}", value):
        return f"{value[:4]}-{value[4:6]}-{value[6:]}"
    return value
