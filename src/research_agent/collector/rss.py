"""RSS / Atom フィードの取得と解析。

「取得（ネットワーク）」と「解析（データ変換）」を別の関数に分けている。
解析側はネットワークなしでテストできる。
"""

from __future__ import annotations

import calendar
import logging
from datetime import datetime, timedelta, timezone

import feedparser
import requests

from research_agent.collector.normalize import article_id, canonicalize_url, clean_text
from research_agent.models import Article, SourceConfig

logger = logging.getLogger(__name__)


class FeedError(Exception):
    """フィードの取得・解析に失敗したことを表すエラー。"""


def fetch_feed(session: requests.Session, url: str, timeout: float) -> bytes:
    """フィードの生データ（バイト列）を取得する。"""
    try:
        response = session.get(url, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as e:
        raise FeedError(f"取得に失敗: {e}") from e
    return response.content


def _entry_datetime(entry) -> datetime | None:
    """エントリの公開日時（なければ更新日時）を UTC の datetime で返す。"""
    for key in ("published_parsed", "updated_parsed"):
        value = entry.get(key)
        if value:
            # feedparser は UTC の time.struct_time を返す
            return datetime.fromtimestamp(calendar.timegm(value), tz=timezone.utc)
    return None


def parse_feed(
    content: bytes,
    source: SourceConfig,
    *,
    now: datetime,
    max_items: int,
    max_age_days: int,
) -> list[Article]:
    """フィードの生データを Article のリストに変換する。

    - タイトルや URL がないエントリは捨てる
    - 公開日が max_age_days より古いエントリは捨てる（公開日不明のものは残す）
    - 新しい順に最大 max_items 件
    """
    parsed = feedparser.parse(content)
    # bozo = 「XML として壊れている」フラグ。エントリが取れていれば多少の崩れは許容する
    if parsed.bozo and not parsed.entries:
        raise FeedError(f"フィードを解析できません: {parsed.get('bozo_exception')}")

    cutoff = now - timedelta(days=max_age_days)
    articles: list[Article] = []
    for entry in parsed.entries:
        title = clean_text(entry.get("title", ""), max_length=300)
        link = entry.get("link", "")
        if not title or not link:
            continue

        published = _entry_datetime(entry)
        if published and published < cutoff:
            continue

        url = canonicalize_url(link)
        articles.append(
            Article(
                id=article_id(url),
                url=url,
                title=title,
                summary=clean_text(entry.get("summary", "")),
                published=published,
                source_id=source.id,
                source_name=source.name,
                category=source.category,
                reliability=source.reliability,
            )
        )

    # 公開日の新しい順（不明なものは末尾）に並べて件数を制限
    articles.sort(
        key=lambda a: a.published or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    return articles[:max_items]
