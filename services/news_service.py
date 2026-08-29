"""CNA RSS aggregation for the Magic Mirror news ticker."""

from __future__ import annotations

import calendar
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

import feedparser
import httpx

from .cache import ResilientCache


NEWS_CACHE_TTL_SECONDS = 4 * 60
MAX_NEWS_ITEMS = 20
CNA_RSS_FEEDS: dict[str, str] = {
    "政治": "https://feeds.feedburner.com/rsscna/politics",
    "產經證券": "https://feeds.feedburner.com/rsscna/finance",
    "科技": "https://feeds.feedburner.com/rsscna/technology",
    "生活": "https://feeds.feedburner.com/rsscna/lifehealth",
    "社會": "https://feeds.feedburner.com/rsscna/social",
    "地方": "https://feeds.feedburner.com/rsscna/local",
}


class NewsService:
    """Aggregate independently-fetched CNA feeds without returning article bodies."""

    def __init__(
        self,
        *,
        cache_ttl_seconds: int = NEWS_CACHE_TTL_SECONDS,
        http_client_factory: Callable[[], httpx.Client] | None = None,
    ) -> None:
        self._cache: ResilientCache[dict[str, Any]] = ResilientCache(cache_ttl_seconds)
        self._http_client_factory = http_client_factory or (
            lambda: httpx.Client(
                timeout=10.0,
                follow_redirects=True,
                headers={"User-Agent": "MagicMirrorRobot/1.0 (+local dashboard)"},
            )
        )

    def get_news(self) -> dict[str, Any]:
        try:
            cached = self._cache.get_or_refresh(self._fetch_news)
        except Exception:
            return {
                "news": [],
                "updated_at": _now_iso(),
                "is_stale": False,
                "status": "unavailable",
                "message": "新聞資料暫時無法取得。",
                "source": "中央社 CNA RSS",
            }

        payload = cached.value
        payload["is_stale"] = cached.is_stale
        if cached.is_stale:
            payload["status"] = "stale"
            payload["message"] = "資料更新延遲，顯示上一份成功新聞。"
        return payload

    def health_state(self) -> str:
        return self._cache.health_state()

    def _fetch_news(self) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        failures = 0
        with self._http_client_factory() as client:
            for category, url in CNA_RSS_FEEDS.items():
                try:
                    response = client.get(url)
                    response.raise_for_status()
                    parsed = feedparser.parse(response.content)
                    entries.extend(_feed_entries(parsed.entries, category))
                except Exception:
                    failures += 1

        news = _deduplicate_and_sort(entries)
        if not news:
            raise RuntimeError("所有中央社 RSS 分類都暫時無法取得")

        return {
            "news": news,
            "updated_at": _now_iso(),
            "is_stale": False,
            "status": "partial" if failures else "ok",
            "source": "中央社 CNA RSS",
        }


def _feed_entries(entries: list[Any], category: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for entry in entries:
        title = _clean_text(getattr(entry, "title", None) or entry.get("title"))
        link = _clean_text(getattr(entry, "link", None) or entry.get("link"))
        if not title or not link:
            continue
        published = _entry_timestamp(entry)
        result.append(
            {
                "title": title,
                "link": link,
                "published": published.isoformat() if published else None,
                "category": category,
                "source": "中央社",
                "_sort_timestamp": published.timestamp() if published else 0.0,
            }
        )
    return result


def _entry_timestamp(entry: Any) -> datetime | None:
    parsed = getattr(entry, "published_parsed", None) or entry.get("published_parsed")
    if parsed:
        return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)
    return None


def _deduplicate_and_sort(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen_titles: set[str] = set()
    seen_links: set[str] = set()
    ordered: list[dict[str, Any]] = []
    for entry in sorted(entries, key=lambda item: item["_sort_timestamp"], reverse=True):
        title_key = entry["title"].casefold()
        link_key = entry["link"]
        if title_key in seen_titles or link_key in seen_links:
            continue
        seen_titles.add(title_key)
        seen_links.add(link_key)
        entry.pop("_sort_timestamp", None)
        ordered.append(entry)
        if len(ordered) >= MAX_NEWS_ITEMS:
            break
    return ordered


def _clean_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned[:300] or None


def _now_iso() -> str:
    return datetime.now(ZoneInfo("Asia/Taipei")).isoformat()
