"""全情報源からの収集をまとめて実行する。

1 つの情報源で失敗しても処理全体は止めず、エラーを記録して次へ進む。
（情報源の URL 変更や一時的な障害は日常的に起こるため）
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Callable

import requests

from research_agent.collector import rss
from research_agent.models import CollectorSettings, CollectResult, SourceConfig, SourceError

logger = logging.getLogger(__name__)

# テストでネットワークを使わずに済むよう、取得関数を差し替え可能にしている
FetchFunc = Callable[[requests.Session, str, float], bytes]


def collect_all(
    sources: list[SourceConfig],
    session: requests.Session,
    settings: CollectorSettings,
    now: datetime,
    fetch: FetchFunc = rss.fetch_feed,
) -> CollectResult:
    result = CollectResult()
    enabled = [s for s in sources if s.enabled]
    result.sources_total = len(enabled)

    for source in enabled:
        try:
            content = fetch(session, source.url, settings.request_timeout_sec)
            articles = rss.parse_feed(
                content,
                source,
                now=now,
                max_items=settings.max_items_per_source,
                max_age_days=settings.max_age_days,
            )
        except Exception as e:  # noqa: BLE001 - 情報源単位で失敗を隔離するため広く捕捉
            logger.warning("[%s] 収集に失敗しました: %s", source.id, e)
            result.errors.append(SourceError(source_id=source.id, message=str(e)))
            continue

        logger.info("[%s] %d 件取得", source.id, len(articles))
        result.articles.extend(articles)

    return result
